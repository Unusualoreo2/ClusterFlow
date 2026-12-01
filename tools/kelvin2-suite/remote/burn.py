#!/usr/bin/env python3
"""burn.py PROCS SECONDS MEM_MB - keep PROCS cores busy for SECONDS, holding MEM_MB of RAM in total.

Each worker allocates its own share of the memory after starting. The parent holds none,
so Slurm's MaxRSS (which adds up every process) is not inflated by pages shared after fork."""
import sys, time, multiprocessing as mp


def work(sec, mem_mb):
    hold = bytearray(mem_mb * 1024 * 1024)
    for i in range(0, len(hold), 4096):
        hold[i] = 1  # touch every page so RSS really grows
    end = time.time() + sec
    x = 0
    while time.time() < end:
        x += 1


if __name__ == "__main__":
    procs, sec, mem = int(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3])
    ps = [mp.Process(target=work, args=(sec, mem // procs)) for _ in range(procs)]
    for p in ps:
        p.start()
    for p in ps:
        p.join()
