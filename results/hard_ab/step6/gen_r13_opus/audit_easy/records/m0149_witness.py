import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10
KEY, CTRL, PRESC, RELOAD, WINDOW, EWARN, STATUS, COUNT = 0x0, 0x4, 0x8, 0xC, 0x10, 0x14, 0x18, 0x1C
K_START, K_UNLOCK, K_REFRESH = 0x7A3C, 0x51C7, 0xB4E2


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


async def body(dut):
    await start(dut)
    await apb_write(dut, KEY, K_UNLOCK)
    await apb_write(dut, PRESC, 7)
    await apb_write(dut, RELOAD, 10)
    await apb_write(dut, WINDOW, 5)
    await ClockCycles(dut.PCLK, 3)
    st = await apb_read(dut, STATUS)
    assert st & 0xF == 0, f"busy flags still set: {st:#x}"
    await apb_write(dut, KEY, K_START)
    checked = 0
    for _ in range(400):
        c1 = await apb_read(dut, COUNT)
        st = await apb_read(dut, STATUS)
        c2 = await apb_read(dut, COUNT)
        if c1 != c2:
            continue
        exp = 1 if c1 <= 5 else 0
        assert (st >> 8) & 1 == exp, f"COUNT={c1} WIN=5: WOPEN={(st >> 8) & 1}, expected {exp}"
        checked += 1
        if c1 <= 3:
            break
    assert checked > 3


@cocotb.test()
async def wopen_matches_window(dut):
    await with_timeout(body(dut), 200, "us")
