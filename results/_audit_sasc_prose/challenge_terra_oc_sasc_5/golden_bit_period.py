"""Measure the serial bit length of the GOLDEN design directly (my own cocotb test, not model-written):
div0=3, div1=2, cts_i=0, loop=0; push 0x55 (alternating bits) and record txd_o every cycle.
Prints the spacing between txd_o transitions inside the frame (the prose gives 40 under the natural
parse of the stage 2 sentence; the suite assumed 60).

    docker run --rm --network none -v "$(pwd)":/work:ro -v <empty file>:/work/.env:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/challenge_terra_oc_sasc_5/golden_bit_period.py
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
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly

@cocotb.test()
async def measure(dut):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    for p, v in dict(div0=3, div1=2, loop=0, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0, rst=0).items():
        getattr(dut, p).value = v
    for _ in range(10):
        await FallingEdge(dut.clk)
    dut.rst.value = 1
    for _ in range(50):
        await FallingEdge(dut.clk)
    dut.din_i.value = 0x55
    dut.we_i.value = 1
    await FallingEdge(dut.clk)
    dut.we_i.value = 0
    trace = []
    for _ in range(800):
        await FallingEdge(dut.clk)
        trace.append(int(dut.txd_o.value))
    edges = [i for i in range(1, len(trace)) if trace[i] != trace[i - 1]]
    gaps = [b - a for a, b in zip(edges, edges[1:])]
    dut._log.info("RESULT txd_o transitions at %s gaps %s", edges, gaps)
    assert gaps and set(gaps) == {40}, gaps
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
        if "RESULT" in line or "Error" in line:
            print(line.strip()[:400])


if __name__ == "__main__":
    main()
