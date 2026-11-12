import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout
from cocotb.types import LogicArray

CLK_NS = 10

# CR bits
STA, STO, RD, WR, ACKB, IACK = 0x80, 0x40, 0x20, 0x10, 0x08, 0x01
# CTR bits
EN, IEN = 0x80, 0x40

# SCL high time inside a byte for prescales where the input filter samples every clock
HIGH = {2: 10, 3: 13}


def val(sig):
    v = sig.value
    if isinstance(v, LogicArray):
        return v.to_unsigned()
    return int(v)


def ror1(b):
    return ((b >> 1) | ((b & 1) << 7)) & 0xFF


async def start(dut):
    """Start the clock, drive inputs to idle, hold reset for 2 cycles, then release it."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    dut.wb_rst_i.value = 0
    dut.wb_adr_i.value = 0
    dut.wb_dat_i.value = 0
    dut.wb_we_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.stretch_en.value = 0
    dut.ext_scl_low.value = 0
    dut.ext_sda_low.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1


async def reset_pulse(dut):
    await FallingEdge(dut.clk)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1


# ---------------------------------------------------------------- Wishbone


async def wb_write(dut, adr, dat):
    """Classic single write. Returns at the falling edge just after the write edge."""
    await FallingEdge(dut.clk)
    dut.wb_adr_i.value = adr
    dut.wb_dat_i.value = dat
    dut.wb_we_i.value = 1
    dut.wb_stb_i.value = 1
    dut.wb_cyc_i.value = 1
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert val(dut.wb_ack_o) == 1, "ack must rise one clock after CYC&STB"
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert val(dut.wb_ack_o) == 0, "ack must last exactly one clock"
    await FallingEdge(dut.clk)
    dut.wb_we_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_cyc_i.value = 0


async def wb_read(dut, adr):
    await FallingEdge(dut.clk)
    dut.wb_adr_i.value = adr
    dut.wb_we_i.value = 0
    dut.wb_stb_i.value = 1
    dut.wb_cyc_i.value = 1
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert val(dut.wb_ack_o) == 1, "ack must rise one clock after CYC&STB"
    v = val(dut.wb_dat_o)
    await FallingEdge(dut.clk)
    dut.wb_stb_i.value = 0
    dut.wb_cyc_i.value = 0
    return v


async def read_sr(dut):
    sr = await wb_read(dut, 4)
    assert sr & 0x1C == 0, f"SR bits 4:2 must be 0, SR={hex(sr)}"
    return sr


async def wait_sr(dut, mask, want, limit=20000):
    for _ in range(limit):
        sr = await read_sr(dut)
        if sr & mask == want:
            return sr
    assert False, f"timeout waiting for SR&{hex(mask)}=={hex(want)}"


async def setup(dut, prer, ctr=EN):
    await wb_write(dut, 2, 0)
    await wb_write(dut, 0, prer & 0xFF)
    await wb_write(dut, 1, (prer >> 8) & 0xFF)
    await wb_write(dut, 2, ctr)


async def cmd(dut, cr, txr=None):
    """Issue a command (always with IACK) and wait for it to finish."""
    if txr is not None:
        await wb_write(dut, 3, txr)
    await wb_write(dut, 4, cr | IACK)
    sr = await read_sr(dut)
    if cr & (RD | WR):
        assert sr & 0x03 == 0x02, f"TIP=1, IF=0 expected right after command, SR={hex(sr)}"
        return await wait_sr(dut, 0x02, 0x00)
    assert sr & 0x03 == 0x00, f"TIP=0, IF=0 expected right after command, SR={hex(sr)}"
    return await wait_sr(dut, 0x01, 0x01)


async def wr_byte(dut, byte, sta=False, sto=False, exp_ack=0):
    cr = WR | (STA if sta else 0) | (STO if sto else 0)
    sr = await cmd(dut, cr, byte)
    exp = (exp_ack << 7) | 0x01
    if sto:
        assert sr & 0xBF == exp, f"SR after write {hex(byte)}: {hex(sr)}"
    else:
        assert sr == exp | 0x40, f"SR after write {hex(byte)}: {hex(sr)}"
    rxr = await wb_read(dut, 3)
    assert rxr == ror1(byte), f"RXR after write of {hex(byte)}: {hex(rxr)}"
    assert await wb_read(dut, 5) == byte
    assert await wb_read(dut, 6) == 0, "CR command bits must clear when done"
    return sr


async def rd_byte(dut, nack=False, sto=False):
    cr = RD | (ACKB if nack else 0) | (STO if sto else 0)
    sr = await cmd(dut, cr)
    exp = ((1 if nack else 0) << 7) | 0x01
    if sto:
        assert sr & 0xBF == exp, f"SR after read: {hex(sr)}"
    else:
        assert sr == exp | 0x40, f"SR after read: {hex(sr)}"
    assert await wb_read(dut, 6) == (ACKB if nack else 0), "CR after read"
    return await wb_read(dut, 3)


async def idle_check(dut, prer):
    await ClockCycles(dut.clk, 4 * ((prer >> 2) + 1) + 30)
    sr = await read_sr(dut)
    assert sr & 0x40 == 0, f"BUSY must clear after STOP, SR={hex(sr)}"
    assert val(dut.scl) == 1 and val(dut.sda) == 1


async def write_regs(dut, prer, ptr, data):
    await wr_byte(dut, 0xA0, sta=True)
    await wr_byte(dut, ptr, sto=not data)
    for i, d in enumerate(data):
        await wr_byte(dut, d, sto=(i == len(data) - 1))
    await idle_check(dut, prer)
    return ["S", (0xA0, 0), (ptr, 0)] + [(d, 0) for d in data] + ["P"]


async def read_regs(dut, prer, ptr, n):
    ev = []
    if ptr is not None:
        await wr_byte(dut, 0xA0, sta=True)
        await wr_byte(dut, ptr)
        ev += ["S", (0xA0, 0), (ptr, 0)]
    await wr_byte(dut, 0xA1, sta=True)
    ev += ["S", (0xA1, 0)]
    out = []
    for i in range(n):
        last = i == n - 1
        out.append(await rd_byte(dut, nack=last, sto=last))
    await idle_check(dut, prer)
    ev += [(v, 1 if i == n - 1 else 0) for i, v in enumerate(out)] + ["P"]
    return out, ev


# ---------------------------------------------------------------- bus monitor


def start_mon(dut):
    m = {"ev": [], "tr": []}
    cocotb.start_soon(mon_run(dut, m))
    return m


async def mon_run(dut, m):
    pscl, psda = 1, 1
    bits = []
    last = (0, 0)
    cyc = 0
    while True:
        await RisingEdge(dut.clk)
        await ReadOnly()
        cyc += 1
        scl = val(dut.scl)
        sda = val(dut.sda)
        if pscl == 1 and scl == 1 and psda != sda:
            kind = "S" if sda == 0 else "P"
            m["ev"].append(kind)
            m["tr"].append((kind, cyc, 0, sda))
            bits = []
            last = (0, 0)
        elif pscl == 0 and scl == 1:
            bits.append(sda)
            n = len(bits)
            m["tr"].append(("R", cyc, n, sda))
            last = (n, sda)
            if n == 9:
                b = 0
                for x in bits[:8]:
                    b = (b << 1) | x
                m["ev"].append((b, bits[8]))
                bits = []
        elif pscl == 1 and scl == 0:
            m["tr"].append(("F", cyc, last[0], last[1]))
        pscl, psda = scl, sda


def timing(tr):
    t = {"high": [], "low": [], "period": [], "s2f": [], "stop": [], "acklow": []}
    for i in range(len(tr) - 1):
        a, b = tr[i], tr[i + 1]
        if a[0] == "R" and b[0] == "F" and 1 <= a[2] <= 8:
            t["high"].append(b[1] - a[1])
            if i + 2 < len(tr):
                c = tr[i + 2]
                if c[0] == "R" and a[2] <= 7 and c[2] == a[2] + 1:
                    t["period"].append(c[1] - a[1])
        if a[0] == "F" and b[0] == "R" and 1 <= a[2] <= 7 and b[2] == a[2] + 1:
            t["low"].append(b[1] - a[1])
        if a[0] == "S" and b[0] == "F":
            rep = i > 0 and tr[i - 1][0] == "R"
            t["s2f"].append((b[1] - a[1], rep))
        if a[0] == "R" and b[0] == "P":
            t["stop"].append(b[1] - a[1])
        if a[0] == "F" and a[2] == 9 and b[0] == "R":
            t["acklow"].append((b[1] - a[1], a[3]))
    return t


def check_timing(tr, prer):
    t = timing(tr)
    lo = 3 * (prer + 1)
    assert t["low"], "no SCL bits seen"
    for x in t["low"]:
        assert x == lo, f"SCL low time {x}, expected {lo} at PRER={prer}"
    assert t["s2f"], "no START seen"
    for d, rep in t["s2f"]:
        exp = 10 if (rep and prer == 2) else 2 * (prer + 1)
        assert d == exp, f"START SDA fall to SCL fall {d}, expected {exp} (repeated={rep})"
    if prer in HIGH:
        h = HIGH[prer]
        for x in t["high"]:
            assert x == h, f"SCL high time {x}, expected {h} at PRER={prer}"
        for x in t["stop"]:
            assert x == h, f"STOP SCL rise to SDA rise {x}, expected {h}"
        for x in t["period"]:
            assert x == h + lo, f"SCL period {x}, expected {h + lo}"


async def wait_cycles_until(dut, pred, limit):
    for _ in range(limit):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if pred():
            return
    assert False, "condition not reached"


# ---------------------------------------------------------------- tests


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def reset_values(dut):
    await start(dut)
    await ClockCycles(dut.clk, 3)
    exp = [0xFF, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]
    for a in range(8):
        v = await wb_read(dut, a)
        assert v == exp[a], f"reset value at address {a}: {hex(v)}"
    assert val(dut.wb_inta_o) == 0
    assert val(dut.scl) == 1 and val(dut.sda) == 1


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def register_access(dut):
    await start(dut)
    rng = random.Random(11)
    for _ in range(4):
        lo, hi, tx = rng.randrange(256), rng.randrange(256), rng.randrange(256)
        ctr = rng.randrange(256) & 0x7F
        await wb_write(dut, 0, lo)
        await wb_write(dut, 1, hi)
        await wb_write(dut, 2, ctr)
        await wb_write(dut, 3, tx)
        await wb_write(dut, 5, tx ^ 0xFF)
        await wb_write(dut, 7, rng.randrange(256))
        await wb_write(dut, 6, rng.randrange(256))
        await wb_write(dut, 4, 0x08)  # EN = 0: lost
        assert await wb_read(dut, 0) == lo
        assert await wb_read(dut, 1) == hi
        assert await wb_read(dut, 2) == ctr
        assert await wb_read(dut, 3) == 0, "address 3 reads RXR, not TXR"
        assert await read_sr(dut) == 0
        assert await wb_read(dut, 5) == tx
        assert await wb_read(dut, 6) == 0, "CR write with EN=0 must be lost"
        assert await wb_read(dut, 7) == 0

    await wb_write(dut, 2, 0xFF)
    assert await wb_read(dut, 2) == 0xFF
    await wb_write(dut, 2, 0x80)
    assert await wb_read(dut, 2) == 0x80
    await wb_write(dut, 4, 0x08)
    assert await wb_read(dut, 6) == 0x08
    await wb_write(dut, 4, 0x0E)
    assert await wb_read(dut, 6) == 0x08, "CR bits 2:1 clear"
    await wb_write(dut, 4, 0x01)
    assert await wb_read(dut, 6) == 0x00, "IACK is a one-clock pulse"
    await wb_write(dut, 4, 0x09)
    assert await wb_read(dut, 6) == 0x08
    # write to address 6 has no effect, even with EN = 1
    await wb_write(dut, 6, 0x90)
    assert await wb_read(dut, 6) == 0x08
    await ClockCycles(dut.clk, 50)
    assert await read_sr(dut) == 0
    assert val(dut.scl) == 1 and val(dut.sda) == 1
    await wb_write(dut, 4, 0x00)
    assert await wb_read(dut, 6) == 0x00
    await wb_write(dut, 4, 0x08)
    await wb_write(dut, 2, 0x40)  # EN = 0
    await wb_write(dut, 4, 0x00)
    assert await wb_read(dut, 6) == 0x08, "CR write with EN=0 must be lost"
    assert await wb_read(dut, 2) == 0x40


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def wishbone_protocol(dut):
    await start(dut)
    await ClockCycles(dut.clk, 2)
    # ack needs both CYC and STB
    for c, s in ((1, 0), (0, 1)):
        await FallingEdge(dut.clk)
        dut.wb_cyc_i.value = c
        dut.wb_stb_i.value = s
        dut.wb_we_i.value = 0
        for _ in range(3):
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert val(dut.wb_ack_o) == 0
    await FallingEdge(dut.clk)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    seq = []
    for _ in range(6):
        await RisingEdge(dut.clk)
        await ReadOnly()
        seq.append(val(dut.wb_ack_o))
    assert seq == [1, 0, 1, 0, 1, 0], f"ack sequence {seq}"
    await FallingEdge(dut.clk)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert val(dut.wb_ack_o) == 0

    # dat_o is loaded every edge from the addressed register
    vals = [0x12, 0x34, 0x56, 0x00, 0x00, 0x9A, 0x00, 0x00]
    await wb_write(dut, 0, 0x12)
    await wb_write(dut, 1, 0x34)
    await wb_write(dut, 2, 0x56)
    await wb_write(dut, 3, 0x9A)
    rng = random.Random(1)
    await FallingEdge(dut.clk)
    for _ in range(40):
        a = rng.randrange(8)
        dut.wb_adr_i.value = a
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert val(dut.wb_dat_o) == vals[a], f"dat_o for address {a}"
        await FallingEdge(dut.clk)

    # STB held: the write happens on the edge that ends the ack cycle
    dut.wb_adr_i.value = 0
    dut.wb_dat_i.value = 0x11
    dut.wb_we_i.value = 1
    dut.wb_stb_i.value = 1
    dut.wb_cyc_i.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.wb_dat_i.value = 0x22
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.wb_dat_i.value = 0x33
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.wb_we_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.wb_dat_i.value = 0x44
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    assert await wb_read(dut, 0) == 0x22

    # write is WE and ACK at the edge
    await FallingEdge(dut.clk)
    dut.wb_adr_i.value = 1
    dut.wb_dat_i.value = 0x55
    dut.wb_we_i.value = 1
    dut.wb_stb_i.value = 1
    dut.wb_cyc_i.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.wb_stb_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.wb_dat_i.value = 0x66
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.wb_we_i.value = 0
    await RisingEdge(dut.clk)
    assert await wb_read(dut, 1) == 0x66
    assert await wb_read(dut, 0) == 0x22
    assert await wb_read(dut, 2) == 0x56


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def write_then_read(dut):
    await start(dut)
    m = start_mon(dut)
    await setup(dut, 2)
    rng = random.Random(7)
    data = [rng.randrange(256) for _ in range(4)]
    e0 = len(m["ev"])
    exp = await write_regs(dut, 2, 0, data)
    assert m["ev"][e0:] == exp, f"bus {m['ev'][e0:]} expected {exp}"
    e0 = len(m["ev"])
    out, exp = await read_regs(dut, 2, 0, 4)
    assert out == data, f"read {out} expected {data}"
    assert m["ev"][e0:] == exp, f"bus {m['ev'][e0:]} expected {exp}"
    check_timing(m["tr"], 2)
    assert val(dut.wb_inta_o) == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def prescale_timing(dut):
    await start(dut)
    m = start_mon(dut)
    spec = {2: (19, 0), 4: (32, 1), 9: (57, 2), 31: (176, 7)}
    for prer, (per, tol) in spec.items():
        await setup(dut, prer)
        n0 = len(m["tr"])
        e0 = len(m["ev"])
        await wr_byte(dut, 0xA0, sta=True)
        await wr_byte(dut, 0x02, sto=True)
        await idle_check(dut, prer)
        assert m["ev"][e0:] == ["S", (0xA0, 0), (0x02, 0), "P"]
        tr = m["tr"][n0:]
        check_timing(tr, prer)
        t = timing(tr)
        assert len(t["period"]) == 14
        for p in t["period"]:
            assert abs(p - per) <= tol, f"SCL period {p} at PRER={prer}, expected {per}"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def pointer_and_wrap(dut):
    await start(dut)
    m = start_mon(dut)
    await setup(dut, 3)
    exp = []
    exp += await write_regs(dut, 3, 0xFE, [0xA1, 0xB2, 0xC3, 0xD4, 0xE5])
    out, e = await read_regs(dut, 3, None, 2)
    assert out == [0xB2, 0xC3], f"{out}"
    exp += e
    out, e = await read_regs(dut, 3, None, 5)
    assert out == [0xC3, 0xD4, 0xE5, 0xB2, 0xC3], f"{out}"
    exp += e
    exp += await write_regs(dut, 3, 0x01, [])
    out, e = await read_regs(dut, 3, None, 1)
    assert out == [0xD4], f"{out}"
    exp += e
    await wr_byte(dut, 0xA0, sta=True)
    await wr_byte(dut, 0x07)
    await wr_byte(dut, 0x5A)
    await wr_byte(dut, 0xA1, sta=True)
    v = await rd_byte(dut, nack=True, sto=True)
    assert v == 0xC3, hex(v)
    await idle_check(dut, 3)
    exp += ["S", (0xA0, 0), (0x07, 0), (0x5A, 0), "S", (0xA1, 0), (0xC3, 1), "P"]
    out, e = await read_regs(dut, 3, 0, 4)
    assert out == [0xC3, 0xD4, 0xE5, 0x5A], f"{out}"
    exp += e
    assert m["ev"] == exp, f"bus {m['ev']} expected {exp}"
    check_timing(m["tr"], 3)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def address_nack(dut):
    await start(dut)
    m = start_mon(dut)
    await setup(dut, 5)
    data = [0x3C, 0x4D, 0x5E, 0x6F]
    await write_regs(dut, 5, 0, data)
    for addr in (0xA2, 0x20, 0xA4, 0xFE, 0x50, 0x0A, 0xB0):
        e0 = len(m["ev"])
        await wr_byte(dut, addr, sta=True, exp_ack=1)
        await wr_byte(dut, 0x00, exp_ack=1)
        await wr_byte(dut, 0x99, sto=True, exp_ack=1)
        await idle_check(dut, 5)
        assert m["ev"][e0:] == ["S", (addr, 1), (0x00, 1), (0x99, 1), "P"]
    out, _ = await read_regs(dut, 5, 0, 4)
    assert out == data, f"{out}"
    check_timing(m["tr"], 5)


async def fast_seq(dut, ops):
    for cr, txr in ops:
        if txr is not None:
            await wb_write(dut, 3, txr)
        await wb_write(dut, 4, cr | IACK)
        await with_timeout(RisingEdge(dut.wb_inta_o), 500, "us")


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def target_clock_stretch(dut):
    await start(dut)
    m = start_mon(dut)
    d = [0x5B, 0xE2, 0x07, 0x99]
    w_ops = [(STA | WR, 0xA0), (WR, 0x00)] + [(WR, x) for x in d[:3]] + [(WR | STO, d[3])]
    r_ops = [(STA | WR, 0xA0), (WR, 0x01), (STA | WR, 0xA1), (RD, None), (RD, None),
             (RD | ACKB | STO, None)]
    exp = (["S", (0xA0, 0), (0x00, 0)] + [(x, 0) for x in d] + ["P"]
           + ["S", (0xA0, 0), (0x01, 0), "S", (0xA1, 0), (d[1], 0), (d[2], 0), (d[3], 1), "P"])
    runs = []
    for stretch in (0, 1):
        dut.stretch_en.value = stretch
        await reset_pulse(dut)
        await setup(dut, 3, EN | IEN)
        n0 = len(m["tr"])
        e0 = len(m["ev"])
        await fast_seq(dut, w_ops)
        await ClockCycles(dut.clk, 60)
        await fast_seq(dut, r_ops)
        await ClockCycles(dut.clk, 60)
        assert m["ev"][e0:] == exp, f"stretch={stretch}: bus {m['ev'][e0:]} expected {exp}"
        assert await wb_read(dut, 3) == d[3]
        sr = await read_sr(dut)
        assert sr == 0x81, f"SR {hex(sr)}"
        runs.append(timing(m["tr"][n0:]))
        if stretch == 0:
            check_timing(m["tr"][n0:], 3)
    t0, t1 = runs
    for x in t1["low"]:
        assert x == 12, f"SCL low {x} inside a byte with stretching (only ack slots stretch)"
    assert len(t0["acklow"]) == len(t1["acklow"]) == 12
    for (n, a0), (s, a1) in zip(t0["acklow"], t1["acklow"]):
        assert a0 == a1
        if a0 == 0:
            assert s >= 24, f"stretched SCL low after ack only {s} clocks"
            assert s >= min(n, 24)
            assert s <= max(n, 26) + 5, f"stretched low {s} too long (unstretched {n})"


async def ext_stretcher(dut, rng, holds):
    pscl = 1
    while True:
        await RisingEdge(dut.clk)
        await ReadOnly()
        scl = val(dut.scl)
        if pscl == 1 and scl == 0 and rng.random() < 0.6:
            n = rng.randint(3, 40)
            await FallingEdge(dut.clk)
            dut.ext_scl_low.value = 1
            for _ in range(n):
                await RisingEdge(dut.clk)
                await ReadOnly()
                assert val(dut.scl) == 0, "scl must be low while ext_scl_low = 1"
            await FallingEdge(dut.clk)
            dut.ext_scl_low.value = 0
            holds.append(n)
            scl = 0
        pscl = scl


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def external_clock_stretch(dut):
    await start(dut)
    m = start_mon(dut)
    holds = []
    cocotb.start_soon(ext_stretcher(dut, random.Random(3), holds))
    await setup(dut, 5)
    data = [0x81, 0x7E, 0x00, 0xFF]
    exp = await write_regs(dut, 5, 0, data)
    out, e = await read_regs(dut, 5, 1, 3)
    exp += e
    assert out == data[1:], f"{out}"
    out, e = await read_regs(dut, 5, 0, 4)
    exp += e
    assert out == data, f"{out}"
    assert m["ev"] == exp, f"bus {m['ev']} expected {exp}"
    assert len(holds) > 10


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def arbitration_lost(dut):
    await start(dut)
    m = start_mon(dut)
    await setup(dut, 4)
    n0 = len(m["tr"])
    await wb_write(dut, 3, 0xA0)
    await wb_write(dut, 4, STA | WR | IACK)

    def started_and_low():
        return any(t[0] == "S" for t in m["tr"][n0:]) and val(dut.scl) == 0

    await wait_cycles_until(dut, started_and_low, 2000)
    await FallingEdge(dut.clk)
    dut.ext_sda_low.value = 1
    await wait_sr(dut, 0x01, 0x01, limit=2000)
    sr = await read_sr(dut)
    assert sr == 0x61, f"SR after arbitration loss {hex(sr)}"
    assert await wb_read(dut, 6) == 0, "CR command bits clear on arbitration loss"
    assert val(dut.wb_inta_o) == 0
    assert val(dut.scl) == 1, "master releases SCL after arbitration loss"
    await wb_write(dut, 4, IACK)
    sr = await read_sr(dut)
    assert sr == 0x60, f"AL must stay after IACK, SR={hex(sr)}"
    await FallingEdge(dut.clk)
    dut.ext_sda_low.value = 0
    await ClockCycles(dut.clk, 40)
    sr = await read_sr(dut)
    assert sr == 0x20, f"SR after external STOP {hex(sr)}"
    # STA alone: AL clears, nothing happens on the bus
    n1 = len(m["tr"])
    await wb_write(dut, 4, STA)
    await ClockCycles(dut.clk, 100)
    assert await read_sr(dut) == 0x00
    assert await wb_read(dut, 6) == 0x80
    assert len(m["tr"]) == n1, "STA alone must not start a transfer"
    assert val(dut.scl) == 1 and val(dut.sda) == 1
    await wb_write(dut, 4, 0x00)
    data = [0x13, 0x57]
    await write_regs(dut, 4, 2, data)
    out, _ = await read_regs(dut, 4, 2, 2)
    assert out == data, f"{out}"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def low_prescale_false_al(dut):
    await start(dut)
    for prer in (0, 1):
        await reset_pulse(dut)
        await setup(dut, prer)
        await wb_write(dut, 3, 0xA0)
        await wb_write(dut, 4, STA | WR | IACK)
        await wait_sr(dut, 0x01, 0x01, limit=500)
        sr = await read_sr(dut)
        assert sr & 0xA3 == 0x21, f"PRER={prer}: SR {hex(sr)}, expected AL and IF"
        assert await wb_read(dut, 6) == 0
    m = start_mon(dut)
    await wb_write(dut, 0, 2)
    exp = await write_regs(dut, 2, 1, [0x5C])
    out, e = await read_regs(dut, 2, 1, 1)
    assert out == [0x5C]
    assert m["ev"] == exp + e


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def stop_only_timing(dut):
    await start(dut)
    m = start_mon(dut)
    for prer in (15, 0x0100, 0x0203):
        await setup(dut, prer)
        n0 = len(m["tr"])
        e0 = len(m["ev"])
        sr = await cmd(dut, STO)
        assert sr & 0xA3 == 0x01, f"SR {hex(sr)}"
        await idle_check(dut, prer)
        assert await read_sr(dut) == 0x01
        assert await wb_read(dut, 6) == 0
        assert m["ev"][e0:] == ["P"]
        tr = m["tr"][n0:]
        lows = [b[1] - a[1] for a, b in zip(tr, tr[1:]) if a[0] == "F" and b[0] == "R"]
        assert lows == [prer + 1], f"PRER={prer}: STOP SCL low {lows}"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def interrupt(dut):
    await start(dut)
    await setup(dut, 2, EN | IEN)
    assert val(dut.wb_inta_o) == 0
    await wb_write(dut, 3, 0xA0)
    await wb_write(dut, 4, STA | WR)
    assert val(dut.wb_inta_o) == 0
    await with_timeout(RisingEdge(dut.wb_inta_o), 100, "us")
    sr = await read_sr(dut)
    assert sr == 0x41, f"SR {hex(sr)}"
    await ClockCycles(dut.clk, 50)
    assert val(dut.wb_inta_o) == 1
    assert await read_sr(dut) == 0x41, "IF is sticky"
    await wb_write(dut, 4, IACK)
    assert val(dut.wb_inta_o) == 1
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert val(dut.wb_inta_o) == 1, "inta follows IF one clock later"
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert val(dut.wb_inta_o) == 0
    assert await read_sr(dut) == 0x40
    # IEN off: IF sets but no interrupt
    await wb_write(dut, 2, EN)
    sr = await cmd(dut, STO)
    assert sr & 0x23 == 0x01
    for _ in range(5):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert val(dut.wb_inta_o) == 0
    await wb_write(dut, 2, EN | IEN)
    assert val(dut.wb_inta_o) == 0
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert val(dut.wb_inta_o) == 1
    await wb_write(dut, 2, EN)
    assert val(dut.wb_inta_o) == 1
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert val(dut.wb_inta_o) == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def wb_sync_reset(dut):
    await start(dut)
    await setup(dut, 3, EN | IEN)
    data = [0x91, 0x82, 0x73, 0x64]
    await write_regs(dut, 3, 0, data)
    assert val(dut.wb_inta_o) == 1
    await wr_byte(dut, 0xA0, sta=True)
    await wb_write(dut, 3, 0x5A)
    await wb_write(dut, 0, 0x21)
    await FallingEdge(dut.clk)
    assert val(dut.scl) == 0
    dut.wb_rst_i.value = 1
    await Timer(1, "ns")
    assert val(dut.scl) == 0 and val(dut.wb_inta_o) == 1, "wb_rst_i is synchronous"
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert val(dut.scl) == 1 and val(dut.sda) == 1
    assert val(dut.wb_inta_o) == 0
    await FallingEdge(dut.clk)
    dut.wb_rst_i.value = 0
    exp = [0xFF, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]
    for a in range(8):
        v = await wb_read(dut, a)
        assert v == exp[a], f"after wb_rst_i, address {a}: {hex(v)}"
    await ClockCycles(dut.clk, 20)
    assert await read_sr(dut) == 0
    await setup(dut, 3)
    out, _ = await read_regs(dut, 3, 0, 4)
    assert out == data, f"target must keep its registers: {out}"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def async_reset(dut):
    await start(dut)
    await setup(dut, 3, EN | IEN)
    data = [0x19, 0x28, 0x37, 0x46]
    await write_regs(dut, 3, 0, data)
    await wr_byte(dut, 0xA0, sta=True)
    await wb_write(dut, 3, 0x00)
    await wb_write(dut, 4, WR)
    for _ in range(1000):
        await FallingEdge(dut.clk)
        if val(dut.scl) == 0 and val(dut.sda) == 0:
            break
    else:
        assert False, "master never drove both lines low"
    assert val(dut.wb_inta_o) == 1
    await Timer(2, "ns")
    dut.rst_n.value = 0
    await Timer(1, "ns")
    assert val(dut.wb_inta_o) == 0, "rst_n is asynchronous"
    assert val(dut.scl) == 1 and val(dut.sda) == 1, "lines released by async reset"
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    exp = [0xFF, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]
    for a in range(8):
        v = await wb_read(dut, a)
        assert v == exp[a], f"after rst_n, address {a}: {hex(v)}"
    await setup(dut, 3)
    out, _ = await read_regs(dut, 3, 0, 4)
    assert out == [0, 0, 0, 0], f"target registers must reset: {out}"


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def bus_lines_and_busy(dut):
    await start(dut)
    m = start_mon(dut)
    await setup(dut, 4)
    await FallingEdge(dut.clk)
    dut.ext_scl_low.value = 1
    await Timer(1, "ns")
    assert val(dut.scl) == 0 and val(dut.sda) == 1
    await ClockCycles(dut.clk, 6)
    await FallingEdge(dut.clk)
    dut.ext_scl_low.value = 0
    await Timer(1, "ns")
    assert val(dut.scl) == 1
    await ClockCycles(dut.clk, 40)
    assert await read_sr(dut) == 0x00
    e0 = len(m["ev"])
    await FallingEdge(dut.clk)
    dut.ext_sda_low.value = 1
    await Timer(1, "ns")
    assert val(dut.sda) == 0 and val(dut.scl) == 1
    await ClockCycles(dut.clk, 40)
    sr = await read_sr(dut)
    assert sr == 0x40, f"BUSY after external START, SR={hex(sr)}"
    await FallingEdge(dut.clk)
    dut.ext_sda_low.value = 0
    await Timer(1, "ns")
    assert val(dut.sda) == 1
    await ClockCycles(dut.clk, 40)
    sr = await read_sr(dut)
    assert sr == 0x00, f"BUSY cleared after external STOP, SR={hex(sr)}"
    assert m["ev"][e0:] == ["S", "P"]
    data = [0xC7, 0x3A]
    await write_regs(dut, 4, 0, data)
    out, _ = await read_regs(dut, 4, 0, 2)
    assert out == data, f"{out}"
