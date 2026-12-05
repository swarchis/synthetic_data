#!/bin/bash
# hard_ab GATE 1: remake the certifier dry-run estimate and GATE1.md from the files the checks wrote (nothing is sent,
# no check is rerun), and log what made them: the time, each command and its exit status, and the sha256 of the
# scripts and of what they wrote. gate1_rerun.sh (kept as it ran) has no estimate step; this script is how the estimate
# files and GATE1.md were made after it.
#   experiments/hard_ab/gate1_regen.sh
set -u
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO" || exit 1
G1=results/hard_ab/gate1
LOG=$G1/gate1_regen.log
step() {      # step <name> <command...>: run it, log its exit status; stop on a failure
    local name=$1; shift
    "$@"
    local rc=$?
    echo "[$(date '+%F %T %Z')] $name rc=$rc" >> "$LOG"
    [ "$rc" -eq 0 ] || { echo "[$(date '+%F %T %Z')] stopped: $name failed" >> "$LOG"; exit 1; }
}
echo "[$(date '+%F %T %Z')] gate1_regen start" >> "$LOG"
shasum -a 256 experiments/hard_ab/gate1_regen.sh experiments/hard_ab/dryrun_estimate.py \
    experiments/hard_ab/gate1_report.py >> "$LOG" || exit 1
step estimate sh -c "python3 -B experiments/hard_ab/dryrun_estimate.py --json $G1/certify_dryrun_estimate.json \
    > $G1/certify_dryrun_estimate.txt.tmp && mv $G1/certify_dryrun_estimate.txt.tmp $G1/certify_dryrun_estimate.txt"
step GATE1.md sh -c "python3 -B experiments/hard_ab/gate1_report.py > $G1/GATE1.md.tmp 2> $G1/gate1_report.err \
    && mv $G1/GATE1.md.tmp $G1/GATE1.md"
shasum -a 256 $G1/certify_dryrun_estimate.json $G1/certify_dryrun_estimate.txt $G1/GATE1.md >> "$LOG"
if grep -q "stale" $G1/GATE1.md; then
    echo "[$(date '+%F %T %Z')] GATE1.md says the estimate is stale" >> "$LOG"; exit 1
fi
echo "[$(date '+%F %T %Z')] gate1_regen done" >> "$LOG"
