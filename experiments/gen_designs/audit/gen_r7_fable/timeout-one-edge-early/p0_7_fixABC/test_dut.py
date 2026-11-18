import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


async def step(dut, addr=0, sel=0, enable=0, write=0, data=0, wire=1):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.ow_i.value = wire
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    return (
        int(dut.PRDATA.value),
        int(dut.ow_oe.value),
        int(dut.ow_o.value),
        int(dut.spu_o.value),
        int(dut.IRQ.value),
        int(dut.PREADY.value),
    )


async def start(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, 10, "ns").start())
    for _ in range(3):
        await step(dut)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()


async def wr(dut, addr, data, wire=1):
    return await step(dut, addr, 1, 1, 1, data, wire)


async def peek(dut, addr, wire=1):
    return (await step(dut, addr, wire=wire))[0]


async def pop(dut):
    value = await peek(dut, 0x30)
    await step(dut, 0x30, 1, 1, 0)
    return value


async def cfg(dut, value):
    await wr(dut, 0x08, value | ((value ^ 15) << 4))


def crc_step(crc, bit):
    return (crc >> 1) ^ (0x8C if ((crc ^ bit) & 1) else 0)


@cocotb.test()
async def registers_fifo_and_interrupts(dut):
    await start(dut)
    defaults = {
        0x00: 0, 0x04: 0x10, 0x08: 0, 0x0C: 0,
        0x10: 0, 0x14: 3, 0x18: 0, 0x1C: 0,
        0x20: 255, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3C: 0x4F574D31,
    }
    for addr, value in defaults.items():
        result = await step(dut, addr)
        assert result[0] == value, (addr, result[0], value)
        assert result[5] == 1
    for addr in (0x40, 0x7C, 0x80, 0xFC):
        await wr(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == 0

    # Setup-only and deselected cycles have no write side effects.
    await step(dut, 0x14, 1, 0, 1, 0x55)
    await step(dut, 0x14, 0, 1, 1, 0x66)
    assert await peek(dut, 0x14) == 3

    for addr, mask in ((0x10, 0x1FFF), (0x14, 0xFF), (0x18, 0xFF),
                       (0x1C, 0xF), (0x20, 0xFF), (0x24, 0x1F)):
        for value in (0, 0xFFFFFFFF, 0xA59635CA, 0x12345678):
            await wr(dut, addr | 0xABCD0003, value)
            assert await peek(dut, addr) == (value & mask)
    await wr(dut, 0x28, 0xFFFFFFFF)
    assert await peek(dut, 0x28) == 0x77
    await wr(dut, 0x28, 0)
    for addr in (0x04, 0x30, 0x34, 0x3C):
        await wr(dut, addr, 0xFFFFFFFF)
    assert await peek(dut, 0x3C) == 0x4F574D31
    assert await peek(dut, 0x34) == 0

    await cfg(dut, 1)
    assert await peek(dut, 0x08) == 1
    await wr(dut, 0x08, 0x11)
    assert await peek(dut, 0x08) == 1
    assert (await peek(dut, 0x0C)) & (1 << 6)
    await wr(dut, 0x0C, 0x1FFF)
    await cfg(dut, 0)

    # Full TX FIFO drops the fifth push; flush clears the level.
    for i in range(5):
        await wr(dut, 0x2C, 0x50 + i)
    status = await peek(dut, 0x04)
    assert ((status >> 12) & 7) == 4
    assert (await peek(dut, 0x0C)) & (1 << 7)
    await wr(dut, 0x28, 0x100)
    assert ((await peek(dut, 0x04)) >> 12) & 7 == 0

    # An empty read access, but not a mere combinational read, underflows.
    await wr(dut, 0x0C, 0x1FFF)
    assert await peek(dut, 0x30) == 0
    assert not ((await peek(dut, 0x0C)) & (1 << 9))
    await step(dut, 0x30, 1, 1, 0)
    assert (await peek(dut, 0x0C)) & (1 << 9)

    # Threshold comparisons are strict and set wins over W1C.
    await wr(dut, 0x0C, 0x1FFF)
    await wr(dut, 0x28, 5)
    await step(dut, 0x0C, 1, 1, 1, 1 << 10)
    assert (await peek(dut, 0x0C)) & (1 << 10)
    await wr(dut, 0x28, 0)
    await wr(dut, 0x0C, 0x1FFF)
    assert await peek(dut, 0x0C) == 0

    # Registered IRQ observes the old IFLAG and IEN at each edge.
    await wr(dut, 0x10, 1 << 6)
    r = await wr(dut, 0x08, 0)
    assert r[4] == 0
    r = await step(dut, 0x0C)
    assert r[0] & (1 << 6)
    assert r[4] == 1
    r = await wr(dut, 0x0C, 1 << 6)
    assert r[4] == 1
    r = await step(dut)
    assert r[4] == 0


@cocotb.test()
async def filter_and_forced_low(dut):
    await start(dut)
    for length in (0, 1, 4, 15):
        await wr(dut, 0x1C, length)
        for _ in range(20):
            await step(dut, 0x04, wire=1)
        # A stable transition first sampled at edge t appears at t+2+FILT.
        for n in range(length + 3):
            status = (await step(dut, 0x04, wire=0))[0]
            assert ((status >> 4) & 1) == (0 if n == length + 2 else 1)
        for n in range(length + 3):
            status = (await step(dut, 0x04, wire=1))[0]
            assert ((status >> 4) & 1) == (1 if n == length + 2 else 0)

    await wr(dut, 0x1C, 0)
    await cfg(dut, 8)
    r = await step(dut, 0x04)
    assert (r[1], r[2]) == (1, 0)
    for _ in range(5):
        r = await step(dut, 0x04)
    assert not (r[0] & 0x10)
    await cfg(dut, 0)
    for _ in range(5):
        r = await step(dut, 0x04)
    assert (r[1], r[2]) == (0, 1)
    assert r[0] & 0x10


@cocotb.test()
async def bit_timing_and_pullups(dut):
    await start(dut)
    old_sbr = 0
    rsr = 0
    for od, div, apu, bit, external_zero in (
        (0, 0, 0, 0, 0), (0, 0, 1, 1, 0),
        (1, 0, 1, 1, 1), (1, 2, 1, 0, 0),
        (1, 2, 0, 1, 0),
    ):
        await wr(dut, 0x14, div)
        await wr(dut, 0x18, div)
        await cfg(dut, od | (apu << 1))
        await wr(dut, 0x0C, 0x1FFF)
        for _ in range(8):
            await step(dut, 0x04)
        a = 4 if od else 6
        sample_tick = 8 if od else 15
        low_ticks = (a if bit else (30 if od else 60))
        total_ticks = ((36 if od else 70) if bit else (40 if od else 70))
        period = div + 1
        r = await wr(dut, 0x00, (bit << 8) | 2)
        assert (r[1], r[2]) == (1, 0)

        # Explicit synchronizer and filter model, initially settled high.
        s1 = s2 = filt = 1
        run = 0
        prev_oe, prev_o = 1, 0
        active_used = False
        active_until = -1
        sample_value = None
        for cycle in range(1, total_ticks * period + 1):
            wire = 0 if external_zero and cycle <= (sample_tick + 1) * period else 1
            bus = wire & (0 if prev_oe and not prev_o else 1)
            old_f = filt
            ns1, ns2 = bus, s1
            if s2 == filt:
                run = 0
            elif run >= 0:
                filt = s2
                run = 0
            else:
                run += 1
            s1, s2 = ns1, ns2

            tick_end = cycle % period == 0
            tick_count = cycle // period
            if tick_end and tick_count == sample_tick:
                sample_value = old_f
                old_sbr = sample_value
                rsr = (rsr >> 1) | (sample_value << 7)
            if (apu and tick_end and low_ticks < tick_count < total_ticks
                    and old_f and not active_used):
                active_used = True
                active_until = cycle + period

            if cycle < low_ticks * period:
                expected_pin = (1, 0)
            elif cycle < total_ticks * period and cycle < active_until:
                expected_pin = (1, 1)
            else:
                expected_pin = (0, 1)

            r = await step(dut, 0x04, wire=wire)
            status = r[0]
            assert (r[1], r[2]) == expected_pin, (od, div, bit, cycle)
            assert ((status >> 4) & 1) == filt
            assert ((status >> 7) & 1) == old_sbr
            assert (status & 1) == (cycle < total_ticks * period)
            assert ((status >> 20) & 7) == (1 if cycle == total_ticks * period else 0)
            prev_oe, prev_o = r[1], r[2]
        assert sample_value == (0 if external_zero or not bit else 1)
        assert await peek(dut, 0x34) == rsr
        assert await peek(dut, 0x38) == 0
        assert (await peek(dut, 0x0C)) & 1

    # Strong pullup arms on a BIT completion, then ends on a new command.
    await cfg(dut, 4)
    await wr(dut, 0x14, 0)
    await wr(dut, 0x00, 0x102)
    for _ in range(70):
        r = await step(dut, 0x04)
    assert r[3] == 1 and (r[0] & 8)
    assert (r[1], r[2]) == (0, 1)
    assert (await peek(dut, 0x08)) & 4
    r = await wr(dut, 0x00, 0xA)
    assert r[3] == 0
    assert not ((await peek(dut, 0x08)) & 4)


async def run_byte(dut, od, opcode, argument, rsr, crc):
    a = 4 if od else 6
    sample = 8 if od else 15
    r = await wr(dut, 0x00, (argument << 8) | opcode)
    assert (r[1], r[2]) == (1, 0)
    for slot in range(8):
        transmitted = (argument >> slot) & 1
        reading = opcode == 4
        # For RBYTE, argument is ignored by the command but is our chosen
        # external response pattern.
        received = transmitted if reading else transmitted
        low = a if reading or transmitted else (30 if od else 60)
        length = ((36 if od else 70) if reading else
                  ((34 if od else 70) if transmitted else (40 if od else 70)))
        for cycle in range(1, length + 1):
            wire = 0 if reading and not received and cycle <= sample + 1 else 1
            addr = 0x34 if cycle == sample else (0x38 if cycle == sample + 1 else 0x04)
            r = await step(dut, addr, wire=wire)
            if cycle == sample:
                rsr = (rsr >> 1) | (received << 7)
                crc = crc_step(crc, received)
                assert r[0] == rsr, (slot, r[0], rsr)
            elif cycle == sample + 1:
                assert r[0] == crc, (slot, r[0], crc)
            else:
                assert (r[0] & 1) == (0 if slot == 7 and cycle == length else 1)
                expected_bitn = (slot + (1 if cycle == length else 0)) & 7
                assert ((r[0] >> 20) & 7) == expected_bitn
            if cycle < low:
                pin = (1, 0)
            elif cycle == length and slot != 7:
                pin = (1, 0)
            else:
                pin = (0, 1)
            assert (r[1], r[2]) == pin, (opcode, slot, cycle)
    return rsr, crc


@cocotb.test()
async def bytes_crc_and_receive_fifo(dut):
    await start(dut)
    rsr = crc = 0
    for od in (0, 1):
        await wr(dut, 0x14, 0)
        await wr(dut, 0x18, 0)
        await cfg(dut, od)
        for value in (0x00, 0xFF, 0xA5, 0x39):
            rsr, crc = await run_byte(dut, od, 3, value, rsr, crc)
        for value in (0x96, 0x01, 0xE3, 0x5A, 0xCC):
            rsr, crc = await run_byte(dut, od, 4, value, rsr, crc)
        status = await peek(dut, 0x04)
        assert ((status >> 16) & 7) == 4
        assert (await peek(dut, 0x0C)) & (1 << 8)
        for value in (0x96, 0x01, 0xE3, 0x5A):
            assert await pop(dut) == value
        assert await peek(dut, 0x30) == 0
        await wr(dut, 0x38, 0xDEADBEEF)
        crc = 0
        assert await peek(dut, 0x38) == 0
        await wr(dut, 0x0C, 0x1FFF)


@cocotb.test()
async def reset_timing_and_detection(dut):
    await start(dut)
    for od in (0, 1):
        await wr(dut, 0x14, 0)
        await wr(dut, 0x18, 1)  # AUDIT FIX B: DIVOD=1
        await cfg(dut, od)
        release = 290 if od else 480
        short = 293 if od else 488
        presence = 324 if od else 550
        finish = 484 if od else 960
        for mode in ("none", "presence", "short"):
            await wr(dut, 0x0C, 0x1FFF)
            for _ in range(8):
                await step(dut)
            r = await wr(dut, 0x00, 0x5A01)
            assert (r[1], r[2]) == ((0, 1) if od else (1, 0))
            end = short if mode == "short" else finish
            for cycle in range(1, end + 1):
                wire = 1
                if mode == "short" and cycle >= release - 5:
                    wire = 0
                if mode == "presence" and short + 1 <= cycle <= presence + 2:  # AUDIT FIX A (was release + 5)
                    wire = 0
                if od:
                    await step(dut, 0x04, wire=wire)  # AUDIT FIX B: extra edge per tick
                r = await step(dut, 0x04, wire=wire)
                expected_low = (10 <= cycle < release) if od else (cycle < release)
                assert (r[1], r[2]) == ((1, 0) if expected_low else (0, 1))
                assert (r[0] & 1) == (cycle < end)
                assert ((r[0] >> 20) & 7) == 0
                if cycle == short:
                    assert ((r[0] >> 6) & 1) == (mode == "short")
                    if mode == "short":
                        assert not (r[0] & (1 << 5))
                if cycle == presence and mode != "short":
                    assert ((r[0] >> 5) & 1) == (mode == "presence")
            # Event flags are set one edge after the relevant event.
            r = await step(dut, 0x0C)
            assert r[0] & 1
            assert bool(r[0] & (1 << 2)) == (mode == "short")
            assert bool(r[0] & (1 << 1)) == (mode == "presence")


@cocotb.test()
async def rejection_abort_timeout_and_stall(dut):
    await start(dut)
    await wr(dut, 0x14, 0)
    # Invalid and zero-length block commands do not alter CMD.
    for op in (0, 6, 7, 8, 9, 11, 12, 13, 14, 15):
        await wr(dut, 0x0C, 0x1FFF)
        await wr(dut, 0x00, 0xABF0 | op)
        assert await peek(dut, 0x00) == 0
        assert (await peek(dut, 0x0C)) & (1 << 5)

    # A low filtered line starts a recovery wait; timeout has no DONE.
    await wr(dut, 0x20, 3)
    await wr(dut, 0x0C, 0x1FFF)
    for _ in range(5):
        await step(dut, 0x04, wire=0)
    r = await wr(dut, 0x00, 0x102, wire=0)
    # Read status on the following edge, before the timeout.
    r = await step(dut, 0x04, wire=0)
    assert (r[0] & 3) == 3
    for _ in range(3):  # AUDIT FIX C: TMO=3, D=0 -> timeout at the end of wait tick 3 = edge q+4 (was range(2))
        r = await step(dut, 0x04, wire=0)
    assert (r[0] & 3) == 0
    r = await step(dut, 0x0C, wire=0)
    assert r[0] & (1 << 3)
    assert not (r[0] & 1)

    for _ in range(6):
        await step(dut)
    await wr(dut, 0x0C, 0x1FFF)
    await wr(dut, 0x00, 0x003)
    await wr(dut, 0x00, 0xEE02)
    assert await peek(dut, 0x00) == 3
    assert (await peek(dut, 0x0C)) & (1 << 5)
    await wr(dut, 0x08, 0xF0)
    assert (await peek(dut, 0x0C)) & (1 << 6)
    r = await wr(dut, 0x00, 0x77FA)
    assert (r[1], r[2]) == (0, 1)
    assert await peek(dut, 0x00) == 0x770A
    flags = await peek(dut, 0x0C)
    assert flags & (1 << 4)
    assert not (flags & 1)

    # BLOCK stalls without TX data, resumes only after a byte is pushed,
    # then transmits and stores that byte.
    await wr(dut, 0x0C, 0x1FFF)
    await wr(dut, 0x24, 1)
    await wr(dut, 0x00, 6)
    r = await step(dut, 0x04)
    assert (r[0] & 5) == 5
    assert (await peek(dut, 0x0C)) & (1 << 12)
    await wr(dut, 0x2C, 0xA5)
    r = await step(dut, 0x04)
    assert (r[0] & 5) == 1
    assert ((r[0] >> 12) & 7) == 0
    assert (r[1], r[2]) == (1, 0)
    for _ in range(8 * 70):
        r = await step(dut, 0x04)
    assert not (r[0] & 1)
    assert ((r[0] >> 16) & 7) == 1
    assert await peek(dut, 0x24) == 0
    assert await pop(dut) == 0xA5
