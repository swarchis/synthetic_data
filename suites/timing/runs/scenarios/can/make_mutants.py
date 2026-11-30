"""Write the counter-narrowing mutants of the two CAN goldens (each replacement must match exactly as counted)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
HERE = Path(__file__).resolve().parent


def mutate(src, edits):
    for old, new, n in edits:
        c = src.count(old)
        assert c == n, (old, c, n)
        src = src.replace(old, new)
    return src


opus = (ROOT / "designs/gen_r4_opus/gen_can.v").read_text()
fable = (ROOT / "designs/gen_r4_fable/gen_can.v").read_text()

MUTANTS = {
    # bus-off recovery: RUNS (runs of 11 recessive bits) narrowed from 7 to 6 bits -> recovery after 64 runs, not 128
    ("gen_r4_opus", "mut_boff6.v"): (opus, [
        ("reg [6:0]  boffcnt;", "reg [5:0]  boffcnt;", 1),
        ("reg [6:0]  n_boffcnt;", "reg [5:0]  n_boffcnt;", 1),
        ("if (boffcnt == 7'd127) begin", "if (boffcnt == 6'd63) begin", 1),
        ("n_boffcnt = boffcnt + 7'd1;", "n_boffcnt = boffcnt + 6'd1;", 1),
        ("prdata_o = {17'd0, boffcnt, 4'd0, run11};", "prdata_o = {18'd0, boffcnt, 4'd0, run11};", 1),
    ]),
    # prescaler counter narrowed from 6 to 5 bits: BRP >= 32 gives a quantum of (BRP mod 32) + 1 cycles
    ("gen_r4_opus", "mut_presc5.v"): (opus, [
        ("reg [5:0] pc;        // prescaler counter", "reg [4:0] pc;        // prescaler counter", 1),
        ("wire tick   = run & (pc == brp);", "wire tick   = run & (pc == brp[4:0]);", 1),
        ("pc      <= 6'd0;", "pc      <= 5'd0;", 2),
        ("pc <= tick ? 6'd0 : (pc + 6'd1);", "pc <= tick ? 5'd0 : (pc + 5'd1);", 1),
    ]),
    # bus-off recovery: RCVCNT narrowed from 7 to 6 bits (bit 6 constant 0) -> recovery after 64 runs, not 128
    ("gen_r4_fable", "mut_rcv6.v"): (fable, [
        ("(integ_cnt == 4'd10) & (rcv_cnt == 7'd127);", "(integ_cnt == 4'd10) & (rcv_cnt[5:0] == 6'd63);", 1),
        ("rcv_cnt <= rcv_cnt + 7'd1;", "rcv_cnt <= {1'b0, rcv_cnt[5:0] + 6'd1};", 1),
        ("if (rcv_cnt == 7'd127) begin", "if (rcv_cnt[5:0] == 6'd63) begin", 1),
    ]),
    # prescaler counter narrowed from 8 to 7 bits: BRP >= 128 gives a quantum of (BRP mod 128) + 1 cycles
    ("gen_r4_fable", "mut_presc7.v"): (fable, [
        ("reg [7:0] pcnt;", "reg [6:0] pcnt;", 1),
        ("wire tick = ~srst & (pcnt == brp);", "wire tick = ~srst & (pcnt == brp[6:0]);", 1),
        ("pcnt      <= 8'd0;", "pcnt      <= 7'd0;", 2),
        ("pcnt <= 8'd0;", "pcnt <= 7'd0;", 1),
        ("pcnt <= pcnt + 8'd1;", "pcnt <= pcnt + 7'd1;", 1),
    ]),
}

for (d, name), (src, edits) in MUTANTS.items():
    out = HERE / d / "mutants" / name
    out.write_text(mutate(src, edits))
    print("wrote", out.relative_to(ROOT))

# opus: the 7->6 bit narrowing is caught by the normal stimulus (it reaches RUNS = 64 in run 3), so also write
# partial-decode completion compares (fewer bits compared, a common way to shorten a compare path): recovery
# completes at RUNS = 96 or RUNS = 112 instead of 127 + 1 run.
for name, cmp_ in (("mut_boff96.v", "boffcnt[6:5] == 2'b11"), ("mut_boff112.v", "boffcnt[6:4] == 3'b111")):
    out = HERE / "gen_r4_opus" / "mutants" / name
    out.write_text(mutate(opus, [("if (boffcnt == 7'd127) begin", f"if ({cmp_}) begin", 1)]))
    print("wrote", out.relative_to(ROOT))
