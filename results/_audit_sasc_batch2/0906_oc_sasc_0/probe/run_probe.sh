#!/bin/sh
# Run the probe on golden in a scratch dir inside the container.
#   cd /Users/swarchisk./Downloads/rtl-env && docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env \
#       sh results/_audit_sasc_batch2/0906_oc_sasc_0/probe/run_probe.sh <period> <out.json>
set -e
P=${1:-80}
OUTF=${2:-/work/results/_audit_sasc_batch2/0906_oc_sasc_0/probe/probe_$P.json}
W=$(mktemp -d)
cp /work/results/_audit_sasc_batch2/0906_oc_sasc_0/probe/test_probe.py "$W/"
cp /work/tasks/t_02de34460d/golden.v "$W/design.v"
cat > "$W/Makefile" <<'MK'
SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES = $(PWD)/design.v
COCOTB_TOPLEVEL = sasc_sys
COCOTB_TEST_MODULES = test_probe
include $(shell cocotb-config --makefiles)/Makefile.sim
MK
cd "$W"
PROBE_PERIOD=$P PROBE_OUT=$OUTF make > "$W/log.txt" 2>&1 || true
grep -E "PASS|FAIL|Error|error" "$W/log.txt" | head -20
