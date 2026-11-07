"""Challenge check (adversarial re-audit) of oc_sasc#1 in results/testgen_openai-gpt-6-luna_20261107-0815.

Independent transcription of the prose spec experiments/spec_style/oc_sasc_prose.md (sections "Reset",
"FIFOs" for the transmit FIFO, "Baud generator", "Transmitter"), written from the sentences only, not from
the RTL and not from the first auditor's prose_brg.py. It replays the exact cycle-level stimulus of the
suite's two failing tests (div0=1, div1=0) and reports what the prose predicts for txd_o and full_o at the
failing assertions (suite lines 69 and 118), plus a long horizon after them.

Readings tried (each one is something a reader could take from the wording):
  literal      : the done flags are not reset (Reset: "Anything not described as reset keeps working
                 normally during reset").
  f2_reset     : "cleared by reset" read as also covering the stage 2 done flag.
  f1f2_reset   : both done flags read as cleared by reset.
  gated_clear  : the second counter read as updating (clear or count) only in cycles where stage 1 done is high.
  f2_reset+gated, f1f2_reset+gated : combinations.
Unknown power-up state (everything before the first reset edge) is randomized over many seeds; the set of
outcomes over all seeds is printed, so any dependence on power-up values would show.

Pure Python, no model-written code. Run: python3 -I prose_tx.py
"""
import random

VARIANTS = {
    "literal": {},
    "f2_reset": {"f2_reset": 1},
    "f1f2_reset": {"f1_reset": 1, "f2_reset": 1},
    "gated_clear": {"gated_clear": 1},
    "f2_reset+gated": {"f2_reset": 1, "gated_clear": 1},
    "f1f2_reset+gated": {"f1_reset": 1, "f2_reset": 1, "gated_clear": 1},
}


class Prose:
    def __init__(s, variant, rng):
        s.V = VARIANTS[variant]
        r8, b, r4, r16 = (lambda: rng.randrange(256)), (lambda: rng.randrange(2)), (lambda: rng.randrange(4)), \
            (lambda: rng.randrange(16))
        # register values in the current cycle; power-up values are unknown -> random
        s.c1, s.f1, s.c2, s.f2, s.rc = r8(), b(), r8(), b(), r4()
        s.snap, s.bitcnt, s.wasbusy, s.txd = b(), r16(), b(), b()
        s.frame = [b() for _ in range(10)]
        s.wp, s.rp, s.wrapped = r4(), r4(), b()
        s.mem = [r8() for _ in range(4)]
        # histories needed by the "previous cycle" rules (unknown before power-up -> random)
        s.f2_p = b()                    # stage 2 done flag one cycle ago (for "rise")
        s.rise_p, s.rise_pp = b(), b()  # rise one / two cycles ago (oversampling tick = rise two cycles ago)
        s.rc_p, s.rc_pp = r4(), r4()    # 2-bit rise counter one / two cycles ago (bit tick)
        s.bitcnt_p = r16()              # bit counter one cycle ago (busy)
        s.busy_p, s.snap_p, s.cts_p = b(), b(), b()   # one cycle ago (request)
        s.stats = {"rises": 0, "os_ticks": 0, "bit_ticks": 0, "frame_starts": 0}

    def outputs(s):
        return {"txd_o": s.txd, "full_o": int(s.wp == s.rp and s.wrapped == 1)}

    def step(s, i, count):
        V = s.V
        rst_low = i["rst"] == 0
        if rst_low:                       # "The FIFO pointers ... are reset asynchronously, as soon as rst goes low"
            s.wp = s.rp = 0
        # values in this cycle
        rise = int(s.f2 == 1 and s.f2_p == 0)            # "high but was low in the previous cycle is a rise"
        os_tick = s.rise_pp                               # "a one-cycle pulse two cycles after the rise"
        bit_tick = int(s.rc_p == 0 and s.rc_pp != 0)      # "read 0 in the previous cycle and did not read 0 ... before"
        busy = int(s.bitcnt_p != 9)                       # "busy in a cycle when its bit counter was not 9 in the previous cycle"
        request = int(s.snap_p == 0 and s.busy_p == 0 and s.cts_p == 0)   # snapshot "not empty", not busy, cts_i 0
        empty = int(s.wp == s.rp and s.wrapped == 0)
        start = int(request and bit_tick)                 # "both a request and a bit tick"
        if count:
            s.stats["rises"] += rise; s.stats["os_ticks"] += os_tick
            s.stats["bit_ticks"] += bit_tick; s.stats["frame_starts"] += start
        n = {}
        # Baud generator
        n["f1"] = 0 if (rst_low and V.get("f1_reset")) else int(s.c1 == i["div0"])
        n["c1"] = 0 if rst_low else (0 if s.f1 else (s.c1 + 1) % 256)
        n["f2"] = 0 if (rst_low and V.get("f2_reset")) else int(s.c2 == i["div1"])
        if rst_low:
            n["c2"] = 0
        elif V.get("gated_clear"):
            n["c2"] = (0 if s.f2 else (s.c2 + 1) % 256) if s.f1 else s.c2
        else:
            n["c2"] = 0 if s.f2 else ((s.c2 + 1) % 256 if s.f1 else s.c2)
        n["rc"] = 0 if rst_low else ((s.rc + 1) % 4 if rise else s.rc)
        # Transmitter
        n["snap"] = 1 if rst_low else (empty if bit_tick else s.snap)
        if start:
            byte = s.mem[s.rp]
            n["frame"] = [0] + [(byte >> k) & 1 for k in range(8)] + [1]
        elif bit_tick and busy:
            n["frame"] = s.frame[1:] + [1]
        else:
            n["frame"] = s.frame
        if rst_low:
            n["bitcnt"] = 9
        elif start:
            n["bitcnt"] = 0
        elif bit_tick and busy:
            n["bitcnt"] = (s.bitcnt + 1) % 16
        else:
            n["bitcnt"] = s.bitcnt
        n["txd"] = 1 if rst_low else (((s.frame[0] if (busy or s.wasbusy) else 1) if bit_tick else s.txd))
        n["wasbusy"] = 0 if rst_low else (busy if bit_tick else s.wasbusy)
        # Transmit FIFO (written by we_i, read by a frame start)
        we = i["we"]
        n["wrapped"] = 0 if rst_low else (1 if (we and (s.wp + 1) % 4 == s.rp) else (0 if start else s.wrapped))
        if we:
            s.mem[s.wp] = i["din"]
        if rst_low:
            n["wp"], n["rp"] = 0, 0
        else:
            n["wp"], n["rp"] = (s.wp + we) % 4, (s.rp + start) % 4
        # histories
        s.f2_p = s.f2
        s.rise_pp, s.rise_p = s.rise_p, rise
        s.rc_pp, s.rc_p = s.rc_p, s.rc
        s.bitcnt_p = s.bitcnt
        s.busy_p = busy
        s.snap_p = s.snap
        s.cts_p = i["cts"]
        for k, v in n.items():
            setattr(s, k, v)


class Bench:
    """Mirrors the suite's cycle(): inputs set after a rising edge apply to the cycle that edge starts;
    outputs read after a rising edge are the values in that cycle."""

    def __init__(s, variant, seed, div0, div1):
        s.m = Prose(variant, random.Random(seed))
        s.inp = {"rst": 0, "cts": 0, "we": 0, "din": 0, "div0": div0, "div1": div1}
        s.released = False

    def cycle(s):
        s.m.step(dict(s.inp), count=s.inp["rst"] == 1)
        return s.m.outputs()

    def start(s):
        # suite start(): inputs idle, rst low, 8 rising edges, rst high at the falling edge, 1 more rising edge
        for _ in range(8):
            s.cycle()
        s.inp["rst"] = 1          # set at the falling edge; the next rising edge samples rst = 1
        return s.cycle()

    def push_byte(s, v):
        s.inp["din"], s.inp["we"] = v, 1
        s.cycle()
        s.inp["we"] = 0
        return s.cycle()


def test1(variant, seed, div0, div1, horizon):
    """reset_and_transmit_frame up to suite line 69, then `horizon` more cycles."""
    b = Bench(variant, seed, div0, div1)
    o = b.start()
    early = [o["txd_o"] == 1]
    b.inp["cts"] = 1
    b.push_byte(0xA6)
    for _ in range(100):
        early.append(b.cycle()["txd_o"] == 1)
    b.inp["cts"] = 0
    found_at = None
    for k in range(100 + horizon):
        if b.cycle()["txd_o"] == 0:
            found_at = k
            break
    return {"pre_line69_txd_checks_pass": all(early), "txd0_at_iteration": found_at,
            "line69_passes": found_at is not None and found_at < 100, **b.m.stats}


def test2(variant, seed, div0, div1, horizon):
    """transmit_fifo_full_and_cts up to suite line 118, then `horizon` more cycles."""
    b = Bench(variant, seed, div0, div1)
    b.start()
    b.inp["cts"] = 1
    for v in (0x11, 0x22, 0x33, 0x44):
        o = b.push_byte(v)
    early = [o["full_o"] == 1, o["txd_o"] == 1]
    for _ in range(80):
        o = b.cycle()
        early += [o["full_o"] == 1, o["txd_o"] == 1]
    b.inp["cts"] = 0
    found_at = None
    for k in range(120 + horizon):
        if b.cycle()["full_o"] == 0:
            found_at = k
            break
    return {"pre_line118_checks_pass": all(early), "full0_at_iteration": found_at,
            "line118_passes": found_at is not None and found_at < 120, **b.m.stats}


def outcomes(fn, variant, div0, div1, seeds=300, horizon=20000):
    seen = {}
    for sd in range(seeds):
        r = fn(variant, sd, div0, div1, horizon)
        key = tuple(sorted(r.items()))
        seen[key] = seen.get(key, 0) + 1
    return seen


if __name__ == "__main__":
    for div0, div1, seeds, horizon in [(1, 0, 64, 5000), (1, 1, 32, 2000), (2, 1, 32, 2000)]:
        print(f"######## div0={div0} div1={div1}  ({seeds} power-up seeds; long horizon {horizon} cycles past each window)")
        for variant in VARIANTS:
            for name, fn in (("test1 reset_and_transmit_frame", test1), ("test2 transmit_fifo_full_and_cts", test2)):
                seen = outcomes(fn, variant, div0, div1, seeds, horizon)
                for key, cnt in seen.items():
                    print(f"  {variant:17} {name:33} seeds={cnt:3} {dict(key)}")
