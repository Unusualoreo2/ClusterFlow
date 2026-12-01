"""Real Kelvin2 GPU job (1 Dec 2026): one H100 held for 3 minutes, never used (data/kelvin2/gpu_idle_sacct.txt,
made by data/kelvin2/gpu_idle.sh). Kelvin2 records gres/gpuutil in TRESUsageInAve, so the idle GPU is visible.
It also exposed two advice bugs fixed in v0.39: "--time=00:15:00 instead" of a 00:15:00 limit (no change), and
"--mem=8M" for a 6M peak (now never below analysis.MIN_MEM_ADVICE_MB)."""
import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "backend"))
import analysis  # noqa: E402

TEXT = open(os.path.join(ROOT, "data", "kelvin2", "gpu_idle_sacct.txt"), encoding="utf-8").read()


def job():
    jobs = analysis.analyze(TEXT)["jobs"]
    assert len(jobs) == 1
    return jobs[0]


def test_idle_gpu_is_flagged():
    j = job()
    assert j["alloc_gpus"] == 1 and j["gpu_utilization"] == 0
    assert any("GPU utilisation is 0.0% on 1 GPU" in r for r in j["recommendations"])


def test_no_time_advice_that_changes_nothing():
    # 3 min of a 15 min limit: 3 min x 1.5 rounds up to 15 min, the same limit, so no advice
    assert not any("--time" in r for r in job()["recommendations"])


def test_memory_advice_has_a_floor():
    rec = [r for r in job()["recommendations"] if "--mem=" in r]
    assert rec == ["Memory efficiency is 0.1%: request --mem=1024M instead."]


def test_floor_applies_to_arrays_and_typical_jobs():
    head = "JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS\n"
    rows = "".join("50_%d|arr|u|p|COMPLETED|00:10:00|01:00:00|1|00:10:00|8G|\n50_%d.batch|batch|||COMPLETED|00:10:00"
                   "||1|00:10:00||20M\n" % (i, i) for i in range(1, 5))
    r = analysis.analyze(head + rows)
    assert any("--mem=1024M for this array" in s for s in r["summary"]["arrays"][0]["recommendations"])
    assert r["summary"]["profiles"][0]["mem_needed_mb"] == 1024


def test_array_time_advice_only_when_shorter():
    head = "JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS\n"
    rows = "".join("60_%d|arr|u|p|COMPLETED|00:03:00|00:15:00|1|00:03:00|2G|1500M\n" % i for i in range(1, 4))
    recs = analysis.analyze(head + rows)["summary"]["arrays"][0]["recommendations"]
    assert not any("--time" in s for s in recs)
