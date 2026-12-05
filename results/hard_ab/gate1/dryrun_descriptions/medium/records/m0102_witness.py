import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10

CTRL = 0x00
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
async def ctrl_write_wins_over_trigger_start(dut):
    """A CTRL write with CEN = 0 in the same cycle as a trigger event in trigger mode leaves CEN = 0."""
    await start(dut)
    # trigger mode, TS = 0, TP = 0; CKD = 0 and ICF = 0 (reset values)
    await apb_write(dut, SMCR, 0b000110)
    await ClockCycles(dut.PCLK, 4)
    assert int(await apb_read(dut, CTRL)) & 1 == 0

    # f0: raise pin 0. r1: sync1, r2: sync2, r3: filtered level = 1.
    # The cycle r3..r4 has the trigger rising edge.
    await FallingEdge(dut.PCLK)  # f0
    dut.cap_i.value = 1
    await FallingEdge(dut.PCLK)  # f1
    await FallingEdge(dut.PCLK)  # f2: setup phase of CTRL write
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = CTRL, 0x008  # OPM = 1, CEN = 0
    await FallingEdge(dut.PCLK)  # f3: access phase (cycle r3..r4)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)  # r4
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0

    # TIF must show a trigger rising edge happened (sanity, SR bit 5)
    sr = await apb_read(dut, 0x08)
    assert (sr >> 5) & 1 == 1, f"no trigger event seen, SR={sr:#x}"

    ctrl = await apb_read(dut, CTRL)
    assert ctrl & 1 == 0, f"CEN should be 0 (CTRL write wins over trigger start), CTRL={ctrl:#x}"
    assert (ctrl >> 3) & 1 == 1, f"OPM should be 1 from the CTRL write, CTRL={ctrl:#x}"
