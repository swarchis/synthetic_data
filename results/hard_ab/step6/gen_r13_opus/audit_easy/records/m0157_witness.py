import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10
KEY, STATUS, IFLAG, RFCAP = 0x0, 0x18, 0x20, 0x2C
K_START, K_REFRESH = 0x7A3C, 0xB4E2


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
    # 0xFA3C is none of the four key values (it differs from START in bit 15).
    await apb_write(dut, KEY, 0xFA3C)
    st = await apb_read(dut, STATUS)
    fl = await apb_read(dut, IFLAG)
    assert (st >> 5) & 1 == 0, f"STATUS={st:#x}: RUN set by a non-key value"
    assert (fl >> 2) & 1 == 1, f"IFLAG={fl:#x}: KEYERR not set by a non-key value"
    await apb_write(dut, KEY, K_START)
    st = await apb_read(dut, STATUS)
    assert (st >> 5) & 1 == 1, f"STATUS={st:#x}: START did not set RUN"
    await apb_write(dut, KEY, K_REFRESH)
    cap = await apb_read(dut, RFCAP)
    assert (cap >> 12) & 3 == 1, f"RFCAP={cap:#x}: REFRESH key not accepted"


@cocotb.test()
async def key_uses_all_16_bits(dut):
    await with_timeout(body(dut), 100, "us")
