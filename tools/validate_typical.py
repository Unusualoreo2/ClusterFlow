#!/usr/bin/env python3
"""Backtest ClusterFlow's typical-job advice on real job history.

For every (user, job name) with enough COMPLETED runs, walk through the runs in job-ID order. Before run i, size
the job from runs 0..i-1 only (analysis.summarize_profiles, exactly as the report does) and check run i against
that advice:
  - memory: did run i's peak fit under the advised --mem?   (if not, the advice would have caused out-of-memory)
  - time:   did run i finish within the advised --time?      (if not, the advice would have caused a timeout)
  - cpus:   were run i's busy cores within the advised --cpus-per-task? (if not, it would have run slower)
and how much the advice saves compared with what run i actually requested.

Usage: python3 tools/validate_typical.py EXPORT [EXPORT ...] [--json] [--min-runs N] [--max-runs-per-job N]
EXPORT is any file ClusterFlow reads (sacct export, published dataset formats). Several files are merged.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import analysis  # noqa: E402


def _order(job_id):
    """Sort key: numeric job ID (array tasks after their base, by task number)."""
    base, _, task = str(job_id).partition("_")
    try:
        return (int(base), int(task) if task.isdigit() else -1)
    except ValueError:
        return (float("inf"), 0)


def _busy_cores(j):
    return j["cpu_efficiency"] / 100.0 * j["alloc_cpus"] if j.get("cpu_efficiency") is not None else None


def backtest(jobs, min_runs=None, max_runs_per_job=200):
    """Run the rolling backtest over analysed jobs (analysis.analyze(...)["jobs"]). Returns a result dict."""
    if min_runs is None:
        min_runs = analysis.SETTINGS["min_runs"]
    # All runs train the advice, as in the report (a job that ever timed out or ran out of memory gets no
    # time / memory advice); only COMPLETED runs are tested, since only they show what the job needed.
    groups = {}
    for j in jobs:
        if j.get("name"):
            groups.setdefault((j.get("user", ""), j["name"]), []).append(j)
    checks = {"memory": [], "time": [], "cpus": [], "time_withheld": 0}
    per_job = []
    for key, runs in groups.items():
        if sum(1 for r in runs if r["state"].startswith("COMPLETED")) <= min_runs:
            continue
        runs = sorted(runs, key=lambda r: _order(r["job_id"]))[-max_runs_per_job:]
        stats = {"user": key[0], "name": key[1], "runs": len(runs), "memory_misses": 0, "time_misses": 0,
                 "tested": 0}
        for i in range(min_runs, len(runs)):
            test = runs[i]
            if not test["state"].startswith("COMPLETED"):
                continue
            prof = analysis.summarize_profiles(runs[:i], min_runs)
            if not prof:
                continue
            p = prof[0]
            # judge only advice the report actually gives (its #SBATCH lines); otherwise the user keeps
            # their own request and nothing changes
            given = " ".join(p["sbatch"])
            stats["tested"] += 1
            if "--mem=" in given and test.get("max_rss_mb") is not None:
                fits = test["max_rss_mb"] <= p["mem_needed_mb"]
                saved = (test["req_mem_mb"] - p["mem_needed_mb"]) / test["req_mem_mb"] if test.get("req_mem_mb") else None
                checks["memory"].append((fits, saved))
                stats["memory_misses"] += not fits
            if "--time=" in given and test.get("elapsed_s") is not None:
                fits = test["elapsed_s"] <= p["time_needed_s"]
                limit = test["timelimit_s"] if test.get("timelimit_s") else None
                saved = (limit - p["time_needed_s"]) / limit if limit else None
                checks["time"].append((fits, saved))
                stats["time_misses"] += not fits
            elif test.get("elapsed_s") is not None:
                checks["time_withheld"] += 1
            busy = _busy_cores(test)
            if "--cpus-per-task=" in given and busy is not None:
                saved = (test["alloc_cpus"] - p["cpus_needed"]) / test["alloc_cpus"] if test.get("alloc_cpus") else None
                checks["cpus"].append((busy <= p["cpus_needed"] + 1e-9, saved))
        per_job.append(stats)

    def summary(rows):
        if not rows:
            return {"tested": 0}
        saved = [s for _, s in rows if s is not None]
        return {"tested": len(rows),
                "fit_rate": sum(1 for f, _ in rows if f) / float(len(rows)),
                "median_saving_vs_request": sorted(saved)[len(saved) // 2] if saved else None,
                "share_with_saving": sum(1 for s in saved if s > 0) / float(len(saved)) if saved else None}

    per_job.sort(key=lambda s: -(s["memory_misses"] + s["time_misses"]))
    return {"job_groups": len(per_job), "min_runs": min_runs,
            "memory": summary(checks["memory"]), "time": summary(checks["time"]), "cpus": summary(checks["cpus"]),
            "time_withheld": checks["time_withheld"],
            "worst_groups": per_job[:10]}


def report(res):
    def pct(v):
        return "-" if v is None else "%.1f%%" % (100 * v)
    lines = ["Typical-job advice backtest: %d job groups with more than %d completed runs"
             % (res["job_groups"], res["min_runs"]), ""]
    labels = {"memory": "advised --mem held the next run's peak",
              "time": "advised --time covered the next run",
              "cpus": "advised --cpus-per-task covered the next run's busy cores"}
    for k in ("memory", "time", "cpus"):
        s = res[k]
        if not s["tested"]:
            lines.append("  %-7s no testable runs" % k)
            continue
        lines.append("  %-7s %s in %s of %d later runs; median saving vs what was requested %s"
                     % (k, labels[k], pct(s["fit_rate"]), s["tested"], pct(s["median_saving_vs_request"])))
    if res.get("time_withheld"):
        lines.append("  (no time advice for %d later runs: job timed out before, or too little to save)"
                     % res["time_withheld"])
    misses = [g for g in res["worst_groups"] if g["memory_misses"] or g["time_misses"]]
    if misses:
        lines += ["", "Groups where the advice would have failed a later run:"]
        for g in misses:
            lines.append("  %s / %s: %d runs, %d memory and %d time misses out of %d tested"
                         % (g["user"] or "-", g["name"], g["runs"], g["memory_misses"], g["time_misses"], g["tested"]))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("exports", nargs="+")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--min-runs", type=int, default=None)
    ap.add_argument("--max-runs-per-job", type=int, default=200)
    args = ap.parse_args(argv)
    jobs, seen = [], set()
    for path in args.exports:
        with open(path, encoding="utf-8-sig") as f:
            for j in analysis.analyze(f.read())["jobs"]:
                if j["job_id"] not in seen:           # the same job may be in several exports
                    seen.add(j["job_id"])
                    jobs.append(j)
    res = backtest(jobs, args.min_runs, args.max_runs_per_job)
    print(json.dumps(res, indent=2) if args.json else report(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
