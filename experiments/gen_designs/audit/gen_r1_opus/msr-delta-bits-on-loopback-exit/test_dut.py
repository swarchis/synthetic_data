import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly

MCR, MSR = 0x10, 0x18

async def xfer(d, addr, wr, data=0):
    d.PSEL.value = 1; d.PENABLE.value = 0; d.PWRITE.value = wr
    d.PADDR.value = addr; d.PWDATA.value = data
    await RisingEdge(d.PCLK)
    d.PENABLE.value = 1
    await ReadOnly()
    v = int(d.PRDATA.value)
    await RisingEdge(d.PCLK)
    d.PSEL.value = 0; d.PENABLE.value = 0; d.PWRITE.value = 0
    return v

async def peek(d, addr):
    d.PADDR.value = addr
    await RisingEdge(d.PCLK)
    await ReadOnly()
    v = int(d.PRDATA.value)
    await RisingEdge(d.PCLK)
    return v

@cocotb.test()
async def t(d):
    cocotb.start_soon(Clock(d.PCLK, 10, unit="ns").start())
    d.PSEL.value = 0; d.PENABLE.value = 0; d.PWRITE.value = 0
    d.PADDR.value = 0; d.PWDATA.value = 0; d.rxd_i.value = 1
    d.PRESETn.value = 0
    for _ in range(3): await RisingEdge(d.PCLK)
    d.PRESETn.value = 1
    await RisingEdge(d.PCLK)
    print("A: MSR after reset (peek, no read) = 0x%02X" % await peek(d, MSR))
    # Scenario 1: LOOP+outputs on, then LOOP off, no MSR read between
    await xfer(d, MCR, 1, 0xFF)
    print("A: MSR after MCR=0xFF (peek) = 0x%02X" % await peek(d, MSR))
    print("A: MSR one more cycle (peek) = 0x%02X" % await peek(d, MSR))
    await xfer(d, MCR, 1, 0xE0)
    print("A: MCR readback = 0x%02X" % await peek(d, MCR))
    print("A: MSR after MCR=0xE0 (peek) = 0x%02X" % await peek(d, MSR))
    await xfer(d, MSR, 1, 0xFF)  # write to read-only MSR
    print("A: MSR after write 0xFF to MSR (peek) = 0x%02X" % await peek(d, MSR))
    r = await xfer(d, MSR, 0)
    print("A: MSR read transfer returns 0x%02X" % r)
    print("A: MSR after that read (peek) = 0x%02X" % await peek(d, MSR))
    # Scenario 2: same but with an MSR read while LOOP=1
    await xfer(d, MCR, 1, 0x1F)
    r = await xfer(d, MSR, 0)
    print("B: MSR read while LOOP=1 returns 0x%02X" % r)
    print("B: MSR after read (peek) = 0x%02X" % await peek(d, MSR))
    await xfer(d, MCR, 1, 0x00)
    print("B: MSR after LOOP off, no read since (peek) = 0x%02X" % await peek(d, MSR))
    # Scenario 3: LOOP with no outputs, then off
    r = await xfer(d, MSR, 0)
    await xfer(d, MCR, 1, 0x10)
    await xfer(d, MCR, 1, 0x00)
    print("C: MSR after LOOP=1 outputs=0 then LOOP off (peek) = 0x%02X" % await peek(d, MSR))
