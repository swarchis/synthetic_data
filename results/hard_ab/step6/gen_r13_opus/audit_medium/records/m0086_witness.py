import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10

KEY = 0x000
PRESC = 0x008
RELOAD = 0x00C
STATUS = 0x018
RCAUSE = 0x028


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


async def apb_write(dut, addr, data, idle=0):
    """APB write; idle extra cycles are inserted before the setup phase.
    Called at a falling edge in the cycle ending with edge E, the write edge is E+1+idle."""
    await FallingEdge(dut.PCLK)
    for _ in range(idle):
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
    await ClockCycles(dut.PCLK, 2)
    await apb_write(dut, KEY, 0x51C7)      # UNLOCK
    await apb_write(dut, PRESC, 0)         # D = 1
    await apb_write(dut, KEY, 0x51C7)      # UNLOCK (still unlocked, harmless)
    await apb_write(dut, RELOAD, 7)        # RLD = 7
    await ClockCycles(dut.PCLK, 3)
    st = await apb_read(dut, STATUS)
    assert st & 0xF == 0, f"busy flags not cleared before START: STATUS={st:#x}"
    # START: write edge S. COUNT = 7 after S; ticks on every edge.
    # Timeouts on S+8 and S+16.
    await apb_write(dut, KEY, 0x7A3C)
    # Now in the cycle ending with S+1 (at falling edge). Need write edge S+16:
    # apb_write first waits one more falling edge (cycle ending S+2), then
    # idle cycles, then setup and access: write edge = S+3+idle -> idle = 13.
    # Before that, check REQ is already 1 from the first timeout (S+8) by
    # looking at rst_req_o in the cycle ending with S+16 (done below).
    await apb_write(dut, RCAUSE, 0x8, idle=13)
    # Now at falling edge in the cycle after S+16. PRDATA combinational.
    await ReadOnly()
    v = int(dut.PRDATA.value)
    dut._log.info(f"RCAUSE after collision edge: {v:#x}")
    assert (v >> 8) & 1 == 1, f"REQ should be 1: RCAUSE={v:#x}"
    assert v & 1 == 1, f"TMO should be 1: RCAUSE={v:#x}"
    assert (v >> 3) & 1 == 1, (
        f"MULT must be 1 when a timeout with REQ=1 shares its edge with an "
        f"RCAUSE write clearing MULT: RCAUSE={v:#x}")
    v2 = await apb_read(dut, RCAUSE)
    assert (v2 >> 3) & 1 == 1, f"MULT should still be 1: RCAUSE={v2:#x}"


@cocotb.test()
async def mult_collision(dut):
    await with_timeout(body(dut), 20000, "ns")
