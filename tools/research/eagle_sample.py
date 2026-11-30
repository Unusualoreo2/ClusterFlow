"""Sample job groups from the Eagle 2023 parquet and write a sacct-style export for tools/validate_typical.py."""
import random, sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pyarrow as pa, pyarrow.parquet as pq, pyarrow.compute as pc
import eagle_to_sacct as e
src, out, n_groups, seed = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
t = pq.read_table(src, columns=["job_id", "user", "name", "partition", "state", "wallclock_req", "run_time",
                                "processors_req", "mem_req", "nodes_req"])
done = t.filter(pc.equal(t["state"], "COMPLETED"))
from collections import Counter
cnt = Counter(zip(done["user"].to_pylist(), done["name"].to_pylist()))
eligible = sorted(k for k, c in cnt.items() if c >= 4)
random.Random(seed).shuffle(eligible)
pick = set(eligible[:n_groups])
users, names = t["user"].to_pylist(), t["name"].to_pylist()
mask = pa.array([(u, n) in pick for u, n in zip(users, names)])
sub = t.filter(mask)                     # all states of the picked groups (TIMEOUT runs matter to the advice)
lines = e.convert(sub, "MB")
open(out, "w").write("\n".join(lines) + "\n")
print("groups", len(pick), "of", len(eligible), "jobs", sub.num_rows)
