"""HELPER, not a reader model: table2.py with switchable ALTERNATIVE readings of spec points that
table2's author flagged as ambiguous. TABLE2_ALT = one name from ALT_NAMES; empty = table2 unchanged.
Used only to test whether the check stimulus would catch a reader who chose the other reading.
table2.py itself is loaded as a private copy and is not modified.

  reset_literal     "Registers listed with "no reset" keep following their normal per-clock rule during
                    reset, so they see the other registers' reset values." read literally: in EVERY reset
                    cycle, including the first, the no-reset registers compute from the reset values of the
                    synchronously reset registers (table2, like the RTL, uses the pre-edge values).
  change_async      "the DPLL state reset asynchronously" read as all DPLL registers: change also resets
                    as soon as rst falls.
  gb_async          the FIFO guard flags gb also reset as soon as rst falls.
  no_write_in_reset FIFO data entries are not written while rst = 0.
  div0_prose        "with div0 = 0 it [ps_clr] stays high every cycle": next ps_clr = 1 whenever div0 = 0.
  div1_prose        "With div1 = 0, br_cnt stays 0 and br_clr stays high": next br_cnt = 0 and next
                    br_clr = 1 whenever div1 = 0.
  cnt_unbounded     tx_bit_cnt / rx_bit_cnt "+ 1" without the 4-bit wrap.
  pop_makes_room    rx_we is not dropped when re_i = 1 in the same cycle frees a slot in a full RX FIFO.
"""
import importlib.util
import os
from pathlib import Path

ALT_NAMES = {"reset_literal", "change_async", "gb_async", "no_write_in_reset", "div0_prose",
             "div1_prose", "cnt_unbounded", "pop_makes_room"}
ALT = os.environ.get("TABLE2_ALT", "")
assert ALT == "" or ALT in ALT_NAMES, ALT

_spec = importlib.util.spec_from_file_location("_table2_base", Path(__file__).with_name("table2.py"))
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

# synchronous reset values (the asynchronous ones, wp/rp/dpll_state, are applied by areset())
SYNC_RESET = {"ps": 0, "br_cnt": 0, "cnt": 0, "txf_empty_r": 1, "tx_bit_cnt": 9, "shift_en_r": 0,
              "txd_o": 1, "change": 0, "rx_bit_cnt": 10, "tf_gb": 0, "rf_gb": 0}

_orig_step = base._step
_orig_inc = base._inc
_orig_areset = base.Model.areset


def _step(s, rst, inp):
    if rst is None:
        return _orig_step(s, rst, inp)
    if ALT == "reset_literal" and rst == 0:
        s = dict(s)
        s.update(SYNC_RESET)
    n = _orig_step(s, rst, inp)
    if ALT == "no_write_in_reset" and rst == 0:
        n["tf_mem"], n["rf_mem"] = s["tf_mem"], s["rf_mem"]
    if ALT == "div0_prose" and inp.get("div0") == 0:
        n["ps_clr"] = 1
    if ALT == "div1_prose" and inp.get("div1") == 0:
        n["br_cnt"], n["br_clr"] = 0, 1
    if ALT == "pop_makes_room" and rst == 1:
        rf_full = base._and(base._eq(s["rf_wp"], s["rf_rp"]), s["rf_gb"])
        wants = base._and(s["rx_valid"], base._not(s["rx_valid_r"]))
        re_i = base._in(inp.get("re_i"), 1)
        if wants == 1 and rf_full == 1 and re_i == 1:
            rx_data = base._bits_to_int(s["rxr"][2:10])
            (n["rf_mem"], n["rf_wp"], n["rf_rp"], n["rf_gb"]) = base._fifo(
                s["rf_mem"], s["rf_wp"], s["rf_rp"], s["rf_gb"], 1, 1, rx_data, False)
    return n


def _inc(a, mod):
    if ALT == "cnt_unbounded" and mod == 16:
        return None if a is None else a + 1
    return _orig_inc(a, mod)


def _areset(self):
    _orig_areset(self)
    if ALT in ("change_async", "gb_async"):
        new = []
        for w in self.worlds:
            t = dict(w)
            if ALT == "change_async":
                t["change"] = 0
            else:
                t["tf_gb"] = t["rf_gb"] = 0
            new.append(t)
        self.worlds = base._dedup(new)


base._step = _step
base._inc = _inc
base.Model.areset = _areset
Model = base.Model
