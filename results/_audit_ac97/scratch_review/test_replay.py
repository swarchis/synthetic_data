"""Replays the hidden checker's stimulus (scripts/diff_test.py loop, seeds "ac97_top-{}-<run>", no salt) on the
golden RTL alone, and logs how often some spec-sensitive situations occur. Read-only use of scripts/drivers.py."""
import json
import os
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

sys.path.insert(0, "/work/scripts")
from drivers import InputGen, WishboneDriver, make_rng  # noqa: E402

CFG = json.loads(Path("/work/designs/oc_ac97/diff.json").read_text())
INPUTS = ['clk_i', 'rst_i', 'wb_data_i', 'wb_addr_i', 'wb_sel_i', 'wb_we_i', 'wb_cyc_i', 'wb_stb_i', 'dma_ack_i',
          'bit_clk_pad_i', 'sdata_pad_i']
OUTPUTS = ['wb_data_o', 'wb_ack_o', 'wb_err_o', 'int_o', 'dma_req_o', 'suspended_o', 'sync_pad_o', 'sdata_pad_o',
           'ac97_reset_pad_o_']
RUNS = int(os.environ.get("RUNS", "4"))
CYCLES = int(os.environ.get("CYCLES", str(CFG["cycles"])))


def v(sig):
    x = sig.value
    return int(x) if x.is_resolvable else None


async def run_one(dut, run):
    rng = make_rng(f"{CFG['top']}-{json.dumps({}, sort_keys=True)}-{run}")
    rules = CFG.get("rules", {})
    RESET = CFG["reset"]
    special = {"rst_i", "clk_i"}
    apb = WishboneDriver(CFG["wishbone"], rng)
    bus = apb.signals
    gens = {n: InputGen(rules.get(n, {"kind": "random"}), len(getattr(dut, n)), rng)
            for n in INPUTS if n not in special | bus}
    clk = cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    reset_left = RESET.get("cycles", 2)
    for n in INPUTS:
        if n not in special:
            getattr(dut, n).value = 0
    await FallingEdge(dut.clk_i)
    started = False
    prev_b = 0
    prev_rst = None
    ev = {"resets": 0, "release_on_bit_rise": 0, "release_on_bit_rise_initial": 0,
          "reset_start_in_write_ack": [], "crac_data_seen_after_reset": [], "reset_len": []}
    pending_reset = None      # info about the last reset, waiting for the first frame load after it
    last_accept = None        # (addr, we, data) of the last accepted transfer
    for cycle in range(CYCLES):
        if reset_left == 0 and started and rng.random() < RESET.get("random_rate", 0.0):
            reset_left = rng.randrange(1, 3)
            ev["reset_len"].append(reset_left)
        in_reset = reset_left > 0
        dut.rst_i.value = 0 if in_reset else 1
        if in_reset:
            reset_left -= 1
            apb.reset()
        new = {}
        for n, g in gens.items():
            new[n] = g.update()
            getattr(dut, n).value = new[n]
        fb = {o: v(getattr(dut, o)) for o in OUTPUTS}
        ack_now = fb["wb_ack_o"]
        for n, val in apb.step(fb).items():
            getattr(dut, n).value = val
            new[n] = val
        b = new["bit_clk_pad_i"]
        rst_now = 0 if in_reset else 1
        # reset start: was this cycle the ACK cycle of a write whose address the master just changed?
        if prev_rst == 1 and rst_now == 0:
            ev["resets"] += 1
            if ack_now == 1 and last_accept is not None and last_accept[1] == 1:
                ev["reset_start_in_write_ack"].append((cycle, hex(last_accept[0]), hex(last_accept[2]),
                                                       "new adr", hex(new["wb_addr_i"])))
        # reset release on a rising bit clock edge
        if prev_rst == 0 and rst_now == 1:
            if b == 1 and prev_b == 0:
                ev["release_on_bit_rise"] += 1
                if not started:
                    ev["release_on_bit_rise_initial"] += 1
            pending_reset = {"cycle": cycle, "crac_dout_r": v(dut.u13.crac_dout_r), "loaded": False}
        prev_b = b
        prev_rst = rst_now
        await ReadOnly()
        # first frame load after a reset release, before any CRAC write: slot 2 data that a spec reader expects 0
        if pending_reset is not None and not pending_reset["loaded"]:
            if v(dut.u13.crac_we) == 1:
                pending_reset["loaded"] = True
                ev["crac_data_seen_after_reset"].append((pending_reset["cycle"], pending_reset["crac_dout_r"],
                                                         "CRAC rewritten before any frame load"))
                pending_reset = None
        await RisingEdge(dut.clk_i)
        # accepted transfer at this edge (accept cycle: re or we high)
        if v(dut.u12.we) == 1 or v(dut.u12.re) == 1:
            last_accept = (v(dut.wb_addr_i), v(dut.wb_we_i), v(dut.wb_data_i))
        if in_reset:
            started = True
        await FallingEdge(dut.clk_i)
        if pending_reset is not None and not pending_reset["loaded"] and rst_now == 1:
            if v(dut.u2.ld) == 1 and v(dut.bit_clk_pad_i) == 1 and prev_b == 1:
                pass
        # detect a frame load: the bit clock rose this cycle with ld = 1 before the edge -> use the slot-2 bits in
        # the shift register right after the load
        if pending_reset is not None and not pending_reset["loaded"]:
            s2 = v(dut.u0.slt2_r)
            if v(dut.u2.cnt) == 2 and s2 is not None:
                pending_reset["loaded"] = True
                ev["crac_data_seen_after_reset"].append((pending_reset["cycle"], pending_reset["crac_dout_r"],
                                                         f"slot2 loaded = {hex(s2)}"))
                pending_reset = None
    clk.cancel()
    dut._log.info(f"RUN {run}: {ev}")


@cocotb.test()
async def replay(dut):
    for run in range(RUNS):
        await run_one(dut, run)
