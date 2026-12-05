"""Exports saved by Windows tools or old systems must be read, not crash: UTF-16 (PowerShell's '>'), Latin-1, BOM."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CLI = os.path.join(ROOT, "backend", "clusterflow_cli.py")
BUNDLE = os.path.join(ROOT, "dist", "clusterflow.py")
TEXT = open(os.path.join(ROOT, "data", "example_sacct.txt"), encoding="utf-8").read()


def run(tmp_path, data, script=CLI, stdin=None):
    f = tmp_path / "jobs.txt"
    f.write_bytes(data)
    return subprocess.run([sys.executable, script, "-" if stdin else str(f), "--json"], input=data if stdin else None,
                          capture_output=True, timeout=60)


@pytest.mark.parametrize("script", [CLI, BUNDLE])
@pytest.mark.parametrize("name,data", [
    ("utf8", TEXT.encode("utf-8")),
    ("utf8-bom", TEXT.encode("utf-8-sig")),
    ("utf16-le-bom", TEXT.encode("utf-16")),
    ("utf16-be-bom", b"\xfe\xff" + TEXT.encode("utf-16-be")),
    ("utf16-no-bom", TEXT.encode("utf-16-le")),
    ("latin1", TEXT.replace("amurphy", "amurph\u00fd").encode("latin-1")),
    ("crlf", TEXT.replace("\n", "\r\n").encode("utf-8")),
])
def test_encodings_read(tmp_path, script, name, data):
    r = run(tmp_path, data, script)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert b'"job_count"' in r.stdout


def test_utf16_from_stdin(tmp_path):
    r = run(tmp_path, TEXT.encode("utf-16"), stdin=True)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")


def test_binary_gets_a_clear_error_not_a_traceback(tmp_path):
    r = run(tmp_path, bytes(range(256)) * 50)
    assert r.returncode == 2
    assert b"Traceback" not in r.stderr and b"not a text file" in r.stderr


def test_web_upload_accepts_utf16():
    pytest.importorskip("fastapi")
    sys.path.insert(0, os.path.join(ROOT, "backend"))
    from fastapi.testclient import TestClient
    import main
    r = TestClient(main.app).post("/api/analyze", files={"file": ("jobs.txt", TEXT.encode("utf-16"))})
    assert r.status_code == 200, r.text
