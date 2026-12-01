#!/bin/bash
#SBATCH --job-name=cf_sleeper
#SBATCH --partition=k2-hipri
#SBATCH --cpus-per-task=4
#SBATCH --mem=2G
#SBATCH --time=00:30:00
#SBATCH --output=logs/%x-%A_%a.out

cd "$SLURM_SUBMIT_DIR"
sleep 120                    # holds 4 cores, does nothing
