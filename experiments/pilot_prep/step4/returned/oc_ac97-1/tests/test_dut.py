import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Event, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10
BH = 40  # bit clock half period in ns (bit clock period = 8 clk_i periods)

CSR = 0x00
OCC0 = 0x04
OCC1 = 0x08
ICC = 0x0C
CRAC = 0x10
INTM = 0x14
INTS = 0x18
OUT_ADDR = [0x20, 0x24, 0x28, 0x2C, 0x30, 0x34]
IN_ADDR = [0x38, 0x3C, 0x40]
OUT_SLOT = [3, 4, 6, 7, 8, 9]
OUT_TAG = [12, 11, 9, 8, 7, 6]
OUT_REQ = [11, 10, 8, 7, 6, 5]
IN_SLOT = [3, 4, 6]
IN_TAG = [12, 11, 9]

RNG = random.Random(97)


def sv(sig):
    """Integer value of a signal, or None if it has any X/Z bit."""
    s = str(sig.value)
    for ch in s:
        if ch not in "01":
            return None
    return int(s, 2)


# ---------------------------------------------------------------------------
# AC-link model: drives the bit clock, follows the frame position from SYNC,
# records sdata_pad_o frames and drives sdata_pad_i from a frame generator.
# ---------------------------------------------------------------------------

def new_link(dut, gen):
    return {
        "dut": dut, "cnt": None, "fidx": 0, "prev_sync": 0, "edges": 0,
        "rises": [], "lens": [], "sstart": None, "gen": gen, "cur_in": 0,
        "cur_out": [], "frames": {}, "fev": Event(), "stop_req": False,
        "stopped": False, "stop_ev": Event(), "resume_ev": Event(),
    }


def link_rise(L):
    dut = L["dut"]
    L["edges"] += 1
    s = sv(dut.sync_pad_o)
    if s is None:
        s = 0
    if s == 1 and L["prev_sync"] == 0:
        L["cnt"] = 1
        L["rises"].append(L["edges"])
        L["sstart"] = L["edges"]
    elif L["cnt"] is not None:
        L["cnt"] = (L["cnt"] + 1) % 256
    if s == 0 and L["prev_sync"] == 1 and L["sstart"] is not None:
        L["lens"].append(L["edges"] - L["sstart"])
    L["prev_sync"] = s
    c = L["cnt"]
    if c is None:
        dut.sdata_pad_i.value = 0
        return
    if c == 2:
        L["frames"][L["fidx"]] = L["cur_out"]
        L["fidx"] += 1
        L["cur_out"] = []
        g = L["gen"]
        L["cur_in"] = g(L["fidx"]) if g is not None else 0
        ev = L["fev"]
        L["fev"] = Event()
        ev.set()
    L["cur_out"].append(str(dut.sdata_pad_o.value)[-1])
    j = (c - 2) % 256
    dut.sdata_pad_i.value = (L["cur_in"] >> (255 - j)) & 1


async def link_loop(L):
    dut = L["dut"]
    await Timer(3, "ns")
    while True:
        dut.bit_clk_pad_i.value = 1
        await Timer(1, "ns")
        link_rise(L)
        await Timer(BH - 1, "ns")
        dut.bit_clk_pad_i.value = 0
        if L["stop_req"] and L["cnt"] is not None and 24 <= L["cnt"] <= 200:
            L["stop_req"] = False
            L["stopped"] = True
            L["stop_ev"].set()
            while L["stopped"]:
                await Timer(2 * BH, "ns")
            await Timer(BH, "ns")
            L["resume_ev"].set()
            continue
        await Timer(BH, "ns")


async def next_frame(L):
    await with_timeout(L["fev"].wait(), 200, "us")
    return L["fidx"]


async def wait_frame(L, f):
    while L["fidx"] < f:
        await next_frame(L)


def build_frame(slots):
    v = slots.get(0, 0) & 0xFFFF
    for k in range(1, 13):
        v = (v << 20) | (slots.get(k, 0) & 0xFFFFF)
    return v


def frame_bits(L, f):
    b = L["frames"].get(f)
    assert b is not None and len(b) == 256, "frame not captured: " + str(f)
    return "".join(b)


def get_slot(bits, k):
    if k == 0:
        s = bits[0:16]
    else:
        st = 16 + 20 * (k - 1)
        s = bits[st:st + 20]
    for ch in s:
        if ch not in "01":
            return None
    return int(s, 2)


# ---------------------------------------------------------------------------
# Setup and bus helpers
# ---------------------------------------------------------------------------

async def start(dut, gen=None):
    """Start clocks and the AC-link model, hold reset for 4 cycles, then release it."""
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
    L = new_link(dut, gen)
    cocotb.start_soon(link_loop(L))
    dut.rst_i.value = 0
    await ClockCycles(dut.clk_i, 4)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    return L


async def pulse_reset(dut, n=3):
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    await ClockCycles(dut.clk_i, n)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1


async def edge_ro(dut):
    await RisingEdge(dut.clk_i)
    await ReadOnly()


async def wb_xfer(dut, addr, we, data=0, wait_fe=True, drop=True, junk=True, hi=0, max_wait=8):
    """One Wishbone transfer. Returns (read data at ACK, number of edges until ACK seen).
    n == 2 means ACK in the third cycle."""
    if wait_fe:
        await FallingEdge(dut.clk_i)
    a = (addr & 0x7C) | (hi << 29)
    if junk:
        a |= (RNG.getrandbits(22) << 7) | RNG.getrandbits(2)
    dut.wb_addr_i.value = a
    dut.wb_we_i.value = 1 if we else 0
    dut.wb_data_i.value = data if we else RNG.getrandbits(32)
    dut.wb_sel_i.value = RNG.getrandbits(4)
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    n = 0
    while True:
        await edge_ro(dut)
        n += 1
        assert sv(dut.wb_err_o) == 0, "wb_err_o must be 0"
        if sv(dut.wb_ack_o) == 1:
            break
        assert n < max_wait, "no ack for address " + hex(addr)
    rdv = sv(dut.wb_data_o)
    if wait_fe:
        assert n == 2, "ack expected in third cycle, got n=" + str(n) + " addr " + hex(addr)
    await FallingEdge(dut.clk_i)
    if we:
        # data must have been sampled at the end of the accept cycle
        dut.wb_data_i.value = RNG.getrandbits(32)
    await edge_ro(dut)
    assert sv(dut.wb_ack_o) == 0, "ack must last one cycle"
    await FallingEdge(dut.clk_i)
    if drop:
        dut.wb_cyc_i.value = 0
        dut.wb_stb_i.value = 0
        dut.wb_we_i.value = 0
    return rdv, n


async def wr(dut, addr, data):
    await wb_xfer(dut, addr, True, data & 0xFFFFFFFF)


async def rd(dut, addr):
    v, _ = await wb_xfer(dut, addr, False)
    return v


async def wb_unsel(dut, addr, we, data=0):
    await FallingEdge(dut.clk_i)
    dut.wb_addr_i.value = (RNG.randint(1, 7) << 29) | (RNG.getrandbits(22) << 7) | (addr & 0x7C) | RNG.getrandbits(2)
    dut.wb_we_i.value = 1 if we else 0
    dut.wb_data_i.value = data
    dut.wb_sel_i.value = 0xF
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for _ in range(8):
        await edge_ro(dut)
        assert sv(dut.wb_ack_o) == 0, "unselected access must not be acknowledged"
    await FallingEdge(dut.clk_i)
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_we_i.value = 0


def cfg_byte(en=1, srs=0, mode=0, th=0, dma=0, b7=0):
    return (en & 1) | ((srs & 1) << 1) | ((mode & 3) << 2) | ((th & 3) << 4) | ((dma & 1) << 6) | ((b7 & 1) << 7)


def sane_cfg32(v):
    out = 0
    for i in range(4):
        b = (v >> (8 * i)) & 0xFF
        if ((b >> 2) & 3) == 3:
            b &= 0xFB
        out |= b << (8 * i)
    return out


async def set_chan_cfg(dut, k, byte):
    if k < 4:
        await wr(dut, OCC0, byte << (8 * k))
    elif k < 6:
        await wr(dut, OCC1, byte << (8 * (k - 4)))
    else:
        await wr(dut, ICC, byte << (8 * (k - 6)))


async def dma_pulse(dut):
    """Pulse dma_ack_i (all bits) for one cycle; return dma_req_o one and two edges later."""
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0x1FF
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0
    await edge_ro(dut)
    a = sv(dut.dma_req_o)
    await edge_ro(dut)
    b = sv(dut.dma_req_o)
    return a, b


def lvl(th, flag, status):
    if flag:
        return 1
    if th == 0:
        return int(status < 3)
    if th == 1:
        return int(status < 2)
    if th == 2:
        return int(status == 0)
    return 0


def out_level(mode, wp, rp, th):
    r1 = (rp + 1) & 15
    empty = ((r1 >> 1) & 7) == wp and (mode != 0 or (r1 & 1) == 1)
    status = ((wp & 3) - ((rp >> 1) & 3) - 1) & 3
    return lvl(th, empty, status)


def in_full(wp, rp):
    return ((wp >> 1) & 3) == (rp & 3) and ((wp >> 3) & 1) != ((rp >> 2) & 1)


def in_level(wp, rp, th):
    status = ((rp & 3) - ((wp >> 1) & 3) - 1) & 3
    return lvl(th, in_full(wp, rp), status)


def out_samples(mode, word):
    if mode == 0:
        return [(word & 0xFFFF) << 4, ((word >> 16) & 0xFFFF) << 4]
    if mode == 1:
        return [(word & 0x3FFFF) << 2]
    return [word & 0xFFFFF]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@cocotb.test()
async def test_registers_and_decode(dut):
    await start(dut)
    for a in (CSR, OCC0, OCC1, ICC, CRAC, INTM, INTS):
        v = await rd(dut, a)
        assert v == 0, "reset value of " + hex(a) + " is " + str(v)
    assert sv(dut.wb_err_o) == 0

    for _ in range(4):
        o0 = sane_cfg32(RNG.getrandbits(32))
        o1 = sane_cfg32(RNG.getrandbits(32))
        ic = sane_cfg32(RNG.getrandbits(32))
        im = RNG.getrandbits(32)
        cr = RNG.getrandbits(32)
        await wr(dut, OCC0, o0)
        await wr(dut, OCC1, o1)
        await wr(dut, ICC, ic)
        await wr(dut, INTM, im)
        await wr(dut, CRAC, cr)
        assert await rd(dut, OCC0) == o0
        assert await rd(dut, OCC1) == o1 & 0xFFFF
        assert await rd(dut, ICC) == ic & 0xFFFFFF
        assert await rd(dut, INTM) == im & 0x1FFFFFFF
        assert await rd(dut, CRAC) == cr & 0x807F0000
        assert await rd(dut, CSR) == 0

    await pulse_reset(dut)
    for a in (OCC0, OCC1, ICC, CRAC, INTM, INTS):
        assert await rd(dut, a) == 0, "after reset " + hex(a)

    o0 = sane_cfg32(RNG.getrandbits(32)) & 0xFEFEFEFE
    o1 = sane_cfg32(RNG.getrandbits(32)) & 0xFEFE
    ic = sane_cfg32(RNG.getrandbits(32)) & 0xFEFEFE
    im = RNG.getrandbits(29) | 1
    await wr(dut, OCC0, o0)
    await wr(dut, OCC1, o1 | (RNG.getrandbits(16) << 16))
    await wr(dut, ICC, ic | (RNG.getrandbits(8) << 24))
    await wr(dut, INTM, im | (RNG.getrandbits(3) << 29))
    await wr(dut, CSR, RNG.getrandbits(32) & 0xFFFFFFFC)
    exp = [0, o0, o1, ic, 0, im, 0]

    words = [w for w in range(32) if w not in (7, 14, 15, 16, 23, 31)]
    RNG.shuffle(words)
    for w in words:
        v = await rd(dut, w * 4)
        assert v == exp[w & 7], "read of word " + str(w) + " gave " + str(v)

    for wp in (1, 2, 3, 5, 9, 18, 29):
        await rd(dut, wp * 4)
        for w7 in (7, 23, 31):
            v = await rd(dut, w7 * 4)
            assert v == exp[wp & 7], "frozen read word " + str(w7) + " after " + str(wp)

    for w in [6, 7, 14, 15, 16] + list(range(17, 32)):
        await wr(dut, w * 4, RNG.getrandbits(32))
    for w in range(8, 14):
        await wr(dut, w * 4, RNG.getrandbits(32))
    for i, a in enumerate((CSR, OCC0, OCC1, ICC, CRAC, INTM, INTS)):
        v = await rd(dut, a)
        assert v == exp[i], "register " + hex(a) + " changed by ignored write"

    for a, e in ((ICC, exp[3]), (OCC0, exp[1]), (INTM, exp[5]), (OCC1, exp[2]), (CSR, 0)):
        await FallingEdge(dut.clk_i)
        dut.wb_addr_i.value = a
        await edge_ro(dut)
        assert sv(dut.wb_data_o) == e, "wb_data_o does not follow address " + hex(a)


@cocotb.test()
async def test_wb_handshake(dut):
    await start(dut)
    A = sane_cfg32(RNG.getrandbits(32))
    await wr(dut, OCC0, A)
    assert await rd(dut, OCC0) == A

    # back-to-back writes: 3rd cycle, then 2nd cycle
    B, C, D = sane_cfg32(RNG.getrandbits(32)), RNG.getrandbits(32), RNG.getrandbits(32)
    _, n1 = await wb_xfer(dut, OCC0, True, B, drop=False)
    _, n2 = await wb_xfer(dut, OCC1, True, C, wait_fe=False, drop=False)
    _, n3 = await wb_xfer(dut, INTM, True, D, wait_fe=False)
    assert n1 == 2 and n2 == 1 and n3 == 1, "back-to-back write ack timing " + str((n1, n2, n3))
    assert await rd(dut, OCC0) == B
    assert await rd(dut, OCC1) == C & 0xFFFF
    assert await rd(dut, INTM) == D & 0x1FFFFFFF

    # back-to-back reads, write after read, read after write
    E = sane_cfg32(RNG.getrandbits(32))
    r1, n1 = await wb_xfer(dut, OCC0, False, drop=False)
    r2, n2 = await wb_xfer(dut, OCC1, False, wait_fe=False, drop=False)
    _, n3 = await wb_xfer(dut, ICC, True, E, wait_fe=False, drop=False)
    r4, n4 = await wb_xfer(dut, ICC, False, wait_fe=False, drop=False)
    r5, n5 = await wb_xfer(dut, INTM, False, wait_fe=False)
    assert (n1, n2, n3, n4, n5) == (2, 2, 2, 2, 2), "ack timing " + str((n1, n2, n3, n4, n5))
    assert r1 == B and r2 == C & 0xFFFF and r4 == E & 0xFFFFFF and r5 == D & 0x1FFFFFFF

    # CYC or STB alone does nothing
    for cyc, stb in ((1, 0), (0, 1)):
        await FallingEdge(dut.clk_i)
        dut.wb_addr_i.value = OCC0
        dut.wb_we_i.value = 1
        dut.wb_data_i.value = 0x12345678
        dut.wb_cyc_i.value = cyc
        dut.wb_stb_i.value = stb
        for _ in range(6):
            await edge_ro(dut)
            assert sv(dut.wb_ack_o) == 0
        await FallingEdge(dut.clk_i)
        dut.wb_cyc_i.value = 0
        dut.wb_stb_i.value = 0
        dut.wb_we_i.value = 0
    assert await rd(dut, OCC0) == B

    # unselected accesses
    await wb_unsel(dut, OCC0, True, RNG.getrandbits(32))
    await wb_unsel(dut, OCC0, False)
    await wb_unsel(dut, INTM, True, RNG.getrandbits(32))
    assert await rd(dut, OCC0) == B
    assert await rd(dut, INTM) == D & 0x1FFFFFFF

    # unselected write right after a selected write is accepted
    F, G = sane_cfg32(RNG.getrandbits(32)), RNG.getrandbits(32)
    _, n1 = await wb_xfer(dut, OCC0, True, F, drop=False)
    _, n2 = await wb_xfer(dut, OCC1, True, G, wait_fe=False, hi=RNG.randint(1, 7))
    assert n1 == 2 and n2 == 1, "quirk write timing " + str((n1, n2))
    assert await rd(dut, OCC0) == F
    assert await rd(dut, OCC1) == G & 0xFFFF


@cocotb.test()
async def test_frame_timing_and_cold_reset(dut):
    link = await start(dut)
    e0 = link["edges"]
    for k in range(1, 203):
        await edge_ro(dut)
        e = 1 if k >= 201 else 0
        assert sv(dut.ac97_reset_pad_o_) == e, "codec reset after reset release, edge " + str(k)
    for _ in range(3):
        await next_frame(link)
    rises = link["rises"]
    assert rises[0] == e0 + 2, "first sync at bit edge " + str(rises[0] - e0)
    for a, b in zip(rises, rises[1:]):
        assert b - a == 256
    assert len(link["lens"]) >= 2 and all(x == 16 for x in link["lens"]), str(link["lens"])
    assert sv(dut.suspended_o) == 0

    await wr(dut, CSR, RNG.getrandbits(32) & 0xFFFFFFFC)
    for _ in range(5):
        await edge_ro(dut)
        assert sv(dut.ac97_reset_pad_o_) == 1

    await wr(dut, CSR, 1 | (RNG.getrandbits(30) << 2))
    assert sv(dut.ac97_reset_pad_o_) == 1
    for k in range(1, 204):
        await edge_ro(dut)
        e = 1 if k >= 202 else 0
        assert sv(dut.ac97_reset_pad_o_) == e, "codec reset after CSR write, edge " + str(k)


async def run_output(dut, seed, nf=10):
    rng = random.Random(seed)
    info = {}
    win = [1 << 30, 1 << 30]

    def gen(f):
        if f not in info:
            active = win[0] <= f < win[1]
            ready = active and rng.random() < 0.85
            req = [rng.random() < 0.7 for _ in range(6)]
            s1 = rng.getrandbits(20)
            for ch in range(6):
                if req[ch]:
                    s1 &= ~(1 << OUT_REQ[ch])
                else:
                    s1 |= 1 << OUT_REQ[ch]
            s0 = rng.getrandbits(16) & 0x7FFF
            if ready:
                s0 |= 0x8000
            slots = {k: rng.getrandbits(20) for k in range(2, 13)}
            slots[0] = s0
            slots[1] = s1
            info[f] = (ready, req, build_frame(slots))
        return info[f][2]

    link = await start(dut, gen)
    f0 = await next_frame(link)
    win[0] = f0 + 1
    win[1] = f0 + 1 + nf
    modes = [rng.choice([0, 1, 2]) for _ in range(6)]
    srs = [rng.getrandbits(1) for _ in range(6)]
    cfgs = [cfg_byte(1, srs[ch], modes[ch], rng.randrange(4), 0, rng.getrandbits(1)) for ch in range(6)]
    nwords = [rng.randint(1, 4) for _ in range(6)]
    words = [[rng.getrandbits(32) for _ in range(nwords[ch])] for ch in range(6)]
    await wr(dut, OCC0, cfgs[0] | (cfgs[1] << 8) | (cfgs[2] << 16) | (cfgs[3] << 24))
    await wr(dut, OCC1, cfgs[4] | (cfgs[5] << 8) | (rng.getrandbits(16) << 16))
    for i in range(4):
        for ch in range(6):
            if i < nwords[ch]:
                await wr(dut, OUT_ADDR[ch], words[ch][i])
    assert link["fidx"] == f0 and link["cnt"] is not None and link["cnt"] < 50, "setup too slow"
    await wait_frame(link, f0 + nf + 2)

    queues = []
    for ch in range(6):
        q = []
        for w in words[ch]:
            q.extend(out_samples(modes[ch], w))
        queues.append(q)
    last = [0] * 6
    exp = {f0: ([0] * 6, [0] * 6)}
    for f in range(f0, f0 + nf + 1):
        ready, req, _ = info[f]
        tags = []
        for ch in range(6):
            ok = ready and (srs[ch] == 0 or req[ch])
            if ok and queues[ch]:
                last[ch] = queues[ch].pop(0)
            tags.append(1 if (ok and queues[ch]) else 0)
        exp[f + 1] = (list(last), tags)

    for f in sorted(exp):
        bits = frame_bits(link, f)
        slots, tags = exp[f]
        e0 = 0
        for ch in range(6):
            if tags[ch]:
                e0 |= 1 << OUT_TAG[ch]
        if e0:
            e0 |= 0x8000
        s0 = get_slot(bits, 0)
        assert s0 == e0, "frame +" + str(f - f0) + " tag " + str(s0) + " expected " + hex(e0)
        assert get_slot(bits, 1) == 0
        for ch in range(6):
            v = get_slot(bits, OUT_SLOT[ch])
            assert v == slots[ch], "frame +" + str(f - f0) + " slot " + str(OUT_SLOT[ch]) + " got " + str(v) + " exp " + hex(slots[ch])
        for k in (5, 10, 11, 12):
            assert get_slot(bits, k) == 0


@cocotb.test()
async def test_output_slots_a(dut):
    await run_output(dut, 1001)


@cocotb.test()
async def test_output_slots_b(dut):
    await run_output(dut, 2002)


async def run_input(dut, seed, nf=10):
    rng = random.Random(seed)
    info = {}
    win = [1 << 30, 1 << 30]

    def gen(f):
        if f not in info:
            active = win[0] <= f < win[1]
            ready = active and rng.random() < 0.85
            tags = [rng.random() < 0.7 for _ in range(3)]
            smp = [rng.getrandbits(20) for _ in range(3)]
            s0 = rng.getrandbits(16) & ~(0x8000 | 0x1000 | 0x0800 | 0x0200)
            if ready:
                s0 |= 0x8000
            for ch in range(3):
                if tags[ch]:
                    s0 |= 1 << IN_TAG[ch]
            slots = {k: rng.getrandbits(20) for k in range(1, 13)}
            slots[0] = s0
            for ch in range(3):
                slots[IN_SLOT[ch]] = smp[ch]
            info[f] = (ready, tags, smp, build_frame(slots))
        return info[f][3]

    link = await start(dut, gen)
    f0 = await next_frame(link)
    win[0] = f0 + 1
    win[1] = f0 + 1 + nf
    modes = [rng.choice([0, 1, 2]) for _ in range(3)]
    srs = [rng.getrandbits(1) for _ in range(3)]
    ths = [rng.randrange(4) for _ in range(3)]
    icc = 0
    for ch in range(3):
        icc |= cfg_byte(1, srs[ch], modes[ch], ths[ch], 0, rng.getrandbits(1)) << (8 * ch)
    await wr(dut, ICC, icc | (rng.getrandbits(8) << 24))
    await wait_frame(link, f0 + nf + 2)

    wp = [0] * 3
    rp = [0] * 3
    mem = [[None] * 4 for _ in range(3)]
    saved = [None] * 3
    for f in range(f0 + 1, f0 + nf + 1):
        ready, tags, smp, _ = info[f]
        for ch in range(3):
            ok = ready and (srs[ch] == 0 or tags[ch]) and not in_full(wp[ch], rp[ch])
            if not ok:
                continue
            s = smp[ch]
            idx = (wp[ch] >> 1) & 3
            if modes[ch] == 0:
                if (wp[ch] & 1) == 0:
                    saved[ch] = s >> 4
                else:
                    mem[ch][idx] = ((s >> 4) << 16) | saved[ch]
                wp[ch] = (wp[ch] + 1) & 15
            else:
                mem[ch][idx] = (s >> 2) if modes[ch] == 1 else s
                wp[ch] = (wp[ch] + 2) & 15

    under = [0] * 3
    order = []
    for ch in range(3):
        order.extend([ch] * rng.randint(3, 6))
    rng.shuffle(order)
    for ch in order:
        e = mem[ch][rp[ch] & 3]
        empty = modes[ch] == 0 and ((wp[ch] >> 1) & 7) == rp[ch] and (wp[ch] & 1) == 0
        if empty:
            under[ch] = 1
        v = await rd(dut, IN_ADDR[ch])
        if e is not None:
            assert v == e, "input fifo " + str(ch) + " rp " + str(rp[ch]) + " got " + str(v) + " exp " + hex(e)
        rp[ch] = (rp[ch] + 1) & 7

    ints = 0
    for ch in range(3):
        ints |= (in_level(wp[ch], rp[ch], ths[ch]) | (under[ch] << 1)) << (2 + 3 * (6 + ch))
    await rd(dut, INTS)
    v = await rd(dut, INTS)
    assert v == ints, "INTS " + str(v) + " expected " + hex(ints)


@cocotb.test()
async def test_input_slots_a(dut):
    await run_input(dut, 3003)


@cocotb.test()
async def test_input_slots_b(dut):
    await run_input(dut, 4004)


@cocotb.test()
async def test_levels_dma(dut):
    await start(dut)
    sticky = 0
    for k in range(9):
        is_out = k < 6
        mode = RNG.choice([0, 1, 2])
        wp = 0
        rp = 0
        under = 0
        over = 0
        nsteps = 6 if is_out else 7
        for step in range(nsteps):
            if step > 0:
                if is_out:
                    full = (wp & 3) == ((rp >> 1) & 3) and ((wp >> 2) & 1) != ((rp >> 3) & 1)
                    if full:
                        over = 1
                    await wr(dut, OUT_ADDR[k], RNG.getrandbits(32))
                    wp = (wp + 1) & 7
                else:
                    empty = mode == 0 and ((wp >> 1) & 7) == rp and (wp & 1) == 0
                    if empty:
                        under = 1
                    await rd(dut, IN_ADDR[k - 6])
                    rp = (rp + 1) & 7
            for th in range(4):
                dma = 0 if (step == 0 and th == 0) else 1
                await set_chan_cfg(dut, k, cfg_byte(1, RNG.getrandbits(1), mode, th, dma, RNG.getrandbits(1)))
                lv = out_level(mode, wp, rp, th) if is_out else in_level(wp, rp, th)
                a, b = await dma_pulse(dut)
                ctx = " ch " + str(k) + " step " + str(step) + " th " + str(th) + " mode " + str(mode)
                assert a == 0, "dma_req after ack" + ctx
                assert b == ((lv & dma) << k), "dma_req " + str(b) + ctx
                await rd(dut, INTS)
                v = await rd(dut, INTS)
                e = sticky | ((lv | (under << 1) | (over << 2)) << (2 + 3 * k))
                assert v == e, "INTS " + str(v) + " expected " + hex(e) + ctx
        sticky |= ((under << 1) | (over << 2)) << (2 + 3 * k)
        await wr(dut, OCC0, 0)
        await wr(dut, OCC1, 0)
        await wr(dut, ICC, 0)
    await rd(dut, INTS)
    assert await rd(dut, INTS) == sticky


@cocotb.test()
async def test_interrupts(dut):
    await start(dut)
    o3 = cfg_byte(1, 0, RNG.choice([0, 1, 2]), 0)
    o4 = cfg_byte(1, 0, 2, 3)
    await wr(dut, OCC0, o3 | (o4 << 8))
    for _ in range(5):
        await wr(dut, OUT_ADDR[1], RNG.getrandbits(32))
    await wr(dut, ICC, cfg_byte(1, 0, 0, 3))
    await rd(dut, IN_ADDR[0])
    await rd(dut, INTS)
    E = (1 << 2) | (1 << 7) | (1 << 21)
    v = await rd(dut, INTS)
    assert v == E, "INTS " + str(v)
    for _ in range(3):
        await edge_ro(dut)
        assert sv(dut.wb_data_o) == E, "INTS seen without read clear"
    assert sv(dut.int_o) == 0

    masks = [1 << 2, 0, 1 << 7, 1 << 3, 1 << 21, 1 << 20, 0x1FFFFFFF & ~E, 0x1FFFFFFF]
    masks += [RNG.getrandbits(29) for _ in range(4)]
    prev = 0
    for m in masks:
        await wr(dut, INTM, m)
        assert sv(dut.int_o) == (1 if (prev & E) else 0), "int_o changed too early"
        await edge_ro(dut)
        assert sv(dut.int_o) == (1 if (m & E) else 0), "int_o for INTM " + hex(m)
        prev = m

    await wr(dut, INTM, 1 << 2)
    await wr(dut, OCC0, o4 << 8)
    await rd(dut, INTS)
    v = await rd(dut, INTS)
    assert v == (1 << 7) | (1 << 21), "INTS after disabling o3: " + str(v)
    await edge_ro(dut)
    await edge_ro(dut)
    assert sv(dut.int_o) == 0

    await wr(dut, OCC0, 0)
    await wr(dut, ICC, 0)
    await rd(dut, INTS)
    assert await rd(dut, INTS) == (1 << 7) | (1 << 21), "overrun/underrun must be sticky"
    await wr(dut, INTM, 1 << 21)
    await edge_ro(dut)
    assert sv(dut.int_o) == 1

    await pulse_reset(dut)
    assert await rd(dut, INTS) == 0
    assert await rd(dut, INTM) == 0
    await edge_ro(dut)
    assert sv(dut.int_o) == 0


@cocotb.test()
async def test_crac(dut):
    crng = random.Random(4242)
    cache = {}

    def crd(f):
        return (f * 0x9E37 + 0x1234) & 0xFFFF

    def gen(f):
        if f not in cache:
            slots = {k: crng.getrandbits(20) for k in range(1, 13)}
            slots[0] = crng.getrandbits(16)
            slots[2] = (crd(f) << 4) | crng.getrandbits(4)
            cache[f] = build_frame(slots)
        return cache[f]

    link = await start(dut, gen)

    # codec register write
    f0 = await next_frame(link)
    A = RNG.getrandbits(7)
    D = RNG.getrandbits(16)
    await wr(dut, CRAC, (A << 16) | D | (RNG.getrandbits(8) << 23))
    assert link["fidx"] == f0 and link["cnt"] < 50
    assert await rd(dut, CRAC) == A << 16
    await wait_frame(link, f0 + 5)
    b = frame_bits(link, f0)
    assert get_slot(b, 0) == 0 and get_slot(b, 1) == 0
    b = frame_bits(link, f0 + 1)
    assert get_slot(b, 0) == 0xE000, "write tag " + str(get_slot(b, 0))
    assert get_slot(b, 1) == A << 12
    assert get_slot(b, 2) == D << 4
    for f in (f0 + 2, f0 + 3, f0 + 4):
        b = frame_bits(link, f)
        assert get_slot(b, 0) == 0, "tag after write frame " + str(f - f0)
        assert get_slot(b, 1) == A << 12
        assert get_slot(b, 2) == D << 4
    assert await rd(dut, INTS) == 2
    assert await rd(dut, INTS) == 0
    assert await rd(dut, CRAC) == A << 16

    # codec register read
    f1 = await next_frame(link)
    A2 = RNG.getrandbits(7)
    D2 = RNG.getrandbits(16)
    await wr(dut, CRAC, (1 << 31) | (A2 << 16) | D2)
    assert link["fidx"] == f1 and link["cnt"] < 50
    assert await rd(dut, CRAC) == (1 << 31) | (A2 << 16)
    await wait_frame(link, f1 + 5)
    b = frame_bits(link, f1 + 1)
    assert get_slot(b, 0) == 0xC000, "read tag " + str(get_slot(b, 0))
    assert get_slot(b, 1) == (1 << 19) | (A2 << 12)
    assert get_slot(b, 2) == D2 << 4
    for f in (f1 + 2, f1 + 3, f1 + 4):
        b = frame_bits(link, f)
        assert get_slot(b, 0) == 0
        assert get_slot(b, 1) == (1 << 19) | (A2 << 12)
        assert get_slot(b, 2) == D2 << 4
    exp = (1 << 31) | (A2 << 16) | crd(f1 + 2)
    v = await rd(dut, CRAC)
    assert v == exp, "CRAC read data " + str(v) + " expected " + hex(exp)
    assert await rd(dut, INTS) == 1
    assert await rd(dut, INTS) == 0
    await next_frame(link)
    await next_frame(link)
    assert await rd(dut, CRAC) == exp


@cocotb.test()
async def test_suspend_resume(dut):
    link = await start(dut)
    await next_frame(link)
    assert sv(dut.suspended_o) == 0
    assert await rd(dut, CSR) == 0
    link["stop_req"] = True
    await with_timeout(link["stop_ev"].wait(), 100, "us")
    for k in range(1, 40):
        await edge_ro(dut)
        assert sv(dut.suspended_o) == (1 if k >= 37 else 0), "suspended_o at edge " + str(k)
    assert await rd(dut, CSR) == 2

    await wr(dut, CSR, 3)
    assert sv(dut.sync_pad_o) == 0
    assert sv(dut.ac97_reset_pad_o_) == 1
    for k in range(1, 256):
        await edge_ro(dut)
        assert sv(dut.sync_pad_o) == (1 if k <= 251 else 0), "resume sync at edge " + str(k)
        assert sv(dut.ac97_reset_pad_o_) == (1 if k >= 202 else 0), "codec reset at edge " + str(k)
        assert sv(dut.suspended_o) == 1

    await wr(dut, CSR, 2 | (RNG.getrandbits(29) << 3))
    hi = 0
    for k in range(1, 300):
        await edge_ro(dut)
        assert sv(dut.ac97_reset_pad_o_) == 1
        if sv(dut.sync_pad_o) == 1:
            hi = k
        else:
            break
    assert 202 <= hi <= 251, "resume sync length " + str(hi)

    link["stopped"] = False
    await with_timeout(link["resume_ev"].wait(), 10, "us")
    e = link["edges"]
    for k in range(1, 5):
        await edge_ro(dut)
        assert sv(dut.suspended_o) == (1 if k <= 3 else 0), "suspended_o after resume, edge " + str(k)
    await Timer(1500, "ns")
    rs = [r for r in link["rises"] if r > e]
    assert len(rs) > 0 and rs[0] == e + 3, "sync after resume " + str(rs)

    r0 = len(link["rises"])
    l0 = len(link["lens"])
    for _ in range(2):
        await next_frame(link)
    assert await rd(dut, CSR) == 0
    await wr(dut, CSR, 2)
    for _ in range(2):
        await next_frame(link)
    rises = link["rises"][r0 - 1:]
    for a, b in zip(rises, rises[1:]):
        assert b - a == 256
    assert len(rises) >= 4
    assert all(x == 16 for x in link["lens"][l0:])
    assert sv(dut.suspended_o) == 0


@cocotb.test()
async def test_async_reset(dut):
    link = await start(dut)
    A = RNG.getrandbits(7)
    D = RNG.getrandbits(16)
    await wr(dut, OCC0, cfg_byte(1, 0, 2, 0, 1))
    await wr(dut, OCC1, 0x5454)
    await wr(dut, ICC, 0x7A7A7A)
    await wr(dut, INTM, 0x1FFFFFFF)
    await wr(dut, CRAC, (A << 16) | D)
    await ClockCycles(dut.clk_i, 220)
    await ReadOnly()
    assert sv(dut.dma_req_o) == 1
    assert sv(dut.ac97_reset_pad_o_) == 1
    assert sv(dut.int_o) == 1
    await wait_frame(link, link["fidx"] + 3)

    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    await Timer(1, "ns")
    assert sv(dut.dma_req_o) == 0, "dma_req_o reset must be asynchronous"
    assert sv(dut.ac97_reset_pad_o_) == 0, "codec reset must be asynchronous"
    await ClockCycles(dut.clk_i, 30)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    e0 = link["edges"]
    for a in (CSR, OCC0, OCC1, ICC, CRAC, INTM, INTS):
        v = await rd(dut, a)
        assert v == 0, "after reset " + hex(a) + " = " + str(v)
    await edge_ro(dut)
    assert sv(dut.int_o) == 0
    assert sv(dut.dma_req_o) == 0
    await Timer(2000, "ns")
    rs = [r for r in link["rises"] if r > e0]
    assert len(rs) > 0 and rs[0] == e0 + 2, "first sync after reset " + str(rs[:1]) + " e0 " + str(e0)
    for _ in range(3):
        await next_frame(link)
    b = frame_bits(link, link["fidx"] - 1)
    assert get_slot(b, 2) == D << 4, "CRAC write data must survive reset"
    assert get_slot(b, 1) == 0
    assert get_slot(b, 0) == 0
