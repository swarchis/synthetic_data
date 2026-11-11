#!/bin/bash
# usage: run1.sh <dir relative to repo> <test name>   (one test only)
D="$1"; T="$2"
docker run --rm --network none --label gen_designs=audit -e PWD=/w -e COCOTB_RANDOM_SEED=12345 -e RANDOM_SEED=12345 -e PYTHONDONTWRITEBYTECODE=1 -e COCOTB_TEST_FILTER="$T" -v "$PWD/$D":/w -w /w rtl-env timeout 600 make VERILOG_SOURCES=/w/design.v > "$D/run.log" 2>&1
grep -E "DBG|AssertionError|FAIL|PASS" "$D/run.log" | grep -v "^\s*$" | head -${3:-80}
