import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.cap_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def apb_write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


@cocotb.test()
async def underflow_update_reloads_from_arr(dut):
    await start(dut)
    await apb_write(dut, 0x2C, 10)      # ARR = 10
    await apb_write(dut, 0x00, 0x90)    # ARPE = 1, DIR = 1 (down), edge-aligned, stopped
    await apb_write(dut, 0x0C, 1)       # UG: active auto-reload = 10
    await apb_write(dut, 0x2C, 20)      # ARR = 20 (preload only)
    await apb_write(dut, 0x24, 2)       # CNT = 2
    await apb_write(dut, 0x00, 0x91)    # CEN = 1, PSC = 0: a step every cycle
    dut.PADDR.value = 0x24
    seq = []
    await ReadOnly()
    seq.append(int(dut.PRDATA.value))
    for _ in range(6):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        seq.append(int(dut.PRDATA.value))
    assert 0 in seq, f"counter never reached 0: {seq}"
    i = seq.index(0)
    assert i + 1 < len(seq)
    # RCR = 0 so the underflow is a last wrap and an update event (UDIS = 0):
    # reload value is the ARR register (20), not the old active value (10)
    assert seq[i + 1] == 20, f"after the underflow CNT should be 20, sequence {seq}"
