"""Challenge of the 0906 oc_sasc#0 audit: which readings of the prose "Baud generator" section
(experiments/spec_style/oc_sasc_prose.md) give the suite's period = 80 cycles per external bit at
div0 = div1 = 3 (the suite's Bench defaults)?  My own transcription; no model-written code.

Axes (first value of each = the literal text):
  s1   late : "The flag is high in exactly those cycles that follow a cycle in which the counter equaled div0"
       same : (misreading) flag high in the same cycle the counter equals div0
  s2   late / same : the same choice for the stage 2 done flag ("...that follow a cycle in which the second
       counter equaled div1")
  gate none : "On each edge the second counter is cleared if its own flag is high, and otherwise counts up by one
              when the stage 1 done flag is high in that cycle"  ->  clear on own flag; count only on stage-1 done
       clear: the trailing "when the stage 1 done flag is high" scopes over BOTH branches (clear also waits for it)
       all  : stage 2 (counter AND its flag) only updates on stage-1-done edges ("cascaded" = clocked by stage 1)
The rest is literal: rise = flag high now and low in the previous cycle; oversampling tick = rise two cycles
later; 2-bit counter steps on the edge ending each rise; bit tick = counter read 0 in the previous cycle and
not 0 in the cycle before.  The receiver's PLL steps once per oversampling tick, 4 phases per bit, so the
receiver's bit time (with no input edges) is 4 x the oversampling-tick spacing.

Also cross-checks the literal row against the verified RTL cycle model (scripts/spec_checks/test_oc_sasc_spec.py).
    cd /Users/swarchisk./Downloads/rtl-env && docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/challenge_0906_oc_sasc_0/brg_readings.py
"""
import itertools
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "spec_checks"))


def brg(div0, div1, s1="late", s2="late", gate="none", n=6000, reset=12):
    """reset = number of cycles at the start with rst low: the counters ("cleared by reset") are cleared on those
    edges; the flags are not reset and keep working. Ticks are recorded only after reset."""
    c1 = f1 = c2 = f2 = f2_prev = cnt = 0
    hist1 = hist2 = 1                     # (cnt == 0) one and two cycles earlier; start "not a tick"
    rises, x4, bits = [], set(), []
    for t in range(n + reset):
        f1_now = int(c1 == div0) if s1 == "same" else f1
        f2_now = int(c2 == div1) if s2 == "same" else f2
        rise = int(f2_now and not f2_prev)
        if rise and t >= reset:
            rises.append(t)
            x4.add(t + 2)
        if hist1 and not hist2 and t >= reset:
            bits.append(t)
        # the edge that ends cycle t (pre-edge values everywhere)
        n_f1 = int(c1 == div0)
        n_c1 = 0 if f1_now else (c1 + 1) & 255
        if gate == "none":
            n_c2 = 0 if f2_now else ((c2 + 1) & 255 if f1_now else c2)
            n_f2 = int(c2 == div1)
        elif gate == "clear":
            n_c2 = (0 if f2_now else (c2 + 1) & 255) if f1_now else c2
            n_f2 = int(c2 == div1)
        else:  # all
            n_c2 = (0 if f2_now else (c2 + 1) & 255) if f1_now else c2
            n_f2 = int(c2 == div1) if f1_now else f2
        n_cnt = (cnt + 1) & 3 if rise else cnt
        if t < reset:                     # synchronous reset of the three counters
            n_c1 = n_c2 = n_cnt = 0
        hist2, hist1 = hist1, int(cnt == 0)
        f2_prev = f2_now
        c1, f1, c2, f2, cnt = n_c1, n_f1, n_c2, n_f2, n_cnt
    x4 = sorted(x4)
    gaps = lambda xs: sorted({b - a for a, b in zip(xs[20:], xs[21:])})
    return gaps(x4), gaps(bits)


def verified(div0, div1, n=6000):
    from test_oc_sasc_spec import Model
    m = Model()
    i = dict(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
    for _ in range(12):
        m.areset()
        m.edge(0, i)
    x4, bits = [], []
    for t in range(n):
        if m.x4:
            x4.append(t)
        if m.sio_ce:
            bits.append(t)
        m.edge(1, i)
    gaps = lambda xs: sorted({b - a for a, b in zip(xs[20:], xs[21:])})
    return gaps(x4), gaps(bits)


print("div0 = 3, div1 = 3 (suite Bench defaults); the suite drives external bits of 80 cycles\n")
for s1, s2, gate in itertools.product(["late", "same"], ["late", "same"], ["none", "clear", "all"]):
    x4, bit = brg(3, 3, s1, s2, gate)
    tag = "   <- literal text" if (s1, s2, gate) == ("late", "late", "none") else ""
    if bit == [80]:
        tag += "   <- gives the suite's 80"
    if s1 == "same" or s2 == "same":
        tag += "   (contradicts an explicit 'follow a cycle' sentence)"
    print(f"  s1={s1:4} s2={s2:4} gate={gate:5}: oversampling-tick spacing {x4}, bit-tick spacing {bit}{tag}")
vx4, vbit = verified(3, 3)
print(f"\n  verified RTL cycle model: oversampling-tick spacing {vx4}, bit-tick spacing {vbit}")

print("\nLiteral text vs verified model over div0 0..7 x div1 1..7 (bit-tick spacing):")
same = 0
total = 0
diff = []
for d0 in range(8):
    for d1 in range(1, 8):
        total += 1
        a, v = brg(d0, d1), verified(d0, d1)
        if a == v:
            same += 1
        else:
            diff.append((d0, d1, a, v))
print(f"  identical (oversampling and bit-tick spacing) in {same}/{total} settings; differing: {diff}")

print("\nClosed forms at div0 = div1 = 3:")
for name, v in [("4*(div0+2)*div1", 4 * 5 * 3), ("4*(div0+2)*(div1+1)", 4 * 5 * 4),
                ("4*(div0+1)*(div1+1)", 4 * 4 * 4), ("4*(div0+2)*(div1+2)", 4 * 5 * 5)]:
    print(f"  {name:22} = {v}")
