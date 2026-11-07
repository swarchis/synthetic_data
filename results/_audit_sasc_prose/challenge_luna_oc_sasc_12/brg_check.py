"""Challenger script (not model code) for suite oc_sasc#12, test transmit_frame_and_respect_cts.

Independent of the auditor's model_replay.py / misreadings.py. Three checks:
 1. A history-array transcription of the prose "Baud generator" section
    (experiments/spec_style/oc_sasc_prose.md lines 58-76), compared cycle by cycle with the verified
    Model (scripts/spec_checks/test_oc_sasc_spec.py) on bit-tick positions, over a grid of div0/div1,
    using the suite's reset sequence (div0 = div1 = 0 during an 8-cycle reset, then the setting).
 2. Steady-state bit-tick spacing per setting, next to the common "4*(div0+1)*(div1+1)" formula.
 3. Every combination of plausible misreadings of the prose at div0 = div1 = 1, to see which give 16.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/challenge_luna_oc_sasc_12/brg_check.py
"""
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402


def prose(settings, lag1=True, lag2=True, clear_first=True, clr1_now=False, rise_every_high=False,
          clr2_now=False, count1_now=False):
    """settings: list of (rst, div0, div1) per cycle. Returns the list of cycles with a bit tick.

    Prose as written = all defaults. Misreading switches:
      lag1=False        stage 1 flag high in the SAME cycle the counter equals div0
      lag2=False        stage 2 flag high in the SAME cycle the second counter equals div1
      clear_first=False stage 2 counter counts up when stage 1 flag is high even if its own flag is high
      clr1_now=True     stage 1 counter cleared on the edge ending a cycle in which it equals div0
                        (reading 'in that cycle' as the cycle after the edge); the flag itself stays lagged
      rise_every_high   every stage 2 flag-high cycle counts as a rise (not only the first of a run)
      clr2_now=True     stage 2 counter cleared on the edge ending a cycle in which it equals div1
                        (same misreading of 'its own flag is high' as clr1_now); flag stays lagged
      count1_now=True   stage 2 counts on the edge ending a cycle in which the stage 1 counter equals div0
                        (reading 'stage 1 done flag is high in that cycle' as the flag after the edge)
    """
    n = len(settings)
    C1 = [0] * (n + 1); F1 = [0] * (n + 1); C2 = [0] * (n + 1); F2 = [0] * (n + 1); RC = [0] * (n + 1)
    f2_before = 0          # F2[-1]
    rc_m1, rc_m2 = 1, 0    # RC[-1], RC[-2]: matches the Model's power-up sio_ce_r = 0 (counter "was not 0")
    ticks = []
    for t in range(n):
        rst, d0, d1 = settings[t]
        # flags in cycle t ("high in exactly those cycles that follow a cycle in which the counter equaled divN")
        if t > 0:
            pd0, pd1 = settings[t - 1][1], settings[t - 1][2]
            F1[t] = int(C1[t - 1] == pd0) if lag1 else int(C1[t] == d0)
            F2[t] = int(C2[t - 1] == pd1) if lag2 else int(C2[t] == d1)
        else:
            F1[t] = 0 if lag1 else int(C1[0] == d0)
            F2[t] = 0 if lag2 else int(C2[0] == d1)
        prev_f2 = F2[t - 1] if t > 0 else f2_before
        rise = F2[t] if rise_every_high else int(F2[t] and not prev_f2)   # "high but was low in the previous cycle"
        rc1 = RC[t - 1] if t >= 1 else rc_m1
        rc2 = RC[t - 2] if t >= 2 else (rc_m1 if t == 1 else rc_m2)
        if rc1 == 0 and rc2 != 0:                                       # "read 0 in the previous cycle and did not
            ticks.append(t)                                             #  read 0 in the cycle before that one"
        # edge at the end of cycle t, using cycle t's values
        if not rst:
            C1[t + 1] = C2[t + 1] = RC[t + 1] = 0                       # "cleared by reset"
        else:
            clr1 = int(C1[t] == d0) if clr1_now else F1[t]
            C1[t + 1] = 0 if clr1 else (C1[t] + 1) & 255                # "cleared if the flag is high in that cycle"
            clr2 = int(C2[t] == d1) if clr2_now else F2[t]
            inc2 = int(C1[t] == d0) if count1_now else F1[t]
            if clear_first:
                C2[t + 1] = 0 if clr2 else ((C2[t] + 1) & 255 if inc2 else C2[t])
            else:
                C2[t + 1] = (C2[t] + 1) & 255 if inc2 else (0 if clr2 else C2[t])
            RC[t + 1] = (RC[t] + 1) & 3 if rise else RC[t]              # "steps on the edge that ends each rise"
    return ticks


def model(settings):
    m = Model(); m.areset()
    ticks = []
    for t, (rst, d0, d1) in enumerate(settings):
        if m.sio_ce:
            ticks.append(t)
        m.edge(rst, dict(div0=d0, div1=d1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0))
    return ticks


def suite_settings(d0, d1, ncyc=4000):
    return [(0, 0, 0)] * 8 + [(1, d0, d1)] * ncyc


def spacing(ticks):
    return sorted({b - a for a, b in zip(ticks[4:], ticks[5:])})


if __name__ == "__main__":
    print("1+2. prose transcription vs verified Model, bit ticks after the suite's reset sequence")
    print("     (div0, div1): identical tick cycles? | prose spacing | Model spacing | 4*(div0+1)*(div1+1)")
    all_same = True
    for d0, d1 in itertools.product([0, 1, 2, 3, 4, 5, 9], [0, 1, 2, 3, 4]):
        s = suite_settings(d0, d1)
        p, m = prose(s), model(s)
        same = p == m
        all_same &= same
        print(f"     ({d0}, {d1}): {str(same):5} | {spacing(p)} | {spacing(m)} | {4 * (d0 + 1) * (d1 + 1)}")
    print(f"     all identical: {all_same}")

    print("\n3. bit-tick spacing at div0 = div1 = 1 under each combination of misreadings")
    names = ["lag1", "lag2", "clear_first", "clr1_now", "rise_every_high", "clr2_now", "count1_now"]
    prose_default = dict(lag1=True, lag2=True, clear_first=True, clr1_now=False, rise_every_high=False,
                         clr2_now=False, count1_now=False)
    rows = []
    for combo in itertools.product(*[[prose_default[k], not prose_default[k]] for k in names]):
        kw = dict(zip(names, combo))
        sp = spacing(prose(suite_settings(1, 1), **kw))
        dev = [k for k in names if kw[k] != prose_default[k]]
        rows.append((len(dev), dev, sp))
    sixteen = [r for r in rows if r[2] == [16]]
    stage1 = {"lag1", "clr1_now"}
    print(f"     {len(rows)} combinations; {len(sixteen)} give 16; all of those include a stage-1 timing "
          f"misreading (lag1 or clr1_now): {all(stage1 & set(r[1]) for r in sixteen)}")
    print(f"     spacings seen with stage-1 timing read as written: "
          f"{sorted({r[2][0] for r in rows if not stage1 & set(r[1]) and r[2]})}")
    for ndev, dev, sp in sorted(rows, key=lambda r: (r[0], str(r[1]))):
        if ndev <= 2 or sp == [16]:
            mark = "   <-- 16" if sp == [16] else ""
            print(f"     {ndev} deviation(s) {', '.join(dev) or '(prose as written)':45} spacing {sp}{mark}")
