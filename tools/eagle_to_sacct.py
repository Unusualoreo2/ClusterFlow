#!/usr/bin/env python3
"""Convert NLR (formerly NREL) HPC job datasets (Eagle 2019-2024, Kestrel 2023-) to a sacct-style export.

Data: OEDI submission 8642 / data.nlr.gov submission 295 (Eagle) and 302 (Kestrel): Hive-partitioned Parquet,
user / account / job name replaced by consistent cryptographic hashes, so repeated runs of one job can still be
grouped: what ClusterFlow's typical-job advice and tools/validate_typical.py need.

Also reads the 2023 OEDI release (submission 5860, eagle_data.parquet, 11.0 M jobs Nov 2018 - Feb 2023):
job_id, user, name, state, wallclock_req, run_time, processors_req, mem_req; it has no usage columns (no
cpu_eff / max_mem_eff), so only time advice can be checked with it.

PROVISIONAL MAPPING for the 2026 release: written from the variables listed on the OEDI page (job_id, name, user, partition,
state_simple, processors_req/used, memory_req, wallclock_req/used, cpu_eff, max_mem_eff) before the datacard
could be read (data.nlr.gov was offline on 30 Nov 2026). Run with --schema first and check the units below
against datacard.md; adjust COLUMNS / the unit options, not the analysis.

Usage:
  python3 tools/eagle_to_sacct.py DATASET_DIR --schema
  python3 tools/eagle_to_sacct.py DATASET_DIR -o eagle_sacct.txt [--limit N] [--mem-unit MB|GB|KB]
Needs pyarrow (pip install pyarrow). DATASET_DIR is the unzipped Hive/Parquet folder (or one .parquet file).
"""
import argparse
import sys

# ClusterFlow column <- dataset column (first one present wins)
COLUMNS = {
    "JobID": ["job_id", "jobid", "id_job"],
    "JobName": ["name", "job_name", "jobname"],
    "User": ["user", "user_hash"],
    "Partition": ["partition"],
    "State": ["state_simple", "state"],
    "Elapsed": ["wallclock_used", "run_time", "elapsed"],   # seconds (2023 release: run_time)
    "Timelimit": ["wallclock_req", "timelimit"],       # seconds (2023 release: median 14400 = 4 h)
    "AllocCPUS": ["processors_used", "processors_req", "cpus"],
    "ReqMem": ["memory_req", "mem_req"],               # unit: --mem-unit; 0 means not requested
    "NNodes": ["nodes_used", "nodes_req"],
}
EFF = {"cpu_eff": ["cpu_eff"], "max_mem_eff": ["max_mem_eff", "mem_eff"]}   # fraction (0-1) or percent: detected
OUT = ["JobID", "JobName", "User", "Partition", "State", "Elapsed", "Timelimit", "AllocCPUS", "TotalCPU", "ReqMem",
       "MaxRSS", "NNodes"]
TO_MB = {"MB": 1.0, "GB": 1024.0, "KB": 1 / 1024.0}


def _pick(names, options):
    return next((o for o in options if o in names), None)


def _num(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def convert(table, mem_unit="MB"):
    """pyarrow Table -> list of sacct-style lines (header first)."""
    names = set(table.column_names)
    src = dict((k, _pick(names, v)) for k, v in COLUMNS.items())
    eff = dict((k, _pick(names, v)) for k, v in EFF.items())
    missing = [k for k in ("JobID", "State", "Elapsed", "AllocCPUS") if not src[k]]
    if missing:
        raise SystemExit("dataset lacks columns for %s; columns are: %s" % (missing, sorted(names)))
    cols = dict((k, table.column(c).to_pylist()) for k, c in list(src.items()) + list(eff.items()) if c)
    n = table.num_rows
    cpu_vals = [x for x in cols.get("cpu_eff", [])[:10000] if _num(x) is not None]
    cpu_scale = 100.0 if cpu_vals and max(_num(x) for x in cpu_vals) > 1.5 else 1.0     # percent or fraction
    mem_vals = [x for x in cols.get("max_mem_eff", [])[:10000] if _num(x) is not None]
    mem_scale = 100.0 if mem_vals and max(_num(x) for x in mem_vals) > 1.5 else 1.0
    lines = ["|".join(OUT)]
    for i in range(n):
        def get(k):
            return cols[k][i] if k in cols else None
        elapsed, cpus = _num(get("Elapsed")), _num(get("AllocCPUS"))
        req = _num(get("ReqMem")) or None
        req_mb = req * TO_MB[mem_unit] if req is not None else None
        ce, me = _num(get("cpu_eff")), _num(get("max_mem_eff"))
        total_cpu = ce / cpu_scale * elapsed * cpus if None not in (ce, elapsed, cpus) else None
        max_rss = me / mem_scale * req_mb if None not in (me, req_mb) else None
        row = [get("JobID"), get("JobName"), get("User"), get("Partition"), (get("State") or "").upper(),
               "%d" % elapsed if elapsed is not None else "", "%d" % _num(get("Timelimit")) if _num(get("Timelimit")) is not None else "",
               "%d" % cpus if cpus is not None else "", "%d" % total_cpu if total_cpu is not None else "",
               "%dM" % req_mb if req_mb is not None else "", "%dM" % max_rss if max_rss is not None else "",
               "%d" % _num(get("NNodes")) if _num(get("NNodes")) is not None else ""]
        lines.append("|".join("" if v is None else str(v).replace("|", "/") for v in row))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dataset")
    ap.add_argument("-o", "--output")
    ap.add_argument("--schema", action="store_true", help="print the columns and 3 sample rows, then stop")
    ap.add_argument("--limit", type=int, default=None, help="convert only the first N rows")
    ap.add_argument("--mem-unit", choices=sorted(TO_MB), default="MB", help="unit of memory_req (default MB)")
    args = ap.parse_args(argv)
    import pyarrow.dataset as ds
    table = ds.dataset(args.dataset, format="parquet", partitioning="hive").to_table()
    if args.limit:
        table = table.slice(0, args.limit)
    if args.schema:
        print(table.schema)
        for row in table.slice(0, 3).to_pylist():
            print(row)
        return 0
    lines = convert(table, args.mem_unit)
    out = open(args.output, "w", encoding="utf-8") if args.output else sys.stdout
    out.write("\n".join(lines) + "\n")
    if args.output:
        out.close()
        print("wrote %d jobs to %s" % (len(lines) - 1, args.output), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
