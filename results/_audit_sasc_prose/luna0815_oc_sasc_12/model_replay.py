"""Auditor script (not model code) for suite oc_sasc#12 of run testgen_openai-gpt-6-luna_20261107-0815,
test transmit_frame_and_respect_cts (first failure: "TX bit 2: expected 1, got 0").

1. Bit-tick spacing at the suite's div0=1, div1=1, computed two ways:
   (a) a sentence-by-sentence transcription of the prose spec's "Baud generator" section
       (experiments/spec_style/oc_sasc_prose.md), written for this audit;
   (b) the verified cycle model (scripts/spec_checks/test_oc_sasc_spec.py, class Model).
2. Replay of the test's exact stimulus on the verified model, printing the txd_o trace the test
   captures, the start index it finds, and what it samples with bit_period = 16 (suite) and 24.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/luna0815_oc_sasc_12/model_replay.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402

DIV0, DIV1 = 1, 1


def prose_brg(div0, div1, ncyc=3000):
    """Prose 'Baud generator' section, one rule per line. Returns (rise cycles, x4 cycles, bit-tick cycles)."""
    c1 = c2 = 0           # "an 8-bit counter, cleared by reset" (both stages)
    f1 = f2 = 0           # done flags: "high in exactly those cycles that follow a cycle in which the counter equaled divN"
    f2_prev = 0           # stage 2 flag in the previous cycle (for "rise")
    rc = 0                # "a 2-bit counter that is cleared by reset" counting rises
    rc_hist = [0, 0]      # rc one and two cycles earlier
    rises, x4, bit = [], [], []
    for t in range(ncyc):
        rise = int(f2 and not f2_prev)                 # "high but was low in the previous cycle is a rise"
        if rise:
            rises.append(t)
        if (t - 2) in rises:
            x4.append(t)                               # "a one-cycle pulse two cycles after the rise"
        if rc_hist[0] == 0 and rc_hist[1] != 0:
            bit.append(t)                              # "read 0 in the previous cycle and did not read 0 in the cycle before"
        # edge at the end of cycle t, using this cycle's values
        n_f1 = int(c1 == div0)
        n_c1 = 0 if f1 else (c1 + 1) & 255             # "cleared if the flag is high in that cycle, and otherwise counts up by one"
        n_f2 = int(c2 == div1)
        n_c2 = 0 if f2 else ((c2 + 1) & 255 if f1 else c2)  # "cleared if its own flag is high, and otherwise counts up ... when the stage 1 done flag is high"
        n_rc = (rc + 1) & 3 if rise else rc            # "steps on the edge that ends each rise"
        rc_hist = [rc, rc_hist[0]]
        f2_prev = f2
        c1, f1, c2, f2, rc = n_c1, n_f1, n_c2, n_f2, n_rc
    return rises, x4, bit


def model_brg(div0, div1, ncyc=3000):
    m = Model()
    i = dict(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
    x4, bit = [], []
    for t in range(ncyc):
        if m.x4:
            x4.append(t)
        if m.sio_ce:
            bit.append(t)
        m.edge(1, i)
    return x4, bit


def gaps(ts):
    return sorted({b - a for a, b in zip(ts[5:], ts[6:])})


def short_trace(c1_div0, div1, n=30):
    """First cycles of the prose transcription, to quote in the audit."""
    c1 = c2 = 0
    f1 = f2 = 0
    rows = []
    for t in range(n):
        rows.append((t, c1, f1, c2, f2))
        n_f1 = int(c1 == c1_div0); n_c1 = 0 if f1 else (c1 + 1) & 255
        n_f2 = int(c2 == div1); n_c2 = 0 if f2 else ((c2 + 1) & 255 if f1 else c2)
        c1, f1, c2, f2 = n_c1, n_f1, n_c2, n_f2
    return rows


def replay():
    """The test's stimulus, edge by edge (see suite_original.py lines 9-68)."""
    m = Model()
    m.areset()
    i = dict(div0=0, div1=0, loop=0, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0)
    for _ in range(8):                 # start(): rst low for ClockCycles(8)
        m.edge(0, i)
    i.update(div0=1, div1=1, loop=0, rxd_i=1, cts_i=1)   # rst=1 and these set at the same falling edge
    for _ in range(80):                # settle_cycles(80)
        m.edge(1, i)
    i.update(din_i=0xA6, we_i=1)       # push_byte: one rising edge with we_i=1
    m.edge(1, i)
    i["we_i"] = 0
    blocked = []
    for _ in range(100):               # capture_txd(100), cts_i still 1
        m.edge(1, i)
        blocked.append(m.outputs()["txd_o"])
    i["cts_i"] = 0                     # set 1 ns after the 100th capture edge
    trace, ticks, loads = [], [], []
    for k in range(300):               # capture_txd(300)
        if m.sio_ce:
            ticks.append(k)            # edge k (the one producing trace[k]) ends a bit-tick cycle
        le, _ = m.edge(1, i)
        if le:
            loads.append(k)
        trace.append(m.outputs()["txd_o"])
    return blocked, trace, ticks, loads


if __name__ == "__main__":
    rises, px, pb = prose_brg(DIV0, DIV1)
    mx, mb = model_brg(DIV0, DIV1)
    print(f"div0={DIV0} div1={DIV1}")
    print(f"  prose transcription: rise spacing {gaps(rises)}, oversampling-tick spacing {gaps(px)}, "
          f"bit-tick spacing {gaps(pb)}")
    print(f"  verified Model     : oversampling-tick spacing {gaps(mx)}, bit-tick spacing {gaps(mb)}")
    print("  first cycles of the prose transcription (t, stage1 counter, stage1 flag, stage2 counter, stage2 flag):")
    for row in short_trace(DIV0, DIV1, 16):
        print("   ", row)

    blocked, trace, ticks, loads = replay()
    print(f"\nreplay: blocked window all 1: {all(v == 1 for v in blocked)}")
    print(f"  frame-start (load) edge index in the 300-sample capture: {loads}; bit-tick edges: {ticks[:14]}")
    start = next(k for k in range(1, len(trace)) if trace[k - 1] == 1 and trace[k] == 0)
    runs, cur, n = [], trace[start], 0
    for v in trace[start:]:
        if v == cur:
            n += 1
        else:
            runs.append((cur, n)); cur, n = v, 1
    runs.append((cur, n))
    print(f"  start_index={start}; txd_o runs from start_index (value, cycles): {runs}")
    want = [0] + [(0xA6 >> b) & 1 for b in range(8)] + [1]
    for period in (16, 24):
        print(f"  bit_period={period}:")
        for b, w in enumerate(want):
            k = start + b * period + period // 2
            got = trace[k] if k < len(trace) else None
            slot = (k - start) // 24
            print(f"    TX bit {b}: sample index {k} (+{k - start}) -> {got}, expected {w}"
                  f"{'' if got == w else '   <-- MISMATCH'}   (true 24-cycle slot {slot})")
            if got != w:
                break
        else:
            k = start + 10 * period + period // 2
            print(f"    idle sample index {k} -> {trace[k] if k < len(trace) else 'beyond trace'} (expected 1)")
