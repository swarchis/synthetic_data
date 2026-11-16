# Directed tests for the Nov 15 rules. Run inside the rtl-env container:
#   make -C tests            (or with VERILOG_SOURCES=<path to gen_spiflash.v> from a copy)
SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES ?= $(PWD)/../gen_spiflash.v
COCOTB_TOPLEVEL = gen_spiflash
COCOTB_TEST_MODULES = test_new_rules
include $(shell cocotb-config --makefiles)/Makefile.sim
