"""Challenger's transcription of the prose spec's "Baud generator" section (experiments/spec_style/oc_sasc_prose.md,
lines 58-76) under every reading I could construct, to see which readings give the suite's bit period
4*(div0+2)*div1 (36 / 180 / 80 for (1,3) / (7,5) / (3,4)) and which give golden's (48 / 180 / 80).
Pure Python, no repo imports:  python3 -I brg_readings.py

Stage 1 is read literally in all readings except S1cmp (it is not in question: its period is div0+2).
Stage 2 readings:
  literal     "cleared if its own flag is high, and otherwise counts up by one when the stage 1 done flag is high
              in that cycle", with the global rule that edge rules use pre-edge values.
  gatedclr    the whole clause gated by the stage 1 flag: on an edge whose cycle has the stage 1 flag, clear if
              the stage 2 flag is high, else count; no change otherwise. (strained parse)
  cntprio     counting on a stage 1 pulse beats the clear (ignores "otherwise").
  flag1       stage 2 flag high only in the FIRST cycle after the counter equaled div1 (ignores "exactly those
              cycles that follow a cycle in which the second counter equaled div1").
  clrcmp      cleared on the edge whose cycle has counter == div1, i.e. uses the flag's NEW value (ignores
              "Every rule below about what happens on a clock edge uses the values in the cycle that the edge ends").
  S1cmp+clrcmp  the clrcmp reading applied to both stages.
"""


def bit_period(div0, div1, reading, ncyc=8000):
    ps = br = cnt = 0
    f1 = f2 = 0
    f2_prev = 0
    br_prev = 0
    hist = [0, 0]                      # rise counter one and two cycles earlier
    bits = []
    for t in range(ncyc):
        rise = f2 and not f2_prev
        if hist[0] == 0 and hist[1] != 0:
            bits.append(t)
        # edge at the end of cycle t: right-hand sides use cycle-t values
        if reading == "S1cmp+clrcmp":
            n_ps = 0 if ps == div0 else (ps + 1) & 255
        else:
            n_ps = 0 if f1 else (ps + 1) & 255
        n_f1 = int(ps == div0)
        if reading == "flag1":
            n_f2 = int(br == div1 and br_prev != div1)
        else:
            n_f2 = int(br == div1)
        if reading in ("literal", "flag1"):
            n_br = 0 if f2 else ((br + 1) & 255 if f1 else br)
        elif reading == "gatedclr":
            n_br = (0 if f2 else (br + 1) & 255) if f1 else br
        elif reading == "cntprio":
            n_br = (br + 1) & 255 if f1 else (0 if f2 else br)
        elif reading in ("clrcmp", "S1cmp+clrcmp"):
            n_br = 0 if br == div1 else ((br + 1) & 255 if f1 else br)
        n_cnt = (cnt + 1) & 3 if rise else cnt
        hist = [cnt, hist[0]]
        f2_prev, br_prev = f2, br
        ps, f1, br, f2, cnt = n_ps, n_f1, n_br, n_f2, n_cnt
    gaps = sorted({b - a for a, b in zip(bits[5:], bits[6:])})
    return "/".join(map(str, gaps))


SETTINGS = [(1, 3), (7, 5), (3, 4), (0, 3), (2, 3), (1, 1)]
READINGS = ["literal", "gatedclr", "cntprio", "flag1", "clrcmp", "S1cmp+clrcmp"]
print("%-14s" % "reading" + "".join("%9s" % ("%d,%d" % s) for s in SETTINGS))
for r in READINGS:
    print("%-14s" % r + "".join("%9s" % bit_period(d0, d1, r) for d0, d1 in SETTINGS))
print("%-14s" % "suite formula" + "".join("%9d" % (4 * (d0 + 2) * d1) for d0, d1 in SETTINGS))
