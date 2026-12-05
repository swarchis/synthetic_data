import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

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


async def body(dut):
    await start(dut)
    # complementary mode on pair 0, channel 1 output enable, main output enable
    await apb_write(dut, 0x4C, 0x4)          # CTRL2: PAIR0 = 1, CCPC = 0
    await apb_write(dut, 0x20, 0x10)         # CCER: CC1E = 1
    await apb_write(dut, 0x48, 1 << 13)      # BDTR: MOE = 1, DTG = 0
    for _ in range(4):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        v = dut.pwm_o.value
        # OCREF0 has stayed 0 since reset: delayed reference 0 and dead-time count 0,
        # so the complementary level (pin 1) is 1 and the main level (pin 0) is 0.
        assert v.is_resolvable, f"pwm_o not resolvable: {v}"
        assert int(v) == 0b0010, f"pwm_o = {v}, expected 0010"


@cocotb.test()
async def comp_level_after_reset(dut):
    await with_timeout(body(dut), 10, "us")
