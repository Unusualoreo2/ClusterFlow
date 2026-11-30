"""Memory efficiency above 100% on a COMPLETED job is an accounting artefact (shared pages counted per process),
not a job near its limit. Found on the first live Kelvin2 run (29 Nov 2026): a forked Python job showed 208%."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from analysis import analyze  # noqa: E402

HEAD = "JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS\n"


def recs(state, rss):
    text = HEAD + "1|j|u|p|%s|00:03:00|00:05:00|2|00:06:00|1024M|\n1.batch|batch|||%s|00:03:00||2|00:06:00||%s\n" % (
        state, state, rss)
    job = analyze(text)["jobs"][0]
    return job["memory_efficiency"], job["recommendations"]


def test_completed_over_100_is_flagged_as_accounting_not_near_limit():
    eff, r = recs("COMPLETED", "2131M")
    assert eff > 200
    joined = " ".join(r)
    assert "counted memory shared between processes" in joined
    assert "close to its memory limit" not in joined


def test_completed_between_90_and_100_still_warns_near_limit():
    eff, r = recs("COMPLETED", "980M")
    assert 90 < eff <= 100
    assert any("close to its memory limit" in x for x in r)
    assert not any("counted memory shared" in x for x in r)


def test_failed_over_100_keeps_near_limit_warning():
    _, r = recs("FAILED", "2131M")
    assert any("close to its memory limit" in x for x in r)
    assert not any("counted memory shared" in x for x in r)
