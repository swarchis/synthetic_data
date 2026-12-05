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


async def apb_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def toggler(dut, n):
    v = 0
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        v ^= 1
        dut.cap_i.value = v


@cocotb.test()
async def overcapture_count_clear(dut):
    await start(dut)
    # channel 0 capture mode, source pin 0, both edges, enabled
    await apb_write(dut, 0x10, 0x1)
    await apb_write(dut, 0x20, 0x5)
    # pin 0 toggles every cycle -> a capture (and overcapture) on every edge
    cocotb.start_soon(toggler(dut, 200))
    await ClockCycles(dut.PCLK, 40)
    ocnt = await apb_read(dut, 0x54)
    assert ocnt & 0xF == 15, f"OCNT0 should be saturated at 15, got {ocnt & 0xF}"
    # clear CC0OF while overcaptures keep happening: each clear edge leaves 1
    await apb_write(dut, 0x08, 1 << 9)
    await apb_write(dut, 0x08, 1 << 9)
    # The second clear edge also has an overcapture, so OCNT0 = 1 after it.
    # Sample right after that edge.
    await apb_write(dut, 0x08, 1 << 9)
    # apb_write returns at the falling edge after the clear edge
    dut.PADDR.value = 0x54
    await ReadOnly()
    v = int(dut.PRDATA.value) & 0xF
    assert v == 1, f"OCNT0 right after a CC0OF clear with an overcapture must be 1, got {v}"
