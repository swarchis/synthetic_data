"""Self-contained black-box tests for the opus SPI target specification."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
CTRL = 0x00
FMT = 0x04
STAT = 0x08
CMD = 0x0c
TXDATA = 0x10
RXDATA = 0x14
UPAT = 0x18
WMARK = 0x1c
TOCFG = 0x20
RIS = 0x24
IER = 0x28
MIS = 0x2c
ERRSTAT = 0x30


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
    if count is None:
        count = nbits
    idle = (mode >> 1) & 1
    await select(dut, mode)
    if outgoing is None:
        assert int(dut.miso_oe.value) == 0
        assert int(dut.miso_o.value) == 0
    else:
        assert int(dut.miso_oe.value) == 1
        if mode & 1:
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
async def registers_apb_and_async_reset(dut):
    await start(dut)
    for addr, expected in [(CTRL, 0), (FMT, 0), (STAT, 0), (CMD, 0),
                           (TXDATA, 0), (RXDATA, 0), (UPAT, 0xffffffff),
                           (WMARK, 0), (TOCFG, 0), (RIS, 2), (IER, 0),
                           (MIS, 0), (ERRSTAT, 0), (0x34, 0)]:
        assert await apb_read(dut, addr) == expected, (addr, expected)
    assert int(dut.PREADY.value) == 1
    await apb_write(dut, UPAT, 0x13579bdf)
    assert await apb_read(dut, 0x1234501b) == 0x13579bdf
    await apb_write(dut, WMARK, 0xffffffff)
    assert await apb_read(dut, WMARK) == 0x33
    await apb_write(dut, TOCFG, 0xffffffff)
    assert await apb_read(dut, TOCFG) == 0x7ff
    await apb_write(dut, IER, 0xffffffff)
    assert await apb_read(dut, IER) == 0x7f
    await apb_write(dut, FMT, 0x22)
    await apb_write(dut, FMT, 0x133)
    assert await apb_read(dut, FMT) == 0x123
    await apb_write(dut, 0x34, 0xffffffff)
    assert await apb_read(dut, 0x34) == 0
    # This map decodes bits 11:2, not just the low byte.
    assert await apb_read(dut, 0x118) == 0
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = UPAT
    dut.PWDATA.value = 0
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await RisingEdge(dut.PCLK)
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    await RisingEdge(dut.PCLK)
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x13579bdf
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0xffffffff
    assert int(dut.IRQ.value) == 0
    assert int(dut.miso_o.value) == 0 and int(dut.miso_oe.value) == 0
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def fifo_watermarks_and_irq(dut):
    await start(dut)
    assert await apb_read(dut, RIS) == 2
    await apb_write(dut, IER, 2)
    assert await apb_read(dut, MIS) == 2
    assert int(dut.IRQ.value) == 1
    for i in range(4):
        await apb_write(dut, TXDATA, 0x11111111 * (i + 1))
        assert (await apb_read(dut, STAT) >> 4) & 7 == i + 1
    assert not (await apb_read(dut, RIS) & 2)
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, TXDATA, 0xdeadbeef)
    assert (await apb_read(dut, STAT) >> 4) & 7 == 4
    assert await apb_read(dut, RXDATA) == 0
    assert await apb_read(dut, ERRSTAT) == 0
    await apb_write(dut, WMARK, 0x30)
    assert not (await apb_read(dut, RIS) & 2)
    await apb_write(dut, CMD, 1)
    assert (await apb_read(dut, STAT) >> 4) & 7 == 0
    assert (await apb_read(dut, RIS) & 2) != 0
    await apb_write(dut, RIS, 3)
    assert (await apb_read(dut, RIS) & 2) != 0


@cocotb.test()
async def all_modes_lengths_and_orders(dut):
    await start(dut)
    for mode in range(4):
        for size, nbits in [(0, 8), (1, 16), (2, 32)]:
            for lsb in range(2):
                fmt = mode | (size << 4) | (lsb << 8)
                mask = (1 << nbits) - 1
                incoming = 0x96a53c71 & mask
                outgoing = 0xd369a50e & mask
                await apb_write(dut, CTRL, 3)
                await apb_write(dut, FMT, fmt)
                await apb_write(dut, CMD, 3)
                await apb_write(dut, RIS, 0x7c)
                await apb_write(dut, TXDATA, outgoing)
                await exchange(dut, mode, nbits, lsb, incoming, outgoing)
                flags = await apb_read(dut, RIS)
                assert flags & 0x40, (mode, nbits, lsb, flags)
                assert not (flags & 0x1c), (mode, nbits, lsb, flags)
                status = await apb_read(dut, STAT)
                assert (status >> 4) & 7 == 0
                assert (status >> 8) & 7 == 1
                assert await apb_read(dut, RXDATA) == incoming, (mode, nbits, lsb)


@cocotb.test()
async def abort_overflow_and_counter_clear(dut):
    await start(dut)
    await apb_write(dut, CTRL, 1)
    await apb_write(dut, WMARK, 2)
    await exchange(dut, 0, 8, 0, 0xa0, count=3)
    assert (await apb_read(dut, RIS) & 0x50) == 0x50
    assert await apb_read(dut, ERRSTAT) == 3 << 16
    assert (await apb_read(dut, STAT) >> 8) & 7 == 0
    await exchange(dut, 0, 8, 0, 0xd8, count=5)
    assert await apb_read(dut, ERRSTAT) == 3 << 16
    await apb_write(dut, RIS, 0x10)
    await exchange(dut, 0, 8, 0, 0xc0, count=2)
    assert await apb_read(dut, ERRSTAT) == 2 << 16
    await apb_write(dut, RIS, 0x7c)
    for value in [0x12, 0x34, 0x56, 0x78, 0x9a, 0xbc]:
        await exchange(dut, 0, 8, 0, value)
    assert (await apb_read(dut, STAT) >> 8) & 7 == 4
    assert (await apb_read(dut, RIS) & 5) == 5
    assert (await apb_read(dut, ERRSTAT) & 15) == 2
    for value in [0x12, 0x34, 0x56, 0x78]:
        assert await apb_read(dut, RXDATA) == value
    assert not (await apb_read(dut, RIS) & 1)
    assert (await apb_read(dut, RIS) & 4) != 0
    await apb_write(dut, RIS, 4)
    assert not (await apb_read(dut, RIS) & 4)
    assert (await apb_read(dut, ERRSTAT) & 15) == 0


@cocotb.test()
async def transmit_commit_fill_and_flush(dut):
    await start(dut)
    await apb_write(dut, CTRL, 3)
    await apb_write(dut, UPAT, 0x96)
    await select(dut, 0)
    # A copied underrun pattern is not committed without a sample.
    await deselect(dut)
    assert not (await apb_read(dut, RIS) & 8)
    assert (await apb_read(dut, ERRSTAT) >> 8) & 15 == 0
    await exchange(dut, 0, 8, 0, 0x39, 0x96)
    assert (await apb_read(dut, RIS) & 8) != 0
    assert (await apb_read(dut, ERRSTAT) >> 8) & 15 == 1
    await exchange(dut, 0, 8, 0, 0x12, 0x96)
    assert (await apb_read(dut, ERRSTAT) >> 8) & 15 == 2
    await apb_write(dut, RIS, 8)
    assert (await apb_read(dut, ERRSTAT) >> 8) & 15 == 0
    await apb_write(dut, CMD, 3)
    await apb_write(dut, TXDATA, 0x81)
    await select(dut, 0)
    assert (await apb_read(dut, STAT) >> 4) & 7 == 1
    await deselect(dut)
    assert (await apb_read(dut, STAT) >> 4) & 7 == 1
    await select(dut, 0)
    assert int(dut.miso_o.value) == 1
    await apb_write(dut, CMD, 1)
    # Flush discards the queue but not the already copied output bit.
    assert int(dut.miso_o.value) == 1
    dut.mosi_i.value = 1
    dut.sck_i.value = 1
    await pause()
    assert (await apb_read(dut, STAT) >> 4) & 7 == 0
    await deselect(dut)
    assert not (await apb_read(dut, RIS) & 8)


@cocotb.test()
async def disable_and_receive_timeout(dut):
    await start(dut)
    await apb_write(dut, CTRL, 1)
    await select(dut, 0)
    dut.mosi_i.value = 1
    dut.sck_i.value = 1
    await pause()
    await apb_write(dut, CTRL, 0)
    await ClockCycles(dut.PCLK, 3)
    assert not (await apb_read(dut, STAT) & 1)
    await deselect(dut)
    assert not (await apb_read(dut, RIS) & 0x50)
    assert (await apb_read(dut, STAT) >> 8) & 7 == 0
    await apb_write(dut, CTRL, 1)
    await apb_write(dut, TOCFG, 3 | (2 << 8))
    await exchange(dut, 0, 8, 0, 0x69)
    await ClockCycles(dut.PCLK, 20)
    assert (await apb_read(dut, RIS) & 0x60) == 0x60
    await apb_write(dut, RIS, 0x20)
    # Done state prevents repeated timeout until its running condition ends.
    await ClockCycles(dut.PCLK, 20)
    assert not (await apb_read(dut, RIS) & 0x20)
    assert await apb_read(dut, RXDATA) == 0x69


@cocotb.test()
async def continuous_fifo_stream(dut):
    await start(dut)
    await apb_write(dut, CTRL, 3)
    sent = [0x81, 0x36, 0xc4, 0x59]
    received = [0x47, 0x92, 0xe1, 0x2d]
    for word in sent:
        await apb_write(dut, TXDATA, word)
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
    assert not (await apb_read(dut, RIS) & 0x1c)
    for word in received:
        assert await apb_read(dut, RXDATA) == word
