#!/bin/bash
# usage: run.sh <subdir> [extra make args]  (run from triage dir)
T=/Users/swarchisk./Downloads/rtl-env/experiments/gen_designs/audit/gen_r2_opus/triage
s=$1; shift
cp $T/design.v $T/$s/design.v; cp $T/Makefile $T/$s/Makefile
docker run --rm --network none --label gen_designs=audit -e PWD=/w -e COCOTB_RANDOM_SEED=12345 -e RANDOM_SEED=12345 -e PYTHONDONTWRITEBYTECODE=1 -v "$T/$s":/w -w /w rtl-env timeout 600 make VERILOG_SOURCES=/w/design.v "$@" > $T/$s/log.txt 2>&1
grep -E "PASS|FAIL" $T/$s/log.txt | grep -E "^\s*\*\*|test_dut" | tail -40
