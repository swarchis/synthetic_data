"""Measure the GOLDEN design's serial bit length directly (my own cocotb test, not model-written) for the three
divider settings of oc_sasc#10 receive_different_baud_and_stop_bits: (1,3), (7,5), (3,4). For each: reset,
cts_i=0, push 0x55 (alternating bits) and record txd_o every cycle; print the spacing of txd_o transitions.
Also prints, for div0=1 div1=3, a cycle trace of the baud generator's internal stage counters/flags around one
stage 2 period, to show where a stage 1 pulse is lost (the stage 2 flag is high two cycles and its clear wins).
The suite assumed 4*(div0+2)*div1 = 36, 180, 80.

    docker run --rm --network none -v "$(pwd)":/work:ro \
        -v "$(pwd)/results/_audit_sasc_batch2/0906_oc_sasc_10/empty_env":/work/.env:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/0906_oc_sasc_10/golden_bit_period.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from sim import run_once  # noqa: E402
from testgen import MAKEFILE  # noqa: E402

TEST = r'''
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

@cocotb.test()
async def measure(dut):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    for div0, div1 in [(1, 3), (7, 5), (3, 4)]:
        for p, v in dict(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0, rst=0).items():
            getattr(dut, p).value = v
        for _ in range(12):
            await FallingEdge(dut.clk)
        dut.rst.value = 1
        for _ in range(60):
            await FallingEdge(dut.clk)
        if (div0, div1) == (1, 3):
            rows = []
            for c in range(30):
                b = dut.brg
                rows.append("c%02d ps=%d ps_clr=%d br_cnt=%d br_clr=%d" % (c, int(b.ps.value), int(b.ps_clr.value),
                            int(b.br_cnt.value), int(b.br_clr.value)))
                await FallingEdge(dut.clk)
            for r in rows:
                dut._log.info("TRACE div=1,3 " + r)
        dut.din_i.value = 0x55
        dut.we_i.value = 1
        await FallingEdge(dut.clk)
        dut.we_i.value = 0
        trace = []
        for _ in range(14 * 4 * (div0 + 2) * (div1 + 1)):
            await FallingEdge(dut.clk)
            trace.append(int(dut.txd_o.value))
        edges = [i for i in range(1, len(trace)) if trace[i] != trace[i - 1]]
        gaps = [b - a for a, b in zip(edges, edges[1:])]
        dut._log.info("RESULT div0=%d div1=%d txd_o transition gaps %s (suite assumed %d)",
                      div0, div1, sorted(set(gaps)), 4 * (div0 + 2) * div1)
'''


def main():
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top="sasc_sys"))
    (work / "design.v").write_text((ROOT / "tasks" / "t_02de34460d" / "golden.v").read_text())
    (work / "test_dut.py").write_text(TEST)
    r = run_once(work, [], {"COCOTB_RANDOM_SEED": "1"}, 120,
                 base_env={k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ})
    print("status:", r["status"])
    for line in r["log"].splitlines():
        if "RESULT" in line or "TRACE" in line or "Error" in line:
            print(line.strip()[:400])


if __name__ == "__main__":
    main()
