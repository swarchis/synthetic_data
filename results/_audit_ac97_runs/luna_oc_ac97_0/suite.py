import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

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
    await ClockCycles(dut.clk_i, 4)


async def wb_transfer(dut, word, write=False, data=0, addr=None, sel=0):
    """Perform one Wishbone transfer and return wb_data_o at acknowledgement."""
    await ClockCycles(dut.clk_i, 2)
    if addr is None:
        addr = word << 2

    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = addr
    dut.wb_data_i.value = data
    dut.wb_sel_i.value = sel
    dut.wb_we_i.value = int(write)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    result = None
    for _ in range(8):
        await RisingEdge(dut.clk_i)
        await Timer(1, units="ns")
        if int(dut.wb_ack_o.value):
            result = int(dut.wb_data_o.value)
            break

    assert result is not None, "Wishbone transfer was not acknowledged"

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    await ClockCycles(dut.clk_i, 2)
    return result


async def wb_write(dut, word, data, addr=None, sel=0):
    await wb_transfer(dut, word, write=True, data=data, addr=addr, sel=sel)


async def wb_read(dut, word, addr=None):
    return await wb_transfer(dut, word, write=False, addr=addr)


@cocotb.test()
async def wishbone_registers_and_decode(dut):
    await start(dut)

    # Reset values and normal register writes/reads.
    assert await wb_read(dut, 0) == 0
    assert await wb_read(dut, 1) == 0
    assert await wb_read(dut, 2) == 0
    assert await wb_read(dut, 3) == 0
    assert await wb_read(dut, 4) == 0
    assert await wb_read(dut, 5) == 0
    assert await wb_read(dut, 6) == 0

    occ0 = 0xA5C37E19
    occ1 = 0xDEADBEEF
    icc = 0x005A963C
    intm = 0x1234567

    # Byte selects are specified to be ignored.
    await wb_write(dut, 1, occ0, sel=0)
    await wb_write(dut, 2, occ1, sel=0b0010)
    await wb_write(dut, 3, icc, sel=0b1000)
    await wb_write(dut, 5, intm, sel=0b0101)

    assert await wb_read(dut, 1) == occ0
    assert await wb_read(dut, 2) == (occ1 & 0xFFFF)
    assert await wb_read(dut, 3) == (icc & 0xFFFFFF)
    assert await wb_read(dut, 5) == (intm & 0x1FFFFFFF)

    # Bits [28:7] and [1:0] do not affect the word decode.
    odd_addr = 0x13579AC0 | (1 << 2) | 3
    await wb_write(dut, 1, 0xCAFEBABE, addr=odd_addr)
    assert await wb_read(dut, 1, addr=odd_addr) == 0xCAFEBABE

    # FIFO-word register reads use address bits [4:2], not the full word number.
    assert await wb_read(dut, 9) == 0xCAFEBABE

    # Address bits [4:2] == 7 retain the previous selected register value.
    assert await wb_read(dut, 7) == 0xCAFEBABE

    # Unselected accesses must not acknowledge.
    await ClockCycles(dut.clk_i, 2)
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = 1 << 29
    dut.wb_data_i.value = 0xFFFFFFFF
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for _ in range(6):
        await RisingEdge(dut.clk_i)
        await Timer(1, units="ns")
        assert int(dut.wb_ack_o.value) == 0
    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    await ClockCycles(dut.clk_i, 3)
    assert int(dut.wb_err_o.value) == 0


@cocotb.test()
async def dma_interrupt_status_and_clear(dut):
    await start(dut)

    # o3: enabled, DMA enabled, threshold 3. Its initially empty FIFO is
    # the edge condition for threshold 3.
    await wb_write(dut, 1, 0x71)
    await ClockCycles(dut.clk_i, 12)
    assert (int(dut.dma_req_o.value) & 1) == 1

    # Acknowledge the request, then release the acknowledge and check that
    # the still-active request is raised again.
    dut.dma_ack_i.value = 1
    await ClockCycles(dut.clk_i, 4)
    assert (int(dut.dma_req_o.value) & 1) == 0
    dut.dma_ack_i.value = 0
    await ClockCycles(dut.clk_i, 5)
    assert (int(dut.dma_req_o.value) & 1) == 1

    # The o3 level source is INTS bit 2. Masking it raises the interrupt.
    await wb_write(dut, 5, 1 << 2)
    await ClockCycles(dut.clk_i, 5)
    assert (await wb_read(dut, 6) & (1 << 2)) != 0
    await ClockCycles(dut.clk_i, 3)
    assert int(dut.int_o.value) == 1

    # Disable o3 so its level source no longer re-sets the sticky status.
    await wb_write(dut, 1, 0)
    dut.dma_ack_i.value = 1
    await ClockCycles(dut.clk_i, 6)
    assert (int(dut.dma_req_o.value) & 1) == 0

    # Reading INTS returns the old status and clears it. With the channel
    # disabled, it remains clear on the following read.
    status = await wb_read(dut, 6)
    assert (status & (1 << 2)) != 0
    assert await wb_read(dut, 6) == 0
    await ClockCycles(dut.clk_i, 4)
    assert int(dut.int_o.value) == 0


@cocotb.test()
async def cold_reset_suspend_and_resume(dut):
    await start(dut)

    # With the bit clock stopped, the link becomes suspended.
    await ClockCycles(dut.clk_i, 50)
    assert int(dut.suspended_o.value) == 1
    assert (await wb_read(dut, 0) & 2) == 2

    # Cold reset is held low after system reset, then released after the
    # prescaler/counter sequence.
    await ClockCycles(dut.clk_i, 230)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # CSR bit 0 requests a new cold reset.
    await wb_write(dut, 0, 1)
    await ClockCycles(dut.clk_i, 5)
    assert int(dut.ac97_reset_pad_o_.value) == 0
    await ClockCycles(dut.clk_i, 230)
    assert int(dut.ac97_reset_pad_o_.value) == 1

    # CSR bit 1 requests resume while suspended. The resume sync pulse is
    # asserted, then removed after the resume-counter interval.
    await wb_write(dut, 0, 2)
    await ClockCycles(dut.clk_i, 12)
    assert int(dut.sync_pad_o.value) == 1
    await ClockCycles(dut.clk_i, 330)
    assert int(dut.sync_pad_o.value) == 0
    assert int(dut.suspended_o.value) == 1
