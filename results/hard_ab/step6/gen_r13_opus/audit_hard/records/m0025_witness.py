import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer, with_timeout

CLK_NS = 10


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


async def peek(dut, addr):
    """Combinational PRDATA for addr in the current cycle (no transfer)."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def body(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 2)
    await apb_write(dut, 0x000, 0xB4E2)  # REFRESH while RUN = 0
    for _ in range(3):
        st = await peek(dut, 0x18)
        assert (st >> 5) & 1 == 0
        assert st & 0x10 == 0, f"RFP set while RUN=0: STATUS={st:#x}"
        rf = await peek(dut, 0x2C)
        assert rf == 0, f"RFCAP changed by REFRESH while RUN=0: {rf:#x}"
        rc = await peek(dut, 0x28)
        assert rc == 0, f"RCAUSE={rc:#x}"
        await FallingEdge(dut.PCLK)


@cocotb.test()
async def refresh_while_stopped(dut):
    await with_timeout(body(dut), 100, "us")
