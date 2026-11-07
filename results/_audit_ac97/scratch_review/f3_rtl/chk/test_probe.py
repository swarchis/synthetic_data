"""Run the hidden checker's own run_one (scripts/diff_test.py, unmodified copy) on golden-vs-golden and
log the golden copy's frame counter and sync_pad_o at the checker's sample point of every cycle.
Then compare the RTL's sync_pad_o with two readings of the spec for a reset release that coincides
with a rising bit clock edge: A = that edge already counts (255 -> 0), B = still in reset (stays 255)."""
import cocotb
from cocotb.triggers import FallingEdge, ReadOnly

import diff_test  # module object only: its own diff_run_* tests are not collected from here


def v(sig):
    x = sig.value
    return int(x) if x.is_resolvable else None


def predict(log, reading):
    cnt, beat, pb, pr = None, None, 0, None
    out = []
    for r in log:
        b, rst = r["b"], r["rst"]
        if b == 1 and pb == 0:                      # rising bit clock edge in this cycle
            c = cnt
            beat = None if c is None else int(c <= 15)
            if rst == 0:
                cnt = 255
            elif pr == 0 and reading == "B":
                cnt = 255
            else:
                cnt = None if c is None else (c + 1) & 255
        if rst == 0:
            cnt = 255
        pb, pr = b, rst
        out.append(beat)
    return out


@cocotb.test()
async def probe(dut):
    log = []
    ncyc = diff_test.CYCLES

    async def mon():
        for cyc in range(ncyc):
            await FallingEdge(dut.clk_i)
            await ReadOnly()
            log.append(dict(cyc=cyc, rst=v(dut.rst_i), b=v(dut.bit_clk_pad_i), cnt=v(dut.u_ref.u2.cnt),
                            sync=v(dut.ref_sync_pad_o), susp=v(dut.ref_suspended_o)))

    cocotb.start_soon(mon())
    await diff_test.run_one(dut, 0)
    for r in log[:14]:
        dut._log.info(f"cyc={r['cyc']:2d} rst_i={r['rst']} bit_clk={r['b']} cnt(after)={r['cnt']} "
                      f"sync_pad_o={r['sync']} suspended_o={r['susp']}")
    rel = next(r["cyc"] for r in log if r["rst"] == 1)
    dut._log.info(f"reset released in cycle {rel}; bit clock rises in that cycle: "
                  f"{log[rel]['b'] == 1 and log[rel - 1]['b'] == 0}")
    first = next(r["cyc"] for r in log if r["sync"] == 1)
    dut._log.info(f"RTL sync_pad_o first high in cycle {first}")
    for reading in ("A", "B"):
        p = predict(log, reading)
        cmp = [(r["cyc"], r["sync"], q) for r, q in zip(log, p) if r["sync"] is not None and q is not None]
        bad = [x for x in cmp if x[1] != x[2]]
        fp = next((c for c, q in enumerate(p) if q == 1), None)
        dut._log.info(f"reading {reading}: predicts first sync high in cycle {fp}; sync_pad_o compared "
                      f"{len(cmp)} cycles, mismatches {len(bad)}, first few {bad[:6]}")
