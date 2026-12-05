# ClusterFlow: a 10-minute trial for researchers

ClusterFlow reads what Slurm already recorded about your jobs and tells you what you asked for versus what you used, and what to ask for next time. It runs on the login node, changes nothing, and sends nothing anywhere.

## Run it (5 minutes)

On the cluster login node:

```bash
curl -LO https://github.com/Unusualoreo2/ClusterFlow/releases/latest/download/clusterflow.py
python3 clusterflow.py --days 30
```

(No internet on the login node? Download `clusterflow.py` on your own machine and copy it over with `scp`.)

You get a report of your last 30 days of jobs. Useful extras:

```bash
python3 clusterflow.py --days 30 --html report.html     # one file to open or print
python3 clusterflow.py --job 123456                     # one job, like seff but with advice
python3 clusterflow.py --check-script job.sh            # check a job script before you submit it
```

## What to look at

1. **What to fix first**: the biggest wastes, in plain words.
2. **Typical jobs**: for a job you ran at least 3 times, the `#SBATCH` lines it suggests.
3. **Why jobs did not finish**: failed, cancelled and timed-out jobs grouped by likely cause.

## Please tell us (5 minutes, short answers are fine)

1. Pick one piece of advice about a job you know well. Is it **right**, **too cautious**, or **wrong**? What is the real story?
2. Would you have **changed your job script** because of it? If not, what stopped you?
3. Was anything **confusing or too long**? Which line did you have to read twice?
4. Did it say something you **already knew**, or something **new**?
5. Did anything look **unsafe to follow** (for example, advice that could make a job run out of memory or time out)?
6. Would you run it again, and how often (once, monthly, before big submissions)?

## Sharing results safely

Your name and job names are in the report. To share it, run again with `--anonymise` (names replaced), or paste only the lines you want to talk about. Do not send job scripts or data.

Questions, or advice that looks wrong: open an issue at https://github.com/Unusualoreo2/ClusterFlow/issues or tell the person who gave you this page. A wrong recommendation is the most useful thing you can report.
