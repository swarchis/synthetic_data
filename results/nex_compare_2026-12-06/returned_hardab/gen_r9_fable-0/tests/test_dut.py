"""Black-box checks for the fable SPI target specification."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
CTRL = 0x00
STAT = 0x04
TXD = 0x08
RXD = 0x0c
FILL = 0x10
IDLECFG = 0x14
FIFOC = 0x18
IFLG = 0x1c
IEN = 0x20
IPEND = 0x24
ABTCAP = 0x28


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.sck_i.value = 0
    dut.cs_n_i.value = 1
    dut.mosi_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 4)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await ClockCycles(dut.PCLK, 5)


async def apb_write(dut, addr, data):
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


async def apb_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def pause():
    # Six PCLK cycles per pin level, safely exceeding the four-cycle minimum.
    await Timer(60, unit="ns")


async def select(dut, mode):
    dut.cs_n_i.value = 1
    dut.sck_i.value = (mode >> 1) & 1
    await pause()
    dut.cs_n_i.value = 0
    await pause()


async def deselect(dut):
    dut.cs_n_i.value = 1
    await pause()


async def exchange(dut, mode, nbits, lsb, incoming, outgoing=None, count=None):
    """One transaction; optionally end early after count receive samples."""
    if count is None:
        count = nbits
    idle = (mode >> 1) & 1
    await select(dut, mode)
    if outgoing is not None:
        assert int(dut.miso_oe.value) == 1, "MISO must be enabled"
    else:
        assert int(dut.miso_oe.value) == 0, "unarmed transaction drives MISO"
        assert int(dut.miso_o.value) == 0
    for j in range(count):
        bit = j if lsb else nbits - 1 - j
        dut.mosi_i.value = (incoming >> bit) & 1
        dut.sck_i.value = 1 - idle
        await pause()
        if mode & 1:
            dut.sck_i.value = idle
            await pause()
        if outgoing is not None:
            expected = (outgoing >> bit) & 1
            assert int(dut.miso_o.value) == expected, (mode, nbits, lsb, j, expected)
        if not (mode & 1) and j + 1 < count:
            dut.sck_i.value = idle
            await pause()
    await deselect(dut)
    assert int(dut.miso_oe.value) == 0
    assert int(dut.miso_o.value) == 0


@cocotb.test()
async def registers_and_reset(dut):
    await start(dut)
    for addr, expected in [(CTRL, 0), (STAT, 0), (TXD, 0), (FILL, 0xffffffff),
                           (IDLECFG, 0), (FIFOC, 0), (IFLG, 2), (IEN, 0),
                           (IPEND, 0), (ABTCAP, 0), (0x2c, 0)]:
        assert await apb_read(dut, addr) == expected, (addr, expected)
    assert int(dut.PREADY.value) == 1
    await apb_write(dut, FILL, 0x13579bdf)
    assert await apb_read(dut, 0x12340013) == 0x13579bdf
    await apb_write(dut, IDLECFG, 0xffffffff)
    assert await apb_read(dut, IDLECFG) == 0x7ff
    await apb_write(dut, FIFOC, 0xffffffff)
    assert await apb_read(dut, FIFOC) == 0x330
    await apb_write(dut, IEN, 0xffffffff)
    assert await apb_read(dut, IEN) == 0x1ff
    await apb_write(dut, CTRL, 0x2c)
    assert await apb_read(dut, CTRL) == 0x2c
    await apb_write(dut, CTRL, 0x73)
    assert await apb_read(dut, CTRL) == 0x63
    await apb_write(dut, 0x2c, 0xffffffff)
    assert await apb_read(dut, 0x2c) == 0
    # Setup alone must not perform a write; PRDATA is independent of APB controls.
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = FILL
    dut.PWDATA.value = 0
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await RisingEdge(dut.PCLK)
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x13579bdf
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x13579bdf
    # Asynchronous reset must take effect before another rising edge.
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = FILL
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0xffffffff
    assert int(dut.IRQ.value) == 0
    assert int(dut.miso_o.value) == 0 and int(dut.miso_oe.value) == 0
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def fifo_flags_and_interrupt(dut):
    await start(dut)
    assert await apb_read(dut, IFLG) == 2
    for i in range(4):
        await apb_write(dut, TXD, 0x11111111 * (i + 1))
        assert (await apb_read(dut, STAT) >> 4) & 7 == i + 1
    await apb_write(dut, TXD, 0xdeadbeef)
    assert (await apb_read(dut, STAT) >> 4) & 7 == 4
    assert (await apb_read(dut, IFLG) & 0x80) != 0
    assert await apb_read(dut, RXD) == 0
    assert (await apb_read(dut, IFLG) & 0x180) == 0x180
    await apb_write(dut, IEN, 0x180)
    assert (await apb_read(dut, IPEND) & 0x180) == 0x180
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, IFLG, 0x80)
    assert (await apb_read(dut, IFLG) & 0x180) == 0x100
    await apb_write(dut, IFLG, 0x100)
    assert (await apb_read(dut, IPEND) & 0x180) == 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, FIFOC, 0x31)
    assert (await apb_read(dut, STAT) >> 4) & 7 == 0
    assert await apb_read(dut, FIFOC) == 0x30
    assert (await apb_read(dut, IFLG) & 2) == 2
    await apb_write(dut, IFLG, 3)
    assert (await apb_read(dut, IFLG) & 2) == 2


@cocotb.test()
async def all_modes_lengths_and_bit_orders(dut):
    await start(dut)
    for mode in range(4):
        for wlen, nbits in [(0, 8), (1, 16), (2, 32)]:
            for lsb in range(2):
                config = 3 | (mode << 2) | (wlen << 4) | (lsb << 6)
                mask = (1 << nbits) - 1
                incoming = 0x96a53c71 & mask
                outgoing = 0xd369a50e & mask
                await apb_write(dut, CTRL, config)
                await apb_write(dut, FIFOC, 3)
                await apb_write(dut, IFLG, 0x1fc)
                await apb_write(dut, TXD, outgoing)
                await exchange(dut, mode, nbits, lsb, incoming, outgoing)
                flags = await apb_read(dut, IFLG)
                assert flags & 0x40, (mode, nbits, lsb, flags)
                assert not (flags & 0x1c), (mode, nbits, lsb, flags)
                status = await apb_read(dut, STAT)
                assert (status >> 4) & 7 == 0
                assert (status >> 8) & 7 == 1
                assert await apb_read(dut, RXD) == incoming, (mode, nbits, lsb)


@cocotb.test()
async def abort_overflow_and_watermarks(dut):
    await start(dut)
    await apb_write(dut, CTRL, 1)
    await apb_write(dut, FIFOC, 0x200)
    await exchange(dut, 0, 8, 0, 0xa0, count=3)
    assert (await apb_read(dut, IFLG) & 0x50) == 0x50
    assert await apb_read(dut, ABTCAP) == 0x103
    await exchange(dut, 0, 8, 0, 0xd8, count=5)
    assert await apb_read(dut, ABTCAP) == 0x203
    assert not (await apb_read(dut, IFLG) & 1)
    assert await apb_read(dut, RXD) == 5
    assert await apb_read(dut, RXD) == 27
    await apb_write(dut, IFLG, 0x10)
    await exchange(dut, 0, 8, 0, 0xc0, count=2)
    assert await apb_read(dut, ABTCAP) == 0x102
    assert await apb_read(dut, RXD) == 3
    await apb_write(dut, FIFOC, 3)
    await apb_write(dut, IFLG, 0x1fc)
    for value in [0x12, 0x34, 0x56, 0x78, 0x9a]:
        await exchange(dut, 0, 8, 0, value)
    assert (await apb_read(dut, STAT) >> 8) & 7 == 4
    assert (await apb_read(dut, IFLG) & 5) == 5
    for value in [0x12, 0x34, 0x56, 0x78]:
        assert await apb_read(dut, RXD) == value
    assert not (await apb_read(dut, IFLG) & 1)
    assert (await apb_read(dut, IFLG) & 4) != 0
    await apb_write(dut, IFLG, 4)
    assert not (await apb_read(dut, IFLG) & 4)


@cocotb.test()
async def fill_lock_disable_and_timeout(dut):
    await start(dut)
    await apb_write(dut, FILL, 0x96)
    await apb_write(dut, CTRL, 3)
    await exchange(dut, 0, 8, 0, 0x39, 0x96)
    assert (await apb_read(dut, IFLG) & 8) != 0
    await apb_write(dut, IFLG, 0x1fc)
    await apb_write(dut, FIFOC, 3)
    await apb_write(dut, IDLECFG, 3)
    await select(dut, 0)
    await apb_write(dut, CTRL, 0x77)
    assert await apb_read(dut, CTRL) == 3
    await apb_write(dut, CTRL, 0)
    assert not (await apb_read(dut, STAT) & 1)
    await deselect(dut)
    assert not (await apb_read(dut, IFLG) & 0x50)
    await apb_write(dut, CTRL, 1)
    await select(dut, 0)
    await deselect(dut)
    await ClockCycles(dut.PCLK, 8)
    assert (await apb_read(dut, IFLG) & 0x60) == 0x60
    assert not (await apb_read(dut, STAT) & 0x800)


@cocotb.test()
async def continuous_fifo_stream(dut):
    await start(dut)
    await apb_write(dut, CTRL, 3)
    sent = [0x81, 0x36, 0xc4, 0x59]
    received = [0x47, 0x92, 0xe1, 0x2d]
    for word in sent:
        await apb_write(dut, TXD, word)
    await select(dut, 0)
    for index in range(4):
        for bit in range(7, -1, -1):
            dut.mosi_i.value = (received[index] >> bit) & 1
            dut.sck_i.value = 1
            await pause()
            assert int(dut.miso_o.value) == ((sent[index] >> bit) & 1), (index, bit)
            if index != 3 or bit != 0:
                dut.sck_i.value = 0
                await pause()
    await deselect(dut)
    status = await apb_read(dut, STAT)
    assert (status >> 4) & 7 == 0
    assert (status >> 8) & 7 == 4
    assert not (await apb_read(dut, IFLG) & 0x1c)
    for word in received:
        assert await apb_read(dut, RXD) == word
