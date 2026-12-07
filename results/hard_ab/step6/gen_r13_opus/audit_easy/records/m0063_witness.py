import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, WINDOW, STATUS, RCAUSE, RFCAP = 0x00, 0x10, 0x18, 0x28, 0x2C
START, UNLOCK, REFRESH = 0x7A3C, 0x51C7, 0xB4E2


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
async def early_refresh_first_request(dut):
    """WIN = 0x10, RLD = 0xFFF: a refresh right after START is early."""
    await start(dut)
    await apb_write(dut, KEY, UNLOCK)
    await apb_write(dut, WINDOW, 0x010)
    await ClockCycles(dut.PCLK, 3)
    st = await apb_read(dut, STATUS)
    assert st & 0x4 == 0, f"WVU should be clear, STATUS=0x{st:x}"
    await apb_write(dut, KEY, START)
    await apb_write(dut, KEY, REFRESH)
    rc = await apb_read(dut, RCAUSE)
    assert rc == 0x102, f"RCAUSE=0x{rc:x}, expected EARLY and REQ"
    assert int(dut.rst_req_o.value) == 1
    cap = await apb_read(dut, RFCAP)
    assert (cap >> 12) & 3 == 2, f"RFCAP=0x{cap:x}, expected RES = early"
    st = await apb_read(dut, STATUS)
    assert st & 0x10 == 0, f"RFP must stay 0, STATUS=0x{st:x}"
