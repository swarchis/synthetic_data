# Bit-tick spacing under the prose reading (RTL) and under candidate misreadings, div0=div1=2.
import sys
def run(div0, div1, gate_clear_by_s1=False, s1_clear_same_cycle=False):
    s = dict(ps=0, ps_clr=0, br_cnt=0, br_clr=0, x4_r=0, cnt=0, sio_ce_r=0, sio_ce=0)
    ces = []
    for t in range(3000):
        n = {}
        if s1_clear_same_cycle:   # misreading: counter cleared on the edge where it equals div0 (period div0+1)
            n["ps"] = 0 if s["ps"] == div0 else (s["ps"] + 1) & 255
            s1 = int(s["ps"] == div0)
        else:                     # prose: flag high in the cycle AFTER counter==div0, clear on that edge
            n["ps"] = 0 if s["ps_clr"] else (s["ps"] + 1) & 255
            s1 = s["ps_clr"]
        n["ps_clr"] = int(s["ps"] == div0)
        if gate_clear_by_s1:      # misreading: stage-2 clear only takes effect on a stage-1 pulse
            n["br_cnt"] = (0 if s["br_clr"] else (s["br_cnt"] + 1) & 255) if s1 else s["br_cnt"]
        else:                     # prose: "On each edge the second counter is cleared if its own flag is high"
            n["br_cnt"] = 0 if s["br_clr"] else (s["br_cnt"] + 1) & 255 if s1 else s["br_cnt"]
        n["br_clr"] = int(s["br_cnt"] == div1)
        rise = int(s["br_clr"] and not s["x4_r"])
        n["x4_r"] = s["br_clr"]
        n["cnt"] = (s["cnt"] + 1) & 3 if rise else s["cnt"]
        n["sio_ce_r"] = int(s["cnt"] == 0)
        n["sio_ce"] = int(s["cnt"] == 0 and not s["sio_ce_r"])
        if s["sio_ce"]: ces.append(t)
        s.update(n)
    return sorted(set(b - a for a, b in zip(ces[5:], ces[6:])))
print("prose reading (= RTL)                    :", run(2, 2))
print("stage-2 clear gated by stage-1 pulse     :", run(2, 2, gate_clear_by_s1=True))
print("stage-1 period div0+1                    :", run(2, 2, s1_clear_same_cycle=True))
print("both misreadings                         :", run(2, 2, True, True))
