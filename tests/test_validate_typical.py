"""tools/validate_typical.py: rolling backtest of typical-job advice (advice from earlier runs, checked on the next)."""
import os
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import analysis  # noqa: E402
import validate_typical as v  # noqa: E402

HEAD = "JobID|JobName|User|Partition|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS\n"


def rows(name, mems, elapsed="00:10:00", start=100):
    out = ""
    for i, m in enumerate(mems):
        jid = start + i
        out += "%d|%s|u|p|COMPLETED|%s|02:00:00|4|00:10:00|16G|\n%d.batch|batch|||COMPLETED|%s||4|00:10:00||%dM\n" % (
            jid, name, elapsed, jid, elapsed, m)
    return out


def run(text, **kw):
    return v.backtest(analysis.analyze(HEAD + text)["jobs"], **kw)


def test_steady_job_always_fits_and_saves():
    res = run(rows("steady", [1000] * 10))
    assert res["memory"]["tested"] == 7 and res["memory"]["fit_rate"] == 1.0
    assert res["memory"]["median_saving_vs_request"] > 0.9       # 1200M advised vs 16G requested


def test_growing_job_is_caught():
    # memory doubles every run: advice from the past must miss the next run
    res = run(rows("grow", [500, 1000, 2000, 4000, 8000, 16000]))
    assert res["memory"]["fit_rate"] < 0.5
    worst = res["worst_groups"][0]
    assert worst["name"] == "grow" and worst["memory_misses"] >= 2


def test_time_misses_counted():
    text = rows("slow", [1000] * 3, elapsed="00:10:00") + rows("slow", [1000], elapsed="01:30:00", start=200)
    res = run(text)
    assert res["time"]["tested"] == 1 and res["time"]["fit_rate"] == 0.0


def test_too_few_runs_not_tested():
    assert run(rows("few", [1000] * 3))["job_groups"] == 0


def test_runs_are_ordered_by_job_id_not_file_order():
    text = rows("ord", [1000, 1000, 1000], start=300) + rows("ord", [9000], start=100)   # big run came first
    assert run(text)["memory"]["fit_rate"] == 1.0                                         # tested run is 302: fits


def test_cli_merges_exports_and_dedupes(tmp_path):
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text(HEAD + rows("m", [1000] * 6))
    b.write_text(HEAD + rows("m", [1000] * 6))           # same jobs again
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "validate_typical.py"), str(a), str(b)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "1 job groups" in r.stdout and "of 3 later runs" in r.stdout


def test_timed_out_job_gets_no_time_advice_like_the_report():
    to = "50|tj|u|p|TIMEOUT|02:00:00|02:00:00|4|00:10:00|16G|\n"
    res = run(to + rows("tj", [1000] * 6))
    assert res["time"]["tested"] == 0 and res["time_withheld"] == 3
