# ClusterFlow architecture

Current version: v0.39. Section headings give the version that introduced each part. Every change is verified by running tests before it is accepted.

## Review of v0.1 (why it is being rebuilt)

- `sacct` has **no `MaxCPU` field**, and `MaxRSS` comes with unit suffixes (`4200M`, `3.2G`). Real exports would crash the parser.
- `MaxRSS / Elapsed` is not memory bandwidth, and `MaxCPU / 1e12` is not a FLOP ratio. sacct records neither FLOPs nor bytes moved, so **a Roofline classification cannot be computed from sacct alone**. v0.1 always answered "Balanced".
- `Elapsed` can be `MM:SS`, `HH:MM:SS` or `D-HH:MM:SS`. v0.1 only handled one form.
- Only the first row of the file was analysed.
- The Dockerfile start command (`backend/main:app`) is invalid. `/docs` overrides FastAPI's own docs with a file that does not exist. The frontend is never served.
- `scripts/optimize.sh` rewrites source files with `sed`. Removed from use.

## Product decision

ClusterFlow v0.2 is a **Slurm job efficiency analyser**. It answers the question every HPC user can act on: *did my jobs use what they asked for, and what should I request next time?* This is measurable from sacct. Roofline analysis comes back later as an optional add-on fed by `likwid`/`perf` counters, which really contain FLOPs and bytes.

## Input

The user exports their jobs with:

```
sacct -P --units=M -S now-7days --format=JobID,JobName,User,Partition,State,ExitCode,Submit,Eligible,Start,Elapsed,Timelimit,AllocCPUS,TotalCPU,ReqMem,MaxRSS,AllocTRES,TRESUsageInAve,TRESUsageInTot > jobs.txt
```

`-P` gives `|`-separated output. Comma-separated files (`--delimiter=,`) are also accepted. The delimiter is detected from the header line.
Do **not** add `-X` (allocations only): `MaxRSS` is recorded on the job steps, so with `-X` memory figures are empty. ClusterFlow merges each job's steps (`123.batch`, `123.0`) into the parent job, taking the largest MaxRSS.

## Metrics, per job

| Metric | Formula |
|---|---|
| CPU efficiency % | `TotalCPU_s / (Elapsed_s * AllocCPUS) * 100` |
| Memory efficiency % | `MaxRSS_MB / ReqMem_MB * 100` (ReqMem ending in `c`/`Mc` = per CPU: multiply by AllocCPUS; `n`/`Mn` = per node) |
| Time used % | `Elapsed_s / Timelimit_s * 100` |
| Wasted core-hours | `(Elapsed_s * AllocCPUS - TotalCPU_s) / 3600` |

## Recommendations (rules)

- CPU efficiency < 50% and AllocCPUS > 1 → suggest `ceil(AllocCPUS * eff * 1.2)` CPUs (at least 1), or check the code really runs in parallel.
- Memory efficiency < 50% → suggest `ceil(MaxRSS_MB * memory_margin)` MB (`memory_margin` default 1.25; at least 1024 MB; only when it saves at least 1024 MB).
- Memory efficiency > 90% → warn that the job is close to its memory limit.
- Memory efficiency > 100% on a finished job → accounting note (shared memory counted more than once), not "request more" (v0.38).
- Time used < 25% → suggest a time limit of `Elapsed * 1.5`, rounded up to the next 15 minutes (only when that is strictly shorter than the current limit).
- Single core, CPU busy < 25%, ran >= 10 min → "the job mostly waited" (v0.26).
- State `OUT_OF_MEMORY` → suggest `--mem = ceil(max(MaxRSS, ReqMem) * 1.5)`; `TIMEOUT` → more time or checkpointing.
- CPU, memory, time and GPU advice is given for `COMPLETED` jobs only.
- Jobs that are still running (`RUNNING`, `PENDING`) are skipped.

## Group summaries (v0.3)

When the header has `User` / `Partition`, `summary.by_user` / `summary.by_partition` list one entry per value (`(unknown)` if blank) with `job_count`, `avg_cpu_efficiency`, `avg_memory_efficiency` (averages over jobs that have a value) and `wasted_core_hours`, sorted by wasted core-hours descending. Otherwise both lists are empty.

Jobs in states RUNNING, PENDING, REQUEUED, SUSPENDED and RESIZING are skipped. Repeated header lines (joined exports) are ignored.

## Queue wait (v0.5, Eligible from v0.33)

`wait_s = Start - Eligible` when `Eligible` is valid and not after `Start`, else `Start - Submit`, in seconds; `wait_from` (per job and in the summary) says which was used (timestamps `YYYY-MM-DDTHH:MM:SS`; `Unknown`/`None` or Start before Submit give no value). Summary: `avg_wait_s`, `max_wait_s`; groups: `avg_wait_s`. Bad cell values anywhere are treated as missing, never as a reason to reject the file.

## Real-world exports (v0.8)

Tested against public `sacct` captures from real clusters. ClusterFlow reads `|`, comma and tab separated exports, column names in any case (`maxrss` = `MaxRSS`), and only requires `JobID` and `State`. Missing columns are reported as `warnings` (e.g. no `TotalCPU` -> no CPU efficiency) instead of rejecting the file. Fallbacks: CPU count from `NCPUS` or `cpu=` in `AllocTRES`/`ReqTRES`; memory request from `mem=` in `AllocTRES`/`ReqTRES`. A job Slurm marks `FAILED` whose step ran `OUT_OF_MEMORY` is reported as `OUT_OF_MEMORY`. Unknown totals are `null`, never 0. Fixed-width output (exported without `-P`) is refused with the correct export command. Job arrays are summarised in `summary.arrays`; the web table shows at most the 200 most wasteful jobs (CSV has all).

## GPU jobs (v0.9)

GPUs come from `AllocTRES` (or `ReqTRES`): `gres/gpu=N`, or typed `gres/gpu:<type>=N` (if both appear, the untyped total counts). `gpu_hours = GPUs x Elapsed`. Utilisation is the highest `gres/gpuutil` in `TRESUsageInAve` across the job and its steps; it exists only where the cluster has GPU accounting enabled, otherwise a note says it is unavailable. Advice (completed jobs only): under 50% busy on several GPUs, suggest `--gpus=ceil(GPUs x util x 1.2)`; under 30% on one GPU, ask whether the job really uses the GPU. Summary: `gpu_job_count`, `total_gpu_hours`, `avg_gpu_utilization`; groups: `gpu_hours`.

## Usage trend (v0.10)

`summary.trend = {"period": "day" | "week" | null, "rows": [...]}`. Jobs are dated by `Start` (falling back to `Submit`); exports spanning 14 days or less are grouped by day, longer ones by week (named after its Monday). Rows have the same fields as the per-user groups and are sorted oldest first. The CLI and web app show the trend only when there are at least two periods.

## Typical-job profiles (v0.12)

`summary.profiles`: per (user, job name) with at least 3 COMPLETED runs: `cpus_needed = ceil(p90 busy cores x 1.2)`, `mem_needed = ceil(largest peak memory x 1.5)` (at least 1024M, as for all --mem advice), for GPU jobs `gpus_needed = ceil(p90 busy GPUs x 1.2)` (busy GPUs = gpuutil % x GPUs, advised only when fewer than requested), `time_needed = p95 run time x 1.5` rounded up to 15 minutes (only from `time_min_runs` runs, default 5); compared with the median request. Advice only when it reduces the request (memory by at least 1 GB, time by more than half). Sorted by wasted core-hours.

## Data quality and accounting artefacts (v0.13-v0.38)

- CPU efficiency over 150% (very short jobs) is a Slurm accounting artefact: ignored, with a note (v0.13).
- `TIMEOUT` jobs with < 1 s TotalCPU after >= 60 s: CPU efficiency and waste unknown, with a note (v0.38).
- `PREEMPTED`, `NODE_FAIL`, `BOOT_FAIL` (`SYSTEM_END_STATES`): efficiencies kept, 0 wasted core-hours, no advice, left out of "What to fix first"; `system_ended` per job, `system_ended_count` in the summary (v0.31).
- Requeued jobs: only the last attempt is kept; `attempts` per job, `requeued_count` in the summary (v0.32).
- `summary.data_quality`: share of jobs with usable CPU, memory and time figures; memory advice is marked low confidence when under `memory_confidence_share` (default 0.5) of jobs have memory figures (v0.34).
- `summary.outcomes` (completed, failed, cancelled, out of memory, timed out, ended by system, other) and `top_exit_codes` (top 3 non-zero exit codes of FAILED jobs); `exit_code` per job (v0.36).
- `summary.request_bands` (v1.3): per request-size band (memory: 4 GB, 16 GB, 64 GB, 256 GB edges; cores: 1, 4, 16, 64) the job count, median and p90 of the share used (memory efficiency, or CPU efficiency; capped at 100), and for memory the share of jobs OUT_OF_MEMORY. System-ended jobs are not counted; bands under 20 jobs are omitted.
- `summary.failure_causes` (v1.2): for jobs ending FAILED, CANCELLED, TIMEOUT or OUT_OF_MEMORY (not system-ended), `analysis.classify_failure` picks the first matching rule: OUT_OF_MEMORY, TIMEOUT, CANCELLED; then for FAILED: signal 9 / exit 137 (with peak memory >= 90% of the request: killed for memory, else killed), signal 11 / 139 segfault, signal 6 / 134 abort, signal 15 / 143 terminated, exit 127 command not found, exit 126 not executable, non-zero exit within 60 s early failure, other non-zero exit program error, no exit code failed. Grouped by cause with count, core-hours wasted and up to 3 example job IDs, most common first. `exit_signal` per job is the second part of `ExitCode` when non-zero.
- Advice never lowers memory (or time) for a job array or typical job where any task or run already ran out of it (v0.24).

## MPI and multi-node jobs (v0.38)

Step CPU time lost by Slurm (remote `orted` steps under mpirun, rank steps under srun) is recovered from `TRESUsageInTot` `cpu=` (else Ave x NTasks), only for steps with < 1 min TotalCPU. Memory is compared per node (ReqMem / nodes). Steps with several tasks per node get an upper-bound estimate (largest task x tasks per node) and a "keep --mem" message, never a cut. Multi-node CPU advice names `--nodes` / `--ntasks`.

## Centre settings (v0.37, v0.39)

`--config FILE`, `key = value` lines (`analysis.load_settings`, `apply_settings`, `SETTINGS`): `min_runs` (3), `time_min_runs` (5), `memory_margin` (1.25), `memory_confidence_share` (0.5). Unknown keys and out-of-range values are errors.

## Energy and carbon (Unreleased)

A model estimate in the style of Green Algorithms (Lannelongue, Grealey & Inouye, Adv. Sci. 2021), from the allocation, because Slurm's measured `ConsumedEnergy` / `ConsumedEnergyRaw` (acct_gather_energy/ipmi, DCMI node power on Kelvin2, on `.batch` steps) is the whole node's energy, shared with other users' jobs: a 4-CPU job showed ~490 W and an H100 job with 1 of 4 GPUs ~3.9 kW (`data/kelvin2/energy_sacct.txt`). Measured energy is therefore not used.

- Per job (`analyze_job`): `energy_kwh = hours x (cores x W_core + GPUs x W_gpu + memory GB x W_GB) x PUE - idle x (1 - f)` and `wasted_energy_kwh = idle x f`, where idle = (idle core-hours x W_core + idle GPU-hours x W_gpu) x PUE, idle core-hours = `wasted_core_hours`, idle GPU-hours = GPU-hours x (1 - utilisation), f = `idle_power_fraction`. Memory is the job total (`req_mem_mb` x nodes). `wasted_energy_kwh` is None when neither CPU time nor GPU utilisation is known (energy then counts every core busy); system-ended jobs have 0 waste. CPU-only jobs are worked out inline with constants from `_energy_constants()` (computed once per analysis), GPU jobs in `_job_energy`.
- Summary `energy` (`_energy_summary`): `energy_kwh`, `co2_kg`, `car_km`, `jobs`, `wasted_energy_kwh`, `wasted_co2_kg`, `wasted_car_km`, `wasted_jobs` (jobs with usage figures), `model` (the factors used), `car_kg_co2e_per_km`; None when no job has figures. CO2e = kWh x `grid_gco2_per_kwh`; car comparison `CAR_KG_CO2E_PER_KM` = 0.17 (DESNZ 2025 conversion factors, average petrol car 0.163-0.181 kg/km).
- Settings (`ENERGY_DEFAULTS`, merged into `DEFAULT_SETTINGS`): `watts_per_core` 12, `watts_per_gb_memory` 0.3725, `watts_per_gpu` 300, `pue` 1.5 (>= 1), `grid_gco2_per_kwh` 130, `idle_power_fraction` 0.5 (0-1); sources in the comments in `analysis.py`.
- Output: CLI report lines "Estimated energy:", "Idle allocations:", "Energy model:" (so also the HTML summary table), JSON as above, web cards `energyCard` / `idleEnergyCard` (textContent only). Not in `--csv` (its columns are pinned) or the group tables (kept cheap for the 20k-job speed test).

## Job scripts and running jobs (v0.38)

- `--fix-script JOB.sh` (also `POST /api/fix-script`): finds the job name, applies the typical-job `#SBATCH` lines and writes `JOB.clusterflow.sh` with a diff. Rewrites `--cpus-per-task`/`-c`, `--mem`/`--mem-per-cpu`, `--time`/`-t`, `--gpus`/`-G` and the count in `--gres=gpu[:type]:N`; adds missing settings after the last `#SBATCH` line; warns about hard-coded `OMP_NUM_THREADS` (or MKL/OpenBLAS).
- `--check-script JOB.sh` (also `POST /api/check-script`; Unreleased): `clusterflow_cli.check_script(text, result=None, script_name, user, dir_exists)` returns `[{severity: error|warning|info, line, message}]`; pure (the CLI passes `os.path.isdir` for the log-folder check; the web API does not). Directives are read as sbatch does (`src/sbatch/opt.c`): `#SBATCH` in column 1 only, scanning stops at the first line whose first non-blank character is not `#`, words split on blanks with quotes grouping and an unquoted `#` starting a comment, getopt-style long/short options with unique abbreviations. Here-documents are skipped (an `#SBATCH` inside `cat > sub.sh <<EOF` is not flagged). Errors = what sbatch rejects (`sbatch.c`: no `#!` in the first two bytes, `\r\n` anywhere, NUL, empty; `opt.c`: unknown option, stray word, unmatched quote, bad `--time`, two memory options) or silently ignores (`#SBATCH` after a command). Warnings are worded for precision: thread vars only when > `--cpus-per-task` or between 2 and it (1 is a common deliberate choice), skipped with `--exclusive`/`--cpus-per-gpu`/`--ntasks` without `-c`; `srun -n` judged against tasks x cpus-per-task, `mpirun -np` against tasks; GPU-use and launcher detection deliberately broad (python, conda, containers; any `mpi`, `&`/`wait`, `parallel`). History checks (with an export): the typical-job profile for the script's job name (one user only) when the script asks for more than `cpus_needed` / `mem_needed_mb` / `time_needed_s` / `gpus_needed`, and OUT_OF_MEMORY / TIMEOUT runs whose `req_mem_mb` / `timelimit_s` is at least the script's request. CLI exit code 1 on any error.
- `--live [--live-after MIN]`: running jobs from `squeue`, requests from `sacct`, usage so far from `sstat` (`analysis.analyze_live`). Verdicts: may be stuck (< 5% CPU), CPUs mostly idle, memory >= 90%.

## Components

- `backend/analysis.py`: pure Python standard library, no pandas. Parsing, metrics and recommendations. Fully unit-tested.
- `backend/clusterflow_cli.py`: command line (text, HTML, CSV and JSON reports, demo data, `--fix-script`, `--check-script`, `--live`); bundled with the engine into `dist/clusterflow.py` by `scripts/build_bundle.py`.
- `backend/main.py`: FastAPI. `POST /api/analyze` (file upload), `POST /api/analyze-text`, `POST /api/report-html`, `POST /api/fix-script`, `POST /api/check-script`, `GET /api/example`, `GET /api/health`. `GET /` serves `frontend/index.html`.
- `frontend/index.html`: upload, summary cards and a per-job table.
- `tests/`: pytest, run with `python -m pytest`.
