import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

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
    await apb_write(dut, 0x10, 0x68)         # CCMR0: OCPE = 1, OCM = PWM mode 1
    await apb_write(dut, 0x30, 50)           # CCR0 = 50
    await apb_write(dut, 0x2C, 100)          # ARR = 100
    await apb_write(dut, 0x0C, 0x1)          # UG: active compare value = 50, CNT = 0
    await apb_write(dut, 0x20, 0x1)          # CC0E = 1
    await apb_write(dut, 0x48, 1 << 13)      # MOE = 1
    await apb_write(dut, 0x00, 0x1)          # CEN = 1
    # poll CNT at falling edges until it is 98 (ARR - 2)
    dut.PADDR.value = 0x24
    found = False
    for _ in range(300):
        await FallingEdge(dut.PCLK)
        await ReadOnly()
        if int(dut.PRDATA.value) == 98:
            found = True
            break
    assert found, "counter never reached 98"
    # cycle with CNT = 99: setup phase of a CCR0 write
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x30, 20
    # cycle with CNT = 100: access cycle; its edge is an overflow and an update event
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    dut.PADDR.value = 0x24
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0, f"expected overflow to 0, CNT={int(dut.PRDATA.value)}"
    # the update event loaded CCR0 as it was before the edge (50); 20 waits for the next update
    found = False
    for _ in range(60):
        await FallingEdge(dut.PCLK)
        await ReadOnly()
        if int(dut.PRDATA.value) == 35:
            found = True
            break
    assert found, "counter never reached 35"
    pwm = int(dut.pwm_o.value) & 1
    assert pwm == 1, "pwm_o[0] low at CNT 35: compare value in use is not 50"


@cocotb.test()
async def ccr_write_on_update_edge(dut):
    await with_timeout(body(dut), 100, "us")
