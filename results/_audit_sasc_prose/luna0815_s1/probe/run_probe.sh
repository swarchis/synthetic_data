#!/bin/bash
# Run inside the rtl-env container (repo mounted read-only at /work). Each probe test runs alone on golden.
W=$(mktemp -d)
cp /work/results/_audit_sasc_prose/luna0815_s1/probe/test_probe.py "$W/test_dut.py"
cp /work/tasks/t_02de34460d/golden.v "$W/design.v"
cat > "$W/Makefile" <<'EOF'
SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES = $(PWD)/design.v
COCOTB_TOPLEVEL = sasc_sys
COCOTB_TEST_MODULES = test_dut
include $(shell cocotb-config --makefiles)/Makefile.sim
EOF
cd "$W" || exit 1
for t in probe_a probe_b probe_c probe_d; do
  echo "##### $t"
  COCOTB_RANDOM_SEED=12345 COCOTB_TEST_FILTER="'(^|\.)($t)\Z'" make > "log_$t.txt" 2>&1
  grep -E "PROBE|PASS=|FAIL=|AssertionError|test_dut\.py\", line" "log_$t.txt"
done
