#!/bin/bash
#SBATCH --job-name=cf_timeout
#SBATCH --partition=k2-hipri
#SBATCH --cpus-per-task=1
#SBATCH --mem=500M
#SBATCH --time=00:01:00
#SBATCH --output=logs/%x-%A_%a.out

cd "$SLURM_SUBMIT_DIR"
python3 burn.py 1 300 50     # TIMEOUT at 1 min
