"""Build debug_out.py: the model suite plus a probe in output_fifo_serial_samples (audit only)."""
from pathlib import Path
here = Path(__file__).resolve().parent
code = (here.parent / "suite.py").read_text()
probe = '''

from cocotb.triggers import ReadOnly
from cocotb.utils import get_sim_time


def sv(h):
    s = str(h.value)
    try:
        return hex(int(s, 2))
    except ValueError:
        return s


async def probe_out(dut):
    p = dut.u14.u0
    f = dut.u3
    while True:
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        if str(f.re.value) == "1":
            dut._log.info(f"o3 READ t={get_sim_time('ns')} cnt={int(dut.u2.cnt.value)} rp={sv(f.rp)} wp={sv(f.wp)} empty={f.empty.value}")


async def probe_ld(dut):
    p = dut.u14.u0
    f = dut.u3
    while True:
        await RisingEdge(dut.bit_clk_pad_i)
        await ReadOnly()
        if int(dut.u2.cnt.value) == 2:
            dut._log.info(f"LOADED t={get_sim_time('ns')} slt0_r={sv(dut.u0.slt0_r)} slt3_r={sv(dut.u0.slt3_r)} o3_dout={sv(f.dout)} en_l={p.en_out_l.value} fe_r={p.full_empty_r.value} valid_s={dut.valid_s.value} empty={f.empty.value} rp={sv(f.rp)} wp={sv(f.wp)}")
'''
code = code.replace("\n\n@cocotb.test()\nasync def registers_and_bus", probe + "\n\n@cocotb.test()\nasync def registers_and_bus", 1)
old = '''    link = await start(dut, slot0=0x8000)
    # Initialize the otherwise unreset slot-2 data register.'''
new = '''    link = await start(dut, slot0=0x8000)
    cocotb.start_soon(probe_out(dut))
    cocotb.start_soon(probe_ld(dut))
    # Initialize the otherwise unreset slot-2 data register.'''
assert code.count(old) == 1
code = code.replace(old, new)
old2 = '''            observed.append(field(frame, 56, 20))
    assert observed == list(samples)'''
new2 = '''            observed.append(field(frame, 56, 20))
    for i, frame in enumerate(link.frames):
        dut._log.info(f"FRAME {i} tag={''.join(frame[0:16])} slot3={''.join(frame[56:76])}")
    assert observed == list(samples)'''
assert code.count(old2) == 1
code = code.replace(old2, new2)
(here / "debug_out.py").write_text(code)
