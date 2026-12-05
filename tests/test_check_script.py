"""--check-script JOB.sh: pre-submission checks of a job script (static, plus past runs when an export is given).
Severity 'error' = sbatch rejects the script or silently ignores a setting; the CLI exits 1 on any error."""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
BACKEND = os.path.join(ROOT, "backend")
CLI = os.path.join(BACKEND, "clusterflow_cli.py")
sys.path.insert(0, BACKEND)

from analysis import analyze  # noqa: E402
from clusterflow_cli import DEMO_SACCT, check_script  # noqa: E402

HEAD = "#!/bin/bash\n#SBATCH --time=01:00:00\n"
DEMO = analyze(DEMO_SACCT)


def check(body, head=HEAD, **kw):
    return check_script(head + body, **kw)


def only(findings, severity=None):
    return [f for f in findings if severity is None or f["severity"] == severity]


def messages(findings):
    return " | ".join(f["message"] for f in findings)


def run(*args, cwd=None):
    return subprocess.run([sys.executable, os.path.abspath(CLI)] + list(args), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True, timeout=60, cwd=cwd)


# ---- scripts that must produce NO findings ------------------------------------------------------------------------
CLEAN = [
    "#!/bin/bash\n#SBATCH --time=00:10:00\necho hello\n",
    "#!/bin/bash\n#SBATCH -c 8\n#SBATCH -t 2:00:00\n#SBATCH --mem=16G\n"
    "export OMP_NUM_THREADS=$SLURM_CPUS_PER_TASK\n./prog\n",
    "#!/bin/bash\n#SBATCH --cpus-per-task=4\n#SBATCH --time=1-00:00:00\nexport OMP_NUM_THREADS=4\n./prog\n",
    "#!/bin/bash\n#SBATCH --ntasks=64\n#SBATCH --time=12:00:00\n#SBATCH --mem-per-cpu=2G\n"
    "module load openmpi\nsrun ./mpi_prog\n",
    "#!/bin/bash\n#SBATCH -N 2\n#SBATCH --ntasks-per-node=32\n#SBATCH -t 60\nmpirun ./prog\n",
    "#!/bin/bash\n#SBATCH --ntasks=8\n#SBATCH --time=30\nsrun -n 8 ./prog\nsrun -n 4 ./post\n",
    "#!/bin/bash\n#SBATCH --gres=gpu:a100:2\n#SBATCH --time=08:00:00\nmodule load cuda\npython train.py\n",
    "#!/bin/bash\n#SBATCH --gpus=1\n#SBATCH -t 1:00:00\nsource venv/bin/activate\n./run_model.sh\n",
    "#!/bin/bash\n#SBATCH --job-name=\"my job\"   # a comment\n#SBATCH --time=10\n\n# a comment line\n"
    "\necho \"#SBATCH inside a string\"\n",
    "#!/bin/bash\n##SBATCH --mem=900G\n#SBATCH --time=10\n./prog\n",            # disabled on purpose
    "#!/bin/bash\n#SBATCH --time=10\ncat > sub.sh <<EOF\n#!/bin/bash\n#SBATCH --mem=4G\nEOF\nsbatch sub.sh\n",
    "#!/bin/bash\n#SBATCH --array=1-100\n#SBATCH --time=10\n./prog $SLURM_ARRAY_TASK_ID\n",
    "#!/bin/bash\n#SBATCH --array=1-5000%50\n#SBATCH --time=10\n./prog\n",
    "#!/bin/bash\n#SBATCH --time=UNLIMITED\n./prog\n",
    "#!/bin/bash\n#SBATCH --exclusive\n#SBATCH --time=10\nexport OMP_NUM_THREADS=64\n./prog\n",
    "#!/bin/bash\n#SBATCH --ntasks=4\n#SBATCH --time=10\nfor i in 1 2 3 4; do ./work $i & done\nwait\n",
    "#!/bin/bash\n#SBATCH --cpus-per-task=8\n#SBATCH --time=10\nexport OMP_NUM_THREADS=1\npython -m mp_pool\n",
    "#!/bin/sh\n#SBATCH --mem=4G --time=00:05:00 -c 2\nexport MKL_NUM_THREADS=2\n./prog\n",
    "#!/bin/bash\n#SBATCH --gres=gpu:1\n#SBATCH --time=10\nexport CUDA_VISIBLE_DEVICES=\"\"\npython cpu_only.py\n",
    "#!/bin/bash\n#SBATCH --time=10\nsrun -n 1 ./prog -n 100\n",
    "#!/bin/bash\n#SBATCH --time=10\n#SBATCH --output=slurm-%j.out\n#SBATCH -e /abs/path/err.txt\n./prog\n",
    "#!/bin/bash\n#SBATCH --time=10\n#SBATCH --mem-per-cpu=4G\n#SBATCH -c 16\n./prog\n",
]


@pytest.mark.parametrize("script", CLEAN)
def test_clean_scripts_have_no_findings(script):
    assert check_script(script, dir_exists=lambda p: True) == []


def test_finding_shape():
    f = check_script("echo no shebang\n")[0]
    assert set(f) == {"severity", "line", "message"} and f["severity"] == "error" and f["line"] == 1


# ---- shebang, BOM, CRLF, empty ------------------------------------------------------------------------------------
def test_missing_shebang_is_error():
    fs = check_script("#SBATCH --time=10\n./prog\n")
    assert only(fs, "error")[0]["line"] == 1 and "#!/bin/bash" in fs[0]["message"]


def test_shebang_not_on_first_line():
    fs = check_script("\n#!/bin/bash\n#SBATCH --time=10\n./prog\n")
    assert "from line 2 to line 1" in messages(only(fs, "error"))


def test_bom_is_error():
    fs = check_script("﻿#!/bin/bash\n#SBATCH --time=10\n./prog\n")
    assert len(only(fs, "error")) == 1 and "byte-order mark" in fs[0]["message"]


def test_crlf_is_error_and_rest_still_checked():
    fs = check_script("#!/bin/bash\r\n#SBATCH --time=10\r\n#SBATCH --mem=4G\r\n#SBATCH --mem-per-cpu=1G\r\n./p\r\n")
    errors = only(fs, "error")
    assert errors[0]["line"] == 1 and "DOS" in errors[0]["message"] and "dos2unix" in errors[0]["message"]
    assert any("--mem and --mem-per-cpu" in f["message"] for f in errors)


def test_empty_script():
    assert only(check_script("  \n\n"), "error")[0]["message"].startswith("The script is empty")


# ---- directive placement and typos --------------------------------------------------------------------------------
def test_sbatch_after_first_command_is_ignored_error():
    fs = check("module load x\n#SBATCH --mem=4G\n#SBATCH -c 4\n")
    errors = only(fs, "error")
    assert [f["line"] for f in errors] == [4, 5]
    assert "line 3: module load x" in errors[0]["message"]


def test_ignored_directive_settings_are_not_used():
    # the --ntasks line is ignored, so mpirun -np 4 runs in a 1-task job
    fs = check("cd $HOME\n#SBATCH --ntasks=4\nmpirun -np 4 ./p\n")
    assert any("mpirun starts 4 tasks" in f["message"] for f in fs)


def test_blank_and_comment_lines_do_not_end_directives():
    assert check("\n# comment\n   \n#SBATCH --mem=1G\n./p\n") == []


def test_space_and_lowercase_typos():
    fs = check("# SBATCH --mem=4G\n#sbatch -c 2\n#Sbatch --time=5\n./p\n")
    assert [f["line"] for f in fs] == [3, 4, 5] and all(f["severity"] == "warning" for f in fs)
    assert "'# SBATCH'" in fs[0]["message"]


def test_indented_sbatch_is_ignored():
    fs = check("  #SBATCH --mem=4G\n./p\n")
    assert fs[0]["line"] == 3 and "very beginning" in fs[0]["message"]


def test_misspelt_option():
    fs = check("#SBATCH --cpus-per-tsk=4\n./p\n")
    assert only(fs, "error")[0]["line"] == 3 and "did you mean --cpus-per-task" in fs[0]["message"]


def test_abbreviated_and_unknown_far_options_are_not_flagged():
    assert check("#SBATCH --partit=gpu\n#SBATCH --some-new-option=1\n./p\n") == []


def test_unmatched_quote():
    assert "unmatched" in only(check("#SBATCH --job-name=\"abc\n./p\n"), "error")[0]["message"]


# ---- --time -------------------------------------------------------------------------------------------------------
def test_missing_time_warning():
    fs = check_script("#!/bin/bash\n./p\n")
    assert fs == [{"severity": "warning", "line": None, "message": fs[0]["message"]}] and "--time" in fs[0]["message"]


@pytest.mark.parametrize("value", ["4h", "1:00:00:00", "2:00 hours", "1d", "-1:00"])
def test_bad_time_is_error(value):
    fs = check_script("#!/bin/bash\n#SBATCH --time=%s\n./p\n" % value)
    assert only(fs, "error") and only(fs, "error")[0]["line"] == 2


@pytest.mark.parametrize("value", ["90", "30:00", "1:00:00", "2-0", "2-12", "2-12:30", "7-00:00:00", "infinite"])
def test_good_time_forms(value):
    assert check_script("#!/bin/bash\n#SBATCH -t %s\n./p\n" % value) == []


# ---- memory -------------------------------------------------------------------------------------------------------
def test_two_memory_options_is_error():
    fs = check("#SBATCH --mem=8G\n#SBATCH --mem-per-gpu=10G\n./p\n")
    assert only(fs, "error")[0]["line"] == 4 and "--mem and --mem-per-gpu" in fs[0]["message"]


def test_big_mem_per_cpu_total():
    fs = check("#SBATCH --mem-per-cpu=16G\n#SBATCH -c 64\n./p\n")
    assert len(fs) == 1 and fs[0]["severity"] == "warning" and "= 1024G on one node" in fs[0]["message"]


def test_mem_per_cpu_times_tasks():
    fs = check("#SBATCH -n 128\n#SBATCH --mem-per-cpu=8G\nsrun ./p\n")
    assert "8G x 128 CPUs = 1024G" in messages(fs)


def test_mem_per_cpu_spread_over_nodes_not_flagged():
    assert check("#SBATCH -N 4\n#SBATCH -n 128\n#SBATCH --mem-per-cpu=8G\nsrun ./p\n") == []


# ---- threads ------------------------------------------------------------------------------------------------------
def test_omp_more_than_cpus():
    fs = check("#SBATCH -c 4\nexport OMP_NUM_THREADS=16\n./p\n")
    assert fs[0]["line"] == 4 and "16 threads will share 4 CPUs" in fs[0]["message"]
    assert "$SLURM_CPUS_PER_TASK" in fs[0]["message"]


def test_threads_without_cpus_per_task():
    fs = check("OPENBLAS_NUM_THREADS=8 python x.py\n")
    assert "no --cpus-per-task" in fs[0]["message"]


def test_threads_fewer_than_cpus():
    fs = check("#SBATCH --cpus-per-task=16\nexport NUMEXPR_NUM_THREADS='4'\n./p\n")
    assert "12 of the 16 CPUs will sit idle" in fs[0]["message"]


def test_threads_with_ntasks_and_no_cpus_per_task_not_flagged():
    fs = check("#SBATCH -n 8\nexport OMP_NUM_THREADS=8\n./p\n")
    assert len(fs) == 1 and "never starts them" in fs[0]["message"]      # only the idle-tasks finding


def test_stray_word_in_directive():
    fs = check("#SBATCH --time=2 hours\n./p\n")
    assert "stops at 'hours'" in only(fs, "error")[0]["message"]


def test_csh_setenv():
    fs = check_script("#!/bin/csh\n#SBATCH -t 10\n#SBATCH -c 2\nsetenv OMP_NUM_THREADS 8\n./p\n")
    assert fs and fs[0]["line"] == 4


# ---- GPUs ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("option", ["--gpus=2", "-G 1", "--gres=gpu:1", "--gres=gpu:h100:4", "--gpus-per-node=4"])
def test_gpu_without_gpu_use_is_question(option):
    fs = check("#SBATCH %s\n./my_solver\n" % option)
    assert len(fs) == 1 and fs[0]["severity"] == "warning" and "really use the GPU?" in fs[0]["message"]


def test_gres_without_gpu_is_not_a_gpu_request():
    assert check("#SBATCH --gres=tmp:10G\n./p\n") == []


def test_gpu_sign_in_heredoc_counts():
    assert check("#SBATCH --gpus=1\nbash <<EOF\nnvidia-smi\nEOF\n") == []


def test_cuda_visible_devices_hard_coded():
    fs = check("#SBATCH --gpus=2\nexport CUDA_VISIBLE_DEVICES=0,1\npython t.py\n")
    assert fs[0]["line"] == 4 and "Slurm already sets it" in fs[0]["message"]
    fs = check("export CUDA_VISIBLE_DEVICES=0\npython t.py\n")
    assert "asks for no GPUs" in fs[0]["message"]


# ---- tasks and launchers ------------------------------------------------------------------------------------------
def test_srun_more_than_ntasks():
    fs = check("#SBATCH --ntasks=4\nsrun -n 16 ./p\n")
    assert fs[0]["line"] == 4 and "srun starts 16 tasks but the job asks for --ntasks=4" in fs[0]["message"]


def test_srun_within_cpus_not_flagged():
    assert check("#SBATCH --ntasks=2\n#SBATCH -c 4\nsrun --ntasks=8 ./p\n") == []


@pytest.mark.parametrize("cmd", ["mpirun -np 8 ./p", "mpiexec -n 8 ./p", "time mpirun --np=8 ./p",
                                 "cd run && mpirun -n 8 ./p"])
def test_mpirun_more_than_ntasks(cmd):
    fs = check("#SBATCH --ntasks=4\n%s\n" % cmd)
    assert "starts 8 tasks" in messages(fs) and "not enough slots" in messages(fs)


def test_mpirun_without_ntasks():
    fs = check("mpirun ./p\n")
    assert "sets no --ntasks" in fs[0]["message"]


def test_oversubscribe_not_flagged():
    assert check("#SBATCH --ntasks=4\nmpirun --oversubscribe -np 8 ./p\n") == []


def test_ntasks_with_no_launcher():
    fs = check("#SBATCH --ntasks=8\n./threaded_prog\n")
    assert fs[0]["line"] == 3 and "never starts them" in fs[0]["message"]


def test_nodes_with_no_launcher():
    assert "and nodes sit idle" in messages(check("#SBATCH -N 2\n./p\n"))


# ---- arrays and log folders ---------------------------------------------------------------------------------------
def test_huge_array_without_throttle_is_info():
    fs = check("#SBATCH --array=0-9999\n./p\n")
    assert fs[0]["severity"] == "info" and "10000 tasks" in fs[0]["message"] and "0-9999%50" in fs[0]["message"]


def test_missing_log_folder():
    fs = check("#SBATCH -o logs/%j.out\nmkdir -p logs\n./p\n", dir_exists=lambda p: False)
    assert fs[0]["line"] == 3 and "'logs'" in fs[0]["message"] and "line 4 runs too late" in fs[0]["message"]


def test_log_folder_checked_under_chdir():
    seen = []
    check("#SBATCH -D /scratch/me\n#SBATCH --error=out/e.txt\n./p\n", dir_exists=lambda p: seen.append(p) or True)
    assert seen == ["/scratch/me/out"]


def test_log_folder_not_checked_without_filesystem():
    assert check("#SBATCH -o logs/x.out\n./p\n") == []


# ---- history (with an export) -------------------------------------------------------------------------------------
def test_history_oversized_request():
    fs = check("#SBATCH -J param_sweep\n#SBATCH -c 8\n#SBATCH --mem=8G\n./p\n", result=DEMO)
    text = messages(fs)
    assert "asks for 8 CPUs" in text and "--cpus-per-task=2" in text and "--mem=1350M" in text
    assert "--fix-script" in text and all(f["severity"] == "warning" for f in fs)


def test_history_already_right_sized():
    assert check_script("#!/bin/bash\n#SBATCH -J param_sweep\n#SBATCH -c 2\n#SBATCH --mem=1350M\n#SBATCH -t 30\n"
                        "./p\n", result=DEMO) == []


def test_history_oom_same_memory():
    fs = check("#SBATCH -J genome_align\n#SBATCH --mem=16G\n./p\n", result=DEMO)
    assert "3 past runs of 'genome_align' ran out of memory with --mem=16384M" in messages(fs)
    assert check("#SBATCH -J genome_align\n#SBATCH --mem=24G\n./p\n", result=DEMO) == []


def test_history_timeout_same_time():
    fs = check_script("#!/bin/bash\n#SBATCH -J md_run\n#SBATCH -t 12:00:00\n./p\n", result=DEMO)
    assert "ran out of time with --time=12:00:00" in messages(fs) and fs[0]["line"] == 3
    fs = check_script("#!/bin/bash\n#SBATCH -J md_run\n./p\n", result=DEMO)
    assert "sets no --time, so it gets the same default" in messages(fs)


def test_history_unknown_name_is_info():
    fs = check("./p\n", result=DEMO, script_name="never_ran.sh")
    assert fs == [{"severity": "info", "line": None, "message": "No past runs of 'never_ran' in the export."}]


# ---- CLI ----------------------------------------------------------------------------------------------------------
def test_cli_exit_codes_and_no_sacct(tmp_path):
    good = tmp_path / "good.sh"
    good.write_bytes("#!/bin/bash\n#SBATCH --time=10\n./p\n".encode())
    bad = tmp_path / "bad.sh"
    bad.write_bytes(b"#!/bin/bash\r\n#SBATCH --time=10\r\n./p\r\n")
    r = run("--check-script", str(good))
    assert r.returncode == 0 and "no problems found" in r.stdout
    r = run("--check-script", str(bad))
    assert r.returncode == 1 and "ERROR" in r.stdout and "DOS" in r.stdout


def test_cli_with_export_and_json(tmp_path):
    export = tmp_path / "jobs.txt"
    export.write_text(DEMO_SACCT)
    script = tmp_path / "param_sweep.sh"
    script.write_bytes("#!/bin/bash\n#SBATCH -c 4\n#SBATCH -t 04:00:00\n./p\n".encode())
    r = run(str(export), "--check-script", str(script), "--json")
    assert r.returncode == 0
    fs = json.loads(r.stdout)
    assert any("--cpus-per-task=2" in f["message"] for f in fs)


def test_cli_log_folder_checked_in_working_directory(tmp_path):
    script = tmp_path / "job.sh"
    script.write_bytes("#!/bin/bash\n#SBATCH --time=10\n#SBATCH -o logs/%j.out\n./p\n".encode())
    assert "'logs'" in run("--check-script", "job.sh", cwd=str(tmp_path)).stdout
    (tmp_path / "logs").mkdir()
    assert "no problems found" in run("--check-script", "job.sh", cwd=str(tmp_path)).stdout


def test_cli_missing_file():
    r = run("--check-script", "/no/such/job.sh")
    assert r.returncode != 0 and "cannot read" in r.stderr


# ---- web API ------------------------------------------------------------------------------------------------------
def test_api_static_and_with_history():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    import main
    client = TestClient(main.app)
    d = client.post("/api/check-script", json={"script": "#!/bin/bash\r\n./p\r\n"}).json()
    assert d["history"] is False and d["counts"]["error"] == 1 and d["findings"][0]["line"] == 1
    d = client.post("/api/check-script", json={"script": "#!/bin/bash\n#SBATCH -c 8\n#SBATCH -t 30\n./p\n",
                                               "text": DEMO_SACCT, "filename": "C:\\jobs\\param_sweep.sh"}).json()
    assert d["history"] is True and any("--cpus-per-task=2" in f["message"] for f in d["findings"])
    assert client.post("/api/check-script", json={"script": "  "}).status_code == 400
    page = open(os.path.join(ROOT, "frontend", "index.html"), encoding="utf-8").read()
    assert "checkScriptBtn" in page and "/api/check-script" in page
