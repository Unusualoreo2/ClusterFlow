#!/bin/bash
#SBATCH --job-name=cf_fail
#SBATCH --partition=k2-hipri
#SBATCH --cpus-per-task=1
#SBATCH --mem=500M
#SBATCH --time=00:05:00
#SBATCH --output=logs/%x-%A_%a.out

cd "$SLURM_SUBMIT_DIR"
python3 burn.py 1 20 50; exit 3   # FAILED, exit code 3
