# ClusterFlow: handoff and full report (updated 27 Nov 2026)

Read this first in a new session. Keep the new session lean: open files only when a task needs them.

---

## 1. What ClusterFlow is

ClusterFlow (renamed from **HPCFlow** on 25 Nov 2026) analyses Slurm job accounting data (`sacct` exports or published job datasets) and tells researchers and HPC teams what their jobs actually used and what to request next time.

**What it reports:**
- CPU, memory, time and GPU efficiency per job; wasted core-hours and idle GPU-hours.
- Queue wait; summaries per user, per partition, per job array, and by day or week.
- Cost of waste at the centre's own rates (`--cpu-hour-cost`, `--gpu-hour-cost`); it never invents prices.
- Exact advice: `--cpus-per-task`, `--mem`, `--time`, `--gpus`; out-of-memory and timeout jobs flagged.
- **HTML report:** `--html report.html` for one file to open, print or email.
- **For HPC teams:** `--split-by-user DIR` (one report per researcher) and `--compare BEFORE` (what improved).
- **Typical-job advice:** for jobs a user runs 3+ times, sized from near-worst runs (p90 CPU, largest memory peak x 1.5, p95 time from 5+ runs, p90 GPUs).
- "What to fix first" headline; `--anonymise` for shareable reports; plain-English notes when columns are missing.

**How it runs:**
- **Cluster CLI:** `dist/clusterflow.py`, one file, Python 3.6+ standard library only, nothing leaves the cluster. Can run `sacct` itself (`--days N`).
- **Local web app:** FastAPI (`scripts/run.ps1`, http://127.0.0.1:8000): upload/paste, cards, tables, CSV export, "Price the waste" box.

## 2. State at handoff

| Item | State |
|---|---|
| Version | v1.2.0, **1170 tests passing on the Windows PC** (3 skip: sh-stub live tests, which run on Linux; Docker, Python 3.6/3.8 and Node tests all run) |
| Repository | `C:\Users\Owner\Documents\Computer Science\ClusterFlow\MVP` (v0.14-v0.19 were built in the old `HPCFlow\MVP` copy: run `git pull` in ClusterFlow\MVP before using it) |
| Backup | Private GitHub repo `Unusualoreo2/ClusterFlow`; **every commit auto-pushes** (post-commit hook, log `.git/autopush.log`) |
| GitHub CLI | Portable build at `%LOCALAPPDATA%\Programs\gh-portable\bin\gh.exe`, signed in as `Unusualoreo2` (Windows admin install not possible) |
| Live cluster | **First live run on Kelvin2, 29 Nov 2026** (section 10): pilot 6/6 PASS; 3 bugs fixed, MPI built, `--fix-script` and `--live` added; committed as v0.38. v0.39 sample suite on Kelvin2 26/26 |
| Rename | Complete everywhere: code, docs, output, local folder and GitHub repo (25 Nov 2026) |

### State on 5 Dec 2026 (v1.2.x), read this before the older notes below

- **Released and public.** GitHub repo `Unusualoreo2/ClusterFlow` is public (MIT); releases v1.0 to v1.2.0 carry `clusterflow.py` as an asset; CI (`.github/workflows/tests.yml`: Python 3.12 full suite, Python 3.8 cluster tool) is green; GitHub Pages serves `docs/` at https://unusualoreo2.github.io/ClusterFlow/ (sample report, validation pages). The gh CLI is signed in with the `workflow` scope.
- **Git history was rewritten** on 5 Dec 2026 (business plan file and a university email removed); local clone was reset to match. Never push an old clone.
- **Added since v0.39:** `--check-script`, `--fix-script`, `--live`, `--job ID`, energy and carbon estimates, memory caveats (peaks that vary or grow), failure causes from sacct alone (`summary.failure_causes`), request-size baseline (`summary.request_bands`), UTF-16/Latin-1 export reading. See `CHANGELOG.md`.
- **Evidence:** `docs/validation-eagle.md`, `docs/validation-frontier.md` (memory margin curve, 2.3M real jobs), `tools/simulate_pilot.py` (invented researchers with known truth; `tests/test_simulated_pilot.py`), `tools/research/frontier.py`.
- **Tests:** about 1,215 on the Windows PC (3 skip: sh-stub live tests run on Linux). `tools/safe-commit.sh` gates every commit; it no longer needs Qwen for new work (the architect now writes code directly when Qwen is not in the loop).
- **Still waiting on the user / the outside world:** the Kelvin2 pilot with real researchers (the biggest gap), the NREL 2026 re-check (data.nlr.gov returned 503 on 5 Dec; memory and CPU rules still checked on one dataset without job names), and the user sending the Expanse outreach (draft in `business (private)/outreach-expanse.md`).
- **Windows notes:** Docker Desktop must be running for `tests/test_docker.py`; the old-Python tests use the embeddable builds in `%LOCALAPPDATA%\Programs\python-embed`. When patching files with scripts, keep each file's line endings (CRLF in the working tree).

## 3. How the work is done (the user's rules)

- **Architect / boss = the AI coding assistant, local Qwen = builder.** The architect writes the spec and tests; Qwen3-Coder implements; the architect verifies and only implements itself after Qwen fails twice. **Use Qwen whenever possible to save the architect usage.**
- Qwen runs locally: llama.cpp router at `http://127.0.0.1:8080/v1`, model `qwen3-coder-30b` (RX 9060 XT GPU).
- **Hand a task to Qwen:** write a task file, then `bash tools/qwen/qwen-task.sh <task.md> [max_tokens] [check-command]`. It runs Qwen with file tools limited to the project, then checks all tests plus the task's own check; on failure it rolls back and retries once. See `tools/qwen/README.md`.
- **Commit only with** `bash tools/safe-commit.sh "message"`: it rebuilds the bundle and refuses to commit unless every test passes.
- **Qwen limits:** its context is 32k tokens, so tell it exactly which lines to read and give ready-made code blocks; keep task files outside the repo (the scratchpad), not in `tools/`.
- **Qwen's second attempt starts from a rollback:** if attempt 1 got close, review its diff before letting attempt 2 run; attempt 2 may rewrite good code. Changing `from analysis import ...` in the CLI needs `scripts/build_bundle.py` to keep stripping it.

- **Qwen may write scratch scripts:** it once rewrote the root `debug_test.py`, which pytest collects, breaking every test run; `qwen-task.sh` rollback now restores it. Check `git status` for stray files after each run.
- **Qwen tips learned:** give exact `replace_text` snippets with unique anchors; for doc edits, make the new text end with the original heading (Qwen tends to delete headings); always review its diff (it sometimes invents field names, duplicates code or picks a simpler design); keep each task small.

## 4. What was built (25 Nov 2026, chronological)

| Version | Content |
|---|---|
| Setup | Local Qwen given file tools (script, then Open WebUI); architect/builder workflow agreed |
| v0.2 | Rebuilt the AI-generated v0.1, whose analysis could not work (no `MaxCPU` in sacct, fake Roofline); real efficiency engine, web API, web page; unsafe scripts removed |
| v0.3 | Real-world sacct quirks; per-user and per-partition summaries |
| v0.4 | Command-line tool for cluster login nodes |
| v0.5 | Fuzz-tested (one bad value used to reject the whole file); single-file bundle; queue wait |
| v0.6 | Kelvin2 pilot kit: six test jobs with known verdicts, automatic checker, `--anonymise`, guide |
| v0.7 | Scale (100k jobs ~2 s); job-array rollup; web table capped at 200 rows |
| v0.8 | Real public sacct captures: all were rejected before; tab files, any-case headers, partial columns with notes; two real-data bugs fixed |
| v0.9 | GPU jobs: GPU-hours, utilisation, idle-GPU advice |
| v0.10 | Usage trend by day or week |
| v0.11 | Cost of waste (CLI + web) |
| v0.12 | Published-dataset format; **full IN2P3 Dec 2024 month: 2.37M real jobs in ~72 s**; readable CLI report ("What to fix first"); typical-job advice |
| v0.13 | Impossible CPU efficiency (Slurm accounting artefact on very short jobs) ignored with a note; project renamed ClusterFlow |
| v0.14 | One-command demo: `clusterflow --demo` (built-in made-up sample showing every finding; also the web page's demo button); fixed `--anonymise` leaking names in typical-job advice |
| v0.15 | `--html report.html` for one file to open, print or email; bundle checked on Python 3.15 |
| v0.16 | Paste-ready `#SBATCH` lines for typical jobs (CLI, HTML, web); bundle tested on real Python 3.6.8 and 3.8.10 (`tests/test_real_old_python.py`, embeddable builds in `%LOCALAPPDATA%\Programs\python-embed`) |
| v0.17 | --split-by-user DIR: one HTML report per user for HPC teams; `analysis.analyze_by_user` parses once (200 users / 20k jobs: 1.4 s, was 28 s) |
| v0.18 | `--compare BEFORE`: what improved between two periods; try-it-yourself guide with before/after samples; Qwen worker cannot edit tests/ |
| v0.19 | `--version`; readable `--help`; web "Download report (HTML)"; HTML report readable in dark mode; IN2P3 month re-checked (same results); progress report and README synced |
| v0.20 | Folder move done (work continues in ClusterFlow\MVP); Docker Desktop + WSL 2 installed (user approved); image hardened (non-root, .dockerignore) and tested by `tests/test_docker.py` |
| v0.21 | Per-user reports show the cluster average; CPU advice wording tidied |
| v0.22 | Queue wait by time-limit band (CLI, HTML, web) |
| v0.23 | Shows the 90% wait mark, since the median hid the tail (IN2P3: 90% started within 14m for limits up to 1 h vs 7h 53m over 24 h); the advice line appears only when waits really grow |
| v0.24 | Advice never lowers memory or time that already ran out (arrays with an OOM task, typical jobs with OOM/TIMEOUT runs); OOM advice uses max(request, MaxRSS) |
| v0.25 | Faster: fixed-layout timestamp fast path and per-day parsing in the trend (400k real jobs 11.0 s -> 9.4 s, same results on Python 3.6/3.8/3.12) |
| v0.26 | Flags single-core jobs that mostly waited (>= 10 min, CPU busy < 25%): 3.3% of real 1-core IN2P3 jobs |
| v0.27 | "What to fix first" shows core-hours wasted, GB-hours of memory unused, GPU-hours idle (real sample: 2,613 multi-core jobs waste 129k core-hours); also on the web page |
| v0.28 | `--split-by-user` also writes index.html (all users by waste, linked); VERSION fixed (was stuck at 0.19) and now tested against this file's Version line: bump both on every release |
| v0.29 | `--csv` adds raw figures at the end (alloc CPUs, memory requested/used MB, elapsed, time limit, queue wait in seconds, GPUs, GPU-hours); text cells starting `= + - @` get a leading `'` (CSV formula injection, as the web CSV already did). Built on branch `feat/csv-raw-figures` |
| v0.30 | Web page's "Download CSV" adds the same raw figures as `--csv` (CPUs, memory requested/used MB, elapsed, time limit, queue wait, GPUs, GPU-hours); spec `tests/test_web_csv_raw.py` runs the page's own CSV code in Node. Built by Qwen first try |
| v0.31 | Jobs the system ended (`PREEMPTED`, `NODE_FAIL`, `BOOT_FAIL`, `analysis.SYSTEM_END_STATES`) keep their measured efficiencies but count 0 wasted core-hours, get no advice, no idle GPU-hours, and stay out of What to fix first; `system_ended` flag per job, `system_ended_count` in the summary, one note line (CLI, HTML, web). Spec `tests/test_system_ended.py`. Built by Qwen first try |
| v0.32 | Requeued jobs: when a JobID's parent row appears again, `merge_steps` starts a new attempt and keeps only the last one with its own steps (before, an earlier attempt's MaxRSS or OUT_OF_MEMORY step leaked into the final verdict). `attempts` per job, `requeued_count` in the summary, one note line. A job pasted twice from overlapping exports also counts as "listed more than once" (the note says so). Spec `tests/test_requeued.py`. Built by Qwen first try (architect fixed one indent) |
| v0.33 | Queue wait from `Eligible` when valid and not after Start, else `Submit` (holds and dependencies are not the scheduler's doing); `wait_from` per job and in the summary; report line "Queue wait from:"; export command everywhere now asks for `...,Submit,Eligible,Start,...`. Spec `tests/test_wait_eligible.py`. Qwen's code was right but both attempts failed because it rewrote the tracked root `debug_test.py` (pytest collects it); the rollback now restores that file too |
| v0.34 | Data quality: summary `data_quality` (jobs with usable CPU, memory, time figures); report line "Usable figures: CPU x%, memory y%, time z% of jobs" before the notes; note "Memory figures are missing for N of M jobs: memory advice is low confidence." when under half have them (`MEMORY_CONFIDENCE_SHARE`), unless a missing-column note already says so. Spec `tests/test_data_quality_line.py`. Built by Qwen first try |
| v0.35 | Typical-job advice uses only runs that measured the figure: CPU, memory and time advice each need >= 3 measured runs, and "Across N runs" cites that measured count (before: all runs, even if only one had MaxRSS); profiles gain `measured`. Spec `tests/test_profile_evidence.py`. Built by Qwen first try |
| v0.36 | Job outcomes: `analysis.summarize_outcomes` -> summary `outcomes` (completed, failed, cancelled, out of memory, timed out, ended by system, other) and `top_exit_codes` (top 3 non-zero exit codes of FAILED jobs); report lines "Job outcomes:" and "Failed exit codes:"; `exit_code` per job; export command now asks for `...,State,ExitCode,Submit,...`. Spec `tests/test_outcomes.py`. Built by Qwen first try |
| v0.37 | Centre settings: `--config FILE` (key = value lines) sets `min_runs` (typical-job advice), `memory_margin` (per-job and array --mem advice, default 1.25) and `memory_confidence_share` (default 0.5); `analysis.load_settings` / `apply_settings` / `SETTINGS`; report line "Centre settings:" lists overrides. Per-user reports from `--split-by-user` use the settings but do not print the line. Spec `tests/test_settings.py`. Qwen's code was right on attempt 1; both attempts were marked failed only by the 20k-job speed test (see section 9 note) |
| v0.39 | Typical-job defaults changed on real-history evidence (`docs/validation-eagle.md`, "Adopted in v0.39"): memory from the **largest** earlier peak x 1.5 (was p95 x 1.2) and `--time` advice only from **5** completed runs (new setting `time_min_runs`, default 5; memory/CPU still from `min_runs` = 3). Backtest: memory held 97.8% -> 99.2% (IN2P3), time 97.1% -> 98.4% (Eagle), median savings unchanged. Spec tests changed: `test_profiles.py`, `test_sbatch.py` (demo `train_net` now gets no --mem advice: 50 GB of 64 GB every run), `test_settings.py` (defaults), `test_fix_script.py` / `test_api_fix_script.py` (param_sweep 1080M -> 1350M), `test_validate_typical.py`. Built on the laptop without Qwen. **Also (Kelvin2 GPU test, 1 Dec):** a real idle H100 job (`data/kelvin2/gpu_idle_sacct.txt`; Kelvin2 records `gres/gpuutil`) was flagged correctly but exposed two advice bugs, now fixed: per-job and array `--time` advice equal to the current limit (3 min of 15 min -> "--time=00:15:00 instead"), and `--mem` advice below 1 GB ("--mem=8M" for a 6M peak; floor `MIN_MEM_ADVICE_MB` = 1024 for per-job, array and typical-job advice). Spec `tests/test_gpu_kelvin2.py`. v0.39 sample suite on Kelvin2: 26/26. **GPU advice for typical jobs:** p90 busy GPUs (gpuutil % x GPUs) x 1.2 from runs with GPU utilisation, `--gpus=N` only when fewer than the median request (an idle single GPU stays per-job advice); profile fields `gpus_requested`, `gpus_needed`, `measured.gpu` (GPU jobs only). `--fix-script` rewrites `--gpus`/`-G` or the count in `--gres=gpu[:type]:N` (type and other resources kept). Spec `tests/test_gpu_profiles.py`; `test_sbatch.py` now expects demo `train_net` (4 GPUs, 18% busy) -> `#SBATCH --gpus=1`. **Other sites' exports:** Slurm message lines (`sacct: error/warning: ...`, from 2>&1 or a paste) are now ignored (before the header they made the export look fixed-width; after it they became a fake job); `D-HH` / `D-HH:MM` durations are read; ReqMem `0n`/`0` (--mem=0) falls back to AllocTRES mem= / AllocMem. Spec `tests/test_sacct_variants.py` (unit suffixes, c/n ReqMem, het/array/step JobIDs, states, -p trailing '\|', CRLF, BOM, column order). **Docs audit for v1.0 (1 Dec):** README, user guide, architecture and AI guide brought up to date with the CLI; `CHANGELOG.md` and `docs/V1-CHECKLIST.md` added **Code review fixes (1 Dec):** `--fix-script` no longer adds `--cpus-per-task` to a script with `--ntasks`/`-n` (it multiplied the request) or `--gpus=` to one with `--gpus-per-node/task/socket`; `--mem-per-gpu` is replaced by `--mem` (Slurm rejects both); `--gpus=a100:4` keeps its type; `--gres` socket bindings `(S:0-1)` kept; typical-job CPU/GPU advice not given for multi-node runs (totals vs per node); several users sharing a job name -> status `ambiguous` unless a user is given (web API field `user`, page has a user box). Spec `tests/test_fix_script_review.py` **Speed (1 Dec):** the engine runs about 2.6x faster with byte-identical results (20k-job speed test on the i5-1335U laptop: 2.6 s -> 0.97 s; 100k `parse_timestamp` calls 0.67 s -> 0.04 s): pure text parsers remember results (bounded caches), the GC is paused during `analyze`, fewer passes over the jobs in the summaries, cheaper `read_sacct` / `merge_steps`. Note: that laptop runs with turbo off at 800 MHz, where 0.97 s is a small margin; on an efficiency core it takes ~2 s **GPU utilisation fix (1 Dec):** Slurm's `gres/gpuutil` is a SUM over the GPUs a task uses (verified in SchedMD source, `src/plugins/gpu/nvml/gpu_nvml.c` `gpu_p_usage_read`: reset once, then `+= smUtil` per device, no division), not an average; ClusterFlow read it as an average, so 1 busy GPU of 4 showed as 100% and the main idle-GPU case was missed. Now: step total from TRESUsageInTot (else Ave x NTasks), divided by the job's GPUs, capped at 100%. Demo `train_net` data changed 18 -> 72 (same 18% per GPU); GPU test helpers now write summed values. A 2-GPU H100 job keeping only GPU 0 busy (`data/kelvin2` probe `cf_gpu_sum.sh`, queued) will confirm on Kelvin2 **Check script (Unreleased):** `--check-script JOB.sh` (+ `POST /api/check-script`, web button): pre-submission static checks following sbatch's own parser, history checks with an export, exit 1 on errors; spec `tests/test_check_script.py` **Bug-hunt fixes (1 Dec):** `--split-by-user` file names are now unique (case-insensitive, `_2`, `_3`, never `index.html`), `--csv` write errors are clean (other files still written), inf/nan are rejected in settings and cost rates, `--top` < 0 / `--days` < 1 are rejected, the CLI no longer crashes on an ASCII-only console (Python 3.6, LANG=C), the web API returns 400 for a lone surrogate and 413 for JSON bodies over 20 MB before parsing, and the web page parses error bodies safely, keeps one error box, hides stale results on failure and remembers the chosen job-script file name (spec `tests/test_bughunt_fixes.py`). **Energy and carbon (1 Dec, Unreleased):** Green Algorithms-style estimate from the allocation (Kelvin2 ConsumedEnergyRaw is whole-node IPMI power, shared, so not used): per-job `energy_kwh` / `wasted_energy_kwh` (idle allocated cores and GPUs at `idle_power_fraction` 0.5 of 12 W/core, 300 W/GPU; 0.3725 W/GB; PUE 1.5; 130 gCO2e/kWh), summary `energy`, report lines "Estimated energy" / "Idle allocations" / "Energy model", web cards; six new settings, so `test_settings.py` defaults assertions (`test_defaults`, `test_apply_resets_first`) were updated on purpose. Spec `tests/test_energy.py`. Small `merge_steps` / wait-summary speedups keep the 20k-job test at the v0.39 time |
| v0.38 | First live Kelvin2 run (29-30 Nov 2026, laptop session, built without Qwen): 3 live bugs fixed (header-only export, memory >100% on finished jobs, timed-out jobs losing CPU time), MPI / multi-node jobs (mpirun and srun), `--fix-script` (CLI and web), `--live`, faster `parse_duration`. Details: section 10 |

**Real-data results (IN2P3, Zenodo 18668107, CC-BY 4.0, not stored in the repo):** 69% average CPU efficiency, 33% memory efficiency, 5.07M wasted core-hours, 15,071 out-of-memory jobs in one month.

## 5. Business side

Kept outside this public repository.

## 6. Waiting on the user

1. **GitHub `workflow` permission:** run `gh auth refresh -h github.com -s workflow` and approve the device code; then move `tools/ci/tests.yml` to `.github/workflows/` (steps in `tools/ci/README.md`). Never commit it there before approval, or every auto-push is rejected.
2. **Kelvin2 (QUB) access:** requested (up to 8 cores / 8 GB per job, <20 core-hours). When granted, follow `docs/pilot-guide.md` (about 15 minutes, 2.5 core-hours).
3. **COSMA: ignore** (user's instruction). No SSH keys exist on this PC.
4. Move to the new folder: run `git pull` in `Computer Science\ClusterFlow\MVP` FIRST, check `git log -1` there matches GitHub, then delete the old `Computer Science\HPCFlow` folder (close sessions using it first).

## 7. Open items and next candidates

- CIUK demo: done (`--demo`, `--html`, web demo button, `docs/try-it-yourself.md`).
- Raw figures in `--csv` (v0.29) and in the web page's "Download CSV" (v0.30): done.
- **Next build queue (27 Nov 2026, architect plan, cross-checked with ChatGPT and Gemini):** see section 9.
- Competitor to keep in mind: Expanse (expanse.sh), see the private business folder for notes.
- To check on a real cluster: sacct's MaxRSS is the peak of the largest single task, so multi-task (MPI) steps may show memory efficiency too low (per-node request vs one rank's peak). Test with an MPI job on Kelvin2 before trusting memory advice for them.
- Typical-job advice tested only on constructed data (IN2P3 has no job names).
- Docker: built and tested (v0.20).
- Python 3.6/3.8: run for real in the test suite (v0.16).
- Roofline / hardware-counter analysis; hosted multi-user version: not started.

## 8. Key files

| File | Purpose |
|---|---|
| `backend/analysis.py` | The engine (parsing, metrics, advice, summaries) |
| `backend/clusterflow_cli.py` | Command-line report |
| `backend/main.py`, `frontend/index.html` | Web app |
| `dist/clusterflow.py` | Single-file cluster build (`scripts/build_bundle.py`) |
| `tests/` | ~945 tests (the specs) |
| `docs/progress-report.md` | Detailed history |
| `docs/architecture.md` | All rules and formulas |
| `docs/user-guide.md`, `README.md` | Usage |
| `docs/pilot-guide.md`, `pilot/` | Kelvin2 pilot kit |
| `tools/qwen/`, `tools/safe-commit.sh`, `tools/ci/` | Workflow, gated commits, parked CI |

## 9. Next build queue (planned 27 Nov 2026)

**Overnight summary (27 Nov 2026, 02:00-04:00):** v0.30-v0.37 built, each from an architect spec test, Qwen as builder, gated commit. Real bugs fixed: system-ended jobs counted as user waste (v0.31); requeued attempts leaking memory/OOM into the final verdict (v0.32); typical-job advice sized from too few measured runs (v0.35). **Speed note:** from about 03:00 the 20k-job speed test (`tests/test_performance.py`, limit 1.0 s) ran at ~1.22 s for every version tonight, including ones that passed at 1 s earlier, with High performance power plan, 3.6 GHz, low load and the Qwen model unloaded. Likely Windows putting background work on the E-cores while nobody is at the PC; not a code regression (v0.36 -> v0.37 adds < 0.02 s). Re-run the suite with the PC in use before changing that test. Only MPI memory (blocked on Kelvin2) remains in the queue.


Architect writes the spec test, Qwen builds via `tools/qwen/qwen-task.sh`, one small task per version. Ranked by trust for HPC support teams (ChatGPT and Gemini, asked separately, both put trust/correctness ahead of new metrics).

| Next | Build | Why / evidence |
|---|---|---|
| ~~v0.31~~ done | **System-ended jobs are not the user's waste.** `PREEMPTED`, `NODE_FAIL`, `BOOT_FAIL` jobs: no wasted core-hours, no advice, left out of "What to fix first"; counted on their own line ("N jobs ended by the system"). | Probe 27 Nov: a PREEMPTED and a NODE_FAIL job each showed 3.8 wasted core-hours against the researcher. |
| ~~v0.32~~ done | **Requeued jobs:** the same JobID on several rows (requeue history) is kept once (last attempt) with a note "N jobs were requeued"; typical-job advice must not count attempts as separate runs. | Probe: duplicate JobID 13 collapsed silently. |
| ~~v0.33~~ done | **Queue wait from `Eligible`** when the column is present (falls back to `Submit`); report says which was used. | Holds and dependencies inflate Submit-to-Start waits. |
| ~~v0.34~~ done | **Data-quality line:** share of jobs with usable CPU, memory and time figures; memory advice marked "low confidence" when MaxRSS is missing for most jobs. | Missing must never read as zero. |
| ~~v0.35~~ done | **Evidence on typical-job advice:** "from N runs, p95 memory X GB, requested Y GB". | Support staff need to justify each change to a researcher. |
| ~~v0.36~~ done | **Failure breakdown:** count of FAILED / CANCELLED / OUT_OF_MEMORY / TIMEOUT / system-ended jobs, with the most common non-zero exit codes for FAILED (ExitCode column, added to the export command), in the summary and report. | Support staff triage failed jobs first. |
| ~~v0.37~~ done | **Centre settings file** (`--config FILE`, simple key = value): memory safety margin, min runs for typical-job advice, low-confidence share; active settings printed in the report. | Centres differ; defaults stay as now. |
| ~~next~~ built 29 Nov (uncommitted) | **MPI / multi-node jobs** (section 10). | Real Kelvin2 data `data/kelvin2/mpi_sacct.txt`, `mpi_srun_sacct.txt`; tests `tests/test_mpi_kelvin2.py`. |

## 10. First live run on Kelvin2 (29 Nov 2026, laptop session)

Run from the Linux laptop, not the Windows PC: Qwen was not available, so the architect built these fixes directly. (All of this was later committed as v0.38.) Patch copy: `~/clusterflow-tests/clusterflow-fixes-2026-11-29.patch` on the laptop.

- **Pilot kit (`pilot/`):** 6/6 PASS on v0.37 and on the patched bundle. All work ran as Slurm jobs (analysis too, via a dependent job), not on the login node. Kelvin2: default partition `k2-hipri` (3 h), compute-node Python 3.6.
- **Live test suite (outside the repo):** laptop command `clusterflow-test [--bundle FILE]` submits 9 sample jobs (incl. a 6-task array) plus a check job; 26/26 PASS with the fixes.
- **Bug 1, header-only export:** a user with no jobs in range was told `JobID` and `State` were missing. `_read_jobs` now reads the header line and says "No jobs in the sacct data ... widen the time range". Tests `tests/test_header_only.py`; `tests/test_fuzz.py` now also accepts "no jobs" as a header-level error.
- **Bug 2, memory above 100% on a finished job:** Slurm's MaxRSS adds up every process, so pages shared after `fork` are counted more than once (seen: 208%). Such jobs were told to "request a little more"; now they get an accounting note instead. 90-100% warning unchanged. Tests `tests/test_memory_over_100.py`.
- **Bug 3, timed-out jobs lose CPU time:** Kelvin2 recorded `TotalCPU=00:00.003` for 2 min of busy loop killed at the limit, so ClusterFlow showed 0% CPU and the whole allocation as waste. TIMEOUT jobs with < 1 s CPU after >= 60 s now have CPU efficiency and waste unknown, plus a warning line (same pattern as the >150% artefact). CANCELLED deliberately left alone (cannot be told apart from a genuinely idle job). Tests `tests/test_timeout_cpu_lost.py`.
- **Checked and left as designed:** typical-job memory advice (largest peak x 1.5 since v0.39) differs from per-job/array advice (`memory_margin`, 1.25): typical-job advice covers future runs, so it is deliberately the more cautious.
- **MPI probe:** 1-node (8 ranks) and 2-node (2x4) OpenMPI 4.1.6 jobs with known per-rank memory; findings and spec in section 9 (MPI row) and `tests/test_mpi_kelvin2.py`. OpenMPI on Kelvin2 without `module`: `/opt/gridware/local/el8/pkg/mpi/openmpi/4.1.6/gcc-8.5.0` (see `data/kelvin2/mpi_*.sh`).
- **Speed tests** fail on the laptop (2.7 s vs 1 s limit, on battery); they failed identically before any change.

### Added later the same session (all uncommitted, 897 tests pass; only the 2 laptop speed tests fail)

- **MPI / multi-node (was the blocked queue item).** Probes: `data/kelvin2/memrank.c` with `mpi_1node.sh`, `mpi_2node.sh` (mpirun) and `mpi_srun.sh` (srun --mpi=pmix). Findings: with mpirun the remote ranks' `orted` step records TotalCPU 0; with srun the rank step records TotalCPU 0 (job TotalCPU 0.086 s for 8 busy cores) and MaxRSS is the largest single rank (937M on a node holding ~2.7 GB). Fixes in `merge_steps` / `analyze_job`: lost step CPU recovered from TRESUsageInTot cpu= (else Ave x NTasks), only for steps with < 1 min TotalCPU; memory compared per node (ReqMem / nodes; `Mn` handled); steps with several tasks per node get an upper-bound per-node estimate (largest task x tasks per node, capped at TRES total; tasks = Tot mem / Ave mem) and a "keep --mem" message, never a cut; multi-node CPU advice names --nodes/--ntasks. Export command now ends `...,TRESUsageInAve,TRESUsageInTot` everywhere (code, CLI, README, docs, web page). v0.37 would have told the srun job to cut --mem to 1172M per node (out of memory).
- **Speed:** `parse_duration` skips its regex for values containing ':'; 20k jobs now 2.49 s vs 2.61 s (v0.37) on the laptop, 2.76 vs 2.82 s with TRES columns.
- **`--fix-script JOB.sh`** (CLI): writes `JOB.clusterflow.sh` from the typical-job advice for the script's job name, with a diff; handles -c/-t, spaces, comments, CRLF, --mem-per-cpu -> --mem, adds missing settings; warns about hard-coded OMP/MKL/OPENBLAS_NUM_THREADS. Tests `tests/test_fix_script.py`. Live on Kelvin2: cf_overask from 21 runs, 8 -> 2 CPUs, 8G -> 749M, 1 h -> 15 min.
- **`--live [--live-after MIN]`** (CLI): running jobs from squeue, request from sacct (`analysis.LIVE_SACCT_FORMAT`, JobIDRaw maps array tasks because sstat reports them by raw ID), usage so far from sstat; verdicts: may be stuck (< 5% CPU, with scancel), CPUs mostly idle (with core-hours still to waste if it runs to its limit), memory >= 90%. `analysis.analyze_live`. Real fixture `data/kelvin2/live_sacct.txt` + `live_sstat.txt`; tests `tests/test_live.py` (CLI tests use stub squeue/sacct/sstat). Live on Kelvin2 (Python 3.6.8): flagged the idle sleeper as stuck, 1-of-8-core jobs with ~6.9 core-hours still to waste, well-sized job "fine".
- Docs: README and user guide describe both new options. Version not bumped (do it when committing).


### Typical-job advice: validation tooling (30 Nov 2026)

- `tools/validate_typical.py EXPORT...`: rolling backtest. For each (user, job name) with more than `min_runs` completed runs, advice from runs 0..i-1 (`summarize_profiles`, as in the report) is checked on run i: did --mem hold its peak, --time cover it, --cpus-per-task cover its busy cores, and how much smaller than its request is the advice. Tests `tests/test_validate_typical.py` (includes a growing-memory job the advice must miss). On all Kelvin2 sample-job history (6 suite runs): 46 later runs, 100% fit, median saving 88% memory / 50% time / 50% CPUs; regular synthetic jobs, so weak evidence.
- **Real history to validate on:** NLR (ex-NREL) Eagle 2019-2024, 13.8 M Slurm jobs, job name / user / account replaced by hashes (repeat runs still groupable), with processors, memory_req, wallclock_req/used, cpu_eff, max_mem_eff (OEDI submission 8642; files on data.nlr.gov submission 295: `esif.hpc.eagle.job-anon.zip`, `datacard.md`); Kestrel 2023-2025 is submission 302. data.nlr.gov was offline (503) on 30 Nov 2026. `tools/eagle_to_sacct.py` converts the Parquet to a sacct-style export; its column mapping and units are provisional until checked with `--schema` against datacard.md. Checked and rejected: MIT Supercloud `slurm-log.csv` (no job names, no CPU time or MaxRSS), Kabre sacct dataset on Zenodo (no job names).
- **Result (30 Nov 2026): time advice checked on real history** - `docs/validation-eagle.md`. NREL Eagle 2018-2023 (OEDI 5860, 11 M jobs, pseudonymous job names, no usage columns so time only): current advice covered 97.1% of 9,876 later runs, limits 84% shorter. Over 71,729 runs: 2.83% would have timed out with min_runs 3, 1.66% with min_runs 5 (same median saving, 27% fewer runs advised); the multiplier matters less. **Decided in v0.39:** time advice waits for 5 runs (`time_min_runs`). Memory/CPU need the 2026 release (data.nlr.gov 295, offline today).
- **Result (30 Nov 2026): memory/CPU advice checked on real usage** - CC-IN2P3 Dec 2024 (no job names; "same job" = same user + identical request), section 2 of `docs/validation-eagle.md`. Shipped advice held: memory 97.8% (2.2% would run out of memory), time 98.5%, CPUs 98.2%. Memory rule matters: max x 1.2 halves OOM (1.16%), max x 1.5 gives 0.80%, at ~the same 75-77% saving. **Decided in v0.39:** max x 1.5.
