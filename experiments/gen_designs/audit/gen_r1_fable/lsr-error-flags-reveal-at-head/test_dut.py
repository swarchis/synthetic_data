import cocotb
from cocotb.triggers import Timer


async def step(dut, count=1):
    for _ in range(count):
        dut.PCLK.value = 0
        await Timer(5, unit="ns")
        dut.PCLK.value = 1
        await Timer(5, unit="ns")


async def reset(dut):
    dut.PCLK.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    await step(dut, 3)
    dut.PRESETn.value = 1
    await Timer(2, unit="ns")


async def write(dut, addr, data):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await step(dut)
    dut.PENABLE.value = 1
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await Timer(1, unit="ns")


async def peek(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    dut.PSEL.value = 0
    await Timer(1, unit="ns")
    return value


async def read(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await step(dut)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    await Timer(1, unit="ns")
    return value


def parity_bit(data, n, lcr):
    x = 0
    for i in range(n):
        x ^= (data >> i) & 1
    if lcr & 0x20:
        return 0 if lcr & 0x10 else 1
    return x if lcr & 0x10 else 1 - x


def frame_bits(data, lcr):
    n = 5 + (lcr & 3)
    bits = [0]
    for i in range(n):
        bits.append((data >> i) & 1)
    if lcr & 8:
        bits.append(parity_bit(data, n, lcr))
    bits.append(1)
    if lcr & 4:
        bits.append(1)
    return bits


async def send_rx(dut, data, lcr, bad_parity=False, stop=1):
    n = 5 + (lcr & 3)
    bits = [0]
    for i in range(n):
        bits.append((data >> i) & 1)
    if lcr & 8:
        p = parity_bit(data, n, lcr)
        bits.append(p ^ int(bad_parity))
    bits.append(stop)
    for bit in bits:
        dut.rxd_i.value = bit
        await step(dut, 16)
    dut.rxd_i.value = 1
    await step(dut, 20)


@cocotb.test()
async def fe_reveal_at_head(dut):
    await reset(dut)
    await write(dut, 0x0C, 3)      # LCR 8N1
    await write(dut, 0x2C, 0x41)   # as in the failing suite
    await write(dut, 0x04, 7)      # IER
    await write(dut, 0x20, 1)      # as in the failing suite
    for v in [0x41, 0x42, 0x43, 0x44]:
        await send_rx(dut, v, 3)
    print(f"BEFORE BAD: IIR={await peek(dut,0x08):#x} LSR={await peek(dut,0x14):#x} FSR={await peek(dut,0x28):#x}")
    await send_rx(dut, 0x55, 3, stop=0)
    print(f"AFTER BAD COMPLETES: IIR={await peek(dut,0x08):#x} LSR={await peek(dut,0x14):#x} FSR={await peek(dut,0x28):#x} IRQ={int(dut.IRQ.value)}")
    for i in range(5):
        r = await read(dut, 0)
        print(f"after pop {i} (got {r:#x}): IIR={await peek(dut,0x08):#x} LSR={await peek(dut,0x14):#x} RBRhead={await peek(dut,0x00):#x}")
