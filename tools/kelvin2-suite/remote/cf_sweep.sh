#!/bin/bash
#SBATCH --job-name=cf_sweep
#SBATCH --partition=k2-hipri
#SBATCH --cpus-per-task=4
#SBATCH --mem=4G
#SBATCH --time=00:30:00
#SBATCH --output=logs/%x-%A_%a.out
#SBATCH --array=1-6
cd "$SLURM_SUBMIT_DIR"
python3 burn.py 1 $((60 + SLURM_ARRAY_TASK_ID * 10)) 400   # array: 1 of 4 cores
