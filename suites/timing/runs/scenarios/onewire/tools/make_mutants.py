"""Write counter-narrowing mutants of the two onewire goldens (each edit must match exactly once)."""
import pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[6]
OUT = pathlib.Path(__file__).resolve().parents[1] / "mutants"

MUTANTS = {
  # ---------------- gen_r7_opus ----------------
  "opus_pre7": ("gen_r7_opus", [   # prescaler count narrowed to 7 bits (divisors >= 128 never tick)
      ("    reg [7:0] pcnt;\n\n    assign tick = run & (pcnt >= div);",
       "    reg [6:0] pcnt;\n\n    assign tick = run & ({1'b0, pcnt} >= div);"),
      ("            pcnt <= 8'd0;\n        else if (clr || !run || tick)\n            pcnt <= 8'd0;\n        else\n            pcnt <= pcnt + 8'd1;",
       "            pcnt <= 7'd0;\n        else if (clr || !run || tick)\n            pcnt <= 7'd0;\n        else\n            pcnt <= pcnt + 7'd1;"),
  ]),
  "opus_div7sat": ("gen_r7_opus", [   # 7-bit prescaler, active divisor clamped to 127
      ("    reg [7:0] pcnt;\n\n    assign tick = run & (pcnt >= div);",
       "    reg [6:0] pcnt;\n    wire [6:0] div7 = div[7] ? 7'h7F : div[6:0];\n\n    assign tick = run & (pcnt >= div7);"),
      ("            pcnt <= 8'd0;\n        else if (clr || !run || tick)\n            pcnt <= 8'd0;\n        else\n            pcnt <= pcnt + 8'd1;",
       "            pcnt <= 7'd0;\n        else if (clr || !run || tick)\n            pcnt <= 7'd0;\n        else\n            pcnt <= pcnt + 7'd1;"),
  ]),
  "opus_tmo7sat": ("gen_r7_opus", [   # recovery-wait timeout compare narrowed to 7 bits, TMO clamped to 127
      ("                    end else if (nt >= {2'b00, tmo}) begin",
       "                    end else if (nt[6:0] >= (tmo[7] ? 7'h7F : tmo[6:0]) || nt[7]) begin"),
  ]),
  "opus_tcnt9": ("gen_r7_opus", [   # tick counter narrowed to 9 bits (control: should fail the normal check)
      ("    reg [9:0] tcnt;     // ticks", "    reg [8:0] tcnt;     // ticks"),
  ]),
  # ---------------- gen_r7_fable ----------------
  "fable_pre7": ("gen_r7_fable", [   # prescaler narrowed to 7 bits (wraps at 127)
      ("    reg [7:0] pre;        // prescaler", "    reg [6:0] pre;        // prescaler"),
      ("    wire       tick    = (pre == div_sel);", "    wire       tick    = ({1'b0, pre} == div_sel);"),
  ]),
  "fable_div7sat": ("gen_r7_fable", [   # active divisor clamped to 127 (prescaler kept 8 bits)
      ("    wire [7:0] div_sel = od ? div_od : div_std;",
       "    wire [7:0] div_raw = od ? div_od : div_std;\n    wire [7:0] div_sel = div_raw[7] ? 8'd127 : div_raw;"),
  ]),
  "fable_tmo7sat": ("gen_r7_fable", [   # timeout compare narrowed to 7 bits, TMO clamped to 127
      ("    wire wait_exp = (tcnt >= {2'b00, tmo});",
       "    wire wait_exp = (tcnt[6:0] >= (tmo[7] ? 7'h7F : tmo[6:0])) | (|tcnt[9:7]);"),
  ]),
  "fable_tcnt9": ("gen_r7_fable", [   # tick counter narrowed to 9 bits (control: should fail the normal check)
      ("    reg [9:0] tcnt;       // ticks completed", "    reg [8:0] tcnt;       // ticks completed"),
  ]),
  # ---------------- round 2: long-sequence counters ----------------
  "opus_bcnt7": ("gen_r7_opus", [   # block byte counter end compare narrowed to 7 bits (BCNT >= 128 ends 128 bytes early)
      ("                    if (bcnt == 8'd1) begin", "                    if (bcnt[6:0] == 7'd1) begin"),
  ]),
  "opus_eq": ("gen_r7_opus", [   # prescaler magnitude compare replaced by an equality compare (wraps when DIV drops below the count)
      ("    assign tick = run & (pcnt >= div);", "    assign tick = run & (pcnt == div);"),
  ]),
  "fable_blen4": ("gen_r7_fable", [   # block last-byte compare narrowed to 4 bits (BLEN 16/17 end early)
      ("    wire blk_last   = (blen <= 5'd1);", "    wire blk_last   = (blen[3:0] <= 4'd1);"),
  ]),
  "fable_ge": ("gen_r7_fable", [   # prescaler equality compare replaced by >= (no 255->0 wrap when D drops below the count)
      ("    wire       tick    = (pre == div_sel);", "    wire       tick    = (pre >= div_sel);"),
  ]),
  # ---------------- round 3: carry dropped from a shared incrementer ----------------
  "opus_precarry": ("gen_r7_opus", [   # prescaler compare moved onto the shared 8-bit incrementer (pcnt + 1 > div): its carry is lost, so DIV = 255 never ticks
      ("    reg [7:0] pcnt;\n\n    assign tick = run & (pcnt >= div);",
       "    reg [7:0] pcnt;\n    wire [7:0] pinc = pcnt + 8'd1;\n\n    assign tick = run & (pinc > div);"),
      ("        else\n            pcnt <= pcnt + 8'd1;", "        else\n            pcnt <= pinc;"),
  ]),
  "fable_tmocarry": ("gen_r7_fable", [   # timeout compare moved onto the 8-bit tick incrementer (tcnt + 1 > TMO): its carry is lost, so TMO = 255 never times out
      ("    wire wait_exp = (tcnt >= {2'b00, tmo});", "    wire wait_exp = (tdone[7:0] > tmo);"),
  ]),
}

OUT.mkdir(parents=True, exist_ok=True)
for name, (design, edits) in MUTANTS.items():
    src = (ROOT / "designs" / design / "gen_onewire.v").read_text()
    for old, new in edits:
        n = src.count(old)
        if n != 1:
            sys.exit(f"{name}: edit matched {n} times: {old[:60]!r}")
        src = src.replace(old, new)
    (OUT / f"{name}.v").write_text(src)
    print("wrote", name)
