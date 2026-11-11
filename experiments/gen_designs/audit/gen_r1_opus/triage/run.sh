#!/bin/bash
# usage: run.sh <dir relative to repo>   (runs from repo root)
D="$1"
docker run --rm --network none --label gen_designs=audit -e PWD=/w -e COCOTB_RANDOM_SEED=12345 -e RANDOM_SEED=12345 -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD/$D":/w -w /w rtl-env timeout 600 make VERILOG_SOURCES=/w/design.v > "$D/run.log" 2>&1
grep -E "PASS|FAIL" "$D/run.log" | grep -E "test_dut\.|TESTS=" | tail -40
