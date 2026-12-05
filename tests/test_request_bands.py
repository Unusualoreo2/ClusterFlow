"""How much of a request jobs use, by request size: a baseline for a researcher with a new job."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from analysis import analyze, summarize_request_bands, REQUEST_BAND_MIN_JOBS  # noqa: E402

HEADER = "JobID|JobName|User|Partition|State|Submit|Start|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS"


def row(i, req, rss, cpus=4, cpu_time="00:20:00", state="COMPLETED"):
    return "|".join([str(i), "j", "u", "p", state, "2026-11-01T10:00:00", "2026-11-01T10:01:00", "00:10:00", "01:00:00",
                     str(cpus), cpu_time, req, "%dM" % rss])


def run(rows):
    return analyze(HEADER + "\n" + "\n".join(rows) + "\n")["summary"]["request_bands"]


def test_median_and_p90_of_share_used():
    rows = [row(i, "8192M", 1024) for i in range(30)] + [row(100 + i, "8192M", 4096) for i in range(10)]
    b = {r["label"]: r for r in run(rows)["memory"]}["4-16 GB"]
    assert b["jobs"] == 40 and b["median_used_pct"] == 12.5 and b["p90_used_pct"] == 50.0 and b["oom_pct"] == 0.0


def test_small_bands_are_left_out():
    rows = [row(i, "8192M", 1024) for i in range(REQUEST_BAND_MIN_JOBS - 1)]
    assert run(rows)["memory"] == []


def test_oom_share_and_cap_at_100():
    rows = [row(i, "2048M", 500) for i in range(18)] + [row(50 + i, "2048M", 3000, state="OUT_OF_MEMORY") for i in range(2)]
    b = run(rows)["memory"][0]
    assert b["label"] == "up to 4 GB" and b["oom_pct"] == 10.0 and b["p90_used_pct"] <= 100.0


def test_cpu_bands_use_busy_share():
    # 4 cores, 20 minutes of CPU in 10 minutes elapsed = 2 busy cores = 50%
    rows = [row(i, "4096M", 1000) for i in range(25)]
    c = run(rows)["cpus"][0]
    assert c["label"] == "2-4 cores" and c["median_used_pct"] == 50.0 and c["oom_pct"] is None


def test_report_has_the_section_on_real_sized_data():
    import clusterflow_cli
    rows = [row(i, "8192M", 1024) for i in range(30)]
    out = clusterflow_cli.report(analyze(HEADER + "\n" + "\n".join(rows) + "\n"), 5)
    assert "How much of a request jobs here actually use" in out and "4-16 GB" in out


def test_check_script_gives_the_baseline_for_a_job_without_history(tmp_path):
    import clusterflow_cli
    rows = [row(i, "8192M", 1024) for i in range(30)]
    result = analyze(HEADER + "\n" + "\n".join(rows) + "\n")
    script = "#!/bin/bash\n#SBATCH --job-name=brand_new\n#SBATCH --mem=8G\n#SBATCH --time=01:00:00\n./prog\n"
    msgs = [f["message"] for f in clusterflow_cli.check_script(script, result, "new.sh", "u", lambda p: True)]
    assert any("No past runs of 'brand_new'" in m for m in msgs)
    assert any("jobs asking for 4-16 GB of memory (30 jobs) used a median of 12%" in m for m in msgs)
    # no memory request in the script: no baseline line
    msgs = [f["message"] for f in clusterflow_cli.check_script("#!/bin/bash\n#SBATCH --job-name=x2\n./p\n", result, "x.sh", "u", lambda p: True)]
    assert not any("on this cluster jobs asking" in m for m in msgs)
