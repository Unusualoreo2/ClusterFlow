"""Typical-job GPU advice (v0.39): repeated GPU jobs sized from p90 busy GPUs x 1.2 (busy GPUs = per-GPU utilisation x GPUs),
advice only when fewer than the median request; --fix-script rewrites --gpus/-G, or the count in --gres=gpu[:type]:N."""
import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "backend"))
import analysis  # noqa: E402
from clusterflow_cli import fix_script  # noqa: E402

HEAD = ("JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS|AllocTRES|"
        "TRESUsageInAve\n")


def gpu_rows(name, gpus, utils, start=100):
    out = ""
    for i, u in enumerate(utils):
        jid = start + i
        out += ("%d|%s|u|gpu|COMPLETED|01:00:00|02:00:00|8|08:00:00|32G||cpu=8,gres/gpu=%d,mem=32G,node=1|\n"
                "%d.batch|batch|||COMPLETED|01:00:00||8|08:00:00||20000M|cpu=8,gres/gpu=%d|gres/gpuutil=%d\n"
                % (jid, name, gpus, jid, gpus, u * gpus))     # u is per GPU; Slurm sums over GPUs
    return out


def profile(text):
    return analysis.analyze(HEAD + text)["summary"]["profiles"][0]


def test_four_gpus_one_busy():
    p = profile(gpu_rows("train", 4, [25, 24, 22, 25]))    # about 1 of 4 GPUs busy
    assert p["gpus_requested"] == 4 and p["gpus_needed"] == 2      # p90 ~1.0 busy x 1.2 -> 2
    assert "#SBATCH --gpus=2" in p["sbatch"]
    assert any("request --gpus=2 instead of 4" in r for r in p["recommendations"])
    assert p["measured"]["gpu"] == 4


def test_busy_gpus_no_advice():
    p = profile(gpu_rows("train", 2, [90, 95, 92]))
    assert p["gpus_needed"] == 3 and not any("--gpus" in s for s in p["sbatch"])


def test_single_idle_gpu_left_to_per_job_advice():
    p = profile(gpu_rows("train", 1, [0, 0, 0]))
    assert not any("--gpus" in s for s in p["sbatch"])


def test_no_gpu_utilisation_recorded_no_advice():
    text = gpu_rows("train", 4, [25, 25, 25]).replace("gres/gpuutil=100", "")
    p = profile(text)
    assert p["gpus_needed"] is None and p["measured"]["gpu"] == 0 and p["gpus_requested"] == 4


def test_cpu_jobs_have_no_gpu_fields_set():
    head = "JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS\n"
    rows = "".join("%d|cpu|u|p|COMPLETED|00:10:00|02:00:00|4|00:40:00|16G|1000M\n" % i for i in range(1, 4))
    p = analysis.analyze(head + rows)["summary"]["profiles"][0]
    assert p["gpus_requested"] is None and p["gpus_needed"] is None


def test_fix_script_gres_keeps_type_and_other_resources():
    src = "#!/bin/bash\n#SBATCH --gres=gpu:h100:4,tmpfs:10G   # big run\nrun\n"
    out, changes = fix_script(src, ["#SBATCH --gpus=2"])
    assert out == "#!/bin/bash\n#SBATCH --gres=gpu:h100:2,tmpfs:10G   # big run\nrun\n"
    assert "--gpus" not in out and len(changes) == 1


def test_fix_script_gres_forms():
    for before, after in [("gpu:4", "gpu:2"), ("gpu", "gpu:2"), ("gpu:a100", "gpu:a100:2")]:
        out, _ = fix_script("#SBATCH --gres=%s\n" % before, ["#SBATCH --gpus=2"])
        assert out == "#SBATCH --gres=%s\n" % after


def test_fix_script_gpus_option_and_missing():
    assert fix_script("#SBATCH -G 4\nrun\n", ["#SBATCH --gpus=1"])[0] == "#SBATCH --gpus=1\nrun\n"
    assert fix_script("#SBATCH --gpus=4\n", ["#SBATCH --gpus=1"])[0] == "#SBATCH --gpus=1\n"
    out, _ = fix_script("#!/bin/bash\n#SBATCH -p gpu\nrun\n", ["#SBATCH --gpus=1"])
    assert out == "#!/bin/bash\n#SBATCH -p gpu\n#SBATCH --gpus=1\nrun\n"


def test_non_gpu_gres_untouched():
    out, _ = fix_script("#SBATCH --gres=tmpfs:10G\n", ["#SBATCH --gpus=1"])
    assert out == "#SBATCH --gres=tmpfs:10G\n#SBATCH --gpus=1\n"
