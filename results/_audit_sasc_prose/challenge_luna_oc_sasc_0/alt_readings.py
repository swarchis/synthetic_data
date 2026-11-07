"""Challenger script (not model code) for suite oc_sasc#0, run testgen_openai-gpt-6-luna_20261107-0815.

Question: is there a reasonable reading of the prose "Baud generator" section under which the suite's
BIT_CYCLES = 24 at div0=2, div1=1 follows? Each candidate misreading is a toggle:

  s1_late   True  = prose: stage 1 flag is high in cycles that FOLLOW a cycle with counter == div0
            False = misreading: flag high in the same cycle as counter == div0 (ignores "follow")
  s2_late   same for the stage 2 flag and div1
  s2_gated  False = prose parse: "cleared if its own flag is high, and otherwise counts up by one when
                    the stage 1 done flag is high" (clear does not depend on stage 1)
            True  = alternative parse: the whole update only happens when the stage 1 flag is high
                    (clear is also gated by stage 1), i.e. a textbook mod-(div1+1) counter

Rises, the 2-cycle-later oversampling tick, the 2-bit rise counter and the bit-tick rule are
transcribed literally in every variant. All-literal variant is cross-checked against the verified Model.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/challenge_luna_oc_sasc_0/alt_readings.py
"""
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402


def brg(div0, div1, s1_late=True, s2_late=True, s2_gated=False, ncyc=3000, s2_gate_all=False):
    c1 = c2 = cnt = 0                 # counters, cleared by reset
    f1_reg = f2_reg = 0               # registered ("follow") versions of the flags
    f2_prev = 0
    cnt_hist = [0, 0]
    x4, bit = [], []
    rises = set()
    for t in range(ncyc):
        f1 = f1_reg if s1_late else int(c1 == div0)
        f2 = f2_reg if s2_late else int(c2 == div1)
        rise = f2 and not f2_prev
        if rise:
            rises.add(t)
        if t - 2 in rises:
            x4.append(t)
        if cnt_hist[0] == 0 and cnt_hist[1] != 0:
            bit.append(t)
        # next state (values of this cycle, applied on the edge that ends it)
        n_f1_reg = int(c1 == div0)
        n_c1 = 0 if f1 else (c1 + 1) & 255
        n_f2_reg = int(c2 == div1) if (f1 or not s2_gate_all) else f2_reg
        if s2_gated or s2_gate_all:
            n_c2 = (0 if f2 else (c2 + 1) & 255) if f1 else c2
        else:
            n_c2 = 0 if f2 else ((c2 + 1) & 255 if f1 else c2)
        n_cnt = (cnt + 1) & 3 if rise else cnt
        cnt_hist = [cnt, cnt_hist[0]]
        f2_prev = f2
        c1, f1_reg, c2, f2_reg, cnt = n_c1, n_f1_reg, n_c2, n_f2_reg, n_cnt
    return x4, bit


def model_brg(div0, div1, ncyc=3000):
    m = Model()
    i = dict(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
    x4, bit = [], []
    for _ in range(ncyc):
        if m.x4:
            x4.append(_)
        if m.sio_ce:
            bit.append(_)
        m.edge(1, i)
    return x4, bit


def gaps(ts):
    return sorted({b - a for a, b in zip(ts[10:], ts[11:])})


if __name__ == "__main__":
    # 1. literal transcription == verified Model over a divider sweep (exact tick times after a
    #    100-cycle warm-up; the Model's unreset sio_ce_r starts at 0, which adds one tick at t=1)
    bad, nticks = [], 0
    win = lambda ts: [t for t in ts if 100 <= t < 2900]
    for d0 in range(0, 8):
        for d1 in range(1, 8):
            lx, lb = brg(d0, d1)
            mx, mb = model_brg(d0, d1)
            nticks += len(win(lx)) + len(win(lb))
            if win(lx) != win(mx) or win(lb) != win(mb):
                bad.append((d0, d1, win(lx)[:3], win(mx)[:3], win(lb)[:3], win(mb)[:3]))
    print(f"literal transcription vs verified Model, div0 0..7 x div1 1..7 ({nticks} ticks): "
          f"{'IDENTICAL tick times' if not bad else 'MISMATCH ' + str(bad[:4])}")
    for d0, d1 in [(2, 1), (1, 1), (0, 2)]:
        mx, mb = model_brg(d0, d1)
        print(f"   verified Model at div0={d0} div1={d1}: x4 spacing {gaps(mx)}, bit spacing {gaps(mb)}")

    # 2. every combination of the three candidate misreadings at the suite's div0=2, div1=1
    print("\ndiv0=2 div1=1 (suite setting); suite assumed BIT_CYCLES = 24")
    print(f"{'s1_late':>8} {'s2_late':>8} {'s2_gated':>9} | x4 spacing | bit spacing | note")
    for s1, s2, g in itertools.product([True, False], [True, False], [False, True]):
        x4, bit = brg(2, 1, s1, s2, g)
        note = []
        if s1 and s2 and not g:
            note.append("LITERAL PROSE")
        if not s1:
            note.append("ignores 'follow' for stage 1")
        if not s2:
            note.append("ignores 'follow' for stage 2")
        if g:
            note.append("gates stage-2 clear by stage 1")
        mark = "  <== 24" if gaps(bit) == [24] else ""
        print(f"{s1!s:>8} {s2!s:>8} {g!s:>9} | {str(gaps(x4)):>10} | {str(gaps(bit)):>11} | "
              f"{'; '.join(note)}{mark}")

    # 2b. "gate=all": the whole second stage (counter AND its flag register) only updates in cycles
    #     with the stage 1 done flag, i.e. stage 2 is clocked by stage-1 pulses
    for s1, s2 in itertools.product([True, False], [True, False]):
        x4, bit = brg(2, 1, s1, s2, True, s2_gate_all=True)
        mark = "  <== 24" if gaps(bit) == [24] else ""
        print(f"{s1!s:>8} {s2!s:>8} {'ALL':>9} | {str(gaps(x4)):>10} | {str(gaps(bit)):>11} | "
              f"stage 2 clocked by stage-1 pulses{'' if s1 else '; ignores follow for stage 1'}{mark}")
    print("   cross-check vs another challenger's grid at div0=2 div1=2 (expects literal 32, gate=clear 48, gate=all 64):",
          gaps(brg(2, 2)[1]), gaps(brg(2, 2, s2_gated=True)[1]), gaps(brg(2, 2, s2_gate_all=True)[1]))

    # 3. what the literal prose gives at a few settings, against the two closed forms
    print("\nliteral prose bit period vs closed forms 4*(div0+2)*div1 and 4*(div0+1)*(div1+1):")
    for d0, d1 in [(2, 1), (1, 1), (2, 2), (4, 3), (0, 2), (3, 1)]:
        _, b = brg(d0, d1)
        print(f"  div0={d0} div1={d1}: prose {gaps(b)}  4(d0+2)d1={4 * (d0 + 2) * d1}  "
              f"4(d0+1)(d1+1)={4 * (d0 + 1) * (d1 + 1)}")
