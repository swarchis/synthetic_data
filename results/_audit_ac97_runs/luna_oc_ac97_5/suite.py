import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10


async def start(dut):
    cocotb.start_soon(Clock(dut.clk_i, CLK_NS, "ns").start())
    dut.wb_data_i.value = 0
    dut.wb_addr_i.value = 0
    dut.wb_sel_i.value = 0
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.dma_ack_i.value = 0
    dut.bit_clk_pad_i.value = 0
    dut.sdata_pad_i.value = 0
    dut.rst_i.value = 0
    await ClockCycles(dut.clk_i, 4)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1


async def bit_clock(dut):
    # Rising and falling edges stay away from system-clock edges.
    await Timer(17, unit="ns")
    value = 1
    dut.bit_clk_pad_i.value = value
    while True:
        await Timer(40, unit="ns")
        value ^= 1
        dut.bit_clk_pad_i.value = value


def addr_for(word, low_bits=0, noise=0):
    return (noise & ((1 << 29) - 1) & ~0x7C) | (word << 2) | (low_bits & 3)


async def transfer(dut, word, write=False, data=0, sel=15, addr=None, noise=0):
    """Perform one Wishbone transfer and return (ACK latency, read data)."""
    if addr is None:
        addr = addr_for(word, noise=noise)

    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = addr
    dut.wb_data_i.value = data
    dut.wb_sel_i.value = sel
    dut.wb_we_i.value = int(write)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    result = None
    latency = None
    for cycle in range(1, 8):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        if int(dut.wb_ack_o.value):
            latency = cycle
            result = int(dut.wb_data_o.value)
            break

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    if latency is None:
        raise AssertionError("Wishbone transfer did not receive ACK")
    return latency, result


async def peek(dut, word, low_bits=0, noise=0):
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = addr_for(word, low_bits=low_bits, noise=noise)
    await ClockCycles(dut.clk_i, 2)
    await ReadOnly()
    return int(dut.wb_data_o.value)


async def test_register_map_and_wishbone(dut):
    await start(dut)
    cocotb.start_soon(bit_clock(dut))

    assert int(dut.wb_err_o.value) == 0
    assert int(dut.ac97_reset_pad_o_.value) == 0

    # Register writes use all 32 bits regardless of the byte select.
    occ0 = 0xA5C37E19
    occ1 = 0x0000D642
    icc = 0x0068B52D
    intm = 0x15A2C37B

    lat, _ = await transfer(dut, 1, write=True, data=occ0, sel=0, noise=0x01234560)
    assert lat == 3
    lat, _ = await transfer(dut, 2, write=True, data=0xFFFF0000 | occ1, sel=1)
    assert lat == 3
    await transfer(dut, 3, write=True, data=0xFF000000 | icc, sel=2)
    await transfer(dut, 5, write=True, data=0xE0000000 | intm, sel=4)

    for low in range(4):
        lat, value = await transfer(dut, 1, low_bits=low, noise=0x02345600)
        assert lat == 3
        assert value == occ0
    assert (await transfer(dut, 2))[1] == occ1
    assert (await transfer(dut, 3))[1] == icc
    assert (await transfer(dut, 5))[1] == (intm & 0x1FFFFFFF)

    # With no transfer in progress, read data still follows the address.
    assert await peek(dut, 1, low_bits=3) == occ0
    assert await peek(dut, 7) == occ0
    assert await peek(dut, 2, noise=0x01001000) == occ1

    # CSR is not a stored register; while the link is running it reads zero.
    assert (await transfer(dut, 0))[1] == 0
    # INTS resets to zero. Reading it also exercises its read-clear address.
    assert (await transfer(dut, 6))[1] == 0

    # CRAC stores the command fields, and its read-data field resets to zero.
    crac_read_cmd = 0x80ABCDEF
    await transfer(dut, 4, write=True, data=crac_read_cmd)
    expected = 0x80000000 | (((crac_read_cmd >> 16) & 0x7F) << 16)
    assert (await transfer(dut, 4))[1] == expected

    crac_write_cmd = 0x00350071
    await transfer(dut, 4, write=True, data=crac_write_cmd)
    expected = (((crac_write_cmd >> 16) & 0x7F) << 16)
    assert (await transfer(dut, 4))[1] == expected

    # Unselected accesses must not start a transfer or alter the target register.
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = (1 << 29) | addr_for(1)
    dut.wb_data_i.value = 0x12345678
    dut.wb_we_i.value = 1
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for _ in range(5):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        assert int(dut.wb_ack_o.value) == 0
        await FallingEdge(dut.clk_i)
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    assert (await transfer(dut, 1))[1] == occ0
    assert int(dut.wb_err_o.value) == 0

    # Resettable register contents clear asynchronously.
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    await Timer(1, unit="ns")
    assert int(dut.rst_i.value) == 0
    await ClockCycles(dut.clk_i, 2)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    assert (await transfer(dut, 1))[1] == 0
    assert (await transfer(dut, 2))[1] == 0
    assert (await transfer(dut, 3))[1] == 0
    assert (await transfer(dut, 5))[1] == 0
    assert (await transfer(dut, 4))[1] == 0


async def test_suspend_resume_and_cold_reset(dut):
    await start(dut)

    # A stopped bit clock is detected as a suspended link.
    await ClockCycles(dut.clk_i, 45)
    assert int(dut.suspended_o.value) == 1

    # A CSR resume request emits SYNC while the link is suspended, then times out.
    await transfer(dut, 0, write=True, data=2)
    await ClockCycles(dut.clk_i, 8)
    assert int(dut.sync_pad_o.value) == 1
    await ClockCycles(dut.clk_i, 300)
    assert int(dut.sync_pad_o.value) == 0
    assert int(dut.suspended_o.value) == 1

    # Start the bit clock again; suspended must clear after its synchronizer settles.
    cocotb.start_soon(bit_clock(dut))
    await ClockCycles(dut.clk_i, 15)
    assert int(dut.suspended_o.value) == 0

    # Initial codec cold reset is released after the prescaler/counter sequence.
    await ClockCycles(dut.clk_i, 280)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # A CSR bit-0 request starts a new cold-reset interval.
    await transfer(dut, 0, write=True, data=1)
    await ClockCycles(dut.clk_i, 180)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await ClockCycles(dut.clk_i, 140)
    assert int(dut.ac97_reset_pad_o_.value) == 1
