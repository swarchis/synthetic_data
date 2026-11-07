from cocotb import start_soon, test
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10


async def start(dut):
    start_soon(Clock(dut.clk_i, CLK_NS, "ns").start())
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
    await ClockCycles(dut.clk_i, 4)


async def wb_transfer(dut, word, write=False, data=0, address=None, max_cycles=12):
    if address is None:
        address = word << 2

    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = address
    dut.wb_data_i.value = data
    dut.wb_sel_i.value = 0
    dut.wb_we_i.value = int(write)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    for _ in range(max_cycles):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        assert int(dut.wb_err_o.value) == 0
        if int(dut.wb_ack_o.value):
            result = int(dut.wb_data_o.value)
            await FallingEdge(dut.clk_i)
            dut.wb_cyc_i.value = 0
            dut.wb_stb_i.value = 0
            dut.wb_we_i.value = 0
            return result

    raise AssertionError("Wishbone transfer was not acknowledged")


async def wb_write(dut, word, data, address=None):
    await wb_transfer(dut, word, write=True, data=data, address=address)


async def wb_read(dut, word, address=None):
    return await wb_transfer(dut, word, address=address)


@test()
async def wishbone_registers_and_decode(dut):
    await start(dut)
    await ClockCycles(dut.clk_i, 8)

    assert await wb_read(dut, 1) == 0
    assert await wb_read(dut, 2) == 0
    assert await wb_read(dut, 3) == 0
    assert await wb_read(dut, 5) == 0
    assert await wb_read(dut, 6) == 0

    occ0 = 0xA5C37E19
    occ1 = 0xFEDC
    icc = 0xD23456
    intm = 0x1234567
    await wb_write(dut, 1, occ0)
    await wb_write(dut, 2, 0x89ABCDEF)
    await wb_write(dut, 3, 0xFED23456)
    await wb_write(dut, 5, 0xF1234567)

    assert await wb_read(dut, 1) == occ0
    assert await wb_read(dut, 2) == occ1
    assert await wb_read(dut, 3) == icc
    assert await wb_read(dut, 5) == intm

    # Address bits [28:7] and [1:0] are ignored, as are byte selects.
    alias = 0x01234000 | (1 << 2) | 3
    assert await wb_read(dut, 1, address=alias) == occ0

    # An unselected write must not alter a selected register.
    await wb_write(dut, 1, 0xFFFFFFFF, address=0x20000004)
    assert await wb_read(dut, 1) == occ0

    # Word 7 has no register of its own and retains the last selected
    # register-read value.
    assert await wb_read(dut, 7) == occ0
    assert await wb_read(dut, 7, address=0x0123401F) == occ0

    # CSR contains only the suspended indication.
    csr = await wb_read(dut, 0)
    assert csr in (0, 2)

    # CRAC resets its command fields and last-read data, then retains the
    # command fields written by software.
    assert await wb_read(dut, 4) == 0
    crac = 0x81250000 | 0xBEEF
    await wb_write(dut, 4, crac)
    assert await wb_read(dut, 4) == ((1 << 31) | (0x25 << 16))


@test()
async def selected_decode_and_no_ack_for_unselected_access(dut):
    await start(dut)

    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = 0x40000000
    dut.wb_data_i.value = 0x12345678
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    for _ in range(6):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        assert int(dut.wb_ack_o.value) == 0
        assert int(dut.wb_err_o.value) == 0

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0

    # A nonzero byte select does not prevent a full-width register write.
    await wb_write(dut, 1, 0x13579BDF)
    assert await wb_read(dut, 1) == 0x13579BDF


@test()
async def interrupt_mask_and_dma_request(dut):
    await start(dut)
    await ClockCycles(dut.clk_i, 16)

    # o3: enabled, DMA enabled, TH=0. An empty output FIFO satisfies the
    # TH=0 level condition.
    await wb_write(dut, 1, 0x00000041)
    await wb_write(dut, 5, 1 << 2)
    await ClockCycles(dut.clk_i, 12)

    assert (int(dut.dma_req_o.value) & 0x1) == 1
    assert int(dut.int_o.value) == 1
    assert await wb_read(dut, 6) == (1 << 2)

    # A DMA acknowledge clears the registered request; when removed, a
    # still-active request is raised again.
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 1
    await ClockCycles(dut.clk_i, 4)
    assert (int(dut.dma_req_o.value) & 0x1) == 0

    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0
    await ClockCycles(dut.clk_i, 5)
    assert (int(dut.dma_req_o.value) & 0x1) == 1

    await wb_write(dut, 5, 0)
    await ClockCycles(dut.clk_i, 4)
    assert int(dut.int_o.value) == 0


@test()
async def threshold_two_does_not_use_empty_edge_flag(dut):
    await start(dut)
    await ClockCycles(dut.clk_i, 16)

    # EN=1 and TH=2. With no FIFO traffic its status is 3; TH=2 only
    # asserts for status zero, even though the output FIFO is empty.
    await wb_write(dut, 1, 0x00000021)
    await wb_write(dut, 5, 1 << 2)
    await ClockCycles(dut.clk_i, 12)

    assert (int(dut.dma_req_o.value) & 0x1) == 0
    assert int(dut.int_o.value) == 0
    assert await wb_read(dut, 6) == 0


@test()
async def cold_reset_request_and_timing(dut):
    await start(dut)

    # Wait for the initial cold-reset sequence to release the codec.
    await ClockCycles(dut.clk_i, 320)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # CSR bit 0 requests a new cold reset.
    await wb_write(dut, 0, 1)
    await ClockCycles(dut.clk_i, 12)
    assert int(dut.ac97_reset_pad_o_.value) == 0

    # The prescaler/counter sequence holds reset low for multiple hundreds
    # of system clocks, then releases it.
    await ClockCycles(dut.clk_i, 180)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await ClockCycles(dut.clk_i, 110)
    assert int(dut.ac97_reset_pad_o_.value) == 1


@test()
async def suspended_detection_and_recovery(dut):
    await start(dut)

    # A stopped bit clock eventually marks the link suspended.
    await ClockCycles(dut.clk_i, 45)
    assert int(dut.suspended_o.value) == 1

    # Toggle the bit clock often enough to clear the idle counter.
    for level in (1, 0, 1, 0, 1, 0, 1, 0):
        await FallingEdge(dut.clk_i)
        dut.bit_clk_pad_i.value = level
        await ClockCycles(dut.clk_i, 3)

    await ClockCycles(dut.clk_i, 8)
    assert int(dut.suspended_o.value) == 0
