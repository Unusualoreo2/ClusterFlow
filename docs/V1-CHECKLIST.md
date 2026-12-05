# ClusterFlow v1.0 release checklist

State on 5 Dec 2026, at v1.0. Remaining items 1 (full Windows run) and 5 (release) are done; CI (2), real-user pilot (3) and NREL 2026 re-check (4) still need the user or the data site. "Done" items name their evidence in the repository.

## Done

- **Core analysis is specified by tests.** 945 tests in `tests/`. Run on the Linux laptop on 1 Dec 2026: 929 passed, 14 skipped (Docker, real old Python and Node.js not installed there), 2 speed tests deselected (they fail on the laptop only, as before v0.38).
- **Runs where researchers are.** `dist/clusterflow.py` is one file, Python 3.6+, standard library only. Syntax rules checked by `tests/test_old_python.py`; real Python 3.6.8 and 3.8.10 runs in `tests/test_real_old_python.py` (on the Windows PC). Kelvin2 compute nodes run Python 3.6.8.
- **Live on a real cluster.** Kelvin2 (QUB), 29 Nov - 1 Dec 2026: pilot kit `pilot/` 6/6 PASS; v0.39 sample-job suite 26/26 PASS (CPU, memory, time, failures, timeout, a job array; `tools/kelvin2-suite/`); separate probes for MPI with mpirun and srun, an idle H100 GPU job, and `--live` with four running jobs (all five verdicts right). Bugs found live were fixed with tests from the real data: `tests/test_header_only.py`, `test_memory_over_100.py`, `test_timeout_cpu_lost.py`, `test_mpi_kelvin2.py`, `test_gpu_kelvin2.py`, `test_live.py` (fixtures in `data/kelvin2/`).
- **Advice rules checked on real job history.** `docs/validation-eagle.md`: time advice on NREL Eagle 2018-2023 (97.1% of later runs covered, limits 84% shorter); memory, time and CPU advice on CC-IN2P3 Dec 2024. The v0.39 defaults (memory = largest peak x 1.5; `--time` only after 5 runs) were chosen from these backtests. Tool: `tools/validate_typical.py`, tested by `tests/test_validate_typical.py`.
- **Scale.** IN2P3 December 2024, 2,374,219 real jobs, in about 72 s; 383 per-user reports in under 3 minutes (README).
- **Safety rules.** Advice never lowers memory or time that already ran out; `--mem` advice never below 1024M; system-ended jobs not counted as waste; data is HTML-escaped; CSV formula injection blocked; nothing leaves the cluster.
- **Docker image** builds and runs as non-root (`tests/test_docker.py`, on the Windows PC).
- **Docs match the v0.39 CLI** (audit 1 Dec 2026): README, `docs/user-guide.md`, `docs/architecture.md`, `docs/CLUSTERFLOW-FOR-AI.md`; every option in `--help` is documented; the export command matches `EXPORT_COMMAND` in `backend/analysis.py`. `CHANGELOG.md` added.

- **Energy and carbon estimates run live** (Kelvin2, 1 Dec 2026, Slurm job 11186621 on 154 real jobs): 0.25 kWh, idle share shown, model line printed. The 2-GPU summed-gpuutil confirm job 11185142 is queued (about 4 Dec).

- **Reproducible live suite** in `tools/kelvin2-suite/` (host set by `CF_HOST`); `--fix-script` help text names GPUs; the dated reports `docs/progress-report.md` and `docs/project-report-2026-11-25.md` are marked as snapshots.

## Remaining

1. **Full test run on the Windows PC**, including what the laptop skips: the 2 speed tests (`tests/test_performance.py`), Docker, real Python 3.6.8 / 3.8.10 and the Node.js web CSV tests. All must pass.
2. **GitHub CI: done (5 Dec 2026).** `.github/workflows/tests.yml` runs on every push (Python 3.12 full suite, Python 3.8 cluster tool); green on 12a893d.
3. **Pilot with real Kelvin2 users.** So far only our own sample jobs have been analysed live. Follow `docs/pilot-guide.md`; collect whether the advice was understood and safe to follow.
4. **Re-check typical-job memory and CPU advice on NREL 2026 data** (data.nlr.gov submission 295, Eagle with `cpu_eff` and `max_mem_eff`) when the site is back (503 on 30 Nov 2026). Memory and CPU rules are so far checked only on IN2P3, which has no job names ("same job" was approximated by user + identical request).
5. **Release:** set `VERSION = "1.0"` in `backend/clusterflow_cli.py` and the Version line in `docs/HANDOFF.md` together (a test checks they match), add a `[1.0]` section to `CHANGELOG.md`, rebuild `dist/clusterflow.py`, tag the commit.

Not needed for v1.0: Roofline analysis from hardware counters and a hosted multi-user version (README roadmap).

- **Simulated pilots and bug hunt (5 Dec 2026).** `tools/simulate_pilot.py`: 9 invented researchers, 20 seeds; advice from history broke about 0.3% of future runs (worst: heavy-tailed memory, 1.3%); 3000 mutated exports and 6000 malformed job scripts produced no crash. Found and fixed: UTF-16/Latin-1 exports crashed (`tests/test_encodings.py`).
