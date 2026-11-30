#!/bin/bash
# Submit a transcription job and wait for it to end.
# Usage: submit.sh /path/to/audio.mp3
#
# Settings, as environment variables (the app's Cluster settings pass them):
#   PARTITION     Slurm partition; empty uses the cluster's default
#   PREFER_GPU    Slurm GPU type to ask for first, e.g. rtx_3090; empty takes any GPU
#   FALLBACK_GPU  GPU type to switch to if PREFER_GPU hasn't started within PREFER_WAIT seconds
#   EXCLUDE       nodes to avoid, comma-separated (some kill jobs instantly: exit 0:53, no log written)
#   WHISPER_ENV   the conda env made by setup.sh (default ~/.conda/envs/whisper)
#
# The Course Summarizer app parses this script's output (logs/<stem>.submit). Keep:
#   - "job <N>" in every job line; the last match is the current job id;
#   - while the job runs, the last line is "job <N>: RUNNING (HH:MM)", so print nothing else then;
#   - exit code 0 only when the job COMPLETED.
PREFER_WAIT=${PREFER_WAIT:-60}
DIR=$(cd "$(dirname "$0")" && pwd)
SBATCH=$DIR/transcribe.sbatch
export TRANSCRIPTION_DIR=$DIR  # for the job: where transcribe.py, the model and output/ are
mkdir -p "$DIR/logs" "$DIR/output"

[ -n "$1" ] || { echo "usage: submit.sh /path/to/audio.mp3"; exit 2; }
[ -f "$1" ] || { echo "audio file not found: $1"; exit 2; }
# Absolute path for the job, without resolving symlinks (the output name comes from this name).
AUDIO=$(realpath -s "$1")

# Prints the new job id, or sbatch's error message on stderr. $1: GPU type, or empty for any.
submit() {
    local out err
    err=$(mktemp)
    out=$(sbatch --parsable --gres="gpu:${1:+$1:}1" --output="$DIR/logs/%x_%j.out" \
          ${PARTITION:+--partition=$PARTITION} ${EXCLUDE:+--exclude=$EXCLUDE} "$SBATCH" "$AUDIO" 2>"$err")
    if [ $? -ne 0 ] || [ -z "$out" ]; then
        echo "sbatch failed: $(cat "$err")" >&2
        rm -f "$err"
        return 1
    fi
    rm -f "$err"
    echo "${out%%;*}"
}

# Prints the job state: squeue's while the job is queued, sacct's once it has left the queue.
# squeue exits 1 both for a finished job and for a failed query, so an empty answer is checked
# with sacct, and failures of both are retried quietly. Prints UNKNOWN if nothing answers.
state() {
    local s
    for _ in 1 2 3 4 5 6; do
        s=$(squeue -h -j "$1" -o %T 2>/dev/null)
        [ -n "$s" ] && { echo "$s"; return; }
        # %30: the default width cuts "CANCELLED by <uid>" to "CANCELLED+".
        s=$(sacct -j "$1" -X -n -o State%30 2>/dev/null | awk 'NR == 1 {print $1}')
        [ -n "$s" ] && { echo "$s"; return; }
        sleep 10
    done
    echo UNKNOWN
}

is_final() {
    case $1 in
        COMPLETED|FAILED|CANCELLED|TIMEOUT|OUT_OF_MEMORY|NODE_FAIL|BOOT_FAIL|DEADLINE|PREEMPTED) return 0 ;;
        *) return 1 ;;
    esac
}

jid=$(submit "$PREFER_GPU") || exit 1
echo "Submitted job $jid (${PREFER_GPU:-any GPU})."

if [ -n "$PREFER_GPU" ] && [ -n "$FALLBACK_GPU" ]; then
    echo "Waiting up to $PREFER_WAIT s for job $jid to start..."
    waited=0
    while [ "$(state "$jid")" = PENDING ] && [ "$waited" -lt "$PREFER_WAIT" ]; do
        sleep 15; waited=$((waited + 15))
    done

    if [ "$(state "$jid")" = PENDING ]; then
        scancel --state=PENDING "$jid"
        # Resubmit only once Slurm confirms the cancel. If the job started meanwhile (or Slurm doesn't
        # answer), keep it: two jobs for the same audio would write the same output files.
        for _ in 1 2 3 4 5 6; do
            s=$(state "$jid")
            [ "$s" = PENDING ] || break
            sleep 5
        done
        if [ "$s" = CANCELLED ]; then
            jid=$(submit "$FALLBACK_GPU") || exit 1
            echo "No $PREFER_GPU free. Resubmitted as job $jid ($FALLBACK_GPU)."
        fi
    fi
fi

# Gives up only after about 30 min in which neither squeue nor sacct answered.
last=""
unknown=0
while :; do
    cur=$(state "$jid")
    is_final "$cur" && break
    if [ "$cur" = UNKNOWN ]; then
        unknown=$((unknown + 1))
        [ "$unknown" -ge 20 ] && break
    else
        unknown=0
        [ "$cur" != "$last" ] && echo "job $jid: $cur ($(date +%H:%M))" && last=$cur
    fi
    sleep 30
done

final=$cur
echo "job $jid: $final"
log="$DIR/logs/whisper_he_$jid.out"
if [ -f "$log" ]; then tail -n 3 "$log"
else echo "No log written - node $(sacct -j "$jid" -n -X -o NodeList | xargs) is probably broken; add it to the excluded nodes in Cluster settings."; fi
[ "$final" = COMPLETED ]
