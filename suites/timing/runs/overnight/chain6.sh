#!/bin/bash
# Overnight chain 6: after the round-2 audit drops and tonight's fixes (grader 0.2.1, validated gradings):
# recalibrate tm_timerf_easy_81034e70 on its stripped file, rebuild the calibration index, grade every task
# without a valid grading, GATE 3 report. Progress lines go straight to the log (no tail buffering).
cd /Users/swarchisk./Downloads/rtl-env
echo "start $(date +%T)"
echo "== calibrate broken $(date +%T)"; python3 -u suites/timing/calibrate.py broken --jobs 8 2>&1 | grep -v "^task:\|^break:" ; python3 -c "print('broken states done')"
echo "== calibrate target $(date +%T)"; python3 -u suites/timing/calibrate.py target 2>&1 | tail -8
echo "== gradetime $(date +%T)"; python3 -u suites/timing/calibrate.py gradetime --jobs 3 2>&1
echo "== report $(date +%T)"; python3 -u suites/timing/gate3_report.py 2>&1 | head -5
echo "done $(date +%T)"
