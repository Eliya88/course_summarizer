#!/bin/bash
# One-time setup on the cluster's login node. The app's "Set up cluster" button uploads this
# folder and runs it; by hand, run it from the folder this file was copied to:
#     bash setup.sh
# Makes the Python env (with conda) and downloads the Hebrew Whisper model (~3 GB) next to
# this script. Safe to run again: it skips what's already there.
#   WHISPER_ENV  where to make the env (default ~/.conda/envs/whisper; set the same path in
#                the app's Cluster settings if you change it)
set -euo pipefail
DIR=$(cd "$(dirname "$0")" && pwd)
ENV=${WHISPER_ENV:-$HOME/.conda/envs/whisper}
MODEL=$DIR/models/ivrit-large-v3
mkdir -p "$DIR/logs" "$DIR/output" "$DIR/models"
chmod +x "$DIR/submit.sh"

if [ ! -x "$ENV/bin/python" ]; then
    # Many clusters provide conda as an environment module; try the usual names.
    if ! command -v conda > /dev/null && type module > /dev/null 2>&1; then
        set +u  # module scripts often read unset variables
        for m in anaconda anaconda3 miniconda miniconda3 conda Anaconda3 Miniconda3; do
            module load "$m" > /dev/null 2>&1 && command -v conda > /dev/null && { echo "Loaded module $m"; break; }
        done
        set -u
    fi
    command -v conda > /dev/null || { echo "conda not found. Load it first (e.g. 'module load anaconda') and run again."; exit 1; }
    conda create -y -p "$ENV" python=3.11
fi
# The versions this was tested with. The CUDA libraries come from pip, so no cluster CUDA module is needed.
"$ENV/bin/pip" install --quiet faster-whisper==1.2.1 ctranslate2==4.8.4 \
    nvidia-cublas-cu12==12.9.2.10 nvidia-cudnn-cu12==9.27.0.42 huggingface_hub

if [ ! -f "$MODEL/model.bin" ]; then
    echo "Downloading the model to $MODEL ..."
    "$ENV/bin/python" -c "from huggingface_hub import snapshot_download as d; d('ivrit-ai/whisper-large-v3-ct2', local_dir='$MODEL')"
fi
"$ENV/bin/python" -c "import faster_whisper, ctranslate2"
echo "Ready. In the app, open Cluster settings and point it at $DIR"
