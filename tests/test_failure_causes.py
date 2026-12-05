"""Why jobs did not finish: likely causes from state, exit code, signal, run time and memory (no logs needed)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from analysis import analyze, classify_failure, summarize_failures  # noqa: E402

HEADER = ("JobID|JobName|User|Partition|State|ExitCode|Submit|Eligible|Start|Elapsed|Timelimit|AllocCPUS|TotalCPU|"
          "ReqMem|MaxRSS")


def row(jid, state, exit_code, elapsed="00:10:00", req="4096M", rss=""):
    return "|".join([str(jid), "job%s" % jid, "u", "p", state, exit_code, "2026-11-01T10:00:00", "2026-11-01T10:00:00",
                     "2026-11-01T10:01:00", elapsed, "01:00:00", "2", "00:05:00", req, rss])


def cause(state, exit_code, **kw):
    text = HEADER + "\n" + row(1, state, exit_code, **kw) + "\n"
    j = analyze(text)["jobs"][0]
    c = classify_failure(j)
    return c[0] if c else None


def test_completed_has_no_cause():
    assert cause("COMPLETED", "0:0") is None


def test_state_based_causes():
    assert cause("OUT_OF_MEMORY", "0:125") == "out_of_memory"
    assert cause("TIMEOUT", "0:0", elapsed="01:00:00") == "timeout"
    assert cause("CANCELLED by 1234", "0:0") == "cancelled"


def test_exit_code_causes():
    assert cause("FAILED", "127:0") == "command_not_found"
    assert cause("FAILED", "126:0") == "not_executable"
    assert cause("FAILED", "139:0") == "segfault"
    assert cause("FAILED", "0:11") == "segfault"
    assert cause("FAILED", "0:6") == "abort"
    assert cause("FAILED", "0:15") == "terminated"
    assert cause("FAILED", "143:0") == "terminated"


def test_quick_failure_versus_late_program_error():
    assert cause("FAILED", "1:0", elapsed="00:00:07") == "early_failure"
    assert cause("FAILED", "1:0", elapsed="02:00:00") == "program_error"
    assert cause("FAILED", "0:0") == "failed_other"


def test_sigkill_with_memory_at_the_limit_is_called_out():
    assert cause("FAILED", "0:9", rss="4000M") == "killed_memory"       # 98% of 4096M
    assert cause("FAILED", "0:9", rss="1000M") == "killed"
    assert cause("FAILED", "137:0") == "killed"


def test_system_ended_jobs_have_no_cause():
    assert cause("NODE_FAIL", "1:0") is None


def test_summary_groups_and_orders_by_count():
    rows = [HEADER, row(1, "FAILED", "127:0"), row(2, "FAILED", "127:0"), row(3, "FAILED", "127:0"),
            row(4, "TIMEOUT", "0:0", elapsed="01:00:00"), row(5, "COMPLETED", "0:0")]
    r = analyze("\n".join(rows) + "\n")
    causes = r["summary"]["failure_causes"]
    assert [(c["cause"], c["count"]) for c in causes] == [("command_not_found", 3), ("timeout", 1)]
    assert causes[0]["examples"] == ["1", "2", "3"]
    assert summarize_failures(r["jobs"]) == causes


def test_all_completed_gives_empty_list():
    r = analyze(HEADER + "\n" + row(1, "COMPLETED", "0:0") + "\n")
    assert r["summary"]["failure_causes"] == []


def test_failed_without_exit_code_column_says_so():
    header = "JobID|JobName|User|Partition|State|Submit|Start|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS"
    line = "1|j|u|p|FAILED|2026-11-01T10:00:00|2026-11-01T10:01:00|00:10:00|01:00:00|2|00:05:00|4096M|"
    causes = analyze(header + "\n" + line + "\n")["summary"]["failure_causes"]
    assert causes[0]["cause"] == "failed_no_exit_code" and "ExitCode column" in causes[0]["advice"]
