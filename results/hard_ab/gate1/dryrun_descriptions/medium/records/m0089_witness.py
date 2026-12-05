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
async def immediate_psc_load_restarts_prescaler(dut):
    await start(dut)
    await apb_write(dut, 0x28, 7)       # PSC = 7
    await apb_write(dut, 0x0C, 1)       # UG: active prescaler = 7, prescaler counter = 0
    await apb_write(dut, 0x00, 1)       # CEN = 1
    await apb_write(dut, 0x00, 0)       # CEN = 0 after a few prescaler counts
    await apb_write(dut, 0x50, 0x10)    # PSCIM = 1
    await apb_write(dut, 0x28, 7)       # immediate load: prescaler counter becomes 0
    await apb_write(dut, 0x24, 0)       # CNT = 0
    await apb_write(dut, 0x00, 1)       # CEN = 1 on edge E
    dut.PADDR.value = 0x24
    await ReadOnly()
    base = int(dut.PRDATA.value)
    assert base == 0
    changed_at = None
    for i in range(1, 30):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if int(dut.PRDATA.value) != base:
            changed_at = i
            break
    # prescaler counter starts at 0 and the first tick is in its 8th enabled cycle
    assert changed_at == 8, f"first count expected 8 edges after enabling, got {changed_at}"
