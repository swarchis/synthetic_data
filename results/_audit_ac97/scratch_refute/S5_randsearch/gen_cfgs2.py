"""Second set: hidden-sized (4 x 70000) runs with fresh salts, plus no-pop phases and back-to-back traffic."""
import copy, json, pathlib
HERE = pathlib.Path(__file__).parent
def load(n): return json.load(open(HERE / "cfgs" / n / "diff.json"))
def save(name, c):
    d = HERE / "cfgs" / name; d.mkdir(parents=True, exist_ok=True)
    (d / "diff.json").write_text(json.dumps(c, indent=1))
    print(name, c["cycles"], c["runs"], c.get("salt"), c["reset"]["random_rate"], c["rules"]["bit_clk_pad_i"]["half"])
for src, name, salt in [("D2_storm_reads", "E1_storm_reads_big", "s5E1"),
                        ("D5_fast_storm", "E2_fast_storm_big", "s5E2"),
                        ("D6_seq_reads", "E3_seq_reads_big", "s5E3"),
                        ("D1_hidden_saltA", "E4_hidden_saltC", "s5E4"),
                        ("D4_stops_reads", "E6_stops_reads_big", "s5E6"),
                        ("D3_slowclk_reads", "E7_slow_reads_big", "s5E7")]:
    c = load(src); c["cycles"], c["runs"], c["salt"] = 70000, 4, salt; save(name, c)
# E8: long no-pop phases (input FIFOs fill), CRAC traffic throughout, resets
c = load("D2_storm_reads")
addrs = c["wishbone"]["addresses"]          # [0,4,8,12,16,20,24,28,32,36,56,60,64,19,124]
w_nopop = [1, 1, 1, 1, 20, 1, 10, 1, 2, 2, 0, 0, 0, 4, 1]
w_pop   = [1, 0, 0, 0, 6, 0, 4, 0, 1, 1, 10, 10, 10, 2, 0]
c["wishbone"]["phases"] = [{"transfers": 4000, "weights": w_nopop}, {"transfers": 600, "weights": w_pop}]
c["reset"]["random_rate"] = 0.0008
c["cycles"], c["runs"], c["salt"] = 70000, 4, "s5E8"; save("E8_nopop_phases", c)
# E9: back-to-back transfers (no idle), CRAC-heavy, frequent resets, fast bit clock
c = load("D2_storm_reads")
c["wishbone"].update(p_idle=0.0, p_write=0.6)
c["reset"]["random_rate"] = 0.002
c["rules"]["bit_clk_pad_i"].update(half=[1, 2], p_retime=0.003, p_stop=0.0005, stop=[5, 200])
c["cycles"], c["runs"], c["salt"] = 70000, 4, "s5E9"; save("E9_b2b_reads", c)
# E10: hidden traffic phases, many resets, wide bit-clock speed range with frequent retimes and short stops
c = load("D1_hidden_saltA")
c["reset"]["random_rate"] = 0.0015
c["rules"]["bit_clk_pad_i"].update(half=[1, 8], p_retime=0.005, p_stop=0.002, stop=[2, 150])
c["cycles"], c["runs"], c["salt"] = 70000, 4, "s5E10"; save("E10_hidden_wildclk", c)
