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


@cocotb.test()
async def prescaler_period(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 2)
    # Defaults: PR = 0xFF (tick every 256 counting cycles), RLR = 0xFFF
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x000, 0xC3C3
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)  # START write edge E
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value, dut.PWDATA.value = 0x01C, 0
    n = 0
    while n < 600:
        await RisingEdge(dut.PCLK)
        n += 1
        await ReadOnly()
        cnt = int(dut.PRDATA.value)
        if n < 256:
            exp = 0xFFF
        elif n < 512:
            exp = 0xFFE
        else:
            exp = 0xFFD
        assert cnt == exp, f"CNT={cnt:#x} after edge E+{n}, expected {exp:#x}"
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
