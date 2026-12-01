"""
Slurm job efficiency analysis functions.
"""

import re
from datetime import datetime, timedelta
from math import ceil

EXPORT_COMMAND = ("sacct -P --units=M -S now-7days --format=JobID,JobName,User,Partition,State,ExitCode,Submit,Eligible,Start,"
                  "Elapsed,Timelimit,AllocCPUS,TotalCPU,ReqMem,MaxRSS,AllocTRES,TRESUsageInAve,TRESUsageInTot > jobs.txt")

KNOWN_COLUMNS = ("JobID", "JobName", "User", "Partition", "State", "Submit", "Eligible", "Start", "End", "Elapsed",
                  "ElapsedRaw", "Timelimit", "AllocCPUS", "NCPUS", "TotalCPU", "CPUTime", "CPUTimeRAW", "ReqMem",
                  "MaxRSS", "AllocTRES", "ReqTRES", "ExitCode", "Account", "NNodes", "AllocNodes",
                  "TRESUsageInAve", "TRESUsageInTot", "AllocMem", "AllocGPUs", "NTasks", "JobIDRaw")
_CANONICAL = dict((c.lower(), c) for c in KNOWN_COLUMNS)


def _canonical(name):
    """Header name in any case (e.g. 'maxrss') -> the usual sacct spelling ('MaxRSS'); unknown names unchanged."""
    name = name.strip().lstrip("﻿")
    return _CANONICAL.get(name.lower(), name)


def parse_tres(text):
    """TRES string 'billing=1,cpu=4,mem=7996M,node=1' -> {'billing': '1', 'cpu': '4', ...}; {} if empty/invalid."""
    out = {}
    for part in (text or "").split(","):
        if "=" in part:
            key, value = part.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def count_gpus(tres_text):
    """Number of GPUs in a TRES string: 'gres/gpu=2' or typed 'gres/gpu:a100=2'. If both forms are listed,
    the untyped total is used (Slurm lists both for the same GPUs). 0 if none or unparseable."""
    tres = parse_tres(tres_text)
    try:
        if "gres/gpu" in tres:
            return int(float(tres["gres/gpu"]))
        return sum(int(float(v)) for k, v in tres.items() if k.startswith("gres/gpu:"))
    except (ValueError, TypeError, OverflowError):
        return 0


def _reject_fixed_width(lines):
    """sacct output without -P has space-padded columns and a '----' line: refuse it with a clear message."""
    words = lines[0].split()
    dashes = len(lines) > 1 and set(lines[1].replace(" ", "")) == {"-"}
    if len(words) > 1 or dashes:
        raise ValueError("This looks like fixed-width sacct output (exported without -P), which cannot be read "
                         "reliably. Re-export with: " + EXPORT_COMMAND)

SKIP_STATES = ("RUNNING", "PENDING", "REQUEUED", "SUSPENDED", "RESIZING")
# The cluster, not the researcher, ended these jobs: their lost time is not the user's waste
SYSTEM_END_STATES = ("PREEMPTED", "NODE_FAIL", "BOOT_FAIL")
# Below this share of jobs with memory figures, memory advice is low confidence
MEMORY_CONFIDENCE_SHARE = 0.5
# Centre settings (v0.37): the engine reads SETTINGS; the CLI's --config FILE can override the defaults
# time_min_runs (v0.39): --time advice waits for more runs than memory/CPU advice; on real Eagle history waiting for 5
# runs instead of 3 cut would-be timeouts from 2.8% to 1.7% (docs/validation-eagle.md)
DEFAULT_SETTINGS = {"min_runs": 3, "time_min_runs": 5, "memory_margin": 1.25,
                    "memory_confidence_share": MEMORY_CONFIDENCE_SHARE}
INT_SETTINGS = ("min_runs", "time_min_runs")
SETTINGS = dict(DEFAULT_SETTINGS)
# --mem advice never goes below this (v0.39, Kelvin2 GPU test): a job that peaked at 6M was told --mem=8M, which
# saves nothing worth having and leaves no room for a slightly bigger input or a library loading
MIN_MEM_ADVICE_MB = 1024


def _mem_advice(peak_mb, margin):
    """Advised --mem in MB: peak x margin, rounded up, at least MIN_MEM_ADVICE_MB."""
    return max(MIN_MEM_ADVICE_MB, int(ceil(peak_mb * margin)))


def load_settings(text):
    """Parse 'key = value' lines (# comments and blank lines ignored) into a dict of known settings; ValueError if bad."""
    out = {}
    for n, line in enumerate(text.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if "=" not in line:
            raise ValueError("line %d: expected key = value" % n)
        key, value = [p.strip() for p in line.split("=", 1)]
        if key not in DEFAULT_SETTINGS:
            raise ValueError("line %d: unknown setting '%s' (known: %s)" % (n, key, ", ".join(sorted(DEFAULT_SETTINGS))))
        try:
            v = int(value) if key in INT_SETTINGS else float(value)
        except ValueError:
            raise ValueError("line %d: '%s' needs a number" % (n, key))
        if ((key in INT_SETTINGS and v < 1) or (key == "memory_margin" and v < 1)
                or (key == "memory_confidence_share" and not 0 <= v <= 1)):
            raise ValueError("line %d: '%s' is out of range" % (n, key))
        out[key] = v
    return out


def apply_settings(overrides):
    """Reset SETTINGS to the defaults, then apply the overrides (a dict from load_settings)."""
    SETTINGS.clear()
    SETTINGS.update(DEFAULT_SETTINGS)
    SETTINGS.update(overrides)


def _finite(x):
    """Return x if it is a finite number >= 0, else None."""
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError, OverflowError):
        return None
    if x != x or x in (float("inf"), float("-inf")) or x < 0:
        return None
    return x


def _safe(fn, *args):
    """Call a parser; any parsing error or non-finite/negative result becomes None."""
    try:
        return _finite(fn(*args))
    except (ValueError, TypeError, OverflowError, IndexError, AttributeError):
        return None


def parse_timestamp(text):
    """Timestamp -> datetime, or None. Accepts sacct text ('YYYY-MM-DDTHH:MM:SS', or with a space) and Unix
    seconds as used by published datasets (returned as UTC)."""
    text = (text or "").strip()
    if text.isdigit() and 9 <= len(text) <= 11:
        try:
            return datetime(1970, 1, 1) + timedelta(seconds=int(text))  # UTC; works on Python 3.6 to 3.13+
        except (ValueError, OverflowError, OSError):
            return None
    return _parse_timestamp_text(text)


def _parse_timestamp_text(text):
    """sacct timestamp 'YYYY-MM-DDTHH:MM:SS' (or with a space) -> datetime, or None ('Unknown', 'None', '', invalid)."""
    if (len(text) == 19 and text[4] == "-" and text[7] == "-" and text[10] in "T " and text[13] == ":"
            and text[16] == ":"):
        digits = text[0:4] + text[5:7] + text[8:10] + text[11:13] + text[14:16] + text[17:19]
        if all(c in "0123456789" for c in digits):  # ASCII digits only (isascii() is Python 3.7+)
            try:
                return datetime(int(text[0:4]), int(text[5:7]), int(text[8:10]),
                                int(text[11:13]), int(text[14:16]), int(text[17:19]))
            except ValueError:
                return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S")
    except (ValueError, TypeError):
        pass
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        pass
    return None


_PLAIN_SECONDS = re.compile(r"^\s*\d+(\.\d+)?\s*$")


def parse_duration(text):
    """Slurm duration -> seconds, or None if missing or unparseable."""
    return _safe(_parse_duration_unsafe, text)


def _parse_duration_unsafe(text):
    """
    Parse Slurm duration strings into seconds.
    
    Args:
        text: Duration string in formats like "MM:SS", "MM:SS.fff", "HH:MM:SS", "D-HH:MM:SS"
        
    Returns:
        float | None: Duration in seconds, or None for None, "", "UNLIMITED", "Partition_Limit", "INVALID" or unparseable
    """
    # A plain number means seconds (published datasets, Slurm *Raw fields). Text with ':' can never match,
    # so skip the regex for the usual HH:MM:SS values (this runs ~6 times per job).
    if text is not None and (not isinstance(text, str) or ":" not in text) and _PLAIN_SECONDS.match(str(text)):
        return float(text)
    if text is None or text == "" or text in ("UNLIMITED", "Partition_Limit", "INVALID"):
        return None
    
    # Handle D-HH:MM:SS format
    if "-" in text:
        days, time_part = text.split("-", 1)
        days = int(days)
        # Slurm's day forms are D-HH, D-HH:MM and D-HH:MM:SS (after a day, two fields are hours:minutes)
        parts = time_part.split(":")
        if len(parts) > 3:
            raise ValueError(text)
        hours, minutes, seconds = map(float, parts + ["0"] * (3 - len(parts)))
        total_seconds = days * 24 * 3600 + hours * 3600 + minutes * 60 + seconds
    # Handle HH:MM:SS format
    elif text.count(":") == 2:
        hours, minutes, seconds = map(float, text.split(":"))
        total_seconds = hours * 3600 + minutes * 60 + seconds
    # Handle MM:SS or MM:SS.fff format
    else:
        minutes, seconds = map(float, text.split(":"))
        total_seconds = minutes * 60 + seconds
    
    return total_seconds


def parse_mem_mb(text):
    """Memory string -> MB, or None if missing or unparseable."""
    return _safe(_parse_mem_mb_unsafe, text)


def _parse_mem_mb_unsafe(text):
    """
    Parse memory strings with optional suffixes into MB.
    
    Args:
        text: Memory string like "4200M", "3.5G", "2048K", "1T", or "512"
        
    Returns:
        float | None: Memory in MB, or None for None, "" or unparseable
    """
    if text is None or text == "":
        return None
    
    # Remove whitespace
    text = text.strip()
    
    # Handle suffixes
    if text.endswith("K"):
        value = float(text[:-1])
        result = value / 1024
    elif text.endswith("M"):
        value = float(text[:-1])
        result = value
    elif text.endswith("G"):
        value = float(text[:-1])
        result = value * 1024
    elif text.endswith("T"):
        value = float(text[:-1])
        result = value * 1024 * 1024
    else:
        # No suffix, assume MB
        try:
            result = float(text)
        except ValueError:
            return None
    
    return result


def parse_req_mem(text, alloc_cpus, nodes=1):
    """Requested memory -> MB (per-CPU 'c' / per-node 'n' suffix), or None if missing or unparseable."""
    return _safe(_parse_req_mem_unsafe, text, alloc_cpus, nodes)


def _parse_req_mem_unsafe(text, alloc_cpus, nodes=1):
    """
    Parse memory request with optional per-CPU or per-node suffix.
    
    Args:
        text: Memory string like "4000Mc", "16Gn", "16G"
        alloc_cpus: Number of allocated CPUs
        nodes: Number of nodes (default 1)
        
    Returns:
        float | None: Memory in MB, or None for None, "" or unparseable
    """
    if text is None or text == "":
        return None
    
    # Remove whitespace
    text = text.strip()
    
    # Check for suffixes
    if text.endswith("c"):
        # Per CPU
        mem_mb = parse_mem_mb(text[:-1])
        if mem_mb is not None:
            return mem_mb * alloc_cpus
    elif text.endswith("n"):
        # Per node
        mem_mb = parse_mem_mb(text[:-1])
        if mem_mb is not None:
            return mem_mb * nodes
    else:
        # Plain memory request
        return parse_mem_mb(text)
    
    return None


_SLURM_MESSAGE = re.compile(r"^\s*﻿?([\w.-]+:\s*)?(error|warning|fatal|info|verbose|debug\d?)\s*:", re.I)


def _is_slurm_message(line):
    """A Slurm log line ('sacct: error: ...', 'sacct: warning: ...') that ends up in the export when stderr is
    redirected too (2>&1) or pasted: not a header or job row. Job IDs and column names never look like this."""
    return ":" in line and _SLURM_MESSAGE.match(line) is not None


def read_sacct(text):
    """
    Read sacct output into list of dictionaries.
    
    Args:
        text: sacct output with header line and rows
        
    Returns:
        list[dict]: List of row dictionaries with stripped keys and values
    """
    if not text:
        return []
    
    lines = [line.strip() for line in text.splitlines() if line.strip() and not _is_slurm_message(line)]

    if not lines:
        return []
    
    # Determine delimiter from header
    header_line = lines[0]
    if "\t" in header_line:
        delimiter = "\t"
    elif "|" in header_line:
        delimiter = "|"
    elif "," in header_line:
        delimiter = ","
    else:
        _reject_fixed_width(lines)
        delimiter = "|"
    
    # Parse header
    headers = [_canonical(h) for h in header_line.split(delimiter)]
    
    # Parse rows
    result = []
    for line in lines[1:]:
        values = [v.strip() for v in line.split(delimiter)]
        # Skip if this line's values match the header names exactly
        if values and _canonical(values[0]) == headers[0] and [_canonical(v) for v in values] == headers:
            continue
        row_dict = {}
        for i, header in enumerate(headers):
            if i < len(values):
                row_dict[header] = values[i].upper() if header == "State" else values[i]
            else:
                row_dict[header] = ""
        result.append(row_dict)
    
    return result


def merge_steps(rows):
    """
    Group rows by JobID prefix and merge steps into parent jobs.
    
    Args:
        rows: List of job dictionaries from read_sacct
        
    Returns:
        list[dict]: Merged job dictionaries with max MaxRSS
    """
    # Group by base JobID (before first ".")
    job_groups = {}
    attempts = {}       # base JobID -> times the job was listed (a requeued job appears again)
    has_parent = set()  # base JobIDs whose current attempt already has its parent row
    for row in rows:
        job_id = row["JobID"]
        # Split on "." to get base job ID
        base_job_id = job_id.split(".", 1)[0]
        
        if "." not in job_id:
            if base_job_id in has_parent:
                # Requeued: the same JobID starts again. Keep only the latest attempt and its own steps.
                job_groups[base_job_id] = []
                attempts[base_job_id] = attempts.get(base_job_id, 1) + 1
            has_parent.add(base_job_id)
        if base_job_id not in job_groups:
            job_groups[base_job_id] = []
        job_groups[base_job_id].append(row)
    
    # Merge steps into parents
    merged_jobs = []
    for base_job_id, job_list in job_groups.items():
        # Find parent (job without ".")
        parent_row = None
        step_rows = []
        
        for row in job_list:
            if "." not in row["JobID"]:
                parent_row = row
            else:
                step_rows.append(row)
        
        # If no parent, skip this group
        if parent_row is None:
            continue
            
        # Create merged job (copy parent)
        merged_job = dict(parent_row)
        
        # Find max MaxRSS among all steps and parent, keeping original text format
        max_rss_mb = None
        winning_row = None
        for row in [parent_row] + step_rows:
            if "MaxRSS" in row and row["MaxRSS"]:
                rss_mb = parse_mem_mb(row["MaxRSS"])
                tot = row.get("TRESUsageInTot")
                # one task per step (the usual case): Tot and Ave are the same text, nothing to estimate
                node_mb = (_node_mem_estimate(row, rss_mb)
                           if tot and row is not parent_row and tot != row.get("TRESUsageInAve") else None)
                if node_mb is not None:
                    rss_mb = node_mb
                    merged_job["_mem_estimated"] = True
                    row = dict(row, MaxRSS="%.2fM" % node_mb)
                if rss_mb is not None:
                    if max_rss_mb is None or rss_mb > max_rss_mb:
                        max_rss_mb = rss_mb
                        winning_row = row
        
        # Set the MaxRSS to the original text of the row with maximum value
        if winning_row is not None and "MaxRSS" in winning_row and winning_row["MaxRSS"]:
            merged_job["MaxRSS"] = winning_row["MaxRSS"]
        else:
            merged_job["MaxRSS"] = ""
        
        # Highest GPU utilisation recorded on the job or any of its steps (TRESUsageInAve gres/gpuutil)
        utils = [_safe(float, parse_tres(r.get("TRESUsageInAve")).get("gres/gpuutil")) for r in [parent_row] + step_rows]
        utils = [u for u in utils if u is not None]
        merged_job["_gpu_util"] = str(max(utils)) if utils else ""

        # Lost step CPU (Kelvin2, 29 Nov 2026): MPI ranks under mpirun's remote `orted` step or under srun
        # record TotalCPU 00:00:00, so the job's TotalCPU misses them; TRESUsageInTot cpu= still has the real
        # figure. Add what each step lost (its TRES cpu above its own TotalCPU). Only steps with under a minute
        # of TotalCPU are checked (cheap text tests first; this runs for every step), never `extern` steps,
        # and small sampling differences are ignored.
        tres_steps = [r for r in step_rows
                      if (r.get("TotalCPU") or "").startswith("00:00")
                      and not r["JobID"].endswith(".extern")
                      and ("cpu=" in (r.get("TRESUsageInTot") or "") or "cpu=" in (r.get("TRESUsageInAve") or ""))
                      and r.get("TotalCPU") != (_tres_cpu_text(r.get("TRESUsageInTot"))
                                                or _tres_cpu_text(r.get("TRESUsageInAve")))]
        parent_cpu = parse_duration(parent_row.get("TotalCPU", "")) if tres_steps else None
        if parent_cpu is not None:
            lost = sum(max(0, (_tres_cpu_s(r) or 0) - (parse_duration(r.get("TotalCPU", "")) or 0)) for r in tres_steps)
            if lost > parent_cpu * 0.05 + 1:
                merged_job["TotalCPU"] = _slurm_time(parent_cpu + lost)
                merged_job["_cpu_from_steps"] = True

        # Slurm often marks the job FAILED while the step that died is OUT_OF_MEMORY: report the real cause
        if not merged_job.get("State", "").startswith("COMPLETED") and any(
                r.get("State", "").startswith("OUT_OF_MEMORY") for r in step_rows):
            merged_job["State"] = "OUT_OF_MEMORY"
        merged_job["_attempts"] = attempts.get(base_job_id, 1)
        merged_jobs.append(merged_job)
    
    return merged_jobs


def _tres_field(text, key):
    """One value of a TRES string ('cpu=..,mem=..'), without parsing the rest (this runs for every step)."""
    if not text:
        return None
    if text.startswith(key + "="):
        i = len(key) + 1
    else:
        i = text.find("," + key + "=")
        if i < 0:
            return None
        i += len(key) + 2
    j = text.find(",", i)
    return text[i:j] if j >= 0 else text[i:]


def _tres_cpu_text(text):
    """The cpu= value of a TRES string."""
    return _tres_field(text, "cpu")


def _node_mem_estimate(row, rss_mb, nodes=None):
    """Per-node memory of a step with several tasks per node (ranks started by srun), else None.
    MaxRSS is then the largest single task, which understates a node (Kelvin2: 937M for a node that held
    ~2.7 GB), and advice from it would cause out-of-memory. Tasks = TRESUsageInTot mem / TRESUsageInAve mem,
    nodes from the step's AllocTRES. Estimate = largest task x tasks per node, capped at the step's total:
    an upper bound, so memory advice errs on the safe side."""
    tot_text = _tres_field(row.get("TRESUsageInTot"), "mem")
    ave_text = _tres_field(row.get("TRESUsageInAve"), "mem")
    if rss_mb is None or not tot_text or not ave_text or tot_text == ave_text:
        return None  # one task (or no data): MaxRSS is already the whole step
    tot, ave = parse_mem_mb(tot_text), parse_mem_mb(ave_text)
    if not tot or not ave:
        return None
    tasks = int(round(tot / ave))
    if nodes is None:
        nodes = _safe(float, _tres_field(row.get("AllocTRES"), "node") or "1") or 1
    per_node = int(ceil(tasks / nodes))
    if per_node <= 1:
        return None
    return min(rss_mb * per_node, tot)


def _tres_cpu_s(row):
    """CPU seconds of one step from TRESUsageInTot cpu=, else TRESUsageInAve cpu= x NTasks (1 if unknown)."""
    tot = _tres_cpu_text(row.get("TRESUsageInTot"))
    tot = parse_duration(tot) if tot else None
    if tot is not None:
        return tot
    ave = _tres_cpu_text(row.get("TRESUsageInAve"))
    ave = parse_duration(ave) if ave else None
    if ave is None:
        return None
    tasks = _safe(float, row.get("NTasks"))
    return ave * (tasks if tasks and tasks >= 1 else 1)


def _start_date(job):
    """Job start date 'YYYY-MM-DD' (falls back to Submit if Start is Unknown/None), or None."""
    ts = parse_timestamp(job.get("Start")) or parse_timestamp(job.get("Submit"))
    return ts.date().isoformat() if ts else None


def percentile(values, p):
    """Nearest-rank percentile (p in 0-100) of a list of numbers; None if empty."""
    if not values:
        return None
    ordered = sorted(values)
    # For median (50th percentile), use the standard definition
    if p == 50 and len(ordered) % 2 == 0:
        # Even number of elements: average of two middle values
        mid1 = ordered[len(ordered) // 2 - 1]
        mid2 = ordered[len(ordered) // 2]
        return (mid1 + mid2) / 2.0
    else:
        k = max(1, int(ceil(p / 100.0 * len(ordered))))
        return ordered[k - 1]


def _hms(seconds):
    seconds = int(seconds)
    return "%02d:%02d:%02d" % (seconds // 3600, (seconds % 3600) // 60, seconds % 60)


def _slurm_time(seconds):
    """Slurm --time value: HH:MM:SS, or D-HH:MM:SS from one day up."""
    seconds = int(seconds)
    days, rest = divmod(seconds, 86400)
    return ("%d-%s" % (days, _hms(rest))) if days else _hms(rest)


def summarize_profiles(results, min_runs=None):
    """Advice per (user, job name) from >= min_runs COMPLETED runs, sized to near-worst runs:
    p90 busy cores x 1.2, largest peak memory x 1.5, p95 run time x 1.5 (rounded up to 15 min).
    Time advice also needs SETTINGS["time_min_runs"] runs (default 5) when that is more than min_runs.
    GPU jobs (v0.39): p90 busy GPUs (gres/gpuutil x GPUs) x 1.2 from runs with GPU utilisation recorded; advice
    only when that is fewer GPUs than the median request. An unused single GPU is left to the per-job advice.
    Memory uses the largest peak, not p95: on real CC-IN2P3 history (docs/validation-eagle.md) it cut would-be
    out-of-memory runs from 2.2% to 0.8% at about the same saving, and an OOM kill loses the whole run.
    Compared with the median request. Sorted by wasted core-hours (desc), then user, name."""
    if min_runs is None:
        min_runs = SETTINGS["min_runs"]
    time_min_runs = max(min_runs, SETTINGS["time_min_runs"])
    groups = {}
    oom_keys, timeout_keys = set(), set()
    for j in results:
        key = (j.get("user", ""), j.get("name"))
        if j["state"].startswith("OUT_OF_MEMORY"):
            oom_keys.add(key)
        if j["state"].startswith("TIMEOUT"):
            timeout_keys.add(key)
        if not j.get("name") or not j["state"].startswith("COMPLETED"):
            continue
        groups.setdefault((j.get("user", ""), j["name"]), []).append(j)
    profiles = []
    for (user, name), runs in groups.items():
        n = len(runs)
        if n < min_runs:
            continue
        cores = [r["cpu_efficiency"] / 100.0 * r["alloc_cpus"] for r in runs if r["cpu_efficiency"] is not None]
        rss = [r["max_rss_mb"] for r in runs if r["max_rss_mb"] is not None]
        req = [r["req_mem_mb"] for r in runs if r["req_mem_mb"] is not None]
        el = [r["elapsed_s"] for r in runs if r["elapsed_s"]]
        limits = [r["elapsed_s"] / (r["time_used"] / 100.0) for r in runs if r["elapsed_s"] and r["time_used"]]
        cpus_req = percentile([r["alloc_cpus"] for r in runs], 50)
        p_cores = percentile(cores, 90) if len(cores) >= min_runs else None
        cpus_need = max(1, int(ceil(p_cores * 1.2))) if p_cores is not None else None
        p_rss = max(rss) if len(rss) >= min_runs else None
        mem_need = _mem_advice(p_rss, 1.5) if p_rss is not None else None
        mem_req = percentile(req, 50)
        p_el = percentile(el, 95) if len(el) >= time_min_runs else None
        time_need = int(ceil(p_el * 1.5 / 900.0)) * 900 if p_el is not None else None
        time_req = percentile(limits, 50)
        # Multi-node runs: CPUs and GPUs are spread over nodes and tasks, so --cpus-per-task / --gpus totals would be
        # wrong (the per-job advice names --nodes / --ntasks instead); memory and time advice still apply
        multi_node = any((r.get("nodes") or 1) > 1 for r in runs)
        gpu_runs = [r for r in runs if r.get("alloc_gpus") and r.get("gpu_utilization") is not None]
        busy_gpus = [r["gpu_utilization"] / 100.0 * r["alloc_gpus"] for r in gpu_runs]
        gpu_alloc = [r["alloc_gpus"] for r in runs if r.get("alloc_gpus")]
        gpus_req = percentile(gpu_alloc, 50) if gpu_alloc else None
        p_gpus = percentile(busy_gpus, 90) if len(busy_gpus) >= min_runs else None
        gpus_need = max(1, int(ceil(p_gpus * 1.2))) if p_gpus is not None else None
        recs = []
        sbatch = []
        if cpus_need is not None and cpus_req and cpus_need < cpus_req and not multi_node:
            recs.append("Across %d runs, at most %.1f cores were busy in 90%% of runs: request --cpus-per-task=%d "
                        "instead of %d." % (len(cores), p_cores, cpus_need, cpus_req))
            sbatch.append("#SBATCH --cpus-per-task=%d" % cpus_need)
        if (user, name) not in oom_keys and mem_need is not None and mem_req is not None and mem_req - mem_need >= 1024:
            recs.append("Across %d runs, peak memory was at most %dM: request --mem=%dM (largest peak + 50%%) instead of "
                        "%dM." % (len(rss), round(p_rss), mem_need, round(mem_req)))
            sbatch.append("#SBATCH --mem=%dM" % mem_need)
        if (user, name) not in timeout_keys and time_need is not None and time_req is not None and time_need < 0.5 * time_req:
            recs.append("Across %d runs, 95%% finished within %s: request --time=%s instead of %s."
                        % (len(el), _hms(p_el), _slurm_time(time_need), _hms(time_req)))
            sbatch.append("#SBATCH --time=%s" % _slurm_time(time_need))
        if gpus_need is not None and gpus_req and gpus_need < gpus_req and not multi_node:
            recs.append("Across %d runs, at most %.1f GPUs were busy in 90%% of runs: request --gpus=%d instead of %d."
                        % (len(busy_gpus), p_gpus, gpus_need, gpus_req))
            sbatch.append("#SBATCH --gpus=%d" % gpus_need)
        profiles.append({
            "user": user, "name": name, "runs": n,
            "measured": dict({"cpu": len(cores), "memory": len(rss), "time": len(el)}, **({"gpu": len(busy_gpus)} if gpus_req else {})),
            "cpus_requested": cpus_req, "cpus_needed": cpus_need,
            "mem_requested_mb": mem_req, "mem_needed_mb": mem_need,
            "time_requested_s": time_req, "time_needed_s": time_need,
            "gpus_requested": gpus_req, "gpus_needed": gpus_need,
            "wasted_core_hours": sum(r["wasted_core_hours"] or 0 for r in runs),
            "recommendations": recs,
            "sbatch": sbatch,
        })
    profiles.sort(key=lambda p: (-p["wasted_core_hours"], p["user"], p["name"]))
    return profiles


WAIT_BANDS = [("up to 1 h", 3600), ("1-4 h", 14400), ("4-12 h", 43200), ("12-24 h", 86400), ("over 24 h", None)]


def summarize_wait_by_limit(results):
    """Median queue wait per time-limit band, bands in WAIT_BANDS order, empty bands left out."""
    waits = {label: [] for label, _ in WAIT_BANDS}
    for j in results:
        if j.get("wait_s") is None or j.get("timelimit_s") is None:
            continue
        for label, top in WAIT_BANDS:
            if top is None or j["timelimit_s"] <= top:
                waits[label].append(j["wait_s"])
                break
    return [{"label": label, "jobs": len(waits[label]), "median_wait_s": float(percentile(waits[label], 50)), "p90_wait_s": float(percentile(waits[label], 90))}
            for label, _ in WAIT_BANDS if waits[label]]


def summarize_trend(results):
    """Group jobs by day (when the export spans 14 days or less) or by week (named after its Monday), oldest first."""
    dated = [j for j in results if j.get("start_date")]
    if not dated:
        return {"period": None, "rows": []}
    parsed = {}

    def as_date(day_text):
        if day_text not in parsed:
            parsed[day_text] = datetime.strptime(day_text, "%Y-%m-%d").date()
        return parsed[day_text]

    days = sorted(as_date(t) for t in {j["start_date"] for j in dated})
    period = "day" if (days[-1] - days[0]).days <= 14 else "week"

    def key(day_text):
        if period == "day":
            return day_text
        d = as_date(day_text)
        return (d - timedelta(days=d.weekday())).isoformat()

    tagged = [dict(j, period=key(j["start_date"])) for j in dated]
    rows = summarize_groups(tagged, "period")
    rows.sort(key=lambda r: r["name"])
    return {"period": period, "rows": rows}


def analyze_job(job):
    """
    Analyze a single job and generate metrics and recommendations.
    
    Args:
        job: Dictionary with job data
        
    Returns:
        dict: Analysis results with metrics and recommendations
    """
    # Extract values
    job_id = job.get("JobID", "")
    name = job.get("JobName", "")
    state = job.get("State", "")
    elapsed_str = job.get("Elapsed", "")
    timelimit_str = job.get("Timelimit", "")
    tres = parse_tres(job.get("AllocTRES")) or parse_tres(job.get("ReqTRES"))
    alloc_cpus_str = job.get("AllocCPUS") or job.get("NCPUS") or tres.get("cpu", "")
    total_cpu_str = job.get("TotalCPU", "")
    req_mem_str = job.get("ReqMem") or tres.get("mem", "") or job.get("AllocMem", "")
    max_rss_str = job.get("MaxRSS", "")
    alloc_gpus = count_gpus(job.get("AllocTRES") or job.get("ReqTRES"))
    if not alloc_gpus:
        alloc_gpus = int(_safe(float, job.get("AllocGPUs")) or 0)
    gpu_util = _safe(float, job.get("_gpu_util")) if alloc_gpus else None
    
    # Parse durations
    elapsed_s = parse_duration(elapsed_str)
    timelimit_s = parse_duration(timelimit_str)
    total_cpu_s = parse_duration(total_cpu_str)
    
    # Parse CPU count
    alloc_cpus = _safe(float, alloc_cpus_str)
    alloc_cpus = int(alloc_cpus) if alloc_cpus is not None and alloc_cpus == int(alloc_cpus) else 0
    
    # Parse memory values
    # --mem is per node and a step's MaxRSS is a per-node peak, but a multi-node ReqMem is the total over all
    # nodes: compare per node (Kelvin2 2-node MPI job read 38% against the total, 77% per node).
    nodes_str = job.get("NNodes") or tres.get("node")
    nodes = _safe(float, nodes_str) if nodes_str else None
    nodes = int(nodes) if nodes is not None and nodes >= 1 and nodes == int(nodes) else 1
    req_mem_mb = parse_req_mem(req_mem_str, alloc_cpus, nodes)
    if not req_mem_mb and req_mem_str == job.get("ReqMem"):
        # ReqMem "0n" / "0" (--mem=0: all of a node's memory, older Slurm) or unreadable: the real allocation is in
        # the TRES mem= (a job total over nodes) or AllocMem
        fallback = parse_req_mem(tres.get("mem", "") or job.get("AllocMem", ""), alloc_cpus, nodes)
        if fallback:
            req_mem_mb = fallback
    if req_mem_mb is not None and nodes > 1:
        req_mem_mb = req_mem_mb / nodes
    max_rss_mb = parse_mem_mb(max_rss_str)
    
    # Calculate metrics
    cpu_efficiency = None
    memory_efficiency = None
    time_used = None
    wasted_core_hours = None
    
    if elapsed_s is not None and elapsed_s > 0:
        if total_cpu_s is not None:
            cpu_efficiency = (total_cpu_s / (elapsed_s * alloc_cpus)) * 100 if alloc_cpus > 0 else None
            if cpu_efficiency is not None and cpu_efficiency > 150:
                cpu_efficiency = None  # accounting artefact (short jobs can report more CPU time than allocated)
                job["_cpu_artefact"] = True
        
        if req_mem_mb is not None and req_mem_mb > 0:
            memory_efficiency = (max_rss_mb / req_mem_mb) * 100 if max_rss_mb is not None else None
    
    if elapsed_s is not None and timelimit_s is not None and timelimit_s > 0:
        time_used = (elapsed_s / timelimit_s) * 100

    # Slurm often loses the CPU time of a job it kills at the time limit and records ~0 s (seen on
    # Kelvin2: 2 min of busy loop recorded as 0.003 s). 0% would count the whole allocation as waste.
    if (state.startswith("TIMEOUT") and total_cpu_s is not None and total_cpu_s < 1
            and elapsed_s is not None and elapsed_s >= 60):
        total_cpu_s = None
        cpu_efficiency = None
        job["_cpu_not_recorded"] = True

    if elapsed_s is not None and total_cpu_s is not None:
        wasted_core_hours = max(0, (elapsed_s * alloc_cpus - total_cpu_s) / 3600)

    # Calculate wait time in seconds
    submit_str = job.get("Submit", "")
    start_str = job.get("Start", "")
    wait_s = None
    wait_from = None
    exit_str = (job.get("ExitCode") or "").split(":")[0]
    exit_code = int(exit_str) if exit_str.isdigit() else None
    if submit_str and start_str and submit_str != "Unknown" and start_str != "None":
        submit_dt = parse_timestamp(submit_str)
        start_dt = parse_timestamp(start_str)
        if submit_dt and start_dt:
            # Only calculate wait time if start is after or equal to submit
            diff = (start_dt - submit_dt).total_seconds()
            if diff >= 0:
                wait_s = diff
                wait_from = "Submit"
    # Eligible leaves out time the job was held or waiting on a dependency: use it when it is valid
    eligible_str = job.get("Eligible", "")
    if eligible_str and eligible_str != "Unknown" and start_str and start_str not in ("None", "Unknown"):
        eligible_dt = parse_timestamp(eligible_str)
        start_dt = parse_timestamp(start_str)
        if eligible_dt and start_dt and (start_dt - eligible_dt).total_seconds() >= 0:
            wait_s = (start_dt - eligible_dt).total_seconds()
            wait_from = "Eligible"

    # Generate recommendations
    
    # Generate recommendations
    recommendations = []
    
    # Check for out of memory or timeout states
    if state.startswith("OUT_OF_MEMORY"):
        rec = "Job ran out of memory: request more memory"
        if max_rss_mb is not None:
            mem_req = ceil(max(max_rss_mb, req_mem_mb or 0) * 1.5)
            rec += f" (e.g. --mem={mem_req}M)."
        else:
            rec += "."
        recommendations.append(rec)
    elif state.startswith("TIMEOUT"):
        recommendations.append("Job hit its time limit: request more time or add checkpointing.")
    
    completed = state.startswith("COMPLETED")
    if completed and gpu_util is not None and alloc_gpus >= 1 and gpu_util < 50:
        new_gpus = max(1, ceil(alloc_gpus * gpu_util / 100 * 1.2))
        if alloc_gpus > 1 and new_gpus < alloc_gpus:
            recommendations.append("GPU utilisation is %.1f%% on %d GPUs: request --gpus=%d instead, or check the work "
                                   "is spread across all GPUs." % (gpu_util, alloc_gpus, new_gpus))
        elif gpu_util < 30:
            recommendations.append("GPU utilisation is %.1f%% on %d GPU%s: check that the job really uses the GPU."
                                   % (gpu_util, alloc_gpus, "" if alloc_gpus == 1 else "s"))
    # Single-core job that mostly waited (no CPU count to lower, but worth a look)
    if (completed and alloc_cpus == 1 and cpu_efficiency is not None and cpu_efficiency < 25
            and elapsed_s is not None and elapsed_s >= 600):
        recommendations.append("CPU was busy only %.1f%% of the run: the job mostly waited (file input/output, network "
                               "or sleep). Worth checking it is not stuck waiting." % cpu_efficiency)
    # CPU efficiency recommendation
    if completed and cpu_efficiency is not None and cpu_efficiency < 50 and alloc_cpus > 1:
        new_cpus = max(1, ceil(alloc_cpus * cpu_efficiency / 100 * 1.2))
        if nodes > 1:
            recommendations.append(f"CPU efficiency is {cpu_efficiency:.1f}% across {nodes} nodes: request fewer nodes or tasks (--nodes / --ntasks), or check the code really runs in parallel.")
        else:
            recommendations.append(f"CPU efficiency is {cpu_efficiency:.1f}%: request --cpus-per-task={new_cpus} instead of {alloc_cpus}, or check the code really runs in parallel.")
    
    if completed and memory_efficiency is not None and memory_efficiency < 50:
        new_mem = _mem_advice(max_rss_mb, SETTINGS["memory_margin"]) if max_rss_mb is not None else None
        if new_mem is not None and req_mem_mb - new_mem >= 1024:
            recommendations.append(f"Memory efficiency is {memory_efficiency:.1f}%: request --mem={new_mem}M instead"
                                   + (" (per node)." if nodes > 1 else "."))
    
    # Above 100% on a job that finished: Slurm enforces the limit, so the figure is almost always shared
    # memory counted once per process (fork, MPI). Asking for more would be the wrong advice.
    if job.get("_mem_estimated") and memory_efficiency is not None and memory_efficiency > 90:
        recommendations.append(f"Memory per node is estimated at up to {memory_efficiency:.1f}% of the request "
                               "(largest task x tasks per node, an upper bound): keep --mem as it is.")
    elif completed and memory_efficiency is not None and memory_efficiency > 100:
        recommendations.append(f"Peak memory was reported as {memory_efficiency:.1f}% of the request, yet the job "
                               "finished: Slurm probably counted memory shared between processes more than once "
                               "(common after fork or with MPI). Check real use (seff, or a test run) before "
                               "changing --mem.")
    # High memory efficiency warning
    elif memory_efficiency is not None and memory_efficiency > 90 and not state.startswith("OUT_OF_MEMORY"):
        recommendations.append(f"Peak memory is {memory_efficiency:.1f}% of the request: the job is close to its memory limit, request a little more to be safe.")
    
    # Time usage recommendation
    if completed and elapsed_s is not None and elapsed_s > 0 and time_used is not None and time_used < 25:
        # Calculate new time limit (elapsed * 1.5 rounded up to next 15 min)
        new_time_limit_s = elapsed_s * 1.5
        # Round up to next multiple of 900 seconds (15 minutes)
        rounded_seconds = ceil(new_time_limit_s / 900) * 900
        
        # Convert back to HH:MM:SS format
        hours = int(rounded_seconds // 3600)
        minutes = int((rounded_seconds % 3600) // 60)
        seconds = int(rounded_seconds % 60)
        new_limit_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        
        if timelimit_s is not None and rounded_seconds < timelimit_s:   # never "shorten" to the same limit
            recommendations.append(f"Only {time_used:.1f}% of the time limit was used: request --time={new_limit_str} instead.")
    
    system_ended = state.startswith(SYSTEM_END_STATES)
    if system_ended:
        # Preemption, node or boot failure: not the user's waste, nothing to advise
        recommendations = []
        if wasted_core_hours is not None:
            wasted_core_hours = 0.0

    return {
        "job_id": job_id,
        "name": name,
        "state": state,
        "elapsed_s": elapsed_s,
        "alloc_cpus": alloc_cpus,
        "cpu_efficiency": cpu_efficiency,
        "memory_efficiency": memory_efficiency,
        "time_used": time_used,
        "wasted_core_hours": wasted_core_hours,
        "wait_s": wait_s,
        "wait_from": wait_from,
        "exit_code": exit_code,
        "timelimit_s": timelimit_s,
        "array_id": job_id.split(".")[0].split("_")[0] if "_" in job_id.split(".")[0] else None,
        "max_rss_mb": max_rss_mb,
        "req_mem_mb": req_mem_mb,
        "nodes": nodes,
        "alloc_gpus": alloc_gpus,
        "gpu_hours": alloc_gpus * elapsed_s / 3600 if alloc_gpus and elapsed_s is not None else None,
        "gpu_utilization": gpu_util,
        "start_date": _start_date(job),
        "recommendations": recommendations,
        "system_ended": system_ended,
        "attempts": int(job.get("_attempts") or 1),
        "user": job.get("User", "") or "",
        "partition": job.get("Partition", "") or ""
    }


def summarize_groups(results, key):
    """Group analysed jobs by results[i][key]; return a list of dicts sorted by wasted_core_hours (desc), then name."""
    # name = the value, or "(unknown)" if it is "".
    # each group dict: {"name", "job_count", "avg_cpu_efficiency", "avg_memory_efficiency", "wasted_core_hours"}
    # averages ignore None values and are None if nothing to average; wasted_core_hours sums non-None values (0.0 if none).
    # sort: key=lambda g: (-g["wasted_core_hours"], g["name"])
    
    groups = {}
    for job in results:
        value = job.get(key, "")
        if value == "":
            name = "(unknown)"
        else:
            name = value
        if name not in groups:
            groups[name] = {
                "name": name,
                "job_count": 0,
                "avg_cpu_efficiency": None,
                "avg_memory_efficiency": None,
                "wasted_core_hours": 0.0,
                "avg_wait_s": None,
                "gpu_hours": None,
                "_cpu_n": 0,
                "_mem_n": 0,
                "_wait_n": 0
            }
        group = groups[name]
        group["job_count"] += 1
        
        # Handle wasted core hours (sum)
        wasted_core_hours = job.get("wasted_core_hours")
        if wasted_core_hours is not None:
            group["wasted_core_hours"] += wasted_core_hours
        
        # Handle averages
        cpu_eff = job.get("cpu_efficiency")
        mem_eff = job.get("memory_efficiency")
        
        if cpu_eff is not None:
            if group["avg_cpu_efficiency"] is None:
                group["avg_cpu_efficiency"] = cpu_eff
            else:
                group["avg_cpu_efficiency"] += cpu_eff
            group["_cpu_n"] += 1
        
        if mem_eff is not None:
            if group["avg_memory_efficiency"] is None:
                group["avg_memory_efficiency"] = mem_eff
            else:
                group["avg_memory_efficiency"] += mem_eff
            group["_mem_n"] += 1

        if job.get("gpu_hours") is not None:
            group["gpu_hours"] = (group["gpu_hours"] or 0) + job["gpu_hours"]

        wait_s = job.get("wait_s")
        if wait_s is not None:
            group["avg_wait_s"] = (group["avg_wait_s"] or 0) + wait_s
            group["_wait_n"] += 1

    # Convert sums to averages where applicable
    for group in groups.values():
        if group["avg_cpu_efficiency"] is not None:
            group["avg_cpu_efficiency"] /= group["_cpu_n"]
        if group["avg_memory_efficiency"] is not None:
            group["avg_memory_efficiency"] /= group["_mem_n"]
        if group["avg_wait_s"] is not None:
            group["avg_wait_s"] /= group["_wait_n"]

        # Remove helper keys
        del group["_cpu_n"]
        del group["_mem_n"]
        del group["_wait_n"]
    
    # Convert to list and sort
    result = list(groups.values())
    result.sort(key=lambda g: (-g["wasted_core_hours"], g["name"]))
    
    return result


def summarize_arrays(results):
    """One entry per job array with at least 2 tasks, sorted by wasted core-hours (desc), then array_id.
    Advice uses only COMPLETED tasks; failed tasks are counted and reported."""
    # Algorithm:
    # - groups = {} keyed by job["array_id"] (skip jobs whose array_id is None); keep insertion order (use a list of keys).
    # - For each group with len(tasks) >= 2:
    #     done = [t for t in tasks if t["state"].startswith("COMPLETED")]
    #     n = len(tasks); nd = len(done)
    #     states: dict counting t["state"].split()[0] if t["state"] else "UNKNOWN"   (e.g. "CANCELLED by 12" -> "CANCELLED")
    #     cpu_vals = [t["cpu_efficiency"] for t in done if t["cpu_efficiency"] is not None]
    #     mem_vals = [t["memory_efficiency"] for t in done if t["memory_efficiency"] is not None]
    #     avg_cpu = sum(cpu_vals)/len(cpu_vals) if cpu_vals else None   (same for avg_mem)
    #     rss = [t["max_rss_mb"] for t in done if t["max_rss_mb"] is not None]; peak = max(rss) if rss else None
    #     req = [t["req_mem_mb"] for t in done if t["req_mem_mb"] is not None]; req_mb = max(req) if req else None
    #     cpus = max([t["alloc_cpus"] for t in done] or [0])
    #     wasted = sum(t["wasted_core_hours"] for t in tasks if t["wasted_core_hours"] is not None)
    #     oom = states.get("OUT_OF_MEMORY", 0); timeouts = states.get("TIMEOUT", 0)
    #     recs = []
    #     if oom: recs.append("%d of %d tasks ran out of memory: request more memory for this array." % (oom, n))
    #     if timeouts: recs.append("%d of %d tasks hit the time limit: request more time or add checkpointing." % (timeouts, n))
    #     if avg_cpu is not None and avg_cpu < 50 and cpus > 1:
    #         new_cpus = max(1, ceil(cpus * avg_cpu / 100 * 1.2))
    #         recs.append("Average CPU efficiency over %d tasks is %.1f%%: request --cpus-per-task=%d instead of %d." % (nd, avg_cpu, new_cpus, cpus))
    #     if peak is not None and req_mb is not None and req_mb - ceil(peak * 1.25) >= 1024:
    #         recs.append("Peak memory over %d tasks is %dM of %dM requested: request --mem=%dM for this array." % (nd, round(peak), round(req_mb), ceil(peak * 1.25)))
    #     if not timeouts:
    #         pairs = [(t["elapsed_s"], t["time_used"]) for t in done if t["elapsed_s"] and t["time_used"] is not None]
    #         if pairs:
    #             longest, used = max(pairs)
    #             if used < 25:
    #                 limit = ceil(longest * 1.5 / 900) * 900
    #                 recs.append("The longest of %d tasks used %.1f%% of the time limit: request --time=%02d:%02d:00 for this array." % (nd, used, limit // 3600, (limit % 3600) // 60))
    #     entry = {"array_id": key, "name": tasks[0]["name"], "user": tasks[0].get("user", ""), "task_count": n,
    #              "states": states, "avg_cpu_efficiency": avg_cpu, "avg_memory_efficiency": avg_mem,
    #              "peak_memory_mb": peak, "wasted_core_hours": wasted, "recommendations": recs}
    # - Sort the entries with key=lambda e: (-e["wasted_core_hours"], e["array_id"]) and return the list.
    
    groups = {}
    keys = []
    for job in results:
        array_id = job.get("array_id")
        if array_id is None:
            continue
        if array_id not in groups:
            groups[array_id] = []
            keys.append(array_id)
        groups[array_id].append(job)
    
    entries = []
    for key in keys:
        tasks = groups[key]
        if len(tasks) < 2:
            continue
            
        # Filter completed tasks
        done = [t for t in tasks if t["state"].startswith("COMPLETED")]
        n = len(tasks)
        nd = len(done)
        
        # Count states
        states = {}
        for t in tasks:
            state = t.get("state", "")
            if state:
                state_key = state.split()[0]
            else:
                state_key = "UNKNOWN"
            states[state_key] = states.get(state_key, 0) + 1
        
        # CPU and memory efficiency
        cpu_vals = [t["cpu_efficiency"] for t in done if t["cpu_efficiency"] is not None]
        mem_vals = [t["memory_efficiency"] for t in done if t["memory_efficiency"] is not None]
        
        avg_cpu = sum(cpu_vals) / len(cpu_vals) if cpu_vals else None
        avg_mem = sum(mem_vals) / len(mem_vals) if mem_vals else None
        
        # Memory metrics
        rss = [t["max_rss_mb"] for t in done if t["max_rss_mb"] is not None]
        peak = max(rss) if rss else None
        
        req = [t["req_mem_mb"] for t in done if t["req_mem_mb"] is not None]
        req_mb = max(req) if req else None
        
        cpus = max([t["alloc_cpus"] for t in done] or [0])
        
        # Wasted core hours
        wasted = sum(t["wasted_core_hours"] for t in tasks if t["wasted_core_hours"] is not None)
        
        # Failures
        oom = states.get("OUT_OF_MEMORY", 0)
        timeouts = states.get("TIMEOUT", 0)
        
        # Recommendations
        recs = []
        if oom:
            top = max([t["max_rss_mb"] for t in tasks if t["max_rss_mb"] is not None]
                      + [t["req_mem_mb"] for t in tasks if t["req_mem_mb"] is not None] or [0])
            if top:
                recs.append("%d of %d tasks ran out of memory: request more memory for this array (e.g. --mem=%dM)."
                            % (oom, n, ceil(top * 1.5)))
            else:
                recs.append("%d of %d tasks ran out of memory: request more memory for this array." % (oom, n))
        if timeouts:
            recs.append("%d of %d tasks hit the time limit: request more time or add checkpointing." % (timeouts, n))
        if avg_cpu is not None and avg_cpu < 50 and cpus > 1:
            new_cpus = max(1, ceil(cpus * avg_cpu / 100 * 1.2))
            recs.append("Average CPU efficiency over %d tasks is %.1f%%: request --cpus-per-task=%d instead of %d." % (nd, avg_cpu, new_cpus, cpus))
        if not oom and peak is not None and req_mb is not None and req_mb - _mem_advice(peak, SETTINGS["memory_margin"]) >= 1024:
            recs.append("Peak memory over %d tasks is %dM of %dM requested: request --mem=%dM for this array." % (nd, round(peak), round(req_mb), _mem_advice(peak, SETTINGS["memory_margin"])))
        if not timeouts:
            pairs = [(t["elapsed_s"], t["time_used"]) for t in done if t["elapsed_s"] and t["time_used"] is not None]
            if pairs:
                longest, used = max(pairs)
                limit = ceil(longest * 1.5 / 900) * 900
                if 0 < used < 25 and limit < longest / (used / 100.0):      # only when it shortens the current limit
                    recs.append("The longest of %d tasks used %.1f%% of the time limit: request --time=%02d:%02d:00 for this array." % (nd, used, limit // 3600, (limit % 3600) // 60))
        
        entry = {"array_id": key, "name": tasks[0]["name"], "user": tasks[0].get("user", ""), "task_count": n,
                   "states": states, "avg_cpu_efficiency": avg_cpu, "avg_memory_efficiency": avg_mem,
                   "peak_memory_mb": peak, "wasted_core_hours": wasted, "recommendations": recs}
        entries.append(entry)
    
    # Sort by wasted core hours (descending) then array_id
    entries.sort(key=lambda e: (-e["wasted_core_hours"], e["array_id"]))
    
    return entries


def summarize_outcomes(jobs):
    """How jobs ended, and the most common non-zero exit codes of FAILED jobs: (outcomes, top_exit_codes)."""
    outcomes = {"completed": 0, "failed": 0, "cancelled": 0, "out_of_memory": 0, "timeout": 0, "system": 0, "other": 0}
    codes = {}
    for j in jobs:
        first = (j["state"].split() or [""])[0]
        if j["system_ended"]:
            outcomes["system"] += 1
        elif first in ("COMPLETED", "FAILED", "CANCELLED", "OUT_OF_MEMORY", "TIMEOUT"):
            outcomes[first.lower()] += 1
        else:
            outcomes["other"] += 1
        if first == "FAILED" and j["exit_code"]:
            codes[j["exit_code"]] = codes.get(j["exit_code"], 0) + 1
    top = sorted(codes.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return outcomes, [[c, n] for c, n in top]


def _memory_confidence_warning(jobs, column_warnings):
    """Note when memory figures exist for too few jobs (unless a missing-column note already says why)."""
    n = len(jobs)
    have = sum(1 for j in jobs if j["memory_efficiency"] is not None)
    if not n or have >= SETTINGS["memory_confidence_share"] * n:
        return []
    if any(w.startswith("MaxRSS column missing") or w.startswith("ReqMem column missing") for w in column_warnings):
        return []
    return ["Memory figures are missing for %d of %d jobs: memory advice is low confidence." % (n - have, n)]


def _requeued_warning(jobs):
    """Note about jobs listed more than once (requeued); only their last attempt is analysed."""
    n = sum(1 for j in jobs if j["attempts"] > 1)
    if not n:
        return []
    if n == 1:
        return ["1 job was requeued (listed more than once): only its last attempt is analysed."]
    return ["%d jobs were requeued (listed more than once): only their last attempt is analysed." % n]


def _system_ended_warning(jobs):
    """Note about jobs the cluster ended (preempted, node or boot failure); they are not counted as waste."""
    n = sum(1 for j in jobs if j["system_ended"])
    if not n:
        return []
    return ["%d %s ended by the system (preempted, node failure or boot failure): not counted as waste."
            % (n, "job" if n == 1 else "jobs")]


def _artefact_warning(jobs):
    """Note about jobs whose CPU time exceeded their allocation (their CPU efficiency is ignored)."""
    n = sum(1 for j in jobs if j.get("_cpu_artefact"))
    if not n:
        return []
    return ["%d %s reported more CPU time than %s allocated (a Slurm accounting artefact); "
            "%s CPU efficiency is ignored." % (n, "job" if n == 1 else "jobs", "it was" if n == 1 else "they were",
                                              "its" if n == 1 else "their")]


def _cpu_not_recorded_warning(jobs):
    """Note about timed-out jobs whose CPU time Slurm did not record (their CPU and waste are left out)."""
    n = sum(1 for j in jobs if j.get("_cpu_not_recorded"))
    if not n:
        return []
    return ["%d timed-out %s no CPU time recorded (Slurm often loses it when it kills a job); "
            "%s CPU efficiency and waste are left out." % (n, "job has" if n == 1 else "jobs have",
                                                          "its" if n == 1 else "their")]


def _mem_estimated_warning(jobs):
    """Note about jobs with several tasks per node, whose per-node memory is an upper-bound estimate."""
    n = sum(1 for j in jobs if j.get("_mem_estimated"))
    if not n:
        return []
    return ["%d %s several tasks per node (e.g. MPI ranks started by srun): memory per node is estimated as the "
            "largest task x tasks per node, an upper bound, so memory advice errs on the safe side."
            % (n, "job has" if n == 1 else "jobs have")]


def _column_warnings(headers):
    """Plain-English notes about columns the export lacks, so the user knows which figures are unavailable."""
    def has(*cols):
        return any(c in headers for c in cols)
    warnings = []
    if not has("Elapsed"):
        warnings.append("Elapsed column missing: efficiencies and wasted core-hours are not available.")
    if not has("TotalCPU"):
        warnings.append("TotalCPU column missing: CPU efficiency is not available.")
    if not has("AllocCPUS", "NCPUS", "AllocTRES", "ReqTRES"):
        warnings.append("AllocCPUS column missing: CPU efficiency is not available.")
    if not has("MaxRSS"):
        warnings.append("MaxRSS column missing: memory efficiency is not available.")
    if not has("ReqMem", "AllocTRES", "ReqTRES", "AllocMem"):
        warnings.append("ReqMem column missing: memory efficiency is not available.")
    if not has("Timelimit"):
        warnings.append("Timelimit column missing: time-limit advice is not available.")
    return warnings


def _read_jobs(text):
    """Parse sacct text, check the required columns and merge job steps. Returns (rows, merged jobs).
    Raises ValueError if required columns are missing from the header."""
    rows = read_sacct(text)
    headers = set(rows[0].keys()) if rows else _header_columns(text)
    missing_columns = {"JobID", "State"} - headers
    if missing_columns:
        raise ValueError("Missing columns in sacct header: %s. Export with: %s"
                         % (", ".join(sorted(missing_columns)), EXPORT_COMMAND))
    if not rows:
        raise ValueError("No jobs in the sacct data: the header is there but no job rows follow. "
                         "Widen the time range (sacct -S now-30days, or --days 30) or check the user.")
    return rows, merge_steps(rows)


def _header_columns(text):
    """Canonical column names from the first non-empty line of sacct text, or an empty set.
    Lets a header-only export be told apart from one that lacks the required columns."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not _is_slurm_message(line):
            delimiter = next((d for d in ("\t", "|", ",") if d in line), "|")
            return {_canonical(h) for h in line.split(delimiter)}
    return set()


def analyze(text, user=None):
    """Analyse sacct output: {"jobs", "skipped", "warnings", "summary"}.
    With `user`, only that user's jobs are analysed. Raises ValueError if required columns are missing."""
    rows, jobs = _read_jobs(text)
    if user is not None:
        jobs = [j for j in jobs if j.get("User", "") == user]
    return _summarise(rows, jobs)


def analyze_by_user(text):
    """{user: analyze(text, user=user)} for every non-empty user, sorted by user, parsing the text only once."""
    rows, jobs = _read_jobs(text)
    groups = {}
    for j in jobs:
        if j.get("User"):
            groups.setdefault(j["User"], []).append(j)
    return {u: _summarise(rows, groups[u]) for u in sorted(groups)}


def _summarise(rows, jobs):
    """Analyse merged jobs and build the result (rows are used only for their column names)."""
    # Skip running, pending, requeued, suspended, and resizing jobs
    skipped = 0
    filtered_jobs = []
    for job in jobs:
        state = job.get("State", "")
        if any(state.startswith(skip_state) for skip_state in SKIP_STATES):
            skipped += 1
        else:
            filtered_jobs.append(job)
    
    # Analyze jobs
    analyzed_jobs = [analyze_job(job) for job in filtered_jobs]
    
    # Calculate summary statistics
    job_count = len(analyzed_jobs)
    total_wasted_core_hours = 0
    
    avg_cpu_efficiency = None
    avg_memory_efficiency = None
    
    cpu_efficiencies = []
    memory_efficiencies = []
    
    for job in analyzed_jobs:
        if job["wasted_core_hours"] is not None:
            total_wasted_core_hours += job["wasted_core_hours"]
        
        if job["cpu_efficiency"] is not None:
            cpu_efficiencies.append(job["cpu_efficiency"])
        
        if job["memory_efficiency"] is not None:
            memory_efficiencies.append(job["memory_efficiency"])
    
    if not any(j["wasted_core_hours"] is not None for j in analyzed_jobs):
        total_wasted_core_hours = None  # unknown (e.g. no CPU data), not zero

    if cpu_efficiencies:
        avg_cpu_efficiency = sum(cpu_efficiencies) / len(cpu_efficiencies)
    
    if memory_efficiencies:
        avg_memory_efficiency = sum(memory_efficiencies) / len(memory_efficiencies)

    gpu_jobs = [j for j in analyzed_jobs if j["alloc_gpus"]]
    gpu_hours = [j["gpu_hours"] for j in gpu_jobs if j["gpu_hours"] is not None]
    gpu_utils = [j["gpu_utilization"] for j in gpu_jobs if j["gpu_utilization"] is not None]
    total_gpu_hours = sum(gpu_hours) if gpu_hours else None
    avg_gpu_utilization = sum(gpu_utils) / len(gpu_utils) if gpu_utils else None
    idle = [j["gpu_hours"] * (1 - j["gpu_utilization"] / 100) for j in gpu_jobs
            if j["gpu_hours"] is not None and j["gpu_utilization"] is not None and not j["system_ended"]]
    idle_gpu_hours = sum(idle) if idle else None

    waits = [j["wait_s"] for j in analyzed_jobs if j["wait_s"] is not None]
    avg_wait_s = sum(waits) / len(waits) if waits else None
    max_wait_s = max(waits) if waits else None

    # Get header columns from rows to check for User and Partition
    headers = set()
    if rows:
        headers = set(rows[0].keys())
    
    # Build by_user and by_partition summaries
    by_user = []
    by_partition = []
    
    if "User" in headers:
        by_user = summarize_groups(analyzed_jobs, "user")
    
    if "Partition" in headers:
        by_partition = summarize_groups(analyzed_jobs, "partition")
    
    outcomes, top_exit_codes = summarize_outcomes(analyzed_jobs)
    return {
        "jobs": analyzed_jobs,
        "skipped": skipped,
        "warnings": _column_warnings(headers) + _memory_confidence_warning(analyzed_jobs, _column_warnings(headers)) + (
            ["TRESUsageInAve column missing: GPU utilisation is not available."]
            if gpu_jobs and "TRESUsageInAve" not in headers else []) + _artefact_warning(filtered_jobs)
            + _cpu_not_recorded_warning(filtered_jobs) + _mem_estimated_warning(filtered_jobs)
            + _system_ended_warning(analyzed_jobs) + _requeued_warning(analyzed_jobs),
        "summary": {
            "job_count": job_count,
            "system_ended_count": sum(1 for j in analyzed_jobs if j["system_ended"]),
            "requeued_count": sum(1 for j in analyzed_jobs if j["attempts"] > 1),
            "data_quality": {
                "jobs": job_count,
                "cpu": sum(1 for j in analyzed_jobs if j["cpu_efficiency"] is not None),
                "memory": sum(1 for j in analyzed_jobs if j["memory_efficiency"] is not None),
                "time": sum(1 for j in analyzed_jobs if j["time_used"] is not None),
            },
            "outcomes": outcomes,
            "top_exit_codes": top_exit_codes,
            "avg_cpu_efficiency": avg_cpu_efficiency,
            "avg_memory_efficiency": avg_memory_efficiency,
            "total_wasted_core_hours": total_wasted_core_hours,
            "avg_wait_s": avg_wait_s,
            "max_wait_s": max_wait_s,
            "wait_from": ("Eligible" if any(j["wait_from"] == "Eligible" for j in analyzed_jobs)
                          else "Submit" if waits else None),
            "gpu_job_count": len(gpu_jobs),
            "total_gpu_hours": total_gpu_hours,
            "avg_gpu_utilization": avg_gpu_utilization,
            "idle_gpu_hours": idle_gpu_hours,
            "trend": summarize_trend(analyzed_jobs),
            "wait_by_limit": summarize_wait_by_limit(analyzed_jobs),
            "profiles": summarize_profiles(analyzed_jobs),
            "arrays": summarize_arrays(analyzed_jobs),
            "by_user": by_user,
            "by_partition": by_partition
        }
    }


# ---- live: jobs still running (sacct for the request, sstat for usage so far) ----------------------------------
LIVE_SACCT_FORMAT = ("JobIDRaw,JobID,JobName,User,Partition,State,Elapsed,Timelimit,AllocCPUS,TotalCPU,ReqMem,"
                     "AllocTRES,NNodes,TRESUsageInTot")
LIVE_SSTAT_FORMAT = "JobID,NTasks,MaxRSS,TRESUsageInAve,TRESUsageInTot"


def analyze_live(sacct_text, sstat_text, after_s=600):
    """Running jobs judged on their usage so far. sacct gives the request (JobIDRaw maps array tasks: sstat
    reports them under their raw ID); sstat gives live CPU seconds (TRESUsageInTot cpu=) and memory of the
    running steps; steps that already ended count with their sacct TotalCPU. Jobs running under `after_s`
    seconds are not judged (start-up). Returns a list of dicts, most idle core-hours first."""
    jobs, steps_done = {}, {}
    for r in read_sacct(sacct_text):
        jid = r.get("JobID", "")
        raw = (r.get("JobIDRaw") or jid).split(".", 1)[0]
        if "." in jid:
            if not r.get("State", "").startswith("RUNNING") and not jid.endswith(".extern"):
                # an ended srun step can have lost its TotalCPU too: take the larger of it and TRES cpu=
                done = max(parse_duration(r.get("TotalCPU", "")) or 0, _tres_cpu_s(r) or 0)
                steps_done[raw] = steps_done.get(raw, 0) + done
        elif r.get("State", "").startswith("RUNNING"):
            jobs[raw] = r
    # sstat rows carry no AllocTRES: use the job's node count for the per-node memory estimate
    job_nodes = dict((raw, int(_safe(float, j.get("NNodes") or parse_tres(j.get("AllocTRES")).get("node") or "1") or 1))
                     for raw, j in jobs.items())
    usage, seen = {}, set()
    for r in read_sacct(sstat_text) if sstat_text and sstat_text.strip() else []:
        jid = r.get("JobID", "")
        raw = jid.split(".", 1)[0]
        if raw not in jobs or jid in seen or jid.endswith(".extern"):
            continue
        seen.add(jid)
        u = usage.setdefault(raw, {"cpu_s": 0.0, "rss_mb": None})
        u["cpu_s"] += _tres_cpu_s(r) or 0
        rss = parse_mem_mb(r.get("MaxRSS", ""))
        node = (_node_mem_estimate(r, rss, job_nodes[raw])
                if r.get("TRESUsageInTot") != r.get("TRESUsageInAve") else None)
        rss = node if node is not None else rss
        if rss is not None and (u["rss_mb"] is None or rss > u["rss_mb"]):
            u["rss_mb"] = rss
    out = []
    for raw, j in jobs.items():
        tres = parse_tres(j.get("AllocTRES"))
        cpus = int(_safe(float, j.get("AllocCPUS") or tres.get("cpu") or "0") or 0)
        nodes = int(_safe(float, j.get("NNodes") or tres.get("node") or "1") or 1)
        elapsed = parse_duration(j.get("Elapsed", "")) or 0
        limit = parse_duration(j.get("Timelimit", ""))
        req = parse_req_mem(j.get("ReqMem") or tres.get("mem", ""), cpus, nodes)
        req_node = req / nodes if req else None
        u = usage.get(raw)
        cpu_s = (u["cpu_s"] + steps_done.get(raw, 0)) if u else None
        cpu_pct = cpu_s / (elapsed * cpus) * 100 if cpu_s is not None and elapsed > 0 and cpus else None
        mem_pct = u["rss_mb"] / req_node * 100 if u and u["rss_mb"] is not None and req_node else None
        idle_now = (elapsed * cpus - cpu_s) / 3600.0 if cpu_s is not None else None
        idle_if_runs_on = None
        if cpu_pct is not None and limit and limit > elapsed:
            idle_if_runs_on = (limit - elapsed) * cpus * max(0.0, 1 - cpu_pct / 100.0) / 3600.0
        out.append({"job_id": j.get("JobID"), "name": j.get("JobName"), "user": j.get("User", ""),
                    "elapsed_s": elapsed, "timelimit_s": limit, "cpus": cpus, "nodes": nodes,
                    "cpu_efficiency": cpu_pct, "memory_efficiency": mem_pct,
                    "idle_core_hours": idle_now, "idle_core_hours_if_it_runs_to_limit": idle_if_runs_on,
                    "advice": _live_advice(j.get("JobID"), elapsed, after_s, cpus, cpu_pct, mem_pct,
                                           idle_if_runs_on)})
    out.sort(key=lambda x: -(x["idle_core_hours"] or 0))
    return out


def _live_advice(job_id, elapsed, after_s, cpus, cpu_pct, mem_pct, idle_ahead):
    """Plain-English verdict for one running job."""
    if elapsed < after_s:
        return ["Running for under %d min: too early to judge." % round(after_s / 60.0)]
    if cpu_pct is None:
        return ["No usage figures yet (sstat has none for this job)."]
    advice = []
    if cpu_pct < 5:
        advice.append("Almost no CPU use so far (%.1f%%): the job may be stuck or waiting (input, network, a "
                      "lock). Check its output; if it is stuck, cancel it with: scancel %s" % (cpu_pct, job_id))
    elif cpu_pct < 50 and cpus > 1 and max(1, int(ceil(cpus * cpu_pct / 100.0 * 1.2))) < cpus:
        need = max(1, int(ceil(cpus * cpu_pct / 100.0 * 1.2)))
        line = "Only %.0f%% of %d CPUs busy so far" % (cpu_pct, cpus)
        if idle_ahead:
            line += " (about %.1f more core-hours idle if it runs to its time limit)" % idle_ahead
        advice.append(line + ": next time request --cpus-per-task=%d." % need)
    if mem_pct is not None and mem_pct >= 90:
        advice.append("Memory is at %.0f%% of the request: the job may run out of memory." % mem_pct)
    return advice or ["Looks fine so far."]

