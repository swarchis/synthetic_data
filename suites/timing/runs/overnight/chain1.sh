#!/bin/bash
# Overnight chain 1: wait-mode qualification, detection parity, fit survey of the other gen designs.
cd /Users/swarchisk./Downloads/rtl-env
L=suites/timing/runs/overnight
echo "start $(date +%T)"
for d in gen_r2_opus gen_r3_opus gen_r4_opus; do
  echo "== qualify $d $(date +%T)"; python3 suites/timing/qualify/qualify_waits.py designs/$d --max-waits 2 --jobs 6 2>&1 | tail -3
done
for d in gen_r2_opus gen_r3_opus gen_r4_opus; do
  echo "== parity $d $(date +%T)"; python3 suites/timing/qualify/detection_parity.py $d --tasks 40 --max-waits 2 --jobs 8 2>&1 | tail -12
done
for d in gen_r1_opus gen_r5_opus gen_r6_opus gen_r7_opus gen_r1_fable gen_r2_fable gen_r3_fable gen_r4_fable gen_r5_fable gen_r6_fable gen_r7_fable; do
  echo "== fit $d $(date +%T)"
  docker run --rm --network none -v "$PWD":/work:ro -v "$PWD/$L":/o rtl-env-eda python3 /work/suites/timing/grader/flow.py \
    --design /work/designs/$d --out /o/fit_$d --seeds 1,2,3,4,5 --mhz 100 --jobs 5 2>&1 | tail -1 | cut -c1-400
  f=$(ls designs/$d/*.v | head -1)
  docker run --rm --network none -v "$PWD":/work:ro -w /work rtl-env python3 scripts/diffcheck.py $f $f designs/$d 2>&1 | grep '^{"status"' | cut -c1-80
done
echo "done $(date +%T)"
