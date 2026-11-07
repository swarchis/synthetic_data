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
    assert int(dut.ac97_reset_pad_o_.value) == 0

    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    await ClockCycles(dut.clk_i, 250)


async def wb_access(dut, word, write=False, data=0, address=None, timeout=10):
    """Perform one Wishbone access and return the ACK-cycle read data."""
    if address is None:
        address = word << 2

    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = address
    dut.wb_data_i.value = data
    dut.wb_sel_i.value = 0
    dut.wb_we_i.value = int(write)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    result = None
    acknowledged = False
    for _ in range(timeout):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        assert int(dut.wb_err_o.value) == 0
        if int(dut.wb_ack_o.value):
            acknowledged = True
            result = int(dut.wb_data_o.value)
            break

    assert acknowledged, "Wishbone access did not receive ACK"

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0

    # Let the idle bus state reach the next rising edge before another access.
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    return result


async def assert_unselected_has_no_ack(dut, address):
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = address
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1

    for _ in range(5):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        assert int(dut.wb_ack_o.value) == 0
        assert int(dut.wb_err_o.value) == 0

    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    await RisingEdge(dut.clk_i)
    await ReadOnly()


@cocotb.test()
async def wishbone_registers_and_address_decoding(dut):
    await start(dut)

    assert int(dut.ac97_reset_pad_o_.value) == 1
    assert int(dut.suspended_o.value) == 1

    # Reset values of the implemented, readable configuration registers.
    assert await wb_access(dut, 0) == 0x00000002  # CSR reports suspension
    assert await wb_access(dut, 1) == 0
    assert await wb_access(dut, 2) == 0
    assert await wb_access(dut, 3) == 0
    assert await wb_access(dut, 4) == 0
    assert await wb_access(dut, 5) == 0
    assert await wb_access(dut, 6) == 0

    # Byte selects are ignored. Bits [28:7] and [1:0] do not affect decoding.
    alias_word1 = (0x12345 << 7) | (1 << 2) | 3
    await wb_access(dut, 1, write=True, data=0xA1B2C3D4, address=alias_word1)
    assert await wb_access(dut, 1) == 0xA1B2C3D4

    await wb_access(dut, 2, write=True, data=0xDEADBEEF)
    assert await wb_access(dut, 2) == 0x0000BEEF

    await wb_access(dut, 3, write=True, data=0xFEDCBA98)
    assert await wb_access(dut, 3) == 0x00DCBA98

    # CRAC stores the command fields, while its read-data field resets to zero.
    crac_command = 0x80A50000
    await wb_access(dut, 4, write=True, data=crac_command)
    assert await wb_access(dut, 4) == crac_command

    await wb_access(dut, 4, write=True, data=0x125A1234)
    assert await wb_access(dut, 4) == 0x005A0000

    await wb_access(dut, 5, write=True, data=0xFFFFFFFF)
    assert await wb_access(dut, 5) == 0x1FFFFFFF
    assert int(dut.int_o.value) == 0

    # Writes to INTS and reserved words are ignored.
    await wb_access(dut, 6, write=True, data=0x1FFFFFFF)
    assert await wb_access(dut, 6) == 0
    await wb_access(dut, 7, write=True, data=0xFFFFFFFF)
    assert await wb_access(dut, 7) == 0

    # Word 7 retains the most recently selected register-read source.
    assert await wb_access(dut, 5) == 0x1FFFFFFF
    assert await wb_access(dut, 7) == 0x1FFFFFFF

    # The register-read mux uses bits [4:2], so word 7 follows that last
    # selected register, including subsequent changes to its contents.
    await wb_access(dut, 5, write=True, data=0x01234567)
    assert await wb_access(dut, 7) == 0x01234567

    # Addresses with nonzero [31:29] are not selected.
    await assert_unselected_has_no_ack(dut, (1 << 29) | (1 << 2))

    assert int(dut.wb_err_o.value) == 0


@cocotb.test()
async def reset_and_cold_reset_request(dut):
    await start(dut)

    await wb_access(dut, 1, write=True, data=0xCAFEBABE)
    await wb_access(dut, 2, write=True, data=0x00001234)
    await wb_access(dut, 5, write=True, data=0x00000055)

    # Reset is active low and asynchronously clears registers with reset values.
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    await ClockCycles(dut.clk_i, 3)
    assert int(dut.ac97_reset_pad_o_.value) == 0

    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    await ClockCycles(dut.clk_i, 250)

    assert int(dut.ac97_reset_pad_o_.value) == 1
    assert await wb_access(dut, 1) == 0
    assert await wb_access(dut, 2) == 0
    assert await wb_access(dut, 5) == 0
    assert await wb_access(dut, 4) == 0

    # CSR bit 0 requests a codec cold reset. The request pulls the reset pin
    # low, after which the prescaler/counter sequence releases it.
    await wb_access(dut, 0, write=True, data=1)
    await ClockCycles(dut.clk_i, 4)
    assert int(dut.ac97_reset_pad_o_.value) == 0

    await ClockCycles(dut.clk_i, 230)
    assert int(dut.ac97_reset_pad_o_.value) == 1
    assert int(dut.wb_err_o.value) == 0
