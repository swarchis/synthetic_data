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
async def register_map_flags_and_capture_fifo(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    for address, value in ((0, 0), (4, 0), (8, 0), (12, 0), (16, 0),
                           (20, 0), (24, 0), (28, 0xffffffff), (32, 0),
                           (36, 0), (40, 0), (44, 0), (48, 0), (64, 0)):
        assert await read(dut, address) == value
    for address, value, mask in ((8, 0xffffffff, 0x7fff), (24, 0x12345678, 0xffff),
                                  (28, 0xa5a56969, 0xffffffff), (32, 0x1234, 0xff),
                                  (40, 0xffffffff, 0x7ff), (64, 0x12345678, 0xffffffff)):
        await write(dut, address, value)
        assert await read(dut, address + 0x1003) == value & mask
    await write(dut, 4, 0x7fff)
    await write(dut, 8, 0xf)
    await write(dut, 16, 5)
    assert await read(dut, 4) & 15 == 5
    assert await read(dut, 12) & 15 == 5
    await ClockCycles(dut.PCLK, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 4, 1)
    assert await read(dut, 4) & 15 == 4
    await write(dut, 4, 4)
    await ClockCycles(dut.PCLK, 2)
    assert int(dut.IRQ.value) == 0
    # Capture four distinct software snapshots, then verify FIFO order and overcapture.
    await write(dut, 48, 2)
    for value in (11, 22, 33, 44, 55):
        await write(dut, 20, value)
        await write(dut, 16, 1)
    assert await read(dut, 4) & 0x10
    for value in (11, 22, 33, 44):
        assert await read(dut, 64) == value
    assert not (await read(dut, 4) & 1)


@cocotb.test()
async def software_break_and_write_once_lock(dut):
    await start(dut)
    await write(dut, 44, 8)
    assert await read(dut, 44) & 8
    await write(dut, 16, 0x400)
    assert (await read(dut, 4)) & 0x400
    assert not (await read(dut, 44) & 8)
    await write(dut, 4, 0x400)
    await write(dut, 44, 0x100)
    assert await read(dut, 44) & 0x300 == 0x100
    await write(dut, 44, 0x200)
    assert await read(dut, 44) & 0x300 == 0x100
    assert await read(dut, 4) & 0x4000


async def count_window(dut, control, cycles):
    # Setup begins immediately after the enabling write; disable at edge N.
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
    await write(dut, 28, 4)
    await write(dut, 20, 0)
    await count_window(dut, 0, 7)
    assert await read(dut, 20) == 2
    await write(dut, 0, 4)
    await write(dut, 20, 2)
    await count_window(dut, 4, 7)
    assert await read(dut, 20) == 0
    await write(dut, 0, 0)
    await write(dut, 0, 8)
    await write(dut, 16, 0x100)
    await count_window(dut, 8, 5)
    assert await read(dut, 20) == 3
    assert (await read(dut, 0)) & 4
    await count_window(dut, 8, 3)
    assert await read(dut, 20) == 0
    await count_window(dut, 8, 2)
    assert await read(dut, 20) == 2
    assert not (await read(dut, 0) & 4)
    await write(dut, 0, 0)
    await write(dut, 28, 3)
    await write(dut, 16, 0x100)
    await write(dut, 4, 0x100)
    await write(dut, 0, 3)
    await ClockCycles(dut.PCLK, 12)
    assert not (await read(dut, 0) & 1)
    assert await read(dut, 20) == 0
    assert (await read(dut, 4)) & 0x100


@cocotb.test()
async def pin_capture_fifo_overwrite(dut):
    await start(dut)
    await write(dut, 48, 0x101003)
    for value in (11, 22, 33, 44, 55):
        await write(dut, 20, value)
        dut.cap_i.value = 1
        await ClockCycles(dut.PCLK, 8)
        dut.cap_i.value = 0
        await ClockCycles(dut.PCLK, 8)
    assert (await read(dut, 80)) & 0x17 == 0x14
    assert (await read(dut, 4)) & 0x11 == 0x11
    for value in (22, 33, 44, 55):
        assert await read(dut, 64) == value
    assert not (await read(dut, 4) & 1)


@cocotb.test()
async def external_clock_and_armed_output_load(dut):
    await start(dut)
    await write(dut, 40, 5)
    await write(dut, 20, 7)
    await write(dut, 0, 1)
    await ClockCycles(dut.PCLK, 8)
    assert await read(dut, 20) == 7
    await write(dut, 16, 0x200)
    assert await read(dut, 20) == 8
    assert (await read(dut, 4)) & 0x200
    await write(dut, 0, 0xc00)
    await write(dut, 44, 8)
    await write(dut, 48, 0x51)
    await ClockCycles(dut.PCLK, 5)
    assert not (int(dut.pwm_o.value) & 1)
    await write(dut, 16, 0x100)
    await ClockCycles(dut.PCLK, 5)
    assert not (int(dut.pwm_o.value) & 1)
    await write(dut, 0, 0x1c00)
    await write(dut, 16, 0x100)
    await ClockCycles(dut.PCLK, 5)
    assert int(dut.pwm_o.value) & 1
    assert not (await read(dut, 0) & 0x1000)


@cocotb.test()
async def prescaler_preload_and_update_disable(dut):
    await start(dut)
    await write(dut, 24, 2)
    await write(dut, 16, 0x100)
    await count_window(dut, 0, 9)
    assert await read(dut, 20) == 3
    await write(dut, 24, 0)
    await count_window(dut, 0, 6)
    assert await read(dut, 20) == 5
    await write(dut, 16, 0x100)
    await count_window(dut, 0, 4)
    assert await read(dut, 20) == 4
    await write(dut, 24, 2)
    await write(dut, 0, 0x40)
    await write(dut, 16, 0x100)
    await count_window(dut, 0x40, 4)
    assert await read(dut, 20) == 4


@cocotb.test()
async def repetition_and_gated_clock(dut):
    await start(dut)
    await write(dut, 28, 1)
    await write(dut, 32, 2)
    await write(dut, 16, 0x100)
    await write(dut, 4, 0x100)
    await count_window(dut, 0, 5)
    assert await read(dut, 20) == 1
    assert not (await read(dut, 4) & 0x100)
    await count_window(dut, 0, 1)
    assert await read(dut, 20) == 0
    assert (await read(dut, 4)) & 0x100
    await write(dut, 28, 0xffffffff)
    await write(dut, 20, 10)
    await write(dut, 40, 2)
    await write(dut, 0, 1)
    await ClockCycles(dut.PCLK, 10)
    assert await read(dut, 20) == 10
    dut.cap_i.value = 1
    await ClockCycles(dut.PCLK, 12)
    dut.cap_i.value = 0
    await ClockCycles(dut.PCLK, 10)
    stopped = await read(dut, 20)
    assert stopped > 10
    await ClockCycles(dut.PCLK, 10)
    assert await read(dut, 20) == stopped


@cocotb.test()
async def encoder_quadrature_forward_and_reverse(dut):
    await start(dut)
    await write(dut, 20, 10)
    await write(dut, 40, 6)
    await write(dut, 0, 1)
    for pins in (1, 3, 2, 0):
        dut.cap_i.value = pins
        await ClockCycles(dut.PCLK, 8)
    assert await read(dut, 20) == 14
    for pins in (2, 3):
        dut.cap_i.value = pins
        await ClockCycles(dut.PCLK, 8)
    assert await read(dut, 20) == 12
    assert (await read(dut, 0)) & 4
    assert (await read(dut, 4)) & 0x1000


@cocotb.test()
async def paired_outputs_and_watchdog_break(dut):
    await start(dut)
    await write(dut, 44, 8)
    await write(dut, 52, 0x41)
    await write(dut, 48, 0x151)
    await ClockCycles(dut.PCLK, 5)
    assert not (int(dut.pwm_o.value) & 1)
    await write(dut, 48, 0x251)
    await ClockCycles(dut.PCLK, 5)
    assert int(dut.pwm_o.value) & 1
    await write(dut, 48, 0x351)
    await ClockCycles(dut.PCLK, 5)
    assert int(dut.pwm_o.value) & 1
    await write(dut, 52, 0x51)
    await ClockCycles(dut.PCLK, 5)
    assert not (int(dut.pwm_o.value) & 1)
    await write(dut, 44, (1 << 21) | 8)
    await write(dut, 84, (2 << 3) | (2 << 1) | 1)
    await ClockCycles(dut.PCLK, 10)
    assert (await read(dut, 4)) & 0x2400 == 0x2400
    assert not (await read(dut, 44) & 8)
    await write(dut, 84, 0)
    await write(dut, 4, 0x2400)
    assert not (await read(dut, 4) & 0x2400)


@cocotb.test()
async def deadtime_and_break_off_state_delay(dut):
    await start(dut)
    # Three-cycle dead time, idle high, and force-high compare output.
    await write(dut, 44, (3 << 10) | 0x18)
    await write(dut, 48, 0x51)
    assert not (int(dut.pwm_o.value) & 1)
    for unused in range(4):
        await FallingEdge(dut.PCLK)
        assert not (int(dut.pwm_o.value) & 1)
    await FallingEdge(dut.PCLK)
    assert int(dut.pwm_o.value) & 1
    await write(dut, 16, 0x400)
    for unused in range(3):
        await FallingEdge(dut.PCLK)
        assert not (int(dut.pwm_o.value) & 1)
    await FallingEdge(dut.PCLK)
    assert int(dut.pwm_o.value) & 1
    assert (await read(dut, 4)) & 0x400
