from cocotb import start_soon, test
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10


async def start_dut(dut):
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
    await ClockCycles(dut.clk_i, 5)


async def wb_write(dut, address, data, sel=0):
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = address
    dut.wb_data_i.value = data
    dut.wb_sel_i.value = sel
    dut.wb_we_i.value = 1
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    acknowledged = False
    for _ in range(8):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        assert int(dut.wb_err_o.value) == 0
        if int(dut.wb_ack_o.value):
            acknowledged = True
            break

    assert acknowledged, f"write to {address:#x} did not acknowledge"

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0


async def wb_read(dut, address):
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = address
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    acknowledged = False
    value = 0
    for _ in range(8):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        assert int(dut.wb_err_o.value) == 0
        if int(dut.wb_ack_o.value):
            value = int(dut.wb_data_o.value)
            acknowledged = True
            break

    assert acknowledged, f"read from {address:#x} did not acknowledge"

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    return value


async def rejected_write(dut, address, data):
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = address
    dut.wb_data_i.value = data
    dut.wb_we_i.value = 1
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    for _ in range(6):
        await RisingEdge(dut.clk_i)
        await Timer(1, unit="ns")
        assert int(dut.wb_ack_o.value) == 0
        assert int(dut.wb_err_o.value) == 0

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0


@test()
async def wishbone_registers_and_address_decode(dut):
    await start_dut(dut)

    # Let the stopped bit clock be recognized as suspended.
    await ClockCycles(dut.clk_i, 45)
    assert int(dut.suspended_o.value) == 1

    # Reset values for the readable configuration and control registers.
    assert await wb_read(dut, 0x00) == 0x2
    assert await wb_read(dut, 0x04) == 0
    assert await wb_read(dut, 0x08) == 0
    assert await wb_read(dut, 0x0C) == 0
    assert await wb_read(dut, 0x10) == 0
    assert await wb_read(dut, 0x14) == 0

    # Writes accept all bytes regardless of wb_sel_i. Bits [28:7] and [1:0]
    # are ignored by address decoding.
    occ0 = 0xA5C37E19
    occ1 = 0xFEDC
    icc = 0x91B2D3
    intm = 0x1ABCDEFF
    await wb_write(dut, 0x00123405, occ0, sel=0)
    await wb_write(dut, 0x00123409, 0x1234FEDC, sel=1)
    await wb_write(dut, 0x0012340D, 0xFF91B2D3, sel=2)
    await wb_write(dut, 0x00123415, intm, sel=4)

    assert await wb_read(dut, 0x00123404) == occ0
    assert await wb_read(dut, 0x00123408) == occ1
    assert await wb_read(dut, 0x0012340C) == icc
    assert await wb_read(dut, 0x00123414) == (intm & 0x1FFFFFFF)

    # Bits [4:2] == 7 has no register and retains the prior register read value.
    assert await wb_read(dut, 0x0012341C) == (intm & 0x1FFFFFFF)

    # CRAC's readable command fields are stored; its last-read data is reset
    # to zero and no codec read can complete with the bit clock stopped.
    crac_command = 0x805A0000
    await wb_write(dut, 0x10, crac_command)
    assert await wb_read(dut, 0x10) == crac_command

    # Word 6 is read-only. An unselected write must not be acknowledged.
    await rejected_write(dut, 0x20000000, 0xFFFFFFFF)
    await wb_write(dut, 0x18, 0xFFFFFFFF)
    assert await wb_read(dut, 0x14) == (intm & 0x1FFFFFFF)


@test()
async def output_fifo_level_interrupt_and_dma(dut):
    await start_dut(dut)

    # o3: enabled, DMA enabled, TH=3 (FIFO empty is the level condition).
    # With its FIFO empty, the level source and DMA request should assert.
    await wb_write(dut, 0x04, 0x00000071)
    await wb_write(dut, 0x14, 1 << 2)
    await ClockCycles(dut.clk_i, 8)

    assert (int(dut.dma_req_o.value) & 1) == 1
    assert int(dut.int_o.value) == 1

    status = await wb_read(dut, 0x18)
    assert status & (1 << 2)
    assert int(dut.wb_err_o.value) == 0

    # Acknowledging a DMA request clears its registered output while ACK is
    # asserted. With the level condition still true, it is requested again
    # after ACK is removed.
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 1
    await ClockCycles(dut.clk_i, 3)
    assert (int(dut.dma_req_o.value) & 1) == 0

    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0
    await ClockCycles(dut.clk_i, 5)
    assert (int(dut.dma_req_o.value) & 1) == 1

    # Pushing into o3 is a valid selected FIFO write, and does not set an
    # error response.
    await wb_write(dut, 0x20, 0x12345678)
    assert int(dut.wb_err_o.value) == 0


@test()
async def cold_reset_request(dut):
    await start_dut(dut)

    # The cold-reset output starts low and rises after the prescaler/counter
    # sequence has completed.
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await ClockCycles(dut.clk_i, 280)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # CSR bit 0 requests another codec cold reset.
    await wb_write(dut, 0x00, 1)
    await ClockCycles(dut.clk_i, 4)
    assert int(dut.ac97_reset_pad_o_.value) == 0

    await ClockCycles(dut.clk_i, 220)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await ClockCycles(dut.clk_i, 60)
    assert int(dut.ac97_reset_pad_o_.value) == 1


@test()
async def suspend_detection_and_resume_clock_activity(dut):
    await start_dut(dut)

    await ClockCycles(dut.clk_i, 45)
    assert int(dut.suspended_o.value) == 1
    assert await wb_read(dut, 0x00) == 0x2

    # Toggle the bit clock with each level held across multiple system clocks.
    for _ in range(5):
        await FallingEdge(dut.clk_i)
        dut.bit_clk_pad_i.value = 1
        await ClockCycles(dut.clk_i, 2)
        await FallingEdge(dut.clk_i)
        dut.bit_clk_pad_i.value = 0
        await ClockCycles(dut.clk_i, 2)

    await ClockCycles(dut.clk_i, 8)
    assert int(dut.suspended_o.value) == 0
    assert await wb_read(dut, 0x00) == 0

    # Once the bit clock stops again, the idle detector suspends the link.
    await ClockCycles(dut.clk_i, 45)
    assert int(dut.suspended_o.value) == 1
    assert await wb_read(dut, 0x00) == 0x2
