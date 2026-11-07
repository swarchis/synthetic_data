"""Build debug_in.py: the model suite plus a probe in input_fifo_serial_samples (audit only)."""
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


async def probe_in(dut):
    hs = dut.u14.u6
    f = dut.u9
    dut._log.info(f"START t={get_sim_time('ns')} in_slt0={sv(dut.u1.slt0)} in_slt3={sv(dut.u1.slt3)} in_slt4={sv(dut.u1.slt4)} in_slt6={sv(dut.u1.slt6)} en_l={hs.en_out_l.value} fe_r={hs.full_empty_r.value} in_valid_s={dut.in_valid_s.value} cnt={sv(dut.u2.cnt)}")
    prev_en = None
    while True:
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        en = str(dut.u13.ic0_cfg.value) if False else str(dut.ic0_cfg.value)
        if en != prev_en:
            dut._log.info(f"ICC i3 cfg -> {en} t={get_sim_time('ns')} in_valid_s={dut.in_valid_s.value} rst_i={dut.rst_i.value} cnt={sv(dut.u2.cnt)} in_slt0={sv(dut.u1.slt0)}")
            prev_en = en
        for name, ff, slot in (("i3", dut.u9, dut.u1.slt3), ("i4", dut.u10, dut.u1.slt4), ("i6", dut.u11, dut.u1.slt6)):
            if str(ff.we.value) == "1":
                dut._log.info(f"{name} WRITE t={get_sim_time('ns')} cnt={sv(dut.u2.cnt)} wp={sv(ff.wp)} din={sv(slot)} in_slt0={sv(dut.u1.slt0)} in_valid_s={dut.in_valid_s.value}")
'''
code = code.replace("\n\n@cocotb.test()\nasync def registers_and_bus", probe + "\n\n@cocotb.test()\nasync def registers_and_bus", 1)
old = '''    # i3: 16-bit packed; i4: 18-bit; i6: 20-bit.
    await wb_write(dut, 12, 0x00090501)'''
new = '''    cocotb.start_soon(probe_in(dut))
    # i3: 16-bit packed; i4: 18-bit; i6: 20-bit.
    await wb_write(dut, 12, 0x00090501)'''
assert code.count(old) == 1
code = code.replace(old, new)
old2 = '''    await wait_frames(link, 3)
    assert await wb_read(dut, 0x38) == 0xabcdabcd'''
new2 = '''    await wait_frames(link, 3)
    dut._log.info(f"MEM i3 w0={sv(dut.u9.mem[0])} w1={sv(dut.u9.mem[1])} i4 w0={sv(dut.u10.mem[0])} w1={sv(dut.u10.mem[1])} i6 w0={sv(dut.u11.mem[0])} w1={sv(dut.u11.mem[1])}")
    assert await wb_read(dut, 0x38) == 0xabcdabcd'''
assert code.count(old2) == 1
code = code.replace(old2, new2)
(here / "debug_in.py").write_text(code)
