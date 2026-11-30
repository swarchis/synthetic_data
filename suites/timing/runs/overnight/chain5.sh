#!/bin/bash
# Overnight chain 5 (replaces chain 3's grading and chain 4): new secret hidden seeds for the round-1 tasks, then
# round-2 breaks -> verify -> combine -> emit (adds) -> calibrate new -> grade every task -> GATE3.md.
cd /Users/swarchisk./Downloads/rtl-env
echo "start $(date +%T)"
echo "== reseed $(date +%T)"; python3 suites/timing/calibrate.py reseed --jobs 2 2>&1 | tail -40
echo "== verify round 2 $(date +%T)"
python3 suites/timing/make_timing_tasks.py verify --labels uartf_a,spif_a,timerf_a,canf_a,rtcf_a,onewiref_a,spi_b,uart_c --jobs 6 2>&1 | tail -40
echo "== combine $(date +%T)"; python3 suites/timing/make_timing_tasks.py combine --jobs 6 2>&1 | tail -40
echo "== emit $(date +%T)"; python3 suites/timing/make_timing_tasks.py emit 2>&1 | tail -70
echo "== calibrate broken $(date +%T)"; python3 suites/timing/calibrate.py broken --jobs 8 2>&1 | tail -120
echo "== calibrate target $(date +%T)"; python3 suites/timing/calibrate.py target 2>&1 | tail -80
echo "== gradetime $(date +%T)"; python3 suites/timing/calibrate.py gradetime --jobs 3 2>&1 | tail -80
echo "== report $(date +%T)"; python3 suites/timing/gate3_report.py 2>&1 | tail -5
echo "done $(date +%T)"
