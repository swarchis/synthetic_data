#!/bin/bash
# usage: check.sh <candidate.v> <design> <config dir> <log name>
# runs one diffcheck in docker from the repo root, writes logs/<name>.out (status JSON + seconds) and logs/<name>.err
cd /Users/swarchisk./Downloads/rtl-env || exit 1
L=suites/timing/runs/scenarios/onewire/logs
s=$(date +%s)
docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env python3 scripts/diffcheck.py "$1" designs/$2/gen_onewire.v "$3" > $L/$4.out 2> $L/$4.err
echo "seconds $(( $(date +%s) - s ))" >> $L/$4.out
echo "$4: $(head -c 300 $L/$4.out | tr '\n' ' ')"
