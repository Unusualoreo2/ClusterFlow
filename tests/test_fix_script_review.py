"""Bugs found by the v0.39 code review, each reproduced first: --fix-script must never make a job script ask for more,
or write something Slurm rejects; typical-job CPU/GPU advice is not given for multi-node runs; the web API never sizes
one user's script from another user's runs."""
import os
import pytest
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "backend"))
import analysis  # noqa: E402
from clusterflow_cli import _gres_with_gpus, fix_script, plan_fix_script  # noqa: E402

HEAD = "JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS|NNodes|AllocTRES|TRESUsageInAve\n"


def runs(name, user="u", cpus=8, nodes=1, gpus=0, util=None, n=6, start=100, tot="01:00:00"):
    out = ""
    for i in range(n):
        jid = start + i
        tres = "cpu=%d,mem=32G,node=%d%s" % (cpus, nodes, ",gres/gpu=%d" % gpus if gpus else "")
        out += "%d|%s|%s|p|COMPLETED|01:00:00|10:00:00|%d|%s|32G||%d|%s|\n" % (jid, name, user, cpus, tot, nodes, tres)
        out += "%d.batch|batch|||COMPLETED|01:00:00||%d|%s||2000M|1|%s|%s\n" % (
            jid, cpus, tot, tres, "gres/gpuutil=%d" % util if util is not None else "")
    return out


def test_multi_node_profile_gets_no_cpu_or_gpu_advice():
    r = analysis.analyze(HEAD + runs("mpi", cpus=64, nodes=2, gpus=8, util=20))
    p = r["summary"]["profiles"][0]
    assert not any(s.startswith(("#SBATCH --cpus-per-task", "#SBATCH --gpus")) for s in p["sbatch"])
    assert any(s.startswith("#SBATCH --mem=") for s in p["sbatch"])          # memory per node still advised


def test_ntasks_script_keeps_cpus_per_task_out():
    r = analysis.analyze(HEAD + runs("mpi1", cpus=16))
    script = "#!/bin/bash\n#SBATCH -J mpi1\n#SBATCH --ntasks=16\nsrun ./a.out\n"
    plan = plan_fix_script(r, script)
    assert "--cpus-per-task" not in (plan["script"] or "") and any("--ntasks" in w for w in plan["warnings"])


def test_gres_socket_binding_kept():
    assert _gres_with_gpus("gpu:a100:2(S:0-1)", 1) == "gpu:a100:1(S:0-1)"
    assert _gres_with_gpus("gpu:a100:2(S:0-1),tmpfs:10G", 1) == "gpu:a100:1(S:0-1),tmpfs:10G"


def test_mem_per_gpu_replaced_not_duplicated():
    out, _ = fix_script("#SBATCH --mem-per-gpu=20G\nrun\n", ["#SBATCH --mem=4096M"])
    assert out == "#SBATCH --mem=4096M\nrun\n"


def test_gpus_keeps_type():
    out, _ = fix_script("#SBATCH --gpus=a100:4\n", ["#SBATCH --gpus=1"])
    assert out == "#SBATCH --gpus=a100:1\n"


def test_gpus_per_node_script_gets_no_gpus_total():
    r = analysis.analyze(HEAD + runs("g", cpus=8, gpus=4, util=20))
    plan = plan_fix_script(r, "#!/bin/bash\n#SBATCH -J g\n#SBATCH --gpus-per-node=4\nrun\n")
    assert "--gpus=" not in (plan["script"] or "") and any("per node" in w for w in plan["warnings"])


def test_shared_job_name_across_users_is_ambiguous_without_user():
    r = analysis.analyze(HEAD + runs("sim", user="ann") + runs("sim", user="bob", cpus=32, start=300))
    script = "#!/bin/bash\n#SBATCH -J sim\nrun\n"
    assert plan_fix_script(r, script)["status"] == "ambiguous"
    plan = plan_fix_script(r, script, user="ann")
    assert plan["status"] == "fixed" and "--cpus-per-task=2" in plan["script"]


def test_api_user_field():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    import main
    text = HEAD + runs("sim", user="ann") + runs("sim", user="bob", cpus=32, start=300)
    c = TestClient(main.app)
    body = {"text": text, "script": "#!/bin/bash\n#SBATCH -J sim\nrun\n"}
    assert c.post("/api/fix-script", json=body).json()["status"] == "ambiguous"
    assert c.post("/api/fix-script", json=dict(body, user="bob")).json()["status"] == "fixed"
