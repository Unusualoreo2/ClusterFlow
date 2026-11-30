"""Slurm often records ~0 s of CPU for a job it kills at the time limit. ClusterFlow must not then report
0% CPU and the whole allocation as waste. Rows below are from the first live Kelvin2 pilot (29 Nov 2026):
clusterflow_timeout busy-looped for 2 min 19 s but sacct recorded TotalCPU=00:00.003."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from analysis import analyze  # noqa: E402

HEAD = "JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS\n"
KELVIN2_TIMEOUT = HEAD + (
    "11161661|clusterflow_timeout|u|k2-hipri|TIMEOUT|00:02:19|00:02:00|1|00:00.003|1024M|\n"
    "11161661.batch|batch|||CANCELLED|00:02:20||1|00:00.003||12880K\n")


def first(text):
    out = analyze(text)
    return out, out["jobs"][0]


def test_timeout_with_lost_cpu_time_is_unknown_not_zero():
    out, j = first(KELVIN2_TIMEOUT)
    assert j["state"].startswith("TIMEOUT")
    assert j["cpu_efficiency"] is None
    assert j["wasted_core_hours"] is None
    assert any("no CPU time recorded" in w for w in out["warnings"])
    assert any("time limit" in r for r in j["recommendations"])  # timeout advice still given


def test_timeout_with_real_cpu_time_is_kept():
    text = HEAD + "1|j|u|p|TIMEOUT|02:00:00|02:00:00|4|06:00:00|1024M|100M\n"
    out, j = first(text)
    assert 74 < j["cpu_efficiency"] < 76
    assert j["wasted_core_hours"] is not None
    assert not any("no CPU time recorded" in w for w in out["warnings"])


def test_completed_idle_job_still_counts_as_waste():
    text = HEAD + "1|sleeper|u|p|COMPLETED|00:02:00|00:30:00|4|00:00.003|2048M|10M\n"
    out, j = first(text)
    assert j["cpu_efficiency"] is not None and j["cpu_efficiency"] < 1
    assert j["wasted_core_hours"] > 0.1


def test_very_short_timeout_is_left_alone():
    text = HEAD + "1|j|u|p|TIMEOUT|00:00:30|00:00:30|1|00:00.001|1024M|\n"
    _, j = first(text)
    assert j["cpu_efficiency"] is not None
