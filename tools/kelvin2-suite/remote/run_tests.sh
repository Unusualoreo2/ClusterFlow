#!/bin/bash
# Submit the ClusterFlow sample jobs plus a check job that runs once they have all ended.
# Safe on a login node: this only calls sbatch. Everything else runs on compute nodes.
# Last line of output: run=<id> check_job=<jobid>
set -euo pipefail
cd "$(dirname "$0")"
CF=${CF:-$HOME/clusterflow/dist/clusterflow.py}
RUN=$(date +%Y%m%d-%H%M%S)
OUT=results/$RUN
mkdir -p "$OUT" logs

sub() { sbatch --parsable "$@" | cut -d';' -f1; }

ids=()
for i in 1 2 3; do ids+=("$(sub cf_overask.sh)"); done   # 3 runs so ClusterFlow sizes from repeats
for j in cf_good cf_memheavy cf_sleeper cf_fail cf_timeout cf_sweep; do ids+=("$(sub "$j.sh")"); done
list=$(IFS=,; echo "${ids[*]}")
echo "$list" > "$OUT/job_ids"

# Job IDs reach the check job via $OUT/job_ids: --export splits on commas, so it cannot carry the list.
check=$(sub --dependency="afterany:${list//,/:}" --job-name=cf_check --partition=k2-hipri \
  --cpus-per-task=1 --mem=1G --time=00:10:00 --output="$OUT/check.out" \
  --export=ALL,CF="$CF",OUT="$OUT" check_job.sh)
echo "$check" > "$OUT/check_job"
echo "run=$RUN check_job=$check"
