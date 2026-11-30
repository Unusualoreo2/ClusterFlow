#!/bin/bash
#SBATCH --job-name=cf_mpi_2node
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=4
#SBATCH --mem=4G
#SBATCH --partition=k2-hipri
#SBATCH --time=00:10:00
#SBATCH --output=%x_%j.out
OMPI=/opt/gridware/local/el8/pkg/mpi/openmpi/4.1.6/gcc-8.5.0
export PATH=$OMPI/bin:$PATH LD_LIBRARY_PATH=$OMPI/lib:$LD_LIBRARY_PATH OPAL_PREFIX=$OMPI
cd "$SLURM_SUBMIT_DIR"
mpicc -O1 -o memrank_$SLURM_JOB_ID memrank.c
mpirun ./memrank_$SLURM_JOB_ID 90
rm -f memrank_$SLURM_JOB_ID
