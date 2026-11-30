"""Sample job groups from a CC-IN2P3 2024 workload month (Zenodo 18668107, CC-BY 4.0) for tools/validate_typical.py.

The dataset has real usage (maxrss, totalcpu) but no job names. Stand-in for "the same job": the same user
resubmitting with an identical request (account, partition, CPUs, memory, time limit). The signature becomes the
jobname column, which ClusterFlow reads like any sacct JobName.

Usage: python3 tools/research/in2p3_sample.py 12.tsv OUT.tsv N_GROUPS SEED
"""
import random
import sys
from collections import Counter

src, out, n_groups, seed = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
KEY = ("user", "account", "partition", "alloccpus", "allocmem", "timelimit")

with open(src, encoding="utf-8") as f:
    header = f.readline().rstrip("\n").split("\t")
    idx = dict((c, i) for i, c in enumerate(header))
    rows = [line.rstrip("\n").split("\t") for line in f]


def sig(r):
    return "|".join(r[idx[k]] for k in KEY)


done = Counter(sig(r) for r in rows if r[idx["state"]] == "completed")
eligible = sorted(k for k, c in done.items() if c >= 4)
random.Random(seed).shuffle(eligible)
names = dict((k, "sig%05d" % i) for i, k in enumerate(eligible[:n_groups]))
with open(out, "w", encoding="utf-8") as f:
    f.write("\t".join(header + ["jobname"]) + "\n")
    n = 0
    for r in rows:
        name = names.get(sig(r))
        if name:
            f.write("\t".join(r + [name]) + "\n")
            n += 1
print("groups %d of %d eligible, jobs %d" % (len(names), len(eligible), n))
