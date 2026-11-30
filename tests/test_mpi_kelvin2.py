"""Spec for MPI jobs, from real Kelvin2 data (29 Nov 2026): data/kelvin2/mpi_sacct.txt.

Probe: data/kelvin2/memrank.c, OpenMPI 4.1.6 via mpirun. Rank r holds (r+1)*100 MB and keeps one core busy
for 90 s, so the truth is known:
  11161866 cf_mpi_1node  1 node x 8 ranks, --mem-per-cpu=1G (8192M)  -> all 8 cores busy, 3600 MB + overhead
  11161867 cf_mpi_2node  2 nodes x 4 ranks, --mem=4G per node (8192M) -> all 8 cores busy;
                         node161 ranks 0-3 (1000 MB), node162 ranks 4-7 (2600 MB)

What Slurm recorded for the 2-node job:
  - job row TotalCPU=06:00.736 is the batch step only; the remote ranks' step `orted` (.0) has TotalCPU=00:00:00
    although its TRESUsageInTot says cpu=00:05:54. Real CPU = 05:51 + 05:54 ~ 96% of 8 cores x 92 s.
  - MaxRSS is per step = per node (batch 1562M on node161, orted 3150M on node162), while ReqMem 8192M is the
    total over both nodes; --mem=4G is per node, so the true peak use is 3150/4096 = 77%.

v0.37 reported CPU 49% (advised --cpus-per-task=5) and memory 38% (advised --mem=3938M, i.e. no real change).
Fixed: CPU sums each step at max(TotalCPU, TRESUsageInTot cpu=); memory is compared per node."""
import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "backend"))
from analysis import analyze  # noqa: E402

DATA = os.path.join(ROOT, "data", "kelvin2", "mpi_sacct.txt")


def jobs():
    with open(DATA, encoding="utf-8") as f:
        return {j["name"]: j for j in analyze(f.read())["jobs"]}


# ---- already right (guards) ---------------------------------------------------
def test_one_node_mpi_cpu_is_right():
    assert 90 <= jobs()["cf_mpi_1node"]["cpu_efficiency"] <= 100


def test_one_node_mpi_memory_is_whole_node_against_whole_request():
    j = jobs()["cf_mpi_1node"]
    assert 45 <= j["memory_efficiency"] <= 55      # 4182M of 8192M


def test_one_node_mpi_gets_no_cpu_advice():
    assert not any("--cpus-per-task" in r for r in jobs()["cf_mpi_1node"]["recommendations"])


# ---- multi-node (fixed 29 Nov 2026) ---------------------------------------------
def test_two_node_mpi_cpu_counts_remote_ranks():
    assert 90 <= jobs()["cf_mpi_2node"]["cpu_efficiency"] <= 100


def test_two_node_mpi_memory_is_per_node():
    assert 70 <= jobs()["cf_mpi_2node"]["memory_efficiency"] <= 85   # 3150M of 4096M on node162


def test_two_node_mpi_gets_no_cpu_or_memory_cut():
    recs = " ".join(jobs()["cf_mpi_2node"]["recommendations"])
    assert "--cpus-per-task" not in recs
    assert "--mem=" not in recs


# ---- edge cases -----------------------------------------------------------------
HEAD = ("JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS|AllocTRES|"
        "TRESUsageInAve|TRESUsageInTot|NNodes|NTasks\n")


def one(text):
    return analyze(HEAD + text)["jobs"][0]


def test_cpu_from_ave_times_ntasks_without_tot():
    # 3 nodes x 4 cores for 10 min = 120 core-min. Batch step 40; orted on 2 remote nodes: Ave 40 per task x 2.
    j = one("1|m|u|p|COMPLETED|00:10:00|01:00:00|12|00:40:00|12G||cpu=12,mem=12G,node=3|||3|\n"
            "1.batch|batch|||COMPLETED|00:10:00||4|00:40:00||1000M|cpu=4,mem=4G,node=1|cpu=00:40:00||1|1\n"
            "1.0|orted|||COMPLETED|00:10:00||8|00:00:00||1500M|cpu=8,mem=8G,node=2|cpu=00:40:00||2|2\n")
    assert 99 <= j["cpu_efficiency"] <= 101


def test_single_node_job_cpu_unchanged_when_tres_slightly_differs():
    # TRES cpu a little above TotalCPU (sampling) must not replace the job TotalCPU.
    j = one("1|s|u|p|COMPLETED|00:10:00|01:00:00|4|00:20:00|4G||cpu=4,mem=4G,node=1|||1|\n"
            "1.batch|batch|||COMPLETED|00:10:00||4|00:20:00||1000M||cpu=00:20:30|cpu=00:20:30|1|1\n")
    assert 49 <= j["cpu_efficiency"] <= 51


def test_old_slurm_per_node_reqmem_is_compared_per_node():
    # Older Slurm prints ReqMem per node with an 'n' suffix.
    j = one("1|o|u|p|COMPLETED|00:10:00|01:00:00|8|01:20:00|4096Mn||cpu=8,node=2|||2|\n"
            "1.batch|batch|||COMPLETED|00:10:00||4|01:20:00||3000M||||1|1\n")
    assert j["nodes"] == 2 and j["req_mem_mb"] == 4096
    assert 72 <= j["memory_efficiency"] <= 75


def test_idle_multi_node_job_gets_nodes_advice_and_per_node_memory():
    j = one("1|idle|u|p|COMPLETED|01:00:00|02:00:00|16|01:00:00|32G||cpu=16,mem=32G,node=2|||2|\n"
            "1.batch|batch|||COMPLETED|01:00:00||8|01:00:00||500M||||1|1\n")
    recs = " ".join(j["recommendations"])
    assert "--nodes / --ntasks" in recs and "--cpus-per-task" not in recs
    assert "(per node)" in recs


# ---- ranks started by srun (data/kelvin2/mpi_srun_sacct.txt, probe mpi_srun.sh) ------------------------------
# Same 2x4 probe launched with `srun --mpi=pmix`: each rank is a task of step .0. Slurm recorded job TotalCPU
# 00:00.086 (step .0 TotalCPU 0; TRESUsageInTot cpu=00:11:57) and step MaxRSS 937.52M = the largest single rank,
# while node162 really held ranks 4-7 (2600 MB + overhead). v0.37: CPU ~0%, MEM 23%, advised --mem=1172M per node,
# which would have run out of memory.
SRUN = os.path.join(ROOT, "data", "kelvin2", "mpi_srun_sacct.txt")


def srun_job():
    with open(SRUN, encoding="utf-8") as f:
        out = analyze(f.read())
    return out, out["jobs"][0]


def test_srun_mpi_cpu_recovered_from_tres():
    _, j = srun_job()
    assert 90 <= j["cpu_efficiency"] <= 100


def test_srun_mpi_memory_is_a_safe_per_node_upper_bound():
    out, j = srun_job()
    # true busiest node ~2.7 GB of 4096M (~67%); the estimate must not be below it
    assert j["memory_efficiency"] >= 66
    assert any("several tasks per node" in w for w in out["warnings"])


def test_srun_mpi_never_advised_to_cut_memory():
    _, j = srun_job()
    recs = " ".join(j["recommendations"])
    assert "--mem=" not in recs and "keep --mem" in recs


def test_single_task_step_memory_unchanged():
    # Tot mem == Ave mem means one task: MaxRSS is used as before.
    j = one("1|s|u|p|COMPLETED|00:10:00|01:00:00|4|00:40:00|4G||cpu=4,mem=4G,node=1|||1|\n"
            "1.batch|batch|||COMPLETED|00:10:00||4|00:40:00||1000M|cpu=4,mem=4G,node=1|mem=1000M|mem=1000M|1|1\n")
    assert 24 <= j["memory_efficiency"] <= 25


def test_single_node_srun_ranks_use_sum_of_tasks():
    # 1 node, 8 tasks of 500M each: MaxRSS 500M, Tot 4000M -> per node min(500 x 8, 4000) = 4000M of 8G.
    j = one("1|r|u|p|COMPLETED|00:10:00|01:00:00|8|01:20:00|8G||cpu=8,mem=8G,node=1|||1|\n"
            "1.0|r|||COMPLETED|00:10:00||8|01:20:00||500M|cpu=8,mem=8G,node=1|cpu=00:10:00,mem=500M|"
            "cpu=01:20:00,mem=4000M|1|8\n")
    assert 48 <= j["memory_efficiency"] <= 50
