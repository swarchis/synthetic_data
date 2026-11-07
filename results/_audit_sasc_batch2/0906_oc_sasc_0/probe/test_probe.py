"""Probe for oc_sasc#0 (run 0906) :: external_receive_fifo_and_framing.

Replays the suite's exact stimulus for that test on the golden RTL (same Bench.tick timing, same
send_external, same sequence), but records instead of asserting. Each cycle it also
  - samples internal RTL signals just before the rising edge (rx_we, rxr[9:2], sio_ce, sio_ce_x4),
  - steps the verified spec cycle model (scripts/spec_checks/test_oc_sasc_spec.py, class Model) in
    lockstep and compares its outputs with the RTL (txd_o, rts_o, full_o, empty_o, dout_o).
Env: PROBE_PERIOD (bit length used by send_external, default 80 as in the suite),
     PROBE_OUT (json file to write).
Run only in the rtl-env container with --network none (contains code copied from the model's suite).
"""
import json
import os
import sys

import cocotb
from cocotb.triggers import Timer

sys.path.insert(0, "/work/scripts/spec_checks")
from test_oc_sasc_spec import Model  # noqa: E402

PERIOD = int(os.environ.get("PROBE_PERIOD", "80"))
OUT = os.environ.get("PROBE_OUT", "/tmp/probe.json")


class Bench:
    """Copied from the suite (same input-drive timing), plus instrumentation."""

    def __init__(self, dut):
        self.dut = dut
        self.div0 = 3
        self.div1 = 3
        self.loop = 0
        self.rxd = 1
        self.cts = 1
        self.din = 0
        self.we = 0
        self.re = 0
        self.rst = 0
        self.cyc = 0
        self.m = Model()
        self.rtl_writes = []     # (cycle, byte) RX FIFO writes seen in the RTL
        self.model_writes = []   # same, from the verified model
        self.x4 = []
        self.bit = []
        self.mism = []

    async def tick(self):
        d = self.dut
        d.clk.value = 0
        d.rst.value = self.rst
        d.div0.value = self.div0
        d.div1.value = self.div1
        d.loop.value = self.loop
        d.rxd_i.value = self.rxd
        d.cts_i.value = self.cts
        d.din_i.value = self.din
        d.we_i.value = self.we
        d.re_i.value = self.re
        inputs = {"div0": self.div0, "div1": self.div1, "loop": self.loop, "rxd_i": self.rxd,
                  "cts_i": self.cts, "din_i": self.din, "we_i": self.we, "re_i": self.re}
        if not self.rst:
            self.m.areset()
        await Timer(5, unit="ns")
        # values in the cycle that the coming edge ends
        if self.cyc > 40:
            for name, want in self.m.outputs().items():
                if want is None:
                    continue
                got = getattr(d, name).value
                got = int(got) if got.is_resolvable else None
                if got != want and len(self.mism) < 20:
                    self.mism.append((self.cyc, name, got, want))
        u = d.u0
        if u.rx_we.value.is_resolvable and int(u.rx_we.value):
            rv = u.rxr.value
            self.rtl_writes.append((self.cyc, (int(rv) >> 2 & 0xFF) if rv.is_resolvable else str(rv)))
        if d.brg.sio_ce_x4.value.is_resolvable and int(d.brg.sio_ce_x4.value):
            self.x4.append(self.cyc)
        if d.brg.sio_ce.value.is_resolvable and int(d.brg.sio_ce.value):
            self.bit.append(self.cyc)
        _, rw = self.m.edge(self.rst, inputs)
        if rw:
            # the model's FIFO now holds the byte at wp-1
            self.model_writes.append((self.cyc, self.m.R.mem[(self.m.R.wp - 1) % 4]))
        d.clk.value = 1
        await Timer(5, unit="ns")
        self.cyc += 1

    async def ticks(self, count):
        for _ in range(count):
            await self.tick()

    async def reset(self):
        self.rst = 0
        self.we = 0
        self.re = 0
        self.rxd = 1
        await self.ticks(12)
        self.rst = 1


async def send_external(b, value, stop=1, period=PERIOD, log=None):
    t0 = b.cyc
    b.rxd = 0
    await b.ticks(period)
    for bit in range(8):
        b.rxd = (value >> bit) & 1
        await b.ticks(period)
    b.rxd = stop
    await b.ticks(period)
    b.rxd = 1
    await b.ticks(240)
    if log is not None:
        log.append(("frame", hex(value), stop, t0, b.cyc))


def val(sig):
    v = sig.value
    return int(v) if v.is_resolvable else None


@cocotb.test()
async def probe(dut):
    b = Bench(dut)
    checks = []
    frames = []

    def chk(line, name, want):
        got = val(getattr(dut, name))
        checks.append({"line": line, "cyc": b.cyc, "sig": name, "got": got, "want": want, "ok": got == want})

    await b.reset()
    await b.ticks(400)
    chk(225, "empty_o", 1)
    chk(226, "rts_o", 0)
    values = (0x00, 0xA5, 0x81, 0x7E)
    for value in values:
        await send_external(b, value, log=frames)
        chk(231, "empty_o", 0)
    await b.ticks(4)
    chk(233, "rts_o", 1)
    await send_external(b, 0x53, log=frames)
    chk(237, "rts_o", 1)

    async def pop(line, value):
        chk(line, "empty_o", 0)
        chk(line, "dout_o", value)
        b.re = 1
        await b.tick()
        b.re = 0

    await pop(239, values[0])
    chk(241, "rts_o", 1)
    await b.tick()
    chk(243, "rts_o", 0)
    await send_external(b, 0xC3, log=frames)
    await b.ticks(4)
    chk(248, "rts_o", 1)
    for value in (values[1], values[2], values[3], 0xC3):
        await pop(250, value)
    await b.tick()
    chk(252, "empty_o", 1)
    chk(253, "rts_o", 0)
    await send_external(b, 0xD2, stop=0, log=frames)
    await pop(257, 0xD2)
    await b.tick()
    chk(259, "empty_o", 1)

    def spacing(ts):
        return sorted({y - x for x, y in zip(ts[2:], ts[3:])})

    res = {"period": PERIOD, "x4_spacing": spacing(b.x4), "bit_spacing": spacing(b.bit),
           "rtl_writes": [(c, hex(v) if isinstance(v, int) else v) for c, v in b.rtl_writes],
           "model_writes": [(c, None if v is None else hex(v)) for c, v in b.model_writes],
           "model_vs_rtl_mismatches": b.mism, "frames": frames, "checks": checks,
           "first_failed_check": next((c for c in checks if not c["ok"]), None)}
    with open(OUT, "w") as f:
        json.dump(res, f, indent=1)
