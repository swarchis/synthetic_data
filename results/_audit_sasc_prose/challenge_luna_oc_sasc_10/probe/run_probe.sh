#!/bin/sh
# Run inside the rtl-env container from /work:
#   sh results/_audit_sasc_prose/challenge_luna_oc_sasc_10/probe/run_probe.sh
set -e
P=results/_audit_sasc_prose/challenge_luna_oc_sasc_10/probe
W=$(mktemp -d)
cp $P/Makefile $P/test_div1_zero.py $W/
cp tasks/t_02de34460d/golden.v $W/design.v
cd $W && make 2>&1 | grep -E "PROBE|PASS|FAIL|Error|error" | sed 's/^ *//'
