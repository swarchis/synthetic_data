#!/bin/bash
# usage: check.sh <candidate.v> <golden.v> <config folder> <log file>   (paths relative to the repo root)
# Runs the differential check in the rtl-env image and writes the JSON status line, the first mismatch and the
# wall time to the log file.
cd "$(dirname "$0")/../../../../.." || exit 2
t0=$(date +%s)
out=$(docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env python3 scripts/diffcheck.py "$1" "$2" "$3" 2>&1)
t1=$(date +%s)
{ echo "candidate: $1"; echo "golden: $2"; echo "config: $3"; echo "wall_seconds: $((t1 - t0))"; echo "$out"; } > "$4"
echo "$4: $(echo "$out" | head -1 | cut -c1-120)"
