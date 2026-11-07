import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10


async def init_dut(dut):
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
    await ClockCycles(dut.clk_i, 2)


def word_addr(word, extra=0):
    # Bits [28:7] and [1:0] are ignored by the decoder.
    return 0x00012000 | (word << 2) | (extra & 3)


async def wb_access(dut, addr, write=False, data=0):
    """Perform one Wishbone transfer and return (read_data, ack_latency)."""
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = addr
    dut.wb_data_i.value = data
    dut.wb_sel_i.value = 0
    dut.wb_we_i.value = int(write)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    latency = None
    read_data = None
    for cycle in range(1, 9):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        assert int(dut.wb_err_o.value) == 0
        if int(dut.wb_ack_o.value):
            latency = cycle
            read_data = int(dut.wb_data_o.value)
            break

    assert latency is not None, "Wishbone transfer did not receive ACK"
    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    await ClockCycles(dut.clk_i, 2)
    return read_data, latency


async def wb_write(dut, word, data, extra=0):
    return await wb_access(dut, word_addr(word, extra), True, data)


async def wb_read(dut, word, extra=0):
    data, _ = await wb_access(dut, word_addr(word, extra), False, 0)
    return data


@cocotb.test()
async def wishbone_registers_and_decode(dut):
    await init_dut(dut)

    # Reset values of the readable configuration and control registers.
    for word in (1, 2, 3, 4, 5, 6):
        assert await wb_read(dut, word) == 0

    # Register writes and reads. Byte selects are ignored, as are address
    # bits [28:7] and [1:0].
    occ0 = 0xA5C37E19
    occ1 = 0xFEDC
    icc = 0x654321
    intm = 0x1ABCDEF0
    await wb_write(dut, 1, occ0, extra=3)
    await wb_write(dut, 2, 0xCAFEFEDC)
    await wb_write(dut, 3, icc)
    await wb_write(dut, 5, intm)

    assert await wb_read(dut, 1, extra=1) == occ0
    assert await wb_read(dut, 2) == occ1
    assert await wb_read(dut, 3) == icc
    assert await wb_read(dut, 5) == (intm & 0x1FFFFFFF)

    # CRAC stores the command and address, but initially its read-data field
    # remains at its reset value. The write-data field is not readable.
    crac_command = (1 << 31) | (0x35 << 16) | 0xABCD
    await wb_write(dut, 4, crac_command)
    assert await wb_read(dut, 4) == ((1 << 31) | (0x35 << 16))

    # Register selector 7 has no register: it retains the last selected
    # register's read value.
    assert await wb_read(dut, 7) == ((1 << 31) | (0x35 << 16))

    # An unselected transfer must not be acknowledged.
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = 0x20000000 | (1 << 2)
    dut.wb_data_i.value = 0xFFFFFFFF
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for _ in range(5):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        assert int(dut.wb_ack_o.value) == 0
        assert int(dut.wb_err_o.value) == 0
    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    await ClockCycles(dut.clk_i, 3)

    # Writes to the read-only INTS word are ignored.
    await wb_write(dut, 6, 0x1FFFFFFF)
    assert await wb_read(dut, 6) == 0


@cocotb.test()
async def dma_interrupt_and_fifo_level(dut):
    await init_dut(dut)

    # o3: enabled, threshold 3 (empty flag), DMA enabled.
    # An empty output FIFO is both a level interrupt source and a DMA request.
    await wb_write(dut, 1, 0x71)
    await wb_write(dut, 5, 1 << 2)
    await ClockCycles(dut.clk_i, 8)
    assert int(dut.dma_req_o.value) & 1
    assert int(dut.int_o.value) == 1

    # Keep the DMA acknowledge asserted while pushing one sample. This clears
    # the request and prevents it from reasserting before the FIFO flags update.
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 1
    await ClockCycles(dut.clk_i, 2)
    assert (int(dut.dma_req_o.value) & 1) == 0

    await wb_write(dut, 8, 0x12345678)
    await ClockCycles(dut.clk_i, 8)
    assert (int(dut.dma_req_o.value) & 1) == 0

    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0
    await ClockCycles(dut.clk_i, 4)

    # INTS is sticky until read. Once the FIFO is nonempty, its level source
    # is inactive; reading INTS clears the accumulated level interrupt.
    assert int(dut.int_o.value) == 1
    await wb_read(dut, 6)
    await ClockCycles(dut.clk_i, 4)
    assert int(dut.int_o.value) == 0


async def bit_clock_pulse(dut):
    """Generate one rising bit-clock edge, with several system clocks per level."""
    await FallingEdge(dut.clk_i)
    dut.bit_clk_pad_i.value = 1
    await RisingEdge(dut.bit_clk_pad_i)
    await Timer(1, unit="ns")
    sync_value = int(dut.sync_pad_o.value)
    await ClockCycles(dut.clk_i, 2)

    await FallingEdge(dut.clk_i)
    dut.bit_clk_pad_i.value = 0
    await ClockCycles(dut.clk_i, 2)
    return sync_value


@cocotb.test()
async def frame_sync_timing(dut):
    await init_dut(dut)

    # The bit-clock counter resets to 255. On the next rising bit-clock edge
    # it advances to zero; sync_beat is then asserted for counter values 0..15.
    observed = []
    for _ in range(20):
        observed.append(await bit_clock_pulse(dut))

    assert observed[0] == 0
    assert observed[1:17] == [1] * 16
    assert observed[17:] == [0, 0, 0]
