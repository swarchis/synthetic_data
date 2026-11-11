import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.d = dut

    async def tick(self, n=1):
        for _ in range(n):
            await Timer(5, unit="ns")
            self.d.PCLK.value = 1
            await Timer(5, unit="ns")
            self.d.PCLK.value = 0
            await Timer(1, unit="ns")

    async def reset(self):
        self.d.PCLK.value = 0
        self.d.PRESETn.value = 0
        self.d.PSEL.value = 0
        self.d.PENABLE.value = 0
        self.d.PWRITE.value = 0
        self.d.PADDR.value = 0
        self.d.PWDATA.value = 0
        self.d.rxd_i.value = 1
        await Timer(2, unit="ns")
        await self.tick(3)
        self.d.PRESETn.value = 1
        await Timer(1, unit="ns")

    async def write(self, addr, data):
        self.d.PSEL.value = 1
        self.d.PENABLE.value = 0
        self.d.PWRITE.value = 1
        self.d.PADDR.value = addr
        self.d.PWDATA.value = data
        await self.tick()
        self.d.PENABLE.value = 1
        await self.tick()
        self.d.PSEL.value = 0
        self.d.PENABLE.value = 0
        self.d.PWRITE.value = 0
        await Timer(1, unit="ns")

    async def peek(self, addr):
        self.d.PSEL.value = 1
        self.d.PENABLE.value = 0
        self.d.PWRITE.value = 0
        self.d.PADDR.value = addr
        await Timer(1, unit="ns")
        value = int(self.d.PRDATA.value)
        self.d.PSEL.value = 0
        await Timer(1, unit="ns")
        return value


async def run(dut, gfw):
    b = Bench(dut)
    await b.reset()
    await b.write(0x24, gfw)
    await b.tick(4)
    print(f"GFW={gfw} GFR={await b.peek(0x24):#x} FSR before={await b.peek(0x28):#x}")
    await b.write(0x0c, 0x40)
    await b.write(0x10, 0x10)
    fsr = await b.peek(0x28)
    print(f"GFW={gfw} after LCR=0x40,MCR=0x10 txd_o={int(dut.txd_o.value)} FSR={fsr:#x} RXLINE={(fsr>>16)&1}")
    for i in range(1, gfw + 3):
        await b.tick()
        fsr = await b.peek(0x28)
        print(f"GFW={gfw} +{i} edges RXLINE={(fsr>>16)&1}")


@cocotb.test()
async def gfw0(dut):
    await run(dut, 0)


@cocotb.test()
async def gfw6(dut):
    await run(dut, 6)


@cocotb.test()
async def gfw8(dut):
    await run(dut, 8)
