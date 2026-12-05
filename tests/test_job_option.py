"""--job ID: analyse specific jobs (a seff that also gives advice)."""
import os
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "backend"))
from clusterflow_cli import sacct_command, JOB_IDS  # noqa: E402

CLI = os.path.join(ROOT, "backend", "clusterflow_cli.py")


def test_command_uses_j_not_time_window():
    cmd = sacct_command(7, False, "123,124_5")
    assert cmd[cmd.index("-j") + 1] == "123,124_5" and "-S" not in cmd and cmd[0] == "sacct"


def test_default_command_unchanged():
    cmd = sacct_command(3)
    assert "-S" in cmd and "now-3days" in cmd and "-j" not in cmd


def test_id_syntax():
    for ok in ("1", "123456", "12_3", "1,2,3_4"):
        assert JOB_IDS.match(ok), ok
    for bad in ("", "abc", "1;rm -rf", "1,", "1 2", "-1", "1_", "$(x)"):
        assert not JOB_IDS.match(bad), bad


def run(*a):
    return subprocess.run([sys.executable, CLI] + list(a), capture_output=True, text=True, timeout=60)


def test_bad_id_and_conflicts_are_refused_before_sacct():
    r = run("--job", "1;ls")
    assert r.returncode == 2 and "job IDs" in r.stderr
    r = run("--job", "5", "--demo")
    assert r.returncode == 2 and "do not also give" in r.stderr
    r = run("--job", "5", os.path.join(ROOT, "data", "example_sacct.txt"))
    assert r.returncode == 2 and "do not also give" in r.stderr
