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
