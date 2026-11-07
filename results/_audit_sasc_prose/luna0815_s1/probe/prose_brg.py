"""Literal transcription of the prose spec's "Baud generator" section (experiments/spec_style/oc_sasc_prose.md),
written from the sentences only (not from the RTL). None = unknown (power-up X). Auditor-written.

Run: python3 prose_brg.py
"""


def eq(a, b):
    return None if a is None or b is None else int(a == b)


def AND(a, b):
    if a == 0 or b == 0:
        return 0
    return None if a is None or b is None else 1


def NOT(a):
    return None if a is None else 1 - a


def run(div0, div1, reset_cycles=8, cycles=400):
    # state in the current cycle; None = unknown at power-up
    c1 = f1 = c2 = f2 = f2_prev = rc = None
    rises, rc_hist, os_ticks, bit_ticks = [], [None, None], [], []
    for t in range(reset_cycles + cycles):
        rst_low = t < reset_cycles
        # "Each cycle in which the stage 2 done flag is high but was low in the previous cycle is a rise."
        rise = AND(f2, NOT(f2_prev))
        rises.append(rise)
        # "Every rise produces one oversampling tick: a one-cycle pulse two cycles after the rise."
        os_tick = rises[t - 2] if t >= 2 else None
        # "The bit tick is high in a cycle exactly when this counter read 0 in the previous cycle and did not
        #  read 0 in the cycle before that one."
        bit_tick = AND(eq(rc_hist[-1], 0), NOT(eq(rc_hist[-2], 0)))
        if not rst_low:
            os_ticks.append(os_tick)
            bit_ticks.append(bit_tick)
        # edge at the end of cycle t
        # "The flag is high in exactly those cycles that follow a cycle in which the counter equaled div0."
        n_f1 = eq(c1, div0)
        # "On each edge the counter is cleared if the flag is high in that cycle, and otherwise counts up by one"
        # (counter "cleared by reset": reset on rising edges while rst is low)
        if rst_low:
            n_c1 = 0
        elif f1 is None:
            n_c1 = None
        else:
            n_c1 = 0 if f1 else (None if c1 is None else (c1 + 1) % 256)
        # stage 2 flag: high in cycles that follow a cycle in which the second counter equaled div1
        n_f2 = eq(c2, div1)
        # "the second counter is cleared if its own flag is high, and otherwise counts up by one when the stage 1
        #  done flag is high in that cycle"
        if rst_low:
            n_c2 = 0
        elif f2 is None:
            n_c2 = None
        elif f2:
            n_c2 = 0
        elif f1 is None:
            n_c2 = None
        else:
            n_c2 = (None if c2 is None else (c2 + 1) % 256) if f1 else c2
        # "The rises are also counted by a 2-bit counter that is cleared by reset and steps on the edge that ends
        #  each rise"
        if rst_low:
            n_rc = 0
        elif rise is None:
            n_rc = None
        else:
            n_rc = (None if rc is None else (rc + 1) % 4) if rise else rc
        rc_hist.append(rc)
        c1, f1, c2, f2_prev, f2, rc = n_c1, n_f1, n_c2, f2, n_f2, n_rc
    after = [r for t, r in enumerate(rises) if t >= reset_cycles]
    bt = [k for k, b in enumerate(bit_ticks) if b == 1]
    return dict(rises=sum(1 for r in after if r == 1), unknown_rises=sum(1 for r in after if r is None),
                oversampling_ticks=sum(1 for x in os_ticks if x == 1), bit_ticks=len(bt),
                unknown_bit_ticks=sum(1 for b in bit_ticks if b is None),
                bit_tick_spacing=sorted({b - a for a, b in zip(bt, bt[1:])}))


if __name__ == "__main__":
    for d0, d1 in [(1, 0), (1, 1), (1, 2), (2, 1), (3, 1)]:
        print(f"div0={d0} div1={d1} (8 reset cycles, 400 cycles after): {run(d0, d1)}")
