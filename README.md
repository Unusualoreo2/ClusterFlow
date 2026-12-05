# ClusterFlow

A Slurm job efficiency analyser that shows how much of the requested CPU, memory and time jobs actually used, and what to request next time.

**[Sample report and validation](https://unusualoreo2.github.io/ClusterFlow/)**: see a report without installing anything, and how the advice was backtested on millions of real jobs.

## Export your jobs

```
sacct -P --units=M -S now-7days --format=JobID,JobName,User,Partition,State,ExitCode,Submit,Eligible,Start,Elapsed,Timelimit,AllocCPUS,TotalCPU,ReqMem,MaxRSS,AllocTRES,TRESUsageInAve,TRESUsageInTot > jobs.txt
```

Do not add `-X`: memory usage is recorded on the job steps, which ClusterFlow merges into each job automatically.

## Which exports work

`|`, comma or tab separated `sacct` output with at least `JobID` and `State`. The more of the columns above you include, the more ClusterFlow can tell you: any figure it cannot compute is listed as a note instead of being guessed. Output from `sacct` without `-P` (space-padded columns) is not supported.

## Run it on Windows

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
powershell -ExecutionPolicy Bypass -File scripts\run.ps1
```

Open http://127.0.0.1:8000

## Run it on the cluster (command line)

Copy the single file `dist/clusterflow.py` to the cluster (Python 3.6+, standard library only; tested on real 3.6.8 and 3.8.10), then on a login node:

```bash
python3 clusterflow.py                 # runs sacct for your jobs of the last 7 days
python3 clusterflow.py --demo           # see what a report looks like (made-up data)
python3 clusterflow.py --days 30 --top 10
python3 clusterflow.py jobs.txt --csv report.csv     # one row per job, raw figures included
python3 clusterflow.py jobs.txt --html report.html   # one file to open, print or email
python3 clusterflow.py --all-users --split-by-user reports/   # admins: one HTML report per user
python3 clusterflow.py --days 30 --compare last_quarter.txt   # what improved since an earlier export
python3 clusterflow.py --fix-script job.sh     # writes job.clusterflow.sh, right-sized from job.sh's past runs
python3 clusterflow.py --check-script job.sh && sbatch job.sh   # check for mistakes first; exit 1 on errors
python3 clusterflow.py --job 123456             # one job, like seff but with advice for next time (also 123456_7, or 1,2,3)
python3 clusterflow.py --live                  # jobs running now: flag idle or stuck ones while they can be cancelled
sacct -P ... | python3 clusterflow.py -
```

Other options: `--all-users` (admins: adds `-a` to sacct), `--anonymise` (no names, safe to share), `--json` (machine-readable output), `--top N`, `--live-after MIN` (with `--live`: only judge jobs running at least MIN minutes, default 10), `--config FILE` (centre settings, see below), `--version`. Run `python3 clusterflow.py --help` for all of them. No data leaves the cluster.

## Run it with Docker

Tested with Docker Desktop 29 (WSL 2) on Windows 11: the image serves the web app on port 8000 and runs as a non-root user. `tests/test_docker.py` builds and checks it whenever Docker is running.

```bash
docker build -t clusterflow .
docker run -p 8000:8000 clusterflow
```

## Results on real data

Analysis of the IN2P3 Computing Center 2024 job dataset (Zenodo record 18668107, CC-BY 4.0) was performed on a desktop PC. The dataset is not stored in this repository.

| Metric | Value |
|------|-------|
| Average CPU efficiency | 69% |
| Average memory efficiency | 33% |
| Wasted core-hours | 5,072,809 |
| Out-of-memory jobs | 15,071 |

December 2024 data, comprising 2,374,219 jobs, was processed in about 72 seconds. The --split-by-user option generated 383 per-user HTML reports in under 3 minutes.

ClusterFlow has been run live on QUB's Kelvin2 (29 Nov - 1 Dec 2026): the pilot kit in `pilot/` passed 6/6 and a wider sample-job suite (CPU, memory, time, arrays, MPI, GPU) passed 26/26. It has not yet been piloted by real Kelvin2 users.

The typical-job rules were backtested on real job history (NREL Eagle and CC-IN2P3): see `docs/validation-eagle.md`. What each memory safety margin buys and risks, on 2.3 million real jobs: `docs/validation-frontier.md`.

## GPU jobs

If your export includes `AllocTRES` (and, on clusters with GPU accounting, `TRESUsageInAve`), ClusterFlow reports GPU-hours, average GPU utilisation and advice for idle GPUs, overall, per user and per job.

## Cost of waste

ClusterFlow never guesses prices. Give it your centre's rates and it prices the waste:

```bash
python3 clusterflow.py --cpu-hour-cost 0.02 --gpu-hour-cost 1.50 --currency £
```

The web app has a "Price the waste" box for the same. Wasted CPU time = allocated minus used core-hours; idle GPU time = GPU-hours x (100% - GPU utilisation).

## Energy and carbon

Every report estimates the energy the jobs used and how much of it went on allocated cores and GPUs that sat idle:

```
Estimated energy:      53.1 kWh (6.90 kg CO2e, like driving 40.6 km in an average petrol car)
Idle allocations:      19.3 kWh (2.50 kg CO2e) drawn by allocated cores and GPUs that sat idle
```

It is a model estimate in the style of [Green Algorithms](https://doi.org/10.1002/advs.202100707), from what each job was allocated, not a meter reading: Slurm's `ConsumedEnergy` is the whole node's energy, shared with other users' jobs, so it cannot be charged to one job. Busy cores draw 12 W each and GPUs 300 W; **idle allocated cores and GPUs are counted at half that** (the node stays on and nobody else can use them), and that half is the "idle allocations" figure; memory adds 0.3725 W per GB; everything x PUE 1.5; CO2e at 130 g per kWh (about Great Britain's 2025 grid average). Each factor is a centre setting (`--config`). Jobs without CPU-time or GPU-utilisation figures count their cores as busy and get no idle figure; with no usable figures at all the lines are left out.

## API

- `GET /` serves the frontend
- `POST /api/analyze` accepts a sacct file upload and returns JSON
- `POST /api/analyze-text` accepts sacct text in a JSON body and returns JSON
- `POST /api/report-html` accepts sacct text in a JSON body and returns the self-contained HTML report
- `POST /api/fix-script` accepts sacct text and a job script in a JSON body and returns the right-sized script
- `POST /api/check-script` accepts a job script (and optionally sacct text) in a JSON body and returns the pre-submission findings (`severity`, `line`, `message`)
- `GET /api/example` returns the built-in demo sample (the same data as `--demo`)
- `GET /api/health` returns a health check

## What it measures

Per job, plus per-user and per-partition summaries (sorted by wasted core-hours) when the export includes the User and Partition columns.

| Metric | Formula |
|---|---|
| CPU efficiency % | `TotalCPU_s / (Elapsed_s * AllocCPUS) * 100` |
| Memory efficiency % | `MaxRSS_MB / ReqMem_MB * 100` |
| Time used % | `Elapsed_s / Timelimit_s * 100` |
| Wasted core-hours | `(Elapsed_s * AllocCPUS - TotalCPU_s) / 3600` |

- CPU efficiency < 50% and AllocCPUS > 1 → suggest `ceil(AllocCPUS * eff * 1.2)` CPUs
- Memory efficiency < 50% → suggest `ceil(MaxRSS_MB * 1.25)` MB (at least 1024 MB)
- Memory efficiency > 90% → warn that job is close to memory limit
- Time used < 25% → suggest a time limit of `Elapsed * 1.5`, rounded up to the next 15 minutes (only when that is shorter than the current limit)
- State `OUT_OF_MEMORY` / `TIMEOUT` → say so and suggest more memory (`ceil(max(MaxRSS, request) * 1.5)`) / more time
- GPU utilisation < 50% on several GPUs → suggest `--gpus=ceil(GPUs * util * 1.2)`; < 30% on one GPU → ask whether the job really uses it
- `--mem` advice is never below 1024 MB, and advice never lowers memory or time for a job that already ran out of it
- Jobs that are still running (`RUNNING`, `PENDING`) are skipped; jobs ended by the system (`PREEMPTED`, `NODE_FAIL`, `BOOT_FAIL`) count no waste and get no advice.

**Typical jobs.** For a job a user ran at least 3 times (same name, `COMPLETED`), the advice is sized from all runs: `--cpus-per-task = ceil(p90 busy cores * 1.2)`, `--mem = ceil(largest peak * 1.5)`, GPU jobs `--gpus = ceil(p90 busy GPUs * 1.2)`, and `--time = p95 run time * 1.5` rounded up to 15 minutes, which needs at least 5 runs. The report prints `#SBATCH` lines to paste; `--fix-script job.sh` writes them into a copy of the script (including `--gpus` or the count in `--gres=gpu:...`).

**Before you submit.** `--check-script job.sh` reads a job script and reports mistakes with a line number: settings sbatch rejects or silently ignores (`#SBATCH` lines after the first command, `# SBATCH` / `#sbatch` typos, misspelt options, an unreadable `--time`, `--mem` together with `--mem-per-cpu`, no `#!` line, Windows line breaks), thread counts that do not match `--cpus-per-task`, GPUs requested but apparently unused, `srun` / `mpirun` task counts above `--ntasks`, `--ntasks` with no launcher, and a missing log folder. Exit code 1 on any error, so `python3 clusterflow.py --check-script job.sh && sbatch job.sh` submits only clean scripts. Given an export as well, it also compares the script with that job name's past runs (oversized requests, and runs that ran out of memory or time with the same request). It never runs sacct by itself.

## Centre settings: `--config`

`--config FILE` reads `key = value` lines: `min_runs` (runs needed for typical-job advice, default 3), `time_min_runs` (runs needed for typical-job `--time` advice, default 5), `memory_margin` (per-job and array `--mem` margin, default 1.25) and `memory_confidence_share` (below this share of jobs with memory figures, memory advice is marked low confidence, default 0.5), plus the energy factors `watts_per_core` (12), `watts_per_gb_memory` (0.3725), `watts_per_gpu` (300), `pue` (1.5), `grid_gco2_per_kwh` (130) and `idle_power_fraction` (0.5). The report lists the settings read from the file on a "Centre settings:" line.

## Queue wait time

When the export includes `Submit` (or `Eligible`, which leaves out holds and dependencies) and `Start`, ClusterFlow also shows how long jobs waited in the queue: the average and longest wait overall, the average per user and per partition, and the wait of each job. Jobs that never started have no wait time.

## Tests

```powershell
.venv\Scripts\python -m pip install pytest httpx
.venv\Scripts\python -m pytest
```

## Roadmap

- Roofline analysis from likwid/perf counters (planned, not built)
- Multi-user hosted version (planned)

## License

MIT (see LICENSE)