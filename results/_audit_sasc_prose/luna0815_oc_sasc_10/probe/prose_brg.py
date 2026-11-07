"""Baud generator written from the prose spec sentences alone (experiments/spec_style/oc_sasc_prose.md,
"Baud generator" and "Reset"), auditor-written. Counts rises, oversampling ticks and bit ticks after the
model's reset sequence (rst low for 8 rising edges) for div0=0 with div1=0 and div1=1.

Prose rules used:
  stage 1 flag: high in exactly the cycles that follow a cycle in which counter1 == div0
  counter1: on each edge cleared if flag1 high in that cycle, else +1 (mod 256); cleared by reset
  stage 2 flag: high in exactly the cycles that follow a cycle in which counter2 == div1
  counter2: on each edge cleared if flag2 high, else +1 when flag1 high in that cycle; cleared by reset
  rise: flag2 high and flag2 low in the previous cycle
  oversampling tick: one-cycle pulse two cycles after each rise
  rise counter (2 bits): cleared by reset, steps on the edge that ends each rise
  bit tick: high when the rise counter read 0 in the previous cycle and not 0 in the cycle before that
Unknown power-up values are None; reset-on-edge clears happen on rising edges while rst is low.
"""


def run(div0, div1, reset_cycles=8, after=3000):
    c1 = c2 = rc = None          # counters, unknown at power-up
    f1 = f2 = None               # flags, unknown at power-up
    hist_f2 = [None]             # flag2 per cycle
    hist_rc = [None, None]       # rise counter per cycle
    rises = []
    out = {"rises_after_reset": 0, "x4_after_reset": 0, "bit_ticks_after_reset": 0}
    total = reset_cycles + after
    for cyc in range(total):
        rst_low = cyc < reset_cycles
        # values in this cycle: c1, c2, rc, f1, f2
        prev_f2 = hist_f2[-1]
        rise = (f2 == 1 and prev_f2 == 0)
        if rise:
            rises.append(cyc)
        x4 = (cyc - 2) in rises
        bit_tick = (hist_rc[-1] == 0 and hist_rc[-2] is not None and hist_rc[-2] != 0)
        if not rst_low:
            out["rises_after_reset"] += rise
            out["x4_after_reset"] += x4
            out["bit_ticks_after_reset"] += bit_tick
        # edge at the end of this cycle (uses this cycle's values)
        n_f1 = None if c1 is None else int(c1 == div0)
        n_f2 = None if c2 is None else int(c2 == div1)
        if rst_low:
            n_c1, n_c2, n_rc = 0, 0, 0
        else:
            n_c1 = 0 if f1 == 1 else (c1 + 1) % 256
            n_c2 = 0 if f2 == 1 else ((c2 + 1) % 256 if f1 == 1 else c2)
            n_rc = (rc + 1) % 4 if rise else rc
        hist_f2.append(f2)
        hist_rc.append(rc)
        c1, c2, rc, f1, f2 = n_c1, n_c2, n_rc, n_f1, n_f2
    return out


if __name__ == "__main__":
    for d0, d1 in [(0, 0), (0, 1), (1, 0), (5, 0)]:
        print(f"div0={d0} div1={d1}: {run(d0, d1)}  (3000 cycles after reset release)")
