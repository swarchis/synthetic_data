import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10

CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, REMAIN = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18
TXDATA, RXDATA, STATUS, WMARK, AUXOP, POLLCFG = 0x1C, 0x20, 0x24, 0x28, 0x2C, 0x30
POLLIVL, POLLTMO, POLLSTAT, POLLTMR, ERRSTAT, RIS = 0x34, 0x38, 0x3C, 0x40, 0x44, 0x48
IE, MIS, XCTRL, XSTAT = 0x4C, 0x50, 0x54, 0x58


async def start(dut):
    """Start the clock, drive inputs to idle, hold reset for 2 cycles, then release it."""
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def apb_write(dut, addr, data):
    """One APB write (setup, then access); returns after the access cycle's rising edge."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def apb_read(dut, addr):
    """One APB read; returns PRDATA sampled in the access cycle (side effects happen at its end)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def wait_idle(dut, limit=20000):
    """Poll STATUS until BUSY = 0; returns the number of polls."""
    for n in range(limit):
        if (await apb_read(dut, STATUS)) & 1 == 0:
            return n
    assert False, "operation did not finish"


async def wait_status(dut, pred, limit=20000):
    for _ in range(limit):
        s = await apb_read(dut, STATUS)
        if pred(s):
            return s
    assert False, "status condition not reached"


def sbits(byte):
    return [(byte >> (7 - i)) & 1 for i in range(8)]


async def flash(dut, status):
    """Mode-0 flash model: in every frame it shifts out 8 don't-care bits (1) during the opcode and then
    the status byte, MSB first; each bit is driven while SCK is low and held while SCK is high."""
    stream = [1] * 8 + sbits(status)
    in_frame, rises, prev = False, 0, 0
    while True:
        await FallingEdge(dut.PCLK)
        cs, sck = int(dut.cs_n_o.value), int(dut.sck_o.value)
        if cs == 0 and not in_frame:
            in_frame, rises, prev = True, 0, sck
        elif cs == 1:
            in_frame = False
        if in_frame:
            if sck and not prev:
                rises += 1
            prev = sck
            i = rises if sck == 0 else rises - 1
            dut.miso_i.value = stream[i] if 0 <= i < len(stream) else 1
        else:
            dut.miso_i.value = 1


@cocotb.test()
async def ready_wait_uses_last_status_byte(dut):
    await start(dut)
    cocotb.start_soon(flash(dut, 0x00))       # status 0x00: ready (MASK 0x01, MATCH 0x00)
    await apb_write(dut, CTRL, 1)
    await apb_write(dut, CLKDIV, (2 << 8) | 1)
    await apb_write(dut, POLLTMO, 3000)
    await apb_write(dut, LEN, 0)
    await apb_write(dut, CMD, 0xC7 | (1 << 20))    # ready wait, then command frame
    await wait_idle(dut)
    ris = await apb_read(dut, RIS)
    ps = await apb_read(dut, POLLSTAT)
    assert ps & 0xFF == 0x00, f"POLLSTAT={ps:#x}"
    assert (ps >> 8) & 0xF == 1, f"one status byte expected, POLLSTAT={ps:#x}"
    assert ris & 0x1 and not ris & 0x4, f"DONE without TMO expected, RIS={ris:#x}"
