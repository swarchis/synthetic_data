"""Tick period of the two-stage divider (div0=3, div1=2) under candidate readings of spec.md.
table   : literal table rows (br_clr registered every clock; clear has priority, not gated by ps_clr)
comb    : br_clr read as combinational (br_cnt == div1) in the same cycle
gated   : 'one cycle after' misread as one ps_clr period: br_cnt wraps to 0 on the ps_clr after reaching div1
"""
def period(reading, div0=3, div1=2, n=400):
    ps = ps_clr = br_cnt = br_clr = x4_r = 0
    rises = []
    for t in range(n):
        comb = int(br_cnt == div1)
        clr = comb if reading == "comb" else br_clr
        if clr and not x4_r:
            rises.append(t)
        n_ps_clr = int(ps == div0)
        n_ps = 0 if ps_clr else (ps + 1) % 256
        if reading == "gated":
            n_br = (0 if br_cnt == div1 else br_cnt + 1) if ps_clr else br_cnt
            n_brclr = int(br_cnt == div1 and ps_clr)       # one pulse per wrap
        else:
            n_br = 0 if clr else ((br_cnt + 1) % 256 if ps_clr else br_cnt)
            n_brclr = int(br_cnt == div1)
        x4_r = clr
        ps, ps_clr, br_cnt, br_clr = n_ps, n_ps_clr, n_br, n_brclr
    d = sorted(set(b - a for a, b in zip(rises[5:], rises[6:])))
    return d, [4 * x for x in d]
for r in ("table", "comb", "gated"):
    x4, bit = period(r)
    print(f"{r:6} sio_ce_x4 period {x4}  -> bit period {bit}")
