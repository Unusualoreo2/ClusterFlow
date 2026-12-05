# What a safety margin buys and risks: memory advice on 2.3 million real jobs

5 Dec 2026. Memory is where right-sizing is risky: ask for too little and Slurm kills the job. ClusterFlow's typical-job `--mem` advice is the largest peak seen in earlier runs times a safety margin (1.5 as shipped). This note measures what each margin costs and saves on real history, so a centre can choose its own point on the curve (`memory_margin` and `min_runs` in a `--config` file).

![Saving against out-of-memory risk for margins from 1.0x to 3.0x](frontier.svg)

## Method

- Data: CC-IN2P3 December 2024 workload, 2,325,444 real jobs (Zenodo record 18668107, CC-BY 4.0). It has real `maxrss`, but no job names, so "the same job" is a user resubmitting an identical request (`tools/research/in2p3_sample.py`): 842 such groups.
- Rolling backtest: for every completed run, advice is built **only from the runs before it** (largest peak x margin), then tested on that run. Advice is given only when it would save at least 1 GB against the median earlier request and no earlier run was out of memory, the same conditions as the report.
- "Out of memory" here means the run's peak exceeded the advised `--mem`: following the advice would have killed it.
- Reproduce: `python3 tools/research/frontier.py SAMPLE.tsv --json docs/frontier-data.json`, then `python3 tools/research/frontier_chart.py docs/frontier-data.json docs/frontier.svg` (about a minute).

## Results (3 earlier runs, as shipped; full table in `frontier-data.json`)

| Margin | Advised runs | Would have run out of memory | Median request cut | GB-hours saved | GB-hours lost to those kills |
|---|---|---|---|---|---|
| 1.0x (largest peak) | 38,734 | 4.36% | 76.0% | 1,084,782 | 51,176 |
| 1.2x | 34,055 | 1.16% | 75.3% | 958,625 | 12,087 |
| **1.5x (shipped)** | **29,045** | **0.80%** | **77.2%** | **819,351** | **5,102** |
| 2.0x | 24,505 | 0.60% | 76.8% | 653,401 | 2,913 |
| 3.0x | 19,767 | 0.45% | 75.0% | 424,235 | 2,250 |

## What it says

- **The risk is not smooth.** Going from 1.0x to 1.2x removes nearly three quarters of the would-be kills (4.36% to 1.16%) for a 12% smaller saving. Going from 1.5x to 3.0x removes only a further 0.35 percentage points and gives up half the saving. The shipped 1.5x sits where the curve bends.
- **Waiting for more runs is cheaper than a bigger margin.** At 1.5x, waiting for 5 earlier runs instead of 3 cuts the kill rate from 0.80% to 0.62% and for 10 runs to 0.40%, for a saving only 4 to 12% smaller in GB-hours. A bigger margin buys the same safety at a much higher price.
- **The remaining kills are inputs larger than anything seen before.** History cannot foresee them. Since v1.1 the report says so when a job's peaks vary a lot or keep growing.
- **Per GB-hour lost to a wrong answer, about 160 are saved** at the shipped setting (819,351 / 5,102), counting only the memory-hours of the killed run. A kill also costs the researcher a day, which is why the shipped margin is not the one that maximises GB-hours.

Limits: one centre, one month, and a stand-in for job names. The CPU and `--time` rules were checked the same way in `validation-eagle.md` (NREL Eagle, 11 million jobs). Memory and CPU on a second dataset with real job names is still to do.
