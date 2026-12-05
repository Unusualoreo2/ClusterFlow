import os
import posixpath
import sys
import argparse
import subprocess
import shutil
import json
import csv
import copy
import html
import re
import difflib
import codecs
import io
import math

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analysis import analyze
from analysis import analyze_by_user
from analysis import load_settings
from analysis import apply_settings
from analysis import SETTINGS
from analysis import analyze_live, LIVE_SACCT_FORMAT, LIVE_SSTAT_FORMAT
from analysis import _slurm_time


JOB_IDS = re.compile(r"^[0-9]+(_[0-9]+)?(,[0-9]+(_[0-9]+)?)*$")


def sacct_command(days, all_users=False, jobs=None):
    """sacct for the last N days, or for specific jobs (--job): sacct ignores the default time window with -j."""
    when = ["-j", jobs] if jobs else ["-S", "now-%ddays" % days]
    cmd = ["sacct", "-P", "--units=M"] + when + [
            "--format=JobID,JobName,User,Partition,State,ExitCode,Submit,Eligible,Start,Elapsed,Timelimit,AllocCPUS,TotalCPU,ReqMem,MaxRSS,AllocTRES,TRESUsageInAve,TRESUsageInTot"]
    if all_users:
        cmd.append("-a")
    return cmd


def decode_export(raw, label="the input"):
    """Bytes of an export -> text. Handles UTF-8 (with or without BOM), UTF-16 (what Windows PowerShell's '>' writes)
    and Latin-1 (user names with accents on old systems). Binary data is refused with a clear message."""
    if raw[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        return raw.decode("utf-16")
    if raw[:3] == codecs.BOM_UTF8:
        raw = raw[3:]
    if b"\x00" in raw:
        if raw[:200].count(b"\x00") > 20 and (raw[1:2] == b"\x00" or raw[0:1] == b"\x00"):
            try:
                return raw.decode("utf-16-le" if raw[1:2] == b"\x00" else "utf-16-be")
            except UnicodeDecodeError:
                pass
        raise ValueError("%s is not a text file (binary data). Export it with: sacct -P ... > jobs.txt" % label)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def read_export_file(path):
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return decode_export(raw, path)
    except ValueError as e:
        fail(str(e))


def read_input(args):
    if args.file is not None and args.days is None and not args.job:
        if args.file == "-":
            try:
                return decode_export(sys.stdin.buffer.read(), "standard input")
            except ValueError as e:
                fail(str(e))
        else:
            try:
                return read_export_file(args.file)
            except FileNotFoundError:
                fail("File not found: " + args.file)
    else:
        cmd = sacct_command(args.days or 7, args.all_users, args.job)
        if shutil.which("sacct") is None:
            fail("sacct not found: run this on a Slurm login node, or pass an exported file.")
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        if result.returncode != 0:
            fail("sacct failed: " + result.stderr.strip())
        return result.stdout


_SBATCH_OPTION = re.compile(r"^(\s*#SBATCH\s+)(--cpus-per-task|--mem-per-cpu|--mem-per-gpu|--mem|--time|--gpus|-c|-t|-G)(=|\s+)(\S+)(.*?)(\r?\n)?$")
_SBATCH_KEY = {"--cpus-per-task": "cpus-per-task", "-c": "cpus-per-task", "--mem": "mem", "--mem-per-cpu": "mem", "--mem-per-gpu": "mem",
               "--time": "time", "-t": "time", "--gpus": "gpus", "-G": "gpus"}
_SBATCH_GRES = re.compile(r"^(\s*#SBATCH\s+--gres(?:=|\s+))(\S+)(.*?)(\r?\n)?$")


def _gres_with_gpus(value, n):
    """Set the GPU count in a --gres value, keeping the GPU type and other resources ('gpu:h100:4,tmp:10G' -> 'gpu:h100:N')."""
    items = value.split(",")
    for k, item in enumerate(items):
        bind = ""
        if "(" in item:                                  # socket binding, e.g. gpu:a100:2(S:0-1): keep it as is
            item, bind = item[:item.index("(")], item[item.index("("):]
        parts = item.split(":")
        if parts[0] != "gpu":
            continue
        if len(parts) == 1 or (len(parts) == 2 and not parts[1].isdigit()):
            parts.append(str(n))                       # gpu or gpu:type (one GPU) -> add the count
        else:
            parts[-1] = str(n)
        items[k] = ":".join(parts) + bind
    return ",".join(items)


def script_job_name(script_text, path):
    """Job name from '#SBATCH --job-name=X' / '-J X' in a job script, else the file name without extension."""
    for line in script_text.splitlines():
        m = re.match(r"\s*#SBATCH\s+(?:--job-name(?:=|\s+)|-J\s*)(\S+)", line)
        if m:
            return m.group(1).strip("\"'")
    return os.path.splitext(os.path.basename(path))[0]


def fix_script(script_text, sbatch_lines):
    """Apply paste-ready '#SBATCH --key=value' lines to a job script.
    Existing --cpus-per-task/-c, --mem/--mem-per-cpu, --time/-t and --gpus/-G lines are rewritten in place (keeping any trailing
    comment); a GPU count in --gres=gpu[:type]:N is changed there instead of adding --gpus (the type is kept);
    a --mem-per-cpu line becomes --mem, since Slurm rejects both together. Settings the script lacks are
    added after its last #SBATCH line (or after the shebang). Returns (new_text, [(old_line or None, new_line)])."""
    wanted = {}
    for line in sbatch_lines:
        key, value = line[len("#SBATCH --"):].split("=", 1)
        wanted[key] = value
    lines = script_text.splitlines(True)
    changes, seen, last_sbatch = [], set(), None
    for i, line in enumerate(lines):
        if re.match(r"\s*#SBATCH\s", line):
            last_sbatch = i
        g = _SBATCH_GRES.match(line)
        if g and "gpus" in wanted and any(i.split(":")[0] == "gpu" for i in g.group(2).split(",")):
            new = "%s%s%s%s" % (g.group(1), _gres_with_gpus(g.group(2), wanted["gpus"]), g.group(3), g.group(4) or "")
            seen.add("gpus")
            if new != line:
                lines[i] = new
                changes.append((line.rstrip("\r\n"), new.rstrip("\r\n")))
            continue
        m = _SBATCH_OPTION.match(line)
        if not m or _SBATCH_KEY[m.group(2)] not in wanted:
            continue
        key = _SBATCH_KEY[m.group(2)]
        value = wanted[key]
        if key == "gpus" and ":" in m.group(4):          # --gpus=a100:4: keep the GPU type
            value = m.group(4).rsplit(":", 1)[0] + ":" + value
        new = "%s--%s=%s%s%s" % (m.group(1), key, value, m.group(5), m.group(6) or "")
        seen.add(key)
        if new != line:
            lines[i] = new
            changes.append((line.rstrip("\r\n"), new.rstrip("\r\n")))
    missing = ["#SBATCH --%s=%s\n" % (k, v) for k, v in wanted.items() if k not in seen]
    if missing:
        if last_sbatch is not None:
            at = last_sbatch + 1
        else:
            at = 1 if lines and lines[0].startswith("#!") else 0
        if at > 0 and not lines[at - 1].endswith("\n"):
            lines[at - 1] += "\n"
        lines[at:at] = missing
        changes += [(None, m.rstrip("\n")) for m in missing]
    return "".join(lines), changes


def plan_fix_script(result, script, script_name="job.sh", user=None):
    """Apply the typical-job advice for a job script (no file access; used by the CLI and the web API).
    Returns {"name", "status": "fixed" | "no_profile" | "well_sized" | "ambiguous", "runs", "message", "recommendations",
    "script" (new text, fixed only), "diff" (unified diff lines), "warnings"}."""
    import difflib
    name = script_job_name(script, script_name)
    profiles = [p for p in result["summary"].get("profiles", []) if p["name"] == name]
    if user:
        profiles = [p for p in profiles if p["user"] == user] or profiles
    plan = {"name": name, "runs": 0, "recommendations": [], "script": None, "diff": [], "warnings": []}
    users = sorted(set(p["user"] for p in profiles))
    if len(users) > 1:
        # Never size one person's script from someone else's runs
        plan.update(status="ambiguous", message="Several users run jobs named '%s' (%s): choose whose runs to use "
                                                "(export one user's jobs, sacct -u USER, or set \"user\" in the web API)."
                                                % (name, ", ".join(users)))
        return plan
    if not profiles:
        runs = sum(1 for j in result["jobs"] if j.get("name") == name and j["state"].startswith("COMPLETED"))
        plan.update(status="no_profile", runs=runs,
                    message="No typical-job advice for '%s' yet: it needs at least %d completed runs with that "
                            "job name (found %d)." % (name, SETTINGS["min_runs"], runs))
        return plan
    p = profiles[0]
    plan.update(runs=p["runs"], recommendations=list(p["recommendations"]))
    if not p["sbatch"]:
        plan.update(status="well_sized", message="'%s' (%d runs) is already well sized." % (name, p["runs"]))
        return plan
    plan["warnings"].extend(p.get("caveats", []))
    sbatch = list(p["sbatch"])
    sbatch_opts = re.findall(r"(?m)^\s*#SBATCH\s+(--ntasks(?:-per-node)?|-n|--gpus-per-node|--gpus-per-task|"
                             r"--gpus-per-socket)\b", script)
    if any(o in ("--ntasks", "--ntasks-per-node", "-n") for o in sbatch_opts) and any(
            s.startswith("#SBATCH --cpus-per-task") for s in sbatch):
        sbatch = [s for s in sbatch if not s.startswith("#SBATCH --cpus-per-task")]
        plan["warnings"].append("The script sets --ntasks: CPUs are per task there, so the --cpus-per-task advice "
                                "was left out. Lower --ntasks by hand if the tasks are mostly idle.")
    if any(o.startswith("--gpus-per-") for o in sbatch_opts) and any(s.startswith("#SBATCH --gpus=") for s in sbatch):
        sbatch = [s for s in sbatch if not s.startswith("#SBATCH --gpus=")]
        plan["warnings"].append("The script asks for GPUs per node/task/socket: the --gpus advice (a job total) was "
                                "left out. Lower that setting by hand if the GPUs are mostly idle.")
    if not sbatch:
        plan.update(status="well_sized", message="'%s' (%d runs): nothing ClusterFlow can safely change in this "
                                                 "script." % (name, p["runs"]))
        return plan
    new_text, _ = fix_script(script, sbatch)
    base, ext = os.path.splitext(script_name)
    out_name = base + ".clusterflow" + (ext or ".sh")
    plan.update(status="fixed", script=new_text, out_name=out_name,
                message="Job script for '%s', sized from %d runs." % (name, p["runs"]),
                diff=list(difflib.unified_diff(script.splitlines(), new_text.splitlines(), script_name, out_name,
                                               lineterm="")))
    fixed_threads = re.findall(r"\b((?:OMP|MKL|OPENBLAS)_NUM_THREADS=\d+)", script)
    if fixed_threads and any(line.startswith("#SBATCH --cpus-per-task") for line in sbatch):
        plan["warnings"].append("The script sets %s itself; use $SLURM_CPUS_PER_TASK instead so the thread count "
                                "follows the new --cpus-per-task." % ", ".join(sorted(set(fixed_threads))))
    return plan


def fix_script_report(result, script_path, user=None):
    """Write <script>.clusterflow.sh with the typical-job advice applied; return the text to print."""
    try:
        with open(script_path, "r", encoding="utf-8-sig") as f:
            script = f.read()
    except OSError as e:
        fail("cannot read %s: %s" % (script_path, e))
    plan = plan_fix_script(result, script, script_path, user)
    if plan["status"] != "fixed":
        return plan["message"] + " %s is unchanged." % script_path
    try:
        with open(plan["out_name"], "w", encoding="utf-8") as f:
            f.write(plan["script"])
    except OSError as e:
        fail("cannot write %s: %s" % (plan["out_name"], e))
    lines = ["Job script for '%s', sized from %d runs:" % (plan["name"], plan["runs"])]
    lines += ["  - " + r for r in plan["recommendations"]]
    lines += ["", "Wrote %s (your original is unchanged):" % plan["out_name"], ""] + plan["diff"]
    for w in plan["warnings"]:
        lines += ["", "Check: " + w]
    return "\n".join(lines)


def _run(cmd):
    """Run a Slurm command; (stdout, stderr, returncode). Python 3.6 compatible."""
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    return r.stdout, r.stderr, r.returncode


def live_input(all_users=False):
    """(sacct text, sstat text) for running jobs, or (None, None) if there are none."""
    for tool in ("squeue", "sacct", "sstat"):
        if shutil.which(tool) is None:
            fail("%s not found: --live must run on a Slurm login node." % tool)
    q = ["squeue", "-h", "-t", "R", "-o", "%i"] + ([] if all_users else ["-u", os.environ.get("USER", "")])
    out, err, code = _run(q)
    if code != 0:
        fail("squeue failed: " + err.strip())
    ids = ",".join(sorted(set(out.split())))
    if not ids:
        return None, None
    sacct, err, code = _run(["sacct", "-P", "--units=M", "-j", ids, "--format=" + LIVE_SACCT_FORMAT])
    if code != 0:
        fail("sacct failed: " + err.strip())
    # sstat complains about jobs whose steps have just ended; what it does print is still valid
    sstat, _, _ = _run(["sstat", "-a", "-P", "-j", ids, "--format=" + LIVE_SSTAT_FORMAT])
    return sacct, sstat


def live_report(jobs, after_min):
    """Text report for analyze_live() output."""
    if not jobs:
        return "No running jobs."
    def pct(v):
        return "-" if v is None else "%.0f%%" % v
    lines = ["Running jobs: %d (usage so far; jobs under %d min are not judged)" % (len(jobs), after_min), "",
             "  %-14s %-18s %9s %5s %5s %5s" % ("JOBID", "NAME", "ELAPSED", "CPUS", "CPU", "MEM")]
    for j in jobs:
        lines.append("  %-14s %-18s %9s %5d %5s %5s" % (j["job_id"], (j["name"] or "")[:18],
                     _hms_text(j["elapsed_s"]), j["cpus"], pct(j["cpu_efficiency"]), pct(j["memory_efficiency"])))
        lines += ["      - " + a for a in j["advice"]]
    return "\n".join(lines)


def _hms_text(seconds):
    seconds = int(seconds or 0)
    h, rest = divmod(seconds, 3600)
    return "%d:%02d:%02d" % (h, rest // 60, rest % 60)


def fail(msg):
    print("clusterflow: " + msg, file=sys.stderr)
    sys.exit(2)


def _finite_float(value):
    """argparse type: a finite number ('nan' and 'inf' would print NaN/Infinity into --json)."""
    try:
        v = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("'%s' is not a number" % value)
    if not math.isfinite(v):
        raise argparse.ArgumentTypeError("'%s' is not a finite number" % value)
    return v


def _int_at_least(low):
    """argparse type: a whole number >= low."""
    def check(value):
        try:
            v = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError("'%s' is not a whole number" % value)
        if v < low:
            raise argparse.ArgumentTypeError("must be %d or more (got %s)" % (low, value))
        return v
    return check


def _safe_console():
    """On an ASCII-only console (Python 3.6 with LANG=C) print '?' for characters such as '£' instead of crashing."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        enc = getattr(stream, "encoding", None)
        if not enc or not hasattr(stream, "buffer"):
            continue
        try:
            if codecs.lookup(enc).name.startswith("utf-") or getattr(stream, "errors", None) == "replace":
                continue
        except LookupError:
            pass
        stream.flush()
        setattr(sys, name, io.TextIOWrapper(stream.detach(), encoding=enc if _known(enc) else "ascii",
                                            errors="replace", line_buffering=True))


def _known(enc):
    try:
        codecs.lookup(enc)
        return True
    except LookupError:
        return False


def fmt_wait(s):
    """Seconds -> short human text: None '-', under 60 s '<1m', '30m', '1h 05m', '1d 02h'."""
    if s is None:
        return "-"
    s = int(s)
    if s < 60:
        return "<1m"
    if s < 3600:
        return "%dm" % (s // 60)
    if s < 86400:
        return "%dh %02dm" % (s // 3600, (s % 3600) // 60)
    return "%dd %02dh" % (s // 86400, (s % 86400) // 3600)


def num(v, decimals=1):
    """Number with thousands separators: 195693.24 -> '195,693.2'; None -> '-'."""
    return "-" if v is None else "{:,.{}f}".format(v, decimals)


VERSION = "1.2.0"

FIX_CATEGORIES = [
    ("request fewer CPUs", lambda r: "--cpus-per-task=" in r),
    ("request less memory", lambda r: r.startswith("Memory efficiency is")),
    ("request a shorter time limit", lambda r: r.startswith("Only ") and "time limit" in r),
    ("request fewer GPUs or check GPU use", lambda r: r.startswith("GPU utilisation is")),
    ("ran out of memory", lambda r: r.startswith("Job ran out of memory")),
    ("hit the time limit", lambda r: r.startswith("Job hit its time limit")),
    ("close to the memory limit", lambda r: r.startswith("Peak memory is")),
    ("mostly waited instead of computing", lambda r: r.startswith("CPU was busy only")),
]


def _demo_sacct():
    """Made-up sample for `--demo`: small, but shows every kind of finding."""
    def job(jid, name, user, part, state, day, wait_min, el, tl, cpus, tot, req, rss, tres="", util=""):
        submit = "2026-11-%02dT09:00:00" % day
        start = "2026-11-%02dT%02d:%02d:00" % (day, 9 + wait_min // 60, wait_min % 60)
        alloc = tres or "billing=%d,cpu=%d,mem=%s,node=1" % (cpus, cpus, req)
        return ("%s|%s|%s|%s|%s|%s|%s|%s|%s|%d|%s|%s||%s|\n"
                % (jid, name, user, part, state, submit, start, el, tl, cpus, tot, req, alloc)
                + "%s.batch|batch|||%s||%s|%s||%d|%s||%s||%s\n" % (jid, state, start, el, cpus, tot, rss, util))

    rows = ["JobID|JobName|User|Partition|State|Submit|Start|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS"
            "|AllocTRES|TRESUsageInAve\n"]
    for i in range(8):
        rows.append(job(4471201 + i, "cfd_mesh", "amurphy", "compute", "COMPLETED", 16 + i % 5, 10 + 25 * i,
                        "03:00:00", "12:00:00", 32, "1-%02d:00:00" % (4 + i % 5), "64G", "%dM" % (9000 + 400 * i)))
    for i in range(4):
        rows.append(job(4471301 + i, "md_run", "jkelly", "compute", "COMPLETED", 16 + i, 60 * i,
                        "11:30:00", "12:00:00", 16, "7-00:00:00", "32G", "31000M"))
    for i in range(2):
        rows.append(job(4471305 + i, "md_run", "jkelly", "compute", "TIMEOUT", 19 + i, 200,
                        "12:00:00", "12:00:00", 16, "7-08:00:00", "32G", "30000M"))
    for i in range(3):
        rows.append(job(4471401 + i, "genome_align", "sdoyle", "himem", "OUT_OF_MEMORY", 17 + i, 30,
                        "00:40:00", "04:00:00", 8, "05:00:00", "16G", "16384M"))
    for i in range(3):
        rows.append(job(4471501 + i, "train_net", "ocallaghan", "gpu", "COMPLETED", 16 + 2 * i, 240,
                        "06:00:00", "08:00:00", 8, "40:00:00", "64G", "50000M",
                        tres="billing=8,cpu=8,gres/gpu=4,mem=64G,node=1",
                        util="cpu=40:00:00,gres/gpuutil=72,mem=50000M"))
    for i in range(12):
        rows.append(job("4472000_%d" % (i + 1), "param_sweep", "rbrennan", "compute", "COMPLETED", 18, 5 * i,
                        "00:20:00", "04:00:00", 4, "00:25:00", "8G", "900M"))
    return "".join(rows)


DEMO_SACCT = _demo_sacct()


def _impact(label, jobs):
    """' (N unit)' for categories with a natural unit, else ''."""
    if label == "request fewer CPUs":
        return " (%s core-hours wasted)" % num(sum(j.get("wasted_core_hours") or 0 for j in jobs))
    if label == "request less memory":
        gbh = sum((j["req_mem_mb"] - j["max_rss_mb"]) / 1024.0 * (j.get("elapsed_s") or 0) / 3600.0
                  * (j.get("nodes") or 1)  # req_mem_mb and max_rss_mb are per node
                  for j in jobs if j.get("req_mem_mb") and j.get("max_rss_mb") is not None)
        return " (%s GB-hours of memory unused)" % num(gbh)
    if label == "request fewer GPUs or check GPU use":
        idle = sum((j.get("gpu_hours") or 0) * (1 - j["gpu_utilization"] / 100.0)
                   for j in jobs if j.get("gpu_utilization") is not None)
        return " (%s GPU-hours idle)" % num(idle)
    return ""


def fix_first(jobs):
    """Lines like '2 jobs: request fewer CPUs', most common first (ties keep FIX_CATEGORIES order)."""
    counts = []
    for label, match in FIX_CATEGORIES:
        hit = [j for j in jobs if any(match(r) for r in j["recommendations"])]
        n = len(hit)
        if n:
            counts.append((n, label + _impact(label, hit)))
    counts.sort(key=lambda c: -c[0])
    return ["  %s %s: %s" % (num(n, 0), "job" if n == 1 else "jobs", label) for n, label in counts]


def pct(v):
    return "-" if v is None else "%d%%" % round(v)


def _group_table(title, groups, limit=None):
    """Group table; with a limit, only the first `limit` groups (they arrive sorted by waste)."""
    if limit is not None and len(groups) > limit:
        title = "%s (%d, showing %d)" % (title, len(groups), limit)
        groups = groups[:limit]
    lines = [title, "  %-16s %5s %6s %6s %9s" % ("NAME", "JOBS", "CPU", "MEM", "WASTED")]
    for g in groups:
        lines.append("  %-16s %5d %6s %6s %9.1f" % (
            g["name"], g["job_count"], pct(g["avg_cpu_efficiency"]),
            pct(g["avg_memory_efficiency"]), g["wasted_core_hours"]))
    lines.append("")
    return lines


def qty(v):
    """Energy, CO2e or distance for the report: fewer decimals for bigger values; '<0.01' for tiny ones."""
    if v is None:
        return "-"
    if v >= 100:
        return num(v, 0)
    if v >= 10:
        return num(v, 1)
    if 0 < v < 0.005:
        return "<0.01"
    return num(v, 2)


def energy_lines(energy, gpus=False):
    """Report lines for the summary's energy estimate (nothing when there are no figures); gpus: any GPU jobs."""
    if not energy:
        return []
    lines = ["Estimated energy:      %s kWh (%s kg CO2e, like driving %s km in an average petrol car)"
             % (qty(energy["energy_kwh"]), qty(energy["co2_kg"]), qty(energy["car_km"]))]
    if energy["wasted_energy_kwh"] is not None:
        share = ("" if energy["wasted_jobs"] == energy["jobs"]
                 else " (%s of %s jobs had usage figures)" % (num(energy["wasted_jobs"], 0), num(energy["jobs"], 0)))
        lines.append("Idle allocations:      %s kWh (%s kg CO2e) drawn by allocated %s that sat idle%s"
                     % (qty(energy["wasted_energy_kwh"]), qty(energy["wasted_co2_kg"]),
                        "cores and GPUs" if gpus else "cores", share))
    m = energy["model"]
    lines.append("Energy model:          estimate from what jobs were allocated, not metered (Green Algorithms "
                 "method: %g W/core%s, idle at %d%% power, PUE %g, %g gCO2e/kWh)"
                 % (m["watts_per_core"], ", %g W/GPU" % m["watts_per_gpu"] if gpus else "",
                    round(100 * m["idle_power_fraction"]), m["pue"], m["grid_gco2_per_kwh"]))
    return lines


def report(result, top):
    """Plain-text report: summary, optional group tables, top jobs by waste."""
    summary = result["summary"]
    skipped = result.get("skipped", 0)
    head = "ClusterFlow report: %s %s analysed" % (num(summary["job_count"], 0), "job" if summary["job_count"] == 1 else "jobs")
    if skipped > 0:
        head += " (%d running/pending skipped)" % skipped
    lines = [
        head,
        "Avg CPU efficiency:    %s" % pct(summary["avg_cpu_efficiency"]),
        "Avg memory efficiency: %s" % pct(summary["avg_memory_efficiency"]),
        "Wasted core-hours:     %s" % ("-" if summary["total_wasted_core_hours"] is None
                                        else num(summary["total_wasted_core_hours"])),
    ]
    if result.get("cluster"):
        c = result["cluster"]
        lines.insert(3, "Cluster average:       CPU %s, memory %s (%d users)"
                     % (pct(c["avg_cpu_efficiency"]), pct(c["avg_memory_efficiency"]), c["users"]))
    if summary.get("avg_wait_s") is not None:
        lines.append("Avg queue wait:        %s" % fmt_wait(summary["avg_wait_s"]))
        lines.append("Max queue wait:        %s" % fmt_wait(summary["max_wait_s"]))
        if summary.get("wait_from") == "Eligible":
            lines.append("Queue wait from:      eligible time (holds and dependencies not counted)")
        else:
            lines.append("Queue wait from:      submit time (export Eligible to leave out holds and dependencies)")
    if summary.get("gpu_job_count"):
        lines.append("GPU jobs:              %s" % num(summary["gpu_job_count"], 0))
        lines.append("GPU-hours:             %s" % ("-" if summary["total_gpu_hours"] is None
                                                    else num(summary["total_gpu_hours"])))
        lines.append("Avg GPU utilisation:   %s" % pct(summary["avg_gpu_utilization"]))
    cost = result.get("cost")
    if cost:
        cur = cost["currency"]
        if cost["wasted_cpu_cost"] is not None:
            lines.append("Cost of wasted CPU time:  %s (at %s per core-hour)"
                         % (_money(cur, cost["wasted_cpu_cost"]), _rate(cur, cost["cpu_rate"])))
        if cost["idle_gpu_cost"] is not None:
            lines.append("Cost of idle GPU time:    %s (at %s per GPU-hour)"
                         % (_money(cur, cost["idle_gpu_cost"]), _rate(cur, cost["gpu_rate"])))
    lines += energy_lines(summary.get("energy"), bool(summary.get("gpu_job_count")))
    if result.get("settings"):
        lines.append("Centre settings:       " + ", ".join("%s=%s" % (k, result["settings"][k])
                                                       for k in sorted(result["settings"])))
    oc = summary.get("outcomes")
    if oc and oc["completed"] < summary["job_count"]:
        parts = [(oc[k], label) for k, label in (("completed", "completed"), ("failed", "failed"),
                 ("cancelled", "cancelled"), ("out_of_memory", "out of memory"), ("timeout", "timed out"),
                 ("system", "ended by system"), ("other", "other"))]
        lines.append("Job outcomes:          " + ", ".join("%d %s" % (n, label) for n, label in parts if n))
    codes = summary.get("top_exit_codes")
    if codes:
        lines.append("Failed exit codes:     " + ", ".join("%d (%d %s)" % (c, n, "job" if n == 1 else "jobs")
                                                         for c, n in codes))
    dq = summary.get("data_quality")
    if dq and dq["jobs"]:
        lines.append("Usable figures:        CPU %d%%, memory %d%%, time %d%% of jobs" % (
            round(100.0 * dq["cpu"] / dq["jobs"]), round(100.0 * dq["memory"] / dq["jobs"]),
            round(100.0 * dq["time"] / dq["jobs"])))
    for w in result.get("warnings", []):
        lines.append("Note: " + w)
    lines.append("")
    fixes = fix_first(result["jobs"])
    if fixes:
        lines += ["What to fix first"] + fixes + [""]
    if summary.get("by_user"):
        lines += _group_table("By user", summary["by_user"], top)
    if summary.get("by_partition"):
        lines += _group_table("By partition", summary["by_partition"], top)
    causes = summary.get("failure_causes")
    if causes:
        lines.append("Why jobs did not finish (likely causes, from sacct only):")
        for g in causes[:5]:
            lines.append("  %d x %s: %s" % (g["count"], g["title"], g["advice"]))
            lines.append("      e.g. job %s" % ", ".join(g["examples"]))
        lines.append("")
    trend = summary.get("trend") or {"period": None, "rows": []}
    if len(trend["rows"]) >= 2:
        lines += _group_table("Trend by %s" % trend["period"], trend["rows"])
    bands = summary.get("wait_by_limit") or []
    if len(bands) >= 2:
        lines.append("Queue wait by time limit")
        for b in bands:
            lines.append("  %-12s %8s %-4s  median %-8s 90%% within %s" % (b["label"], num(b["jobs"], 0), "job" if b["jobs"] == 1 else "jobs",
                                                     fmt_wait(b["median_wait_s"]), fmt_wait(b["p90_wait_s"])))
        if bands[-1]["p90_wait_s"] > bands[0]["p90_wait_s"]:
            lines.append("  Longer limits waited longer here (90% mark): shorter limits can start sooner via Slurm backfill. Not a promise.")
        else:
            lines.append("  Waits did not grow with the time limit on this data.")
        lines.append("")
    rb = summary.get("request_bands") or {}
    if rb.get("memory") or rb.get("cpus"):
        lines.append("How much of a request jobs here actually use (a baseline for a new job)")
        for key, title in (("memory", "Memory asked"), ("cpus", "Cores asked")):
            rows = rb.get(key) or []
            if not rows:
                continue
            lines.append("  %-14s %7s   %-12s %-16s%s" % (title, "jobs", "median used", "90% used under",
                                                          "  out of memory" if key == "memory" else ""))
            for r in rows:
                lines.append("  %-14s %7s   %10.0f%%  %14.0f%%%s" % (
                    r["label"], num(r["jobs"], 0), r["median_used_pct"], r["p90_used_pct"],
                    "  %12.2f%%" % r["oom_pct"] if r["oom_pct"] is not None else ""))
        lines.append("")
    profiles = [p for p in summary.get("profiles", []) if p["recommendations"]][:max(0, top)]
    if profiles:
        lines.append("Typical jobs (sized from repeated runs)")
        for p in profiles:
            lines.append("  %s / %s (%d runs)" % (p["user"] or "-", p["name"], p["runs"]))
            for rec in p["recommendations"]:
                lines.append("    - " + rec)
            for note in p.get("caveats", []):
                lines.append("    Note: " + note)
            if p.get("sbatch"):
                lines.append("    Paste into your job script:")
                for s in p["sbatch"]:
                    lines.append("      " + s)
        if any(p.get("sbatch") for p in profiles):
            lines.append("  Or let ClusterFlow edit a copy: python3 clusterflow.py --fix-script your_job.sh")
        lines.append("")
    arrays = summary.get("arrays", [])
    if arrays:
        shown = arrays[:max(0, top)]
        title = "Job arrays (%d)" % len(arrays)
        if len(shown) < len(arrays):
            title = "Job arrays (%d, showing %d)" % (len(arrays), len(shown))
        lines.append(title)
        for r in shown:
            states = ", ".join("%d %s" % (n, s) for s, n in sorted(r["states"].items(), key=lambda kv: (-kv[1], kv[0])))
            lines.append("  %s  %s  %d tasks (%s)  CPU %s  MEM %s  WASTED %.1f" % (
                r["array_id"], r["name"], r["task_count"], states, pct(r["avg_cpu_efficiency"]),
                pct(r["avg_memory_efficiency"]), r["wasted_core_hours"] or 0))
            for rec in r["recommendations"]:
                lines.append("    - " + rec)
        lines.append("")

    jobs = sorted(result["jobs"], key=lambda j: -(j["wasted_core_hours"] or 0))[:max(0, top)]
    lines.append("Top %d %s by wasted core-hours" % (len(jobs), "job" if len(jobs) == 1 else "jobs"))
    for j in jobs:
        wasted = "-" if j["wasted_core_hours"] is None else "%.1f" % j["wasted_core_hours"]
        lines.append("  %s  %s  CPU %s  MEM %s  TIME %s  WASTED %s" % (
            j["job_id"], j["name"] or "-", pct(j["cpu_efficiency"]), pct(j["memory_efficiency"]),
            pct(j["time_used"]), wasted))
        for rec in j["recommendations"]:
            lines.append("    - " + rec)
    if result.get("comparison"):
        lines += [""] + comparison_lines(result["comparison"])
    return "\n".join(lines)


def html_report(result, top, banner=None):
    """Return a complete self-contained HTML page for the report."""
    text = report(result, top)
    lines = text.split("\n")
    
    # Extract header lines before first empty line
    head_lines = []
    i = 0
    while i < len(lines) and lines[i].strip():
        head_lines.append(lines[i])
        i += 1
    
    # Build the head section
    head = []
    summary_rows = []
    
    for line in head_lines:
        if line.startswith("Note: "):
            head.append('<p class="note">%s</p>' % html.escape(line[6:]))
        elif ":" in line and not line.startswith("ClusterFlow report:"):
            label, value = line.split(":", 1)
            summary_rows.append('<tr><th>%s</th><td>%s</td></tr>' % (html.escape(label.strip()), html.escape(value.strip())))
        else:
            head.append('<h1>%s</h1>' % html.escape(line))
    
    # Add banner if provided
    if banner:
        head.insert(0, '<p class="banner">%s</p>' % html.escape(banner))
    
    # Build fixes section
    fixes = fix_first(result["jobs"])
    fixes_html = ""
    if fixes:
        fixes_html = '<h2>What to fix first</h2><ul class="fix-first">'
        for fix in fixes:
            fixes_html += '<li>%s</li>' % html.escape(fix.strip())
        fixes_html += '</ul>'
    
    # Build details section
    rest = lines[i + 1:]
    if rest and rest[0] == "What to fix first":
        end = rest.index("") if "" in rest else len(rest)
        rest = rest[end + 1:]
    details_lines = rest
    
    details_html = ""
    if details_lines:
        details_html = '<h2>Details</h2><pre>%s</pre>' % html.escape("\n".join(details_lines))
    
    # Build the complete HTML page
    html_content = ("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>ClusterFlow report</title>
<style>
body { font-family: system-ui, sans-serif; max-width: 60rem; margin: 2rem auto; padding: 0 1rem; color: #1a1a1a; background: #fff; }
table.summary { border-collapse: collapse; margin: 1rem 0; }
table.summary th { text-align: left; padding: .25rem 1.5rem .25rem 0; font-weight: 600; }
table.summary td { padding: .25rem 0; }
.banner { background: #fff4d6; padding: .5rem .75rem; border-radius: 4px; }
.note { color: #6b4e00; }
pre { background: #f5f5f5; padding: 1rem; overflow-x: auto; font-size: .85rem; }
@media print { body { margin: 0; max-width: none; } pre { white-space: pre-wrap; background: none; } }
</style>
</head>
<body>
%s
%s
%s
<p class="footer">Generated by ClusterFlow """ + VERSION + """. Nothing in this file was sent anywhere.</p>
</body>
</html>""") % ("\n".join(head), '<table class="summary">%s</table>' % "\n".join(summary_rows) if summary_rows else "", fixes_html + details_html)
    
    return html_content


def comparison_metrics(result):
    """Headline numbers used to compare two periods."""
    s = result["summary"]
    n = s["job_count"]
    waste = s["total_wasted_core_hours"]
    return {
        "job_count": n,
        "avg_cpu_efficiency": s["avg_cpu_efficiency"],
        "avg_memory_efficiency": s["avg_memory_efficiency"],
        "wasted_core_hours_per_job": waste / n if (waste is not None and n) else None,
        "oom_jobs": sum(1 for j in result["jobs"] if j["state"].startswith("OUT_OF_MEMORY")),
        "timeout_jobs": sum(1 for j in result["jobs"] if j["state"].startswith("TIMEOUT")),
    }


def comparison_lines(comparison):
    """'Change since before' section for the text report."""
    b, a = comparison["before"], comparison["after"]
    lines = ["Change since before (%s jobs -> %s jobs)" % (num(b["job_count"], 0), num(a["job_count"], 0))]

    def row(label, value):
        lines.append("  %-27s %s" % (label, value))

    for label, key in (("Avg CPU efficiency:", "avg_cpu_efficiency"), ("Avg memory efficiency:", "avg_memory_efficiency")):
        value = "%s -> %s" % (pct(b[key]), pct(a[key]))
        if b[key] is not None and a[key] is not None:
            points = round(a[key]) - round(b[key])
            value += " (no change)" if points == 0 else " (%+d points)" % points
        row(label, value)
    bw, aw = b["wasted_core_hours_per_job"], a["wasted_core_hours_per_job"]
    value = "%s -> %s" % ("-" if bw is None else "%.1f" % bw, "-" if aw is None else "%.1f" % aw)
    if bw is not None and aw is not None and bw > 0:
        value += " (%+d%%)" % round((aw - bw) / bw * 100)
    row("Wasted core-hours per job:", value)
    row("Out-of-memory jobs:", "%d -> %d" % (b["oom_jobs"], a["oom_jobs"]))
    row("Timed-out jobs:", "%d -> %d" % (b["timeout_jobs"], a["timeout_jobs"]))
    return lines


def write_csv(result, path):
    """Write every analysed job to a CSV file, with the raw figures behind each verdict at the end."""
    def num(v):
        return "" if v is None else round(v, 1)

    def whole(v):
        return "" if v is None else int(round(v))

    def text(v):
        # Stop spreadsheets running cell text as a formula (same rule as the web page's CSV)
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@") else v

    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["job_id", "name", "state", "user", "partition", "cpu_efficiency",
                    "memory_efficiency", "time_used", "wasted_core_hours", "recommendations",
                    "alloc_cpus", "mem_requested_mb", "mem_used_mb", "elapsed_s", "time_limit_s",
                    "queue_wait_s", "alloc_gpus", "gpu_hours"])
        for j in result["jobs"]:
            w.writerow([text(j["job_id"]), text(j["name"]), text(j["state"]), text(j.get("user", "")),
                        text(j.get("partition", "")),
                        num(j["cpu_efficiency"]), num(j["memory_efficiency"]), num(j["time_used"]),
                        num(j["wasted_core_hours"]), text(" | ".join(j["recommendations"])),
                        whole(j.get("alloc_cpus")), whole(j.get("req_mem_mb")), whole(j.get("max_rss_mb")),
                        whole(j.get("elapsed_s")), whole(j.get("timelimit_s")), whole(j.get("wait_s")),
                        whole(j.get("alloc_gpus")), num(j.get("gpu_hours"))])


def estimate_cost(summary, cpu_rate, gpu_rate, currency="£"):
    """Price wasted CPU time and idle GPU time at the user's own rates. None if no rate is given."""
    if cpu_rate is None and gpu_rate is None:
        return None
    wasted = summary.get("total_wasted_core_hours")
    idle = summary.get("idle_gpu_hours")
    return {
        "currency": currency,
        "cpu_rate": cpu_rate,
        "gpu_rate": gpu_rate,
        "wasted_cpu_cost": wasted * cpu_rate if cpu_rate is not None and wasted is not None else None,
        "idle_gpu_cost": idle * gpu_rate if gpu_rate is not None and idle is not None else None,
    }


def _money(currency, value):
    return "%s{:,.2f}".format(value) % currency


def _rate(currency, value):
    return "%s%s" % (currency, ("%.2f" % value) if round(value, 2) == value else ("%g" % value))


def anonymise(result):
    """Copy of an analyze() result with users, job names and job IDs replaced by user1/job1/J1 labels.
    Same value -> same label, numbered in order of first appearance in result["jobs"].
    Empty users stay empty and the "(unknown)" group stays as it is. Partitions and numbers are kept.
    Typical-job profiles and job arrays are relabelled too."""
    out = copy.deepcopy(result)
    users, names, ids = {}, {}, {}

    def label(table, value, prefix):
        if value not in table:
            table[value] = "%s%d" % (prefix, len(table) + 1)
        return table[value]

    for j in out["jobs"]:
        if j.get("user"):
            j["user"] = label(users, j["user"], "user")
        j["name"] = label(names, j.get("name", ""), "job")
        j["job_id"] = label(ids, j.get("job_id", ""), "J")
    arrays = {}
    for r in out.get("summary", {}).get("arrays", []):
        r["array_id"] = label(arrays, r["array_id"], "A")
        r["name"] = label(names, r.get("name", ""), "job")
        if r.get("user"):
            r["user"] = label(users, r["user"], "user")
    for j in out["jobs"]:
        if j.get("array_id"):
            j["array_id"] = label(arrays, j["array_id"], "A")
    for p in out.get("summary", {}).get("profiles", []):
        if p.get("user"):
            p["user"] = label(users, p["user"], "user")
        p["name"] = label(names, p.get("name", ""), "job")
    for g in out.get("summary", {}).get("by_user", []):
        if g["name"] != "(unknown)":
            g["name"] = label(users, g["name"], "user")
    return out


def _user_file(user):
    """Safe file name for a user's report; never 'index.html' (the overview). May collide: use _user_files."""
    base = re.sub(r"[^A-Za-z0-9._-]", "_", user)
    return ("index_user" if base.lower() == "index" else base or "user") + ".html"


def _user_files(users):
    """{user: file name}, unique even on case-insensitive file systems and never 'index.html'.

    Names that need no change ('a_b') keep their plain file; the others ('a@b', 'index', non-ASCII names) get
    _2, _3, ... when their safe name is taken."""
    used = {"index.html"}
    out = {}
    for u in sorted(users, key=lambda u: (_user_file(u) != u + ".html", u)):
        stem = _user_file(u)[:-len(".html")]
        name, n = stem + ".html", 1
        while name.lower() in used:
            n += 1
            name = "%s_%d.html" % (stem, n)
        used.add(name.lower())
        out[u] = name
    return out


def users_index_html(per_user, cluster, files=None):
    """Overview page: one row per user, most wasted core-hours first, linking to each report."""
    files = files or _user_files(per_user)
    rows = sorted(per_user.items(), key=lambda kv: (-(kv[1]["summary"]["total_wasted_core_hours"] or 0), kv[0]))
    body = []
    for u, r in rows:
        s = r["summary"]
        body.append('<tr><td><a href="%s">%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
            html.escape(files[u]), html.escape(u), num(s["job_count"], 0), pct(s["avg_cpu_efficiency"]),
            pct(s["avg_memory_efficiency"]), num(s["total_wasted_core_hours"])))
    return ("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>ClusterFlow per-user reports</title>
<style>
body { font-family: system-ui, sans-serif; max-width: 60rem; margin: 2rem auto; padding: 0 1rem; color: #1a1a1a; background: #fff; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: .3rem .75rem .3rem 0; border-bottom: 1px solid #e5e5e5; }
</style>
</head>
<body>
<h1>ClusterFlow per-user reports</h1>
<p>Cluster average: """ + html.escape("CPU %s, memory %s (%d users)" % (pct(cluster["avg_cpu_efficiency"]),
                                                                     pct(cluster["avg_memory_efficiency"]), cluster["users"])) + """</p>
<table>
<tr><th>User</th><th>Jobs</th><th>CPU</th><th>Memory</th><th>Wasted core-hours</th></tr>
""" + "\n".join(body) + """
</table>
<p class="footer">Generated by ClusterFlow """ + VERSION + """. Nothing in this file was sent anywhere.</p>
</body>
</html>""")


def write_user_reports(text, args, cluster_summary):
    """One HTML report per non-empty user in DIR, each covering only that user's jobs (text parsed once)."""
    per_user = analyze_by_user(text)
    files = _user_files(per_user)
    try:
        os.makedirs(args.split_by_user, exist_ok=True)
        cluster = {"avg_cpu_efficiency": cluster_summary["avg_cpu_efficiency"],
                    "avg_memory_efficiency": cluster_summary["avg_memory_efficiency"], "users": len(per_user)}
        for u, result in per_user.items():
            result["cluster"] = cluster
            cost = estimate_cost(result["summary"], args.cpu_hour_cost, args.gpu_hour_cost, args.currency)
            if cost:
                result["cost"] = cost
            with open(os.path.join(args.split_by_user, files[u]), "w", encoding="utf-8") as f:
                f.write(html_report(result, args.top, "Report for %s" % u))
    except OSError as e:
        fail("cannot write per-user reports: %s" % e)
    try:
        with open(os.path.join(args.split_by_user, "index.html"), "w", encoding="utf-8") as f:
            f.write(users_index_html(per_user, cluster, files))
    except OSError as e:
        fail("cannot write the overview page: %s" % e)
    print("clusterflow: wrote %d per-user reports to %s" % (len(per_user), args.split_by_user), file=sys.stderr)


# ---- --check-script: pre-submission checks of a job script ------------------------------------------------------
# Static checks follow sbatch's own rules (src/sbatch/opt.c and sbatch.c): '#SBATCH' must start in column 1; sbatch
# stops reading directives at the first line whose first non-blank character is not '#'; arguments split on blanks,
# quotes group, an unquoted '#' starts a comment; the script must start with '#!' and contain no '\r\n'.
_SBATCH_LONG = set("""account acctg-freq array batch bb bbf begin chdir cluster-constraint clusters comment
    consolidate-segments constraint container container-id contiguous core-spec cores-per-socket cpu-freq cpus-per-gpu
    cpus-per-task deadline delay-boot dependency distribution error exclude exclusive export export-file extra
    extra-node-info get-user-env gid gpu-bind gpu-freq gpus gpus-per-node gpus-per-socket gpus-per-task gres gres-flags
    help hint hold ignore-pbs immediate input job-name kill-on-invalid-dep kv layout licenses mail-type mail-user max-pids
    mcs-label mem mem-bind mem-per-cpu mem-per-gpu mem-update mincpus network nice no-kill no-requeue nodefile nodelist
    nodes ntasks ntasks-per-core ntasks-per-gpu ntasks-per-node ntasks-per-socket oom-kill-step open-mode output
    overcommit oversubscribe parsable partition power prefer priority profile propagate qos quiet reboot requeue
    reservation resv-ports segment signal sockets-per-node spread-job stepmgr switches test-only thread-spec
    threads-per-core time time-min tmp tres-bind tres-per-task uid usage use-min-nodes verbose version wait
    wait-all-nodes wckey wrap""".split())
# Long options that take no value in the space form ('--exclusive' / '--no-kill' / '--get-user-env' take one only with '=')
_SBATCH_FLAGS = set("""contiguous exclusive get-user-env help hold ignore-pbs immediate no-kill no-requeue overcommit
    oversubscribe parsable quiet reboot requeue spread-job test-only usage use-min-nodes verbose version wait
    wait-all-nodes kill-on-invalid-dep stepmgr""".split())
_SBATCH_SHORT = {"A": "account", "a": "array", "b": "begin", "B": "extra-node-info", "c": "cpus-per-task",
                 "C": "constraint", "d": "dependency", "D": "chdir", "e": "error", "F": "nodefile", "G": "gpus",
                 "i": "input", "J": "job-name", "L": "licenses", "m": "distribution", "M": "clusters", "n": "ntasks",
                 "N": "nodes", "o": "output", "p": "partition", "q": "qos", "S": "core-spec", "t": "time",
                 "w": "nodelist", "x": "exclude"}
_SBATCH_SHORT_FLAGS = {"h": "help", "H": "hold", "I": "immediate", "k": "no-kill", "O": "overcommit", "Q": "quiet",
                       "s": "oversubscribe", "v": "verbose", "V": "version", "W": "wait"}
_THREAD_VARS = ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS")
_TIME_FORMS = re.compile(r"^(\d+|\d+:\d+|\d+:\d+:\d+|\d+-\d+|\d+-\d+:\d+|\d+-\d+:\d+:\d+)$")
# Anything that may use a GPU: deliberately broad, so the "is the GPU used?" question is asked only of plain scripts
_GPU_SIGNS = re.compile(r"cuda|nvidia|nvcc|gpu|torch|tensorflow|keras|\bjax|cupy|rapids|cudf|nccl|horovod|python|"
                        r"julia|matlab|\bgmx|gromacs|namd|\bamber|pmemd|lammps|\blmp|vasp|cp2k|alphafold|colabfold|"
                        r"relion|cryosparc|vllm|ollama|rocm|\bhip\b|apptainer|singularity|podman|docker|enroot|"
                        r"conda|mamba|venv|activate|deepspeed|accelerate|transformers|openmm|opencl|blender|ffmpeg",
                        re.I)
# Anything that may start several tasks (or use the job's CPUs in parallel some other way)
_LAUNCH_SIGNS = re.compile(r"srun|mpirun|mpiexec|orterun|aprun|ibrun|charmrun|torchrun|horovodrun|deepspeed|"
                           r"\bparallel\b|xargs|snakemake|nextflow|mpi|SLURM_NTASKS|SLURM_PROCID|&\s*$|\bwait\b",
                           re.I | re.M)
_BIG_NODE_MB = 512 * 1024      # memory on one node above which a --mem-per-cpu request is worth a second look
_BIG_ARRAY = 1000              # array tasks above which a %N throttle is suggested


def _sbatch_words(text):
    """Split the text after '#SBATCH' as sbatch's get_argument() does. Returns (words, error or None)."""
    words, cur, quote, have, i = [], [], None, False, 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = None
            else:
                cur.append(ch)
        elif ch == "\\" and i + 1 < len(text):
            i += 1
            cur.append(text[i])
            have = True
        elif ch in "\"'":
            quote, have = ch, True
        elif ch == "#":
            break                                          # unquoted '#': the rest of the line is a comment
        elif ch.isspace():
            if have:
                words.append("".join(cur))
            cur, have = [], False
        else:
            cur.append(ch)
            have = True
        i += 1
    if quote:
        return words, "unmatched %s quote" % quote
    if have:
        words.append("".join(cur))
    return words, None


def _sbatch_options(words):
    """Yield (option name without dashes, value or None, unknown) from directive words, as sbatch's getopt reads them."""
    i = 0
    while i < len(words):
        w = words[i]
        i += 1
        if w.startswith("--") and len(w) > 2:
            name, eq, value = w[2:].partition("=")
            known = name in _SBATCH_LONG
            if not known:
                matches = [k for k in _SBATCH_LONG if k.startswith(name)]
                if len(matches) == 1:                      # getopt_long accepts a unique abbreviation
                    name, known = matches[0], True
            if not eq:
                value = None
                if known and name not in _SBATCH_FLAGS and i < len(words):
                    value, i = words[i], i + 1
            yield name, value, not known
        elif w.startswith("-") and len(w) > 1:
            letter = w[1]
            if letter in _SBATCH_SHORT:
                value = w[2:]
                if value.startswith("="):
                    value = value[1:]
                if not value and i < len(words):
                    value, i = words[i], i + 1
                yield _SBATCH_SHORT[letter], (value or None), False
            elif letter in _SBATCH_SHORT_FLAGS:
                yield _SBATCH_SHORT_FLAGS[letter], None, False
            else:
                yield w[1:], None, True
        else:
            yield None, w, False                           # not an option: sbatch stops ('Invalid directive')


def _mem_mb(value):
    """Slurm memory size ('4G', '500', '2T', '1.5g') in MB, or None."""
    m = re.match(r"^(\d+(?:\.\d+)?)([KMGT]?)B?$", (value or "").strip(), re.I)
    if not m:
        return None
    return float(m.group(1)) * {"K": 1.0 / 1024, "M": 1, "G": 1024, "T": 1024 * 1024, "": 1}[m.group(2).upper()]


def _time_s(value):
    """Slurm --time value in seconds (minutes, M:S, H:M:S, D-H, D-H:M, D-H:M:S); value must match _TIME_FORMS."""
    if "-" in value:
        days, rest = value.split("-", 1)
        parts = [int(p) for p in rest.split(":")] + [0, 0]
        return int(days) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]
    parts = [int(p) for p in value.split(":")]
    if len(parts) == 1:
        return parts[0] * 60
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def _int(value):
    return int(value) if value is not None and value.isdigit() else None


def _gres_gpus(value):
    """GPU count in a --gres value ('gpu', 'gpu:2', 'gpu:a100:4,tmp:10G'); 0 if it names no GPU."""
    total = 0
    for item in (value or "").split(","):
        parts = re.sub(r"\(.*\)", "", item).split(":")
        if parts[0] != "gpu":
            continue
        if len(parts) == 1 or not parts[-1].isdigit():
            total += 1
        else:
            total += int(parts[-1])
    return total


def _launcher_tasks(segment):
    """(launcher, task count or None, skip) for a command starting with srun / mpirun / mpiexec; skip is True when
    the launcher's own options (oversubscribe, overcommit, its own --cpus-per-task) make a task count check unsafe."""
    words = segment.split()
    while words and (re.match(r"^\w+=", words[0]) or words[0] in ("time", "exec", "nohup", "command", "then", "do",
                                                                  "else", "{", "(")):
        words = words[1:]
    if not words or os.path.basename(words[0]) not in ("srun", "mpirun", "mpiexec"):
        return None, None, False
    launcher, count, skip, prev_opt = os.path.basename(words[0]), None, False, False
    flags = ("--exclusive", "--overlap", "-l", "--label", "-u", "--unbuffered", "-K", "--pty", "-v", "--oversubscribe",
             "-O", "--overcommit", "--report-bindings")
    for k, w in enumerate(words[1:], 1):
        if not w.startswith("-"):
            if not prev_opt or "/" in w:
                break                                      # the program: its own options are not the launcher's
            prev_opt = False
            continue
        if w in ("--oversubscribe", "-O", "--overcommit") or w.startswith(("-c", "--cpus-per-task")):
            skip = True
        m = re.match(r"^(?:-np|--np|--ntasks|-n)(?:=?(\S+))?$", w)
        if m:
            value = m.group(1) or (words[k + 1] if k + 1 < len(words) else "")
            count = int(value) if value.isdigit() else None
            skip = skip or count is None
        prev_opt = w not in flags and "=" not in w
    return launcher, count, skip


def check_script(script_text, result=None, script_name="job.sh", user=None, dir_exists=None):
    """Pre-submission checks of a Slurm job script (pure: no file access unless dir_exists is given).
    Static checks need only the text; with an analysed export (result) the job name's past runs are checked too.
    dir_exists(path) -> bool, if given, checks that relative --output/--error folders exist (the CLI passes
    os.path.isdir: run it from the folder you submit from).
    Returns [{"severity": "error" | "warning" | "info", "line": int or None, "message": str}], by line;
    "error" means sbatch will reject the script or silently ignore a setting in it."""
    findings = []

    def add(severity, line, message):
        findings.append({"severity": severity, "line": line, "message": message})

    text = script_text
    if not text.strip():
        add("error", None, "The script is empty: sbatch rejects it ('Batch script is empty').")
        return findings
    if "\x00" in text:
        add("error", None, "The script contains a NUL byte (is it a text file?): Slurm does not accept it.")
        return findings
    if text.startswith("﻿"):
        add("error", 1, "The file starts with an invisible byte-order mark (saved as 'UTF-8 with BOM'), so it does not "
                        "start with '#!' and sbatch rejects it. Save it as plain UTF-8.")
        text = text[1:]
    elif not text.startswith("#!"):
        later = [i + 1 for i, line in enumerate(text.splitlines()) if line.startswith("#!")]
        add("error", 1, "The first line must be the interpreter line, e.g. #!/bin/bash: sbatch rejects the script "
                        "otherwise ('This does not look like a batch script')."
                        + (" Move the #! line from line %d to line 1." % later[0] if later else ""))
    if "\r\n" in text:
        add("error", text[:text.index("\r\n")].count("\n") + 1,
            "The script has Windows (DOS) line breaks: sbatch rejects it. Convert it first: dos2unix %s"
            % (script_name or "job.sh"))
    lines = text.replace("\r\n", "\n").split("\n")

    # 1. Directives as sbatch reads them; command lines (outside here-documents) for the later checks
    opts, first_cmd, heredoc, code = {}, None, None, []
    for n, line in enumerate(lines, 1):
        stripped = line.strip()
        if heredoc is not None:
            if (line.lstrip("\t") if heredoc[1] else line) == heredoc[0]:
                heredoc = None
            continue
        if line.startswith("#SBATCH"):
            if first_cmd is not None:
                add("error", n, "Slurm ignores this #SBATCH line: it comes after the first command (line %d: %s). "
                                "Move all #SBATCH lines above the first command."
                    % (first_cmd, lines[first_cmd - 1].strip()[:40]))
                continue
            words, error = _sbatch_words(line[len("#SBATCH"):])
            if error:
                add("error", n, "sbatch stops at this line: %s." % error)
                continue
            any_unknown = False
            for name, value, unknown in _sbatch_options(words):
                if name is None:
                    if not any_unknown and value not in ("hetjob", "packjob"):
                        add("error", n, "sbatch stops at '%s' on this line ('Invalid directive found in batch "
                                        "script'): it is not an option. Quote values that contain spaces." % value)
                    break
                any_unknown = any_unknown or unknown
                if unknown:
                    close = difflib.get_close_matches(name, _SBATCH_LONG, 1, 0.85)
                    if close and "_" not in name:
                        add("error", n, "sbatch does not know --%s (did you mean --%s?): it stops with "
                                        "'unrecognized option'." % (name, close[0]))
                    continue
                opts[name] = (value, n)
            continue
        if stripped.startswith("#"):
            if first_cmd is None and re.match(r"\s+#SBATCH\s", line):
                add("warning", n, "Slurm ignores this line: #SBATCH must start at the very beginning of the line "
                                  "(remove the spaces before it).")
            elif re.match(r"#\s*sbatch\s+-", stripped, re.I) and not stripped.startswith("#SBATCH"):
                add("warning", n, "'%s' is not read by Slurm: only '#SBATCH' (capitals, no space after #) is. Fix it "
                                  "if this setting is meant to apply." % " ".join(stripped.split()[:2])
                    if re.match(r"#\s+SBATCH", stripped) else
                    "'%s' is not read by Slurm: only '#SBATCH' (capitals, no space after #) is. Fix it if this "
                    "setting is meant to apply." % stripped.split()[0])
            continue
        if not stripped:
            continue
        if first_cmd is None:
            first_cmd = n
        cmd = re.sub(r"(^|\s)#.*$", "", line)
        code.append((n, cmd))
        h = re.search(r"<<(-?)\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", cmd)
        if h and "<<<" not in cmd:
            heredoc = (h.group(2), bool(h.group(1)))

    def opt(name):
        return opts.get(name, (None, None))

    run_text = "\n".join(l for l in lines if not l.lstrip().startswith("#"))   # commands and here-documents
    cpus = _int(opt("cpus-per-task")[0])
    ntasks = _int(opt("ntasks")[0])
    per_node = _int(opt("ntasks-per-node")[0])
    nodes_v = opt("nodes")[0]
    nodes = _int(nodes_v)
    if ntasks is not None:
        tasks = ntasks
    elif per_node is not None:
        tasks = per_node * nodes if nodes is not None else (per_node if nodes_v is None else None)
    elif nodes_v is None:
        tasks = 1
    else:
        tasks = nodes                                     # one task per node by default; None for a range
    task_opts = [o for o in ("ntasks", "ntasks-per-node") if o in opts]
    cpu_unknown = any(o in opts for o in ("exclusive", "cpus-per-gpu", "mincpus", "ntasks-per-core",
                                          "ntasks-per-socket", "ntasks-per-gpu"))

    # 2. --time
    time_v, time_line = opt("time")
    if "time" not in opts:
        add("warning", None, "No --time: the job gets the partition's default time limit, which may be far longer "
                             "than needed (longer queue waits) or too short (the job is killed). Set --time.")
    elif time_v is not None and not _TIME_FORMS.match(time_v) and time_v.upper() not in ("INFINITE", "UNLIMITED"):
        add("error", time_line, "--time=%s is not a time Slurm understands (sbatch stops with 'Invalid time "
                                "limit'): use minutes, HH:MM:SS or D-HH:MM:SS, e.g. --time=02:30:00." % time_v)

    # 3. Memory
    mem_opts = [o for o in ("mem", "mem-per-cpu", "mem-per-gpu") if o in opts]
    if len(mem_opts) > 1:
        add("error", max(opts[o][1] for o in mem_opts),
            "--%s are all set: Slurm rejects a job with more than one of --mem, --mem-per-cpu and --mem-per-gpu. "
            "Keep one." % " and --".join(mem_opts) if len(mem_opts) > 2 else
            "--%s and --%s are both set: Slurm rejects a job with more than one of --mem, --mem-per-cpu and "
            "--mem-per-gpu. Keep one." % tuple(mem_opts))
    mpc_v, mpc_line = opt("mem-per-cpu")
    mpc = _mem_mb(mpc_v)
    if mpc and tasks and nodes_v in (None, "1") and not cpu_unknown:
        n_cpus = (cpus or 1) * tasks
        if mpc * n_cpus > _BIG_NODE_MB:
            add("warning", mpc_line, "--mem-per-cpu=%s x %d CPUs = %dG on one node: few nodes have that much "
                                     "memory, so the job may wait for ever or be rejected. Did you mean --mem=%s "
                                     "(for the whole job)?" % (mpc_v, n_cpus, round(mpc * n_cpus / 1024), mpc_v))

    # 4. Thread counts against --cpus-per-task
    if not cpu_unknown and (cpus is not None or not task_opts):
        c = cpus or 1
        pattern = re.compile(r"(?:^|[\s;&|(])(?:export\s+)?(%s)=([\"']?)(\d+)\2(?=$|[\s;&|)])|"
                             r"\bsetenv\s+(%s)\s+(\d+)\b" % ("|".join(_THREAD_VARS), "|".join(_THREAD_VARS)))
        for n, cmd in code:
            for m in pattern.finditer(cmd):
                var, k = (m.group(1), int(m.group(3))) if m.group(1) else (m.group(4), int(m.group(5)))
                if k > c or 1 < k < c:
                    add("warning", n, "%s=%d but the job has %s: %s. Use %s=$SLURM_CPUS_PER_TASK so it always "
                                      "matches."
                        % (var, k, "--cpus-per-task=%d" % c if cpus else "no --cpus-per-task (1 CPU)",
                           "%d threads will share %d CPU%s and run slower" % (k, c, "s" if c > 1 else "")
                           if k > c else "%d of the %d CPUs will sit idle" % (c - k, c), var))

    # 5. GPUs
    gpu_opts = [o for o in ("gpus", "gpus-per-node", "gpus-per-task", "gpus-per-socket") if o in opts]
    if _gres_gpus(opt("gres")[0]):
        gpu_opts.append("gres")
    if gpu_opts and not _GPU_SIGNS.search(run_text):
        o = gpu_opts[0]
        add("warning", opts[o][1], "The job asks for GPUs (--%s=%s), but nothing in the script looks like GPU work "
                                   "(no CUDA module, nvidia-smi, Python, PyTorch/TensorFlow or GPU application). Does "
                                   "your program really use the GPU? An idle GPU is the most expensive waste."
            % (o, opts[o][0]))
    for n, cmd in code:
        m = re.search(r"\bCUDA_VISIBLE_DEVICES=([\"']?)(\d+(?:,\d+)*)\1(?=$|[\s;&|])", cmd)
        if m:
            add("warning", n, ("CUDA_VISIBLE_DEVICES is set by hand (%s): Slurm already sets it to the GPUs it gave "
                               "this job, and a fixed value can point at GPUs you did not get. Remove it."
                               if gpu_opts else
                               "CUDA_VISIBLE_DEVICES is set by hand (%s) but the job asks for no GPUs (--gpus or "
                               "--gres=gpu), so it gets none. Request GPUs and remove this setting.") % m.group(2))

    # 6. Parallel launchers against the tasks the job asks for
    launches = []
    for n, cmd in code:
        for segment in re.split(r"&&|\|\||;|\||&", cmd):
            launcher, count, skip = _launcher_tasks(segment.strip())
            if launcher:
                launches.append((n, launcher, count, skip))
    if tasks is not None and not cpu_unknown and "overcommit" not in opts and "oversubscribe" not in opts:
        for n, launcher, count, skip in launches:
            limit = tasks * (cpus or 1) if launcher == "srun" else tasks
            if count is not None and not skip and count > limit:
                add("warning", n, "%s starts %d tasks but the job asks for %s: %s. Set --ntasks=%d."
                    % (launcher, count, "--ntasks=%d" % tasks if task_opts or nodes_v else "1 task (no --ntasks)",
                       "the step will fail ('More processors requested than permitted') or wait"
                       if launcher == "srun" else "it will fail ('not enough slots') or overload the CPUs", count))
    if not task_opts and nodes_v in (None, "1"):
        for n, launcher, count, skip in launches:
            if launcher != "srun" and count is None and not skip:
                add("warning", n, "%s is used but the job sets no --ntasks, so Slurm gives it 1 task and %s starts "
                                  "1 process. Set --ntasks (or --ntasks-per-node) to the number of MPI processes."
                    % (launcher, launcher))
                break
    if tasks and tasks > 1 and not _LAUNCH_SIGNS.search(run_text):
        o = task_opts[0] if task_opts else "nodes"
        add("warning", opts[o][1], "The job asks for %d tasks (--%s=%s) but never starts them (no srun or mpirun): "
                                   "the script runs once and the other tasks' CPUs%s sit idle. For a multithreaded "
                                   "program use --cpus-per-task instead; for MPI start it with srun."
            % (tasks, o, opts[o][0], " and nodes" if (nodes or 1) > 1 else ""))

    # 7. Job arrays and log folders
    array_v, array_line = opt("array")
    if array_v and "%" not in array_v:
        count = 0
        for part in array_v.split(","):
            m = re.match(r"^(\d+)(?:-(\d+)(?::(\d+))?)?$", part.strip())
            if not m:
                count = 0
                break
            lo, hi, step = int(m.group(1)), int(m.group(2) or m.group(1)), int(m.group(3) or 1)
            count += (hi - lo) // max(step, 1) + 1 if hi >= lo else 0
        if count > _BIG_ARRAY:
            add("info", array_line, "--array=%s starts %d tasks with no limit on how many run at once: a %%N "
                                    "throttle (e.g. --array=%s%%50) spares the queue and shared file systems."
                % (array_v, count, array_v))
    if dir_exists is not None:
        chdir = opt("chdir")[0]
        for o in ("output", "error"):
            value, n = opt(o)
            folder = os.path.dirname(value or "")
            if not folder or os.path.isabs(folder) or any(ch in value for ch in "$~`") or "%" in folder:
                continue
            if chdir and any(ch in chdir for ch in "%$~`"):
                continue
            if not dir_exists(posixpath.join(chdir, folder) if chdir else folder):
                made = [k for k, c in code if re.search(r"\bmkdir\b.*(\s|/)%s/?(\s|$)" % re.escape(folder), c)]
                add("warning", n, "The folder '%s' for --%s does not exist here: Slurm does not create it, and the "
                                  "job fails at once without a log. Run 'mkdir -p %s' before sbatch%s."
                    % (folder, o, folder, " (the mkdir on line %d runs too late: Slurm opens the log before the "
                                          "script starts)" % made[0] if made else ""))

    if result is not None:
        findings += _history_checks(script_text, result, script_name, user, opts, cpus, tasks, task_opts)
    findings.sort(key=lambda f: (f["line"] is None, f["line"] or 0))
    return findings


def _baseline_note(result, mem_mb):
    """For a job with no history: what jobs asking for the same amount of memory on this cluster actually used."""
    if not mem_mb:
        return None
    for row in (result["summary"].get("request_bands") or {}).get("memory", []):
        edge = {"up to 4 GB": 4096, "4-16 GB": 16384, "16-64 GB": 65536, "64-256 GB": 262144, "over 256 GB": None}[row["label"]]
        if edge is None or mem_mb <= edge:
            return ("No history for this job, but on this cluster jobs asking for %s of memory (%d jobs) used a median "
                    "of %.0f%% of it, and 90%% used under %.0f%%. Start from the real need, not a round number, and "
                    "check the peak with seff or ClusterFlow after the first run." % (
                        row["label"], row["jobs"], row["median_used_pct"], row["p90_used_pct"]))
    return None


def _history_checks(script_text, result, script_name, user, opts, cpus, tasks, task_opts):
    """Findings from the job name's past runs: typical-job advice not yet applied, and repeated OOM / TIMEOUT runs
    with a request no bigger than theirs."""
    out = []
    name = script_job_name(script_text, script_name or "job.sh")
    jobs = [j for j in result["jobs"] if j.get("name") == name]
    profiles = [p for p in result["summary"].get("profiles", []) if p["name"] == name]
    if user:
        jobs = [j for j in jobs if j.get("user") == user] or jobs
        profiles = [p for p in profiles if p["user"] == user] or profiles
    users = sorted(set(j.get("user", "") for j in jobs))
    if len(users) > 1:
        # Never judge one person's script by someone else's runs
        return [{"severity": "info", "line": None,
                 "message": "Several users run jobs named '%s' (%s): past runs not checked (export one user's jobs "
                            "with sacct -u USER)." % (name, ", ".join(users))}]
    mem_v, mem_line = opts.get("mem", (None, None))
    mem = _mem_mb(mem_v)
    mpc_v, mpc_line = opts.get("mem-per-cpu", (None, None))
    if mem is None and _mem_mb(mpc_v) and tasks:
        mem, mem_line = _mem_mb(mpc_v) * (cpus or 1) * tasks, mpc_line
    if not jobs:
        found = [{"severity": "info", "line": None, "message": "No past runs of '%s' in the export." % name}]
        base = _baseline_note(result, mem)
        if base:
            found.append({"severity": "info", "line": mem_line, "message": base})
        return found
    fix = "Run --fix-script %s to apply it." % os.path.basename(script_name or "job.sh")
    time_v, time_line = opts.get("time", (None, None))
    time_s = _time_s(time_v) if time_v and _TIME_FORMS.match(time_v) else None
    gpus_v, gpus_line = opts.get("gpus", (None, None))
    gpus = _int(gpus_v.rsplit(":", 1)[-1]) if gpus_v else None
    if gpus is None and "gres" in opts:
        gpus, gpus_line = _gres_gpus(opts["gres"][0]), opts["gres"][1]
    single_node = all((j.get("nodes") or 1) <= 1 for j in jobs)

    for state, label, asked, unit, key, line in (
            ("OUT_OF_MEMORY", "ran out of memory", mem, "mem", "req_mem_mb", mem_line),
            ("TIMEOUT", "ran out of time", time_s, "time", "timelimit_s", time_line)):
        failed = [j for j in jobs if j["state"].startswith(state)]
        if not failed or (unit == "mem" and (not single_node or "mem-per-gpu" in opts)):
            continue
        if unit == "time" and asked is None and "time" in opts:
            continue                                       # INFINITE or unreadable: reported above
        runs = "%d past run%s of '%s'" % (len(failed), "s" if len(failed) > 1 else "", name)
        limits = [j[key] for j in failed if j.get(key)]
        if asked is None:
            msg = "%s %s, and this script sets no --%s, so it gets the same default. Ask for more." % (runs, label,
                                                                                                    unit)
        elif limits and asked <= max(limits):
            shown = (lambda v: "%dM" % round(v)) if unit == "mem" else _slurm_time
            msg = ("%s %s with --%s=%s; this script still asks for %s. Ask for more (or find out why it needs more)."
                   % (runs, label, unit, shown(max(limits)), shown(asked)))
        else:
            continue
        out.append({"severity": "warning", "line": line, "message": msg})

    if len(profiles) != 1 or not profiles[0]["sbatch"]:
        return out
    p = profiles[0]
    advised = " ".join(p["sbatch"])
    runs = "the %d past runs of '%s'" % (p["runs"], name)
    if "--cpus-per-task=" in advised and not task_opts and (cpus or 1) > p["cpus_needed"]:
        out.append({"severity": "warning", "line": opts.get("cpus-per-task", (None, None))[1],
                    "message": "This script asks for %d CPUs, but %s need only --cpus-per-task=%d (busy cores in 90%% "
                               "of runs + 20%%). %s" % (cpus or 1, runs, p["cpus_needed"], fix)})
    if "--mem=" in advised and mem is not None and mem > p["mem_needed_mb"]:
        out.append({"severity": "warning", "line": mem_line,
                    "message": "This script asks for %dM of memory, but %s need only --mem=%dM (largest peak + 50%%). "
                               "%s" % (round(mem), runs, p["mem_needed_mb"], fix)})
    if "--time=" in advised and time_s is not None and time_s > p["time_needed_s"]:
        out.append({"severity": "warning", "line": time_line,
                    "message": "This script asks for --time=%s, but %s need only --time=%s (95%% of run times + 50%%). "
                               "%s" % (time_v, runs, _slurm_time(p["time_needed_s"]), fix)})
    if "--gpus=" in advised and gpus and gpus > p["gpus_needed"] and not any(o.startswith("gpus-per-") for o in opts):
        out.append({"severity": "warning", "line": gpus_line,
                    "message": "This script asks for %d GPUs, but %s kept at most %d busy: --gpus=%d is enough. %s"
                               % (gpus, runs, p["gpus_needed"], p["gpus_needed"], fix)})
    return out


def check_script_report(findings, script_path):
    """Text for --check-script: a count line, then one line per finding."""
    if not findings:
        return "%s: no problems found." % script_path
    counts = []
    for severity, word in (("error", "error"), ("warning", "warning"), ("info", "note")):
        n = sum(1 for f in findings if f["severity"] == severity)
        if n:
            counts.append("%d %s%s" % (n, word, "s" if n > 1 else ""))
    lines = ["%s: %s" % (script_path, ", ".join(counts))]
    for f in findings:
        lines.append("  %-8s %-8s %s" % ("ERROR" if f["severity"] == "error" else f["severity"],
                                         "line %d" % f["line"] if f["line"] else "", f["message"]))
    if any(f["severity"] == "error" for f in findings):
        lines.append("Fix the errors before you submit: sbatch would reject this script or ignore settings in it.")
    return "\n".join(lines)


def check_script_file(script_path, result=None, user=None):
    """Read a job script as bytes (keeping CRLF and any BOM, which sbatch rejects) and check it."""
    try:
        with open(script_path, "rb") as f:
            raw = f.read()
    except OSError as e:
        fail("cannot read %s: %s" % (script_path, e))
    return check_script(raw.decode("utf-8", "replace"), result, script_path, user, os.path.isdir)


def main(argv=None):
    _safe_console()
    parser = argparse.ArgumentParser(
        prog="clusterflow",
        description="Shows how much of their Slurm requests your jobs actually used, and what to request next time.",
        epilog="Examples:\n"
               "  python3 clusterflow.py --demo                     see a report on made-up data\n"
               "  python3 clusterflow.py                            your jobs of the last 7 days\n"
               "  python3 clusterflow.py jobs.txt --html report.html\n"
               "  python3 clusterflow.py --fix-script job.sh            right-size a job script from its past runs\n"
               "  python3 clusterflow.py --check-script job.sh && sbatch job.sh   check a script before submitting\n"
               "  python3 clusterflow.py --live                         check jobs that are running now\n"
               "  python3 clusterflow.py --all-users --split-by-user reports/   (admins)",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version="clusterflow " + VERSION)
    parser.add_argument("file", nargs="?", default=None, help="path to a sacct export, or '-' for stdin")
    parser.add_argument("--days", type=_int_at_least(1), metavar="N", help="ignore FILE and run sacct for the last N days (default when FILE is omitted: 7 days)")
    parser.add_argument("--job", metavar="ID", help="analyse just this job (or comma-separated jobs, array tasks as 123_4): a seff that also gives advice")
    parser.add_argument("--all-users", action="store_true", help="add '-a' to sacct (admins)")
    parser.add_argument("--top", type=_int_at_least(0), default=5, metavar="N", help="how many jobs to list (default 5)")
    parser.add_argument("--json", action="store_true", help="print the full analysis as JSON instead of the text report")
    parser.add_argument("--csv", metavar="PATH", help="also write a CSV report to PATH")
    parser.add_argument("--html", metavar="PATH", help="also write a self-contained HTML report to PATH (open, print or email it)")
    parser.add_argument("--split-by-user", metavar="DIR",
                        help="also write one HTML report per user into DIR (to send each researcher their own)")
    parser.add_argument("--compare", metavar="BEFORE", help="also analyse an earlier sacct export and show what changed since then")
    parser.add_argument("--anonymise", "--anonymize", action="store_true",
                        help="replace user names, job names and job IDs with neutral labels (safe to share)")
    parser.add_argument("--cpu-hour-cost", type=_finite_float, default=None, metavar="RATE",
                         help="your centre's price per core-hour, to show what wasted CPU time costs")
    parser.add_argument("--gpu-hour-cost", type=_finite_float, default=None, metavar="RATE",
                         help="your centre's price per GPU-hour, to show what idle GPU time costs")
    parser.add_argument("--currency", default="£", metavar="SYMBOL", help="currency symbol for costs (default: £)")
    parser.add_argument("--config", metavar="FILE",
                        help="centre settings file (key = value lines): min_runs, time_min_runs, memory_margin, "
                             "memory_confidence_share, "
                             "watts_per_core, watts_per_gpu, pue, grid_gco2_per_kwh and other energy factors")
    parser.add_argument("--fix-script", metavar="JOB.sh",
                        help="write JOB.clusterflow.sh: a copy of your job script with --cpus-per-task, --mem, --time "
                             "and GPUs (--gpus or --gres=gpu) set from the typical-job advice for its job name "
                             "(the original is not changed)")
    parser.add_argument("--check-script", metavar="JOB.sh",
                        help="check a job script for common mistakes before you submit it (exit code 1 if sbatch "
                             "would reject it or ignore settings); with a sacct export FILE, also check it against "
                             "that job name's past runs. Runs no sacct by itself")
    parser.add_argument("--live", action="store_true",
                        help="check jobs that are running now (squeue + sstat): flag idle or stuck jobs while "
                             "they can still be cancelled")
    parser.add_argument("--live-after", type=int, default=10, metavar="MIN",
                        help="with --live, judge only jobs running for at least MIN minutes (default 10)")
    parser.add_argument("--demo", action="store_true", help="analyse a built-in sample (made-up data) to see what the report looks like")

    args = parser.parse_args(argv)

    if args.split_by_user and args.anonymise:
        fail("--split-by-user writes each user's own report: it cannot be combined with --anonymise")
    if args.demo and (args.file is not None or args.days is not None):
        fail("--demo uses built-in sample data: do not also give a file or --days")
    if args.job and (args.file is not None or args.days is not None or args.demo):
        fail("--job asks sacct for those jobs itself: do not also give a file, --days or --demo")
    if args.job and not JOB_IDS.match(args.job):
        fail("--job takes job IDs such as 123456, 123456_7 or 123456,123457 (got '%s')" % args.job)
    overrides = {}
    if args.config:
        try:
            with open(args.config, "r", encoding="utf-8-sig") as f:
                overrides = load_settings(f.read())
        except OSError as e:
            fail("cannot read %s: %s" % (args.config, e))
        except ValueError as e:
            fail("%s: %s" % (args.config, e))
    apply_settings(overrides)
    if args.live:
        sacct, sstat = live_input(args.all_users)
        jobs = analyze_live(sacct, sstat, args.live_after * 60) if sacct else []
        print(json.dumps(jobs, indent=2) if args.json else live_report(jobs, args.live_after))
        return 0
    if args.check_script and not args.demo and args.file is None and args.days is None:
        findings = check_script_file(args.check_script)
        print(json.dumps(findings, indent=2) if args.json else check_script_report(findings, args.check_script))
        return 1 if any(f["severity"] == "error" for f in findings) else 0
    text = DEMO_SACCT if args.demo else read_input(args)
    try:
        result = analyze(text)
    except ValueError as e:
        fail(str(e))
    if overrides:
        result["settings"] = overrides

    if args.anonymise:
        result = anonymise(result)
    for rate in (args.cpu_hour_cost, args.gpu_hour_cost):
        if rate is not None and rate < 0:
            fail("cost rates must be zero or positive")
    cost = estimate_cost(result["summary"], args.cpu_hour_cost, args.gpu_hour_cost, args.currency)
    if cost:
        result["cost"] = cost
    if args.compare:
        try:
            before = analyze(read_export_file(args.compare))
        except OSError as e:
            fail("cannot read %s: %s" % (args.compare, e))
        except ValueError as e:
            fail("%s: %s" % (args.compare, e))
        result["comparison"] = {"before": comparison_metrics(before), "after": comparison_metrics(result)}
    if args.check_script:
        findings = check_script_file(args.check_script, result, None if args.anonymise else os.environ.get("USER"))
        print(json.dumps(findings, indent=2) if args.json else check_script_report(findings, args.check_script))
        return 1 if any(f["severity"] == "error" for f in findings) else 0
    if args.fix_script:
        print(fix_script_report(result, args.fix_script, None if args.anonymise else os.environ.get("USER")))
    elif args.json:
        print(json.dumps(result, indent=2))
    else:
        if args.demo:
            print("Demo: built-in sample data (made up for illustration, not from a real cluster)")
        print(report(result, args.top))

    # Write every requested file even if one of them fails (each failure is reported at once), then exit 2
    failed = False
    if args.csv:
        try:
            write_csv(result, args.csv)
        except OSError as e:
            print("clusterflow: cannot write CSV report: %s" % e, file=sys.stderr)
            failed = True
    if args.html:
        banner = "Demo: built-in sample data (made up for illustration, not from a real cluster)" if args.demo else None
        try:
            with open(args.html, "w", encoding="utf-8") as f:
                f.write(html_report(result, args.top, banner))
        except OSError as e:
            print("clusterflow: cannot write HTML report: %s" % e, file=sys.stderr)
            failed = True
    if args.split_by_user:
        write_user_reports(text, args, result["summary"])  # exits 2 itself if it cannot write
    if failed:
        sys.exit(2)

    return 0


if __name__ == "__main__":
    sys.exit(main())