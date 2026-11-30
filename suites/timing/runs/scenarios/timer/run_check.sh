#!/bin/bash
# usage (from the repo root): run_check.sh <candidate.v> <golden.v> <config folder> <log file>
# Runs one differential check in the rtl-env image; the JSON status line and the first mismatch go to the log.
cand=$1; gold=$2; cfg=$3; log=$4
start=$(date +%s)
{ echo "# $(date '+%F %T') candidate=$cand golden=$gold config=$cfg"
  docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env python3 scripts/diffcheck.py "$cand" "$gold" "$cfg" 2>&1
  echo "# exit=$? wall_s=$(( $(date +%s) - start ))"; } > "$log"
