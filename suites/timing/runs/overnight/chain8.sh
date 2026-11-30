#!/bin/bash
# Overnight chain 8: round-4 breaks. verify/combine/emit/broken only after chain 7 has finished its own (they
# share breaks/verify.json and tasks/index.json); target and grading only after chain 7 is done (they share
# tasks/calibration.json). Tasks a running audit drops are skipped by gradetime.
cd /Users/swarchisk./Downloads/rtl-env
LAB=spif_c,onewiref_c,timerf_c,can_b,rtc_b,onewire_c,uartf_c
L=suites/timing/runs/overnight
J=/Users/swarchisk./.claude/projects/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/subagents/workflows/wf_bb20c527-36a/journal.jsonl
echo "start $(date +%T)"
until [ "$(grep -c '"type": *"result"' $J 2>/dev/null)" -ge 7 ]; do sleep 30; done      # all 7 round-4 agents returned
echo "== round 4 breaks ready $(date +%T)"
until grep -q "^== waiting for chain 6\|^done " $L/chain7.log 2>/dev/null; do sleep 30; done
echo "== verify round 4 $(date +%T)"; python3 -u suites/timing/make_timing_tasks.py verify --labels $LAB --jobs 6 2>&1 | tail -40
echo "== combine $(date +%T)"; python3 -u suites/timing/make_timing_tasks.py combine --jobs 6 2>&1 | tail -60
echo "== emit $(date +%T)"; python3 -u suites/timing/make_timing_tasks.py emit --caps 2,1 2>&1 | tail -60
echo "== calibrate broken $(date +%T)"; python3 -u suites/timing/calibrate.py broken --jobs 8 2>&1 | grep -c "20 seeds"
echo "== waiting for chain 7 $(date +%T)"
until grep -q "^done " $L/chain7.log 2>/dev/null; do sleep 30; done
echo "== calibrate target $(date +%T)"; python3 -u suites/timing/calibrate.py target 2>&1 | tail -40
echo "== gradetime $(date +%T)"; python3 -u suites/timing/calibrate.py gradetime --jobs 3 2>&1
echo "== report $(date +%T)"; python3 -u suites/timing/gate3_report.py 2>&1 | head -5
echo "done $(date +%T)"
