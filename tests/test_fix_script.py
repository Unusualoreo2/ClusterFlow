"""--fix-script JOB.sh: write JOB.clusterflow.sh with the typical-job advice applied to the real job script.
The original is never changed. Uses the built-in demo data (param_sweep: 12 runs -> cpus 2, mem 1350M, time 00:30:00)."""
import os
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
BACKEND = os.path.join(ROOT, "backend")
CLI = os.path.join(BACKEND, "clusterflow_cli.py")
sys.path.insert(0, BACKEND)

from clusterflow_cli import fix_script, script_job_name  # noqa: E402

ADVICE = ["#SBATCH --cpus-per-task=2", "#SBATCH --mem=1350M", "#SBATCH --time=00:30:00"]


def run(*args):
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True, timeout=60)


# ---- rewriting ------------------------------------------------------------------
def test_rewrites_long_options_in_place():
    src = "#!/bin/bash\n#SBATCH --cpus-per-task=4\n#SBATCH --mem=8G\n#SBATCH --time=04:00:00\necho hi\n"
    out, changes = fix_script(src, ADVICE)
    assert out == "#!/bin/bash\n#SBATCH --cpus-per-task=2\n#SBATCH --mem=1350M\n#SBATCH --time=00:30:00\necho hi\n"
    assert len(changes) == 3 and all(old for old, _ in changes)


def test_short_and_spaced_options_and_comments_kept():
    src = "#!/bin/bash\n#SBATCH -c 4   # threads\n#SBATCH -t 4:00:00\n#SBATCH --mem 8G\nrun\n"
    out, _ = fix_script(src, ADVICE)
    assert "#SBATCH --cpus-per-task=2   # threads\n" in out
    assert "#SBATCH --time=00:30:00\n" in out and "#SBATCH --mem=1350M\n" in out
    assert "-c 4" not in out and "-t 4" not in out


def test_mem_per_cpu_becomes_mem():
    out, _ = fix_script("#!/bin/bash\n#SBATCH --mem-per-cpu=2G\nrun\n", ["#SBATCH --mem=1350M"])
    assert "--mem-per-cpu" not in out and "#SBATCH --mem=1350M\n" in out


def test_missing_settings_added_after_last_sbatch_line():
    src = "#!/bin/bash\n#SBATCH -J x\n#SBATCH --array=1-3\nmodule load y\nrun\n"
    out, changes = fix_script(src, ADVICE)
    assert out.splitlines()[3:6] == ADVICE
    assert out.endswith("module load y\nrun\n")
    assert [old for old, _ in changes] == [None, None, None]


def test_no_sbatch_lines_adds_after_shebang():
    out, _ = fix_script("#!/bin/bash\nrun\n", ["#SBATCH --time=00:30:00"])
    assert out == "#!/bin/bash\n#SBATCH --time=00:30:00\nrun\n"


def test_only_advised_settings_change_and_others_untouched():
    src = "#!/bin/bash\n#SBATCH --cpus-per-task=4\n#SBATCH --mem=8G\n#SBATCH --partition=k2-hipri\nrun\n"
    out, _ = fix_script(src, ["#SBATCH --mem=1350M"])
    assert "#SBATCH --cpus-per-task=4\n" in out and "#SBATCH --partition=k2-hipri\n" in out


def test_commented_out_and_body_lines_untouched():
    src = "#!/bin/bash\n##SBATCH --mem=8G\n#SBATCH --mem=8G\necho --mem=8G\n"
    out, _ = fix_script(src, ["#SBATCH --mem=1350M"])
    assert "##SBATCH --mem=8G\n" in out and "echo --mem=8G\n" in out and "#SBATCH --mem=1350M\n" in out


def test_crlf_script_keeps_line_endings():
    out, _ = fix_script("#!/bin/bash\r\n#SBATCH --mem=8G\r\nrun\r\n", ["#SBATCH --mem=1350M"])
    assert out == "#!/bin/bash\r\n#SBATCH --mem=1350M\r\nrun\r\n"


def test_job_name_from_script_or_file_name():
    assert script_job_name("#SBATCH --job-name=abc\n", "x.sh") == "abc"
    assert script_job_name("#SBATCH -J 'abc'\n", "x.sh") == "abc"
    assert script_job_name("#SBATCH --job-name abc\n", "x.sh") == "abc"
    assert script_job_name("echo\n", "/a/b/sweep.sh") == "sweep"


# ---- command line ----------------------------------------------------------------
def test_cli_writes_fixed_copy_and_leaves_original(tmp_path):
    script = tmp_path / "sweep.sh"
    original = "#!/bin/bash\n#SBATCH -J param_sweep\n#SBATCH -c 4\n#SBATCH --mem-per-cpu=2G\nexport OMP_NUM_THREADS=4\nrun\n"
    script.write_text(original)
    r = run("--demo", "--fix-script", str(script))
    assert r.returncode == 0, r.stderr
    assert script.read_text() == original
    fixed = (tmp_path / "sweep.clusterflow.sh").read_text()
    assert "#SBATCH --cpus-per-task=2\n" in fixed and "#SBATCH --mem=1350M\n" in fixed
    assert "#SBATCH --time=00:30:00\n" in fixed
    assert "sized from 12 runs" in r.stdout and "+#SBATCH --mem=1350M" in r.stdout
    assert "OMP_NUM_THREADS=4" in r.stdout and "$SLURM_CPUS_PER_TASK" in r.stdout


def test_cli_unknown_job_name_writes_nothing(tmp_path):
    script = tmp_path / "never_ran.sh"
    script.write_text("#!/bin/bash\nrun\n")
    r = run("--demo", "--fix-script", str(script))
    assert r.returncode == 0
    assert "No typical-job advice for 'never_ran'" in r.stdout
    assert not (tmp_path / "never_ran.clusterflow.sh").exists()


def test_cli_well_sized_job_writes_nothing(tmp_path):
    script = tmp_path / "md.sh"
    script.write_text("#!/bin/bash\n#SBATCH --job-name=md_run\nrun\n")
    r = run("--demo", "--fix-script", str(script))
    assert "already well sized" in r.stdout
    assert not (tmp_path / "md.clusterflow.sh").exists()


def test_cli_missing_script_fails_cleanly(tmp_path):
    r = run("--demo", "--fix-script", str(tmp_path / "nope.sh"))
    assert r.returncode != 0 and "cannot read" in (r.stdout + r.stderr)


def test_report_points_to_fix_script_once():
    out = run("--demo").stdout
    assert out.count("--fix-script your_job.sh") == 1
