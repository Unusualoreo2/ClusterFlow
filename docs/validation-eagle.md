# Typical-job time advice, checked on real job history (NREL Eagle, 2018-2023)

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
- Centres can already choose the stricter setting: `min_runs = 5` in a `--config` file. Whether to change the default is a product decision (decision pending).

## Reproduce

```bash
pip install pyarrow
curl -LO https://data.openei.org/files/5860/eagle_data.parquet
python3 tools/research/eagle_sample.py eagle_data.parquet sample_3000.txt 3000 1
python3 tools/validate_typical.py sample_3000.txt
python3 tools/research/eagle_sample.py eagle_data.parquet sample_20000.txt 20000 2
python3 tools/research/time_rules.py sample_20000.txt          # about 2 minutes
```
