"""Directed: BIT read slot (DATA[0]=1), standard, DIV_STD=0 (tick = 1 cycle), FILT=0. Edge A = CMD access edge,
tick 0 = edge A+1, sample tick 15 = edge A+16. A one-cycle low pulse on ow_i is driven after the falling edge in
the cycle that begins with edge A+16-off (so the bus is 0 at exactly one edge, A+17-off). Log, per edge, ow_i,
the synchronizer, the filtered level, and SBR after the command. Spec 199, 224-247, 279-288, 345."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly

async def wr(dut, a, v):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1; dut.PENABLE.value = 0; dut.PWRITE.value = 1; dut.PADDR.value = a; dut.PWDATA.value = v
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1

async def end_xfer(dut):
    await RisingEdge(dut.PCLK)          # access edge
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0; dut.PADDR.value = 0x10

@cocotb.test()
async def sample_pulse_offset(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PRESETn.value = 0; dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    dut.PADDR.value = 0x10; dut.PWDATA.value = 0; dut.ow_i.value = 1
    for _ in range(3):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await wr(dut, 0x08, 0x0100); await end_xfer(dut)      # DIV_STD = 0, DIV_OD = 1
    await wr(dut, 0x0C, 0x4000); await end_xfer(dut)      # FILT = 0
    res = {}
    for off in range(1, 9):
        for _ in range(10):
            await FallingEdge(dut.PCLK)
        await wr(dut, 0x00, 0x0102)                        # BIT, DATA[0] = 1 -> read slot
        await RisingEdge(dut.PCLK)                         # access edge = edge 0 (A)
        e = 0
        sbr = None
        while True:
            await FallingEdge(dut.PCLK)                   # in the cycle that begins with edge e
            if e == 0:
                dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0; dut.PADDR.value = 0x10
            dut.ow_i.value = 0 if e == 16 - off else 1
            await RisingEdge(dut.PCLK)
            e += 1
            await ReadOnly()
            if 8 <= e <= 18:
                dut._log.info("off=%d edge A+%2d ow_i=%d bus=%d sync1=%d sync2=%d line=%d SBR=%d oe=%d o=%d",
                              off, e, int(dut.ow_i.value), int(dut.u_inpath.bus.value), int(dut.u_inpath.sync1.value),
                              int(dut.u_inpath.sync2.value), int(dut.u_inpath.line.value),
                              (int(dut.PRDATA.value) >> 3) & 1, int(dut.ow_oe.value), int(dut.ow_o.value))
            if not (int(dut.PRDATA.value) & 1):
                sbr = (int(dut.PRDATA.value) >> 3) & 1
                break
        res[off] = sbr
        dut._log.info("RESULT off=%d SBR=%d end edge A+%d", off, sbr, e)
    dut._log.info("ALL %s", res)
