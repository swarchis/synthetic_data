import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from random import Random


async def start(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    cocotb.start_soon(Clock(dut.PCLK, 10, "ns").start())
    for unused in range(4):
        await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def reset_again(dut):
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    for unused in range(4):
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
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def tick(dut, fs=0, data=0):
    """One bclk rising edge followed by its falling edge."""
    await FallingEdge(dut.PCLK)
    dut.fs_i.value = fs
    dut.sd_i.value = data
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 1
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0
    await Timer(1, unit="ns")
    oe = int(dut.sd_oe.value)
    out = int(dut.sd_o.value)
    if not oe:
        assert out == 0
    return oe, out


async def ticks(dut, count, fs=0):
    for unused in range(count):
        await tick(dut, fs)


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)

    defaults = {
        0x00: 0, 0x04: 4, 0x08: 0x010F1F3F,
        0x0C: 3, 0x10: 3, 0x14: 0, 0x18: 0,
        0x1C: 0, 0x20: 0x100, 0x24: 0x2020,
        0x28: 0x03030080, 0x2C: 0x20, 0x30: 0,
        0x38: 0, 0x3C: 0, 0x40: 0,
    }
    for addr, expected in defaults.items():
        assert await peek(dut, addr) == expected, hex(addr)
    assert await peek(dut, 0x34) == 1
    assert int(dut.IRQ.value) == 0

    for addr in [0x44, 0x48, 0x100, 0xFFC, 0xFFFFF044]:
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == 0

    for addr, mask in [(0x04, 0xF), (0x08, 0x071F1FFF),
                       (0x14, 0xFFFFFFFF), (0x2C, 0xFF),
                       (0x30, 0x7FF)]:
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == mask, hex(addr)

    await write(dut, 0x20, 0xFFFFFFFF)
    assert await peek(dut, 0x20) == 0xF0F
    # The TX flush remains pending with bclk stopped.
    assert (await peek(dut, 0x28)) & (1 << 12)

    await write(dut, 0x1015, 0xA5963C71)
    for addr in [0x14, 0x15, 0x16, 0x17, 0x1014, 0xFFFFF017]:
        assert await peek(dut, addr) == 0xA5963C71

    # Read-only and write-only behavior.
    before = await peek(dut, 0x24)
    await write(dut, 0x24, 0xFFFFFFFF)
    assert await peek(dut, 0x24) == before
    assert await peek(dut, 0x3C) == 0
    assert await peek(dut, 0x40) == 0

    # Both level conditions are true with these thresholds. Clearing does
    # not override a simultaneous set.
    # AUDIT FIX: FIFOCTL was written 0xFFFFFFFF -> RXTHR=15, so RXHIGH (RXLVL 0 >= 15) is false (spec 112, 386).
    # Set RXTHR=0 (TXTHR stays 15, no flush bits) so both level conditions really hold, as the comment intends.
    await write(dut, 0x20, 0x00F)
    assert (await peek(dut, 0x34)) & 3 == 3
    await write(dut, 0x3C, 0x7FF)
    assert (await peek(dut, 0x34)) & 3 == 3
    assert (await peek(dut, 0x38)) & 3 == 3
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x30, 0)
    assert await peek(dut, 0x38) == 0
    assert int(dut.IRQ.value) == 0

    # Invalid soft-reset keys do not reset the requested register values.
    await write(dut, 0x40, 0xA4)
    assert await peek(dut, 0x14) == 0xA5963C71
    assert (await peek(dut, 0x28)) & (1 << 12)


@cocotb.test()
async def fifo_masks_and_soft_reset(dut):
    await start(dut)

    # Fill the TX FIFO without a bit clock, including the full/drop case.
    for n in range(8):
        await write(dut, 0x18, 0x11000000 + n)
        stat = await peek(dut, 0x24)
        assert stat & 15 == n + 1
        assert bool(stat & 0x10) == (n == 7)
        assert not (stat & 0x20)
    await write(dut, 0x18, 0xDEADBEEF)
    assert (await peek(dut, 0x24)) & 0x3F == 0x18
    assert (await peek(dut, 0x34)) & (1 << 4)
    await write(dut, 0x3C, 1 << 4)
    assert not ((await peek(dut, 0x34)) & (1 << 4))

    # Empty RX reads cause underflow, but merely looking at PRDATA does not.
    assert await peek(dut, 0x1C) == 0
    assert not ((await peek(dut, 0x34)) & (1 << 5))
    assert await read(dut, 0x1C) == 0
    assert (await peek(dut, 0x34)) & (1 << 5)
    await write(dut, 0x3C, 1 << 5)
    assert not ((await peek(dut, 0x34)) & (1 << 5))

    # A stopped clock holds each handshake busy, and subsequent writes
    # to the same mask are ignored.
    await write(dut, 0x0C, 0xA5)
    await write(dut, 0x10, 0x5A)
    assert (await peek(dut, 0x28)) & 0x300 == 0x300
    await write(dut, 0x0C, 0x33)
    await write(dut, 0x10, 0xCC)
    assert await peek(dut, 0x0C) == 0xA5
    assert await peek(dut, 0x10) == 0x5A
    await write(dut, 0x20, 0x00010302)
    assert await peek(dut, 0x20) == 0x302
    assert (await peek(dut, 0x28)) & (1 << 12)

    await ticks(dut, 10)
    stat = await peek(dut, 0x28)
    assert stat & 0x1380 == 0
    assert (stat >> 16) & 0xFF == 0xA5
    assert (stat >> 24) & 0xFF == 0x5A
    assert (await peek(dut, 0x24)) & 0x3F == 0x20

    # Soft reset clears FIFO and masks, but preserves configuration.
    await write(dut, 0x04, 0xB)
    await write(dut, 0x08, 0x02070F1F)
    await write(dut, 0x14, 0x87654321)
    await write(dut, 0x2C, 0x6D)
    await write(dut, 0x30, 0x123)
    await write(dut, 0x18, 0x12345678)
    await write(dut, 0x00, 1)
    await write(dut, 0x40, 0xCAFE00A5)
    assert await peek(dut, 0x00) == 0
    assert await peek(dut, 0x0C) == 3
    assert await peek(dut, 0x10) == 3
    assert await peek(dut, 0x24) == 0x2020
    assert await peek(dut, 0x28) == 0x03030080
    assert await peek(dut, 0x04) == 0xB
    assert await peek(dut, 0x08) == 0x02070F1F
    assert await peek(dut, 0x14) == 0x87654321
    assert await peek(dut, 0x20) == 0x302
    assert await peek(dut, 0x2C) == 0x6D
    assert await peek(dut, 0x30) == 0x123
    assert int(dut.sd_oe.value) == 0
    assert int(dut.sd_o.value) == 0


@cocotb.test()
async def enable_lock_and_clock_loss(dut):
    await start(dut)
    await ticks(dut, 6)
    assert not ((await peek(dut, 0x28)) & 0x80)

    await write(dut, 0x04, 5)
    await write(dut, 0x08, 0x0104070F)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 0xF)
    assert await peek(dut, 0x04) == 5
    await ticks(dut, 5)
    assert (await peek(dut, 0x28)) & 1

    # EN is cleared, but the stopped bit-clock domain still has ACT=1.
    await write(dut, 0x00, 0)
    await write(dut, 0x08, 0xFFFFFFFF)
    assert await peek(dut, 0x08) == 0x0104070F
    await ticks(dut, 5)
    assert not ((await peek(dut, 0x28)) & 1)
    await write(dut, 0x08, 0xFFFFFFFF)
    assert await peek(dut, 0x08) == 0x071F1FFF

    # A stopped bclk is reported and the interrupt remains sticky.
    await write(dut, 0x2C, 3)
    await write(dut, 0x3C, 1 << 10)
    await write(dut, 0x30, 1 << 10)
    await write(dut, 0x00, 2)
    for unused in range(12):
        await FallingEdge(dut.PCLK)
    assert (await peek(dut, 0x28)) & (1 << 13)
    assert (await peek(dut, 0x34)) & (1 << 10)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x00, 0)
    assert not ((await peek(dut, 0x28)) & (1 << 13))
    assert (await peek(dut, 0x34)) & (1 << 10)
    await write(dut, 0x3C, 1 << 10)
    assert not ((await peek(dut, 0x34)) & (1 << 10))
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def frame_sync_events(dut):
    await start(dut)
    await write(dut, 0x04, 5)  # TDM, rising start, delay 1
    await write(dut, 0x08, 0x00000307)  # FLEN 8
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, 0)
    await ticks(dut, 8)
    await write(dut, 0x00, 1)
    await ticks(dut, 5)
    await write(dut, 0x3C, 0x7FF)

    await tick(dut, 1)
    assert (await peek(dut, 0x28)) & 6 == 2
    assert (await peek(dut, 0x34)) & (1 << 9)
    await write(dut, 0x3C, 0x7FF)

    # The next start exactly eight edges later is on time.
    await ticks(dut, 7, 0)
    await tick(dut, 1)
    ris = await peek(dut, 0x34)
    assert ris & (1 << 9)
    assert not (ris & ((1 << 6) | (1 << 7) | (1 << 8)))
    await write(dut, 0x3C, 0x7FF)

    # A start three edges later is early.
    await ticks(dut, 2, 0)
    await tick(dut, 1)
    ris = await peek(dut, 0x34)
    assert ris & (1 << 6)
    assert ris & (1 << 9)
    assert not (ris & ((1 << 7) | (1 << 8)))
    await write(dut, 0x3C, 0x7FF)

    # No start at the next boundary: LATE, then MISS one frame later.
    await ticks(dut, 8, 0)
    assert (await peek(dut, 0x28)) & 6 == 4
    ris = await peek(dut, 0x34)
    assert ris & (1 << 7)
    assert not (ris & (1 << 8))
    await ticks(dut, 8, 0)
    assert (await peek(dut, 0x28)) & 6 == 0
    assert (await peek(dut, 0x34)) & (1 << 8)

    await write(dut, 0x3C, 0x7FF)
    await tick(dut, 1)
    ris = await peek(dut, 0x34)
    assert ris & (1 << 9)
    assert not (ris & ((1 << 6) | (1 << 7) | (1 << 8)))


@cocotb.test()
async def tdm_serial_and_fifo_order(dut):
    rng = Random(73192)
    await start(dut)

    # Each case uses two 8-bit slots in a 16-bit frame. The third case
    # exercises DW > SLOTW and a final data bit due at the next start.
    cases = [
        (5, 0, 3, 3),
        (3, 1, 2, 1),
        (12, 0, 3, 3),
        (5, 1, 0, 2),
    ]
    for case_index, (dw, lsb, txmask, rxmask) in enumerate(cases):
        if case_index:
            await reset_again(dut)
        effective = min(dw, 8)
        fmt = 5 | (lsb << 3)
        frame = 15 | (7 << 8) | ((dw - 1) << 16) | (1 << 24)
        await write(dut, 0x04, fmt)
        await write(dut, 0x08, frame)
        await write(dut, 0x0C, txmask)
        await write(dut, 0x10, rxmask)
        await ticks(dut, 9)
        status = await peek(dut, 0x28)
        assert (status >> 16) & 0xFF == txmask
        assert (status >> 24) & 0xFF == rxmask

        txwords = []
        rxwords = []
        for f in range(3):
            txwords.append([rng.getrandbits(32), rng.getrandbits(32)])
            rxwords.append([rng.getrandbits(effective),
                            rng.getrandbits(effective)])
        for f in range(3):
            for slot in range(2):
                if txmask & (1 << slot):
                    await write(dut, 0x18, txwords[f][slot])

        await write(dut, 0x00, 1)
        await ticks(dut, 5)

        for f in range(3):
            for index in range(16):
                # At index 0, the preceding frame's final bit is due.
                if index == 0:
                    if f == 0:
                        incoming = 0
                    else:
                        n = 15
                        slot = n // 8
                        bit = n % 8
                        if bit < effective:
                            pos = bit if lsb else effective - 1 - bit
                            incoming = (rxwords[f - 1][slot] >> pos) & 1
                        else:
                            incoming = 0
                else:
                    n = index - 1
                    slot = n // 8
                    bit = n % 8
                    if bit < effective:
                        pos = bit if lsb else effective - 1 - bit
                        incoming = (rxwords[f][slot] >> pos) & 1
                    else:
                        incoming = 0

                oe, out = await tick(dut, 1 if index == 0 else 0, incoming)
                slot = index // 8
                bit = index % 8
                expected_oe = (txmask >> slot) & 1
                expected_out = 0
                if expected_oe and bit < effective:
                    pos = bit if lsb else effective - 1 - bit
                    expected_out = (txwords[f][slot] >> pos) & 1
                assert (oe, out) == (expected_oe, expected_out), (
                    case_index, f, index, oe, out, expected_oe, expected_out
                )

        # Complete the last frame's last due bit.
        if effective == 8:
            pos = 7 if lsb else 0
            last = (rxwords[2][1] >> pos) & 1
        else:
            last = 0
        await tick(dut, 1, last)

        expected = []
        for f in range(3):
            for slot in range(2):
                if rxmask & (1 << slot):
                    expected.append((slot, rxwords[f][slot]))

        stat = await peek(dut, 0x24)
        assert (stat >> 8) & 15 == len(expected)
        for slot, word in expected:
            stat = await peek(dut, 0x24)
            assert (stat >> 16) & 7 == slot
            # A combinational peek must not consume the entry.
            assert await peek(dut, 0x1C) == word
            assert await peek(dut, 0x1C) == word
            assert await read(dut, 0x1C) == word
        stat = await peek(dut, 0x24)
        assert (stat >> 8) & 15 == 0
        assert stat & (1 << 13)
        assert (stat >> 16) & 7 == 0
        assert await peek(dut, 0x1C) == 0
