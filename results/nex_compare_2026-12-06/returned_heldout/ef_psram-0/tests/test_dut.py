import cocotb
from cocotb.triggers import Timer


async def tick(dut, count=1):
    for unused in range(count):
        dut.HCLK.value = 0
        await Timer(5, unit="ns")
        dut.HCLK.value = 1
        await Timer(5, unit="ns")


async def start(dut):
    dut.HCLK.value = 0
    dut.HRESETn.value = 0
    dut.HSEL.value = 0
    dut.HADDR.value = 0
    dut.HWDATA.value = 0
    dut.HTRANS.value = 0
    dut.HSIZE.value = 2
    dut.HWRITE.value = 0
    dut.HREADY.value = 1
    dut.din.value = 0
    await tick(dut, 4)
    assert int(dut.HREADYOUT.value) == 1
    assert int(dut.ce_n.value) == 1
    assert int(dut.sck.value) == 0
    dut.HRESETn.value = 1
    await tick(dut, 3)


async def transfer(dut, addr, write, size, data=0, serial=False, read_steps=None, data_start=0):
    dut.HSEL.value = 1
    dut.HTRANS.value = 2
    dut.HADDR.value = addr
    dut.HWRITE.value = write
    dut.HSIZE.value = size
    dut.HWDATA.value = data
    dut.HREADY.value = 1
    await tick(dut)
    dut.HSEL.value = 0
    dut.HTRANS.value = 0
    dut.HREADY.value = 0
    bits = []
    previous = int(dut.sck.value)
    saw_selected = False
    for unused in range(500):
        await tick(dut)
        clock = int(dut.sck.value)
        if int(dut.ce_n.value) == 0:
            saw_selected = True
            if clock and not previous:
                bits.append((int(dut.dout.value), int(dut.douten.value)))
                # Capture occurs on the next HCLK edge, while SCK is high.
                index = len(bits) - 1 - data_start
                if read_steps is not None and 0 <= index < len(read_steps):
                    dut.din.value = read_steps[index]
        previous = clock
        if int(dut.HREADYOUT.value):
            break
    else:
        assert False, "AHB transaction timed out"
    if serial:
        assert saw_selected
    result = int(dut.HRDATA.value) if not write else 0
    dut.HREADY.value = 1
    await tick(dut, 3)
    return bits, result


def stream(value, width):
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


@cocotb.test()
async def spi_write_commands_and_byte_lanes(dut):
    await start(dut)
    for size, address, data, payload in ((0, 0x123450, 0xa1b2c3d4, [0xd4]),
                                         (0, 0x123451, 0xa1b2c3d4, [0xc3]),
                                         (0, 0x123452, 0xa1b2c3d4, [0xb2]),
                                         (0, 0x123453, 0xa1b2c3d4, [0xa1]),
                                         (1, 0x234560, 0xa1b2c3d4, [0xd4, 0xc3]),
                                         (1, 0x234562, 0xa1b2c3d4, [0xb2, 0xa1]),
                                         (2, 0x345670, 0xa1b2c3d4, [0xd4, 0xc3, 0xb2, 0xa1])):
        captured, unused = await transfer(dut, address, 1, size, data, True)
        want = stream(0x02, 8) + stream(address & 0x7fffff, 24)
        for byte in payload:
            want += stream(byte, 8)
        assert [bit & 1 for bit, enable in captured] == want
        assert all(enable == 1 for bit, enable in captured)
    await transfer(dut, 0x800200, 1, 2, 0xa6)
    captured, unused = await transfer(dut, 0x1234, 1, 0, 0x73, True)
    assert [bit & 1 for bit, enable in captured[:8]] == stream(0xa6, 8)


@cocotb.test()
async def spi_read_with_constant_memory_data(dut):
    await start(dut)
    dut.din.value = 2
    for size, address, expected in ((0, 0x101, 0x0000ff00), (1, 0x102, 0xffff0000), (2, 0x104, 0xffffffff)):
        captured, result = await transfer(dut, address, 0, size, serial=True)
        assert [bit & 1 for bit, enable in captured[:8]] == stream(3, 8)
        assert result == expected, f"read lanes: got {result:#x}, expected {expected:#x}"


def nibbles(value, count):
    return [(value >> (4 * shift)) & 15 for shift in range(count - 1, -1, -1)]


@cocotb.test()
async def quad_modes_commands_wait_and_lanes(dut):
    await start(dut)
    # Program both commands together, demonstrating independent select bits.
    await transfer(dut, 0x800300, 1, 2, 0xa6)
    await transfer(dut, 0x801000, 1, 2, 3)
    dut.din.value = 0xb
    for mode in (1, 2, 3):
        await transfer(dut, 0x802000, 1, 2, mode)
        qpi = bool(mode & 2)
        command = nibbles(0xa6, 2) if qpi else stream(0xa6, 8)
        address = 0x1256a2
        prefix = command + nibbles(address, 6)
        command_en = [15] * len(command) if qpi else [1] * len(command)
        enables = command_en + [15] * 6
        captured, unused = await transfer(dut, address, 1, 1, 0x19a2b3c4, True)
        # The selected upper halfword is serialized low byte first.
        want = prefix + [10, 2, 1, 9]
        assert [data for data, en in captured] == want
        assert [en for data, en in captured] == enables + [15] * 4
        for size, addr, result_expected in ((0, 0x123451, 0x0000bb00),
                                            (1, 0x123452, 0xbbbb0000),
                                            (2, 0x123450, 0xbbbbbbbb)):
            captured, result = await transfer(dut, addr, 0, size, serial=True)
            prefix = command + nibbles(addr, 6)
            assert [data for data, en in captured[:len(prefix)]] == prefix
            assert [en for data, en in captured] == enables + [0] * (3 + 2 * (1 << size))
            assert result == result_expected


@cocotb.test()
async def short_commands_and_priority(dut):
    await start(dut)
    await transfer(dut, 0x800400, 1, 2, 0x69)
    await transfer(dut, 0x800800, 1, 2, 0x96)
    # ENTER takes priority when both command controls are set.
    await transfer(dut, 0x80c000, 1, 2, 1)
    captured, unused = await transfer(dut, 0x123456, 1, 0, 0, True)
    assert [data for data, en in captured] == stream(0x69, 8)
    assert all(en == 1 for data, en in captured)
    await transfer(dut, 0x804000, 1, 2, 0)
    captured, unused = await transfer(dut, 0x123456, 1, 0, 0, True)
    assert [data for data, en in captured] == stream(0x96, 8)
    await transfer(dut, 0x808000, 1, 2, 0)
    await transfer(dut, 0x802000, 1, 2, 2)
    await transfer(dut, 0x804000, 1, 2, 1)
    captured, unused = await transfer(dut, 0x123456, 1, 0, 0, True)
    assert [data for data, en in captured] == nibbles(0x69, 2) + nibbles(0x123456, 6)
    assert all(en == 15 for data, en in captured)


@cocotb.test()
async def variable_read_bit_and_nibble_order(dut):
    await start(dut)
    values = (0x96, 0x2d, 0xa3, 0x5c)
    serial_bits = []
    quad_bits = []
    for value in values:
        serial_bits.extend(bit << 1 for bit in stream(value, 8))
        quad_bits.extend(nibbles(value, 2))
    captured, result = await transfer(dut, 0x234560, 0, 2, serial=True,
                                      read_steps=serial_bits, data_start=32)
    assert result == 0x5ca32d96
    for mode in (1, 2, 3):
        await transfer(dut, 0x802000, 1, 2, mode)
        first = 8 if mode & 2 else 14
        captured, result = await transfer(dut, 0x234560, 0, 2, serial=True,
                                          read_steps=quad_bits, data_start=first)
        assert result == 0x5ca32d96


@cocotb.test()
async def ready_gating_and_dummy_step_counts(dut):
    await start(dut)
    # An otherwise valid address is not accepted while HREADY is low.
    dut.HREADY.value = 0
    dut.HSEL.value = 1
    dut.HTRANS.value = 2
    dut.HADDR.value = 0x800100
    dut.HWRITE.value = 1
    dut.HWDATA.value = 0x69
    await tick(dut, 12)
    assert int(dut.HREADYOUT.value) == 1 and int(dut.ce_n.value) == 1
    dut.HSEL.value = 0
    dut.HTRANS.value = 0
    dut.HREADY.value = 1
    await tick(dut, 5)
    captured, unused = await transfer(dut, 0x1240, 0, 0, serial=True)
    assert [data & 1 for data, en in captured[:8]] == stream(3, 8)
    dut.din.value = 0xb
    for mode in (0, 1, 2, 3):
        await transfer(dut, 0x802000, 1, 2, mode)
        quad = mode != 0
        prefix_steps = (2 if mode & 2 else 8) + (6 if quad else 24)
        for wait in (0, 1, 3, 15):
            await transfer(dut, 0x801000, 1, 2, wait)
            captured, unused = await transfer(dut, 0x1240, 0, 0, serial=True)
            assert len(captured) == prefix_steps + wait + (2 if quad else 8)
            if quad:
                assert all(en == 0 for data, en in captured[prefix_steps:])
            else:
                assert all(en == 1 for data, en in captured)
            captured, unused = await transfer(dut, 0x1240, 1, 0, 0x39, True)
            assert len(captured) == prefix_steps + (2 if quad else 8)


@cocotb.test()
async def stalled_back_to_back_data_transfers(dut):
    await start(dut)
    await transfer(dut, 0x802000, 1, 2, 2)
    # Present the second SEQ address during the first transfer's wait states.
    dut.HSEL.value = 1
    dut.HTRANS.value = 2
    dut.HADDR.value = 0x112230
    dut.HWRITE.value = 1
    dut.HSIZE.value = 0
    dut.HREADY.value = 1
    await tick(dut)
    dut.HTRANS.value = 3
    dut.HADDR.value = 0x445561
    dut.HWDATA.value = 0x0000001d
    dut.HREADY.value = 0
    await tick(dut)  # The first transfer's data phase is captured here.
    # Keep HWDATA stable until the stalled first transfer completes.
    streams = []
    current = []
    previous_clock = int(dut.sck.value)
    previous_ce = int(dut.ce_n.value)
    accepted = False
    for unused in range(500):
        ready = int(dut.HREADYOUT.value)
        dut.HREADY.value = ready
        await tick(dut)
        if ready and not accepted:
            accepted = True
            dut.HSEL.value = 0
            dut.HTRANS.value = 0
            dut.HWDATA.value = 0x0000a600
        ce = int(dut.ce_n.value)
        clock = int(dut.sck.value)
        if not ce and clock and not previous_clock:
            current.append((int(dut.dout.value), int(dut.douten.value)))
        if ce and not previous_ce:
            streams.append(current)
            current = []
        previous_clock = clock
        previous_ce = ce
        if accepted and len(streams) == 2 and int(dut.HREADYOUT.value):
            break
    else:
        assert False, "back-to-back serial transactions timed out"
    for captured, address, byte in zip(streams, (0x112230, 0x445561), (0x1d, 0xa6)):
        assert [data for data, en in captured] == (
            nibbles(2, 2) + nibbles(address, 6) + nibbles(byte, 2))
        assert all(en == 15 for data, en in captured)
