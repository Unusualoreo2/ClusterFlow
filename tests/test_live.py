"""--live: judge jobs that are still running, from sacct (request) and sstat (usage so far).

Fixture data/kelvin2/live_sacct.txt + live_sstat.txt: captured on Kelvin2 on 29 Nov 2026 while sample jobs ran,
all at ~1:46 elapsed. Known behaviour: cf_overask uses 1 of 8 cores; cf_sleeper only sleeps (4 cores);
cf_sweep array tasks use 1 of 4; cf_good uses both of its 2 cores; cf_live_probe 1 of 2.
sstat reports array tasks by raw ID (11162049_5 -> 11162055.batch, 11162049_6 -> 11162049.batch)
and printed some rows twice."""
import json
import os
import stat
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
BACKEND = os.path.join(ROOT, "backend")
CLI = os.path.join(BACKEND, "clusterflow_cli.py")
sys.path.insert(0, BACKEND)
from analysis import analyze_live  # noqa: E402

SACCT = open(os.path.join(ROOT, "data", "kelvin2", "live_sacct.txt"), encoding="utf-8").read()
SSTAT = open(os.path.join(ROOT, "data", "kelvin2", "live_sstat.txt"), encoding="utf-8").read()


def live(after_s=60):
    return {j["job_id"]: j for j in analyze_live(SACCT, SSTAT, after_s)}


def test_every_running_job_is_listed_including_array_tasks():
    assert set(live()) == {"11162041", "11162042", "11162043", "11162044", "11162046", "11162049_5",
                           "11162049_6", "11162056"}


def test_cpu_so_far_matches_what_the_jobs_do():
    j = live()
    assert 11 <= j["11162041"]["cpu_efficiency"] <= 14          # 1 of 8 cores
    assert j["11162046"]["cpu_efficiency"] < 1                   # sleeper
    assert 23 <= j["11162049_5"]["cpu_efficiency"] <= 27         # array task via raw ID, 1 of 4
    assert 95 <= j["11162044"]["cpu_efficiency"] <= 101          # both cores busy


def test_memory_so_far_per_node():
    assert 68 <= live()["11162044"]["memory_efficiency"] <= 74   # 749156K of 1024M


def test_advice():
    j = live()
    assert "may be stuck" in " ".join(j["11162046"]["advice"]) and "scancel 11162046" in " ".join(j["11162046"]["advice"])
    assert "--cpus-per-task=2" in " ".join(j["11162041"]["advice"])
    assert "more core-hours idle" in " ".join(j["11162041"]["advice"])
    assert j["11162044"]["advice"] == ["Looks fine so far."]
    assert j["11162056"]["advice"] == ["Looks fine so far."]       # 50% of 2 CPUs: no cut to suggest


def test_most_idle_first():
    order = [j["job_id"] for j in analyze_live(SACCT, SSTAT, 60)]
    assert order[0] in ("11162041", "11162042", "11162043")


def test_young_jobs_not_judged():
    j = live(after_s=600)
    assert all(x["advice"] == ["Running for under 10 min: too early to judge."] for x in j.values())


def test_no_sstat_rows():
    j = {x["job_id"]: x for x in analyze_live(SACCT, "", 60)}
    assert j["11162041"]["cpu_efficiency"] is None
    assert j["11162041"]["advice"] == ["No usage figures yet (sstat has none for this job)."]


def test_finished_jobs_in_sacct_are_ignored():
    text = SACCT + "999|999|done|user1|p|COMPLETED|00:10:00|01:00:00|1|00:10:00|1024M||cpu=1,node=1|1\n"
    assert "999" not in {j["job_id"] for j in analyze_live(text, SSTAT, 60)}


# ---- command line, with stub Slurm commands on PATH --------------------------------------------------------
@pytest.fixture
def fake_slurm(tmp_path):
    if sys.platform == "win32":
        pytest.skip("stub Slurm commands are sh scripts; run on Linux")
    def tool(name, body):
        p = tmp_path / name
        p.write_text("#!/bin/sh\n" + body)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    (tmp_path / "sacct.txt").write_text(SACCT)
    (tmp_path / "sstat.txt").write_text(SSTAT)
    tool("squeue", "printf '11162041\\n11162046\\n11162044\\n'\n")
    tool("sacct", "cat '%s'\n" % (tmp_path / "sacct.txt"))
    tool("sstat", "cat '%s'\necho 'sstat: error: no steps running for job 1' >&2\nexit 1\n" % (tmp_path / "sstat.txt"))
    env = dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"], USER="user1")
    return env


def test_cli_live_text(fake_slurm):
    r = subprocess.run([sys.executable, CLI, "--live", "--live-after", "1"], capture_output=True, text=True,
                       env=fake_slurm, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "Running jobs:" in r.stdout and "cf_sleeper" in r.stdout and "may be stuck" in r.stdout


def test_cli_live_json(fake_slurm):
    r = subprocess.run([sys.executable, CLI, "--live", "--json"], capture_output=True, text=True,
                       env=fake_slurm, timeout=60)
    assert r.returncode == 0, r.stderr
    jobs = json.loads(r.stdout)
    assert jobs and all("cpu_efficiency" in j for j in jobs)


def test_cli_live_no_running_jobs(tmp_path):
    if sys.platform == "win32":
        pytest.skip("stub Slurm commands are sh scripts; run on Linux")
    p = tmp_path / "squeue"
    p.write_text("#!/bin/sh\nexit 0\n")
    p.chmod(0o755)
    for t in ("sacct", "sstat"):
        (tmp_path / t).write_text("#!/bin/sh\nexit 0\n")
        (tmp_path / t).chmod(0o755)
    env = dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"])
    r = subprocess.run([sys.executable, CLI, "--live"], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0 and "No running jobs." in r.stdout


def test_multi_node_srun_memory_uses_job_nodes():
    # 2 nodes x 4 ranks of ~900M via srun: sstat MaxRSS 937M (largest rank), Tot 4688M over 8 tasks.
    # Per node: min(937 x 4, 4688) = 3748M of 4096M per node (~92%), not 4688M (114%).
    sacct = ("JobIDRaw|JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|AllocTRES|NNodes\n"
             "7|7|mpi|u|p|RUNNING|00:20:00|01:00:00|8|00:00:00|8192M|cpu=8,mem=8192M,node=2|2\n")
    sstat = ("JobID|NTasks|MaxRSS|TRESUsageInAve|TRESUsageInTot\n"
             "7.0|8|937M|cpu=00:19:00,mem=586M|cpu=02:32:00,mem=4688M\n")
    j = analyze_live(sacct, sstat, 60)[0]
    assert 90 <= j["memory_efficiency"] <= 93
    assert 94 <= j["cpu_efficiency"] <= 96


def test_ended_step_with_lost_cpu_counts_tres():
    sacct = ("JobIDRaw|JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|AllocTRES|NNodes|"
             "TRESUsageInTot\n"
             "8|8|two|u|p|RUNNING|00:20:00|01:00:00|4|00:00:00|4096M|cpu=4,mem=4096M,node=1|1|\n"
             "8.0|8.0|first|||COMPLETED|00:10:00||4|00:00:00|||1|cpu=00:40:00,mem=100M\n")
    sstat = "JobID|NTasks|MaxRSS|TRESUsageInAve|TRESUsageInTot\n8.1|1|100M|cpu=00:40:00,mem=100M|cpu=00:40:00,mem=100M\n"
    j = analyze_live(sacct, sstat, 60)[0]
    assert 99 <= j["cpu_efficiency"] <= 101     # 40 + 40 core-min of 4 x 20
