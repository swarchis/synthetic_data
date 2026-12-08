import cocotb
from cocotb.triggers import Timer


async def step(dut, count=1):
    for unused in range(count):
        dut.PCLK.value = 0
        await Timer(5, unit="ns")
        dut.PCLK.value = 1
        await Timer(5, unit="ns")
        dut.PCLK.value = 0


async def reset(dut):
    dut.PCLK.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.sck_i.value = 0
    dut.cs_n_i.value = 1
    dut.mosi_i.value = 0
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    await step(dut, 3)
    dut.PRESETn.value = 1
    await step(dut, 4)


async def write(dut, addr, data):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await step(dut)
    dut.PENABLE.value = 1
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def peek(dut, addr):
    dut.PADDR.value = addr
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def read(dut, addr):
    value = await peek(dut, addr)
    await step(dut)
    dut.PENABLE.value = 1
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def begin(dut, mode):
    dut.sck_i.value = (mode >> 1) & 1
    dut.cs_n_i.value = 1
    await step(dut, 6)
    dut.cs_n_i.value = 0
    await step(dut, 6)


async def end(dut):
    dut.cs_n_i.value = 1
    await step(dut, 6)


async def transfer(dut, mode, width, lsb, rx, tx=None, bits=None):
    if bits is None:
        bits = width
    idle = (mode >> 1) & 1
    phase = mode & 1
    for k in range(bits):
        pos = k if lsb else width - 1 - k
        dut.mosi_i.value = (rx >> pos) & 1
        dut.sck_i.value = 1 - idle
        await step(dut, 5)
        if tx is not None:
            assert int(dut.miso_oe.value) == 1
            assert int(dut.miso_o.value) == ((tx >> pos) & 1), (mode, width, lsb, k)
        dut.sck_i.value = idle
        await step(dut, 5)
        if phase and tx is not None:
            assert int(dut.miso_o.value) == ((tx >> pos) & 1), (mode, width, lsb, k)


@cocotb.test()
async def registers_bus_and_interrupt(dut):
    await reset(dut)
    defaults = [(0, 0), (4, 0), (8, 0), (0x0c, 0), (0x10, 0),
                (0x14, 0), (0x18, 0xffffffff), (0x1c, 0), (0x20, 1),
                (0x24, 2), (0x28, 0), (0x2c, 0), (0x30, 0x53540100), (0x34, 0)]
    for addr, expected in defaults:
        assert await read(dut, addr) == expected, (addr, expected)
    assert int(dut.PREADY.value) == 1
    for addr, mask in [(0, 1), (8, 0x1f), (0x18, 0xffffffff),
                       (0x1c, 0xff0fff), (0x20, 0x77), (0x28, 0x1ff)]:
        await write(dut, addr, 0xffffffff)
        assert await read(dut, addr | 0xabc00103) == mask, addr
    await write(dut, 0, 0)
    await write(dut, 0x20, 1)
    await write(dut, 0x28, 0)
    await write(dut, 8, 0x15)
    dut.PADDR.value = 8
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x15
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x15
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await write(dut, 4, 1)
    assert (await read(dut, 0x0c)) & 0x200
    await write(dut, 4, 0)
    assert (await read(dut, 0x0c)) & 0x200
    await write(dut, 4, 3)
    assert (await read(dut, 0x0c)) & 0x200 == 0
    await write(dut, 0x28, 2)
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x2c) == 2
    await step(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x10, 0xa5)
    await step(dut, 2)
    assert (await read(dut, 0x24)) & 2 == 0
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x20, 0x101)
    await step(dut, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x24, 0x1ff)
    assert await read(dut, 0x24) == 2
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.IRQ.value) == 0
    assert int(dut.miso_o.value) == 0 and int(dut.miso_oe.value) == 0
    assert await peek(dut, 0x18) == 0xffffffff


@cocotb.test()
async def modes_sizes_orders_and_latched_configuration(dut):
    for mode in range(4):
        for size in range(4):
            width = [8, 16, 32, 32][size]
            for lsb in range(2):
                await reset(dut)
                cfg = mode | (size << 2) | (lsb << 4)
                tx = 0xd269a53c & ((1 << width) - 1)
                rx = 0x96c13ae5 & ((1 << width) - 1)
                await write(dut, 8, cfg)
                await write(dut, 0x10, tx)
                await write(dut, 0x10, 0x55aa00ff)
                await write(dut, 4, 1)
                await write(dut, 0, 1)
                await begin(dut, mode)
                assert int(dut.miso_oe.value) == 1
                assert (await read(dut, 0x0c)) & 0x200 == 0
                await write(dut, 8, cfg ^ 0x1f)
                await transfer(dut, mode, width, lsb, rx, tx)
                status = await read(dut, 0x0c)
                assert (status >> 24) & 0xff == 1
                assert status & 7 == 1
                assert await read(dut, 0x14) == rx
                await end(dut)
                assert int(dut.miso_oe.value) == 0 and int(dut.miso_o.value) == 0
                assert (await read(dut, 0x24)) & 0x1a8 == 0x180


@cocotb.test()
async def fifo_errors_abort_and_unarmed(dut):
    await reset(dut)
    for value in [0x11, 0x22, 0x33, 0x44, 0x55]:
        await write(dut, 0x10, value)
    assert (await read(dut, 0x0c) >> 4) & 7 == 4
    assert (await read(dut, 0x24)) & 0x10
    await write(dut, 0x20, 0x101)
    assert (await read(dut, 0x0c) >> 4) & 7 == 0
    assert await read(dut, 0x20) == 1
    await write(dut, 0x10, 0x73)
    await write(dut, 0, 1)
    await begin(dut, 0)
    assert int(dut.miso_oe.value) == 0 and int(dut.miso_o.value) == 0
    for value in [0x81, 0x42, 0x24, 0x18, 0xe7]:
        await transfer(dut, 0, 8, 0, value)
    status = await read(dut, 0x0c)
    assert status & 7 == 4 and (status >> 24) & 0xff == 5
    assert (status >> 4) & 7 == 1
    assert (await read(dut, 0x24)) & 4
    assert await peek(dut, 0x14) == 0x81
    await step(dut, 4)
    assert await peek(dut, 0x14) == 0x81
    assert await read(dut, 0x14) == 0x81
    await transfer(dut, 0, 8, 0, 0xa6)
    for value in [0x42, 0x24, 0x18, 0xa6]:
        assert await read(dut, 0x14) == value
    await transfer(dut, 0, 8, 0, 0xa0, bits=3)
    assert (await read(dut, 0x0c) >> 16) & 0x1f == 3
    await end(dut)
    assert (await read(dut, 0x24)) & 0x120 == 0x120
    await write(dut, 0x24, 0x1fc)
    assert (await read(dut, 0x24)) & 0x1fc == 0
    await begin(dut, 0)
    await transfer(dut, 0, 8, 0, 0xc3, bits=2)
    await write(dut, 0, 0)
    await step(dut, 2)
    assert (await read(dut, 0x0c)) & 0x001f0100 == 0
    assert int(dut.miso_oe.value) == 0


@cocotb.test()
async def underrun_prefetch_and_timeout(dut):
    await reset(dut)
    await write(dut, 0x18, 0x96)
    await write(dut, 8, 1)
    await write(dut, 4, 1)
    await write(dut, 0, 1)
    await begin(dut, 1)
    assert int(dut.miso_o.value) == 0
    await transfer(dut, 1, 8, 0, 0x35, 0x96)
    assert (await read(dut, 0x24)) & 8
    await write(dut, 0x10, 0x3c)
    await transfer(dut, 1, 8, 0, 0x64, 0x3c)
    await end(dut)
    await write(dut, 0x24, 0x1fc)
    await write(dut, 8, 0)
    await write(dut, 0x10, 0xa5)
    await write(dut, 4, 1)
    await begin(dut, 0)
    assert (await read(dut, 0x0c) >> 4) & 7 == 0
    assert (await read(dut, 0x24)) & 8 == 0
    await transfer(dut, 0, 8, 0, 0x71, 0xa5)
    assert (await read(dut, 0x24)) & 8
    await end(dut)
    await write(dut, 0x24, 0x1fc)
    await write(dut, 0x1c, 3)
    await begin(dut, 0)
    await end(dut)
    await step(dut, 10)
    assert (await read(dut, 0x24)) & 0x40
    await write(dut, 0x24, 0x40)
    await write(dut, 0x1c, 0)
    await begin(dut, 0)
    await end(dut)
    await step(dut, 20)
    assert (await read(dut, 0x24)) & 0x40 == 0


@cocotb.test()
async def synchronized_start_arm_priority_and_irq(dut):
    await reset(dut)
    await write(dut, 0x28, 0x80)
    await write(dut, 0x10, 0x81)
    await write(dut, 0, 1)
    dut.cs_n_i.value = 0
    await step(dut, 2)
    assert int(dut.miso_oe.value) == 0
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 4
    dut.PWDATA.value = 1
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert int(dut.miso_oe.value) == 0
    assert int(dut.IRQ.value) == 0
    status = await peek(dut, 0x0c)
    assert status & 0x300 == 0x300
    assert (status >> 4) & 7 == 1
    assert (await peek(dut, 0x24)) & 0x80
    await step(dut)
    assert int(dut.IRQ.value) == 1
    await end(dut)
    await write(dut, 0x24, 0x80)
    await step(dut, 2)
    assert int(dut.IRQ.value) == 0
    dut.cs_n_i.value = 0
    await step(dut, 2)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x24
    dut.PWDATA.value = 0x80
    await step(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert int(dut.miso_oe.value) == 1
    assert int(dut.miso_o.value) == 1
    status = await peek(dut, 0x0c)
    assert status & 0x200 == 0
    assert (status >> 4) & 7 == 0
    assert (await peek(dut, 0x24)) & 0x80
    await end(dut)
