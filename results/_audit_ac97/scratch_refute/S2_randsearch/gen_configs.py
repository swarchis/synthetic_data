"""Write diff.json variants for the S2 search (golden vs mutant S2: INTS[25] i4 overrun)."""
import json, copy
from pathlib import Path

HERE = Path(__file__).parent
hidden = json.loads((HERE / "../../designs/oc_ac97/diff.json").read_text())
NAMES = {"CYC": "wb_cyc_i", "STB": "wb_stb_i", "WE": "wb_we_i", "ADR": "wb_addr_i", "DAT": "wb_data_i"}

def base(bitclk, sdata, resets, icc, intm, addrs, weights, p_write=0.0, p_idle=0.0, cycles=30000, runs=2, extra=None):
    wb = {"names": NAMES, "ack": "wb_ack_o", "max_hold": 8, "data_width": 32, "p_listed_data": 1.0,
          "addresses": addrs, "weights": weights, "p_idle": p_idle, "p_write": p_write,
          "init_writes": [[12, icc], [20, intm]]}
    if extra:
        wb.update(extra)
    return {"top": "ac97_top", "clock": {"name": "clk_i"},
            "reset": {"name": "rst_i", "active": 0, "cycles": 4, "random_rate": resets},
            "rules": {"bit_clk_pad_i": bitclk, "sdata_pad_i": sdata,
                      "dma_ack_i": {"kind": "random", "p1": 0.05}, "wb_sel_i": {"kind": "random"}},
            "wishbone": wb, "cycles": cycles, "runs": runs, "timeout": 600}

FAST = {"kind": "clock", "half": [1, 1], "p_retime": 0, "p_stop": 0, "stop": [40, 700]}
MIX = {"kind": "clock", "half": [1, 3], "p_retime": 0.0003, "p_stop": 0.0001, "stop": [40, 700]}
SLOW = {"kind": "clock", "half": [3, 3], "p_retime": 0, "p_stop": 0, "stop": [40, 700]}
WILD = {"kind": "clock", "half": [1, 3], "p_retime": 0.01, "p_stop": 0.0008, "stop": [40, 200]}
ONE = {"kind": "const", "value": 1}
RND = {"kind": "random", "p1": 0.6}

cfgs = {}
# t2: exact copy of the hidden checker settings (baseline)
cfgs["t2_hidden_copy"] = copy.deepcopy(hidden)
# t3: hidden settings, but traffic phases weighted toward i4 pops (60) and INTS reads (24)
h = copy.deepcopy(hidden)
idx60, idx24 = h["wishbone"]["addresses"].index(60), h["wishbone"]["addresses"].index(24)
for ph in h["wishbone"]["phases"]:
    ph["weights"][idx60] = 40
    ph["weights"][idx24] = max(ph["weights"][idx24], 2)
h["wishbone"]["p_write"] = 0.3
h["cycles"], h["runs"] = 40000, 2
cfgs["t3_hidden_heavy_i4pops"] = h
# t4: slow bit clock, 18-bit mode (i4 cfg 0x05 like hidden), INTM=0: observe only via INTS reads (wb_data_o)
cfgs["t4_slow_18b_intsread"] = base(SLOW, ONE, 0, 0x0500, 0, [60, 24], [12, 1], cycles=40000)
# t5: frequent resets + bit clock stops/retimes, random sdata, INTM all ones (like hidden)
cfgs["t5_resets_stops"] = base(WILD, RND, 0.0005, 0x0500, 0x1FFFFFFF, [60, 24, 12], [12, 2, 1], p_write=0.1,
                               p_idle=0.2, cycles=40000, extra={"data_by_addr": {"12": [0x0500, 0x0100, 0x0900, 0x0700]}})
# t6: SRS=1 on i4 (needs slot-valid tag, sdata=1 gives it), 20-bit mode, INTM = bit 25
cfgs["t6_srs_20b"] = base(MIX, ONE, 0, 0x0B00, 1 << 25, [60, 24], [20, 1], cycles=30000)
# t7: all three input channels enabled (i3 16b, i4 18b, i6 20b), pops on all three, INTS polled
cfgs["t7_all_inputs"] = base(MIX, ONE, 0.0002, 0x090501, 1 << 25, [56, 60, 64, 24], [5, 10, 5, 1],
                             p_idle=0.1, cycles=30000)

for name, c in cfgs.items():
    d = HERE / name
    d.mkdir(exist_ok=True)
    (d / "diff.json").write_text(json.dumps(c, indent=1))
    print(name)
