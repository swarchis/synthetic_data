import random
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, Timer

T = 2          # DIV = 1
CSS = 1        # CSTIME reset value 0x00030101
NHDR = 8 + 24 + 2   # opcode + 3 addr bytes + 2 dummy cells

class Drv:
    def __init__(s, dut):
        s.dut = dut; s.n = 0; s.F = None; s.late = 0; s.data = 0; s.hdr = 1
        s.rng = random.Random(7); s.used = {}
    def f(s, E):
        # desired value used by controller at edge E (None -> noise)
        if s.F is None: return None
        r = E - s.F
        base = (CSS + 1) * T
        if r < base: return None
        k, ph = divmod(r - base, 2 * T)
        want_ph = (2 * T) if s.late else T
        # sample edge of cell k is C_k + T (late0) or C_k + 2T == next cell start (late1)
        if s.late:
            if ph != 0 or k == 0: return None
            k -= 1
        else:
            if ph != T: return None
        if k < NHDR: return s.hdr
        j = k - NHDR
        if j < 8: return (s.data >> (7 - j)) & 1
        return None
    async def run(s):
        d = s.dut
        while True:
            await RisingEdge(d.PCLK)
            s.n += 1
            await Timer(1, "ns")
            if s.F is None and int(d.cs_n_o.value) == 0:
                s.F = s.n
            v = s.f(s.n + 3)
            if v is None: v = s.rng.randint(0, 1)
            else: s.used[s.n + 3] = v
            d.miso_i.value = v

async def apb(dut, addr, data=None):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1; dut.PENABLE.value = 0; dut.PADDR.value = addr
    dut.PWRITE.value = 1 if data is not None else 0
    dut.PWDATA.value = data or 0
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, "ns")
    rd = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    return rd

async def one(dut, late, poll, data, hdr):
    cocotb.start_soon(Clock(dut.PCLK, 10, "ns").start())
    for sgn in ("PSEL", "PENABLE", "PWRITE", "PADDR", "PWDATA", "miso_i"):
        getattr(dut, sgn).value = 0
    dut.PRESETn.value = 0
    await Timer(25, "ns"); dut.PRESETn.value = 1
    drv = Drv(dut); drv.late = late; drv.data = data; drv.hdr = hdr
    cocotb.start_soon(drv.run())
    await apb(dut, 0x00, 0x1 | (late << 2))
    await apb(dut, 0x04, 1)
    await apb(dut, 0x10, 0x123456)
    await apb(dut, 0x14, 1)
    await apb(dut, 0x24, 0x00000108)   # BIT0, POL=1, MAXPOLL=1
    cmd = (1 << 31) | (2 << 12) | (1 << 8) | 0x0B | (poll << 17)
    await apb(dut, 0x0C, cmd)
    for _ in range(400):
        st = await apb(dut, 0x20)
        if (st & 1) == 0: break
    rx = await apb(dut, 0x1C)
    ps = await apb(dut, 0x28)
    st = await apb(dut, 0x20)
    exp = data
    got = (ps & 0xFF) if poll else rx & 0xFF
    dut._log.info("LATE=%d POLL=%d hdr_samples=%d data=0x%02x -> %s=0x%02x STATUS=%08x POLLSTAT=%04x F=%s nsamp=%d",
                  late, poll, hdr, data, "POLLSTAT.LAST" if poll else "RXDATA", got, st, ps, drv.F, len(drv.used))
    assert got == exp

@cocotb.test()
async def late0_read_hdr1(dut): await one(dut, 0, 0, 0x0F, 1)
@cocotb.test()
async def late0_read_hdr0(dut): await one(dut, 0, 0, 0xF0, 0)
@cocotb.test()
async def late1_read_hdr1(dut): await one(dut, 1, 0, 0x5A, 1)
@cocotb.test()
async def late0_poll_hdr1(dut): await one(dut, 0, 1, 0x01, 1)
@cocotb.test()
async def late1_poll_hdr0(dut): await one(dut, 1, 1, 0x81, 0)
