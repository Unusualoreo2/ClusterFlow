"""Bugs found by the read-only review of 1 Dec 2026 (bug hunt), one test per bug.

1. --split-by-user file names must be unique (case-insensitively) and never index.html.
2. --csv write errors: a clear message, no traceback; --html is still written.
3. Non-finite numbers (inf/nan) rejected in centre settings and in --cpu/gpu-hour-cost.
4. Web API: a lone surrogate in the JSON text gives 400, not 500.
5-7. Web page error handling / fix-script file name (checked on the page source; no browser harness).
8. An ASCII-only stdout (Python 3.6 with LANG=C) must not crash on '£' or non-ASCII user names.
Minor: --top < 0 and --days < 1 rejected; JSON bodies far above the 10 MB limit rejected before parsing."""
import json
import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
CLI = os.path.join(ROOT, "backend", "clusterflow_cli.py")
BUNDLE = os.path.join(ROOT, "dist", "clusterflow.py")
sys.path.insert(0, os.path.join(ROOT, "backend"))
import analysis  # noqa: E402
import clusterflow_cli  # noqa: E402

HDR = "JobID|JobName|User|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS\n"


def run(*args, script=CLI, encoding="utf-8"):
    env = dict(os.environ, PYTHONIOENCODING=encoding)
    return subprocess.run([sys.executable, script] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=env, timeout=60)


def sacct_for(users):
    lines = [HDR]
    for i, u in enumerate(users, 1):
        lines.append("%d|job|%s|COMPLETED|01:00:00|02:00:00|4|00:10:00|8000M|100M\n" % (i, u))
    return "".join(lines)


def page():
    with open(os.path.join(ROOT, "frontend", "index.html"), encoding="utf-8") as f:
        return f.read()


# 1. --split-by-user collisions

COLLIDING = ["index", "index_user", "a@b", "a_b", "éè", "üö", "Bob", "bob"]


def test_user_files_unique_and_never_index():
    names = clusterflow_cli._user_files(COLLIDING)
    assert set(names) == set(COLLIDING)
    files = list(names.values())
    assert len({f.lower() for f in files}) == len(files)
    assert "index.html" not in {f.lower() for f in files}
    assert all(re.match(r"^[A-Za-z0-9._-]+\.html$", f) for f in files)
    # names that need no change keep their plain file name
    assert names["index_user"] == "index_user.html" and names["a_b"] == "a_b.html"
    assert names["Bob"] in ("Bob.html", "Bob_2.html") and names["bob"] in ("bob.html", "bob_2.html")


@pytest.mark.parametrize("script", [CLI, BUNDLE])
def test_split_by_user_one_file_per_user(tmp_path, script):
    src = tmp_path / "jobs.txt"
    src.write_text(sacct_for(COLLIDING), encoding="utf-8")
    out = tmp_path / "out"
    r = run(str(src), "--split-by-user", str(out), script=script)
    assert r.returncode == 0, r.stderr
    files = sorted(os.listdir(str(out)))
    assert len(files) == len(COLLIDING) + 1 and "index.html" in files
    index = (out / "index.html").read_text(encoding="utf-8")
    links = re.findall(r'href="([^"]+)"', index)
    assert len(links) == len(set(links)) == len(COLLIDING)
    for f in files:
        if f != "index.html":
            assert f in links
    banners = set()
    for f in links:
        m = re.search(r"Report for ([^<]+)<", (out / f).read_text(encoding="utf-8"))
        banners.add(m.group(1))
    assert len(banners) == len(COLLIDING)
    assert ("wrote %d per-user reports" % len(COLLIDING)) in r.stderr.decode("utf-8")


# 2. --csv write errors

@pytest.mark.parametrize("script", [CLI, BUNDLE])
def test_csv_write_error_is_clean_and_html_still_written(tmp_path, script):
    html_path = tmp_path / "r.html"
    r = run("--demo", "--csv", str(tmp_path / "nonexistent" / "x.csv"), "--html", str(html_path), script=script)
    err = r.stderr.decode("utf-8")
    assert r.returncode == 2
    assert "Traceback" not in err
    assert "cannot write CSV report" in err
    assert html_path.exists() and "ClusterFlow" in html_path.read_text(encoding="utf-8")


# 3. Non-finite numbers

@pytest.mark.parametrize("value", ["inf", "-inf", "nan", "1e400", "Infinity"])
def test_settings_reject_non_finite(value):
    for key in ("memory_margin", "memory_confidence_share"):
        with pytest.raises(ValueError, match=r"line 1: '%s' needs a finite number" % key):
            analysis.load_settings("%s = %s\n" % (key, value))


def test_settings_finite_still_accepted():
    assert analysis.load_settings("memory_margin = 1.5\n") == {"memory_margin": 1.5}


def test_cli_config_inf_is_clean(tmp_path):
    cfg = tmp_path / "c.txt"
    cfg.write_text("memory_margin = inf\n", encoding="utf-8")
    r = run("--demo", "--config", str(cfg))
    err = r.stderr.decode("utf-8")
    assert r.returncode == 2 and "Traceback" not in err and "finite" in err


@pytest.mark.parametrize("flag", ["--cpu-hour-cost", "--gpu-hour-cost"])
@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "1e400"])
def test_cost_rates_reject_non_finite(flag, value):
    r = run("--demo", "--json", "%s=%s" % (flag, value))
    err = r.stderr.decode("utf-8")
    assert r.returncode == 2 and "Traceback" not in err and "finite" in err
    assert r.stdout == b""


def test_cost_rate_finite_json_valid():
    r = run("--demo", "--json", "--cpu-hour-cost", "0.05")
    assert r.returncode == 0
    assert json.loads(r.stdout.decode("utf-8"))["cost"]["cpu_rate"] == 0.05


# 4. Web API lone surrogate

def _client():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    import main
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.mark.parametrize("path,body", [
    ("/api/analyze-text", b'{"text":"JobID|State\\n1|COMPLETED\\ud800"}'),
    ("/api/report-html", b'{"text":"JobID|State\\n1|COMPLETED\\ud800"}'),
    ("/api/fix-script", b'{"text":"JobID|State\\n1|COMPLETED\\ud800","script":"#!/bin/bash\\n"}'),
    ("/api/fix-script", b'{"text":"JobID|State\\n1|COMPLETED","script":"#!/bin/bash\\n\\ud800"}'),
])
def test_api_lone_surrogate_is_400(path, body):
    r = _client().post(path, content=body, headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert "text" in r.json()["detail"].lower() or "character" in r.json()["detail"].lower()


def test_api_huge_json_body_rejected_before_parsing():
    pytest.importorskip("fastapi")
    import main
    # not even valid JSON: only a size check made before parsing can answer 413 (otherwise 422)
    body = b'{"text":"' + b"x" * (2 * main.MAX_BYTES + 1024)
    r = _client().post("/api/analyze-text", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 413


# 5-7. Web page (source checks: no browser test harness in this project)

def test_page_error_body_parsed_safely():
    src = page()
    assert "function errorMessage(" in src
    m = re.search(r"function errorMessage\(.*?\n        \}\n", src, re.S)
    body = m.group(0)
    assert "try" in body and "statusText" in body
    assert "typeof" in body and "'string'" in body          # detail shown only when a string
    assert "Array.isArray" in body and ".msg" in body       # 422 detail arrays: join the msg fields
    # no fetch handler calls response.json() on an error body outside errorMessage
    assert "errorData.detail" not in src
    assert "body.detail ||" not in src


def test_page_clears_all_error_boxes_and_hides_results_on_failure():
    src = page()
    assert "querySelectorAll('.error-box')" in src
    assert "document.querySelector('.error-box')" not in src
    m = re.search(r"function analyzeText\(text\) \{.*?\n        \}\n", src, re.S)
    body = m.group(0)
    assert "clearErrors()" in body
    assert "resultsSection.style.display = 'none'" in body


def test_page_fix_script_name_survives_reanalysis():
    src = page()
    start = src.index("function displayResults(data)")
    assert "let fixScriptName" not in src[start:]
    assert "let fixScriptName" in src[:start]
    assert "fixScriptFile').onchange" not in src[start:]
    # the user box (several users sharing a job name) is still sent
    assert "fixScriptUser" in src and "user: document.getElementById('fixScriptUser').value.trim()" in src


# 8. ASCII-only stdout

@pytest.mark.parametrize("script", [CLI, BUNDLE])
def test_ascii_stdout_does_not_crash(tmp_path, script):
    r = run("--demo", "--cpu-hour-cost", "0.05", script=script, encoding="ascii")
    assert r.returncode == 0, r.stderr
    assert b"Traceback" not in r.stderr
    src = tmp_path / "jobs.txt"
    src.write_text(sacct_for(["séamus", "李雷"]), encoding="utf-8")
    r = run(str(src), script=script, encoding="ascii")
    assert r.returncode == 0, r.stderr
    assert b"Traceback" not in r.stderr


# Minor: --top / --days

@pytest.mark.parametrize("args", [["--demo", "--top", "-1"], ["--days", "0"], ["--days", "-3"]])
def test_bad_top_and_days_rejected(args):
    r = run(*args)
    err = r.stderr.decode("utf-8")
    assert r.returncode == 2 and "Traceback" not in err
    assert "usage:" in err


def test_top_zero_still_allowed():
    assert run("--demo", "--top", "0").returncode == 0
