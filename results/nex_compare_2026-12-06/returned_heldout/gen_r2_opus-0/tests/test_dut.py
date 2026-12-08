import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, address, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = address
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def read(dut, address):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = address
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def capture(dut):
    selected = False
    old = 0
    bits = []
    for unused in range(2000):
        await FallingEdge(dut.PCLK)
        if int(dut.cs_n_o.value) == 0:
            selected = True
            new = int(dut.sck_o.value)
            if new and not old:
                bits.append(int(dut.mosi_o.value))
            old = new
        elif selected:
            return bits
    assert False, "SPI frame timeout"


def binary(value, width):
    return [(value >> index) & 1 for index in range(width - 1, -1, -1)]


@cocotb.test()
async def registers_errors_and_fifo(dut):
    await start(dut)
    for address, value in ((0, 0), (4, 4), (8, 0x30101), (12, 0), (16, 0),
                           (20, 0), (24, 0), (28, 0), (32, 0x28),
                           (36, 0x1000000), (40, 0), (44, 0), (48, 0),
                           (52, 0), (56, 0x53460102)):
        assert await read(dut, address) == value
    for address, value, mask in ((4, 0x1a5, 0xff), (8, 0xffffffff, 0xf0f0f),
                                  (12, 0x12345678, 0x3f3ff), (16, 0x12345678, 0xffffffff),
                                  (20, 0x12345678, 0xffff), (36, 0xffffffff, 0xffffff0f),
                                  (44, 0xff, 7)):
        await write(dut, address, value)
        assert await read(dut, address + 0x1003) == value & mask
    await write(dut, 12, 0x8000009f)
    assert (await read(dut, 52)) & 8
    await read(dut, 28)
    assert (await read(dut, 52)) & 2
    for value in range(9):
        await write(dut, 24, value)
    assert (await read(dut, 52)) & 1
    assert (await read(dut, 32) >> 8) & 15 == 8
    await write(dut, 52, 11)
    assert await read(dut, 52) == 0
    await write(dut, 0, 0x100)
    assert (await read(dut, 32) >> 8) & 15 == 0


@cocotb.test()
async def command_address_and_payload(dut):
    await start(dut)
    await write(dut, 4, 1)
    await write(dut, 8, 0)
    await write(dut, 0, 1)
    await write(dut, 16, 0x12345678)
    await write(dut, 20, 2)
    await write(dut, 24, 0xa5)
    await write(dut, 24, 0x3c)
    task = cocotb.start_soon(capture(dut))
    await write(dut, 12, 0x80000000 | 0x10000 | 0x100 | 2)
    bits = await task
    assert bits == binary(2, 8) + binary(0x345678, 24) + binary(0xa5, 8) + binary(0x3c, 8)
    assert (await read(dut, 48)) & 1
    assert (await read(dut, 32) >> 16) == 2


async def wait_status(dut, mask, value):
    for unused in range(1200):
        status = await read(dut, 32)
        if status & mask == value:
            return status
    assert False, "status wait timed out"


@cocotb.test()
async def polling_match_and_timeout(dut):
    await start(dut)
    dut.miso_i.value = 1
    await write(dut, 4, 1)
    await write(dut, 8, 0)
    await write(dut, 0, 1)
    await write(dut, 36, 0x0200 | 0x0a)
    await write(dut, 12, 0x80020005)
    await wait_status(dut, 1, 0)
    assert await read(dut, 40) == 0x01ff
    assert (await read(dut, 48)) & 5 == 1
    await write(dut, 48, 5)
    await write(dut, 36, 0x0200 | 2)
    await write(dut, 12, 0x80020005)
    await wait_status(dut, 1, 0)
    assert await read(dut, 40) == 0x02ff
    assert (await read(dut, 48)) & 5 == 4
    assert (await read(dut, 32) >> 16) == 2


@cocotb.test()
async def transmit_fifo_wait_and_resume(dut):
    await start(dut)
    await write(dut, 4, 1)
    await write(dut, 8, 0)
    await write(dut, 0, 1)
    await write(dut, 20, 2)
    task = cocotb.start_soon(capture(dut))
    await write(dut, 12, 0x80010002)
    await wait_status(dut, 2, 2)
    assert int(dut.cs_n_o.value) == 0
    await write(dut, 24, 0xa5)
    await wait_status(dut, 2, 2)
    await write(dut, 24, 0x3c)
    assert await task == binary(2, 8) + binary(0xa5, 8) + binary(0x3c, 8)
    assert (await read(dut, 32) >> 16) == 2
    assert (await read(dut, 48)) & 1


@cocotb.test()
async def receive_fifo_full_wait_and_resume(dut):
    await start(dut)
    dut.miso_i.value = 1
    await write(dut, 4, 1)
    await write(dut, 8, 0)
    await write(dut, 0, 1)
    await write(dut, 20, 9)
    await write(dut, 12, 0x80000003)
    status = await wait_status(dut, 2, 2)
    assert (status >> 12) & 15 == 8
    assert int(dut.cs_n_o.value) == 0
    assert await read(dut, 28) == 0xff
    await wait_status(dut, 1, 0)
    assert (await read(dut, 32) >> 12) & 15 == 8
    for unused in range(8):
        assert await read(dut, 28) == 0xff


async def timed_frame(dut):
    trace = []
    for unused in range(3000):
        await FallingEdge(dut.PCLK)
        if int(dut.cs_n_o.value) == 0:
            trace.append((int(dut.sck_o.value), int(dut.mosi_o.value)))
        elif trace:
            return trace
    assert False, "timed SPI frame did not complete"


@cocotb.test()
async def mode3_frame_setup_hold_and_dummy(dut):
    await start(dut)
    await write(dut, 4, 2)
    await write(dut, 8, (4 << 16) | (2 << 8) | 3)
    await write(dut, 16, 0x12345678)
    await write(dut, 0, 3)
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.sck_o.value) == 1
    task = cocotb.start_soon(timed_frame(dut))
    await write(dut, 12, 0x80000000 | (5 << 12) | (2 << 8) | 0x9f)
    trace = await task
    bits = binary(0x9f, 8) + binary(0x12345678, 32) + [0] * 5
    half = 3
    first = 4 * half
    assert len(trace) == first + 2 * half * len(bits) + 3 * half
    for cycle, sample in enumerate(trace):
        if cycle < first or cycle >= first + 2 * half * len(bits):
            assert sample[0] == 1, (cycle, sample)
        else:
            cell = cycle - first
            bit = cell // (2 * half)
            assert sample[0] == int(cell % (2 * half) >= half), (cycle, sample)
            assert sample[1] == bits[bit], (cycle, bit, sample)
    assert (await read(dut, 48)) & 1


@cocotb.test()
async def abort_paused_frame_flushes_fifos(dut):
    await start(dut)
    await write(dut, 4, 1)
    await write(dut, 8, 0)
    await write(dut, 0, 1)
    dut.miso_i.value = 1
    await write(dut, 20, 1)
    await write(dut, 12, 0x80000003)
    await wait_status(dut, 1, 0)
    assert (await read(dut, 32) >> 12) & 15 == 1
    await write(dut, 48, 1)
    await write(dut, 20, 2)
    await write(dut, 12, 0x80010002)
    await wait_status(dut, 2, 2)
    assert int(dut.cs_n_o.value) == 0
    await write(dut, 0, 0x401)
    await wait_status(dut, 1, 0)
    assert int(dut.cs_n_o.value) == 1
    assert (await read(dut, 52)) & 0x10
    assert (await read(dut, 48)) & 1 == 0
    assert (await read(dut, 32) >> 8) & 0xff == 0
