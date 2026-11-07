"""Bit-tick spacing at div0 = div1 = 2 (and a few other settings), from an 8-cycle reset, under every
combination of readings of the prose "Baud generator" rules (experiments/spec_style/oc_sasc_prose.md).
My own code (pure Python, no model-written code). Options:
  s1flag  prev : stage 1 flag(t) = (counter(t-1) == div0)   [literal: "cycles that follow a cycle in which"]
          same : stage 1 flag(t) = (counter(t) == div0)     [misreading: combinational compare]
  s2flag  prev / same : the same choice for the stage 2 flag
  gate    none : stage-2 clear runs on every edge; only the count-up needs stage-1 done   [narrow scope, = RTL]
          clear: stage-2 clear also needs stage-1 done                                   [wide scope of "when"]
          all  : stage-2 counter and its flag only update on stage-1-done cycles (stage 2 clocked by stage 1)
Done flags are not reset (the prose says only the counters are "cleared by reset").
"""
import itertools
import sys


def spacing(div0, div1, s1flag, s2flag, gate, cycles=4000):
    c1 = f1r = c2 = f2r = f2prev = rc = z1 = z2 = 0
    ticks = []
    for t in range(cycles):
        reset = t < 8
        f1 = int(c1 == div0) if s1flag == "same" else f1r
        f2 = int(c2 == div1) if s2flag == "same" else f2r
        rise = int(f2 and not f2prev)
        if int(z1 and not z2):
            ticks.append(t)
        n_c1 = 0 if (reset or f1) else (c1 + 1) & 255
        n_f1r = int(c1 == div0)
        n_f2r = int(c2 == div1)
        if gate == "none":
            n_c2 = 0 if f2 else ((c2 + 1) & 255 if f1 else c2)
        elif gate == "clear":
            n_c2 = (0 if f2 else (c2 + 1) & 255) if f1 else c2
        else:  # all
            n_c2 = (0 if f2 else (c2 + 1) & 255) if f1 else c2
            n_f2r = int(c2 == div1) if f1 else f2r
        if reset:
            n_c2 = 0
        n_rc = 0 if reset else ((rc + 1) & 3 if rise else rc)
        z2, z1 = z1, int(rc == 0)
        c1, f1r, c2, f2r, f2prev, rc = n_c1, n_f1r, n_c2, n_f2r, f2, n_rc
    gaps = sorted(set(b - a for a, b in zip(ticks[5:], ticks[6:])))
    return gaps


settings = [(2, 2)] if len(sys.argv) < 2 else [tuple(map(int, a.split(","))) for a in sys.argv[1:]]
for div0, div1 in settings:
    print(f"=== div0={div0} div1={div1}")
    for s1flag, s2flag, gate in itertools.product(["prev", "same"], ["prev", "same"], ["none", "clear", "all"]):
        tag = "  <- literal prose reading (= RTL)" if (s1flag, s2flag, gate) == ("prev", "prev", "none") else ""
        print(f"  s1flag={s1flag:4} s2flag={s2flag:4} gate={gate:5}: bit-tick spacing {spacing(div0, div1, s1flag, s2flag, gate)}{tag}")
