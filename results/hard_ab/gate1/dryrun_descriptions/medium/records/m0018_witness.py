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


@cocotb.test()
async def reset_clears_filtered_level(dut):
    await start(dut)
    # Pin 0 high long enough for its filtered level to become 1 (ICF = 0, CKD = 0).
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 1
    await ClockCycles(dut.PCLK, 8)
    # Reset again with pin 0 low; filtered level must be 0 after reset.
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    # Pin 0 stays low, so TRL (TS = 0, TP = 0) is 0 every cycle and CLRL stays 0.
    # Channel 0: force active, OCCE = 1, output mode.
    await apb_write(dut, 0x10, (0b101 << 4) | (1 << 7))
    await apb_write(dut, 0x20, 0x1)       # CC0E = 1
    await apb_write(dut, 0x48, 1 << 13)   # MOE = 1
    await ClockCycles(dut.PCLK, 4)
    await ReadOnly()
    val = dut.pwm_o.value
    assert val.is_resolvable, f"pwm_o not resolvable: {val}"
    assert (int(val) & 1) == 1, f"pwm_o[0] expected 1 (force active, no clear), got {val}"
