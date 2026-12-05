import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10

SR, EGR, CCMR0, CCER, BDTR, CTRL2 = 0x08, 0x0C, 0x10, 0x20, 0x48, 0x4C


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


async def pwm0(dut):
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    return int(dut.pwm_o.value) & 1


async def body(dut):
    await start(dut)
    # channel 0 output mode, OCM = 100 (force inactive), enabled, MOE = 1
    await apb_write(dut, CCMR0, 0x40)
    await apb_write(dut, CCER, 0x1)
    await apb_write(dut, BDTR, 1 << 13)
    # CCPC = 1, CCUS = 1 (trigger events are COM events); SMCR = 0: TS = 0, TP = 0
    await apb_write(dut, CTRL2, 0x3)
    await apb_write(dut, EGR, 0x40)  # COMG: active copies load (OCM 100, OE 1)
    await ClockCycles(dut.PCLK, 3)
    assert await pwm0(dut) == 0
    await apb_write(dut, SR, 0x1FFF)
    await ClockCycles(dut.PCLK, 5)
    # pin 0 rises before R1; F0 = 1 after R3; trigger rising edge in the
    # cycle ending at R4 -> COM event on R4. The CCMR0 write (OCM = 101)
    # also takes effect on R4, so the active output mode takes the old 100.
    await FallingEdge(dut.PCLK)  # before R1
    dut.cap_i.value = 1
    await FallingEdge(dut.PCLK)  # before R2
    await FallingEdge(dut.PCLK)  # before R3: setup cycle
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = CCMR0, 0x50
    await FallingEdge(dut.PCLK)  # before R4: access cycle
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    sr = await apb_read(dut, SR)
    assert sr & 0x80, "COMIF expected from the trigger event"
    for _ in range(10):
        assert await pwm0(dut) == 0, "pwm_o[0] went high: active output mode took the new OCM"
    # a later COMG applies OCM = 101
    await apb_write(dut, EGR, 0x40)
    await ClockCycles(dut.PCLK, 3)
    assert await pwm0(dut) == 1


@cocotb.test()
async def witness(dut):
    await with_timeout(body(dut), 100, "us")
