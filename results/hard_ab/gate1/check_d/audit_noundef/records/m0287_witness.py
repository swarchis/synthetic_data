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
async def ocpe_set_right_after_capture(dut):
    """With OCPE = 0 before the edge, the active compare value takes CCR0 (before the edge)
    on that edge, even when the same edge's CCMR0 write sets OCPE to 1."""
    await start(dut)
    await apb_write(dut, 0x48, 1 << 13)     # BDTR: MOE=1
    await apb_write(dut, 0x24, 0x55)        # CNT = 0x55 (counter stopped)
    await apb_write(dut, 0x20, 0x1)         # CCER: CC0E=1, CC0P=0, CC0NP=0 (rising edges)
    await apb_write(dut, 0x10, 0x01)        # CCMR0: CCS=1 (capture), OCPE=0, ICF=0
    await ClockCycles(dut.PCLK, 3)
    # Raise pin 0. First synchronizer flop takes it at e0, S0 = 1 at e1, F0 = 1 at e2,
    # the cycle ending at e3 has a rising edge -> capture on e3 (CCR0 = 0x55).
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 0x1
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    # setup cycle ends at e3 (capture edge), access cycle ends at e4
    await apb_write(dut, 0x10, 0x68)        # CCMR0: CCS=0, OCPE=1, OCM=110 (PWM mode 1)
    assert await apb_read(dut, 0x30) == 0x55, "CCR0 should hold the captured count"
    await apb_write(dut, 0x24, 0x10)        # CNT = 0x10 < CV0 = 0x55 -> PWM level 1
    for _ in range(4):
        assert await pwm_bit(dut, 0) == 1, "compare value in use is not the CCR0 value from before the OCPE write"
