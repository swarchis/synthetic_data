"""Challenger check (pure Python, no imports): with div0 = div1 = 0 held, which assumptions about the
not-reset baud-generator state at reset release give sustained ticks?

The prose fixes the reset values of the two 8-bit counters and the 2-bit rise counter (all 0, "cleared by
reset"). Everything else is "not described as reset" and so, per the prose, is whatever its rule gives
during reset. Here every one of those bits is instead left free (0 or 1) at the first cycle after
release, to cover every possible misreading of reset at once:
  d1   stage 1 done flag              d2  stage 2 done flag
  d2p  stage 2 done flag one cycle earlier (what "was low in the previous cycle" looks at)
  r1, r2  the rise pipeline (oversampling tick = rise two cycles earlier)
  z1   "rise counter read 0 in the previous cycle"     t  current bit tick
Counts oversampling ticks and bit ticks over 3000 cycles after release (cycles 0-3 excluded, so pulses
that are only leftovers of the chosen initial pipeline bits do not count).
"""
from itertools import product


def run(d1, d2, d2p, r1, r2, z1, t, div0=0, div1=0, cycles=3000):
    c1 = c2 = rc = 0
    os_ticks = bit_ticks = 0
    for k in range(cycles):
        rise = d2 and not d2p
        if k > 3:
            os_ticks += r2
            bit_ticks += t
        n_c1 = 0 if d1 else (c1 + 1) & 255
        n_d1 = int(c1 == div0)
        n_c2 = 0 if d2 else ((c2 + 1) & 255 if d1 else c2)
        n_d2 = int(c2 == div1)
        n_rc = (rc + 1) & 3 if rise else rc
        n_z1 = int(rc == 0)
        n_t = int(rc == 0 and not z1)
        n_r1, n_r2 = int(rise), r1
        c1, d1, c2, d2, d2p, rc, z1, t, r1, r2 = n_c1, n_d1, n_c2, n_d2, d2, n_rc, n_z1, n_t, n_r1, n_r2
    return os_ticks, bit_ticks


prose = dict(d1=1, d2=1, d2p=1, r1=0, r2=0, z1=1, t=0)
print("prose state at release:", prose, "->", run(**prose))
ticking = []
for bits in product((0, 1), repeat=7):
    s = dict(zip(("d1", "d2", "d2p", "r1", "r2", "z1", "t"), bits))
    o, b = run(**s)
    if o or b:
        ticking.append((s, o, b))
print(f"{len(ticking)} of 128 initial states give any tick after cycle 3:")
for s, o, b in ticking:
    print(f"  {s} -> oversampling ticks {o}, bit ticks {b}")
print("all ticking states have d1=1 and d2=0:", all(s["d1"] == 1 and s["d2"] == 0 for s, _, _ in ticking))
print("every state with d1=1 and d2=0 ticks:",
      all(run(**dict(zip(("d1", "d2", "d2p", "r1", "r2", "z1", "t"), (1, 0) + rest)))[1] > 0
          for rest in product((0, 1), repeat=5)))
for d0 in (1, 2, 5, 255):
    worst = max(run(*bits, div0=d0)[1] for bits in product((0, 1), repeat=7))
    print(f"div0={d0} div1=0: most bit ticks over all 128 initial states = {worst}")
