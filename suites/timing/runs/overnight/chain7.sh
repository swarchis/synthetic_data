#!/bin/bash
# Overnight chain 7: round-3 breaks -> verify -> combine -> emit (caps: 2 medium, 1 hard per design) -> broken
# calibration; then, after chain 6 has finished grading (both rewrite tasks/calibration.json), target and
# grading of the new tasks (tasks the round-3 audit drops meanwhile are skipped) and the GATE 3 report.
cd /Users/swarchisk./Downloads/rtl-env
LAB=uartf_b,spif_b,timerf_b,canf_b,rtcf_b,onewiref_b,timer_c
echo "start $(date +%T)"
echo "== verify round 3 $(date +%T)"; python3 -u suites/timing/make_timing_tasks.py verify --labels $LAB --jobs 6 2>&1 | tail -40
echo "== combine $(date +%T)"; python3 -u suites/timing/make_timing_tasks.py combine --jobs 6 2>&1 | tail -60
echo "== emit $(date +%T)"; python3 -u suites/timing/make_timing_tasks.py emit --caps 2,1 2>&1 | tail -60
echo "== calibrate broken $(date +%T)"; python3 -u suites/timing/calibrate.py broken --jobs 8 2>&1 | grep -c "20 seeds"
echo "== waiting for chain 6 $(date +%T)"
until grep -q "^done " suites/timing/runs/overnight/chain6.log 2>/dev/null; do sleep 30; done
echo "== calibrate target $(date +%T)"; python3 -u suites/timing/calibrate.py target 2>&1 | tail -40
echo "== gradetime $(date +%T)"; python3 -u suites/timing/calibrate.py gradetime --jobs 3 2>&1
echo "== report $(date +%T)"; python3 -u suites/timing/gate3_report.py 2>&1 | head -5
echo "done $(date +%T)"
