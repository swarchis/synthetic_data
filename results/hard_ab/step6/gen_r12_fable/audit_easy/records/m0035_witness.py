import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, PRESC, RELOAD, STATUS, COUNT = 0x0, 0x8, 0xC, 0x18, 0x1C
UNLOCK, START = 0x0C5A, 0xB007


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


async def wait_status(dut, mask, val, limit=3000):
    for _ in range(limit):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = STATUS
        await ReadOnly()
        if (int(dut.PRDATA.value) & mask) == val:
            return
    assert False, "timeout waiting for status"


@cocotb.test()
async def timeout_reloads(dut):
    await start(dut)
    await apb_write(dut, KEY, UNLOCK)
    await apb_write(dut, PRESC, 0x0F)
    await apb_write(dut, RELOAD, 0x8)
    await wait_status(dut, 0x30, 0x00)
    await apb_write(dut, KEY, START)
    await wait_status(dut, 0x05, 0x01)
    # wait for the timeout (rst_req_o rises; RSTEN = 1 after reset)
    for _ in range(3000):
        await FallingEdge(dut.PCLK)
        await ReadOnly()
        if int(dut.rst_req_o.value) == 1:
            break
    else:
        assert False, "no timeout"
    # cycle right after the timeout tick edge: CNT has taken RLDE = 8
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = COUNT
    await ReadOnly()
    c = int(dut.PRDATA.value)
    assert c == 0x8, f"COUNT after timeout = {c:#x}, expected reload 0x8"
