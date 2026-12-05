# ClusterFlow User Guide

As an HPC user, you can improve your job efficiency by analysing sacct exports.

## Export jobs

Run this command to export your jobs:
```
sacct -P --units=M -S now-7days --format=JobID,JobName,User,Partition,State,ExitCode,Submit,Eligible,Start,Elapsed,Timelimit,AllocCPUS,TotalCPU,ReqMem,MaxRSS,AllocTRES,TRESUsageInAve,TRESUsageInTot > jobs.txt
```

Do not add `-X`: memory usage is recorded on the job steps, and ClusterFlow merges them into each job automatically. Change `now-7days` to cover a different period.

## If some figures are missing

If your export lacks some columns, ClusterFlow still analyses it and shows a yellow note listing what is not available (for example "TotalCPU column missing: CPU efficiency is not available"). Re-export with the full command above to get every figure.

## Upload or paste

You can upload a sacct file or paste its contents directly in the web interface.

## Read the results

Each job shows metrics and recommendations:

- **CPU %**: share of the allocated CPU time your job really used.
- **Memory %**: peak memory used as a share of the memory you requested.
- **Time used %**: run time as a share of the time limit (shown with a neutral blue bar).
- **Wasted core-h**: core-hours that were allocated but not used.

Colours of the CPU and memory bars:
- < 50%: red
- 50-79%: amber
- >= 80%: green

## By user and by partition

If your export includes the User and Partition columns, ClusterFlow also shows two small tables: one row per user and one row per partition, with the number of jobs, average CPU and memory efficiency, and wasted core-hours. The rows with the most wasted core-hours come first, so you can see where resources are lost.

## Queue wait

The "Avg queue wait" card and the "Queue wait" column show how long jobs waited before they started (for example "45m" or "1d 02h"). The wait is counted from `Eligible` when your export has it (so holds and dependencies are left out), otherwise from submission; the report says which ("Queue wait from:"). Long waits often mean the job asked for more CPUs, memory or time than the scheduler could find quickly: requesting what the job really needs usually starts it sooner.

### Does a shorter time limit start sooner?

The report groups jobs by their time limit (up to 1 h, 1-4 h, 4-12 h, 12-24 h, over 24 h) and shows the median wait and the time by which 90% had started. On busy clusters, short limits often start sooner because Slurm can fit them into gaps (backfill). ClusterFlow only says so when your data shows it; it is not a promise.

## GPU jobs

If you used GPUs, the "GPU-hours" card shows how many GPU-hours your jobs held and, when your cluster records it, how busy the GPUs were on average. A job that kept GPUs mostly idle gets advice such as "request --gpus=1 instead". GPUs are usually the most expensive resource on a cluster, so this is often the biggest saving.

## Trend over time

If your export covers more than one day, a "Trend by day" (or, for longer periods, "Trend by week") table shows whether efficiency and waste are improving. Export a longer period, for example with `-S now-30days`, to see weekly trends.

## What the waste costs

Enter your centre's price per core-hour (and per GPU-hour) in the "Price the waste" box, or use `--cpu-hour-cost` / `--gpu-hour-cost` on the command line. Ask your HPC team for the rates they charge or budget with; ClusterFlow does not assume any.

## Energy and carbon

The report estimates the energy your jobs used ("Estimated energy", with the CO2e and the same CO2e as kilometres driven in an average petrol car, about 0.17 kg per km in the UK government's 2025 conversion factors) and how much of it went on cores and GPUs you asked for but did not use ("Idle allocations"). The web page shows the same two figures as cards.

How it is worked out, in one sentence: busy cores draw 12 W each, GPUs 300 W, memory 0.3725 W per GB, idle cores and GPUs you were allocated draw half their power (that half is the idle figure), all multiplied by 1.5 for the data centre's cooling and power losses (PUE), and CO2e is 130 g per kWh, about Great Britain's average grid in 2025. This is the [Green Algorithms](https://doi.org/10.1002/advs.202100707) method. It is an estimate from your allocation, not a meter reading: Slurm can record energy (`ConsumedEnergy`), but on clusters like Kelvin2 that is the whole node's power, shared with other people's jobs, so ClusterFlow does not charge it to you.

- No CPU time in the export (`TotalCPU`): your cores are counted as busy and there is no idle figure. A GPU job without GPU utilisation counts only its idle cores, so its idle figure is a lower bound.
- Jobs the system ended (preempted, node failure) count no idle energy.
- Not enough figures at all (no `Elapsed`): the energy lines are left out, never shown as zero.
- Your centre can set its own figures (for example `watts_per_gpu = 700` for H100 nodes, or its own PUE): see centre settings below.

## Typical jobs

When you run the same job (same job name) at least three times, ClusterFlow also sizes it from all those runs together, using the near-worst runs (90th percentile of CPU use and 95th percentile of run time) and the largest memory peak, plus a safety margin. Time-limit advice waits until the job has finished at least five times. For GPU jobs it also checks how many GPUs were really busy and suggests fewer when most sat idle; `--fix-script` updates `--gpus` or the count in `--gres=gpu:...` for you. This is safer than advice from a single run, which might have been unusually small. These rules were checked on millions of real jobs from two supercomputing centres: see `docs/validation-eagle.md`.

## Recommendations

ClusterFlow suggests how to improve your next job:

- If CPU efficiency is low (under 50%), request fewer CPUs (ClusterFlow gives the number) or check that your code really runs in parallel.
- If memory efficiency is low (under 50%), request less memory next time: ClusterFlow gives the exact --mem value (peak + 25%, never below 1024M, and only when it saves at least 1 GB).
- If memory efficiency is high (>90%), warn that the job is near its limit.
- If time used is low (under 25%), suggest a shorter time limit: the run time + 50%, rounded up to 15 minutes, and only when that is shorter than the current limit.
- If GPUs were mostly idle, suggest fewer GPUs (or ask whether a single-GPU job really uses its GPU).
- If a job ran out of memory or timed out, suggest more resources. For memory, the suggestion is 1.5 times the larger of what was requested and the measured peak.
- If a single-core job ran 10 minutes or more with the CPU busy under 25% of the time, flag that it mostly waited (files, network or sleep): worth checking it is not stuck.
- Jobs the system ended (`PREEMPTED`, `NODE_FAIL`, `BOOT_FAIL`) are not counted as your waste and get no advice.
- Advice never suggests less of something that already ran out: if any task of an array, or any run of a job you repeat, ran out of memory (or time), ClusterFlow will not suggest lowering memory (or time) for it.

## Ready-to-paste settings for jobs you run often

For any job you have run at least 3 times (same name), the report sizes the next request from your near-worst runs and prints the lines to paste into your job script, for example:

    Paste into your job script:
      #SBATCH --cpus-per-task=13
      #SBATCH --mem=17700M
      #SBATCH --time=04:30:00

The rules: CPUs = busy cores in 90% of runs + 20%; memory = the largest peak + 50% (never below 1024M); time = the time 95% of runs finished within + 50%, rounded up to 15 minutes, only once the job has finished at least 5 times; GPUs (GPU jobs) = busy GPUs in 90% of runs + 20%, only when fewer than you asked for.

Only settings worth changing are listed. Replace the matching lines in your script; keep the others.

## Right-size a job script: `--fix-script`

`python3 clusterflow.py --fix-script job.sh` finds the job name (`#SBATCH --job-name` / `-J`, else the file name), takes the typical-job advice for it (at least 3 completed runs; 5 for `--time`) and writes `job.clusterflow.sh`: a copy with `--cpus-per-task`, `--mem`, `--time` and, for GPU jobs, `--gpus` set to the advised values, plus a diff of what changed. A GPU count in `--gres=gpu:N` or `--gres=gpu:type:N` is changed in place (the GPU type and other resources are kept). Your original is never modified. Short options (`-c 4`, `-t 1:00:00`) and trailing comments are handled; `--mem-per-cpu` is replaced by `--mem` (Slurm rejects both). Settings the script lacks are added after its last `#SBATCH` line. If the script hard-codes `OMP_NUM_THREADS=` (or MKL/OpenBLAS), you are reminded to use `$SLURM_CPUS_PER_TASK` instead.

## Check a job script before you submit it: `--check-script`

`python3 clusterflow.py --check-script job.sh` reads the script and lists mistakes, each with a line number and a severity:

- **error**: sbatch rejects the script or silently ignores a setting in it. No `#!` first line; Windows (DOS) line breaks (fix with `dos2unix job.sh`); a byte-order mark; `#SBATCH` lines after the first command (Slurm stops reading them there); an option sbatch does not know (`--cpus-per-tasks`, with a suggestion); a stray word or unmatched quote in an `#SBATCH` line; a `--time` Slurm cannot read (`4h`); more than one of `--mem`, `--mem-per-cpu` and `--mem-per-gpu`.
- **warning**: likely wrong or wasteful. `# SBATCH`, `#sbatch` or an indented `#SBATCH` (read as a comment); no `--time`; `OMP_NUM_THREADS` (or MKL, OpenBLAS, NumExpr) set to a number that does not match `--cpus-per-task` (use `$SLURM_CPUS_PER_TASK`); `--mem-per-cpu` x CPUs above 512 GB on one node; GPUs requested but nothing in the script looks like GPU work (asked as a question); `CUDA_VISIBLE_DEVICES` set by hand; `srun -n` / `mpirun -np` above the tasks the job asks for, or `mpirun` with no `--ntasks`; `--ntasks` above 1 with no `srun`/`mpirun` (the extra tasks sit idle); an `--output` / `--error` folder that does not exist in the folder you run the check from (Slurm does not create it; a `mkdir` inside the script is too late).
- **note**: a job array of more than 1000 tasks with no `%N` limit.

The exit code is 1 when there is an error, so you can make it a habit: `python3 clusterflow.py --check-script job.sh && sbatch job.sh`. Run it from the folder you submit from. With no export it needs no Slurm at all (it does not run sacct). Give an export too (`python3 clusterflow.py jobs.txt --check-script job.sh`) and it also looks at that job name's past runs: requests far above what the typical-job advice says (fix them with `--fix-script`), and earlier runs that ran out of memory or time with the same `--mem` / `--time` the script still asks for. `--json` prints the findings as JSON. On the web page, **Check script** next to **Right-size script** does the same (no log-folder check there).

## Jobs running now: `--live`

`python3 clusterflow.py --job 123456` analyses just that job (several: `--job 123456,123457`; an array task: `--job 123456_7`), asking `sacct` for it directly, like `seff` but with advice for next time. It cannot be combined with a file, `--days` or `--demo`.

`python3 clusterflow.py --live` looks at your running jobs (`squeue`, then `sacct` for what they asked for and `sstat` for what they have used so far). Jobs running for at least 10 minutes (`--live-after MIN`) get a verdict: almost no CPU use ("may be stuck", with the `scancel` command), CPUs mostly idle (with the core-hours that would still be wasted if it runs to its limit), or memory close to the limit. Add `--json` for machine-readable output; admins can add `--all-users`.

## Share or print a report: `--html`

Add `--html report.html` to write the whole report as one self-contained web page that you can open in any browser, print or email:

```bash
python3 dist/clusterflow.py jobs.txt --html report.html
python3 dist/clusterflow.py jobs.txt --anonymise --html report.html   # safe to share outside your group
```

## Work in a spreadsheet: `--csv`

Add `--csv report.csv` to write one row per job. After the verdicts (efficiencies, wasted core-hours, advice) come the raw figures they were worked out from: `alloc_cpus`, `mem_requested_mb`, `mem_used_mb` (peak, MaxRSS), `elapsed_s`, `time_limit_s`, `queue_wait_s`, `alloc_gpus` and `gpu_hours`. A figure missing from the export is left empty. Text that starts with `=`, `+`, `-` or `@` gets a leading `'`, so a job name can never run as a spreadsheet formula.

## For HPC teams: one report per user

Run with `--all-users --split-by-user reports/` to write one HTML report per user into `reports/` (for example `reports/amurphy.html`). Each file covers only that user's jobs, so you can send every researcher their own report.

## Show what improved: `--compare`

Keep an export from before you changed your job settings (`sacct ... > before.txt`). Later run `python3 dist/clusterflow.py --compare before.txt` (or with a newer export file). The report ends with a "Change since before" section: CPU and memory efficiency, wasted core-hours per job, and out-of-memory and timed-out jobs, then and now.

Each per-user report also shows the cluster average (CPU and memory efficiency across everyone in the file), so researchers can see where they stand.

## Try it first: `--demo`

To see what a full report looks like before using your own jobs, run:

```bash
python3 dist/clusterflow.py --demo
```

It analyses a small built-in sample (made-up jobs, marked as such at the top of the report) that shows every kind of finding: wasted CPUs, memory and time, out-of-memory and timed-out jobs, idle GPUs, a job array and typical-job advice. It works anywhere Python 3.6+ runs, with no cluster or data needed, and combines with the usual options (`--anonymise`, `--json`, `--csv`, `--cpu-hour-cost`).

## Options at a glance

| Option | What it does |
|---|---|
| `FILE` or `-` | Analyse a sacct export (or read it from stdin). Without it, ClusterFlow runs sacct itself. |
| `--days N` | Run sacct for the last N days (default 7). |
| `--all-users` | Add `-a` to sacct (admins). |
| `--top N` | How many jobs to list (default 5). |
| `--json` | Print the full analysis as JSON instead of the text report. |
| `--csv PATH`, `--html PATH` | Also write a CSV or HTML report. |
| `--split-by-user DIR` | One HTML report per user, plus `index.html`. |
| `--compare BEFORE` | Show what changed since an earlier export. |
| `--anonymise` | Replace user names, job names and job IDs with neutral labels. |
| `--cpu-hour-cost RATE`, `--gpu-hour-cost RATE`, `--currency SYMBOL` | Price the waste at your centre's rates (default currency £). |
| `--config FILE` | Centre settings (see below). |
| `--fix-script JOB.sh` | Write a right-sized copy of a job script. |
| `--check-script JOB.sh` | Check a job script for mistakes before you submit it (exit code 1 on errors). |
| `--live`, `--live-after MIN` | Check jobs running now. |
| `--demo` | Analyse the built-in made-up sample. |
| `--version` | Print the version. |

## For HPC teams: centre settings `--config`

`--config FILE` reads a file of `key = value` lines (lines starting `#` are comments):

```
min_runs = 3                  # runs needed for typical-job advice
time_min_runs = 5             # runs needed for typical-job --time advice
memory_margin = 1.25          # per-job and job-array --mem advice: peak x this
memory_confidence_share = 0.5 # below this share of jobs with memory figures, memory advice is low confidence
watts_per_core = 12           # energy estimate: W per busy core (Green Algorithms)
watts_per_gb_memory = 0.3725  # W per GB of memory allocated (Green Algorithms)
watts_per_gpu = 300           # W per busy GPU (A100/V100 class; an H100 SXM is 700)
pue = 1.5                     # data-centre overhead (at least 1)
grid_gco2_per_kwh = 130       # grid carbon intensity (about Great Britain, 2025)
idle_power_fraction = 0.5     # share of its power an idle allocated core or GPU draws (0 to 1)
```

The values shown are the defaults. The report prints a "Centre settings:" line listing the settings read from the file. An unknown key or a bad value is an error, so a typo cannot be ignored silently.
