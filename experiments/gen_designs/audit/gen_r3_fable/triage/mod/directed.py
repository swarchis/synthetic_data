import cocotb
from cocotb.triggers import Timer

async def edge(dut, addr=0, data=0, sel=0, enable=0, write=0):
    dut.PADDR.value = addr; dut.PWDATA.value = data
    dut.PSEL.value = sel; dut.PENABLE.value = enable; dut.PWRITE.value = write
    await Timer(5, unit="ns"); dut.PCLK.value = 1; await Timer(5, unit="ns")
    r = int(dut.PRDATA.value); dut.PCLK.value = 0; return r

async def reset(dut):
    dut.PCLK.value = 0; dut.PRESETn.value = 0; dut.cap_i.value = 0
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0; dut.PADDR.value = 0; dut.PWDATA.value = 0
    await Timer(5, unit="ns"); dut.PRESETn.value = 1; await Timer(5, unit="ns")

@cocotb.test()
async def addr_alias(dut):
    await reset(dut)
    dut.PADDR.value = 0xFFFFFF23; await Timer(1, unit="ns")
    print("DIR word for 0xFFFFFF23 =", hex(int(dut.word.value)), "-> offset", hex(4*int(dut.word.value)))
    await edge(dut, 0xFFFFFF23, 0xFEDCBA98, 1, 1, 1)
    print("DIR rcr after write", hex(int(dut.u_base.rcr.value)))
    await edge(dut, 0x20, 0, 1, 1, 0)
    print("DIR read RCR", hex(await edge(dut, 0x20, 0, 1, 1, 0)))

@cocotb.test()
async def ccr_capture_mode(dut):
    await reset(dut)
    await edge(dut, 0x30, 0xFFFFFFFF, 1, 1, 1)
    print("DIR ccs0 after CCMR0=all ones", int(dut.u_chan0.ccs.value))
    await edge(dut, 0x40, 0xA5A55A5A, 1, 1, 1)
    r = await edge(dut, 0x40, 0, 1, 1, 0)
    print("DIR read CCR0", hex(r))
    r = await edge(dut, 0x04, 0, 1, 1, 0)
    print("DIR STAT", hex(r))
