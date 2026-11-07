import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10


async def start(dut):
    cocotb.start_soon(Clock(dut.clk_i, CLK_NS, unit="ns").start())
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
    await ClockCycles(dut.clk_i, 6)


def reg_addr(word, upper=0, low=0):
    return ((upper & 0x1FFFFF) << 7) | ((word & 31) << 2) | (low & 3)


async def wb_access(
    dut,
    word,
    write=False,
    data=0,
    upper=0,
    low=0,
    alternate_data=None,
    ack_addr=None,
):
    """Perform one transfer and return wb_data_o from the ACK cycle."""
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = reg_addr(word, upper, low)
    dut.wb_sel_i.value = 0
    dut.wb_data_i.value = data
    dut.wb_we_i.value = int(write)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    result = None
    for _ in range(8):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        if int(dut.wb_ack_o.value) == 1:
            result = int(dut.wb_data_o.value)
            break
    assert result is not None, f"Wishbone transfer to word {word} did not ACK"

    # Keep the transfer asserted through the edge ending the ACK cycle. This
    # is also where writes take effect.
    await FallingEdge(dut.clk_i)
    if alternate_data is not None:
        dut.wb_data_i.value = alternate_data
    if ack_addr is not None:
        dut.wb_addr_i.value = ack_addr
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)

    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    dut.wb_data_i.value = 0
    return result


async def wb_write(dut, word, data, **kwargs):
    await wb_access(dut, word, write=True, data=data, **kwargs)


async def wb_read(dut, word, **kwargs):
    return await wb_access(dut, word, write=False, **kwargs)


@cocotb.test()
async def wishbone_registers_and_decode(dut):
    await start(dut)

    assert int(dut.wb_err_o.value) == 0
    assert int(dut.ac97_reset_pad_o_.value) == 0

    # Reset values of the software-visible registers.
    assert await wb_read(dut, 1) == 0
    assert await wb_read(dut, 2) == 0
    assert await wb_read(dut, 3) == 0
    assert await wb_read(dut, 4) == 0
    assert await wb_read(dut, 5) == 0

    # Writes/readbacks, including ignored byte selects and ignored address bits.
    await wb_write(dut, 1, 0xA1B2C3D4, upper=0x12345, low=3)
    await wb_write(dut, 2, 0xDEADBEEF)
    await wb_write(dut, 3, 0xFEDCBA98)
    await wb_write(dut, 5, 0x1FFFFFFF)

    assert await wb_read(dut, 1, upper=0x54321, low=1) == 0xA1B2C3D4
    assert await wb_read(dut, 2) == 0x0000BEEF
    assert await wb_read(dut, 3) == 0x00DCBA98
    assert await wb_read(dut, 5) == 0x1FFFFFFF

    # CRAC's address and read/write bit are readable; the write data is not.
    await wb_write(dut, 4, (0x35 << 16) | 0xCAFE)
    assert await wb_read(dut, 4) == (0x35 << 16)

    # Word 7 has no register: its read value retains the last selected
    # register value. Word-number aliases still select by [6:2].
    assert await wb_read(dut, 3) == 0x00DCBA98
    assert await wb_read(dut, 7) == 0x00DCBA98

    # A selected write uses the accept-cycle word to decide whether it is a
    # register write, but [4:2] from the ACK cycle to choose the register.
    # Its data is sampled in the accept cycle, not the ACK cycle.
    await wb_write(
        dut,
        1,
        0x11223344,
        alternate_data=0x55667788,
        ack_addr=reg_addr(2),
    )
    assert await wb_read(dut, 1) == 0xA1B2C3D4
    assert await wb_read(dut, 2) == 0x00003344

    # Unselected accesses must not start a handshake.
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = (1 << 29) | reg_addr(1)
    dut.wb_data_i.value = 0xFFFFFFFF
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for _ in range(6):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        assert int(dut.wb_ack_o.value) == 0
    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0

    # CSR only exposes the suspended state in bit 1.
    await ClockCycles(dut.clk_i, 40)
    csr = await wb_read(dut, 0)
    assert csr == ((int(dut.suspended_o.value) & 1) << 1)
    assert int(dut.wb_err_o.value) == 0


@cocotb.test()
async def fifo_level_interrupt_and_dma(dut):
    await start(dut)

    # o3 enabled, threshold 3 (empty edge condition), DMA enabled.
    await wb_write(dut, 1, 0x00000071)
    await ClockCycles(dut.clk_i, 12)

    assert (int(dut.dma_req_o.value) & 1) == 1

    # The level source sets INTS bit 2. INTM bit 2 gates it to int_o.
    await wb_write(dut, 5, 1 << 2)
    await ClockCycles(dut.clk_i, 4)
    assert int(dut.int_o.value) == 1
    assert (await wb_read(dut, 6) & (1 << 2)) != 0

    # Acknowledge the DMA request. With the channel still requesting service,
    # it is allowed to assert again after the acknowledgement is removed.
    dut.dma_ack_i.value = 1
    await ClockCycles(dut.clk_i, 2)
    assert (int(dut.dma_req_o.value) & 1) == 0
    dut.dma_ack_i.value = 0
    await ClockCycles(dut.clk_i, 4)
    assert (int(dut.dma_req_o.value) & 1) == 1

    # Disable the channel so its level source goes away. INTS remains latched
    # until read; that read clears it, and the following read sees zero.
    await wb_write(dut, 1, 0)
    await ClockCycles(dut.clk_i, 6)
    assert (await wb_read(dut, 6) & (1 << 2)) != 0
    await ClockCycles(dut.clk_i, 3)
    assert await wb_read(dut, 6) == 0
    await ClockCycles(dut.clk_i, 3)
    assert int(dut.int_o.value) == 0
    assert (int(dut.dma_req_o.value) & 1) == 0


@cocotb.test()
async def cold_reset_timing_and_request(dut):
    await start(dut)

    # The prescaler ticks every 50 system clocks; reset releases after the
    # fifth tick. Check both sides of that boundary.
    await ClockCycles(dut.clk_i, 240)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await ClockCycles(dut.clk_i, 20)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # CSR bit 0 requests another cold reset.
    await wb_write(dut, 0, 1)
    await ClockCycles(dut.clk_i, 3)
    assert int(dut.ac97_reset_pad_o_.value) == 0

    await ClockCycles(dut.clk_i, 240)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await ClockCycles(dut.clk_i, 20)
    assert int(dut.ac97_reset_pad_o_.value) == 1
