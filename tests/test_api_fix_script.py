"""POST /api/fix-script: the web version of --fix-script (built-in demo data: param_sweep has 12 runs)."""
import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import main  # noqa: E402
from clusterflow_cli import DEMO_SACCT  # noqa: E402

client = TestClient(main.app)
SCRIPT = "#!/bin/bash\n#SBATCH -J param_sweep\n#SBATCH -c 4\n#SBATCH --mem=8G\nrun\n"


def post(**body):
    return client.post("/api/fix-script", json=dict({"text": DEMO_SACCT, "script": SCRIPT}, **body))


def test_fixed_script_and_diff():
    r = post()
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "fixed" and d["name"] == "param_sweep" and d["runs"] == 12
    assert "#SBATCH --cpus-per-task=2\n" in d["script"] and "#SBATCH --mem=1350M\n" in d["script"]
    assert "#SBATCH --time=00:30:00\n" in d["script"]
    assert any(line.startswith("+#SBATCH --mem=1350M") for line in d["diff"])
    assert d["out_name"] == "job.clusterflow.sh"


def test_name_from_filename_and_no_profile():
    d = post(script="#!/bin/bash\nrun\n", filename="C:\\Users\\me\\never_ran.sh").json()
    assert d["status"] == "no_profile" and d["name"] == "never_ran" and d["script"] is None


def test_well_sized():
    assert post(script="#!/bin/bash\n#SBATCH --job-name=md_run\n").json()["status"] == "well_sized"


def test_bad_input():
    assert post(script="   ").status_code == 400
    assert post(text="").status_code == 400
    assert post(script="x" * (1024 * 1024 + 1)).status_code == 413


def test_page_has_fix_script_panel_without_innerhtml():
    page = client.get("/").text
    assert 'id="fixScriptBtn"' in page and "/api/fix-script" in page and "Right-size a job script" in page
    panel_js = page[page.index("// Right-size a job script"):page.index("// HTML report button")]
    assert "innerHTML" not in panel_js and "textContent" in panel_js
