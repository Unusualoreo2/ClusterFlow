# Live sample-job suite (Kelvin2)

Submits 9 small sample jobs with known behaviour (an over-asking job, a well-sized one, a memory-heavy one, an idle
sleeper, a failing one, one that times out and a 6-task array) plus a check job that runs after them, exports their
accounting with sacct and checks ClusterFlow's figures (26 checks, `remote/check.py`). Everything runs as Slurm jobs;
the login node only runs sbatch/squeue/scp. Takes about 5 minutes on the `k2-hipri` partition.

```bash
# once per session, on QUB wifi or VPN (log in when asked):
ssh -o ControlMaster=yes -o ControlPath=~/.ssh/kelvin2.sock -o ControlPersist=4h -fN YOUR_ID@kelvin2.qub.ac.uk
CF_HOST=YOUR_ID@kelvin2.qub.ac.uk tools/kelvin2-suite/clusterflow-test --bundle dist/clusterflow.py
```

Results land in `~/clusterflow-tests/results/<run>/` (report.txt, report.html, check.out). Other clusters: change the
partition in `remote/*.sh` and set `CF_HOST` (and `CF_SOCK` for another socket path).

Results so far: v0.38 and v0.39 both 26/26 (29 Nov and 1 Dec 2026).
