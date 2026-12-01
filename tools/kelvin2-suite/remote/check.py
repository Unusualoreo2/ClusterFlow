#!/usr/bin/env python3
"""check.py CLUSTERFLOW OUTDIR - run ClusterFlow on OUTDIR/jobs.txt and check it reads each sample job right.

Writes OUTDIR/report.html, report.txt, report.json and summary.txt (first line RESULT: PASS/FAIL).
Exits 1 if any check fails. Python 3.6 compatible (Kelvin2's system python)."""
import json
import os
import subprocess
import sys

cf, out = sys.argv[1], sys.argv[2]
results = []


def check(name, ok, detail=""):
    results.append(("PASS" if ok else "FAIL", name, detail))


def run(*args):
    p = subprocess.run([sys.executable, cf] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    return p.returncode, p.stdout, p.stderr


def save(name, text):
    with open(os.path.join(out, name), "w") as f:
        f.write(text)


jobs_txt = os.path.join(out, "jobs.txt")
html = os.path.join(out, "report.html")

# 1. Demo mode
code, _, err = run("--demo")
check("demo runs", code == 0, "exit %d %s" % (code, err.strip()[:200]))

# 2. Text + HTML report
code, text, err = run(jobs_txt, "--html", html)
save("report.txt", text + err)
html_ok = os.path.exists(html) and "ClusterFlow report" in open(html).read()
check("HTML report written", code == 0 and html_ok, "exit %d %s" % (code, err.strip()[:200]))
check("repeat runs grouped (cf_overask 3 runs)", "cf_overask (3 runs)" in text)

# 3. Per-job figures from JSON
code, text, err = run(jobs_txt, "--json")
save("report.json", text)
try:
    jobs = json.loads(text)["jobs"]
except (ValueError, KeyError):
    jobs = []
    check("JSON output parses", False, (err or text).strip()[:200])

by = {}
for j in jobs:
    by.setdefault(j.get("name"), []).append(j)


def fmt(v):
    return "None" if v is None else (round(v, 1) if isinstance(v, float) else v)


def within(name, key, lo, hi):
    vals = [j.get(key) for j in by.get(name, [])]
    ok = bool(vals) and all(v is not None and lo <= v <= hi for v in vals)
    check("%s %s in %g-%g" % (name, key, lo, hi), ok, "got %s" % [fmt(v) for v in vals])


def equals(name, key, want):
    vals = [j.get(key) for j in by.get(name, [])]
    check("%s %s == %s" % (name, key, want), bool(vals) and all(v == want for v in vals),
          "got %s" % vals)


check("14 sample jobs analysed", len(jobs) == 14, "got %d" % len(jobs))
for name, n in [("cf_overask", 3), ("cf_sweep", 6), ("cf_good", 1), ("cf_memheavy", 1),
                ("cf_sleeper", 1), ("cf_fail", 1), ("cf_timeout", 1)]:
    check("%s count == %d" % (name, n), len(by.get(name, [])) == n, "got %d" % len(by.get(name, [])))

within("cf_overask", "cpu_efficiency", 5, 20)      # 1 of 8 cores busy
within("cf_overask", "memory_efficiency", 1, 10)   # ~300M of 8G
within("cf_good", "cpu_efficiency", 85, 100)
within("cf_good", "memory_efficiency", 50, 100)    # ~700M of 1G
within("cf_memheavy", "cpu_efficiency", 85, 100)
within("cf_memheavy", "memory_efficiency", 60, 100)  # ~1600M of 2G
within("cf_sleeper", "cpu_efficiency", 0, 5)
within("cf_sweep", "cpu_efficiency", 15, 35)       # 1 of 4 cores busy
equals("cf_fail", "state", "FAILED")
equals("cf_fail", "exit_code", 3)
equals("cf_timeout", "state", "TIMEOUT")
# Slurm records ~0 s CPU for jobs killed at the limit; that must show as unknown, not 0% and full waste
equals("cf_timeout", "cpu_efficiency", None)

arrays = {j.get("array_id") for j in by.get("cf_sweep", [])}
check("cf_sweep tasks share one array_id", len(arrays) == 1 and None not in arrays, "got %s" % arrays)

over = ["%s %s=%.0f%%" % (j["job_id"], j["name"], j["memory_efficiency"])
        for j in jobs if (j.get("memory_efficiency") or 0) > 100]
check("no memory efficiency above 100%", not over, ", ".join(over))

# 4. Known bug: a header-only file should say "no jobs", not "missing columns"
with open(jobs_txt) as f:
    header = f.readline()
empty = os.path.join(out, "header_only.txt")
save("header_only.txt", header)
code, text, err = run(empty)
check("header-only file: no false 'Missing columns' error", "Missing columns" not in text + err,
      (text + err).strip()[:160])

failed = [r for r in results if r[0] == "FAIL"]
lines = ["RESULT: %s (%d/%d checks passed)" % ("FAIL" if failed else "PASS",
                                               len(results) - len(failed), len(results))]
lines += ["%s  %s%s" % (s, n, ("  [" + d + "]") if d and s == "FAIL" else "") for s, n, d in results]
save("summary.txt", "\n".join(lines) + "\n")
print("\n".join(lines))
sys.exit(1 if failed else 0)
