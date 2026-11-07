"""Challenger's own transcription of the prose spec's "Baud generator" section (oc_sasc_prose.md, lines
60-76), plus every alternative reading the challenger could construct that might yield the suite's
bit period 4*(div0+2)*div1. Prints the steady-state bit-tick spacing per reading and setting.
Pure Python, no imports from the repo; run with:  python3 -I prose_readings.py

Readings (stage 2 unless stated):
  literal          the text as written, with the global rule "every rule ... uses the values in the
                   cycle that the edge ends (the values before the edge), even when the same edge
                   also updates them".
  clear_on_cmp     "cleared if its own flag is high" read as "cleared on the edge where the flag
                   becomes high" (counter == div1 in that cycle). Applied to stage 2 only.
  clear_on_cmp_both  the same reading applied to stage 1 too (the stage-1 sentence has the same form).
  count_priority   counting on a stage-1 pulse beats the clear (ignores "otherwise").
  flag_one_cycle   stage-2 flag high only in the first cycle after the counter reaches div1.
"""


def run(div0, div1, reading, ncyc=6000):
    c1 = c2 = cnt = 0            # counters right after reset
    f1 = f2 = 0                  # done flags (registered)
    f2_prev = 0
    c2_prev = 0                  # second counter in the previous cycle (for flag_one_cycle)
    cnt_hist = [0, 0]            # 2-bit rise counter one / two cycles earlier
    bit = []
    for t in range(ncyc):
        rise = f2 and not f2_prev
        if cnt_hist[0] == 0 and cnt_hist[1] != 0:
            bit.append(t)
        # ---- edge at the end of cycle t (all right-hand sides use cycle-t values) ----
        n_f1 = int(c1 == div0)
        if reading == "clear_on_cmp_both":
            n_c1 = 0 if c1 == div0 else (c1 + 1) & 255
        else:
            n_c1 = 0 if f1 else (c1 + 1) & 255
        if reading == "flag_one_cycle":
            n_f2 = int(c2 == div1 and c2_prev != div1)
        else:
            n_f2 = int(c2 == div1)
        if reading in ("clear_on_cmp", "clear_on_cmp_both"):
            n_c2 = 0 if c2 == div1 else ((c2 + 1) & 255 if f1 else c2)
        elif reading == "count_priority":
            n_c2 = (c2 + 1) & 255 if f1 else (0 if f2 else c2)
        else:  # literal, flag_one_cycle
            n_c2 = 0 if f2 else ((c2 + 1) & 255 if f1 else c2)
        n_cnt = (cnt + 1) & 3 if rise else cnt
        cnt_hist = [cnt, cnt_hist[0]]
        f2_prev, c2_prev = f2, c2
        c1, f1, c2, f2, cnt = n_c1, n_f1, n_c2, n_f2, n_cnt
    gaps = sorted({b - a for a, b in zip(bit[10:], bit[11:])})
    return gaps


readings = ["literal", "clear_on_cmp", "clear_on_cmp_both", "count_priority", "flag_one_cycle"]
settings = [(3, 4), (1, 3), (5, 3), (2, 3), (1, 1), (1, 5), (2, 2), (4, 2)]
rtl = {(3, 4): 80, (1, 3): 48, (5, 3): 84, (2, 3): 48, (1, 1): 24, (1, 5): 72, (2, 2): 32, (4, 2): 48}
print("RTL-measured bit periods (probe_golden.py):", rtl)
print("%-18s" % "reading" + "".join("%10s" % ("%d,%d" % s) for s in settings) + "   matches RTL?")
for r in readings:
    row = [run(d0, d1, r) for d0, d1 in settings]
    ok = all(g == [rtl[s]] for g, s in zip(row, settings))
    print("%-18s" % r + "".join("%10s" % ("/".join(map(str, g))) for g in row) + "   " + ("yes" if ok else "no"))
print("%-18s" % "suite 4*(d0+2)*d1" + "".join("%10d" % (4 * (d0 + 2) * d1) for d0, d1 in settings))
