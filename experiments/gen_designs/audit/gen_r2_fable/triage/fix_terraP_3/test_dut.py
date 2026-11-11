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


async def tick(dut):
    """Advance one complete PCLK cycle and return outputs just after its edge."""
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(1, unit="ns")
    result = (
        int(dut.cs_n_o.value),
        int(dut.sck_o.value),
        int(dut.mosi_o.value),
        int(dut.IRQ.value),
    )
    assert int(dut.PREADY.value) == 1
    await Timer(4, unit="ns")
    dut.PCLK.value = 0
    await Timer(1, unit="ns")
    return result


async def reset(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    await Timer(2, unit="ns")
    await tick(dut)
    await tick(dut)
    dut.PRESETn.value = 1
    await Timer(1, unit="ns")


async def write(dut, address, value):
    dut.PADDR.value = address
    dut.PWDATA.value = value
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await tick(dut)
    dut.PENABLE.value = 1
    result = await tick(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    return result


async def peek(dut, address):
    """Combinational read with no APB transfer or FIFO side effect."""
    dut.PADDR.value = address
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def read(dut, address):
    dut.PADDR.value = address
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await tick(dut)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await tick(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def wait_state(dut, state, limit=10000):
    dut.PADDR.value = STATUS
    await Timer(1, unit="ns")
    for _ in range(limit):
        status = int(dut.PRDATA.value)
        if (status >> 8) & 7 == state:
            return status
        await tick(dut)
    assert False, "frame engine did not reach requested state"


async def wait_done(dut, limit=20000):
    dut.PADDR.value = STATUS
    await Timer(1, unit="ns")
    for _ in range(limit):
        status = int(dut.PRDATA.value)
        if not (status & 1):
            return status
        await tick(dut)
    assert False, "operation did not finish"


def bits(value, width):
    return [(value >> i) & 1 for i in range(width - 1, -1, -1)]


@cocotb.test()
async def registers_and_apb(dut):
    await reset(dut)
    defaults = {
        CTRL: 0,
        STATUS: 0x05000000,
        CLKDIV: 3,
        CSTIME: 0x00030101,
        CMD: 0,
        ADDR: 0,
        LEN: 0,
        REMAIN: 0,
        TXDATA: 0,
        RXDATA: 0,
        FIFOCTL: 0,
        ERRSTAT: 0,
        POLLCFG: 0x00100005,
        POLLTIME: 0x0000000F,
        POLLSTAT: 0,
        WRENOP: 6,
        IE: 0,
        RIS: 0x10,
        MIS: 0,
    }
    for address in defaults:
        assert await peek(dut, address) == defaults[address], hex(address)
        assert await peek(dut, address | 0xA5B00003) == defaults[address]

    for address in (0x4C, 0x80, 0xFFC):
        await write(dut, address, 0xFFFFFFFF)
        assert await peek(dut, address) == 0

    fields = (
        (CLKDIV, 0x000003FF),
        (CSTIME, 0x00FF0F0F),
        (ADDR, 0xFFFFFFFF),
        (LEN, 0x0000FFFF),
        (FIFOCTL, 0x000F0F0F),
        (POLLCFG, 0x00FF07FF),
        (POLLTIME, 0xFFFF01FF),
        (WRENOP, 0x000000FF),
        (IE, 0x0000003F),
    )
    for address, mask in fields:
        await write(dut, address | 0xFED00003, 0xFFFFFFFF)
        assert await peek(dut, address) == mask, hex(address)
        await write(dut, address, 0xA5963C5A)
        assert await peek(dut, address) == (0xA5963C5A & mask), hex(address)

    await write(dut, CTRL, 0xFFFFF807)
    assert await peek(dut, CTRL) == 7

    # Setup without PENABLE is not a write.
    dut.PADDR.value = ADDR
    dut.PWDATA.value = 0x12345678
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await tick(dut)
    await tick(dut)
    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    assert await peek(dut, ADDR) == 0xA5963C5A

    # Reset is asynchronous, including the serial pins.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, STATUS) == 0x05000000
    assert await peek(dut, CLKDIV) == 3


@cocotb.test()
async def fifo_errors_and_interrupts(dut):
    await reset(dut)
    assert await peek(dut, RIS) == 0x10

    # IRQ is registered, unlike MIS.
    result = await write(dut, IE, 0x10)
    assert result[3] == 0
    assert await peek(dut, MIS) == 0x10
    assert (await tick(dut))[3] == 1
    result = await write(dut, TXDATA, 0xA0)
    assert result[3] == 1
    assert await peek(dut, RIS) == 0
    assert (await tick(dut))[3] == 0

    for value in range(1, 8):
        await write(dut, TXDATA, 0xA0 + value)
    status = await peek(dut, STATUS)
    assert (status >> 16) & 15 == 8
    assert status & (1 << 25)
    assert not status & (1 << 24)
    await write(dut, TXDATA, 0x55)
    assert await peek(dut, ERRSTAT) == 4
    assert await peek(dut, RIS) & 2

    # Reading RXDATA combinationally or in a setup cycle has no side effect.
    assert await peek(dut, RXDATA) == 0
    assert await peek(dut, ERRSTAT) == 4
    assert await read(dut, RXDATA) == 0
    assert await peek(dut, ERRSTAT) == 0x0C

    await write(dut, ERRSTAT, 4)
    assert await peek(dut, ERRSTAT) == 8
    await write(dut, RIS, 0x3F)
    assert await peek(dut, RIS) & 2
    await write(dut, ERRSTAT, 8)
    assert await peek(dut, ERRSTAT) == 0

    await write(dut, FIFOCTL, 8)
    assert await peek(dut, RIS) & 0x10
    await write(dut, CTRL, 0x200)
    assert await peek(dut, CTRL) == 0
    status = await peek(dut, STATUS)
    assert (status >> 16) & 15 == 0
    assert status & (1 << 24)
    assert not status & (1 << 25)


@cocotb.test()
async def exact_frame_timing_and_contents(dut):
    # Each tuple: polarity, divider, setup, hold, address length,
    # dummy clocks, direction, data bytes.
    cases = (
        (0, 0, 0, 0, 0, 0, 0, []),
        (1, 1, 2, 3, 1, 5, 1, [0x96, 0x31, 0xE7]),
        (0, 2, 1, 0, 2, 3, 1, [0x00, 0xFF]),
        (1, 0, 0, 1, 3, 7, 0, []),
        (0, 1, 3, 2, 0, 1, 0, [0, 0]),
    )
    address = 0xA1B2C3D4
    opcode = 0xA6

    for cpol, div, setup, hold, addrlen, dummy, direction, data in cases:
        await reset(dut)
        await write(dut, CLKDIV, div)
        await write(dut, CSTIME, (4 << 16) | (hold << 8) | setup)
        await write(dut, ADDR, address)
        await write(dut, LEN, len(data))
        for value in data if direction else []:
            await write(dut, TXDATA, value)
        await write(dut, CTRL, 1 | (cpol << 1))
        command = opcode | (addrlen << 8) | (dummy << 10) | (direction << 14)
        await write(dut, CMD, command)
        assert await peek(dut, CMD) == command

        serial = bits(opcode, 8)
        if addrlen == 1:
            serial += bits(address & 0xFFFFFF, 24)
        elif addrlen == 2:
            serial += bits(address, 32)
        serial += [0] * dummy
        if direction:
            for value in data:
                serial += bits(value, 8)
        else:
            serial += [0] * (8 * len(data))

        expected = [(0, cpol, 0)] * (setup + 1)
        for bit in serial:
            expected += [(0, 0, bit)] * (div + 1)
            expected += [(0, 1, bit)] * (div + 1)
        expected += [(0, cpol, 0)] * (hold + 1)
        expected += [(1, cpol, 0)]

        for index, wanted in enumerate(expected):
            got = (await tick(dut))[:3]
            assert got == wanted, (
                "frame mismatch case %s cycle %d: got %s expected %s"
                % (str((cpol, div, setup, hold, addrlen, dummy, direction)),
                   index, str(got), str(wanted))
            )

        status = await peek(dut, STATUS)
        assert not (status & 1)
        assert await peek(dut, REMAIN) == 0
        assert not (await peek(dut, RIS) & 1)
        await tick(dut)
        assert await peek(dut, RIS) & 1
        assert await peek(dut, ERRSTAT) == 0


@cocotb.test()
async def start_gate_busy_and_abort(dut):
    await reset(dut)
    await write(dut, CMD, 0x55)
    assert await peek(dut, CMD) == 0
    assert await peek(dut, ERRSTAT) == 2
    await write(dut, ERRSTAT, 0x3F)

    await write(dut, CLKDIV, 0)
    await write(dut, CSTIME, 0)
    await write(dut, FIFOCTL, 3 << 16)
    await write(dut, LEN, 2)
    await write(dut, CTRL, 1)
    await write(dut, CMD, 0x4002)
    for _ in range(12):
        pins = await tick(dut)
        assert pins[0] == 1
    status = await peek(dut, STATUS)
    assert status & 1
    assert (status >> 8) & 7 == 0

    # EN does not abort an active operation; a rejected command can set both
    # CMDBUSY and CMDDIS on the same edge.
    await write(dut, CTRL, 0)
    await write(dut, CMD, 0x12345)
    assert await peek(dut, CMD) == 0x4002
    assert await peek(dut, ERRSTAT) & 3 == 3
    assert (await peek(dut, STATUS)) & 1

    # Abort while the frame is still blocked by TXSTART.
    await write(dut, CTRL, 0x100)
    await wait_done(dut)
    await tick(dut)
    assert await peek(dut, RIS) & 8
    assert not (await peek(dut, RIS) & 1)
    assert int(dut.cs_n_o.value) == 1


@cocotb.test()
async def tx_stall_resume_and_nostall(dut):
    await reset(dut)
    await write(dut, CLKDIV, 0)
    await write(dut, CSTIME, 0)
    await write(dut, LEN, 2)
    await write(dut, CTRL, 1)
    await write(dut, CMD, 0x4002)
    status = await wait_state(dut, 4)
    assert status & 2
    assert await peek(dut, REMAIN) == 2
    for _ in range(10):
        pins = await tick(dut)
        assert pins[:3] == (0, 0, 0)
    assert await peek(dut, ERRSTAT) == 0

    await write(dut, TXDATA, 0xA5)
    await tick(dut)
    await wait_state(dut, 4)
    assert await peek(dut, REMAIN) == 1
    await write(dut, TXDATA, 0x3C)
    await wait_done(dut)
    await tick(dut)
    assert await peek(dut, REMAIN) == 0
    assert await peek(dut, RIS) & 1
    assert await peek(dut, ERRSTAT) == 0

    await reset(dut)
    await write(dut, CLKDIV, 0)
    await write(dut, CSTIME, 0)
    await write(dut, LEN, 1)
    await write(dut, CTRL, 5)
    await write(dut, CMD, 0x4002)
    await wait_done(dut)
    await tick(dut)
    assert await peek(dut, ERRSTAT) & 0x10
    assert await peek(dut, RIS) & 8
    assert not (await peek(dut, RIS) & 1)
    assert await peek(dut, REMAIN) == 1


@cocotb.test()
async def rx_fifo_stall_and_overrun(dut):
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, CLKDIV, 2)
    await write(dut, CSTIME, 0)
    await write(dut, LEN, 10)
    await write(dut, CTRL, 1)
    await write(dut, CMD, 0x03)
    status = await wait_state(dut, 5)
    assert (status >> 20) & 15 == 8
    assert status & (1 << 27)
    assert await peek(dut, REMAIN) == 2
    assert await peek(dut, RXDATA) == 0xFF
    for _ in range(8):
        assert (await tick(dut))[:3] == (0, 0, 0)
    assert await peek(dut, ERRSTAT) == 0

    assert await read(dut, RXDATA) == 0xFF
    # The next byte can be stored only after the pop edge.
    await tick(dut)
    await wait_state(dut, 5)
    assert await peek(dut, REMAIN) == 1
    assert await read(dut, RXDATA) == 0xFF
    await wait_done(dut)
    await tick(dut)
    assert await peek(dut, REMAIN) == 0
    assert (await peek(dut, STATUS) >> 20) & 15 == 8
    for _ in range(8):
        assert await read(dut, RXDATA) == 0xFF
    assert await peek(dut, RXDATA) == 0
    assert (await peek(dut, STATUS)) & (1 << 26)
    assert await peek(dut, ERRSTAT) == 0

    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, CLKDIV, 2)
    await write(dut, CSTIME, 0)
    await write(dut, LEN, 9)
    await write(dut, CTRL, 5)
    await write(dut, CMD, 0x03)
    await wait_done(dut)
    await tick(dut)
    assert await peek(dut, ERRSTAT) & 0x20
    assert await peek(dut, RIS) & 8
    assert await peek(dut, REMAIN) == 1
    assert (await peek(dut, STATUS) >> 20) & 15 == 8


@cocotb.test()
async def automatic_frames_and_polling(dut):
    await reset(dut)
    dut.miso_i.value = 0
    await write(dut, CLKDIV, 2)
    await write(dut, CSTIME, 0x00020000)
    await write(dut, WRENOP, 0x50)
    await write(dut, POLLCFG, 0x00020035)
    await write(dut, POLLTIME, 0)
    await write(dut, CTRL, 1)
    await write(dut, CMD, 0x1809F)

    frames = []
    current = []
    previous_cs = 1
    previous_sck = 0
    for _ in range(5000):
        cs, sck, mosi, _ = await tick(dut)
        if previous_cs == 1 and cs == 0:
            current = []
        if cs == 0 and previous_sck == 0 and sck == 1:
            current.append(mosi)
        if previous_cs == 0 and cs == 1:
            frames.append(current)
        previous_cs = cs
        previous_sck = sck
        if len(frames) == 3:
            break
    assert len(frames) == 3
    assert frames[0] == bits(0x50, 8)
    assert frames[1] == bits(0x9F, 8)
    assert frames[2] == bits(0x35, 8) + [0] * 8
    await wait_done(dut)
    await tick(dut)
    pollstat = await peek(dut, POLLSTAT)
    assert pollstat & 0xFFFF == 0x0100
    assert await peek(dut, RIS) & 1
    assert not (await peek(dut, RIS) & 4)
    assert (await peek(dut, STATUS) >> 20) & 15 == 0

    # Poll-count timeout: two busy status responses exhaust the counter.
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, CLKDIV, 2)
    await write(dut, CSTIME, 0)
    await write(dut, POLLCFG, 0x00000305)
    await write(dut, POLLTIME, (2 << 16) | (1 << 8))
    await write(dut, CTRL, 1)
    await write(dut, CMD, 0x8006)
    await wait_done(dut)
    await tick(dut)
    pollstat = await peek(dut, POLLSTAT)
    assert pollstat & 0xFF == 0xFF
    assert (pollstat >> 8) & 0xFF == 2
    assert pollstat >> 16 == 0
    assert (await peek(dut, STATUS)) & 0x80
    ris = await peek(dut, RIS)
    assert ris & 4
    assert not (ris & 1)
    assert await peek(dut, ERRSTAT) == 0
