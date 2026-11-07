"""F4 check: golden ac97_top (ref_*) vs a 'reading A' mutant (mut_*: register write target taken from the
accept-cycle address instead of the address present at the write edge), driven like the hidden checker:
inputs change on clk_i falling edges, the real WishboneDriver (hold-until-ACK) from scripts/drivers.py,
and a reset injected at the falling edge inside the ACK cycle of a chosen write, where (exactly as
diff_test.py does) apb.reset() is called and then apb.step() switches the bus to the first init write.

SCEN (env): see SCENARIOS below.  Prints every output mismatch (first few) and a summary.
"""
import json
import os
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

sys.path.insert(0, "/work/scripts")
from drivers import WishboneDriver, make_rng  # noqa: E402

OUTS = ["wb_data_o", "wb_ack_o", "wb_err_o", "int_o", "dma_req_o", "suspended_o", "sync_pad_o",
        "sdata_pad_o", "ac97_reset_pad_o_"]

# name: (target write (adr, data), reset length in cycles or 0 for none, bit clock stop window (start, len) or None)
SCENARIOS = {
    "csr_rst1":   ((0x00, 0x00000001), 1, None),     # CSR bit 0 (cold reset request), 1-cycle reset in ACK cycle
    "crac_rst1":  ((0x10, 0x00051234), 1, None),     # CRAC codec write, 1-cycle reset in ACK cycle
    "crac_rst2":  ((0x10, 0x00051234), 2, None),     # CRAC codec write, 2-cycle reset in ACK cycle
    "csr2_rst1":  ((0x00, 0x00000002), 1, (300, 400)),  # CSR bit 1 (resume request) while suspended
    "csr_norst":  ((0x00, 0x00000001), 0, None),     # control: same write, no reset (address held)
    "crac_norst": ((0x10, 0x00051234), 0, None),     # control
}


def v(sig):
    x = sig.value
    return int(x) if x.is_resolvable else None


@cocotb.test()
async def f4(dut):
    scen = os.environ.get("SCEN", "csr_rst1")
    (tadr, tdat), rst_len, stop = SCENARIOS[scen]
    cfg = json.loads(Path("/work/designs/oc_ac97/diff.json").read_text())["wishbone"]
    drv = WishboneDriver(cfg, make_rng("f4"))
    n = drv.names
    target = {"WE": 1, "ADR": tadr, "DAT": tdat}
    # after the init writes: 420 idle cycles, the target write, then idle (inject happens in its ACK cycle)
    script = [["idle", 420], ["w", tadr, tdat], ["idle", 100000]]
    orig_step = drv._step

    def my_step():
        if drv.pending_init:
            return orig_step()                     # the init writes, exactly as the driver does them
        idle = {n["CYC"]: 0, n["STB"]: 0, n["WE"]: 0, n["ADR"]: 0, n["DAT"]: 0}
        if not script:
            return idle
        e = script[0]
        if e[0] == "idle":
            e[1] -= 1
            if e[1] <= 0:
                script.pop(0)
            return idle
        script.pop(0)
        drv.cur = {"WE": 1, "ADR": e[1], "DAT": e[2]}
        drv.left = 1
        return {n["CYC"]: 1, n["STB"]: 1, **{n[k]: x for k, x in drv.cur.items()}}

    drv._step = my_step

    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    for s in ("rst_i", "wb_data_i", "wb_addr_i", "wb_sel_i", "wb_we_i", "wb_cyc_i", "wb_stb_i",
              "dma_ack_i", "bit_clk_pad_i", "sdata_pad_i"):
        getattr(dut, s).value = 0
    await FallingEdge(dut.clk_i)

    reset_left = 4            # power-up reset, as diff.json "cycles": 4
    started = False
    injected = None
    bclk, bcnt = 0, 0
    mism = []
    stats = {"compared": 0}
    post = 0
    lfsr = 0xACE1
    trace = []
    for cyc in range(4000):
        fb = {"wb_ack_o": v(dut.ref_wb_ack_o)}
        # inject: the target write is active and its ACK is visible at this falling edge -> ACK cycle
        if (rst_len and injected is None and reset_left == 0 and drv.active and drv.cur == target
                and fb["wb_ack_o"] == 1):
            reset_left = rst_len
            injected = cyc
        in_reset = reset_left > 0
        dut.rst_i.value = 0 if in_reset else 1
        if in_reset:
            reset_left -= 1
            drv.reset()
        # bit clock: half period 2 cycles, optional stop window (to get suspended_o = 1)
        cyc_in_window = stop is not None and stop[0] <= cyc < stop[0] + stop[1]
        if not cyc_in_window:
            bcnt += 1
            if bcnt >= 2:
                bcnt, bclk = 0, bclk ^ 1
        dut.bit_clk_pad_i.value = bclk
        lfsr = ((lfsr << 1) | (((lfsr >> 15) ^ (lfsr >> 13) ^ (lfsr >> 12) ^ (lfsr >> 10)) & 1)) & 0xFFFF
        dut.sdata_pad_i.value = lfsr & 1
        out = drv.step(fb)
        for k, x in out.items():
            getattr(dut, k).value = x
        await ReadOnly()
        if injected is not None and cyc - injected < 6:
            trace.append((cyc, int(dut.rst_i.value), out[n["CYC"]], out[n["WE"]], hex(out[n["ADR"]]),
                          v(dut.ref_wb_ack_o), v(dut.g.u12.rf_we), v(dut.g.u12.adr),
                          v(dut.g.u13.ac97_rst_force), v(dut.m.u13.ac97_rst_force),
                          v(dut.g.u15.crac_we_r), v(dut.m.u15.crac_we_r)))
        if started:
            for o in OUTS:
                r, m = v(getattr(dut, f"ref_{o}")), v(getattr(dut, f"mut_{o}"))
                if r is None:
                    continue
                stats["compared"] += 1
                if r != m:
                    mism.append((cyc, o, r, m))
        await RisingEdge(dut.clk_i)
        if in_reset:
            started = True
        await FallingEdge(dut.clk_i)

    dut._log.info(f"SCEN {scen}: reset injected at harness cycle {injected} (falling edge inside the ACK cycle)")
    dut._log.info("trace (cyc, rst_i, CYC, WE, ADR, ack, rf_we, adr, g.rst_force, m.rst_force, g.we_r, m.we_r):")
    for t in trace:
        dut._log.info(f"  {t}")
    by_out = {}
    for c, o, r, m in mism:
        by_out.setdefault(o, []).append(c)
    dut._log.info(f"SCEN {scen}: compared {stats['compared']} values, {len(mism)} mismatches; by output: "
                  + ", ".join(f"{o}: {len(cs)} (first cycle {cs[0]})" for o, cs in by_out.items()))
    for c, o, r, m in mism[:6]:
        dut._log.info(f"  cycle {c}: {o} golden={hex(r)} readingA={m if m is None else hex(m)}")
