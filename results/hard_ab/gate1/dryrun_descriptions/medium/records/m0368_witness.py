import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10

IER = 0x04
SR = 0x08
SMCR = 0x44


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
async def irq_follows_terr_one_edge_later(dut):
    """IRQ takes TERR AND TERRIE as they are before the edge, so it rises one edge after TERR."""
    await start(dut)
    await apb_write(dut, IER, 1 << 6)       # TERRIE only
    await apb_write(dut, SMCR, 0b000001)    # encoder mode 1
    await ClockCycles(dut.PCLK, 4)

    # PADDR selects SR with PSEL = 0: PRDATA shows SR with no side effect
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = SR
    dut.cap_i.value = 0b0011  # edges on pins 0 and 1 in the same cycle

    terr_seen = False
    for _ in range(20):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        terr = (int(dut.PRDATA.value) >> 6) & 1
        irq = int(dut.IRQ.value)
        if not terr_seen:
            if terr == 1:
                terr_seen = True
                assert irq == 0, "IRQ rose on the same edge as TERR; it must rise one edge later"
            else:
                assert irq == 0, "IRQ high with no enabled flag set"
        else:
            assert irq == 1, "IRQ should be 1 one edge after TERR became 1"
            break
    assert terr_seen, "TERR never became 1"
