#!/bin/bash
#SBATCH --job-name=cf_memheavy
#SBATCH --partition=k2-hipri
#SBATCH --cpus-per-task=1
#SBATCH --mem=2G
#SBATCH --time=00:10:00
#SBATCH --output=logs/%x-%A_%a.out

cd "$SLURM_SUBMIT_DIR"
python3 burn.py 1 90 1600    # uses most of its memory
