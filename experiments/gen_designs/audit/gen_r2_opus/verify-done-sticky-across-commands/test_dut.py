import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ClockCycles, ReadOnly

CTRL, CLKDIV, CSTIME, CMD, LEN, TXDATA, STATUS, INTSTAT, ERRSRC = 0x00,0x04,0x08,0x0C,0x14,0x18,0x20,0x30,0x34

async def wr(dut, a, d):
    dut.PSEL.value=1; dut.PENABLE.value=0; dut.PWRITE.value=1; dut.PADDR.value=a; dut.PWDATA.value=d
    await RisingEdge(dut.PCLK)
    dut.PENABLE.value=1
    await RisingEdge(dut.PCLK)
    dut.PSEL.value=0; dut.PENABLE.value=0; dut.PWRITE.value=0

async def rd(dut, a):
    dut.PSEL.value=1; dut.PENABLE.value=0; dut.PWRITE.value=0; dut.PADDR.value=a
    await RisingEdge(dut.PCLK)
    dut.PENABLE.value=1
    await ReadOnly()
    v=int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    dut.PSEL.value=0; dut.PENABLE.value=0
    return v

@cocotb.test()
async def done_sticky(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    for s in ("PSEL","PENABLE","PWRITE","PADDR","PWDATA","miso_i"): getattr(dut,s).value=0
    dut.PRESETn.value=0
    await ClockCycles(dut.PCLK,3); dut.PRESETn.value=1
    await RisingEdge(dut.PCLK)
    await wr(dut, CTRL, 1)
    await wr(dut, CLKDIV, 0)
    await wr(dut, CSTIME, (15<<16))      # CSD=15 so the next command waits a long time
    await wr(dut, LEN, 1)
    await wr(dut, TXDATA, 0x99)
    await wr(dut, CMD, (1<<31)|(1<<16)|0x06)   # 1-byte write command
    for _ in range(200):
        if (await rd(dut, STATUS)) & 1 == 0: break
    print("after cmd1: STATUS=0x%x INTSTAT=%d ERRSRC=0x%x cs_n=%d" % (await rd(dut,STATUS), await rd(dut,INTSTAT), await rd(dut,ERRSRC), int(dut.cs_n_o.value)))
    await wr(dut, TXDATA, 0x42)
    await wr(dut, CMD, (1<<31)|(1<<16)|0x06)   # cmd2 starts, waits for CSD
    st = await rd(dut, STATUS)
    print("cmd2 waiting: STATUS=0x%x BUSY=%d cs_n=%d INTSTAT=%d" % (st, st&1, int(dut.cs_n_o.value), await rd(dut,INTSTAT)))
    await wr(dut, CTRL, 0x401)                 # abort while waiting
    print("after abort: STATUS=0x%x cs_n=%d ERRSRC=0x%x INTSTAT=%d" % (await rd(dut,STATUS), int(dut.cs_n_o.value), await rd(dut,ERRSRC), await rd(dut,INTSTAT)))
    await wr(dut, INTSTAT, 1)
    print("after W1C DONE: INTSTAT=%d" % (await rd(dut,INTSTAT)))
