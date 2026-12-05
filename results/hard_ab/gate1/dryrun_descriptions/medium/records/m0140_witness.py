import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10

CTRL = 0x00
SR = 0x08
CNT = 0x24
ARR = 0x2C
SMCR = 0x44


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


@cocotb.test()
async def reinit_uses_dir_before_edge(dut):
    """Reset-mode reinitialization in the same cycle as a CTRL write that sets DIR = 1:
    DIR before the edge is 0, so CNT becomes 0, not ARR."""
    await start(dut)
    await apb_write(dut, ARR, 100)
    await apb_write(dut, CNT, 50)
    await apb_write(dut, SMCR, 0b000100)  # reset mode, TS = 0, TP = 0
    await ClockCycles(dut.PCLK, 4)
    assert await apb_read(dut, CNT) == 50
    assert (await apb_read(dut, CTRL) >> 4) & 1 == 0

    # f0: raise pin 0. r1: sync1, r2: sync2, r3: filtered level = 1.
    # The cycle r3..r4 has the trigger rising edge (a reinitialization in reset mode).
    await FallingEdge(dut.PCLK)  # f0
    dut.cap_i.value = 1
    await FallingEdge(dut.PCLK)  # f1
    await FallingEdge(dut.PCLK)  # f2: setup phase of CTRL write
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = CTRL, 0x010  # DIR = 1, CMS = 00, CEN = 0
    await FallingEdge(dut.PCLK)  # f3: access phase (cycle r3..r4)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)  # r4
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0

    sr = await apb_read(dut, SR)
    assert (sr >> 5) & 1 == 1, f"no trigger event seen, SR={sr:#x}"
    ctrl = await apb_read(dut, CTRL)
    assert (ctrl >> 4) & 1 == 1, f"DIR should be 1 after the CTRL write, CTRL={ctrl:#x}"
    cnt = await apb_read(dut, CNT)
    assert cnt == 0, f"CNT should be 0 after the reinitialization (DIR was 0 before the edge), got {cnt}"
