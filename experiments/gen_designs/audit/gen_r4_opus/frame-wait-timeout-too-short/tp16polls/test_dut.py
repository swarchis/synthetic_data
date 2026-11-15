import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


CLK_NS = 10
FAST_BTR = 0x1241  # Q=2, PROP=2, PS1=2, PS2=2


async def start(dut, rx=1):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = rx
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def read(dut, addr):
    # PRDATA is combinational and does not require an APB read transfer.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def expect(dut, addr, value):
    got = await read(dut, addr)
    assert got == value, (
        "address " + hex(addr) + ": got " + hex(got) +
        ", expected " + hex(value)
    )


async def wait_tx_done(dut, base):
    for _n in range(6000):
        status = await read(dut, base + 0x08)
        if not (status & 1):
            cocotb.log.info("AUDIT polls %d (original limit 1200)" % _n)
            return
    assert False, "transmit request did not complete"


async def set_tx(dut, base, ident, dlc, data0, data1):
    await write(dut, base + 0x30, ident)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3C, data1)


async def check_front(dut, base, frame):
    ident, dlc, data0, data1 = frame
    await expect(dut, base + 0x40, ident)
    await expect(dut, base + 0x44, dlc)
    await expect(dut, base + 0x48, data0)
    await expect(dut, base + 0x4C, data1)


@cocotb.test()
async def reset_and_registers(dut):
    await start(dut)
    defaults = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0C: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3C: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4C: 0,
    }
    for base in (0, 0x100):
        for offset in defaults:
            await expect(dut, base + offset, defaults[offset])
    await expect(dut, 0x200, 0x43414E02)
    await expect(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    masks = {
        0x0C: 0x00037FFF,
        0x24: 0x000003FF,
        0x28: 0xFFFFFFFF,
        0x2C: 0xFFFFFFFF,
        0x30: 0x7FFFFFFF,
        0x34: 0x0000000F,
        0x38: 0xFFFFFFFF,
        0x3C: 0xFFFFFFFF,
    }
    rng = Random(0x5184)
    for base in (0, 0x100):
        for offset in masks:
            for unused in range(4):
                value = rng.getrandbits(32)
                # High address bits and the low two bits are ignored.
                alias = 0xA5270000 | (base + offset) | (value & 3)
                await write(dut, alias, value)
                await expect(dut, base + offset, value & masks[offset])
                await expect(dut, alias, value & masks[offset])

    # Read-only, write-only, and unmapped addresses.
    for base in (0, 0x100):
        for offset in (0x08, 0x14, 0x18, 0x1C, 0x40, 0x44, 0x48, 0x4C):
            await write(dut, base + offset, 0xFFFFFFFF)
            await expect(dut, base + offset, 0)
        await expect(dut, base + 0x04, 0)
        for offset in (0x50, 0x54, 0x7C, 0xFC):
            await write(dut, base + offset, 0xFFFFFFFF)
            await expect(dut, base + offset, 0)
    for addr in (0x208, 0x2FC, 0x300, 0x400, 0xFF00):
        await write(dut, addr, 0xFFFFFFFF)
        await expect(dut, addr, 0)
    await write(dut, 0x200, 0)
    await expect(dut, 0x200, 0x43414E02)

    # Setup alone, or an access missing PSEL or PWRITE, cannot write.
    await write(dut, 0x28, 0x12345678)
    for psel, penable, pwrite in ((1, 0, 1), (0, 1, 1), (1, 1, 0)):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = 0x28
        dut.PWDATA.value = 0xDEADBEEF
        dut.PSEL.value = psel
        dut.PENABLE.value = penable
        dut.PWRITE.value = pwrite
        await RisingEdge(dut.PCLK)
    await expect(dut, 0x28, 0x12345678)

    # Asynchronous reset clears the programmed state without waiting for a
    # rising clock edge.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PRESETn.value = 0
    dut.PADDR.value = 0x28
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await expect(dut, 0x00, 1)
    await expect(dut, 0x0C, 0x2281)
    await expect(dut, 0x128, 0)


@cocotb.test()
async def modes_commands_and_buffer_lock(dut):
    # A dominant external bus keeps the channel in integration.
    await start(dut, rx=0)
    await write(dut, 0x0C, FAST_BTR)
    await set_tx(dut, 0, 0x1234567, 7, 0x12345678, 0x87654321)

    await write(dut, 0x04, 1)
    await expect(dut, 0x08, 0)
    await write(dut, 0x00, 0)
    await write(dut, 0x0C, 0xFFFFFFFF)
    await expect(dut, 0x0C, FAST_BTR)
    await write(dut, 0x10, 0x00FF01FF)
    await expect(dut, 0x10, 0)

    # LISTEN and LOOPBACK cannot be changed while out of reset.
    await write(dut, 0x00, 6)
    await expect(dut, 0x00, 0)
    # Entering reset preserves the old mode bits.
    await write(dut, 0x00, 7)
    await expect(dut, 0x00, 1)
    await write(dut, 0x00, 3)
    await expect(dut, 0x00, 3)
    await write(dut, 0x00, 2)
    await write(dut, 0x04, 1)
    status = await read(dut, 0x08)
    assert (status & 1) == 0

    # Re-enter reset and select normal mode.
    await write(dut, 0x00, 1)
    await write(dut, 0x00, 1)
    await write(dut, 0x00, 0)
    await write(dut, 0x04, 3)  # TXREQ and ABORT together
    status = await read(dut, 0x08)
    assert (status & 7) == 1

    await set_tx(dut, 0, 0x7654321, 15, 0xAAAAAAAA, 0x55555555)
    await expect(dut, 0x30, 0x1234567)
    await expect(dut, 0x34, 7)
    await expect(dut, 0x38, 0x12345678)
    await expect(dut, 0x3C, 0x87654321)

    await write(dut, 0x24, 4)
    await write(dut, 0x04, 2)
    # ABORTP is processed at the next edge because TXBUSY is zero.
    await expect(dut, 0x20, 4)
    status = await read(dut, 0x08)
    assert (status & 7) == 0
    await expect(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x20, 0)
    await expect(dut, 0x20, 4)
    await write(dut, 0x20, 4)
    await expect(dut, 0x20, 0)
    await expect(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x38, 0xCAFEBABE)
    await expect(dut, 0x38, 0xCAFEBABE)
    await write(dut, 0x04, 4)  # popping an empty FIFO
    await expect(dut, 0x40, 0)


@cocotb.test()
async def integration_timing(dut):
    await start(dut)
    await write(dut, 0x0C, FAST_BTR)

    # Make the access edge explicitly identifiable as edge L.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0

    # Q=2, TSEG1=4, TSEG2=2: sample points at L+10+14*i.
    for k in range(1, 165):
        if k & 1:
            dut.PADDR.value = 0x1C
        else:
            dut.PADDR.value = 0x08
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        samples = 0 if k < 10 else 1 + (k - 10) // 14
        if k & 1:
            expected_run = samples if samples < 11 else 0
            assert int(dut.PRDATA.value) == expected_run, (
                "integration RUN at edge L+" + str(k)
            )
        else:
            expected_state = 1 if samples < 11 else 2
            assert int(dut.PRDATA.value) == (expected_state << 8), (
                "integration STATE at edge L+" + str(k)
            )
        await FallingEdge(dut.PCLK)


@cocotb.test()
async def error_status_and_interrupts(dut):
    await start(dut)
    await write(dut, 0x24, 0x3FF)
    await write(dut, 0x124, 0x3FF)
    previous = 0
    cases = [
        (95, 0), (96, 0), (127, 0), (128, 0),
        (255, 0), (256, 0), (511, 255), (0, 127),
        (0, 128), (0, 96), (0, 95), (0, 0),
    ]
    for tec, rec in cases:
        await write(dut, 0x20, 0x3FF)
        await write(dut, 0x10, (rec << 16) | tec | 0xFE00)
        await expect(dut, 0x10, (rec << 16) | tec)
        ew = int(tec >= 96 or rec >= 96)
        ep = int((tec >= 128 or rec >= 128) and tec < 256)
        bo = int(tec >= 256)
        flags = (ew << 4) | (ep << 5) | (bo << 6)
        status = await read(dut, 0x08)
        assert status == flags
        changed = ((previous ^ flags) >> 4) << 6
        await expect(dut, 0x20, changed)
        await expect(dut, 0x204, int(changed != 0))
        assert int(dut.IRQ.value) == int(changed != 0)
        previous = flags

    # Independent channel interrupt requests and masks.
    await write(dut, 0x110, 96)
    await expect(dut, 0x120, 0x40)
    await expect(dut, 0x204, 2)
    await write(dut, 0x10, 128)
    await expect(dut, 0x20, 0xC0)
    await expect(dut, 0x204, 3)
    await write(dut, 0x24, 0)
    await expect(dut, 0x204, 2)
    await write(dut, 0x120, 0x40)
    await expect(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x24, 0x80)
    await expect(dut, 0x204, 1)
    await write(dut, 0x20, 0x80)
    await expect(dut, 0x20, 0x40)
    await expect(dut, 0x204, 0)


@cocotb.test()
async def bus_off_recovery(dut):
    await start(dut)
    # Q=1, nominal bit = 7 clocks.
    await write(dut, 0x0C, 0x1240)
    await write(dut, 0x10, (130 << 16) | 300)
    await write(dut, 0x00, 0)
    status = await read(dut, 0x08)
    assert ((status >> 8) & 15) == 9
    assert (status & 0x70) == 0x50
    await ClockCycles(dut.PCLK, 11000)
    await expect(dut, 0x10, 0)
    status = await read(dut, 0x08)
    assert ((status >> 8) & 15) == 2
    assert (status & 0x70) == 0
    await expect(dut, 0x1C, 0)


@cocotb.test()
async def loopback_fifo_filter_and_overrun(dut):
    await start(dut)
    await write(dut, 0x0C, FAST_BTR)
    await write(dut, 0x2C, 0xFFFFFFFF)
    await write(dut, 0x24, 0x3FF)
    await write(dut, 0x00, 5)
    await write(dut, 0x00, 4)

    # Expected data words already include zero padding beyond the DLC.
    frames = [
        ((0x123 << 18), 0, 0, 0),
        ((0x456 << 18), 3, 0x00332211, 0),
        (0x40000000 | (0x321 << 18) | 0x23456,
         8, 0x89ABCDEF, 0x01234567),
        (0x20000000 | (0x77 << 18), 6, 0, 0),
        ((0x555 << 18), 15, 0xA1B2C3D4, 0xE5F60718),
    ]
    source = [
        (0xDEADBEEF, 0x12345678),
        (0x44332211, 0x88776655),
        (0x89ABCDEF, 0x01234567),
        (0xFFFFFFFF, 0xFFFFFFFF),
        (0xA1B2C3D4, 0xE5F60718),
    ]
    for index in range(len(frames)):
        ident, dlc, unused0, unused1 = frames[index]
        data0, data1 = source[index]
        await write(dut, 0x20, 0x3FF)
        await set_tx(dut, 0, ident, dlc, data0, data1)
        await write(dut, 0x04, 1)
        await wait_tx_done(dut, 0)
        assert int(dut.can0_tx_o.value) == 1
        expected_irq = 3 if index < 4 else 0xA
        await expect(dut, 0x20, expected_irq)
        status = await read(dut, 0x08)
        assert ((status >> 12) & 7) == min(index + 1, 4)
        await check_front(dut, 0, frames[0])

    # FIFO survives entry to reset; popping preserves order.
    await write(dut, 0x00, 1)
    for index in range(4):
        await check_front(dut, 0, frames[index])
        status = await read(dut, 0x08)
        assert ((status >> 12) & 7) == 4 - index
        await write(dut, 0x04, 4)
    await check_front(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x04, 4)

    # Exact-match filtering: first reject, then accept the same frame.
    await write(dut, 0x2C, 0)
    await write(dut, 0x28, frames[1][0] ^ 1)
    await write(dut, 0x00, 4)
    await write(dut, 0x20, 0x3FF)
    await set_tx(dut, 0, frames[1][0], 3, 0x44332211, 0x88776655)
    await write(dut, 0x04, 1)
    await wait_tx_done(dut, 0)
    await expect(dut, 0x20, 2)
    status = await read(dut, 0x08)
    assert ((status >> 12) & 7) == 0

    await write(dut, 0x28, frames[1][0])
    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x04, 1)
    await wait_tx_done(dut, 0)
    await expect(dut, 0x20, 3)
    await check_front(dut, 0, frames[1])


@cocotb.test()
async def shared_bus_transmit_and_receive(dut):
    await start(dut)
    for base in (0, 0x100):
        await write(dut, base + 0x0C, FAST_BTR)
        await write(dut, base + 0x2C, 0xFFFFFFFF)
        await write(dut, base + 0x24, 0x3FF)
        await write(dut, base + 0x00, 0)
    await ClockCycles(dut.PCLK, 300)

    frame = ((0x2A5 << 18), 5, 0x67452301, 0x00000089)
    await set_tx(dut, 0, frame[0], frame[1], 0x67452301, 0xABCDEF89)
    await write(dut, 0x04, 1)
    await wait_tx_done(dut, 0)
    await expect(dut, 0x20, 2)
    await expect(dut, 0x120, 1)
    await expect(dut, 0x204, 3)
    await check_front(dut, 0x100, frame)
    status = await read(dut, 0x108)
    assert ((status >> 12) & 7) == 1
    await expect(dut, 0x10, 0)
    await expect(dut, 0x110, 0)

    await write(dut, 0x104, 4)
    await check_front(dut, 0x100, (0, 0, 0, 0))
    await write(dut, 0x20, 2)
    await write(dut, 0x120, 1)
    await expect(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
