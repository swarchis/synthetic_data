#!/bin/bash
cd /Users/swarchisk./Downloads/rtl-env
O=results/nex_compare_2026-12-06
T0=$(date +%s)
for r in $(cat $O/terra_hardab_runs.txt); do
  echo "== $r"
  docker run --rm --network none --memory 8g --pids-limit 1024 -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/tasks":/work/tasks:ro -v "$(pwd)/tasks_gen":/work/tasks_gen:ro -v "$(pwd)/results":/work/results rtl-env python3 scripts/run_testgen.py grade $r 2>&1 | tail -4
done
echo "seconds: $(( $(date +%s)-T0 ))"
