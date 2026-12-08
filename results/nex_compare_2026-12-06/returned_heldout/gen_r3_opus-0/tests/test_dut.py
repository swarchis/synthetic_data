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
    dut.cap_i.value = 0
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


@cocotb.test()
async def registers_events_and_capture(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    for address, value in ((0, 0), (4, 0), (8, 0), (12, 0), (16, 0),
                           (20, 0), (24, 0), (28, 0), (32, 0), (36, 0xffffffff),
                           (40, 0), (44, 0), (48, 0), (52, 0), (56, 0), (60, 0)):
        assert await read(dut, address) == value
    for address, value, mask in ((4, 0xffffffff, 0x33), (8, 0xffffffff, 0x3ff),
                                  (32, 0x12345678, 0xffff), (36, 0xa5a56969, 0xffffffff),
                                  (40, 0x1234, 0xff), (44, 0x12345678, 0xffffffff)):
        await write(dut, address, value)
        assert await read(dut, address + 0x1003) == value & mask
    await write(dut, 4, 0)
    await write(dut, 12, 0x3ff)
    await write(dut, 8, 5)
    await write(dut, 16, 5)
    assert (await read(dut, 12)) & 15 == 5
    await ClockCycles(dut.PCLK, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 12, 1)
    assert (await read(dut, 12)) & 15 == 4
    await write(dut, 12, 4)
    await ClockCycles(dut.PCLK, 2)
    assert int(dut.IRQ.value) == 0
    await write(dut, 20, 1)
    await write(dut, 28, 0x12345678)
    await write(dut, 16, 1)
    await write(dut, 28, 0x2468ace0)
    await write(dut, 16, 1)
    assert (await read(dut, 12)) & 0x11 == 0x11
    assert await read(dut, 44) == 0x2468ace0
    assert not (await read(dut, 12) & 1)
    assert (await read(dut, 12)) & 0x10


@cocotb.test()
async def force_output_and_polarity(dut):
    await start(dut)
    # OCM=101 forces active, channel 0 enabled in compare mode.
    await write(dut, 20, 5 << 2)
    await write(dut, 24, 1)
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.pwm_o.value) & 1
    await write(dut, 24, 3)
    assert not (int(dut.pwm_o.value) & 1)
    await write(dut, 24, 0)
    assert not (int(dut.pwm_o.value) & 1)


async def count_window(dut, control, cycles):
    # Keep the control write in APB setup until the desired disable edge.
    await write(dut, 0, control | 1)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 0
    dut.PWDATA.value = control
    for unused in range(cycles - 1):
        await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


@cocotb.test()
async def counting_modes_and_one_pulse(dut):
    await start(dut)
    await write(dut, 36, 4)
    await write(dut, 28, 0)
    await count_window(dut, 0, 7)
    assert await read(dut, 28) == 2
    await write(dut, 0, 0x10)
    await write(dut, 28, 2)
    await count_window(dut, 0x10, 7)
    assert await read(dut, 28) == 0
    await write(dut, 0, 0x20)
    await write(dut, 16, 0x100)
    await count_window(dut, 0x20, 5)
    assert await read(dut, 28) == 3
    assert (await read(dut, 60)) & 0x100
    await count_window(dut, 0x20, 3)
    assert await read(dut, 28) == 0
    await count_window(dut, 0x20, 2)
    assert await read(dut, 28) == 2
    assert not (await read(dut, 60) & 0x100)
    await write(dut, 0, 0)
    await write(dut, 36, 3)
    await write(dut, 16, 0x100)
    await write(dut, 12, 0x100)
    await write(dut, 0, 9)
    await ClockCycles(dut.PCLK, 12)
    assert not (await read(dut, 0) & 1)
    assert await read(dut, 28) == 0
    assert (await read(dut, 12)) & 0x100


@cocotb.test()
async def filtered_pin_capture_prescaler(dut):
    await start(dut)
    await write(dut, 20, 0x33)
    await write(dut, 24, 1)
    await write(dut, 28, 0x1234)
    dut.cap_i.value = 1
    await ClockCycles(dut.PCLK, 1)
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 0
    await ClockCycles(dut.PCLK, 12)
    assert not (await read(dut, 12) & 1)
    dut.cap_i.value = 1
    await ClockCycles(dut.PCLK, 12)
    assert not (await read(dut, 12) & 1)
    dut.cap_i.value = 0
    await ClockCycles(dut.PCLK, 12)
    await write(dut, 28, 0x5678)
    dut.cap_i.value = 1
    await ClockCycles(dut.PCLK, 12)
    assert (await read(dut, 12)) & 1
    assert await read(dut, 44) == 0x5678
    assert not (await read(dut, 12) & 1)


@cocotb.test()
async def pwm_compare_and_trigger_start(dut):
    await start(dut)
    await write(dut, 44, 3)
    await write(dut, 28, 2)
    await write(dut, 20, 6 << 2)
    await write(dut, 24, 1)
    await ClockCycles(dut.PCLK, 4)
    assert int(dut.pwm_o.value) & 1
    await write(dut, 28, 3)
    await ClockCycles(dut.PCLK, 4)
    assert not (int(dut.pwm_o.value) & 1)
    await write(dut, 20, 7 << 2)
    await ClockCycles(dut.PCLK, 4)
    assert int(dut.pwm_o.value) & 1
    await write(dut, 4, 3)
    assert not (await read(dut, 0) & 1)
    await write(dut, 16, 0x200)
    assert (await read(dut, 0)) & 1
    assert (await read(dut, 12)) & 0x200


@cocotb.test()
async def prescaler_preload_and_update_disable(dut):
    await start(dut)
    await write(dut, 32, 2)
    await write(dut, 16, 0x100)
    await count_window(dut, 0, 9)
    assert await read(dut, 28) == 3
    await write(dut, 32, 0)
    await count_window(dut, 0, 6)
    assert await read(dut, 28) == 5
    await write(dut, 16, 0x100)
    await count_window(dut, 0, 4)
    assert await read(dut, 28) == 4
    await write(dut, 32, 2)
    await write(dut, 0, 2)
    await write(dut, 16, 0x100)
    await count_window(dut, 2, 4)
    assert await read(dut, 28) == 4


@cocotb.test()
async def repetition_and_gated_clock(dut):
    await start(dut)
    await write(dut, 36, 1)
    await write(dut, 40, 2)
    await write(dut, 16, 0x100)
    await write(dut, 12, 0x100)
    await count_window(dut, 0, 5)
    assert await read(dut, 28) == 1
    assert not (await read(dut, 12) & 0x100)
    await count_window(dut, 0, 1)
    assert await read(dut, 28) == 0
    assert (await read(dut, 12)) & 0x100
    await write(dut, 36, 0xffffffff)
    await write(dut, 28, 10)
    await write(dut, 4, 2)
    await write(dut, 0, 1)
    await ClockCycles(dut.PCLK, 10)
    assert await read(dut, 28) == 10
    dut.cap_i.value = 1
    await ClockCycles(dut.PCLK, 12)
    dut.cap_i.value = 0
    await ClockCycles(dut.PCLK, 10)
    stopped = await read(dut, 28)
    assert stopped > 10
    await ClockCycles(dut.PCLK, 10)
    assert await read(dut, 28) == stopped


@cocotb.test()
async def autoreload_preload_requires_update(dut):
    await start(dut)
    await write(dut, 0, 0x40)
    await write(dut, 36, 2)
    await write(dut, 16, 0x100)
    await write(dut, 36, 5)
    await count_window(dut, 0x40, 4)
    assert await read(dut, 28) == 1
    await write(dut, 16, 0x100)
    await count_window(dut, 0x40, 4)
    assert await read(dut, 28) == 4
