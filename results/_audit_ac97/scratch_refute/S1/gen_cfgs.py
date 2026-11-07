"""Generate stress diff.json variants for mutant S1 (ac97_rst cnt counts down).

All variants are legal: unselected addresses (bits[31:29] != 0) are removed so every
transfer gets an ACK (max_hold is large, so the master always waits for ACK), the
bit clock uses the "clock" kind (changes only on clk_i falling edges, >= 1 period per
level), and OCC0/OCC1/ICC (and their aliases) only get the hidden checker's listed
data (no MODE = 3). Sequences only write CSR (word 0), CRAC (word 4), INTM (word 5)
or read registers.
"""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "cfgs"
hidden = json.loads((ROOT / "designs/oc_ac97/diff.json").read_text())

UNSELECTED = {536870912, 3758096408}


def legalize(c):
    wb = c["wishbone"]
    keep = [i for i, a in enumerate(wb["addresses"]) if a not in UNSELECTED]
    wb["addresses"] = [wb["addresses"][i] for i in keep]
    wb["weights"] = [wb["weights"][i] for i in keep]
    for ph in wb.get("phases", []):
        ph["weights"] = [ph["weights"][i] for i in keep]
    wb["max_hold"] = 64
    wb["p_listed_data"] = 1.0
    return c


def base():
    return legalize(copy.deepcopy(hidden))


def addr_weights(c, w):
    """w: {addr: weight}; unlisted addresses get weight 0 (at least one must be > 0)."""
    wb = c["wishbone"]
    wb["weights"] = [w.get(a, 0) for a in wb["addresses"]]
    wb.pop("phases", None)


def cold_seq(n, data=1):
    return {"weight": 1, "steps": [[0, data], ["idle", n]]}


variants = {}

# 0. hidden config (legalized), many seeds
c = base()
c.update(runs=6, cycles=70000, salt="S1v0")
variants["v0_hidden_legal"] = c

# 1. cold-reset spacing sweep: CSR bit0 writes separated by every idle gap 1..260
c = base()
seqs = [cold_seq(n) for n in range(1, 261)]
seqs += [{"weight": 3, "steps": [[0, 1], ["idle", n], [0, 1], ["idle", m]]}
         for n, m in [(1, 50), (2, 100), (45, 150), (49, 49), (50, 50), (98, 1), (148, 30), (195, 5), (199, 60)]]
c["wishbone"].update(sequences=seqs, p_sequence=0.6)
c["wishbone"]["data_by_addr"]["0"] = [1, 1, 0, 2, 3]
c["reset"]["random_rate"] = 0.0005
c.update(runs=3, cycles=250000, salt="S1v1")
variants["v1_cold_sweep"] = c

# 2. rst_i storm: frequent async resets interrupt the 200-cycle delay at every phase
c = base()
c["reset"]["random_rate"] = 0.006
c["wishbone"]["data_by_addr"]["0"] = [1, 0, 2, 3, 0]
c.update(runs=3, cycles=250000, salt="S1v2")
variants["v2_reset_storm"] = c

# 3. resets + cold resets + CRAC reads/writes interleaved
c = base()
c["reset"]["random_rate"] = 0.002
crac = [0x80000000 | (r << 16) for r in (0x00, 0x02, 0x26, 0x7C, 0x7E)] + [(0x02 << 16) | 0x1234, (0x18 << 16) | 0x0808]
c["wishbone"]["data_by_addr"]["16"] = crac
c["wishbone"]["data_by_addr"]["19"] = crac
seqs = [cold_seq(n) for n in (3, 30, 49, 50, 51, 99, 100, 101, 149, 150, 151, 199, 200, 201, 230)]
seqs += [{"weight": 4, "steps": [[16, d], ["idle", n], ["read", 16], [0, 1], ["idle", m], ["read", 24]]}
         for d in crac for n, m in ((5, 40), (120, 200), (300, 10))]
seqs += [{"weight": 2, "steps": [[0, 1], ["read", 0], ["idle", 197], ["read", 0], [0, 3]]}]
c["wishbone"].update(sequences=seqs, p_sequence=0.4)
c.update(runs=3, cycles=250000, salt="S1v3")
variants["v3_reset_cold_crac"] = c

# 4. wild bit clock (fast/slow/long stops) + cold resets + resume requests
c = base()
c["rules"]["bit_clk_pad_i"] = {"kind": "clock", "half": [1, 12], "p_retime": 0.01,
                               "p_stop": 0.003, "stop": [30, 3000]}
seqs = [cold_seq(n, d) for n in (10, 49, 50, 120, 199, 200, 201, 400) for d in (1, 2, 3)]
c["wishbone"].update(sequences=seqs, p_sequence=0.3)
c["wishbone"]["data_by_addr"]["0"] = [1, 2, 3, 0]
c["reset"]["random_rate"] = 0.0007
c.update(runs=3, cycles=250000, salt="S1v4")
variants["v4_bitclk_wild"] = c

# 5. long quiet stretches: codec reset stays high a long time, rare cold resets / resets
c = base()
c["wishbone"]["p_idle"] = 0.97
c["wishbone"]["data_by_addr"]["0"] = [1, 0, 2]
c["reset"]["random_rate"] = 0.00005
c.update(runs=2, cycles=400000, salt="S1v5")
variants["v5_long_quiet"] = c

# 6. back-to-back writes, CSR heavy: rst_force pulses every 2-3 cycles at times
c = base()
c["wishbone"]["p_idle"] = 0.0
c["wishbone"]["p_write"] = 0.9
w = {a: 1 for a in c["wishbone"]["addresses"]}
w[0] = 30
addr_weights(c, w)
c["wishbone"]["data_by_addr"]["0"] = [1, 1, 1, 0, 2, 3]
c["wishbone"]["phases"] = [
    {"transfers": 400, "weights": [w[a] for a in c["wishbone"]["addresses"]]},
    {"transfers": 300, "weights": [5 if a in (4, 8, 12, 20, 24, 32) else 0 for a in c["wishbone"]["addresses"]]},
]
c["reset"]["random_rate"] = 0.001
c.update(runs=3, cycles=250000, salt="S1v6")
variants["v6_back_to_back"] = c

# 7. input-override phases: bit clock stopped / sdata stuck / dma storms, plus cold resets and resets
c = base()
c["phases"] = [
    {"cycles": 3000, "inputs": {}},
    {"cycles": 800, "inputs": {"bit_clk_pad_i": {"kind": "const", "value": 0}}},
    {"cycles": 2000, "inputs": {"bit_clk_pad_i": {"half": [1, 1], "p_stop": 0.0}, "sdata_pad_i": {"p1": 1.0}}},
    {"cycles": 700, "inputs": {"bit_clk_pad_i": {"kind": "const", "value": 1}, "dma_ack_i": {"p1": 0.5}}},
    {"cycles": 2500, "inputs": {"bit_clk_pad_i": {"half": [4, 9], "p_retime": 0.02}, "sdata_pad_i": {"p1": 0.0}}},
]
seqs = [cold_seq(n, d) for n in range(5, 260, 7) for d in (1, 3)]
c["wishbone"].update(sequences=seqs, p_sequence=0.25)
c["reset"]["random_rate"] = 0.0015
c.update(runs=3, cycles=250000, salt="S1v7")
variants["v7_input_phases"] = c

# 8. reset with exact reset/cold-reset alignment: short resets every ~50-300 cycles, cold resets at every gap
c = base()
c["reset"]["random_rate"] = 0.012
seqs = [cold_seq(n) for n in range(1, 120)]
c["wishbone"].update(sequences=seqs, p_sequence=0.5)
c.update(runs=3, cycles=250000, salt="S1v8")
variants["v8_reset_and_cold_dense"] = c

if __name__ == "__main__":
    for name, cfg in variants.items():
        d = OUT / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "diff.json").write_text(json.dumps(cfg, indent=1))
        print(name, cfg["runs"], "x", cfg["cycles"], "cycles")
