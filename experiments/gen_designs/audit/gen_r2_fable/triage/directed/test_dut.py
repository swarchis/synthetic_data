import cocotb
from cocotb.triggers import Timer

async def tick(dut):
    await Timer(5, unit="ns"); dut.PCLK.value = 1
    await Timer(5, unit="ns"); dut.PCLK.value = 0

async def reset(dut):
    for s in ("PCLK","PSEL","PENABLE","PWRITE","PADDR","PWDATA","miso_i"): getattr(dut,s).value = 0
    dut.PRESETn.value = 0
    await tick(dut); await tick(dut); dut.PRESETn.value = 1; await tick(dut)

async def wr(dut, a, v):
    dut.PSEL.value=1; dut.PENABLE.value=1; dut.PWRITE.value=1; dut.PADDR.value=a; dut.PWDATA.value=v
    await tick(dut)
    dut.PSEL.value=0; dut.PENABLE.value=0; dut.PWRITE.value=0

async def rd(dut, a):
    dut.PSEL.value=1; dut.PENABLE.value=1; dut.PWRITE.value=0; dut.PADDR.value=a
    await tick(dut)
    dut.PSEL.value=0; dut.PENABLE.value=0

async def peek(dut, a):
    dut.PADDR.value = a; await Timer(1, unit="ns"); return int(dut.PRDATA.value)

async def show(dut, tag):
    s = await peek(dut, 4); r = await peek(dut, 0x1C)
    dut._log.info(f"{tag}: STATE={(s>>8)&7} REMAIN={r} TXLVL={(s>>16)&15} RXLVL={(s>>20)&15}")

@cocotb.test()
async def tx_same_edge(dut):
    await reset(dut)
    await wr(dut, 8, 0); await wr(dut, 0xC, 0); await wr(dut, 0x18, 2); await wr(dut, 0, 1)
    await wr(dut, 0x10, 0x4002)
    for _ in range(25):
        s = await peek(dut, 4)
        if (s>>8)&7 == 4: break
        await tick(dut)
    await show(dut, "before push")
    await wr(dut, 0x20, 0xA5)
    await show(dut, "after push edge E")
    await tick(dut); await show(dut, "after E+1")

@cocotb.test()
async def rx_same_edge(dut):
    await reset(dut)
    dut.miso_i.value = 1
    await wr(dut, 8, 0); await wr(dut, 0xC, 0); await wr(dut, 0x18, 10); await wr(dut, 0, 1)
    await wr(dut, 0x10, 0x03)
    for _ in range(400):
        s = await peek(dut, 4)
        if (s>>8)&7 == 5: break
        await tick(dut)
    await show(dut, "before pop")
    await rd(dut, 0x24)
    await show(dut, "after pop edge E")
    await tick(dut); await show(dut, "after E+1")
