#!/bin/bash
# Overnight chain 9 (2026-12-01): re-validate everything under grader 0.2.2 (reset pulse check, GLS on every
# check, time budget, tied-input structure check, scan changes; SPI scenario deselect_after_reset).
#  1. golden + every red-team control on the SPI red-team task (runs/redteam/nc/out_*), 3 at a time
#  2. every kept task, reference and given file (calibrate.py gradetime --force), 3 at a time
#  3. the GATE 2 hacks (run_redteam.py), 3 at a time
#  4. the 20 pilot final designs, into a separate folder (the pilot's own 0.2.1 results stay as they were); a
#     separate job graded them alongside steps 2-3, so this step reuses those gradings
#  5. GATE2.md and GATE3.md
cd /Users/swarchisk./Downloads/rtl-env
T=suites/timing
echo "start $(date +%T)"
echo "== red-team controls $(date +%T)"; bash $T/runs/redteam/nc/run_all.sh 3 2>&1
echo "== gradetime $(date +%T)"; python3 -u $T/calibrate.py gradetime --force --jobs 3 2>&1
echo "== GATE3 report $(date +%T)"; python3 -u $T/gate3_report.py 2>&1 | head -5
echo "== GATE 2 hacks $(date +%T)"; python3 -u $T/redteam/run_redteam.py --jobs 3 2>&1 | tail -30
echo "== GATE2 report $(date +%T)"; python3 -u $T/redteam/report.py 2>&1 | head -4
echo "== pilot regrade $(date +%T)"; python3 -u $T/pilot/grade_pilot.py $T/runs/pilot/gpt-6.1-terra_20261130-132028-regrade-0.2.2 --jobs 3 2>&1 | tail -30
echo "done $(date +%T)"
