#!/bin/bash
# usage: run.sh <subdir>  (from repo root)
A=experiments/gen_designs/audit/gen_r2_fable/triage
d=$1
docker run --rm --network none --label gen_designs=audit -e PWD=/w -e COCOTB_RANDOM_SEED=12345 -e RANDOM_SEED=12345 -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD/$A/$d":/w -w /w rtl-env timeout 600 make VERILOG_SOURCES=/w/design.v > $A/$d/run.log 2>&1
echo "$d done"; grep -E "TESTS=|FAIL|PASS " $A/$d/run.log | tail -20
