"""Auditor check: bit ticks after reset with div0/div1 held at 0/0 under the prose reading (done flags
not reset) and two misreadings (both done flags cleared by reset; only stage 2's flag cleared)."""
def run(reading, div0=0, div1=0, reset_edges=8, cycles=3000):
    ps = br = cnt = 0; ps_clr = br_clr = x4_r = 0; sio_ce_r = 1; rises = ticks = 0
    for k in range(reset_edges + cycles):
        r = k >= reset_edges                      # rst high before this edge
        rise = int(br_clr and not x4_r)
        if r: rises += rise; ticks += int(cnt == 0 and not sio_ce_r)
        n_ps = 0 if not r else 0 if ps_clr else (ps + 1) & 255
        n_ps_clr = int(ps == div0)
        n_br = 0 if not r else 0 if br_clr else (br + 1) & 255 if ps_clr else br
        n_br_clr = int(br == div1)
        if not r and reading in ("both_reset", "s2_reset"): n_br_clr = 0
        if not r and reading == "both_reset": n_ps_clr = 0
        n_cnt = 0 if not r else (cnt + 1) & 3 if rise else cnt
        sio_ce_r, x4_r = int(cnt == 0), br_clr
        ps, ps_clr, br, br_clr, cnt = n_ps, n_ps_clr, n_br, n_br_clr, n_cnt
    return rises, ticks
for reading in ("prose", "both_reset", "s2_reset"):
    print(f"{reading:10} div0=0 div1=0: rises={run(reading)[0]} bit ticks={run(reading)[1]}  |  "
          f"div0=5 div1=0: rises={run(reading, 5)[0]} bit ticks={run(reading, 5)[1]}")
