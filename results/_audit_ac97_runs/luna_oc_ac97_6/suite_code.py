import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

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


def word_addr(word, upper=0, low=0):
    return (upper << 7) | (word << 2) | low


async def wb_access(dut, word, write=False, data=0, address=None, sel=15, limit=8):
    if address is None:
        address = word_addr(word)

    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = address
    dut.wb_data_i.value = data
    dut.wb_sel_i.value = sel
    dut.wb_we_i.value = int(write)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    result = None
    for _ in range(limit):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        if int(dut.wb_ack_o.value):
            result = int(dut.wb_data_o.value)
            break

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    dut.wb_sel_i.value = 0

    if result is None:
        raise AssertionError("Wishbone access was not acknowledged")
    assert int(dut.wb_err_o.value) == 0
    return result


async def wb_no_ack(dut, address, write=False, data=0, cycles=6):
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = address
    dut.wb_data_i.value = data
    dut.wb_we_i.value = int(write)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    for _ in range(cycles):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        assert int(dut.wb_ack_o.value) == 0

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0


@cocotb.test()
async def register_access_and_address_decode(dut):
    await start(dut)

    assert int(dut.wb_err_o.value) == 0
    assert int(dut.ac97_reset_pad_o_.value) == 0

    # The upper address bits and the low two bits do not affect the word.
    occ0 = 0xA1B2C3D4
    await wb_access(
        dut, 1, write=True, data=occ0, sel=0,
        address=word_addr(1, upper=0x12345, low=3)
    )
    assert await wb_access(dut, 1, address=word_addr(1, upper=0x54321, low=1)) == occ0

    # OCC1 is written from only the low 16 bits.
    await wb_access(dut, 2, write=True, data=0xDEAD5678)
    assert await wb_access(dut, 2) == 0x5678

    # ICC is 24 bits wide.
    await wb_access(dut, 3, write=True, data=0xFEDCBA98)
    assert await wb_access(dut, 3) == 0x00DCBA98

    # INTM is 29 bits wide.
    await wb_access(dut, 5, write=True, data=0xFFFFFFFF)
    assert await wb_access(dut, 5) == 0x1FFFFFFF

    # CRAC exposes its read/write selector and address, with reset last-read data.
    crac = 0x80ABCAFE
    await wb_access(dut, 4, write=True, data=crac)
    expected_crac = 0x80000000 | (((crac >> 16) & 0x7F) << 16)
    assert await wb_access(dut, 4) == expected_crac

    # Word 7 holds the previous register-read value.
    assert await wb_access(dut, 7) == expected_crac

    # Word 8's ordinary register read selection is bits [4:2], i.e. CSR.
    assert await wb_access(dut, 8) == 0

    # Writes to INTS are ignored; it remains zero in this test.
    await wb_access(dut, 6, write=True, data=0x1FFFFFFF)
    assert await wb_access(dut, 6) == 0

    # Unselected accesses must not be acknowledged or modify registers.
    await wb_no_ack(dut, (1 << 29) | word_addr(1), write=True, data=0)
    await wb_no_ack(dut, (1 << 29) | word_addr(1))
    assert await wb_access(dut, 1) == occ0


@cocotb.test()
async def fifo_overrun_interrupt_and_dma(dut):
    await start(dut)

    # Enable o3 and its DMA request. TH=0 is the default threshold.
    await wb_access(dut, 1, write=True, data=0x41)
    await ClockCycles(dut.clk_i, 4)

    # Four words fill the four-word FIFO; the next push sets its overrun source.
    for value in (0x11112222, 0x33334444, 0x55556666, 0x77778888, 0x9999AAAA):
        await wb_access(dut, 8, write=True, data=value)

    await ClockCycles(dut.clk_i, 6)
    status = await wb_access(dut, 6)
    assert status & (1 << 4), "o3 overrun interrupt status was not set"
    assert int(dut.dma_req_o.value) & 1, "o3 DMA request was not asserted"

    # Masking the sticky overrun status must cause the interrupt output to assert.
    await wb_access(dut, 5, write=True, data=1 << 4)
    await ClockCycles(dut.clk_i, 4)
    assert int(dut.int_o.value) == 1


@cocotb.test()
async def suspend_status_and_cold_reset_request(dut):
    await start(dut)

    # With no bit-clock transitions, the controller reports the link suspended.
    await ClockCycles(dut.clk_i, 40)
    assert int(dut.suspended_o.value) == 1
    assert await wb_access(dut, 0) == 2

    # The cold-reset output rises after its startup delay.
    await ClockCycles(dut.clk_i, 220)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # CSR bit 0 requests another cold reset.
    await wb_access(dut, 0, write=True, data=1)
    await ClockCycles(dut.clk_i, 4)
    assert int(dut.ac97_reset_pad_o_.value) == 0

    await ClockCycles(dut.clk_i, 220)
    assert int(dut.ac97_reset_pad_o_.value) == 1
