#!/bin/sh
# usage: run.sh <dir-under-audit/gen_r5_fable> [TESTCASE]  -- runs test_dut.py on golden in rtl-env (no network, no env file)
D="$1"; TC="$2"
cd "$(dirname "$0")"
cp ../../../../designs/gen_r5_fable/gen_i2s.v "$D/design.v"
printf 'SIM ?= icarus\nTOPLEVEL_LANG = verilog\nVERILOG_SOURCES = $(PWD)/design.v\nCOCOTB_TOPLEVEL = gen_i2s\nCOCOTB_TEST_MODULES = test_dut\ninclude $(shell cocotb-config --makefiles)/Makefile.sim\n' > "$D/Makefile"
docker run --rm --network none -v "$(pwd)/$D":/w -w /w -e COCOTB_RANDOM_SEED=12345 -e RANDOM_SEED=12345 -e PYTHONDONTWRITEBYTECODE=1 ${TC:+-e COCOTB_TEST_FILTER=$TC} rtl-env sh -c 'rm -rf sim_build results.xml; make PWD=/w 2>&1 | tail -60'
