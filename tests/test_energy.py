"""Energy and carbon estimates (Unreleased).

A model estimate in the style of Green Algorithms (Lannelongue, Grealey & Inouye, Adv. Sci. 2021), from what each
job was allocated, because Slurm's measured ConsumedEnergy on Kelvin2 (acct_gather_energy/ipmi, DCMI) is the whole
node's energy, shared with other users' jobs:
  energy = hours x (busy cores x W/core + idle cores x W/core x f + GPUs likewise + memory GB x W/GB) x PUE
  wasted = hours-weighted idle allocated cores and GPUs x their power x f x PUE   (f = idle_power_fraction)
  CO2e   = energy x grid intensity
Per job: energy_kwh, wasted_energy_kwh (None when neither CPU nor GPU usage was measured). Summary "energy": totals,
CO2e, car-km comparison, how many jobs had usage figures, and the model factors; None when no job had figures.
Every factor is a centre setting (--config)."""
import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "backend"))
import analysis as a  # noqa: E402
import clusterflow_cli as cli  # noqa: E402

KELVIN2 = os.path.join(ROOT, "data", "kelvin2", "energy_sacct.txt")
HDR = "JobID|JobName|User|Partition|State|Elapsed|AllocCPUS|TotalCPU|ReqMem|MaxRSS|AllocTRES|TRESUsageInAve\n"
CORE_K = 12 * 1.5 / 1000          # kWh per core-hour at the defaults
GPU_K = 300 * 1.5 / 1000          # kWh per GPU-hour
MEM_K = 0.3725 * 1.5 / 1000       # kWh per GB-hour


@pytest.fixture(autouse=True)
def reset():
    a.apply_settings({})
    yield
    a.apply_settings({})


def row(jid, el="01:00:00", cpus=8, tot="02:00:00", mem="8G", state="COMPLETED", tres="", ave="", user="ann",
        part="cpu"):
    return "%s|sim|%s|%s|%s|%s|%d|%s|%s|1G|%s|%s\n" % (jid, user, part, state, el, cpus, tot, mem, tres, ave)


def one(text):
    return a.analyze(HDR + text)


def test_defaults_and_settings():
    assert a.ENERGY_DEFAULTS == {"watts_per_core": 12.0, "watts_per_gb_memory": 0.3725, "watts_per_gpu": 300.0,
                                 "pue": 1.5, "grid_gco2_per_kwh": 130.0, "idle_power_fraction": 0.5}
    for k, v in a.ENERGY_DEFAULTS.items():
        assert a.DEFAULT_SETTINGS[k] == v
    assert a.load_settings("watts_per_gpu = 700\npue = 1.2\nidle_power_fraction = 1") == {
        "watts_per_gpu": 700.0, "pue": 1.2, "idle_power_fraction": 1.0}


@pytest.mark.parametrize("text", ["pue = 0.9", "idle_power_fraction = 1.5", "idle_power_fraction = -0.1",
                                  "watts_per_core = -1", "grid_gco2_per_kwh = lots", "watts_per_gpu = inf"])
def test_bad_energy_settings(text):
    with pytest.raises(ValueError) as e:
        a.load_settings("# ok\n" + text)
    assert str(e.value).startswith("line 2:")


def test_cpu_job_with_idle_cores():
    # 8 cores for 1 h, 2 core-hours used: 6 idle core-hours counted at half power; 8 GB memory
    j = one(row(1))["jobs"][0]
    full = 8 * CORE_K + 8 * MEM_K
    assert j["energy_kwh"] == pytest.approx(full - 6 * CORE_K * 0.5)
    assert j["wasted_energy_kwh"] == pytest.approx(6 * CORE_K * 0.5)


def test_busy_job_wastes_nothing():
    j = one(row(1, tot="08:00:00"))["jobs"][0]
    assert j["energy_kwh"] == pytest.approx(8 * CORE_K + 8 * MEM_K)
    assert j["wasted_energy_kwh"] == 0


def test_summary_totals_co2_and_car():
    e = one(row(1) + row(2, tot="08:00:00"))["summary"]["energy"]
    kwh = (8 * CORE_K + 8 * MEM_K - 3 * CORE_K) + (8 * CORE_K + 8 * MEM_K)
    assert e["energy_kwh"] == pytest.approx(kwh)
    assert e["co2_kg"] == pytest.approx(kwh * 0.130)
    assert e["car_km"] == pytest.approx(kwh * 0.130 / a.CAR_KG_CO2E_PER_KM)
    assert e["wasted_energy_kwh"] == pytest.approx(3 * CORE_K)
    assert e["wasted_co2_kg"] == pytest.approx(3 * CORE_K * 0.130)
    assert e["jobs"] == e["wasted_jobs"] == 2
    assert e["model"]["pue"] == 1.5


def test_settings_change_the_estimate():
    base = one(row(1))["jobs"][0]["energy_kwh"]
    a.apply_settings({"pue": 3.0})
    assert one(row(1))["jobs"][0]["energy_kwh"] == pytest.approx(base * 2)
    a.apply_settings({"idle_power_fraction": 1.0, "watts_per_gb_memory": 0})
    j = one(row(1))["jobs"][0]
    assert j["energy_kwh"] == pytest.approx(8 * CORE_K)          # idle cores at full power
    assert j["wasted_energy_kwh"] == pytest.approx(6 * CORE_K)
    a.apply_settings({"grid_gco2_per_kwh": 0})
    assert one(row(1))["summary"]["energy"]["co2_kg"] == 0


def test_unknown_usage_counts_cores_busy_and_no_waste():
    # no TotalCPU: energy assumes every allocated core was busy (Green Algorithms' default), waste is unknown
    j = one(row(1, tot=""))["jobs"][0]
    assert j["energy_kwh"] == pytest.approx(8 * CORE_K + 8 * MEM_K)
    assert j["wasted_energy_kwh"] is None
    e = one(row(1, tot=""))["summary"]["energy"]
    assert e["wasted_energy_kwh"] is None and e["wasted_co2_kg"] is None and e["wasted_jobs"] == 0


def test_nothing_shown_without_figures(tmp_path):
    text = "JobID|State|AllocCPUS\n1|COMPLETED|4\n"            # no Elapsed: no energy at all
    r = a.analyze(text)
    assert r["jobs"][0]["energy_kwh"] is None
    assert r["summary"]["energy"] is None
    out = cli.report(r, 5)
    assert "Estimated energy" not in out and "Idle allocations" not in out and "Energy model" not in out


def test_gpu_job_idle_gpus():
    # 4 GPUs at 20% for 2 h (6.4 idle GPU-hours) and 4 busy cores, 16 GB
    j = one(row(1, el="02:00:00", cpus=4, tot="08:00:00", mem="16G", tres="cpu=4,gres/gpu=4",
                ave="gres/gpuutil=80"))["jobs"][0]     # 20% per GPU: Slurm sums gpuutil over the 4 GPUs
    idle = 4 * 2 * 0.8 * GPU_K
    assert j["wasted_energy_kwh"] == pytest.approx(idle * 0.5)
    assert j["energy_kwh"] == pytest.approx((4 * CORE_K + 4 * GPU_K + 16 * MEM_K) * 2 - idle * 0.5)


def test_gpu_job_without_utilisation_counts_cores_only():
    j = one(row(1, cpus=4, tot="02:00:00", tres="cpu=4,gres/gpu=1"))["jobs"][0]
    assert j["energy_kwh"] == pytest.approx(4 * CORE_K + GPU_K + 8 * MEM_K - 2 * CORE_K * 0.5)
    assert j["wasted_energy_kwh"] == pytest.approx(2 * CORE_K * 0.5)   # GPU part unknown: a lower bound


def test_system_ended_job_is_not_waste():
    j = one(row(1, state="NODE_FAIL", tres="cpu=8,gres/gpu=1", ave="gres/gpuutil=0"))["jobs"][0]
    assert j["wasted_energy_kwh"] == 0
    assert j["energy_kwh"] > 0


def test_multi_node_memory_is_the_job_total():
    text = "JobID|State|Elapsed|AllocCPUS|NNodes|ReqMem|TotalCPU\n1|COMPLETED|01:00:00|8|2|16G|08:00:00\n"
    j = a.analyze(text)["jobs"][0]
    assert j["energy_kwh"] == pytest.approx(8 * CORE_K + 16 * MEM_K)


def test_report_lines():
    r = one(row(1) + row(2, tot=""))
    lines = cli.report(r, 5).splitlines()
    est = [l for l in lines if l.startswith("Estimated energy:")]
    assert est and "kWh" in est[0] and "kg CO2e" in est[0] and "petrol car" in est[0]
    idle = [l for l in lines if l.startswith("Idle allocations:")]
    assert idle and idle[0].endswith("that sat idle (1 of 2 jobs had usage figures)")
    assert any(l.startswith("Energy model:") and "Green Algorithms" in l and "PUE 1.5" in l for l in lines)
    # head lines come before the notes and the first blank line, so the HTML report puts them in its summary table
    assert lines.index(est[0]) < lines.index("")
    html = cli.html_report(r, 5)
    assert "<th>Estimated energy</th>" in html and "<th>Idle allocations</th>" in html


def test_qty_format():
    assert cli.qty(None) == "-"
    assert cli.qty(1234.5) == "1,234" or cli.qty(1234.5) == "1,235"
    assert cli.qty(12.34) == "12.3"
    assert cli.qty(0.4) == "0.40"
    assert cli.qty(0.001) == "<0.01"
    assert cli.qty(0) == "0.00"


def test_json_has_energy(capsys):
    assert cli.main(["--demo", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    e = data["summary"]["energy"]
    assert e["energy_kwh"] > e["wasted_energy_kwh"] > 0
    assert all("energy_kwh" in j and "wasted_energy_kwh" in j for j in data["jobs"])


def test_config_file_sets_energy(tmp_path, capsys):
    cfg = tmp_path / "centre.conf"
    cfg.write_text("watts_per_gpu = 700\ngrid_gco2_per_kwh = 200\n", encoding="utf-8")
    assert cli.main(["--demo", "--config", str(cfg)]) == 0
    out = capsys.readouterr().out
    assert "Centre settings:       grid_gco2_per_kwh=200.0, watts_per_gpu=700.0" in out
    assert "700 W/GPU" in out and "200 gCO2e/kWh" in out


def test_web_page_uses_text_content_only():
    page = open(os.path.join(ROOT, "frontend", "index.html"), encoding="utf-8").read()
    start = page.index("function renderEnergy(")
    body = page[start:page.index("function fmtWait(", start)]
    assert "innerHTML" not in body and "textContent" in body
    assert 'id="energyCard"' in page and 'id="idleEnergyCard"' in page


# ---- the real Kelvin2 export (1 Dec 2026): ConsumedEnergyRaw is the whole node's energy, never the job's ----

def kelvin2_with_total_cpu():
    """The Kelvin2 energy export with a TotalCPU column filled from each job's .batch TRESUsageInTot cpu=
    (the export left TotalCPU out; the batch step's cpu= is the same figure for these one-step jobs)."""
    lines = open(KELVIN2, encoding="utf-8").read().splitlines()
    head = lines[0].split("|")
    tres_i = head.index("TRESUsageInTot")
    cpu_of = {}
    for line in lines[1:]:
        v = line.split("|")
        if v[0].endswith(".batch"):
            cpu_of[v[0].split(".")[0]] = a._tres_cpu_text(v[tres_i]) or ""
    out = ["|".join(head + ["TotalCPU"])]
    for line in lines[1:]:
        v = line.split("|")
        out.append("|".join(v + [cpu_of.get(v[0].split(".")[0], "")]))
    return "\n".join(out) + "\n"


def test_kelvin2_export_as_captured():
    r = a.analyze(open(KELVIN2, encoding="utf-8").read())
    e = r["summary"]["energy"]
    assert e["jobs"] == len([j for j in r["jobs"] if j["elapsed_s"] is not None and j["alloc_cpus"]])
    assert e["energy_kwh"] > 0
    # no TotalCPU column: CPU waste unknown; but the idle H100 job's gres/gpuutil=0 (TRESUsageInTot) is measured,
    # so the idle-allocation figure is that GPU's energy (since the gpuutil-is-a-sum fix reads TRESUsageInTot)
    h100_idle = 180 / 3600 * GPU_K * 0.5
    assert e["wasted_energy_kwh"] == pytest.approx(h100_idle)
    out = cli.report(r, 5)
    assert "Estimated energy:" in out


def test_kelvin2_h100_job_is_not_charged_the_whole_node():
    jobs = {j["job_id"]: j for j in a.analyze(open(KELVIN2, encoding="utf-8").read())["jobs"]}
    h100 = jobs["11183515"]                           # 2 of 96 CPUs, 1 of 4 H100s, 4 GB, 180 s
    # its GPU sat idle (gres/gpuutil=0 measured), so it is counted at half power
    assert h100["energy_kwh"] == pytest.approx((2 * CORE_K + GPU_K + 4 * MEM_K) * 180 / 3600 - 180 / 3600 * GPU_K * 0.5)
    assert h100["wasted_energy_kwh"] == pytest.approx(180 / 3600 * GPU_K * 0.5)
    node_kwh = 702329 / 3.6e6                         # ConsumedEnergyRaw: the whole GPU node (~3.9 kW)
    assert h100["energy_kwh"] < node_kwh / 5
    assert jobs["11183509"]["energy_kwh"] is None     # cancelled before it started: 0 CPUs, no figures


def test_kelvin2_with_cpu_time_shows_the_idle_sleeper():
    r = a.analyze(kelvin2_with_total_cpu())
    jobs = {j["job_id"]: j for j in r["jobs"]}
    sleeper = jobs["11161551"]                        # 4 CPUs, 2 min, 0 s of CPU
    assert sleeper["wasted_energy_kwh"] == pytest.approx(4 * 120 / 3600 * CORE_K * 0.5)
    good = jobs["11161539"]                           # 2 CPUs busy for 3 min (5:58 of 6:00 core-minutes)
    assert good["wasted_energy_kwh"] == pytest.approx(2 / 3600 * CORE_K * 0.5)
    e = r["summary"]["energy"]
    assert 0 < e["wasted_energy_kwh"] < e["energy_kwh"]
    assert "Idle allocations:" in cli.report(r, 5)
