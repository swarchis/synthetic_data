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
async def timeout_beats_unlock(dut):
    """A timeout on the same edge as an UNLOCK key leaves the lock closed."""
    await start(dut)
    await apb_write(dut, 0x000, 0x0C5A)       # UNLOCK
    await apb_write(dut, 0x008, 0x00)         # DIV = 0
    await apb_write(dut, 0x00C, 0x003)        # RLD = 3
    await ClockCycles(dut.PCLK, 10)
    st = await apb_read(dut, 0x018)
    assert (st >> 4) & 3 == 0, f"busy flags still set: STATUS={st:#x}"
    await apb_write(dut, 0x000, 0xB007)       # START

    # Poll COUNT combinationally (no transfer) until it reads 1.
    dut.PADDR.value = 0x01C
    found = False
    for _ in range(100):
        await FallingEdge(dut.PCLK)
        cnt = int(dut.PRDATA.value) & 0xFFF
        if cnt == 1:
            found = True
            break
    assert found, "COUNT never reached 1"
    # Cycle with CNT = 1: setup of a KEY write; next cycle (CNT = 0): access.
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x000, 0x0C5A
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)               # timeout edge + UNLOCK write edge
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    dut.PADDR.value = 0x018
    await ReadOnly()
    st = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x020
    await ReadOnly()
    rs = int(dut.PRDATA.value)
    assert rs & 1 == 1, f"timeout did not happen on that edge: RSTSTAT={rs:#x}"
    assert (st >> 1) & 1 == 0, f"lock open after reset event on UNLOCK edge: STATUS={st:#x}"
    st = await apb_read(dut, 0x018)
    assert (st >> 1) & 1 == 0, f"lock open after reset event on UNLOCK edge: STATUS={st:#x}"
