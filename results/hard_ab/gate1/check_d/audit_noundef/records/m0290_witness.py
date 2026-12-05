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


async def pwm_bit(dut, n):
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    return (int(dut.pwm_o.value) >> n) & 1


@cocotb.test()
async def capture_reinit_update_uses_old_ccr(dut):
    """An update event caused by a capture with CRST = 1 loads the active compare value
    from CCR0 as it was before the edge, not the value captured on that edge."""
    await start(dut)
    await apb_write(dut, 0x48, 1 << 13)     # BDTR: MOE=1
    await apb_write(dut, 0x24, 0x55)        # CNT = 0x55 (counter stopped)
    await apb_write(dut, 0x10, 0x0D)        # CCMR0: CCS=1, CRST=1, OCPE=1
    await apb_write(dut, 0x0C, 0x02)        # EGR: CC0G -> software capture, reinit, update event
    sr = await apb_read(dut, 0x08)
    assert sr & 0x3 == 0x3, "capture should set CC0IF and the update event UIF"
    assert await apb_read(dut, 0x30) == 0x55, "CCR0 should hold the captured count"
    await apb_write(dut, 0x10, 0x68)        # CCMR0: CCS=0, OCPE=1, OCM=110 (PWM mode 1)
    await apb_write(dut, 0x20, 0x1)         # CCER: CC0E=1, CC0P=0
    await apb_write(dut, 0x24, 0x10)        # CNT = 0x10; CV0 is the active value, which must be 0
    for _ in range(4):
        assert await pwm_bit(dut, 0) == 0, "active compare value took the captured count on the update edge"
