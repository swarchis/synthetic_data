"""Baud generator of experiments/spec_style/oc_sasc_prose.md, written directly from its sentences, under two
readings of the stage 2 sentence:

  "On each edge the second counter is cleared if its own flag is high, and otherwise counts up by one when
   the stage 1 done flag is high in that cycle (wrapping from 255 to 0)."

  A (natural parse): "when the stage 1 done flag is high" qualifies only "counts up by one".
                     clear if flag2; else +1 if flag1; else hold.
  B (strained parse): the "when" clause scopes over the whole sentence, so clearing also needs flag1.
                     if flag1: (clear if flag2 else +1); else hold.

Prints the bit-tick spacing and the oversampling-tick spacing for each reading. Pure Python, my own code,
no model-written code.
    python3 prose_readings.py [div0 div1]
"""
import sys


def run(div0, div1, reading, cycles=2000):
    c0 = c1 = 0          # stage counters (cleared by reset; we start right after reset)
    f1 = f2 = 0          # stage 1 / stage 2 done flags (flag high in cycles that follow counter == div)
    f2_prev = 0          # stage 2 flag in the previous cycle (for "rise")
    rise_d1 = rise_d2 = 0  # oversampling tick = rise delayed two cycles
    cnt = 0              # 2-bit rise counter
    cnt_d1 = cnt_d2 = 0  # what cnt read one and two cycles ago (reset value 0)
    bit_ticks, os_ticks = [], []
    for t in range(cycles):
        # values in cycle t
        rise = int(f2 and not f2_prev)
        os_tick = rise_d2
        bit_tick = int(cnt_d1 == 0 and cnt_d2 != 0)
        if bit_tick:
            bit_ticks.append(t)
        if os_tick:
            os_ticks.append(t)
        # edge at the end of cycle t
        n_f1 = int(c0 == div0)
        n_c0 = 0 if f1 else (c0 + 1) & 255
        n_f2 = int(c1 == div1)
        if reading == "A":
            n_c1 = 0 if f2 else ((c1 + 1) & 255 if f1 else c1)
        else:
            n_c1 = (0 if f2 else (c1 + 1) & 255) if f1 else c1
        n_cnt = (cnt + 1) & 3 if rise else cnt
        cnt_d2, cnt_d1 = cnt_d1, cnt
        rise_d2, rise_d1 = rise_d1, rise
        f2_prev = f2
        c0, c1, f1, f2, cnt = n_c0, n_c1, n_f1, n_f2, n_cnt
    sp = lambda xs: sorted(set(b - a for a, b in zip(xs[2:], xs[3:])))  # steady state
    return sp(bit_ticks), sp(os_ticks)


if __name__ == "__main__":
    d0, d1 = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) > 2 else (3, 2)
    for r in "AB":
        b, o = run(d0, d1, r)
        print(f"div0={d0} div1={d1} reading {r}: bit-tick spacing {b}, oversampling-tick spacing {o}")
