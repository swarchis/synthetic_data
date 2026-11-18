import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    async def init(self, dut):
        self.dut = dut
        dut.PCLK.value = 0
        dut.PRESETn.value = 0
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 0
        dut.PWDATA.value = 0
        dut.ow_i.value = 1
        await Timer(2, unit="ns")
        await self.step()
        await self.step()
        dut.PRESETn.value = 1
        await self.step()

    async def step(self):
        await Timer(5, unit="ns")
        self.dut.PCLK.value = 1
        await Timer(1, unit="ns")
        result = {
            "data": int(self.dut.PRDATA.value),
            "ready": int(self.dut.PREADY.value),
            "irq": int(self.dut.IRQ.value),
            "oe": int(self.dut.ow_oe.value),
            "out": int(self.dut.ow_o.value),
            "spu": int(self.dut.spu_o.value),
        }
        assert result["ready"] == 1
        await Timer(4, unit="ns")
        self.dut.PCLK.value = 0
        return result

    async def write(self, addr, data):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1
        d.PADDR.value = addr
        d.PWDATA.value = data
        await self.step()
        d.PENABLE.value = 1
        result = await self.step()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        return result

    async def read(self, addr):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr
        result = await self.step()
        d.PENABLE.value = 1
        await self.step()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return result["data"]

    async def status_steps(self, count):
        self.dut.PADDR.value = 0x10
        result = None
        for unused in range(count):
            result = await self.step()
        return result

    async def wait_idle(self, limit):
        self.dut.PADDR.value = 0x10
        for unused in range(limit):
            result = await self.step()
            if not (result["data"] & 1):
                return result
        assert False, "command did not finish"

    async def cfg(self, value):
        await self.write(0x04, value | ((value ^ 15) << 4))


def crc_bit(crc, bit):
    feedback = (crc & 1) ^ bit
    return (crc >> 1) ^ (0x8C if feedback else 0)


def crc_byte(crc, byte):
    for bit in range(8):
        crc = crc_bit(crc, (byte >> bit) & 1)
    return crc


@cocotb.test()
async def registers_and_interrupts(dut):
    b = Bench()
    await b.init(dut)

    expected = {
        0x00: 0, 0x04: 0, 0x08: 0x1863, 0x0C: 0x4003,
        0x10: 0x40, 0x18: 0, 0x1C: 0, 0x20: 0,
        0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0,
    }
    for addr in expected:
        assert await b.read(addr) == expected[addr]
    assert await b.read(0x14) == 0xA00  # FIX: the read transfer to RXDATA (0x20) above hit an empty RX FIFO, so RXUF (bit 9) set (spec 138-140, 477)

    await b.write(0x08, 0xABCD1234)
    assert await b.read(0x08) == 0x1234
    assert await b.read(0xFFFF000B) == 0x1234
    await b.write(0x0C, 0xFFFFA5FE)
    assert await b.read(0x0C) == 0xA50E
    await b.write(0x24, 0x12345678)
    await b.write(0x28, 0xABCDEF91)
    await b.write(0x18, 0xFFFFF135)
    assert await b.read(0x24) == 0x78
    assert await b.read(0x28) == 0x91
    assert await b.read(0x18) == 0x135
    for addr in (0x34, 0x38, 0x3C, 0x40, 0x10048):  # FIX(2nd): 0x10008 is DIV (PADDR[31:16] ignored, spec 47; the suite itself reads DIV at 0xFFFF000B); 0x10048 is a high-bit alias that is really unmapped
        assert await b.read(addr) == 0
        await b.write(addr, 0xFFFFFFFF)
    assert await b.read(0x08) == 0x1234

    for value in range(16):
        await b.cfg(value)
        assert await b.read(0x04) == value
    await b.write(0x04, 0x00000000)
    assert await b.read(0x04) == 15
    assert (await b.read(0x14)) & 0x80

    await b.write(0x18, 0)
    await b.write(0x14, 0xFFF)
    assert await b.read(0x14) == 0x800
    await b.write(0x18, 0x80)
    r = await b.write(0x00, 0x0700)
    assert r["irq"] == 0
    r = await b.step()
    assert r["irq"] == 1
    assert await b.read(0x00) == 0
    assert (await b.read(0x14)) & 0x80
    r = await b.write(0x14, 0x80)
    assert r["irq"] == 1
    r = await b.step()
    assert r["irq"] == 0

    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15):
        await b.write(0x14, 0x80)
        await b.write(0x00, 0xABF0 | op)
        assert await b.read(0x00) == 0
        assert (await b.read(0x14)) & 0x80

    await b.write(0x24, 0)
    await b.write(0x14, 0x80)
    await b.write(0x00, 6)
    assert (await b.read(0x14)) & 0x80
    assert await b.read(0x00) == 0


@cocotb.test()
async def input_filter(dut):
    b = Bench()
    await b.init(dut)
    rng = Random(74119)

    for filt in (0, 1, 2, 3, 7, 15):
        dut.ow_i.value = 1
        await b.write(0x0C, 0x4000 | filt)
        await b.status_steps(25)
        sync1 = 1
        sync2 = 1
        filtered = 1
        count = 0
        dut.PADDR.value = 0x10

        levels = []
        for width in (1, filt + 1, filt + 2, 2, 19, 3, 24):
            levels.extend([0] * width)
            levels.extend([1] * (filt + 5))
        for unused in range(250):
            levels.append(rng.randrange(2))

        for level in levels:
            dut.ow_i.value = level
            if sync2 == filtered:
                count = 0
            elif count >= filt:
                filtered = sync2
                count = 0
            else:
                count += 1
            sync2 = sync1
            sync1 = level
            result = await b.step()
            assert ((result["data"] >> 6) & 1) == filtered


@cocotb.test()
async def bit_slots_pullups_and_abort(dut):
    b = Bench()
    await b.init(dut)
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)

    for od in (0, 1):
        for bit in (0, 1):
            for apu in (0, 1):
                await b.cfg(od | (apu << 2))
                await b.write(0x14, 0xFFF)
                result = await b.write(0x00, 0xA000 | (bit << 8) | 2)
                assert (result["oe"], result["out"], result["spu"]) == (0, 0, 0)
                dut.PADDR.value = 0x10
                result = await b.step()
                assert result["data"] & 1
                assert (result["oe"], result["out"]) == (1, 0)

                release = (4 if bit else 30) if od else (6 if bit else 60)
                end = (36 if bit else 40) if od else 70
                sample = 8 if od else 15
                for tick in range(1, end + 1):
                    result = await b.step()
                    if tick < release:
                        assert (result["oe"], result["out"]) == (1, 0)
                    elif apu and tick < release + 2:
                        assert (result["oe"], result["out"]) == (1, 1)
                    else:
                        assert (result["oe"], result["out"]) == (0, 0)
                    if tick == sample:
                        assert ((result["data"] >> 3) & 1) == bit
                    assert (result["data"] & 1) == (tick != end)
                dut.PADDR.value = 0x14
                result = await b.step()
                assert result["data"] & 1
                assert await b.read(0x00) == (0xA000 | (bit << 8) | 2)

    await b.cfg(6)
    await b.write(0x00, 0x0102)
    dut.PADDR.value = 0x10
    await b.step()
    for tick in range(1, 71):
        result = await b.step()
        if tick < 6:
            assert (result["oe"], result["out"], result["spu"]) == (1, 0, 0)
        else:
            assert (result["oe"], result["out"], result["spu"]) == (1, 1, 1)
        assert ((result["data"] >> 7) & 1) == (tick >= 6)
    assert await b.read(0x04) == 6
    await b.write(0x00, 0x0000)
    assert int(dut.spu_o.value) == 1
    assert await b.read(0x04) == 6
    await b.write(0x00, 0x0102)
    assert int(dut.spu_o.value) == 0
    assert await b.read(0x04) == 4
    await b.write(0x30, 1)
    assert (await b.read(0x10) & 1) == 0
    assert (await b.read(0x14)) & 0x40
    assert int(dut.ow_oe.value) == 0


@cocotb.test()
async def byte_commands_and_crc(dut):
    b = Bench()
    await b.init(dut)
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    await b.cfg(0)
    crc = 0xA7
    await b.write(0x28, crc)

    for op, data, response in (
        (3, 0xA5, 0x50),
        (3, 0x00, 0xFF),
        (3, 0xFF, 0x96),
        (4, 0xC3, 0x69),
        (4, 0x00, 0xFF),
    ):
        await b.write(0x00, (data << 8) | op)
        dut.PADDR.value = 0x28
        result = await b.step()
        assert (result["oe"], result["out"]) == (1, 0)
        received = 0
        for index in range(8):
            sent = (data >> index) & 1
            read_slot = op == 4 or sent == 1
            sample = ((response >> index) & 1) if read_slot else 0
            received |= sample << index
            release = 6 if read_slot else 60
            for tick in range(1, 71):
                if read_slot and not sample and tick == 2:
                    dut.ow_i.value = 0
                if tick == 16:
                    dut.ow_i.value = 1
                result = await b.step()
                if tick < release:
                    assert (result["oe"], result["out"]) == (1, 0)
                elif tick < 70:
                    assert (result["oe"], result["out"]) == (0, 0)
                if tick == 15:
                    crc = crc_bit(crc, sent if op == 3 else sample)
                    assert result["data"] == crc
                if tick == 70 and index < 7:
                    assert (result["oe"], result["out"]) == (1, 0)
        assert await b.read(0x2C) == received
        assert await b.read(0x28) == crc
        assert (await b.read(0x10) & 1) == 0


@cocotb.test()
async def triplets(dut):
    b = Bench()
    await b.init(dut)
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    await b.write(0x28, 0x5A)

    for ident in (0, 1):
        for comp in (0, 1):
            for choice in (0, 1):
                direction = choice if ident == 0 and comp == 0 else ident
                await b.write(0x00, (choice << 8) | 5)
                dut.PADDR.value = 0x10
                result = await b.step()
                assert (result["oe"], result["out"]) == (1, 0)
                for slot in range(3):
                    value = ident if slot == 0 else comp
                    release = 6 if slot < 2 or direction else 60
                    for tick in range(1, 71):
                        if slot < 2 and value == 0 and tick == 2:
                            dut.ow_i.value = 0
                        if tick == 16:
                            dut.ow_i.value = 1
                        result = await b.step()
                        if tick < release:
                            assert (result["oe"], result["out"]) == (1, 0)
                        elif tick < 70:
                            assert (result["oe"], result["out"]) == (0, 0)
                        if tick == 15 and slot == 0:
                            assert ((result["data"] >> 3) & 1) == ident
                        if tick == 15 and slot == 1:
                            assert ((result["data"] >> 4) & 1) == comp
                            assert ((result["data"] >> 5) & 1) == direction
                assert (result["data"] & 1) == 0
                assert await b.read(0x28) == 0x5A


@cocotb.test()
async def reset_presence_and_short(dut):
    b = Bench()
    await b.init(dut)
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    await b.cfg(4)

    for mode in ("none", "presence", "short"):
        dut.ow_i.value = 1
        await b.status_steps(12)
        await b.write(0x14, 0xFFF)
        await b.write(0x00, 1)
        dut.PADDR.value = 0x10
        result = await b.step()
        assert (result["oe"], result["out"]) == (1, 0)
        end = 488 if mode == "short" else 960
        for tick in range(1, end + 1):
            if mode == "short" and tick == 481:
                dut.ow_i.value = 0
            if mode == "presence" and tick == 490:
                dut.ow_i.value = 0
            if mode == "presence" and tick == 560:
                dut.ow_i.value = 1
            result = await b.step()
            if tick < 480:
                assert (result["oe"], result["out"]) == (1, 0)
            elif tick < 482:
                assert (result["oe"], result["out"]) == (1, 1)
            else:
                assert (result["oe"], result["out"]) == (0, 0)
            if tick == 488:
                assert ((result["data"] >> 2) & 1) == (mode == "short")
            if tick == 550:
                assert ((result["data"] >> 1) & 1) == (mode == "presence")
            assert (result["data"] & 1) == (tick != end)
        dut.ow_i.value = 1
        dut.PADDR.value = 0x14
        result = await b.step()
        assert result["data"] & 1
        assert bool(result["data"] & 2) == (mode == "presence")
        assert bool(result["data"] & 4) == (mode == "short")


@cocotb.test()
async def recovery_timeout_and_busy_writes(dut):
    b = Bench()
    await b.init(dut)
    await b.write(0x08, 0)
    await b.write(0x0C, 0x0500)
    await b.cfg(0)
    dut.ow_i.value = 0
    await b.status_steps(8)
    await b.write(0x14, 0xFFF)
    await b.write(0x00, 0x0102)
    dut.PADDR.value = 0x10
    result = await b.step()
    assert result["data"] & 1
    assert result["data"] & (1 << 16)
    assert result["oe"] == 0
    for check in range(1, 6):
        result = await b.step()
        if check < 5:
            assert result["data"] & (1 << 16)
            assert result["data"] & 1
        else:
            assert not (result["data"] & ((1 << 16) | 1))
    dut.PADDR.value = 0x14
    result = await b.step()
    assert (result["data"] & 9) == 9

    dut.ow_i.value = 1
    await b.status_steps(10)
    await b.write(0x08, 0x0505)
    await b.write(0x24, 0x35)
    await b.write(0x14, 0xFFF)
    await b.write(0x00, 0x0102)
    await b.write(0x00, 0x5503)
    await b.write(0x04, 0xF0)
    await b.write(0x24, 0x99)
    assert await b.read(0x00) == 0x0102
    assert await b.read(0x24) == 0x35
    assert (await b.read(0x14)) & 0x80
    await b.write(0x30, 1)
    assert (await b.read(0x14)) & 0x40
    assert not (await b.read(0x10) & 1)


@cocotb.test()
async def fifo_block_and_stalls(dut):
    b = Bench()
    await b.init(dut)
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    await b.cfg(0)
    data = (0xA5, 0x00, 0xFF, 0x39)
    for byte in data:
        await b.write(0x1C, byte)
    assert ((await b.read(0x10)) >> 8) & 7 == 4
    await b.write(0x1C, 0x77)
    assert (await b.read(0x14)) & 0x100
    await b.write(0x24, 4)
    await b.write(0x28, 0)
    await b.write(0x00, 6)
    await b.wait_idle(2600)
    assert await b.read(0x24) == 0
    status = await b.read(0x10)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    expected_crc = 0
    for byte in data:
        expected_crc = crc_byte(expected_crc, byte)
    assert await b.read(0x28) == expected_crc
    assert await b.read(0x2C) == data[-1]
    assert (await b.read(0x14)) & 0x400

    for byte in data:
        assert await b.read(0x20) == byte
    assert ((await b.read(0x10)) >> 12) & 7 == 0
    assert await b.read(0x20) == 0
    assert (await b.read(0x14)) & 0x200

    await b.write(0x14, 0xFFF)
    await b.write(0x24, 1)
    await b.write(0x00, 6)
    await b.wait_idle(10)
    await b.step()
    assert (await b.read(0x14)) & 0x11 == 0x11
    assert await b.read(0x24) == 1

    await b.cfg(8)
    await b.write(0x14, 0xFFF)
    await b.write(0x24, 1)
    await b.write(0x00, 6)
    result = await b.status_steps(5)
    assert result["data"] & 1
    assert result["data"] & (1 << 17)
    assert result["oe"] == 0
    await b.write(0x1C, 0xC3)
    await b.wait_idle(600)
    assert await b.read(0x24) == 0
    assert await b.read(0x20) == 0xC3

    await b.write(0x1C, 0x12)
    await b.write(0x1C, 0x34)
    await b.write(0x30, 2)
    assert ((await b.read(0x10)) >> 8) & 7 == 0
    await b.write(0x1C, 0x56)
    await b.write(0x30, 1)
    assert ((await b.read(0x10)) >> 8) & 7 == 0
