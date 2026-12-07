import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10
KEY, PRESC, RELOAD, WINDOW = 0x000, 0x008, 0x00C, 0x010
STATUS, COUNT = 0x018, 0x01C
UNLOCK, START = 0x51C7, 0x7A3C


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


async def peek(dut, addr):
    """Combinational read while idle (PSEL=0); call after a FallingEdge."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


@cocotb.test()
async def wopen_tracks_window(dut):
    await start(dut)
    await apb_write(dut, KEY, UNLOCK)
    await apb_write(dut, PRESC, 0)
    await apb_write(dut, RELOAD, 20)
    await apb_write(dut, WINDOW, 5)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, KEY, START)
    for _ in range(18):
        st = await peek(dut, STATUS)
        cnt = await peek(dut, COUNT)
        assert (st >> 5) & 1 == 1, "RUN should be 1"
        exp = 1 if cnt <= 5 else 0
        assert (st >> 8) & 1 == exp, f"WOPEN={(st >> 8) & 1} with COUNT={cnt}, WIN=5"
        await FallingEdge(dut.PCLK)
