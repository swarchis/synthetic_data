import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def reset(self):
        d = self.dut
        d.PCLK.value = 0
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.miso_i.value = 0
        await Timer(2, unit="ns")
        assert int(d.PREADY.value) == 1
        assert int(d.cs_n_o.value) == 1
        assert int(d.sck_o.value) == 0
        assert int(d.mosi_o.value) == 0
        assert int(d.IRQ.value) == 0
        await self.tick()
        await self.tick()
        d.PRESETn.value = 1
        await Timer(1, unit="ns")

    async def tick(self):
        self.dut.PCLK.value = 1
        await Timer(2, unit="ns")
        assert int(self.dut.PREADY.value) == 1
        self.dut.PCLK.value = 0
        await Timer(2, unit="ns")

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(self.dut.PRDATA.value)

    async def write(self, addr, data):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def read(self, addr):
        d = self.dut
        d.PADDR.value = addr
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 0
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return value

    async def wait_state(self, state, limit=5000):
        for _ in range(limit):
            status = await self.peek(0x04)
            if ((status >> 8) & 7) == state:
                return status
            await self.tick()
        assert False, "frame engine did not reach requested state"

    async def wait_idle(self, limit=10000):
        for _ in range(limit):
            status = await self.peek(0x04)
            if not (status & 1):
                return status
            await self.tick()
        assert False, "operation did not finish"



@cocotb.test()
async def probe(dut):
    b = Bench(dut)
    await b.reset()
    for a,v in [(0x08,0),(0x0C,0),(0x00,1),(0x28,2<<16),(0x18,2),(0x10,0x4002)]:
        await b.write(a,v)
        dut._log.info(f"after write {a:#x}={v:#x}: reg={await b.peek(a):#x} STATUS={await b.peek(4):#010x}")
    for _ in range(10): await b.tick()
    await b.write(0x20, 0x12); dut._log.info(f"TXLVL after 1st push {(await b.peek(4)>>16)&15}")
    for _ in range(4): await b.tick()
    await b.write(0x20, 0x34); dut._log.info(f"TXLVL after 2nd push {(await b.peek(4)>>16)&15}")
