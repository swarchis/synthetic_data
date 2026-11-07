"""Challenger's own model of the "Baud generator" section of experiments/spec_style/oc_sasc_prose.md,
written from the prose only (not the RTL, not the auditor's probe), under the literal reading and under
every alternative reading the challenger could find. Question: does ANY reading give the suite's
expectation, i.e. bit ticks frequent enough at div0 = 0, div1 = 0 that a looped-back frame
(start + 8 data + stop = 10 bit ticks, plus receiver latency) lands within the suite's 600-cycle wait?

Stimulus = the suite's start(): rst low for the cycles ending at edges 1..8, constant div0/div1,
then N cycles with rst high. Power-up state of every register is random (200 seeds).

    python3 -I results/_audit_sasc_prose/challenge_luna_oc_sasc_8/prose_readings_brg.py

Readings:
  R0 literal   - every sentence as written.
  R1 flags_rst - (misreading) the two "done" flags are also held low by reset.
                 The prose says only the counters are cleared by reset; "Anything not described as
                 reset keeps working normally during reset".
  R2 when_both - "cleared if its own flag is high, and otherwise counts up by one when the stage 1 done
                 flag is high" read with the "when stage 1 done" condition governing the clear too.
  R3 became    - "a cycle in which the counter equaled divN" read as "a cycle in which it BECAME equal"
                 (transition), for both stages. Not what "equaled" says.
  R4 same_cyc  - flag high in the SAME cycle the counter equals divN (ignores "follow"); the counter is
                 cleared on the edge ending that cycle.
  R5 rise_lvl  - (contradicts the definition of *rise*) every cycle with stage 2 done high counts as a rise.
"""
import random

READINGS = ["R0 literal", "R1 flags_rst", "R2 when_both", "R3 became", "R4 same_cyc", "R5 rise_lvl"]


def run(reading, div0, div1, n_after, seed):
    rng = random.Random(seed)
    r = reading.split()[0]
    cnt1, cnt2, rc = rng.randrange(256), rng.randrange(256), rng.randrange(4)
    # history needed by the "previous cycle" rules (random power-up)
    c1_hist = [rng.randrange(256), rng.randrange(256)]   # cnt1 in cycles t-2, t-1
    c2_hist = [rng.randrange(256), rng.randrange(256)]   # cnt2 in cycles t-2, t-1
    f2_prev = rng.randrange(2)
    rise_hist = [rng.randrange(2), rng.randrange(2)]     # rise in cycles t-2, t-1
    rc_hist = [rng.randrange(4), rng.randrange(4)]       # rise counter in cycles t-2, t-1
    out = {"os": 0, "bit": 0, "bit_cycles": []}
    for t in range(8 + n_after):
        rst_low = t < 8
        # ---- combinational view of cycle t ----
        if r == "R3":
            f1 = int(c1_hist[1] == div0 and c1_hist[0] != div0)
            f2 = int(c2_hist[1] == div1 and c2_hist[0] != div1)
        elif r == "R4":
            f1 = int(cnt1 == div0)
            f2 = int(cnt2 == div1)
        else:
            f1 = int(c1_hist[1] == div0)
            f2 = int(c2_hist[1] == div1)
        if r == "R1" and rst_low:
            f1 = f2 = 0
        rise = int(f2) if r == "R5" else int(f2 and not f2_prev)
        os_tick = rise_hist[0]                       # "a one-cycle pulse two cycles after the rise"
        bit_tick = int(rc_hist[1] == 0 and rc_hist[0] != 0)
        if not rst_low:
            out["os"] += os_tick
            out["bit"] += bit_tick
            if bit_tick:
                out["bit_cycles"].append(t - 8)
        # ---- edge at the end of cycle t ----
        c1_hist = [c1_hist[1], cnt1]
        c2_hist = [c2_hist[1], cnt2]
        f2_prev = f2
        rise_hist = [rise_hist[1], rise]
        rc_hist = [rc_hist[1], rc]
        if rst_low:
            cnt1, cnt2, rc = 0, 0, 0                 # "cleared by reset": on rising edges while rst is low
        else:
            n1 = 0 if f1 else (cnt1 + 1) & 255
            if r == "R2":
                n2 = (0 if f2 else (cnt2 + 1) & 255) if f1 else cnt2
            else:
                n2 = 0 if f2 else ((cnt2 + 1) & 255 if f1 else cnt2)
            rc = (rc + 1) & 3 if rise else rc
            cnt1, cnt2 = n1, n2
    return out


def summary(reading, div0, div1, n_after, seeds=200):
    res = [run(reading, div0, div1, n_after, s) for s in range(seeds)]
    os_set = sorted({x["os"] for x in res})
    bit_set = sorted({x["bit"] for x in res})
    gaps = sorted({b - a for x in res for a, b in zip(x["bit_cycles"], x["bit_cycles"][1:])})
    first = sorted({x["bit_cycles"][0] for x in res if x["bit_cycles"]})
    return os_set, bit_set, gaps, first


if __name__ == "__main__":
    for div0, div1 in [(0, 0), (0, 1)]:
        print(f"div0={div0} div1={div1}, 600 cycles after reset release, 200 random power-up states")
        for rd in READINGS:
            os_set, bit_set, gaps, first = summary(rd, div0, div1, 600)
            print(f"  {rd:13} oversampling ticks {os_set}  bit ticks {bit_set}  "
                  f"bit-tick spacing {gaps[:6]}  first bit tick at {first[:3]}")
    # the only readings that tick at all with div1 = 0: how long until 11 bit ticks (one frame + 1)?
    print("readings that tick at div0=div1=0: cycles after release until the 11th bit tick (40000-cycle run)")
    for rd in READINGS:
        res = [run(rd, 0, 0, 40000, s) for s in range(20)]
        t11 = sorted({x["bit_cycles"][10] if len(x["bit_cycles"]) > 10 else None for x in res},
                     key=lambda v: (v is None, v))
        print(f"  {rd:13} {t11[:4]}")
