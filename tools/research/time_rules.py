"""Compare time-limit sizing rules on real Eagle history (rolling: rule from earlier runs, tested on the next).
Mirrors summarize_profiles' conditions: >= min_runs completed earlier runs, no earlier TIMEOUT, advice only when
it is under half the median earlier limit; rounded up to 15 min."""
import sys
from math import ceil
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "backend"))
import analysis as a

text = open(sys.argv[1]).read()
jobs = a.analyze(text)["jobs"]
groups = {}
for j in jobs:
    if j.get("name"):
        groups.setdefault((j.get("user", ""), j["name"]), []).append(j)


def order(j):
    try:
        return int(str(j["job_id"]).split("_")[0])
    except ValueError:
        return 0


def r15(x):
    return int(ceil(x / 900.0)) * 900


RULES = {
    "current p95 x1.5": lambda el: r15(a.percentile(el, 95) * 1.5),
    "p95 x2": lambda el: r15(a.percentile(el, 95) * 2),
    "max x1.5": lambda el: r15(max(el) * 1.5),
    "max x2": lambda el: r15(max(el) * 2),
    "max(p95 x1.5, max x1.2)": lambda el: r15(max(a.percentile(el, 95) * 1.5, max(el) * 1.2)),
}
MIN_RUNS = [3, 5]
res = dict(((r, m), {"tested": 0, "fit": 0, "savings": [], "skipped": 0}) for r in RULES for m in MIN_RUNS)
for runs in groups.values():
    runs = sorted(runs, key=order)[-200:]
    for i in range(len(runs)):
        test = runs[i]
        if not test["state"].startswith("COMPLETED") or test.get("elapsed_s") is None:
            continue
        past = runs[:i]
        if any(r["state"].startswith("TIMEOUT") for r in past):
            continue
        done = [r for r in past if r["state"].startswith("COMPLETED")]
        el = [r["elapsed_s"] for r in done if r["elapsed_s"]]
        limits = [r["timelimit_s"] for r in done if r.get("timelimit_s")]
        if not limits:
            continue
        lim_med = a.percentile(limits, 50)
        for m in MIN_RUNS:
            if len(el) < m:
                continue
            for name, rule in RULES.items():
                need = rule(el)
                s = res[(name, m)]
                if not need < 0.5 * lim_med:
                    s["skipped"] += 1
                    continue
                s["tested"] += 1
                s["fit"] += test["elapsed_s"] <= need
                if test.get("timelimit_s"):
                    s["savings"].append((test["timelimit_s"] - need) / test["timelimit_s"])

print("%-26s %4s %8s %9s %9s %10s" % ("rule", "min", "advised", "fit", "timeouts", "median save"))
for (name, m), s in res.items():
    sv = sorted(s["savings"])
    print("%-26s %4d %8d %8.2f%% %8.2f%% %9.1f%%" % (name, m, s["tested"], 100.0 * s["fit"] / max(1, s["tested"]),
          100.0 * (s["tested"] - s["fit"]) / max(1, s["tested"]), 100.0 * sv[len(sv) // 2] if sv else 0))
