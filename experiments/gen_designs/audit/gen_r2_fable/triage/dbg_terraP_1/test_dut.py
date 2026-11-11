import cocotb
from cocotb.triggers import Timer


CTRL = 0x00
STATUS = 0x04
CLKDIV = 0x08
CSTIME = 0x0C
CMD = 0x10
ADDR = 0x14
LEN = 0x18
REMAIN = 0x1C
TXDATA = 0x20
RXDATA = 0x24
FIFOCTL = 0x28
ERRSTAT = 0x2C
POLLCFG = 0x30
POLLTIME = 0x34
POLLSTAT = 0x38
WRENOP = 0x3C
IE = 0x40
RIS = 0x44
MIS = 0x48


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.trace = []
        self.stream = None
        self.stream_index = 0
        self.last_cs = 1
        self.last_sck = 0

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
        await self.tick()
        await self.tick()
        d.PRESETn.value = 1
        await self.tick()
        self.trace = []

    async def tick(self):
        d = self.dut
        d.PCLK.value = 0
        await Timer(5, unit="ns")
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        cs = int(d.cs_n_o.value)
        sck = int(d.sck_o.value)
        mosi = int(d.mosi_o.value)
        self.trace.append((cs, sck, mosi))
        if self.stream is not None:
            if self.last_cs == 1 and cs == 0:
                self.stream_index = 0
                bit = self.stream[0] if self.stream else 0
                d.miso_i.value = bit
            elif cs == 0 and self.last_cs == 0 and self.last_sck == 1 and sck == 0:
                self.stream_index += 1
                if self.stream_index < len(self.stream):
                    d.miso_i.value = self.stream[self.stream_index]
                else:
                    d.miso_i.value = 0
        self.last_cs = cs
        self.last_sck = sck

    async def write(self, addr, value):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = value
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(self.dut.PRDATA.value)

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

    async def wait_idle(self, limit=10000):
        self.dut.PADDR.value = STATUS
        for _ in range(limit):
            await Timer(1, unit="ns")
            if not (int(self.dut.PRDATA.value) & 1):
                await self.tick()
                return
            await self.tick()
        assert False, "operation did not end"

    async def wait_state(self, state, limit=10000):
        self.dut.PADDR.value = STATUS
        for _ in range(limit):
            await Timer(1, unit="ns")
            status = int(self.dut.PRDATA.value)
            if ((status >> 8) & 7) == state:
                return status
            await self.tick()
        assert False, "engine did not reach expected state"


def bits(value, width):
    return [(value >> i) & 1 for i in range(width - 1, -1, -1)]


def frames(trace):
    result = []
    active = None
    previous_cs = 1
    previous_sck = 0
    for index in range(len(trace)):
        cs, sck, mosi = trace[index]
        if previous_cs == 1 and cs == 0:
            active = {"start": index, "bits": [], "rises": []}
        elif cs == 0 and active is not None:
            if previous_sck == 0 and sck == 1:
                active["bits"].append(mosi)
                active["rises"].append(index)
        if previous_cs == 0 and cs == 1:
            assert active is not None
            active["end"] = index
            result.append(active)
            active = None
        previous_cs = cs
        previous_sck = sck
    return result


@cocotb.test()
async def registers_and_interrupts(dut):
    b = Bench(dut)
    await b.reset()
    defaults = {
        CTRL: 0, STATUS: 0x05000000, CLKDIV: 3, CSTIME: 0x00030101,
        CMD: 0, ADDR: 0, LEN: 0, REMAIN: 0, TXDATA: 0, RXDATA: 0,
        FIFOCTL: 0, ERRSTAT: 0, POLLCFG: 0x00100005, POLLTIME: 15,
        POLLSTAT: 0, WRENOP: 6, IE: 0, RIS: 0x10, MIS: 0,
    }
    for addr, value in defaults.items():
        assert await b.peek(addr) == value, "reset register " + hex(addr)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0

    masks = {
        CLKDIV: 0x3FF, CSTIME: 0x00FF0F0F, ADDR: 0xFFFFFFFF,
        LEN: 0xFFFF, FIFOCTL: 0x000F0F0F, POLLCFG: 0x00FF07FF,
        POLLTIME: 0xFFFF01FF, WRENOP: 0xFF, IE: 0x3F,
    }
    for addr, mask in masks.items():
        for value in (0xFFFFFFFF, 0xA5963C5A, 0):
            await b.write(addr | 0xABCD0003, value)
            assert await b.peek(addr) == (value & mask), "mask " + hex(addr)
            assert await b.peek(addr | 0x12345001) == (value & mask)
    await b.write(0x74, 0xFFFFFFFF)
    assert await b.peek(0x74) == 0
    await b.write(STATUS, 0xFFFFFFFF)
    assert await b.peek(STATUS) == 0x05000000

    await b.write(CMD, 0x12345)
    assert await b.peek(CMD) == 0
    assert await b.peek(ERRSTAT) == 2
    assert (await b.peek(RIS) & 2) == 2
    await b.write(ERRSTAT, 1)
    assert await b.peek(ERRSTAT) == 2
    await b.write(ERRSTAT, 2)
    assert await b.peek(ERRSTAT) == 0

    await b.write(CTRL, 0xFFFFF8FA)
    assert await b.peek(CTRL) == 2
    await b.tick()
    assert int(dut.sck_o.value) == 1
    await b.write(CTRL, 0)
    await b.tick()
    assert int(dut.sck_o.value) == 0

    # Interrupt output samples MIS on the edge, rather than being combinational.
    await b.write(IE, 0x10)
    assert await b.peek(MIS) == 0x10
    assert int(dut.IRQ.value) == 0
    await b.tick()
    assert int(dut.IRQ.value) == 1
    await b.write(IE, 0)
    assert await b.peek(MIS) == 0
    assert int(dut.IRQ.value) == 1
    await b.tick()
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def fifo_flags_and_errors(dut):
    b = Bench(dut)
    await b.reset()
    for i in range(8):
        await b.write(TXDATA, 0x100 + i)
        status = await b.peek(STATUS)
        assert ((status >> 16) & 15) == i + 1
        assert bool(status & (1 << 25)) == (i == 7)
        assert not (status & (1 << 24))
    await b.write(TXDATA, 0xEF)
    assert await b.peek(ERRSTAT) == 4
    assert (await b.peek(RIS) & 2) != 0
    assert await b.peek(TXDATA) == 0
    assert await b.read(RXDATA) == 0
    assert await b.peek(ERRSTAT) == 12
    await b.write(ERRSTAT, 4)
    assert await b.peek(ERRSTAT) == 8
    await b.write(ERRSTAT, 8)
    assert await b.peek(ERRSTAT) == 0

    await b.write(FIFOCTL, 7)
    assert (await b.peek(RIS) & 0x10) == 0
    await b.write(FIFOCTL, 8)
    assert (await b.peek(RIS) & 0x10) != 0
    await b.write(RIS, 0x3F)
    assert (await b.peek(RIS) & 0x10) != 0
    await b.write(CTRL, 0x600)
    assert await b.peek(CTRL) == 0
    status = await b.peek(STATUS)
    assert ((status >> 16) & 0xFF) == 0
    assert (status & 0x05000000) == 0x05000000


@cocotb.test()
async def serial_frames_and_timing(dut):
    b = Bench(dut)
    await b.reset()
    cases = [
        (0, 0, 0, 0, False),
        (0, 1, 3, 2, True),
        (1, 2, 15, 3, False),
        (1, 3, 1, 1, True),
        (0, 2, 0, 0, True),
    ]
    for case_index in range(len(cases)):
        cpol, alen, dummy, length, wren = cases[case_index]
        div = 1 + (case_index % 2)
        setup = 2
        hold = 1
        desel = 3
        address = 0xD349A572 ^ (case_index * 0x01010101)
        data = [0x96, 0x3A, 0xE1][:length]
        opcode = 0xA5 ^ case_index
        await b.write(CTRL, 0x601 | (cpol << 1))
        await b.write(CLKDIV, div)
        await b.write(CSTIME, (desel << 16) | (hold << 8) | setup)
        await b.write(WRENOP, 0x9B)
        await b.write(ADDR, address)
        await b.write(LEN, length)
        for value in data:
            await b.write(TXDATA, value)
        await b.tick()
        assert int(dut.sck_o.value) == cpol
        b.trace = []
        command = opcode | (alen << 8) | (dummy << 10) | (1 << 14)
        if wren:
            command |= 1 << 16
        await b.write(CMD, command)
        assert await b.peek(CMD) == command
        # These writes must not modify the address and length already latched.
        await b.write(ADDR, 0x12345678)
        await b.write(LEN, 0x1234)
        await b.wait_idle()
        fs = frames(b.trace)
        assert len(fs) == (2 if wren else 1)
        if wren:
            assert fs[0]["bits"] == bits(0x9B, 8)
            assert fs[1]["start"] - fs[0]["end"] >= desel + 1
        expected = bits(opcode, 8)
        if alen == 1:
            expected += bits(address & 0xFFFFFF, 24)
        elif alen == 2:
            expected += bits(address, 32)
        expected += [0] * dummy
        for value in data:
            expected += bits(value, 8)
        main = fs[-1]
        assert main["bits"] == expected
        rises = main["rises"]
        assert rises[0] - main["start"] == setup + div + 2
        for i in range(1, len(rises)):
            assert rises[i] - rises[i - 1] == 2 * (div + 1)
        assert main["end"] - rises[-1] == div + hold + 2
        assert await b.peek(REMAIN) == 0
        assert ((await b.peek(STATUS) >> 16) & 15) == 0
        assert (await b.peek(RIS) & 1) != 0
        await b.write(RIS, 1)


@cocotb.test()
async def receive_bytes_and_rx_stall(dut):
    b = Bench(dut)
    await b.reset()
    values = [0x96, 0x01, 0xE7, 0x48, 0xB2, 0x5D, 0xFF, 0x00, 0xA3, 0x7C]
    for sdly in range(4):
        await b.write(CTRL, 0x601)
        await b.write(CLKDIV, 3 | (sdly << 8))
        await b.write(CSTIME, 0)
        await b.write(FIFOCTL, 0)
        await b.write(LEN, len(values))
        b.stream = [0] * 8
        for value in values:
            b.stream += bits(value, 8)
        b.trace = []
        await b.write(CMD, 0x0B)
        status = await b.wait_state(5)
        assert ((status >> 20) & 15) == 8
        assert (status & (1 << 27)) != 0
        assert await b.peek(REMAIN) == 2
        assert (await b.peek(RIS) & 0x20) != 0
        before = len(b.trace)
        for _ in range(8):
            await b.tick()
        assert all(item[0] == 0 and item[1] == 0 for item in b.trace[before:])
        assert await b.peek(ERRSTAT) == 0
        print('DBG sdly',sdly,'rx0',hex(await b.peek(RXDATA)))
        assert await b.read(RXDATA) == values[0]
        await b.tick()
        assert await b.read(RXDATA) == values[1]
        await b.wait_idle()
        for value in values[2:]:
            assert await b.read(RXDATA) == value
        assert await b.peek(RXDATA) == 0
        assert ((await b.peek(STATUS) >> 20) & 15) == 0
        assert await b.peek(REMAIN) == 0
        assert (await b.peek(RIS) & 0x20) == 0
        assert frames(b.trace)[0]["bits"] == bits(0x0B, 8) + [0] * 80
        b.stream = None
        await b.write(RIS, 1)


@cocotb.test()
async def tx_wait_abort_and_busy(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(CTRL, 1)
    await b.write(CLKDIV, 1)
    await b.write(CSTIME, 0)
    await b.write(LEN, 2)
    b.trace = []
    await b.write(CMD, 0x4002)
    await b.wait_state(4)
    assert await b.peek(REMAIN) == 2
    for _ in range(5):
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == 0
    assert await b.peek(ERRSTAT) == 0
    await b.write(CMD, 0x55)
    assert await b.peek(CMD) == 0x4002
    assert (await b.peek(ERRSTAT) & 1) != 0
    await b.write(CTRL, 0)
    await b.write(CMD, 0x66)
    assert (await b.peek(ERRSTAT) & 3) == 3
    await b.write(TXDATA, 0xA6)
    await b.write(TXDATA, 0x39)
    await b.wait_idle()
    assert frames(b.trace)[0]["bits"] == bits(2, 8) + bits(0xA6, 8) + bits(0x39, 8)
    assert (await b.peek(RIS) & 1) != 0

    # A command held off by TXSTART can be aborted without asserting CS.
    await b.write(ERRSTAT, 0x3F)
    await b.write(RIS, 0x0D)
    await b.write(CTRL, 1)
    await b.write(FIFOCTL, 3 << 16)
    await b.write(LEN, 1)
    b.trace = []
    await b.write(CMD, 0x405A)
    for _ in range(12):
        await b.tick()
    assert (await b.peek(STATUS) & 1) != 0
    assert int(dut.cs_n_o.value) == 1
    await b.write(CTRL, 0x101)
    await b.wait_idle()
    assert len(frames(b.trace)) == 0
    assert (await b.peek(RIS) & 8) != 0
    assert (await b.peek(RIS) & 1) == 0

    # NOSTALL turns an empty byte fetch into an error and an abort.
    await b.write(RIS, 0x0D)
    await b.write(FIFOCTL, 0)
    await b.write(CTRL, 5)
    await b.write(LEN, 1)
    await b.write(CMD, 0x4002)
    await b.wait_idle()
    assert (await b.peek(ERRSTAT) & 0x10) != 0
    assert (await b.peek(RIS) & 8) != 0
    assert await b.peek(REMAIN) == 1


@cocotb.test()
async def rx_overrun_abort(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(CTRL, 5)
    await b.write(CLKDIV, 3)
    await b.write(CSTIME, 0)
    await b.write(LEN, 9)
    dut.miso_i.value = 1
    for _ in range(4):
        await b.tick()
    await b.write(CMD, 0x03)
    await b.wait_idle()
    assert (await b.peek(ERRSTAT) & 0x20) != 0
    assert (await b.peek(RIS) & 8) != 0
    assert ((await b.peek(STATUS) >> 20) & 15) == 8
    assert await b.peek(REMAIN) == 1
    for _ in range(8):
        assert await b.read(RXDATA) == 0xFF


@cocotb.test()
async def polling_success_and_timeout(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(CTRL, 1)
    await b.write(CLKDIV, 2)
    await b.write(CSTIME, 0)
    await b.write(LEN, 0)
    await b.write(POLLCFG, (2 << 16) | (7 << 8) | 0x35)
    await b.write(POLLTIME, (1 << 16) | (1 << 8))
    dut.miso_i.value = 0
    b.trace = []
    await b.write(CMD, 0x8006)
    await b.wait_idle()
    fs = frames(b.trace)
    assert len(fs) == 2
    assert fs[0]["bits"] == bits(0x06, 8)
    assert fs[1]["bits"] == bits(0x35, 8) + [0] * 8
    pollstat = await b.peek(POLLSTAT)
    assert pollstat == 0x00000100
    assert (await b.peek(STATUS) & 0x80) != 0
    assert (await b.peek(RIS) & 0x0D) == 1
    assert ((await b.peek(STATUS) >> 20) & 15) == 0

    await b.write(RIS, 0x0D)
    await b.write(POLLTIME, (2 << 16) | (1 << 8))
    dut.miso_i.value = 1
    for _ in range(4):
        await b.tick()
    b.trace = []
    await b.write(CMD, 0x8006)
    await b.wait_idle()
    fs = frames(b.trace)
    assert len(fs) == 3
    assert fs[0]["bits"] == bits(0x06, 8)
    for frame in fs[1:]:
        assert frame["bits"] == bits(0x35, 8) + [0] * 8
    assert await b.peek(POLLSTAT) == 0x000002FF
    assert (await b.peek(STATUS) & 0x80) != 0
    assert (await b.peek(RIS) & 0x0D) == 4
    assert await b.peek(ERRSTAT) == 0
