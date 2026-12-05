# ClusterFlow

Reads Slurm `sacct` output and tells researchers and HPC teams what their jobs actually used, what to request next time, and why jobs did not finish. One Python file, standard library only, nothing leaves the cluster. Open source (MIT).

**See it first:** [a sample report](demo-report.html) (made-up data, produced by `python3 clusterflow.py --demo --html report.html`).

## Why trust the advice

- Backtested on real job history: [what each memory safety margin buys and risks, on 2.3 million CC-IN2P3 jobs](validation-frontier.md), and [time advice on 11 million NREL Eagle jobs](validation-eagle.md). Advice is built only from earlier runs and tested on the next one.
- Every number is explainable by hand: [formulas and rules](architecture.md).
- Run live on QUB's Kelvin2; [pilot guide](pilot-guide.md). Want to try it on your own jobs? [A 10-minute handout for researchers](researcher-pilot.md), with a short feedback form.

## Try it

```bash
curl -LO https://github.com/Unusualoreo2/ClusterFlow/releases/latest/download/clusterflow.py
python3 clusterflow.py --demo          # a sample report
python3 clusterflow.py                  # your own jobs of the last 7 days (on a login node)
python3 clusterflow.py --job 123456     # one job, like seff but with advice for next time
python3 clusterflow.py --check-script job.sh && sbatch job.sh
```

[Source and full README on GitHub](https://github.com/Unusualoreo2/ClusterFlow) · [User guide](user-guide.md) · [Changelog](https://github.com/Unusualoreo2/ClusterFlow/blob/main/CHANGELOG.md)
