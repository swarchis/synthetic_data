"""Prose-literal model of the "Baud generator" section of experiments/spec_style/oc_sasc_prose.md (written from
that section's sentences only, not from the RTL or the verified Model), run with the suite's settings: random
power-up state, rst low for 8 edges, then N cycles with constant div0/div1. Counts rises, oversampling ticks
and bit ticks after reset release.

    python3 -I results/_audit_sasc_prose/luna0815_oc_sasc_8/probe_prose_brg.py
"""
import random


def run(div0, div1, n, seed):
    rng = random.Random(seed)
    # power-up state is unknown: pick it at random
    cnt1, cnt2, rc = rng.randrange(256), rng.randrange(256), rng.randrange(4)
    prev_cnt1, prev_cnt2 = rng.randrange(256), rng.randrange(256)    # the cycle before power-up, for the flags
    flag2_prev = rng.randrange(2)
    rc_hist = [rng.randrange(4), rng.randrange(4)]                      # rc in cycles t-2, t-1
    rise_hist = [0, 0]                                                  # rise in cycles t-2, t-1
    counts = {"rise": 0, "os_tick": 0, "bit_tick": 0}
    for t in range(8 + n):
        rst_low = t < 8
        # "The flag is high in exactly those cycles that follow a cycle in which the counter equaled div0."
        flag1 = int(prev_cnt1 == div0)
        # "... a 'stage 2 done' flag that is high in exactly those cycles that follow a cycle in which the
        #  second counter equaled div1."
        flag2 = int(prev_cnt2 == div1)
        # "Each cycle in which the stage 2 done flag is high but was low in the previous cycle is a rise."
        rise = int(flag2 and not flag2_prev)
        # "Every rise produces one oversampling tick: a one-cycle pulse two cycles after the rise."
        os_tick = rise_hist[0]
        # "The bit tick is high in a cycle exactly when this counter read 0 in the previous cycle and did not
        #  read 0 in the cycle before that one."
        bit_tick = int(rc_hist[1] == 0 and rc_hist[0] != 0)
        if not rst_low:
            counts["rise"] += rise; counts["os_tick"] += os_tick; counts["bit_tick"] += bit_tick
        # ---- edge at the end of cycle t ----
        prev_cnt1, prev_cnt2, flag2_prev = cnt1, cnt2, flag2
        rise_hist = [rise_hist[1], rise]
        rc_hist = [rc_hist[1], rc]
        if rst_low:   # "cleared by reset": on rising edges while rst is low
            cnt1, cnt2, rc = 0, 0, 0
        else:
            # "On each edge the counter is cleared if the flag is high in that cycle, and otherwise counts up by one"
            cnt1 = 0 if flag1 else (cnt1 + 1) & 255
            # "On each edge the second counter is cleared if its own flag is high, and otherwise counts up by one
            #  when the stage 1 done flag is high in that cycle"
            cnt2 = 0 if flag2 else ((cnt2 + 1) & 255 if flag1 else cnt2)
            # "... a 2-bit counter that is cleared by reset and steps on the edge that ends each rise"
            rc = (rc + 1) & 3 if rise else rc
    return counts


for div0, div1, n in [(0, 0, 600), (0, 0, 1800), (5, 0, 1800), (0, 1, 600), (0, 1, 1800)]:
    seen = {str(run(div0, div1, n, s)) for s in range(200)}
    print(f"prose div0={div0} div1={div1} cycles after reset={n}: counts over 200 random power-up states: {sorted(seen)}")
