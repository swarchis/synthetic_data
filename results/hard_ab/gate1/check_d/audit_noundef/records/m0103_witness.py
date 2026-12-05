import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10
ARR = 8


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
    await apb_write(dut, 0x2C, ARR)       # ARR (ARPE = 0)
    await apb_write(dut, 0x44, 0b000110)  # SMCR: SMS = 110 (trigger), TS = 0, TP = 0
    await apb_write(dut, 0x00, 0b1001)    # CTRL: CEN = 1, OPM = 1 (RCR = REP = 0)
    # idle bus, PADDR selects CNT: PRDATA shows CNT of the current cycle
    dut.PADDR.value = 0x24
    found = False
    for _ in range(100):
        await FallingEdge(dut.PCLK)
        if int(dut.PRDATA.value) == ARR - 1:
            found = True
            break
    assert found, "counter never reached ARR - 1"
    # setup phase in this cycle (CNT = ARR - 1)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x0C, 1 << 5   # TG write to EGR
    await FallingEdge(dut.PCLK)
    # access cycle: CNT = ARR, so its edge is an overflow step and a last wrap
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    ctrl = await apb_read(dut, 0x00)
    assert ctrl & 1 == 1, f"CEN cleared: a trigger event must win over the one-pulse stop (CTRL={ctrl:#x})"
    c1 = await apb_read(dut, 0x24)
    c2 = await apb_read(dut, 0x24)
    assert c2 != c1, f"counter stopped ({c1}, {c2})"


@cocotb.test()
async def trigger_beats_opm_stop(dut):
    await with_timeout(body(dut), 20, "us")
