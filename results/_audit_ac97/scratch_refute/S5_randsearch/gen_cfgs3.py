"""F-configs: tuned so official-harness random resets often land while rdd1=1 (read pending in the
valid-low window): fast frames, constant codec-read commands, moderate reset rate."""
import copy, json, pathlib
HERE = pathlib.Path(__file__).parent
def load(n): return json.load(open(HERE / "cfgs" / n / "diff.json"))
def save(name, c):
    d = HERE / "cfgs" / name; d.mkdir(parents=True, exist_ok=True)
    (d / "diff.json").write_text(json.dumps(c, indent=1))
    print(name, c["cycles"], c["runs"], c.get("salt"), c["reset"]["random_rate"], c["rules"]["bit_clk_pad_i"])
RD = [0x80260000, 0x807C1234, 0x80020000, 0x80000000, 0x8072367C, 0x802044D3]
for name, half, rr, salt, stop in [("F1_infect_half1", [1, 1], 0.0008, "s5F1", 0.0),
                                   ("F2_infect_half12", [1, 2], 0.001, "s5F2", 0.0),
                                   ("F3_infect_half1_rr2", [1, 1], 0.0015, "s5F3", 0.0),
                                   ("F4_infect_half13_stops", [1, 3], 0.0008, "s5F4", 0.0005)]:
    c = load("D2_storm_reads")
    c["reset"]["random_rate"] = rr
    c["rules"]["bit_clk_pad_i"].update(half=half, p_retime=0.0005 if half[0] != half[1] else 0.0, p_stop=stop, stop=[5, 200])
    wb = c["wishbone"]
    wb["addresses"] = [16, 24, 16, 0, 4, 32, 56, 19]
    wb["weights"] = [30, 6, 0, 1, 1, 2, 2, 6]
    wb["data_by_addr"] = {"16": RD, "19": RD, "0": [0, 0, 2], "4": c["wishbone"]["data_by_addr"]["4"]}
    wb.update(p_write=0.85, p_idle=0.4)
    c["cycles"], c["runs"], c["salt"] = 70000, 4, salt
    save(name, c)
