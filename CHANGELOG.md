# Changelog

All notable changes to ClusterFlow. Newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- `--check-script` with an export: for a job name with no past runs, the memory request is set against what jobs asking for the same amount on this cluster actually used (the request-size baseline).
- `docs/researcher-pilot.md`: a 10-minute handout with six feedback questions for real-user pilots; public site at https://unusualoreo2.github.io/ClusterFlow/ (sample report, validation).

### Added
- **How much of a request jobs here actually use**, by request size (memory: up to 4 GB ... over 256 GB; cores: 1 ... over 64): job count, median and 90th percentile of the share used, and the out-of-memory share. A baseline for a researcher with a new job and no history. `summary.request_bands`; section in the text/HTML reports and on the web page. Bands under 20 jobs are left out. On CC-IN2P3 December 2024, 90% of jobs asking for 5-16 cores kept under 44% of them busy.

## [1.2.0] - 2026-12-05

### Added
- `docs/validation-frontier.md`, `tools/research/frontier.py` and `frontier_chart.py`: the saving-versus-risk curve of the memory safety margin on 2.3 million real CC-IN2P3 jobs (shipped 1.5x: 0.80% would-be out-of-memory kills, 77% median request cut, about 160 GB-hours saved per GB-hour lost).

### Added
- **Why jobs did not finish:** failed, cancelled, timed-out and out-of-memory jobs are grouped by likely cause from `sacct` alone (state, exit code and signal, run time, memory peak against the request): out of memory, time limit, SIGKILL with memory at its limit, segmentation fault, abort, command not found (127), not executable (126), failure within a minute (set-up error), program error late in the run, cancelled. Each cause gets a count, plain advice and example job IDs; `summary.failure_causes` in JSON, a section in the text and HTML reports and on the web page; `exit_signal` per job. No logs are read, so the causes are named as likely.

## [1.1.0] - 2026-12-05

### Added
- `--job ID[,ID...]`: analyse specific jobs straight from `sacct -j` (a `seff` that also gives advice); IDs are validated, and it cannot be combined with a file, `--days` or `--demo`.
- Memory caveats on typical-job advice (`caveats` per profile; text report, `--fix-script` warnings, web page): a note when peak memory varied 2.5x or more between runs, or the latest runs use 1.3x more than the first (growing inputs). Only with 6+ runs and only when `--mem` advice is given. In the simulated pilot the growing-input job is flagged in 20 of 20 runs of the simulation; steady jobs are rarely flagged.

## [1.0.1] - 2026-12-05

### Added
- `tools/simulate_pilot.py` (and `tests/test_simulated_pilot.py`): simulated researchers with known true usage; advice built from their history is checked against their future runs. 20 seeds, 9 personas: advice would have broken about 0.3% of future runs (heavy-tailed memory is the weak spot, as expected); well-sized jobs get no change advice.

### Fixed
- Exports saved as UTF-16 (what Windows PowerShell's `>` writes), Latin-1 or with a BOM crashed with a traceback; they are now read (CLI, stdin, `--compare`, web upload). Binary files get a clear error.

## [1.0] - 2026-12-05

First release. Everything below under "Added", "Changed" and "Fixed" since 0.39 ships in 1.0. Full test run on Windows with Docker, real Python 3.6.8 and 3.8.10 and Node: 1170 passed. Windows test portability fixed (LF fixtures, POSIX join for remote log folders).

### Added
- `--check-script JOB.sh`: checks a job script for common mistakes before you submit it, with line numbers: settings sbatch rejects or silently ignores (`#SBATCH` after the first command, `# SBATCH` typos, misspelt options, bad `--time`, two memory options, no `#!`, Windows line breaks), thread counts that do not match `--cpus-per-task`, GPUs that look unused, `srun`/`mpirun` task counts, idle `--ntasks`, missing log folders. Exit code 1 on errors (`--check-script job.sh && sbatch job.sh`). With an export it also checks the job name's past runs (oversized requests, repeated out-of-memory or timeout with the same request). Also `POST /api/check-script` and a **Check script** button on the web page.

- Energy and carbon estimates: per job (`energy_kwh`, `wasted_energy_kwh`), summary totals with CO2e and a petrol-car comparison, and the energy drawn by allocated cores and GPUs that sat idle. Report lines "Estimated energy", "Idle allocations" and "Energy model" (text and HTML), `summary.energy` in JSON, two cards on the web page. A Green Algorithms-style model from each job's allocation (12 W per core, 0.3725 W per GB, 300 W per GPU, idle allocations at 50% power, PUE 1.5, 130 gCO2e/kWh), because Slurm's measured energy is the whole node's, shared with other jobs.
- Centre settings `watts_per_core`, `watts_per_gb_memory`, `watts_per_gpu`, `pue`, `grid_gco2_per_kwh`, `idle_power_fraction`.

### Changed
- Slightly faster `merge_steps` and queue-wait summary (offsets the per-job energy work in the 20k-job speed test).

### Fixed
- `--split-by-user`: users whose names map to the same file (`a@b` / `a_b`, `Bob` / `bob`, `index` / `index_user`, non-ASCII names) each get their own report (`_2`, `_3`, ...); the overview links and the report count are now right.
- `--csv` to a folder that does not exist gives a clear error instead of a traceback; `--html` is still written.
- `inf` / `nan` are rejected in the centre settings file and in `--cpu-hour-cost` / `--gpu-hour-cost` (they gave a crash or invalid JSON).
- `--top` below 0 and `--days` below 1 are rejected.
- No crash on a console that only accepts ASCII (Python 3.6 with `LANG=C`): characters such as `£` print as `?`.
- Web API: text with an invalid character (lone surrogate) gives a 400 error, not a server error; JSON bodies over 20 MB are refused before they are read.
- Web page: error messages are readable for any error response, only one error box is shown, old results are hidden after a failed analysis, and the chosen job-script file name is kept when the data are analysed again.

## [0.39] - 2026-12-01

### Changed
- Typical-job memory advice is now the largest earlier peak + 50% (was the 95th percentile + 20%). On real job history this ran out of memory less often for the same saving.
- Typical-job `--time` advice now waits until a job has finished at least 5 times (new centre setting `time_min_runs`; CPU and memory advice still start at 3 runs).

### Added
- Typical-job GPU advice: `--gpus=N` when most of the requested GPUs sat idle across runs.
- `--fix-script` also rewrites `--gpus` / `-G`, or the GPU count in `--gres=gpu[:type]:N` (keeping the type).

### Fixed
- `--time` advice equal to the current limit is no longer given.
- `--mem` advice is never below 1024M (a tiny peak used to give advice such as `--mem=8M`).

## [0.38] - 2026-11-30

### Added
- `--fix-script JOB.sh`: writes a right-sized copy of a job script from its past runs (also in the web app).
- `--live` and `--live-after MIN`: checks jobs running now and flags stuck or idle ones while they can still be cancelled.
- MPI and multi-node jobs: CPU time Slurm loses on MPI steps is recovered, memory is compared per node, and memory is never cut when it can only be estimated.
- Export command now ends with `TRESUsageInTot`.

### Fixed
- A user with no jobs in the time range was told columns were missing; now told to widen the range.
- Finished jobs reported above 100% memory (shared memory counted twice) now get a note instead of "request more".
- Timed-out jobs whose CPU time Slurm lost are no longer shown as 0% CPU and fully wasted.

## [0.37] - 2026-11-27
### Added
- `--config FILE` for centre settings: `min_runs`, `memory_margin`, `memory_confidence_share`. The report lists them.

## [0.36] - 2026-11-27
### Added
- Job outcomes (completed, failed, cancelled, out of memory, timed out, ended by system) and the most common exit codes of failed jobs. Export command now includes `ExitCode`.

## [0.35] - 2026-11-27
### Changed
- Typical-job advice uses only runs that recorded the figure, and says how many runs it is based on.

## [0.34] - 2026-11-27
### Added
- "Usable figures" line: share of jobs with CPU, memory and time figures. Memory advice is marked low confidence when most jobs lack memory figures.

## [0.33] - 2026-11-27
### Changed
- Queue wait is counted from `Eligible` when available, so holds and dependencies are left out. Export command now includes `Eligible`.

## [0.32] - 2026-11-27
### Fixed
- Requeued jobs: only the last attempt counts, so an earlier attempt's memory or out-of-memory state no longer leaks into the verdict.

## [0.31] - 2026-11-27
### Fixed
- Jobs ended by the system (`PREEMPTED`, `NODE_FAIL`, `BOOT_FAIL`) no longer count as the user's waste or get advice.

## [0.30] - 2026-11-27
### Added
- The web app's "Download CSV" includes the same raw figures as `--csv`.

## [0.29] - 2026-11-26
### Added
- `--csv` includes the raw figures behind each verdict.
### Security
- CSV cells starting `=`, `+`, `-` or `@` are escaped so they cannot run as spreadsheet formulas.

## [0.28] - 2026-11-26
### Added
- `--split-by-user` also writes an `index.html` listing all users by waste.
### Fixed
- `--version` reported 0.19.

## [0.27] - 2026-11-26
### Added
- "What to fix first" shows core-hours wasted, GB-hours of memory unused and GPU-hours idle.

## [0.26] - 2026-11-26
### Added
- Flags single-core jobs that mostly waited (CPU busy under 25% for 10 minutes or more).

## [0.25] - 2026-11-26
### Changed
- Faster on large exports.

## [0.24] - 2026-11-25
### Fixed
- Advice never lowers memory or time for a job array or repeated job that already ran out of it. Out-of-memory advice uses the larger of the request and the peak.

## [0.23] - 2026-11-25
### Added
- Queue wait by time limit shows the time by which 90% of jobs had started.

## [0.22] - 2026-11-25
### Added
- Queue wait grouped by time-limit band.

## [0.21] - 2026-11-25
### Added
- Per-user reports show the cluster average.

## [0.20] - 2026-11-25
### Changed
- Docker image runs as a non-root user and is tested.

## [0.19] - 2026-11-25
### Added
- `--version`, clearer `--help`, "Download report (HTML)" in the web app, HTML report readable in dark mode.

## [0.18] - 2026-11-25
### Added
- `--compare BEFORE`: shows what improved since an earlier export. Try-it-yourself guide with sample files.

## [0.17] - 2026-11-25
### Added
- `--split-by-user DIR`: one HTML report per user.

## [0.16] - 2026-11-25
### Added
- Paste-ready `#SBATCH` lines for typical jobs. Tested on real Python 3.6.8 and 3.8.10.

## [0.15] - 2026-11-25
### Added
- `--html PATH`: one self-contained report to open, print or email.

## [0.14] - 2026-11-25
### Added
- `--demo`: a report on built-in made-up data.
### Fixed
- `--anonymise` leaked names in typical-job advice.

## [0.13] - 2026-11-25
### Changed
- Impossible CPU efficiency (a Slurm accounting artefact on very short jobs) is ignored with a note. Project renamed from HPCFlow to ClusterFlow.

## [0.12] - 2026-11-25
### Added
- Published job dataset format; "What to fix first"; typical-job advice for jobs run several times. Tested on 2.37 million real jobs.

## [0.11] - 2026-11-25
### Added
- Cost of waste at your centre's rates (`--cpu-hour-cost`, `--gpu-hour-cost`, `--currency`).

## [0.10] - 2026-11-25
### Added
- Trend by day or week.

## [0.9] - 2026-11-25
### Added
- GPU jobs: GPU-hours, utilisation and idle-GPU advice.

## [0.8] - 2026-11-25
### Fixed
- Real `sacct` exports: tab-separated files, any-case headers and missing columns (shown as notes) are accepted.

## [0.7] - 2026-11-25
### Added
- Job-array summary. Faster on 100,000+ jobs.

## [0.6] - 2026-11-25
### Added
- `--anonymise` and the Kelvin2 pilot kit.

## [0.5] - 2026-11-25
### Added
- Queue wait; single-file cluster build (`dist/clusterflow.py`).
### Fixed
- One bad value no longer rejects a whole file.

## [0.4] - 2026-11-25
### Added
- Command-line tool for cluster login nodes.

## [0.3] - 2026-11-25
### Added
- Per-user and per-partition summaries; handles real-world `sacct` quirks.

## [0.2] - 2026-11-25
### Added
- First working version: CPU, memory and time efficiency per job with advice, a web API and a web page.
