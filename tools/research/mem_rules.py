"""Compare --mem sizing rules on real history (rolling: rule from earlier runs, tested on the next COMPLETED run).
Mirrors summarize_profiles' conditions: >= min_runs completed earlier runs with MaxRSS, no earlier OUT_OF_MEMORY,
advice only when it saves at least 1 GB against the median earlier request.

Usage: python3 tools/research/mem_rules.py EXPORT"""
import os
import sys
from math import ceil

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "backend"))
import analysis as a  # noqa: E402

jobs = a.analyze(open(sys.argv[1], encoding="utf-8").read())["jobs"]
groups = {}
for j in jobs:
    if j.get("name"):
        groups.setdefault((j.get("user", ""), j["name"]), []).append(j)


def order(j):
    try:
        return int(str(j["job_id"]).split("_")[0])
    except ValueError:
        return 0


RULES = {
    "current p95 x1.2": lambda m: ceil(a.percentile(m, 95) * 1.2),
    "p95 x1.5": lambda m: ceil(a.percentile(m, 95) * 1.5),
    "max x1.2": lambda m: ceil(max(m) * 1.2),
    "max x1.5": lambda m: ceil(max(m) * 1.5),
    "max x1.2 + 512M": lambda m: ceil(max(m) * 1.2 + 512),
}
MIN_RUNS = [3, 5, 10]
res = dict(((r, n), {"tested": 0, "fit": 0, "savings": []}) for r in RULES for n in MIN_RUNS)
for runs in groups.values():
    runs = sorted(runs, key=order)[-200:]
    for i in range(len(runs)):
        test = runs[i]
        if not test["state"].startswith("COMPLETED") or test.get("max_rss_mb") is None:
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
        for n in MIN_RUNS:
            if len(mem) < n:
                continue
            for name, rule in RULES.items():
                need = rule(mem)
                if req_med - need < 1024:
                    continue
                s = res[(name, n)]
                s["tested"] += 1
                s["fit"] += test["max_rss_mb"] <= need
                if test.get("req_mem_mb"):
                    s["savings"].append((test["req_mem_mb"] - need) / test["req_mem_mb"])

print("%-20s %4s %8s %9s %13s %11s" % ("rule", "min", "advised", "fit", "out of memory", "median save"))
for (name, n), s in res.items():
    sv = sorted(s["savings"])
    print("%-20s %4d %8d %8.2f%% %12.2f%% %10.1f%%" % (name, n, s["tested"], 100.0 * s["fit"] / max(1, s["tested"]),
          100.0 * (s["tested"] - s["fit"]) / max(1, s["tested"]), 100.0 * sv[len(sv) // 2] if sv else 0))
