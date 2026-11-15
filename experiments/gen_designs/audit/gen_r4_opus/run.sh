#!/bin/bash
# usage: run.sh <dir relative to audit/gen_r4_opus> [TESTCASE filter]
# Runs the suite in that dir on its design.v inside rtl-env, network off, grading seed.
D=$1; T=$2
cd "$(dirname "$0")"
docker run --rm --network none -v "$(pwd)":/a rtl-env bash -c "cd /a/$D && rm -rf sim_build results.xml && timeout 900 env COCOTB_RANDOM_SEED=12345 RANDOM_SEED=12345 PYTHONDONTWRITEBYTECODE=1 ${T:+COCOTB_TEST_FILTER=$T} make VERILOG_SOURCES=/a/$D/design.v > run.log 2>&1; grep -E 'PASS|FAIL' run.log | grep -E '\*\*|TESTS=' | tail -40"
