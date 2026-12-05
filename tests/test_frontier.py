"""tools/research/frontier.py: rolling margin sweep. A bigger margin never makes more kills and always saves less."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "research"))
import frontier  # noqa: E402


def job(i, peak, state="COMPLETED"):
    return {"state": state, "name": "j", "user": "u", "job_id": str(i), "max_rss_mb": peak, "req_mem_mb": 65536,
            "elapsed_s": 3600}


def test_margin_trades_saving_for_safety():
    peaks = [1000, 1100, 1000, 1050, 1000, 1100, 1000, 1500, 1000, 1100, 1000, 2400, 1000, 1000]
    rows = frontier.sweep([job(i, p) for i, p in enumerate(peaks)], [3])
    rows.sort(key=lambda r: r["margin"])
    assert all(a["oom_pct"] >= b["oom_pct"] for a, b in zip(rows, rows[1:]))
    assert all(a["gb_hours_saved"] >= b["gb_hours_saved"] for a, b in zip(rows, rows[1:]))
    assert rows[0]["oom_pct"] > rows[-1]["oom_pct"]


def test_no_advice_after_an_oom_run():
    jobs = [job(i, 1000) for i in range(5)] + [job(5, 70000, "OUT_OF_MEMORY")] + [job(i, 1000) for i in range(6, 12)]
    rows = frontier.sweep(jobs, [3])
    assert max(r["advised"] for r in rows) <= 2     # only the runs before the OOM can be advised
