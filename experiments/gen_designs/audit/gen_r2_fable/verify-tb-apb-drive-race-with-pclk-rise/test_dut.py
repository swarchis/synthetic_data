import cocotb
from cocotb.triggers import Timer

async def reset(d):
    d.PCLK.value = 0; d.PRESETn.value = 0
    for s in ("PSEL","PENABLE","PWRITE","PADDR","PWDATA","miso_i"): getattr(d,s).value = 0
    await Timer(2, unit="ns"); d.PRESETn.value = 1; await Timer(2, unit="ns")

async def fall(d):
    await Timer(2, unit="ns"); d.PCLK.value = 0; await Timer(2, unit="ns")

async def idle(d):
    d.PSEL.value = 0; d.PENABLE.value = 0; d.PWRITE.value = 0

async def peek(d, a):
    d.PADDR.value = a; await Timer(1, unit="ns"); return int(d.PRDATA.value)

# style: 'single_same'  : PSEL/PENABLE/PWRITE/PADDR/PWDATA all set then PCLK=1 same step (terra-final #5)
#        'access_same'  : setup phase clean, then PENABLE=1 and PCLK=1 same step (terra-final #6, terra-probe #2)
#        'clk_first'    : PCLK=1 then inputs, same step
#        'clean'        : inputs set, 1 ns, then PCLK=1
async def write(d, a, v, style):
    if style == "access_same":
        d.PADDR.value = a; d.PWDATA.value = v; d.PSEL.value = 1; d.PWRITE.value = 1; d.PENABLE.value = 0
        await Timer(1, unit="ns"); d.PCLK.value = 1; await fall(d)
        d.PENABLE.value = 1; d.PCLK.value = 1; await fall(d)
    elif style == "single_same":
        d.PADDR.value = a; d.PWDATA.value = v; d.PSEL.value = 1; d.PENABLE.value = 1; d.PWRITE.value = 1
        d.PCLK.value = 1; await fall(d)
    elif style == "clk_first":
        d.PCLK.value = 1
        d.PADDR.value = a; d.PWDATA.value = v; d.PSEL.value = 1; d.PENABLE.value = 1; d.PWRITE.value = 1
        await fall(d)
    else:
        d.PADDR.value = a; d.PWDATA.value = v; d.PSEL.value = 1; d.PENABLE.value = 1; d.PWRITE.value = 1
        await Timer(1, unit="ns"); d.PCLK.value = 1; await fall(d)
    await idle(d)

@cocotb.test()
async def race(dut):
    for style in ("clean", "single_same", "access_same", "clk_first"):
        await reset(dut)
        res = {}
        await write(dut, 0x08, 0xFFFFFFFF, style); res["CLKDIV(exp 0x3ff)"] = hex(await peek(dut, 0x08))
        await write(dut, 0x14, 0x12345678, style); res["ADDR(exp 0x12345678)"] = hex(await peek(dut, 0x14))
        await write(dut, 0x00, 0x7, style);       res["CTRL(exp 7)"] = hex(await peek(dut, 0x00))
        await write(dut, 0x20, 0xA5, style);      res["TXLVL(exp 1)"] = (await peek(dut, 0x04) >> 16) & 0xF
        await write(dut, 0x00, 0x1, style)
        await write(dut, 0x10, 0x9F, style);      res["CMD(exp 0x9f)"] = hex(await peek(dut, 0x10)); res["BUSY(exp 1)"] = (await peek(dut, 0x04)) & 1
        dut._log.info(f"STYLE {style:12s} {res}")

# Verifier addition: terra-final #6 exact helpers, with and without 1 ns before the rising edge
async def tick6(d, pre):
    if pre: await Timer(1, unit="ns")
    d.PCLK.value = 1; await Timer(2, unit="ns"); d.PCLK.value = 0; await Timer(2, unit="ns")

async def write6(d, a, v, pre):
    d.PADDR.value = a; d.PWDATA.value = v; d.PSEL.value = 1; d.PENABLE.value = 0; d.PWRITE.value = 1
    await tick6(d, pre)
    d.PENABLE.value = 1
    await tick6(d, pre)
    d.PSEL.value = 0; d.PENABLE.value = 0; d.PWRITE.value = 0

@cocotb.test()
async def t6_helper(dut):
    for pre in (False, True):
        await reset(dut)
        await write6(dut, 0x08, 0xFFFFFFFF, pre)
        c = await peek(dut, 0x08)
        await write6(dut, 0x00, 0x7, pre)
        ct = await peek(dut, 0x00)
        dut._log.info(f"T6 pre={pre} CLKDIV={c:#x} CTRL={ct:#x}")
