import cocotb
from cocotb.triggers import Timer


async def tick(dut, count=1):
    for unused in range(count):
        dut.clk.value = 0
        await Timer(5, unit="ns")
        dut.clk.value = 1
        await Timer(5, unit="ns")


async def reset(dut):
    dut.clk.value = 0
    dut.rst_n.value = 0
    dut.wb_rst_i.value = 0
    dut.wb_adr_i.value = 0
    dut.wb_dat_i.value = 0
    dut.wb_we_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.ext_scl_low.value = 0
    dut.ext_sda_low.value = 0
    dut.stretch_en.value = 0
    await tick(dut, 4)
    dut.rst_n.value = 1
    await tick(dut, 4)


async def access(dut, addr, value=None):
    dut.wb_adr_i.value = addr
    dut.wb_we_i.value = int(value is not None)
    if value is not None:
        dut.wb_dat_i.value = value
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    await tick(dut)
    assert int(dut.wb_ack_o.value) == 1
    result = int(dut.wb_dat_o.value)
    await tick(dut)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0
    await tick(dut)
    return result


async def command(dut, cmd, byte=None):
    # Clear the previous completion flag before issuing another command.
    await access(dut, 4, 1)
    await tick(dut, 4)
    if byte is not None:
        await access(dut, 3, byte)
    await access(dut, 4, cmd)
    for unused in range(1000):
        status = await access(dut, 4)
        if status & 1:
            assert not status & 0x20, f"arbitration lost, status={status:#x}"
            return status
    assert False, "I2C command did not complete"


@cocotb.test()
async def registers_and_external_bus(dut):
    await reset(dut)
    for address, expected in ((0, 255), (1, 255), (2, 0), (5, 0), (6, 0), (7, 0)):
        assert await access(dut, address) == expected
    await access(dut, 4, 0xf8)
    assert await access(dut, 6) == 0
    for addr, value in ((0, 0x12), (1, 0x34), (2, 0x35), (3, 0xa5)):
        await access(dut, addr, value)
    for addr, value in ((0, 0x12), (1, 0x34), (2, 0x35), (5, 0xa5)):
        assert await access(dut, addr) == value
    dut.ext_sda_low.value = 1
    await tick(dut, 20)
    assert int(dut.sda.value) == 0
    assert (await access(dut, 4)) & 0x40
    dut.ext_sda_low.value = 0
    await tick(dut, 20)
    assert not ((await access(dut, 4)) & 0x40)
    dut.ext_scl_low.value = 1
    await tick(dut, 2)
    assert int(dut.scl.value) == 0
    dut.ext_scl_low.value = 0
    dut.wb_rst_i.value = 1
    await tick(dut, 2)
    dut.wb_rst_i.value = 0
    assert await access(dut, 0) == 255
    assert await access(dut, 1) == 255
    assert await access(dut, 2) == 0


@cocotb.test()
async def addressed_write_read_and_nack(dut):
    await reset(dut)
    await access(dut, 0, 9)
    await access(dut, 1, 0)
    await access(dut, 2, 0xc0)
    status = await command(dut, 0x90, 0xa0)
    assert not status & 0x80
    assert not (await command(dut, 0x10, 3)) & 0x80
    for byte in (0x96, 0x3c, 0xa5, 0x5a):
        assert not (await command(dut, 0x10, byte)) & 0x80
    await command(dut, 0x40)
    assert not (await command(dut, 0x90, 0xa0)) & 0x80
    assert not (await command(dut, 0x10, 3)) & 0x80
    assert not (await command(dut, 0x90, 0xa1)) & 0x80
    for index, byte in enumerate((0x96, 0x3c, 0xa5, 0x5a)):
        await command(dut, 0x68 if index == 3 else 0x20)
        assert await access(dut, 3) == byte
    status = await command(dut, 0xd0, 0xa2)
    assert status & 0x80, "unmatched target address must NACK"


@cocotb.test()
async def wishbone_ack_and_interrupt(dut):
    await reset(dut)
    # A sustained bus request is acknowledged on alternating clocks.
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for expected in (1, 0, 1, 0, 1, 0):
        await tick(dut)
        assert int(dut.wb_ack_o.value) == expected
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    await tick(dut, 2)
    # Disabled writes to CR must be discarded.
    await access(dut, 4, 0xf8)
    assert await access(dut, 6) == 0
    await access(dut, 0, 9)
    await access(dut, 1, 0)
    await access(dut, 2, 0xc0)
    assert not (await command(dut, 0xd0, 0xa0)) & 0x80
    await tick(dut, 4)
    assert int(dut.wb_inta_o.value) == 1
    await access(dut, 2, 0x80)
    await tick(dut, 3)
    assert int(dut.wb_inta_o.value) == 0
    assert (await access(dut, 4)) & 1
    await access(dut, 2, 0xc0)
    await tick(dut, 3)
    assert int(dut.wb_inta_o.value) == 1
    await access(dut, 4, 1)
    await tick(dut, 4)
    assert not ((await access(dut, 4)) & 1)
    assert int(dut.wb_inta_o.value) == 0


@cocotb.test()
async def stretched_pointer_wrap_and_master_reset(dut):
    await reset(dut)
    await access(dut, 0, 9)
    await access(dut, 1, 0)
    await access(dut, 2, 0x80)
    dut.stretch_en.value = 1
    assert not (await command(dut, 0x90, 0xa0)) & 0x80
    assert not (await command(dut, 0x10, 2)) & 0x80
    for value in (0x31, 0xc7, 0x5a):
        assert not (await command(dut, 0x10, value)) & 0x80
    await command(dut, 0x40)
    # Synchronous Wishbone reset must not erase the target's memory.
    dut.wb_rst_i.value = 1
    await tick(dut, 2)
    dut.wb_rst_i.value = 0
    await access(dut, 0, 9)
    await access(dut, 1, 0)
    await access(dut, 2, 0x80)
    assert not (await command(dut, 0x90, 0xa0)) & 0x80
    assert not (await command(dut, 0x10, 0xfe)) & 0x80
    assert not (await command(dut, 0x90, 0xa1)) & 0x80
    for index, value in enumerate((0x31, 0xc7, 0x5a)):
        await command(dut, 0x68 if index == 2 else 0x20)
        assert await access(dut, 3) == value


@cocotb.test()
async def arbitration_loss_and_recovery(dut):
    await reset(dut)
    await access(dut, 0, 31)
    await access(dut, 1, 0)
    await access(dut, 2, 0xc0)
    await access(dut, 3, 0xa0)
    await access(dut, 4, 0x90)
    # After START, the first transmitted bit is 1. Compete for SDA while SCL is low.
    for unused in range(500):
        await tick(dut)
        if not int(dut.scl.value):
            break
    else:
        assert False, "START did not finish"
    dut.ext_sda_low.value = 1
    for unused in range(200):
        await tick(dut, 4)
        status = await access(dut, 4)
        if status & 0x20:
            break
    else:
        assert False, "arbitration loss not reported"
    assert status & 1
    await tick(dut, 4)
    assert int(dut.wb_inta_o.value) == 1
    dut.ext_sda_low.value = 0
    await tick(dut, 40)
    assert (await access(dut, 4)) & 0x20
    await access(dut, 4, 1)
    await tick(dut, 4)
    assert (await access(dut, 4)) & 0x20
    assert not (await command(dut, 0xd0, 0xa0)) & 0xa0


@cocotb.test()
async def external_clock_hold_and_async_reset(dut):
    await reset(dut)
    await access(dut, 0, 31)
    await access(dut, 1, 0)
    await access(dut, 2, 0x80)
    await access(dut, 3, 0xa0)
    await access(dut, 4, 0x90)
    for unused in range(500):
        await tick(dut)
        if not int(dut.scl.value):
            break
    else:
        assert False, "START did not finish"
    dut.ext_scl_low.value = 1
    await tick(dut, 400)
    status = await access(dut, 4)
    assert int(dut.scl.value) == 0 and status & 2 and not status & 1
    dut.ext_scl_low.value = 0
    for unused in range(1000):
        status = await access(dut, 4)
        if status & 1:
            break
    else:
        assert False, "clock-held transfer did not resume"
    assert not status & 0xa0
    # Asynchronous reset releases both bus lines without another clock edge.
    dut.rst_n.value = 0
    await Timer(1, unit="ns")
    assert int(dut.scl.value) == 1 and int(dut.sda.value) == 1
    assert int(dut.wb_inta_o.value) == 0
    await tick(dut, 3)
    dut.rst_n.value = 1
    await tick(dut, 3)
    assert await access(dut, 0) == 255
    assert await access(dut, 1) == 255
    assert await access(dut, 2) == 0
    assert await access(dut, 5) == 0
    assert await access(dut, 6) == 0
