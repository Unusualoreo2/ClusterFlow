"""Risk-versus-saving frontier for --mem sizing: rolling backtest over real job history, sweeping the safety margin.

For every run, the advice is built only from the runs before it (largest peak x margin, rounded up) and tested on that
run: did the peak fit (no out-of-memory kill)? How much of the request would have been saved? Mirrors
summarize_profiles' conditions (>= min_runs completed earlier runs with MaxRSS, none ended out of memory, advice only
when it saves >= 1 GB against the median earlier request).

Usage: python3 tools/research/frontier.py EXPORT [--min-runs 3 5 10] [--json OUT.json]
EXPORT is any file ClusterFlow reads (see tools/research/in2p3_sample.py for the CC-IN2P3 stand-in for job names).
"""
import argparse
import json
import os
import sys
from math import ceil

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "backend"))
import analysis as a  # noqa: E402

MARGINS = [1.0, 1.05, 1.1, 1.2, 1.3, 1.4, 1.5, 1.75, 2.0, 2.5, 3.0]


def order(j):
    try:
        return int(str(j["job_id"]).split("_")[0])
    except ValueError:
        return 0


def sweep(jobs, min_runs_list, margins=MARGINS):
    groups = {}
    for j in jobs:
        if j.get("name"):
            groups.setdefault((j.get("user", ""), j["name"]), []).append(j)
    res = {(n, m): {"tested": 0, "fit": 0, "saved": [], "gb_h_saved": 0.0, "gb_h_lost": 0.0}
           for n in min_runs_list for m in margins}
    for runs in groups.values():
        runs = sorted(runs, key=order)[-200:]
        for i, test in enumerate(runs):
            if not test["state"].startswith("COMPLETED") or test.get("max_rss_mb") is None or not test.get("req_mem_mb"):
                continue
            past = runs[:i]
            if any(r["state"].startswith("OUT_OF_MEMORY") for r in past):
                continue
            done = [r for r in past if r["state"].startswith("COMPLETED")]
            mem = [r["max_rss_mb"] for r in done if r.get("max_rss_mb") is not None]
            reqs = [r["req_mem_mb"] for r in done if r.get("req_mem_mb")]
            if not reqs:
                continue
            req_med = a.percentile(reqs, 50)
            hours = (test.get("elapsed_s") or 0) / 3600.0
            for n in min_runs_list:
                if len(mem) < n:
                    continue
                peak = max(mem)
                for m in margins:
                    need = ceil(peak * m)
                    if req_med - need < 1024:
                        continue
                    s = res[(n, m)]
                    s["tested"] += 1
                    fits = test["max_rss_mb"] <= need
                    s["fit"] += fits
                    s["saved"].append((test["req_mem_mb"] - need) / test["req_mem_mb"])
                    s["gb_h_saved"] += max(0, test["req_mem_mb"] - need) / 1024.0 * hours
                    if not fits:   # an out-of-memory kill loses the run: its memory-hours were spent for nothing
                        s["gb_h_lost"] += need / 1024.0 * hours
    out = []
    for (n, m), s in res.items():
        sv = sorted(s["saved"])
        t = max(1, s["tested"])
        out.append({"min_runs": n, "margin": m, "advised": s["tested"], "oom_pct": round(100.0 * (s["tested"] - s["fit"]) / t, 2),
                    "median_saving_pct": round(100.0 * sv[len(sv) // 2], 1) if sv else 0.0,
                    "gb_hours_saved": round(s["gb_h_saved"]), "gb_hours_lost_to_oom": round(s["gb_h_lost"])})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("--min-runs", type=int, nargs="+", default=[3, 5, 10])
    ap.add_argument("--json")
    args = ap.parse_args()
    with open(args.export, encoding="utf-8") as f:
        jobs = a.analyze(f.read())["jobs"]
    rows = sweep(jobs, args.min_runs)
    print("%8s %7s %9s %9s %12s %14s %14s" % ("min runs", "margin", "advised", "OOM %", "median save", "GB-h saved", "GB-h lost"))
    for r in rows:
        print("%8d %7.2f %9d %8.2f%% %11.1f%% %14d %14d" % (r["min_runs"], r["margin"], r["advised"], r["oom_pct"],
              r["median_saving_pct"], r["gb_hours_saved"], r["gb_hours_lost_to_oom"]))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1)


if __name__ == "__main__":
    main()
