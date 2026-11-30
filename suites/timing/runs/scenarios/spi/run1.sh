#!/bin/bash
# usage: run1.sh <candidate.v> <golden.v> <config folder> <log name>
# Runs one differential check in the rtl-env image; writes logs/<name>.out (status JSON + elapsed) and logs/<name>.err.
cd /Users/swarchisk./Downloads/rtl-env
S=suites/timing/runs/scenarios/spi
t0=$(date +%s)
docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env python3 scripts/diffcheck.py "$1" "$2" "$3" > "$S/logs/$4.out" 2> "$S/logs/$4.err"
echo "elapsed_s $(( $(date +%s) - t0 ))" >> "$S/logs/$4.out"
