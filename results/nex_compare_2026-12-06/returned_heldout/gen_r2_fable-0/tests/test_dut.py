import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, Timer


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
    for address, value in ((0, 0), (4, 0x05000000), (8, 3), (12, 0x30101),
                           (16, 0), (20, 0), (24, 0), (28, 0), (40, 0),
                           (44, 0), (48, 0x100005), (52, 15), (60, 6),
                           (64, 0), (68, 0x10), (72, 0)):
        assert await read(dut, address) == value
    for address, value, mask in ((8, 0xa5a5, 0x3ff), (12, 0xffffffff, 0xff0f0f),
                                  (20, 0x12345678, 0xffffffff), (24, 0x12345678, 0xffff),
                                  (40, 0xabcdef, 0xf0f0f), (60, 0x9a5, 0xff), (64, 0xff, 0x3f)):
        await write(dut, address, value)
        assert await read(dut, address + 0x1003) == value & mask
    await write(dut, 16, 0x9f)
    assert (await read(dut, 44)) & 2
    await read(dut, 36)
    assert (await read(dut, 44)) & 8
    for value in range(9):
        await write(dut, 32, value)
    assert (await read(dut, 44)) & 4
    assert (await read(dut, 4) >> 16) & 15 == 8
    await write(dut, 44, 14)
    assert await read(dut, 44) == 0
    await write(dut, 0, 0x200)
    assert (await read(dut, 4) >> 16) & 15 == 0


@cocotb.test()
async def command_address_and_payload(dut):
    await start(dut)
    await write(dut, 8, 1)
    await write(dut, 12, 0)
    await write(dut, 0, 1)
    await write(dut, 20, 0x12345678)
    await write(dut, 24, 2)
    await write(dut, 32, 0xa5)
    await write(dut, 32, 0x3c)
    task = cocotb.start_soon(capture(dut))
    await write(dut, 16, 0x02 | 0x100 | 0x4000)
    bits = await task
    assert bits == binary(2, 8) + binary(0x345678, 24) + binary(0xa5, 8) + binary(0x3c, 8)
    await ClockCycles(dut.PCLK, 4)
    assert (await read(dut, 68)) & 1
    assert await read(dut, 28) == 0


async def wait_status(dut, mask, value):
    for unused in range(1200):
        status = await read(dut, 4)
        if status & mask == value:
            return status
    assert False, "status wait timed out"


@cocotb.test()
async def polling_success_and_evaluation_timeout(dut):
    await start(dut)
    await write(dut, 8, 1)
    await write(dut, 12, 0)
    await write(dut, 0, 1)
    await write(dut, 48, 0x05)
    await write(dut, 52, 0x00020100)
    await write(dut, 16, 0x8000 | 0x9f)
    await wait_status(dut, 1, 0)
    await ClockCycles(dut.PCLK, 3)
    assert (await read(dut, 56)) & 0xffff == 0x0100
    assert (await read(dut, 68)) & 5 == 1
    await write(dut, 68, 5)
    dut.miso_i.value = 1
    await ClockCycles(dut.PCLK, 5)
    await write(dut, 16, 0x8000 | 0x9f)
    await wait_status(dut, 1, 0)
    await ClockCycles(dut.PCLK, 3)
    assert (await read(dut, 56)) & 0xffff == 0x02ff
    assert (await read(dut, 4)) & 0x80
    assert (await read(dut, 68)) & 5 == 4


@cocotb.test()
async def fifo_backpressure_and_no_stall_abort(dut):
    await start(dut)
    await write(dut, 8, 1)
    await write(dut, 12, 0)
    await write(dut, 40, 0)
    await write(dut, 0, 1)
    await write(dut, 24, 2)
    task = cocotb.start_soon(capture(dut))
    await write(dut, 16, 0x4002)
    await wait_status(dut, 0x700, 0x400)
    assert int(dut.cs_n_o.value) == 0
    assert await read(dut, 28) == 2
    await write(dut, 32, 0xa5)
    await wait_status(dut, 0x700, 0x400)
    await write(dut, 32, 0x3c)
    assert await task == binary(2, 8) + binary(0xa5, 8) + binary(0x3c, 8)
    await wait_status(dut, 1, 0)
    assert await read(dut, 28) == 0
    await write(dut, 0, 5)
    await write(dut, 24, 1)
    await write(dut, 16, 0x4002)
    await wait_status(dut, 1, 0)
    await ClockCycles(dut.PCLK, 3)
    assert (await read(dut, 44)) & 0x10
    assert (await read(dut, 68)) & 8


@cocotb.test()
async def receive_full_wait_and_resume(dut):
    await start(dut)
    dut.miso_i.value = 1
    await write(dut, 8, 1)
    await write(dut, 12, 0)
    await write(dut, 0, 1)
    await write(dut, 24, 9)
    await write(dut, 16, 3)
    status = await wait_status(dut, 0x700, 0x500)
    assert (status >> 20) & 15 == 8
    assert int(dut.cs_n_o.value) == 0
    assert await read(dut, 36) == 0xff
    await wait_status(dut, 1, 0)
    assert (await read(dut, 4) >> 20) & 15 == 8
    for unused in range(8):
        assert await read(dut, 36) == 0xff


async def timed_frames(dut, count):
    frames = []
    trace = []
    gaps = []
    gap = 0
    for unused in range(3000):
        await FallingEdge(dut.PCLK)
        if int(dut.cs_n_o.value) == 0:
            if frames and not trace:
                gaps.append(gap)
            trace.append((int(dut.sck_o.value), int(dut.mosi_o.value)))
        elif trace:
            frames.append(trace)
            trace = []
            gap = 1
            if len(frames) == count:
                return frames, gaps
        elif frames:
            gap += 1
    assert False, "timed SPI frames did not complete"


def check_mode3_frame(trace, bits, setup, half, hold):
    # SETUP and HOLD timers last N+1 PCLK cycles; each bit has two halves.
    first = setup + 1
    assert len(trace) == first + 2 * half * len(bits) + hold + 1
    for cycle, sample in enumerate(trace):
        if cycle < first or cycle >= first + 2 * half * len(bits):
            assert sample[0] == 1, (cycle, sample)
        else:
            cell = cycle - first
            bit = cell // (2 * half)
            assert sample[0] == int(cell % (2 * half) >= half), (cycle, sample)
            assert sample[1] == bits[bit], (cycle, bit, sample)


@cocotb.test()
async def mode3_wren_setup_hold_and_dummy(dut):
    await start(dut)
    await write(dut, 8, 2)
    await write(dut, 12, (7 << 16) | (2 << 8) | 3)
    await write(dut, 60, 0xa6)
    await write(dut, 20, 0x12345678)
    await write(dut, 0, 3)
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.sck_o.value) == 1
    task = cocotb.start_soon(timed_frames(dut, 2))
    await write(dut, 16, 0x10000 | (5 << 10) | (2 << 8) | 0x9f)
    frames, gaps = await task
    assert gaps == [8]
    check_mode3_frame(frames[0], binary(0xa6, 8), 3, 3, 2)
    check_mode3_frame(frames[1], binary(0x9f, 8) + binary(0x12345678, 32) + [0] * 5, 3, 3, 2)
    await wait_status(dut, 1, 0)
    await ClockCycles(dut.PCLK, 3)
    assert (await read(dut, 68)) & 1


@cocotb.test()
async def abort_wait_keeps_tx_fifo_and_reset_clears_it(dut):
    await start(dut)
    await write(dut, 8, 1)
    await write(dut, 12, 0)
    await write(dut, 40, 3 << 16)
    await write(dut, 0, 1)
    await write(dut, 24, 1)
    await write(dut, 32, 0xa5)
    await write(dut, 16, 0x4002)
    assert (await read(dut, 4)) & 1
    assert int(dut.cs_n_o.value) == 1
    await write(dut, 0, 0x103)
    await wait_status(dut, 1, 0)
    await ClockCycles(dut.PCLK, 3)
    assert (await read(dut, 68)) & 8
    assert (await read(dut, 4) >> 16) & 15 == 1
    await FallingEdge(dut.PCLK)
    assert int(dut.sck_o.value) == 1
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert (await read(dut, 4) >> 16) & 15 == 0
