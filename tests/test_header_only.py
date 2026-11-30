"""A header-only sacct export (no jobs in the time range) must say "no jobs", not "missing columns".
Found on the first live Kelvin2 run (29 Nov 2026): a user with no jobs in the last 7 days was told
JobID and State were missing although both were in the header."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
BACKEND = os.path.join(ROOT, "backend")
CLI = os.path.join(BACKEND, "clusterflow_cli.py")
sys.path.insert(0, BACKEND)

from analysis import analyze, analyze_by_user  # noqa: E402

KELVIN2_HEADER = ("JobID|JobName|User|Partition|State|ExitCode|Submit|Eligible|Start|Elapsed|Timelimit|"
                  "AllocCPUS|TotalCPU|ReqMem|MaxRSS|AllocTRES|TRESUsageInAve\n")


@pytest.mark.parametrize("text", [
    KELVIN2_HEADER,
    "JobID|State\n",
    "jobid|state\n\n",            # any-case header, trailing blank line
    "JobID\tState\tElapsed\n",    # tab separated
    "JobID,State,Elapsed\n",      # comma separated
])
def test_header_only_says_no_jobs(text):
    with pytest.raises(ValueError) as e:
        analyze(text)
    assert "No jobs" in str(e.value)
    assert "Missing columns" not in str(e.value)


def test_header_only_by_user_says_no_jobs():
    with pytest.raises(ValueError, match="No jobs"):
        analyze_by_user(KELVIN2_HEADER)


def test_header_only_without_required_columns_still_names_them():
    with pytest.raises(ValueError, match="Missing columns in sacct header: State"):
        analyze("JobID|Elapsed\n")


def test_empty_text_still_reports_missing_columns():
    with pytest.raises(ValueError, match="Missing columns"):
        analyze("")


def test_cli_header_only_exits_with_clear_message(tmp_path):
    f = tmp_path / "jobs.txt"
    f.write_text(KELVIN2_HEADER)
    r = subprocess.run([sys.executable, CLI, str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode != 0
    out = r.stdout + r.stderr
    assert "No jobs" in out and "Missing columns" not in out
