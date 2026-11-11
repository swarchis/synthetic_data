import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, ReadOnly


async def edge(dut, addr, data=0, sel=1, en=1, wr=0):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = sel
    dut.PENABLE.value = en
    dut.PWRITE.value = wr
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    return int(dut.PRDATA.value)


@cocotb.test()
async def smc_wdg_readback(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.cap_i.value = 0
    for _ in range(3):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1

    # SMC: probe #1 cycle 1 stimulus
    r0 = await edge(dut, 0xF028, wr=0)
    await edge(dut, 0xF029, 0x957BE553, wr=1)
    r1 = await edge(dut, 0xF028, wr=0)
    dut._log.info(f"SMC read before write = {r0:#x}; after write 0x957be553 via 0xf029: PRDATA = {r1:#x} (smc_q field SMS={r1 & 7})")

    # WDG: final #1 cycle 223 stimulus
    w0 = await edge(dut, 0xA054, wr=0)
    await edge(dut, 0xE057, 0xC24CF010, wr=1)
    w1 = await edge(dut, 0xA054, wr=0)
    dut._log.info(f"WDG read before write = {w0:#x}; after write 0xc24cf010 via 0xe057: PRDATA = {w1:#x} (WDE={w1 & 1} WDS={(w1 >> 1) & 3} WDV={(w1 >> 3) & 0x3FF:#x} WDC={(w1 >> 16) & 0x3FF})")

    # all-ones writes
    await edge(dut, 0x28, 0xFFFFFFFF, wr=1)
    a = await edge(dut, 0x28)
    await edge(dut, 0x54, 0xFFFFFFFE, wr=1)  # WDE=0 so WDC stays 0
    b = await edge(dut, 0x54)
    dut._log.info(f"SMC after 0xffffffff = {a:#x}; WDG after 0xfffffffe = {b:#x}")
