import cocotb
from cocotb.triggers import Timer

async def rise_fall(d):
    d.PCLK.value = 1
    await Timer(5, unit="ns")
    d.PCLK.value = 0
    await Timer(5, unit="ns")

async def peek(d, addr):
    d.PSEL.value = 1; d.PENABLE.value = 0; d.PWRITE.value = 0; d.PADDR.value = addr
    await Timer(1, unit="ns")
    v = int(d.PRDATA.value)
    d.PSEL.value = 0
    await Timer(1, unit="ns")
    return v

async def write(d, addr, data, gap_ns):
    d.PSEL.value = 1; d.PENABLE.value = 0; d.PWRITE.value = 1
    d.PADDR.value = addr; d.PWDATA.value = data
    if gap_ns: await Timer(gap_ns, unit="ns")
    await rise_fall(d)
    d.PENABLE.value = 1
    if gap_ns: await Timer(gap_ns, unit="ns")
    # print what the DUT sees just before the access edge
    print(f"  gap={gap_ns}ns before access edge: PENABLE={int(d.PENABLE.value)} PCLK={int(d.PCLK.value)}")
    d.PCLK.value = 1
    await Timer(1, unit="ns")
    print(f"  1ns after access edge: PENABLE={int(d.PENABLE.value)} ier_reg={int(d.ier.value)}")
    await Timer(4, unit="ns")
    d.PCLK.value = 0
    await Timer(5, unit="ns")
    d.PSEL.value = 0; d.PENABLE.value = 0; d.PWRITE.value = 0
    await Timer(1, unit="ns")

@cocotb.test()
async def race(dut):
    d = dut
    d.PCLK.value = 0; d.PRESETn.value = 0; d.PSEL.value = 0; d.PENABLE.value = 0
    d.PWRITE.value = 0; d.PADDR.value = 0; d.PWDATA.value = 0; d.rxd_i.value = 1
    await Timer(2, unit="ns")
    for _ in range(3): await rise_fall(d)
    d.PRESETn.value = 1
    await rise_fall(d)
    for gap, val, addr, name in [(0, 0x5, 0x04, "IER"), (1, 0x5, 0x04, "IER"), (0, 0xA5, 0x1C, "SCR"), (1, 0xA5, 0x1C, "SCR"), (0, 0x1234, 0x20, "DIV"), (1, 0x1234, 0x20, "DIV")]:
        # reset value first via a 1ns-gap write of 0
        await write(d, addr, 0, 1)
        print(f"{name}: write 0x{val:x} with gap={gap}ns between PENABLE=1 and PCLK rise")
        await write(d, addr, val, gap)
        print(f"  readback {name} = 0x{await peek(d, addr):x}")
