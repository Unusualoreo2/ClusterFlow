#!/bin/bash
#SBATCH -J cf_gpu_idle
#SBATCH -p k2-gpu-h100
#SBATCH --gres=gpu:h100:1
#SBATCH -c 2
#SBATCH --mem=4G
#SBATCH -t 00:15:00
#SBATCH -o cf_gpu_idle_%j.out
# Holds a GPU without using it (the common waste case); also records what GPU tooling the node has.
nvidia-smi -L
nvidia-smi --query-gpu=name,utilization.gpu,memory.used --format=csv
ls -d /usr/local/cuda* /opt/gridware/local/el8/pkg/*/cuda* 2>/dev/null | head
python3 -c "import torch; print('torch', torch.__version__)" 2>&1 | tail -1
sleep 180
