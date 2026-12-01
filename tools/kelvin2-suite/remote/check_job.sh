#!/bin/bash
# Slurm job submitted by run_tests.sh. Exports the sample jobs from sacct and checks ClusterFlow's verdicts.
cd "$SLURM_SUBMIT_DIR"
IDS=$(cat "$OUT/job_ids")
sleep 30   # give accounting time to record the last jobs' final figures
sacct -P --units=M -j "$IDS" \
  --format=JobID,JobName,User,Partition,State,ExitCode,Submit,Eligible,Start,Elapsed,Timelimit,AllocCPUS,TotalCPU,ReqMem,MaxRSS,AllocTRES,TRESUsageInAve \
  > "$OUT/jobs.txt"
python3 check.py "$CF" "$OUT"
