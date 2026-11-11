import cocotb
from cocotb.triggers import Timer

async def tick(dut):
    await Timer(5, unit="ns"); dut.PCLK.value = 1
    await Timer(5, unit="ns"); dut.PCLK.value = 0
    await Timer(1, unit="ns")

async def reset(dut):
    dut.PCLK.value = 0; dut.PRESETn.value = 0
    for s in ("PSEL","PENABLE","PWRITE","PADDR","PWDATA","miso_i"): getattr(dut,s).value = 0
    await Timer(2, unit="ns"); await tick(dut); await tick(dut)
    dut.PRESETn.value = 1; await Timer(1, unit="ns")

async def apb(dut, a, v, w):
    dut.PADDR.value = a; dut.PWDATA.value = v; dut.PSEL.value = 1; dut.PENABLE.value = 0; dut.PWRITE.value = w
    await tick(dut)
    dut.PENABLE.value = 1
    await tick(dut)   # edge E: access edge
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0

async def peek(dut, a):
    dut.PADDR.value = a; await Timer(1, unit="ns"); return int(dut.PRDATA.value)

async def snap(dut, tag):
    st = await peek(dut, 4); rem = await peek(dut, 0x1C)
    print(f"{tag}: STATE={(st>>8)&7} TXLVL={(st>>16)&15} RXLVL={(st>>20)&15} REMAIN={rem} ERRSTAT={await peek(dut,0x2C):#x} cs={int(dut.cs_n_o.value)}")

async def wait_state(dut, s):
    for _ in range(2000):
        if ((await peek(dut, 4)) >> 8) & 7 == s: return
        await tick(dut)
    assert False

@cocotb.test()
async def tx_case(dut):
    await reset(dut)
    await apb(dut, 0x08, 0, 1); await apb(dut, 0x0C, 0, 1); await apb(dut, 0x18, 2, 1)
    await apb(dut, 0x00, 1, 1); await apb(dut, 0x10, 0x4002, 1)
    await wait_state(dut, 4); await snap(dut, "TX in TXWAIT before push")
    await apb(dut, 0x20, 0xA5, 1)
    await snap(dut, "TX after push edge E")
    for k in range(1, 4):
        await tick(dut); await snap(dut, f"TX after E+{k}")

@cocotb.test()
async def rx_case(dut):
    await reset(dut)
    dut.miso_i.value = 1
    await apb(dut, 0x08, 2, 1); await apb(dut, 0x0C, 0, 1); await apb(dut, 0x18, 10, 1)
    await apb(dut, 0x00, 1, 1); await apb(dut, 0x10, 0x03, 1)
    await wait_state(dut, 5); await snap(dut, "RX in RXWAIT before pop")
    await apb(dut, 0x24, 0, 0)
    await snap(dut, "RX after pop edge E")
    for k in range(1, 3):
        await tick(dut); await snap(dut, f"RX after E+{k}")
