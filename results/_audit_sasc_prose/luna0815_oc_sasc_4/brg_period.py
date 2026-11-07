# Baud generator only, equations copied from scripts/spec_checks/test_oc_sasc_spec.py Model.edge
# (which follow the prose spec). Prints rise, oversampling-tick and bit-tick spacing.
import sys
div0, div1 = int(sys.argv[1]), int(sys.argv[2])
s = dict(ps=0, ps_clr=0, br_cnt=0, br_clr=0, x4_r=0, x4_t=0, x4=0, cnt=0, sio_ce_r=0, sio_ce=0)
rises, x4s, ces = [], [], []
for t in range(2000):
    n = {}
    n["ps"] = 0 if s["ps_clr"] else (s["ps"] + 1) & 255
    n["ps_clr"] = int(s["ps"] == div0)
    n["br_cnt"] = 0 if s["br_clr"] else (s["br_cnt"] + 1) & 255 if s["ps_clr"] else s["br_cnt"]
    n["br_clr"] = int(s["br_cnt"] == div1)
    rise = int(s["br_clr"] and not s["x4_r"])
    n["x4_r"] = s["br_clr"]
    n["x4_t"] = rise
    n["x4"] = s["x4_t"]
    n["cnt"] = (s["cnt"] + 1) & 3 if rise else s["cnt"]
    n["sio_ce_r"] = int(s["cnt"] == 0)
    n["sio_ce"] = int(s["cnt"] == 0 and not s["sio_ce_r"])
    if rise: rises.append(t)
    if s["x4"]: x4s.append(t)
    if s["sio_ce"]: ces.append(t)
    s.update(n)
d = lambda xs: sorted(set(b - a for a, b in zip(xs[10:], xs[11:])))
print(f"div0={div0} div1={div1}: rise spacing {d(rises)}, oversampling tick spacing {d(x4s)}, bit tick spacing {d(ces)}")
