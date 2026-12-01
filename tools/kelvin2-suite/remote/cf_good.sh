#!/bin/bash
#SBATCH --job-name=cf_good
#SBATCH --partition=k2-hipri
#SBATCH --cpus-per-task=2
#SBATCH --mem=1G
#SBATCH --time=00:05:00
#SBATCH --output=logs/%x-%A_%a.out

cd "$SLURM_SUBMIT_DIR"
python3 burn.py 2 180 700    # well sized
