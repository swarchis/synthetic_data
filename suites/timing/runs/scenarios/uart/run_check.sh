#!/bin/bash
# usage: run_check.sh <candidate.v> <golden.v> <config dir> <log file>
# Runs scripts/diffcheck.py in the rtl-env container (no network); writes status JSON + first mismatch + seconds to the log.
cd /Users/swarchisk./Downloads/rtl-env
t0=$(date +%s)
docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env python3 scripts/diffcheck.py "$1" "$2" "$3" > "$4.out" 2> "$4.err"
t1=$(date +%s)
{ echo "candidate: $1"; echo "golden: $2"; echo "config: $3"; echo "status: $(cat "$4.out")"; echo "first_mismatch: $(tail -c 1500 "$4.err")"; echo "seconds: $((t1-t0))"; } > "$4"
rm -f "$4.out" "$4.err"
