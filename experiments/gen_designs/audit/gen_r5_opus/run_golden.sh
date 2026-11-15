#!/bin/bash
# Usage (from repo root): experiments/gen_designs/audit/gen_r5_opus/run_golden.sh <test.py relative to repo root> [TESTCASE,...]
# Runs a cocotb suite on gen_r5_opus golden RTL in rtl-env (network off, no env file), grading Makefile + seed 12345.
set -e
T="$1"; TC="${2:-}"
docker run --rm --network none -v "$(pwd)/designs/gen_r5_opus/gen_i2s.v":/in/design.v:ro -v "$(pwd)/$T":/in/test_dut.py:ro \
  -e TC="$TC" rtl-env bash -c '
mkdir -p /w && cd /w && cp /in/design.v /in/test_dut.py . &&
printf "SIM ?= icarus\nTOPLEVEL_LANG = verilog\nVERILOG_SOURCES = \$(PWD)/design.v\nCOCOTB_TOPLEVEL = gen_i2s\nCOCOTB_TEST_MODULES = test_dut\ninclude \$(shell cocotb-config --makefiles)/Makefile.sim\n" > Makefile &&
export COCOTB_RANDOM_SEED=12345 RANDOM_SEED=12345 PYTHONDONTWRITEBYTECODE=1;
if [ -n "$TC" ]; then export COCOTB_TEST_FILTER="$TC"; export TESTCASE="$TC"; fi
timeout 600 make VERILOG_SOURCES=/w/design.v 2>&1 | grep -v "^\s*$" | tail -n 80'
