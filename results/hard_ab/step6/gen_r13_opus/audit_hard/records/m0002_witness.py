import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer, with_timeout

CLK_NS = 10


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x18
    dut.PWDATA.value = 0
    dut.freeze_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def peek(dut, addr):
    """Combinational PRDATA for addr in the current cycle (no transfer)."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def body(dut):
    await start(dut)
    # freeze_i is held at 0 throughout, so FRZIN must stay 0 after every edge.
    for i in range(6):
        await FallingEdge(dut.PCLK)
        st = await peek(dut, 0x18)
        assert (st >> 7) & 1 == 0, f"FRZIN=1 after edge {i + 1} with freeze_i=0"


@cocotb.test()
async def frzin_after_reset(dut):
    await with_timeout(body(dut), 100, "us")
