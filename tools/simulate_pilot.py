#!/usr/bin/env python3
"""Simulated pilot: invented researchers with KNOWN true usage, run through ClusterFlow, advice checked against truth.

Each persona runs one kind of job many times. The first part of the runs is the history ClusterFlow sees (as a
sacct export); the remaining runs are "the future". The advice is safe when following it would not have made a
future run fail: --mem at least the future peak, --time at least the future run time, --cpus-per-task at least
the cores the future run kept busy. It is useful when it also cuts the request.

Usage: python3 tools/simulate_pilot.py [--seed N] [--json] [--history 0.7]
Exit code 1 when any persona's advice would have broken a future run more often than --tolerance.
"""
import argparse
import json
import math
import os
import random
import sys
import tempfile
import subprocess

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CLI = os.path.join(ROOT, "dist", "clusterflow.py")
HEADER = ("JobID|JobName|User|Partition|State|ExitCode|Submit|Eligible|Start|Elapsed|Timelimit|AllocCPUS|TotalCPU|"
          "ReqMem|MaxRSS|AllocTRES|TRESUsageInAve|TRESUsageInTot")


def hms(s):
    s = int(round(s))
    return "%02d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60)


def ts(base, off):
    t = base + off
    d, r = divmod(int(t), 86400)
    return "2026-11-%02d" % (1 + d % 28) + "T%02d:%02d:%02d" % (r // 3600, r % 3600 // 60, r % 60)


class Persona:
    """name, job, cpus, mem_mb, limit_s, gpus plus generators for the truth of each run."""

    def __init__(self, user, job, cpus, req_mem_mb, limit_s, runs, peak, elapsed, busy, gpus=0, gpu_util=None,
                 partition="compute", drift=0.0, fail=None):
        self.__dict__.update(locals())
        del self.__dict__["self"]


def personas(rnd):
    ln = lambda med, sig: (lambda i: med * math.exp(rnd.gauss(0, sig)))
    return [
        # over-requests everything, steady
        Persona("alice", "bwa_align", 16, 65536, 86400, 40, ln(22000, 0.25), ln(14000, 0.3), lambda i: 9 + rnd.random() * 3),
        # single-threaded code on 32 cores
        Persona("dave", "legacy_fortran", 32, 32768, 43200, 30, ln(3000, 0.1), ln(9000, 0.2), lambda i: 1.0),
        # well-sized job: advice should change little
        Persona("carol", "fem_solver", 16, 32768, 28800, 30, ln(24000, 0.08), ln(21000, 0.1), lambda i: 15.2 + rnd.random() * 0.6),
        # runtime close to the limit, some runs time out
        Persona("erin", "long_sim", 8, 16384, 21600, 40, ln(9000, 0.1), ln(19000, 0.25), lambda i: 7.5 + rnd.random() * 0.4,
                fail="timeout"),
        # input grows over time: memory drifts up 3% per run (the hard case for history-based advice)
        Persona("gina", "growing_assembly", 8, 98304, 86400, 40, lambda i: 12000 * (1.03 ** i) * math.exp(rnd.gauss(0, 0.05)),
                ln(30000, 0.1), lambda i: 6 + rnd.random(), drift=0.03),
        # heavy tail: occasional huge input (5x memory)
        Persona("hugo", "variant_call", 8, 65536, 43200, 50, lambda i: 15000 * (5 if rnd.random() < 0.06 else 1) * math.exp(rnd.gauss(0, 0.1)),
                ln(12000, 0.2), lambda i: 5 + rnd.random() * 2),
        # idle GPU: 4 requested, 1 needed
        Persona("bob", "train_model", 8, 32768, 43200, 25, ln(12000, 0.1), ln(18000, 0.15), lambda i: 1.5,
                gpus=4, gpu_util=lambda i: 6 + rnd.random() * 8, partition="gpu"),
        # busy GPU: no GPU advice expected
        Persona("ivy", "finetune", 8, 65536, 43200, 20, ln(40000, 0.05), ln(30000, 0.1), lambda i: 6 + rnd.random(),
                gpus=1, gpu_util=lambda i: 85 + rnd.random() * 10, partition="gpu"),
        # generic job name reused for two different workloads: a quick light one and a long heavy one
        Persona("joe", "run", 8, 65536, 86400, 60, lambda i: 2000 if i % 3 else 40000,
                lambda i: 600 if i % 3 else 30000, lambda i: 1.0 if i % 3 else 7.5),
        # tiny quick jobs, many of them
        Persona("frank", "plot_results", 4, 8192, 3600, 60, ln(900, 0.2), ln(90, 0.3), lambda i: 0.8),
    ]


def make_run(p, i, jobid, rnd, base):
    peak = p.peak(i)
    el = p.elapsed(i)
    busy = p.busy(i)
    state, code = "COMPLETED", "0:0"
    if peak > p.req_mem_mb:
        state, code, el = "OUT_OF_MEMORY", "0:125", min(el, el * rnd.random())
    elif el > p.limit_s:
        state, code, el = "TIMEOUT", "0:0", p.limit_s
    busy = min(busy, p.cpus)
    cpu_s = busy * el
    sub = base + i * 7200
    start = sub + rnd.randint(30, 4000)
    tres = "billing=%d,cpu=%d%s,mem=%dM,node=1" % (p.cpus, p.cpus, ",gres/gpu=%d" % p.gpus if p.gpus else "", p.req_mem_mb)
    gpuu = ""
    if p.gpus:
        u = p.gpu_util(i) * p.gpus  # Slurm's gpuutil is a sum over GPUs
        gpuu = "cpu=00:00:00,gres/gpuutil=%d,mem=%dM" % (u, peak)
    row = "|".join([str(jobid), p.job, p.user, p.partition, state, code, ts(sub, 0), ts(sub, 0), ts(start, 0), hms(el), hms(p.limit_s),
                    str(p.cpus), hms(cpu_s) + ".000", "%dM" % p.req_mem_mb, "", tres, "", ""])
    step = "|".join(["%d.batch" % jobid, "batch", "", "", state, code, ts(start, 0), ts(start, 0), ts(start, 0), hms(el), "",
                     str(p.cpus), hms(cpu_s) + ".000", "", "%dM" % peak, tres, gpuu, ""])
    return [row, step], dict(state=state, peak=peak, elapsed=el, busy=busy, user=p.user, job=p.job)


def run_cli(text, *args):
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, newline="\n") as f:
        f.write(text)
    try:
        r = subprocess.run([sys.executable, CLI, f.name, "--json"] + list(args), capture_output=True, timeout=300)
    finally:
        os.unlink(f.name)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace"))
    return json.loads(r.stdout.decode("utf-8"))


def simulate(seed=1, history=0.7):
    rnd = random.Random(seed)
    people = personas(rnd)
    rows, truth, jid = [HEADER], {}, 5000000
    base = 0
    split = {}
    for p in people:
        for i in range(p.runs):
            jid += 1
            r, t = make_run(p, i, jid, rnd, base)
            if i < int(p.runs * history):
                rows += r
            truth.setdefault((p.user, p.job), []).append(t)
            split[(p.user, p.job)] = int(p.runs * history)
    out = run_cli("\n".join(rows) + "\n")
    profiles = {(x["user"], x["name"]): x for x in out["summary"]["profiles"]}
    report = []
    for p in people:
        key = (p.user, p.job)
        future = truth[key][split[key]:]
        prof = profiles.get(key)
        adv = {"mem": None, "time": None, "cpus": None, "gpus": None}
        for line in (prof or {}).get("sbatch", []):   # only what the report actually tells the researcher to change
            k, _, v = line.replace("#SBATCH", "").strip().partition("=")
            if k.strip() == "--mem":
                adv["mem"] = float(v.rstrip("MG")) * (1024 if v.endswith("G") else 1)
            elif k.strip() == "--cpus-per-task":
                adv["cpus"] = float(v)
            elif k.strip() == "--time":
                d, _, rest = v.partition("-") if "-" in v else ("0", "", v)
                h, m, sec = [int(x) for x in rest.split(":")]
                adv["time"] = ((int(d) * 24 + h) * 60 + m) * 60 + sec
            elif k.strip() in ("--gpus", "--gres"):
                adv["gpus"] = v
        broken = {"mem": 0, "time": 0, "cpus": 0}
        for t in future:
            if adv["mem"] and t["peak"] > adv["mem"]:
                broken["mem"] += 1
            if adv["time"] and t["elapsed"] > adv["time"]:
                broken["time"] += 1
            if adv["cpus"] and t["busy"] > adv["cpus"] + 1e-9:
                broken["cpus"] += 1
        saved = {}
        if adv["mem"]:
            saved["mem"] = round(100 * (1 - adv["mem"] / p.req_mem_mb))
        if adv["time"]:
            saved["time"] = round(100 * (1 - adv["time"] / p.limit_s))
        if adv["cpus"]:
            saved["cpus"] = round(100 * (1 - adv["cpus"] / p.cpus))
        report.append(dict(user=p.user, job=p.job, history_runs=split[key], future_runs=len(future), advice=adv,
                           would_break=broken, savings_pct=saved, advised=bool(prof and prof.get("sbatch")),
                           sbatch=(prof or {}).get("sbatch", []),
                           gpus_requested=p.gpus))
    return report, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--seeds", type=int, default=1, help="run this many seeds and add up the breakages")
    ap.add_argument("--history", type=float, default=0.7)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--tolerance", type=float, default=0.05, help="allowed share of future runs the advice may break")
    a = ap.parse_args()
    bad = 0
    allr = []
    for s in range(a.seed, a.seed + a.seeds):
        rep, _ = simulate(s, a.history)
        allr.append(rep)
    if a.json:
        print(json.dumps(allr, indent=1))
    tot = {}
    for rep in allr:
        for r in rep:
            t = tot.setdefault((r["user"], r["job"]), dict(future=0, mem=0, time=0, cpus=0, advised=0, saved={}))
            t["future"] += r["future_runs"]
            t["advised"] += r["advised"]
            for k in ("mem", "time", "cpus"):
                t[k] += r["would_break"][k]
                if k in r["savings_pct"]:
                    t["saved"].setdefault(k, []).append(r["savings_pct"][k])
    if not a.json:
        print("%-8s %-18s %6s %8s %8s %8s  %s" % ("user", "job", "future", "memFAIL", "timeFAIL", "cpuSLOW", "median saving %"))
    for (u, j), t in tot.items():
        worst = max(t["mem"], t["time"]) / max(1, t["future"])
        if worst > a.tolerance:
            bad += 1
        if not a.json:
            sv = ", ".join("%s %d" % (k, sorted(v)[len(v) // 2]) for k, v in t["saved"].items()) or "no advice"
            print("%-8s %-18s %6d %8d %8d %8d  %s%s" % (u, j, t["future"], t["mem"], t["time"], t["cpus"], sv,
                                                         "   <-- UNSAFE" if worst > a.tolerance else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
