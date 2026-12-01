# Typical-job advice checked on real job history (NREL Eagle 2018-2023, CC-IN2P3 2024)

30 Nov 2026. Question: if researchers had followed ClusterFlow's typical-job `--time` advice, how often would a later run have hit the new limit, and how much shorter would their limits have been?

## Data

NREL Eagle supercomputer jobs, Nov 2018 - Feb 2023 (OEDI submission 5860, `eagle_data.parquet`, 253 MB): 11.0 M Slurm jobs, 7.4 M of them COMPLETED. User and job name are consistent pseudonyms (`user0001`, `name00000001`), so repeated runs of one job can be grouped. Columns used: `job_id`, `user`, `name`, `state`, `wallclock_req` (limit, seconds), `run_time` (seconds), `processors_req`, `mem_req`. The release has no CPU or memory **usage** columns, so only time advice can be checked; the 2026 release (data.nlr.gov submission 295, with `cpu_eff` and `max_mem_eff`) is needed for memory and CPU.

167,072 (user, job name) groups have at least 4 completed runs. Random samples of groups were drawn (`tools/research/eagle_sample.py`, all states of each picked group kept, so earlier timeouts count as in the report).

## Method

Rolling backtest. For each completed run of a group, the advice is computed only from the runs before it, with the report's own conditions: at least `min_runs` completed earlier runs, no earlier TIMEOUT, advice only when it is under half the median earlier limit, rounded up to 15 minutes. The run "fits" if it finished within the advised limit; otherwise it would have timed out under the advice. Saving = how much shorter the advised limit is than the limit that run actually requested.

## Results

ClusterFlow as shipped (`tools/validate_typical.py`, 3,000 groups): advice covered **97.1%** of 9,876 later runs; median limit **84% shorter** than requested.

Sizing rules compared (`tools/research/time_rules.py`, 20,000 groups, 879,010 jobs):

| Rule | Runs before advice | Runs advised | Would have timed out | Median saving |
|---|---|---|---|---|
| p95 x 1.5 (current) | 3 (current) | 71,729 | 2.83% | 81.2% |
| p95 x 1.5 | 5 | 52,195 | 1.66% | 81.2% |
| p95 x 2 | 3 | 65,706 | 2.30% | 81.2% |
| p95 x 2 | 5 | 48,233 | 1.22% | 81.2% |
| max x 1.5 | 5 | 51,176 | 1.53% | 81.2% |
| max x 2 | 5 | 47,664 | 1.12% | 78.6% |

## Findings

- The advice is right about 97% of the time with the defaults and cuts typical limits by about four fifths.
- **How many runs it waits for matters more than the safety factor.** Waiting for 5 completed runs instead of 3 cuts would-be timeouts by about 40% (2.83% to 1.66%) at the same median saving; the price is advising about 27% fewer runs. A larger multiplier (x2, or the maximum instead of p95) helps less.
- The remaining misses are mostly jobs whose run time jumps above anything seen before (a new input size, a longer simulation): no rule based on past runs can see those coming. The report's advice should keep saying it is sized from past runs.
- Centres can already choose the stricter setting: `min_runs = 5` in a `--config` file. Adopted in v0.39: time advice now waits for 5 runs (setting `time_min_runs`).

## Reproduce

```bash
pip install pyarrow
curl -LO https://data.openei.org/files/5860/eagle_data.parquet
python3 tools/research/eagle_sample.py eagle_data.parquet sample_3000.txt 3000 1
python3 tools/validate_typical.py sample_3000.txt
python3 tools/research/eagle_sample.py eagle_data.parquet sample_20000.txt 20000 2
python3 tools/research/time_rules.py sample_20000.txt          # about 2 minutes
```

---

# Memory, CPU and time advice on real usage (CC-IN2P3, December 2024)

Eagle has no usage columns, so memory and CPU were checked on the CC-IN2P3 2024 workload dataset (Zenodo 18668107, CC-BY 4.0; month 12: 2.37 M jobs with real `maxrss` and `totalcpu`). It has **no job names**, so "the same job" is approximated as the same user resubmitting with an identical request: account, partition, CPUs, memory and time limit (`tools/research/in2p3_sample.py`; 842 such groups have at least 4 completed runs, 2.33 M jobs; the backtest uses each group's last 200 runs).

ClusterFlow as shipped (`tools/validate_typical.py`):

| Advice | Later runs tested | Held | Would have failed | Median saving |
|---|---|---|---|---|
| `--mem` | 36,648 | 97.8% | 2.2% (out of memory) | 76.1% |
| `--time` | 49,430 | 98.5% | 1.5% (timeout) | 90.0% |
| `--cpus-per-task` | 12,692 | 98.2% | 1.8% (slower, not failed) | 50.0% |

Memory sizing rules compared (`tools/research/mem_rules.py`, same groups; advice only when it saves at least 1 GB and the job never ran out of memory before, as in the report):

| Rule | Runs before advice | Runs advised | Would have run out of memory | Median saving |
|---|---|---|---|---|
| p95 x 1.2 (current) | 3 (current) | 36,648 | 2.20% | 76.1% |
| p95 x 1.2 | 10 | 33,561 | 1.81% | 76.0% |
| p95 x 1.5 | 3 | 31,689 | 1.42% | 77.0% |
| max x 1.2 | 3 | 34,055 | 1.16% | 75.3% |
| max x 1.5 | 3 | 29,045 | 0.80% | 77.2% |
| max x 1.5 | 10 | 26,329 | 0.40% | 77.0% |
| max x 1.2 + 512M | 10 | 27,370 | 0.32% | 71.3% |

## Findings (memory)

- **For memory the rule matters, unlike for time.** Sizing from the largest earlier peak instead of the 95th percentile halves would-be out-of-memory failures (2.20% to 1.16%) at almost the same saving. Largest peak x 1.5 brings it to 0.80% while still cutting requests by about three quarters; the price is advising about 20% fewer runs. Waiting for more runs helps too, less strongly.
- An out-of-memory kill loses the whole run, while a timeout can often be checkpointed, so memory advice deserves the more cautious rule.
- Adopted in v0.39: typical-job memory advice is now largest peak x 1.5.
- Caveats: one site, one month, mostly high-throughput jobs; the job-name stand-in (identical request) may merge different jobs that happen to ask for the same thing, which makes the advice look worse, not better. Re-check on Eagle/Kestrel 2026 (real hashed job names plus cpu_eff and max_mem_eff) when data.nlr.gov is back.

## Reproduce (memory/CPU)

```bash
curl -L -o 12.tsv.tar.gz https://zenodo.org/api/records/18668107/files/12.tsv.tar.gz/content && tar -xzf 12.tsv.tar.gz
python3 tools/research/in2p3_sample.py 12.tsv sample.tsv 3000 1
python3 tools/validate_typical.py sample.tsv        # about 6 minutes
python3 tools/research/mem_rules.py sample.tsv      # about 6 minutes
```

---

# Adopted in v0.39 (1 Dec 2026)

Defaults changed on the evidence above: typical-job memory = largest earlier peak x 1.5 (was p95 x 1.2); `--time` advice only after 5 completed runs (new setting `time_min_runs`; memory and CPU advice still from `min_runs` = 3). Same samples, same `tools/validate_typical.py`, re-run with v0.39:

| Advice | Data | v0.38 held | v0.39 held | Runs tested (v0.39) | Median saving (v0.39) |
|---|---|---|---|---|---|
| `--mem` | CC-IN2P3 | 97.8% | **99.2%** | 29,045 | 77.2% |
| `--time` | NREL Eagle | 97.1% | **98.4%** | 6,950 | 84.4% |
| `--time` | CC-IN2P3 | 98.5% | 98.5% | 48,223 | 90.0% |
| `--cpus-per-task` | CC-IN2P3 | 98.2% | 98.2% | 12,692 | 50.0% |

The price is fewer runs advised (memory 36,648 -> 29,045 on IN2P3; time 9,876 -> 6,950 on Eagle): ClusterFlow now stays quiet a little more often rather than give advice that would fail. Centres that prefer the old behaviour can set `time_min_runs = 3` in a `--config` file.
