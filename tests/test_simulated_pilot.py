"""Simulated pilot (tools/simulate_pilot.py): invented researchers with known true usage. Advice built from their
history must not break their future runs more than rarely, and clearly wasteful jobs must get advice."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import simulate_pilot as sp  # noqa: E402


def test_advice_is_safe_for_future_runs_and_cuts_waste():
    future = broken = 0
    advised = {}
    for seed in (1, 2, 3):
        rep, _ = sp.simulate(seed)
        for r in rep:
            future += r["future_runs"]
            broken += r["would_break"]["mem"] + r["would_break"]["time"]
            advised.setdefault(r["user"], []).append(r["advised"])
    assert broken / future < 0.01          # measured over 20 seeds: about 0.3%
    for wasteful in ("alice", "dave", "bob", "frank"):
        assert all(advised[wasteful]), wasteful
    assert not any(advised["carol"])      # a well-sized job gets no change advice


def test_totals_match_the_simulated_truth():
    import random
    rnd = random.Random(5)
    rows, truth, jid = [sp.HEADER], [], 1000
    for p in sp.personas(rnd):
        for i in range(p.runs):
            jid += 1
            r, t = sp.make_run(p, i, jid, rnd, 0)
            rows += r
            truth.append(dict(t, cpus=p.cpus))
    s = sp.run_cli("\n".join(rows) + "\n")["summary"]
    wasted = sum((t["cpus"] - t["busy"]) * t["elapsed"] / 3600 for t in truth)
    assert s["job_count"] == len(truth)
    assert abs(s["total_wasted_core_hours"] - wasted) < 1.0
    assert abs(s["avg_cpu_efficiency"] - 100 * sum(t["busy"] / t["cpus"] for t in truth) / len(truth)) < 0.5
    assert s["outcomes"]["completed"] == sum(t["state"] == "COMPLETED" for t in truth)
    assert s["outcomes"]["timeout"] == sum(t["state"] == "TIMEOUT" for t in truth)
    assert s["outcomes"]["out_of_memory"] == sum(t["state"] == "OUT_OF_MEMORY" for t in truth)
