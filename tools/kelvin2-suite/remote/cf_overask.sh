#!/bin/bash
#SBATCH --job-name=cf_overask
#SBATCH --partition=k2-hipri
#SBATCH --cpus-per-task=8
#SBATCH --mem=8G
#SBATCH --time=01:00:00
#SBATCH --output=logs/%x-%A_%a.out

cd "$SLURM_SUBMIT_DIR"
python3 burn.py 1 120 300    # 1 of 8 cores, 300M of 8G, 2 of 60 min
