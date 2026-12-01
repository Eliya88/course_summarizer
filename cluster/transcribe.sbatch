#!/bin/bash
# The app reads this job's log as logs/whisper_he_<job id>.out, so keep the job name.
#SBATCH --job-name=whisper_he
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=16G
#SBATCH --time=02:00:00

# Submitted by submit.sh, which sets TRANSCRIPTION_DIR, the log path, partition and GPU type.
AUDIO=$1
[ -f "$AUDIO" ] || { echo "audio file not found: '$AUDIO'"; exit 2; }
DIR=${TRANSCRIPTION_DIR:?run this through submit.sh}
ENV=${WHISPER_ENV:-$HOME/.conda/envs/whisper}
# The CUDA libraries come from pip (nvidia-cublas-cu12, nvidia-cudnn-cu12) inside the env.
# Take one folder: conda envs can hold both lib/python3.11 and a lib/python3.1 link to it, and both
# in LD_LIBRARY_PATH as "a b" leaves libcublas.so.12 unfound.
for NV in "$ENV"/lib/python3.*/site-packages/nvidia; do [ -d "$NV/cublas/lib" ] && break; done

export LD_LIBRARY_PATH=$NV/cublas/lib:$NV/cudnn/lib:$LD_LIBRARY_PATH
export HF_HUB_OFFLINE=1

nvidia-smi --query-gpu=name,memory.total --format=csv
"$ENV/bin/python" -u "$DIR/transcribe.py" "$AUDIO" "$DIR/output"
