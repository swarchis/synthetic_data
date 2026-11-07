"""Generate stress diff.json variants for mutant S4 (re2 uses !rf_we instead of !wb_we_i).

Writes scratch_refute/S4_randsearch/cfgs/<name>/diff.json. Every variant obeys the LEGAL rules
(ack-hold Wishbone master, bit clock changes on clk_i falling edges only, no MODE=3), except
the one explicitly named illegal_*. A validator checks that no write that can reach OCC0/OCC1/ICC
(word 1/2/3, selected or not: an unselected write right after a write's ACK is accepted) can
carry a configuration byte with MODE (bits 3:2) = 3.
"""
import copy
import json
from pathlib import Path

HERE = Path(__file__).parent
BASE = json.loads((HERE.parent.parent / "designs/oc_ac97/diff.json").read_text())
COV_DIR = "/work/scratch_refute/S4_randsearch/logs"   # path inside the container

H = BASE["wishbone"]["data_by_addr"]
OCC0 = H["4"]
OCC1 = H["8"]
ICC = H["12"]
CRAC = H["16"]
INTM = H["20"]

# Address pool: all 32 words, aliases (bits 28:7 set), misaligned, and unselected (bits 31:29 != 0).
UNSEL_OCC0 = 0x20000004          # unselected word 1: accepted only right after a write's ACK
UNSEL_CRAC = 0x40000010
UNSEL_I4 = 0x6000003C
ADDRS = [4 * w for w in range(32)] + [
    0x20000000, 0xE0000018, 0xBC, 0x10000038, 0x1F94, 0x0FFFFF84, 0x98, 0xA0, 19, 0x1FFFFF8C,
    UNSEL_OCC0, UNSEL_CRAC, UNSEL_I4, 0x5A, 0x41]


def data_by_addr():
    d = {str(k): v for k, v in H.items()}
    d[str(UNSEL_OCC0)] = OCC0
    d[str(UNSEL_CRAC)] = CRAC
    return d


def word(a):
    return (a >> 2) & 0x1F


def legal_cfg_value(w, v):
    nbytes = {1: 4, 2: 2, 3: 3}[w]
    return all(((v >> (8 * b + 2)) & 3) != 3 for b in range(nbytes))


def validate(cfg):
    wb = cfg["wishbone"]
    dba = {int(k, 0): v for k, v in wb.get("data_by_addr", {}).items()}
    p_listed = wb.get("p_listed_data", 0.85)
    for a in wb["addresses"]:
        if word(a) in (1, 2, 3):
            assert a in dba and p_listed == 1.0, f"address {a:#x} can write config word {word(a)} with random data"
            for v in dba[a]:
                assert legal_cfg_value(word(a), v), f"illegal MODE in {v:#x} for {a:#x}"
    for a, v in wb.get("init_writes", []):
        if word(a) in (1, 2, 3):
            assert legal_cfg_value(word(a), v), f"init write {a:#x}={v:#x} illegal"
    for seq in wb.get("sequences", []):
        for a, d in seq["steps"]:
            if a in ("idle", "read"):
                continue
            if word(a) in (1, 2, 3):
                assert d != "R" and legal_cfg_value(word(a), d), f"sequence write {a:#x}={d} illegal"
    if "ack" in wb:
        assert wb.get("max_hold", 12) >= 4, "max_hold < 4 would abort selected transfers before ACK"


def weights_for(fav, default=1):
    """fav: {address: weight}; others get `default`."""
    return [fav.get(a, default) for a in ADDRS]


def base(name, salt, cycles, runs):
    c = copy.deepcopy(BASE)
    c["salt"] = salt
    c["cycles"] = cycles
    c["runs"] = runs
    c["timeout"] = 600
    c["cov_out"] = f"{COV_DIR}/cov_{name}_{salt}.jsonl"
    c["cov_name"] = name
    return c


def wb_common(c, **kw):
    wb = c["wishbone"]
    wb["addresses"] = list(ADDRS)
    wb["data_by_addr"] = data_by_addr()
    wb["p_listed_data"] = 1.0
    wb.pop("phases", None)
    wb.update(kw)
    return wb


REG_HEAVY = weights_for({0: 6, 4: 6, 8: 6, 12: 6, 16: 8, 20: 6, 24: 8, 28: 4, 56: 5, 60: 5, 64: 5,
                         32: 3, 36: 3, 40: 3, 44: 3, 48: 3, 52: 3, UNSEL_OCC0: 3, 0x20000000: 2}, 1)

# Write-then-read (and read-then-write) scripts across every register word and the FIFOs.
SEQS = [
    {"weight": 3, "steps": [[0, 0], ["read", 0]]},
    {"weight": 3, "steps": [[4, OCC0[2]], ["read", 4]]},
    {"weight": 3, "steps": [[8, OCC1[1]], ["read", 8]]},
    {"weight": 3, "steps": [[12, ICC[0]], ["read", 12]]},
    {"weight": 3, "steps": [[16, CRAC[0]], ["read", 16]]},
    {"weight": 3, "steps": [[20, INTM[0]], ["read", 20]]},
    {"weight": 3, "steps": [[24, "R"], ["read", 24]]},
    {"weight": 3, "steps": [[28, "R"], ["read", 28]]},
    {"weight": 2, "steps": [[32, "R"], ["read", 56]]},
    {"weight": 2, "steps": [[36, "R"], ["read", 60]]},
    {"weight": 2, "steps": [[40, "R"], ["read", 64]]},
    {"weight": 2, "steps": [[20, INTM[2]], [4, OCC0[1]], ["read", 24], ["read", 0]]},
    {"weight": 2, "steps": [["read", 24], [20, INTM[0]], ["read", 24], [16, CRAC[3]], ["read", 16]]},
    {"weight": 2, "steps": [[20, INTM[1]], [UNSEL_OCC0, OCC0[0]], ["read", 4], ["read", 4]]},
    {"weight": 2, "steps": [[UNSEL_CRAC, CRAC[2]], ["read", 16], [16, CRAC[5]], ["read", 24]]},
    {"weight": 2, "steps": [[0, 2], [0, 0], ["read", 0], [0, 1], ["read", 24]]},
    {"weight": 2, "steps": [["read", 56], ["read", 56], [32, "R"], ["read", 56], ["read", 60]]},
    {"weight": 1, "steps": [[4, OCC0[0]], [8, OCC1[0]], [12, ICC[2]], ["read", 12], ["read", 8], ["read", 4]]},
]

CRAC_RD = [0x80000000 | (r << 16) for r in (0x00, 0x02, 0x1C, 0x26, 0x2A, 0x7C, 0x7E, 0x18)]
CRAC_WR = [(r << 16) | d for r, d in ((0x02, 0x8000), (0x18, 0x0808), (0x2A, 0x0001), (0x00, 0xFFFF))]


def cfg_hidden(salt):
    c = base("hidden", salt, 70000, 4)
    return c


def cfg_b2b(salt):
    c = base("b2b_rw", salt, 150000, 4)
    wb_common(c, weights=REG_HEAVY, p_idle=0.0, p_write=0.5, max_hold=6,
              sequences=SEQS, p_sequence=0.35)
    c["reset"]["random_rate"] = 5e-4
    return c


def cfg_reset_storm(salt, rate):
    c = base(f"reset_storm_{rate}", salt, 100000, 4)
    wb_common(c, weights=REG_HEAVY, p_idle=0.15, p_write=0.5, max_hold=6,
              sequences=SEQS, p_sequence=0.3)
    c["reset"]["random_rate"] = rate
    c["reset"]["cycles"] = 2
    return c


def cfg_crac(salt):
    c = base("crac_focus", salt, 150000, 4)
    fav = {16: 12, 24: 10, 0: 5, 20: 4, 4: 2, 8: 2, 12: 2, 28: 2, 19: 3, UNSEL_CRAC: 2}
    dba = data_by_addr()
    dba["16"] = CRAC_RD * 2 + CRAC_WR + CRAC
    dba["19"] = CRAC_RD + CRAC_WR
    dba["0"] = [0, 0, 0, 0, 2, 1]
    seqs = [
        {"weight": 4, "steps": [[16, CRAC_RD[0]], ["read", 16], ["read", 24], ["idle", 300], ["read", 16], ["read", 24]]},
        {"weight": 4, "steps": [[16, CRAC_RD[3]], ["idle", 50], ["read", 24], ["read", 16]]},
        {"weight": 3, "steps": [[16, CRAC_WR[0]], [16, CRAC_RD[1]], ["read", 24], ["read", 16], ["read", 16]]},
        {"weight": 3, "steps": [[16, CRAC_RD[5]], [0, 1], ["read", 16], ["read", 24], ["idle", 400], ["read", 24], ["read", 16]]},
        {"weight": 2, "steps": [[16, CRAC_RD[2]], [20, INTM[0]], ["read", 24], [16, CRAC_RD[4]], ["read", 16]]},
    ]
    wb_common(c, weights=weights_for(fav, 1), p_idle=0.2, p_write=0.45, max_hold=6,
              sequences=seqs, p_sequence=0.3, data_by_addr=dba,
              init_writes=[[20, 0x1FFFFFFF], [4, OCC0[0]], [12, ICC[0]]])
    c["rules"]["bit_clk_pad_i"] = {"kind": "clock", "half": [1, 2], "p_retime": 0.001, "p_stop": 0.0003, "stop": [40, 1500]}
    c["rules"]["sdata_pad_i"] = {"kind": "random", "p1": 0.5}
    c["reset"]["random_rate"] = 3e-4
    return c


def cfg_fifo_nopop(salt):
    c = base("fifo_nopop", salt, 200000, 3)
    nopop = weights_for({32: 8, 36: 8, 40: 8, 44: 8, 48: 8, 52: 8, 0: 3, 4: 2, 8: 2, 12: 2, 16: 3, 20: 2,
                         24: 6, 28: 2, 56: 0, 60: 0, 64: 0, 0xBC: 0, 0x10000038: 0, UNSEL_I4: 0}, 1)
    pop = weights_for({56: 12, 60: 12, 64: 12, 0xBC: 4, 0x10000038: 4, 24: 6, 0: 2, 20: 2, 4: 1, 12: 1}, 0)
    mixed = REG_HEAVY
    wb_common(c, weights=mixed, p_idle=0.05, p_write=0.5, max_hold=6, sequences=SEQS, p_sequence=0.1,
              phases=[{"transfers": 3000, "weights": nopop}, {"transfers": 700, "weights": pop},
                      {"transfers": 1500, "weights": mixed}],
              init_writes=[[4, 0x01010101], [8, 0x0101], [12, 0x010101], [20, 0x1FFFFFFF]])
    c["rules"]["bit_clk_pad_i"] = {"kind": "clock", "half": [1, 1], "p_retime": 0.0, "p_stop": 0.0002, "stop": [40, 700]}
    c["reset"]["random_rate"] = 1e-4
    return c


def cfg_bitclk(salt):
    c = base("bitclk_wild", salt, 150000, 4)
    wb_common(c, weights=REG_HEAVY, p_idle=0.3, p_write=0.5, max_hold=6, sequences=SEQS, p_sequence=0.2)
    c["rules"]["bit_clk_pad_i"] = {"kind": "clock", "half": [1, 12], "p_retime": 0.01, "p_stop": 0.002, "stop": [3, 3000]}
    c["phases"] = [
        {"cycles": 20000, "inputs": {}},
        {"cycles": 4000, "inputs": {"bit_clk_pad_i": {"kind": "const", "value": 0}}},
        {"cycles": 20000, "inputs": {"bit_clk_pad_i": {"half": [1, 1], "p_retime": 0.05}}},
        {"cycles": 4000, "inputs": {"bit_clk_pad_i": {"kind": "const", "value": 1}}},
        {"cycles": 15000, "inputs": {"bit_clk_pad_i": {"half": [8, 20], "p_retime": 0.05}}},
    ]
    c["reset"]["random_rate"] = 2e-4
    return c


def cfg_sparse(salt):
    c = base("sparse_master", salt, 150000, 4)
    seqs = SEQS + [{"weight": 3, "steps": [[16, CRAC_RD[0]], ["idle", 200], ["read", 16], ["idle", 100], ["read", 24]]}]
    wb_common(c, weights=REG_HEAVY, p_idle=0.85, p_write=0.5, max_hold=12, sequences=seqs, p_sequence=0.15)
    c["reset"]["random_rate"] = 2e-4
    return c


def cfg_coldreset(salt):
    c = base("coldreset_csr", salt, 100000, 4)
    dba = data_by_addr()
    dba["0"] = [1, 1, 2, 3, 0, 0]
    dba[str(0x20000000)] = [1, 2, 3, 0]
    wb_common(c, weights=weights_for({0: 10, 0x20000000: 4, 24: 6, 16: 5, 4: 3, 20: 3, 56: 3, 60: 3, 64: 3}, 1),
              p_idle=0.1, p_write=0.55, max_hold=6, sequences=SEQS, p_sequence=0.25, data_by_addr=dba)
    c["reset"]["random_rate"] = 1e-3
    return c


def cfg_illegal_noack(salt):
    """NOT LEGAL (master does not wait for ACK; fixed 2-cycle transfers, back to back)."""
    c = base("illegal_noack", salt, 100000, 4)
    wb = wb_common(c, weights=REG_HEAVY, p_idle=0.05, p_write=0.5, sequences=SEQS, p_sequence=0.3)
    wb.pop("ack", None)
    wb.pop("max_hold", None)
    c["reset"]["random_rate"] = 1e-3
    return c


def cfg_reset_reads(salt, rate):
    """No init writes, read-heavy back-to-back traffic and frequent resets: reads (incl. codec
    register reads via CRAC, INTS clears and FIFO pops) start during and right after resets, and
    resets land in the middle of reads (the driver restarts its transfer on reset)."""
    c = base(f"reset_reads_{rate}", salt, 100000, 4)
    seqs = [
        {"weight": 3, "steps": [["read", 0], ["read", 24], ["read", 16]]},
        {"weight": 3, "steps": [[16, CRAC_RD[0]], ["read", 16], ["read", 24], ["read", 16]]},
        {"weight": 2, "steps": [["read", 56], ["read", 60], ["read", 64], ["read", 24]]},
        {"weight": 2, "steps": [[20, INTM[0]], ["read", 20], [0, 0], ["read", 0]]},
    ]
    wb_common(c, weights=REG_HEAVY, p_idle=0.1, p_write=0.3, max_hold=6, sequences=seqs, p_sequence=0.3,
              init_writes=[])
    c["reset"]["random_rate"] = rate
    c["reset"]["cycles"] = 2
    c["timeout"] = 1800
    return c


def write(cfg, folder):
    validate(cfg)
    d = HERE / "cfgs" / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "diff.json").write_text(json.dumps(cfg, indent=1))
    return folder


if __name__ == "__main__":
    import sys
    if "--new" in sys.argv:          # second batch only (leaves the first batch's files alone)
        print(write(cfg_reset_reads("s4a", 0.01), "reset_reads_01_s4a"))
        print(write(cfg_reset_reads("s4b", 0.05), "reset_reads_05_s4b"))
        sys.exit(0)
    made = []
    for s in ("s4a", "s4b", "s4c"):
        made.append(write(cfg_hidden(s), f"hidden_{s}"))
    for s in ("s4a", "s4b"):
        made.append(write(cfg_b2b(s), f"b2b_rw_{s}"))
        made.append(write(cfg_reset_storm(s, 0.01), f"reset_storm_01_{s}"))
        made.append(write(cfg_crac(s), f"crac_focus_{s}"))
        made.append(write(cfg_fifo_nopop(s), f"fifo_nopop_{s}"))
        made.append(write(cfg_bitclk(s), f"bitclk_wild_{s}"))
    made.append(write(cfg_reset_storm("s4a", 0.05), "reset_storm_05_s4a"))
    made.append(write(cfg_sparse("s4a"), "sparse_master_s4a"))
    made.append(write(cfg_coldreset("s4a"), "coldreset_csr_s4a"))
    made.append(write(cfg_illegal_noack("s4a"), "illegal_noack_s4a"))
    print("\n".join(made))
