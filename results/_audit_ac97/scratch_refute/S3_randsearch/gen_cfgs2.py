"""Round-2 stress variants for mutant S3 (fresh salts, harsher bit-clock/reset mixes)."""
import copy
import json
from pathlib import Path

ROOT = Path("/Users/swarchisk./Downloads/rtl-env")
HERE = ROOT / "scratch_refute/S3_randsearch"
base = json.loads((ROOT / "designs/oc_ac97/diff.json").read_text())


def mk(name, **over):
    c = copy.deepcopy(base)
    for k, v in over.items():
        if k == "reset":
            c["reset"].update(v)
        elif k == "bit_clk":
            c["rules"]["bit_clk_pad_i"] = v
        else:
            c[k] = v
    d = HERE / "cfgs" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "diff.json").write_text(json.dumps(c, indent=1))
    return name


names = []
for s in ["b", "c"]:
    names.append(mk(f"reset_storm_short_stops_{s}", salt=f"rss{s}", runs=8, cycles=18000,
                    reset={"random_rate": 0.005},
                    bit_clk={"kind": "clock", "half": [1, 3], "p_retime": 0.003, "p_stop": 0.004, "stop": [1, 60]}))
for n in [430, 470]:
    names.append(mk(f"long_reset_stops_{n}", salt=f"lrs{n}", runs=4, cycles=12000,
                    reset={"cycles": n, "random_rate": 0.001},
                    bit_clk={"kind": "clock", "half": [1, 2], "p_retime": 0.01, "p_stop": 0.003, "stop": [5, 50]}))
names.append(mk("phases_idle_alt", salt="pia", runs=4, cycles=32000,
                reset={"random_rate": 0.002},
                phases=[{"cycles": 600, "inputs": {"bit_clk_pad_i": {"kind": "const", "value": 0}}},
                        {"cycles": 2600, "inputs": {}}]))
names.append(mk("slow_mix", salt="smx", runs=3, cycles=60000,
                reset={"random_rate": 0.001},
                bit_clk={"kind": "clock", "half": [1, 80], "p_retime": 0.003, "p_stop": 0.0005, "stop": [1, 1500]}))
print(json.dumps(names))
