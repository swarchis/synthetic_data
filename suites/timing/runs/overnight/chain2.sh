#!/bin/bash
# Overnight chain 2 (after chain 1): wait-mode detection parity at 2x runs.
cd /Users/swarchisk./Downloads/rtl-env
until grep -q '^done ' suites/timing/runs/overnight/chain1.log 2>/dev/null; do sleep 20; done
echo "start $(date +%T)"
for d in gen_r2_opus gen_r3_opus gen_r4_opus; do
  echo "== parity x2 $d $(date +%T)"
  python3 suites/timing/qualify/detection_parity.py $d --tasks 40 --max-waits 2 --runs-factor 2 --jobs 6 2>&1 | tail -8
  cp suites/timing/qualify/${d}_detection.json suites/timing/qualify/${d}_detection_x2.json
done
echo "done $(date +%T)"
