"""Generate stress diff.json variants for mutant S3 (slt10_r clear/shift swap).
Each variant goes into scratch_refute/S3_randsearch/cfgs/<name>/diff.json."""
import copy
import json
from pathlib import Path

ROOT = Path("/Users/swarchisk./Downloads/rtl-env")
HERE = ROOT / "scratch_refute/S3_randsearch"
base = json.loads((ROOT / "designs/oc_ac97/diff.json").read_text())

# Safe write data (no MODE=3) taken from the hidden config's own lists.
OCC0_SAFE = [84214017, 16843009, 84215045, 151587081, 0]
OCC1_SAFE = [2313, 257, 1285, 0]
ICC_SAFE = [591105, 65793, 328965, 592137, 0]

# Scripted sequences: codec register reads/writes, CSR cold reset / resume, FIFO bursts.
SEQS = [
    # codec register read: CRAC read command, wait ~ a frame, read CRAC back, read INTS
    {"weight": 3, "steps": [[16, 2154968700], ["idle", 40], ["read", 16], ["idle", 300], ["read", 16], ["read", 24]]},
    # codec register write then read back
    {"weight": 2, "steps": [[16, 1716430], ["read", 16], ["idle", 600], [16, 2149598419], ["idle", 5], ["read", 16]]},
    # cold reset request via CSR bit 0, then reads during the codec reset
    {"weight": 1, "steps": [[0, 1], ["read", 0], ["idle", 20], ["read", 16], ["read", 24]]},
    # resume request via CSR bit 1, back-to-back
    {"weight": 1, "steps": [[0, 2], [0, 2], ["read", 0], ["idle", 50], [0, 2]]},
    # enable all outputs then burst-fill FIFOs back to back
    {"weight": 2, "steps": [[4, 84214017], [8, 2313], [32, "R"], [36, "R"], [40, "R"], [44, "R"], [48, "R"], [52, "R"],
                            [32, "R"], [36, "R"], [40, "R"], [44, "R"], [48, "R"], [52, "R"], [32, "R"], [32, "R"], [32, "R"]]},
    # read input FIFOs back to back
    {"weight": 1, "steps": [["read", 56], ["read", 60], ["read", 64], ["read", 56], ["read", 60], ["read", 64]]},
]


def mk(name, **over):
    c = copy.deepcopy(base)
    for k, v in over.items():
        if k == "reset":
            c["reset"].update(v)
        elif k == "bit_clk":
            c["rules"]["bit_clk_pad_i"] = v
        elif k == "wb":
            c["wishbone"].update(v)
        elif k == "rules":
            c["rules"].update(v)
        else:
            c[k] = v
    d = HERE / "cfgs" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "diff.json").write_text(json.dumps(c, indent=1))
    return name


names = []
# 1. hidden config, fresh salts (different random streams than the hidden seeds)
for s in ["s3a", "s3b", "s3c", "s3d"]:
    names.append(mk(f"hidden_{s}", salt=s, runs=3, cycles=45000))

# 2. reset storm: a short reset every ~250 cycles on average, bit clock stops sometimes
names.append(mk("reset_storm", salt="rs1", runs=8, cycles=20000,
                reset={"random_rate": 0.004},
                bit_clk={"kind": "clock", "half": [1, 3], "p_retime": 0.002, "p_stop": 0.0007, "stop": [5, 700]}))
names.append(mk("reset_storm_fast", salt="rs2", runs=8, cycles=20000,
                reset={"random_rate": 0.01},
                bit_clk={"kind": "clock", "half": [1, 1], "p_retime": 0.0, "p_stop": 0.0, "stop": [40, 40]}))

# 3. long initial reset with a fixed half=1 bit clock: 197..255 non-load edges at release
#    (the window where golden still shifts power-up X out of slots 10-12 and the mutant shifts 0)
for n in [400, 430, 460, 490, 505]:
    names.append(mk(f"long_reset_{n}", salt=f"lr{n}", runs=2, cycles=25000,
                    reset={"cycles": n, "random_rate": 0.0003},
                    bit_clk={"kind": "clock", "half": [1, 1], "p_retime": 0.0, "p_stop": 0.0, "stop": [40, 40]}))

# 4. slow bit clock crossing the suspend threshold (33 clk_i cycles of no toggle)
names.append(mk("slow_suspend", salt="ss1", runs=3, cycles=60000,
                reset={"random_rate": 0.0003},
                bit_clk={"kind": "clock", "half": [8, 60], "p_retime": 0.01, "p_stop": 0.0005, "stop": [40, 2000]}))
names.append(mk("very_slow", salt="vs1", runs=2, cycles=60000,
                reset={"random_rate": 0.0002},
                bit_clk={"kind": "clock", "half": [34, 120], "p_retime": 0.005, "p_stop": 0.0, "stop": [40, 40]}))

# 5. no bit clock at all during the first reset and for long stretches (cold resets with the link idle)
names.append(mk("phases_noclk0", salt="pn0", runs=4, cycles=30000,
                reset={"random_rate": 0.001},
                phases=[{"cycles": 3000, "inputs": {"bit_clk_pad_i": {"kind": "const", "value": 0}}},
                        {"cycles": 12000, "inputs": {}}]))
names.append(mk("phases_noclk1", salt="pn1", runs=4, cycles=30000,
                reset={"random_rate": 0.001},
                phases=[{"cycles": 1500, "inputs": {"bit_clk_pad_i": {"kind": "const", "value": 1}}},
                        {"cycles": 9000, "inputs": {}}]))

# 6. stops right around the suspend-detect threshold, fast clock otherwise
names.append(mk("stop_threshold", salt="st1", runs=4, cycles=40000,
                reset={"random_rate": 0.0005},
                bit_clk={"kind": "clock", "half": [1, 2], "p_retime": 0.001, "p_stop": 0.01, "stop": [25, 45]}))

# 7. heavy Wishbone traffic with scripted codec register accesses, cold resets and resumes
names.append(mk("wb_heavy", salt="wb1", runs=4, cycles=40000,
                reset={"random_rate": 0.0008},
                wb={"p_idle": 0.05, "p_write": 0.7, "p_sequence": 0.08, "sequences": SEQS}))
names.append(mk("wb_heavy_noidle", salt="wb2", runs=4, cycles=40000,
                reset={"random_rate": 0.002},
                bit_clk={"kind": "clock", "half": [1, 4], "p_retime": 0.003, "p_stop": 0.0005, "stop": [30, 900]},
                wb={"p_idle": 0.0, "p_write": 0.5, "p_sequence": 0.15, "sequences": SEQS}))

print(json.dumps(names))
