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


@cocotb.test()
async def immediate_load_wins_over_update(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, 0x28, 5)        # PSC = 5 (PSCIM = 0: register only)
    await apb_write(dut, 0x50, 0x10)     # XCR: PSCIM = 1
    await apb_write(dut, 0x44, 0x04)     # SMCR: reset mode, TS = 0, TP = 0
    await apb_write(dut, 0x08, 0x1FFF)   # clear flags
    await ClockCycles(dut.PCLK, 5)

    # Pin 0 rises before edge E0: S0 = 1 after E1, F0 = 1 after E2, so the
    # trigger rising edge is in cycle E2..E3. The PSC write's access cycle is
    # the same cycle E2..E3 (CEN = 0, PSCIM = 1: immediate prescaler load).
    await FallingEdge(dut.PCLK)          # F0
    dut.cap_i.value = 1
    await FallingEdge(dut.PCLK)          # F1 (after E0)
    await FallingEdge(dut.PCLK)          # F2 (after E1): setup
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x28, 0
    await FallingEdge(dut.PCLK)          # F3 (after E2): access
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)           # E3
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0

    sr = await apb_read(dut, 0x08)
    assert sr & 0x20, f"expected TIF from the trigger rising edge, SR={sr:#x}"
    assert sr & 0x01, f"expected UIF from the reinitialization, SR={sr:#x}"

    await apb_write(dut, 0x00, 0x01)     # CEN = 1
    await ClockCycles(dut.PCLK, 60)
    cnt = await apb_read(dut, 0x24)
    # active prescaler value must be 0 (immediate load wins): one step per cycle
    assert cnt >= 50, f"CNT={cnt}: prescaler did not take the immediately loaded value 0"
