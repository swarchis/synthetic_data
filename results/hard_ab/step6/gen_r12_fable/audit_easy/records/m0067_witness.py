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
    dut.freeze_i.value = 0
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
async def hold_reloaded_on_second_event(dut):
    await start(dut)
    await apb_write(dut, 0x000, 0x0C5A)  # UNLOCK
    await apb_write(dut, 0x008, 0x00)    # DIV = 0: every cycle is a tick cycle
    await apb_write(dut, 0x004, 0x6)     # RSTEN | STRICT
    await apb_write(dut, 0x000, 0xB007)  # START
    await ClockCycles(dut.PCLK, 10)
    await FallingEdge(dut.PCLK)
    # two invalid keys with strict mode active: reset events on edges E1 and E2 = E1 + 2
    dut.PADDR.value = 0x000
    dut.PWDATA.value = 0x1111
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 1, 1
    await FallingEdge(dut.PCLK)  # after E1: hold counter 4
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    await FallingEdge(dut.PCLK)  # after E1+1 (tick): hold counter 3
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 1, 1
    await FallingEdge(dut.PCLK)  # after E2: hold counter reloaded to 4
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    dut.PADDR.value = 0x020
    # HOLD = 1 in the 4 cycles after E2 (counter 4, 3, 2, 1), then 0
    for i in range(4):
        await ReadOnly()
        v = int(dut.PRDATA.value)
        assert (v >> 4) & 1 == 1, f"REQ not set {v:#x}"
        assert (v >> 5) & 1 == 1, f"HOLD dropped {i} cycles after the second event: RSTSTAT={v:#x}"
        await FallingEdge(dut.PCLK)
    await ReadOnly()
    v = int(dut.PRDATA.value)
    assert (v >> 5) & 1 == 0, f"HOLD should be 0 four ticks after the event: {v:#x}"
