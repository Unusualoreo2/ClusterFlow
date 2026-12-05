"""Memory advice from history cannot foresee a larger input: say so when peaks vary a lot or keep growing."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from analysis import memory_caveats, summarize_profiles  # noqa: E402


def job(i, peak):
    return {"state": "COMPLETED", "name": "j", "user": "u", "job_id": str(i), "alloc_cpus": 4, "cpu_efficiency": 90.0,
            "max_rss_mb": peak, "req_mem_mb": 65536, "elapsed_s": 3600, "time_used": 50.0, "wasted_core_hours": 0}


def test_steady_memory_has_no_caveat():
    assert memory_caveats([1000, 1100, 950, 1050, 1000, 1080, 990]) == []


def test_wide_spread_is_flagged():
    notes = memory_caveats([1000, 1100, 950, 5200, 1000, 1080, 990])
    assert len(notes) == 1 and "varied a lot" in notes[0] and "5200M" in notes[0]


def test_growth_is_flagged():
    notes = memory_caveats([1000 * 1.1 ** i for i in range(12)])
    assert any("growing" in n for n in notes)


def test_too_few_runs_never_flagged():
    assert memory_caveats([100, 900, 100, 5000, 100]) == []


def test_profile_carries_caveats_only_with_memory_advice():
    growing = [job(i, 1000 * 1.1 ** i) for i in range(12)]
    p = summarize_profiles(growing)[0]
    assert any(s.startswith("#SBATCH --mem=") for s in p["sbatch"]) and p["caveats"]
    steady = [job(i, 1000) for i in range(12)]
    assert summarize_profiles(steady)[0]["caveats"] == []
