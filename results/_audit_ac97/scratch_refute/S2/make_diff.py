"""Write diff.json folders for the S2 (INTS[25] i4 overrun) refutation.

The Wishbone sequence starts in the last reset cycle (iteration 4) and is fully scripted
(p_sequence = 1, one sequence), so every transfer lands on a known cycle:
  4..99 idle | 100..102 write ICC=0x900 (i4 EN=1, SRS=0, MODE=2) | 103..104 write INTM=bit 25
  105..419 idle (frame 1 slot write at 407: FIFO count n 0->1)
  420..431 four pops of 0x3C (n 1->0->7->6->5, i.e. 3 pops past empty)
  idle until 1430+OFF | pop 0x3C (n 5->4) | idle 20 | read INTS | long idle
in_valid4_s rises at cycle 1430 (bit clock toggles every 2 clk_i cycles, frame = 1024 cycles).
OFF = -5 or -4 lands the last pop in the 2-cycle gap after fe_r's last sample.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent


def cfg(off):
    n3 = 1430 + off - 432
    steps = [["idle", 96], [12, 0x900], [20, 0x02000000], ["idle", 315],
             ["read", 60], ["read", 60], ["read", 60], ["read", 60],
             ["idle", n3], ["read", 60], ["idle", 20], ["read", 24], ["idle", 20000]]
    return {
        "top": "ac97_top",
        "clock": {"name": "clk_i"},
        "reset": {"name": "rst_i", "active": 0, "cycles": 5, "random_rate": 0},
        "rules": {
            "bit_clk_pad_i": {"kind": "clock", "half": [2, 2], "p_retime": 0, "p_stop": 0},
            "sdata_pad_i": {"kind": "const", "value": 1},
            "dma_ack_i": {"kind": "const", "value": 0},
            "wb_sel_i": {"kind": "const", "value": 15},
        },
        "wishbone": {
            "names": {"CYC": "wb_cyc_i", "STB": "wb_stb_i", "WE": "wb_we_i",
                      "ADR": "wb_addr_i", "DAT": "wb_data_i"},
            "ack": "wb_ack_o", "max_hold": 8, "data_width": 32,
            "addresses": [60, 24, 12], "p_idle": 0.0, "p_write": 0.0,
            "p_sequence": 1.0,
            "sequences": [{"weight": 1, "steps": steps}],
        },
        "cycles": 3000,
        "runs": 1,
        "timeout": 600,
    }


if __name__ == "__main__":
    for off in [int(x) for x in sys.argv[1:]]:
        d = HERE / f"diff_off{off:+d}".replace("+", "p").replace("-", "m")
        d.mkdir(exist_ok=True)
        (d / "diff.json").write_text(json.dumps(cfg(off), indent=1))
        print(d)
