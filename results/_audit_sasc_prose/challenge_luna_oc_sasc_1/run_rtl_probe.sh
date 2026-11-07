#!/bin/bash
# Runs inside the rtl-env container. Mounts expected (all read-only):
#   /chal  = results/_audit_sasc_prose/challenge_luna_oc_sasc_1
#   /task  = tasks/t_02de34460d   (golden.v only is used)
# Host command (from the repo root):
#   docker run --rm --network none -v "$PWD/results/_audit_sasc_prose/challenge_luna_oc_sasc_1":/chal:ro \
#     -v "$PWD/tasks/t_02de34460d":/task:ro rtl-env bash /chal/run_rtl_probe.sh
W=$(mktemp -d)
cp /chal/rtl_probe_test.py "$W/test_dut.py"
cp /task/golden.v "$W/design.v"
cat > "$W/Makefile" <<'EOF'
SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES = $(PWD)/design.v
COCOTB_TOPLEVEL = sasc_sys
COCOTB_TEST_MODULES = test_dut
include $(shell cocotb-config --makefiles)/Makefile.sim
EOF
cd "$W" || exit 1
for d in "1 0" "1 1" "2 1"; do
  set -- $d
  echo "##### golden, div0=$1 div1=$2"
  PROBE_DIV0=$1 PROBE_DIV1=$2 PROBE_HORIZON=5000 COCOTB_RANDOM_SEED=12345 make > "log_$1_$2.txt" 2>&1
  grep -E "PROBE|TESTS=|Error" "log_$1_$2.txt" | sed -e 's/^ *[0-9.]*ns INFO *cocotb[^ ]* *//'
  rm -rf sim_build results.xml
done
