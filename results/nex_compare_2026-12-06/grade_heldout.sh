#!/bin/bash
set -e
cd /Users/swarchisk./Downloads/rtl-env
O=results/nex_compare_2026-12-06
mkdir -p $O/graded_heldout
T0=$(date +%s)
docker run --rm --network none --memory 8g --pids-limit 1024 -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/tasks":/work/tasks:ro -v "$(pwd)/tasks_gen":/work/tasks_gen:ro -v "$(pwd)/$O/returned_heldout":/in:ro -v "$(pwd)/$O/sent_heldout":/expected:ro -v "$(pwd)/$O/graded_heldout":/out rtl-env python3 scripts/handoff.py grade --in /in --expected /expected --out /out --label nex --jobs 6
echo "grade seconds: $(( $(date +%s) - T0 ))"
