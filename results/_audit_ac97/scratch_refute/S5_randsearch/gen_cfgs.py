"""Generate stressed diff.json variants for the S5 (rdd1 reset) random search."""
import copy, json, pathlib
HERE = pathlib.Path(__file__).parent
hidden = json.load(open(HERE / "../../designs/oc_ac97/diff.json"))

RD = [0x80260000, 0x807C1234, 0x80020000, 0x80000000, 0x8072367C, 0x802044D3, 0x80130280, 0x80109EBC]
WR = [0x001A30CE, 0x00411F43, 0x00020808]

def readfocus(cfg, w16=20, w24=10, wrd16=6):
    wb = cfg["wishbone"]
    dba = wb["data_by_addr"]
    addrs = [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 56, 60, 64, 19, 124]
    weights = [1, 1, 1, 1, w16, 1, w24, 1, 2, 2, 2, 2, 2, 4, 1]
    wb["addresses"], wb["weights"] = addrs, weights
    wb.pop("phases", None)
    wb["data_by_addr"] = {k: v for k, v in dba.items() if int(k) in addrs}
    wb["data_by_addr"]["16"] = RD * 3 + WR
    wb["data_by_addr"]["19"] = RD + WR
    wb["data_by_addr"]["0"] = [0, 0, 0, 0, 2, 1]
    # a read of word 4 (16) goes through the same address; p_write decides read vs write
    return cfg

def mk(name, f):
    c = copy.deepcopy(hidden)
    f(c)
    d = HERE / "cfgs" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "diff.json").write_text(json.dumps(c, indent=1))
    print(name, "cycles", c["cycles"], "runs", c["runs"], "rr", c["reset"]["random_rate"], "bitclk", c["rules"]["bit_clk_pad_i"])

def D1(c):
    c["salt"] = "s5rA"; c["runs"] = 2
mk("D1_hidden_saltA", D1)

def D2(c):
    readfocus(c); c["reset"]["random_rate"] = 0.003
    c["rules"]["bit_clk_pad_i"].update(half=[1, 2], p_retime=0.001, p_stop=0.0002, stop=[40, 300])
    c["wishbone"].update(p_write=0.55, p_idle=0.3)
    c["cycles"], c["runs"], c["salt"] = 40000, 2, "s5D2"
mk("D2_storm_reads", D2)

def D3(c):
    readfocus(c); c["reset"]["random_rate"] = 0.0008
    c["rules"]["bit_clk_pad_i"].update(half=[3, 6], p_retime=0.0005, p_stop=0.0001)
    c["cycles"], c["runs"], c["salt"] = 60000, 2, "s5D3"
mk("D3_slowclk_reads", D3)

def D4(c):
    readfocus(c); c["reset"]["random_rate"] = 0.001
    c["rules"]["bit_clk_pad_i"].update(half=[1, 3], p_retime=0.001, p_stop=0.004, stop=[3, 250])
    c["cycles"], c["runs"], c["salt"] = 40000, 2, "s5D4"
mk("D4_stops_reads", D4)

def D5(c):
    readfocus(c, w16=30); c["reset"]["random_rate"] = 0.006
    c["rules"]["bit_clk_pad_i"].update(half=[1, 1], p_retime=0.0, p_stop=0.0)
    c["cycles"], c["runs"], c["salt"] = 40000, 2, "s5D5"
mk("D5_fast_storm", D5)

def D6(c):
    readfocus(c); c["reset"]["random_rate"] = 0.002
    c["rules"]["bit_clk_pad_i"].update(half=[1, 3], p_retime=0.001, p_stop=0.0002)
    c["wishbone"]["p_sequence"] = 0.4
    c["wishbone"]["sequences"] = [
        {"weight": 3, "steps": [[16, 0x80260000], ["idle", 120], ["read", 16], ["read", 24]]},
        {"weight": 3, "steps": [[16, 0x807C1234], ["idle", 400], ["read", 24], ["read", 16]]},
        {"weight": 2, "steps": [[16, 0x80000000], ["idle", 900], ["read", 16]]},
        {"weight": 2, "steps": [[16, 0x80020000], [16, 0x80260000], ["idle", 60], ["read", 24]]},
        {"weight": 2, "steps": [[16, 0x80130280], ["idle", 30], [16, 0x00020808], ["idle", 200], ["read", 24]]},
        {"weight": 1, "steps": [[16, 0x00020808], ["idle", 300], ["read", 24]]},
    ]
    c["cycles"], c["runs"], c["salt"] = 50000, 2, "s5D6"
mk("D6_seq_reads", D6)

def D7(c):
    readfocus(c); c["reset"]["random_rate"] = 0.002
    c["wishbone"]["weights"][0] = 8           # CSR writes: cold reset / resume requests
    c["wishbone"]["data_by_addr"]["0"] = [0, 1, 2, 3, 1, 2]
    c["rules"]["bit_clk_pad_i"].update(half=[1, 3], p_retime=0.002, p_stop=0.001, stop=[20, 400])
    c["cycles"], c["runs"], c["salt"] = 40000, 2, "s5D7"
mk("D7_csr_mix", D7)

def D8(c):
    c["reset"]["random_rate"] = 0.002; c["salt"] = "s5rB"; c["cycles"], c["runs"] = 50000, 2
mk("D8_hidden_resetheavy", D8)
