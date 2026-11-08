"""Harness self-test: the verified oc_spi spec-check model (scripts/spec_checks/test_oc_spi_spec.py, written from
designs/oc_spi/spec.md) behind the generic model_check interface. Expected: 0 mismatches."""
import importlib.util
import sys
import types
from pathlib import Path

_p = Path("/work/scripts/spec_checks/test_oc_spi_spec.py")
_src = _p.read_text().split("def val(sig):")[0]          # the model classes only (no cocotb test)
_mod = types.ModuleType("spi_ref")
exec(compile(_src.replace("import cocotb", "").replace("from cocotb.clock import Clock", "")
             .replace("from cocotb.triggers import FallingEdge, RisingEdge, Timer", ""), str(_p), "exec"), _mod.__dict__)


class Model:
    def __init__(self):
        self.m = _mod.Model()

    def eval(self, inp):
        if inp["rst_i"] == 0:
            self.m.areset()
        m = self.m
        return {"dat_o": m.dat_o, "ack_o": m.ack, "inta_o": m.inta, "sck_o": m.sck, "mosi_o": m.mosi()}

    def edge(self, inp):
        self.m.edge(inp["rst_i"], inp["cyc_i"], inp["stb_i"], inp["we_i"], inp["adr_i"], inp["dat_i"], inp["miso_i"])
        if inp["rst_i"] == 0:
            self.m.areset()
