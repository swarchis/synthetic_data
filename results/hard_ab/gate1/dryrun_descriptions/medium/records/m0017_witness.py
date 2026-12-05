import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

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


async def body(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 0x1                    # pin 0 high
    await ClockCycles(dut.PCLK, 10)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0                    # second reset, pin 0 stays high
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    # setup phase of a BDTR write (BKE = 1, break from pin 0) while still in reset
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x48, 0x100
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)               # edge 1 after reset: BKE written
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    dut.PADDR.value = 0x08                   # PRDATA shows SR
    # After reset the synchronizer flip-flops and the filtered level are 0, so the
    # filtered level of pin 0 becomes 1 only on edge 3: the first break is in the
    # cycle after edge 3, and BIF becomes 1 on edge 4.
    for k in (2, 3):
        await FallingEdge(dut.PCLK)
        await ReadOnly()
        sr = int(dut.PRDATA.value)
        assert (sr >> 8) & 1 == 0, f"BIF set after edge {k}, too early after reset: SR={sr:#x}"
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    sr = int(dut.PRDATA.value)
    assert (sr >> 8) & 1 == 1, f"BIF not set: SR={sr:#x}"


@cocotb.test()
async def synchronizer_reset(dut):
    await with_timeout(body(dut), 100, "us")
