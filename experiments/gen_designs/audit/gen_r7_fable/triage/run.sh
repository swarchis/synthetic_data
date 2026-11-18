#!/bin/bash
# usage: run.sh <name> <test.py> [nlines]  (run from repo root). Runs a suite on golden in docker, no network, grading seed.
set -e
A=experiments/gen_designs/audit/gen_r7_fable/triage
D=$A/runs/$1
mkdir -p $D
cp designs/gen_r7_fable/gen_onewire.v $D/design.v
printf 'SIM ?= icarus\nTOPLEVEL_LANG = verilog\nVERILOG_SOURCES = $(PWD)/design.v\nCOCOTB_TOPLEVEL = gen_onewire\nCOCOTB_TEST_MODULES = test_dut\ninclude $(shell cocotb-config --makefiles)/Makefile.sim\n' > $D/Makefile
cp $2 $D/test_dut.py
rm -rf $D/sim_build $D/results.xml
docker run --rm --network none --label gen_designs=audit -e PWD=/w -e COCOTB_RANDOM_SEED=12345 -e RANDOM_SEED=12345 -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD/$D":/w -w /w rtl-env timeout 900 make VERILOG_SOURCES=/w/design.v > $D/log.txt 2>&1 || true
grep -E "PASS|FAIL|Error|assert" $D/log.txt | grep -v "^\s*$" | head -${3:-30}
