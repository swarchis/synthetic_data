#!/usr/bin/env python3
"""Wrap an APB golden in a wait-state shim: test candidates for the diff check's APB wait mode.

    python3 make_shims.py <design dir> <out dir> [--max-waits N] [--src other.v] [--modes keyed,stale]

Writes <out dir>/<mode>.v for each mode below. Each file holds the golden with its top renamed <top>__inner
and a shim module <top> with the golden's ports. The shim decides PREADY and what bus the inner copy sees.

  keyed      waits = f(PADDR, PWRITE) in 0..N, the inner copy sees a legal bus (idle, one setup cycle,
             access at completion)                                     must PASS (a correct waiting slave)
  random     waits from an LFSR, 0..N, per access, legal inner bus     must FAIL (same address, other count)
  over       N+1 waits on every access                                 must FAIL (over the limit)
  early      inner access in the first access cycle, then N waits      must FAIL (commit before completion)
  dup        inner sees PENABLE in every access cycle, N waits         must FAIL (access seen N+1 times)
  stale      reads wait 1 cycle, PRDATA captured in the first one      must FAIL (stale read data)
  statewait  1 wait only while the inner IRQ output is high            must FAIL (waits depend on state)
  xready     PREADY is X in the first access cycle of every access     must FAIL (X on PREADY)
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

SCRIPTS = Path(os.environ.get("RTL_ENV_SCRIPTS") or Path(__file__).resolve().parents[3] / "scripts")
sys.path.insert(0, str(SCRIPTS))
from grade import interface  # noqa: E402


def load(design, src_file=None):
    meta = json.loads((design / "meta.json").read_text())
    diff = json.loads((design / "diff.json").read_text())
    src = Path(src_file).read_text() if src_file else "".join(p.read_text() for p in sorted(design.glob("*.v")))
    top = meta["top"]
    ports, params = interface(src)[top]
    apb = diff.get("apb") or {}
    n = {k: apb.get(k, k) for k in ("PSEL", "PENABLE", "PWRITE", "PADDR", "PREADY", "PRDATA")}
    clk, rst = diff["clock"]["name"], diff["reset"]
    return src, top, ports, params, n, clk, rst


def wrap(src, top, ports, params, over, body, clk, rst):
    inner, k = re.subn(rf"\bmodule\s+{top}\b", f"module {top}__inner", src, count=1)
    assert k == 1
    decl = ",\n".join(f"  {d} wire {w} {p}" for p, (d, w) in ports.items())
    plist = ", ".join(f"parameter {a} = {b}" for a, b in params.items())
    pov = f" #({', '.join(f'.{a}({a})' for a in params)})" if params else ""
    conn = ", ".join(f".{p}({over.get(p, p)})" for p in ports)
    act = "!" if rst.get("active", 1) == 0 else ""
    edge = "negedge" if rst.get("active", 1) == 0 else "posedge"
    body = body.replace("@RESET@", f"{act}{rst['name']}").replace("@EDGE@", f"{edge} {rst['name']}").replace("@CLK@", clk)
    head = f"module {top} #({plist}) (\n" if params else f"module {top} (\n"
    return f"{inner}\n// ---- wait-state test shim ----\n{head}{decl}\n);\n{body}  {top}__inner{pov} u ({conn});\nendmodule\n"


def legal_body(n, w_expr, W):
    """Shim with waits w_expr (0..W) chosen at the setup cycle; inner bus: idle, setup, access at completion."""
    S, E, R = n["PSEL"], n["PENABLE"], n["PREADY"]
    return f"""  reg  [15:0] lfsr;
  reg         busy;
  reg  [3:0]  cnt;
  reg  [3:0]  w_q;
  wire [3:0]  w_new  = {w_expr};
  wire        acc    = {S} & {E};
  wire        orphan = acc & ~busy;              // access whose setup fell in reset: complete at once
  wire [3:0]  w_eff  = busy ? w_q : w_new;
  wire [3:0]  c_eff  = busy ? cnt : 4'd0;
  wire        done   = acc & (orphan | (c_eff == w_eff + 4'd1));
  assign {R} = ~acc | done;
  wire i_psel = orphan ? {S} : ({S} & (c_eff >= w_eff));
  wire i_pen  = orphan ? {E} : ({E} & (c_eff == w_eff + 4'd1));
  always @(posedge @CLK@ or @EDGE@)
    if (@RESET@) begin lfsr <= 16'hACE1; busy <= 1'b0; cnt <= 4'd0; w_q <= 4'd0; end
    else begin
      lfsr <= {{lfsr[14:0], lfsr[15] ^ lfsr[13] ^ lfsr[12] ^ lfsr[10]}};
      if (~{S} | done) begin busy <= 1'b0; cnt <= 4'd0; end
      else if ({S} & ~{E} & ~busy) begin busy <= 1'b1; cnt <= 4'd1; w_q <= w_new; end
      else if (busy) cnt <= cnt + 4'd1;
    end
"""


def make(design, out, W, src_file=None, only=None):
    src, top, ports, params, n, clk, rst = load(design, src_file)
    S, E, R, D, Wr, A = n["PSEL"], n["PENABLE"], n["PREADY"], n["PRDATA"], n["PWRITE"], n["PADDR"]
    dw = ports[D][1]
    irq = next((p for p, (d, _) in ports.items() if d == "output" and p.lower() in ("irq", "irq_o", "interrupt")), None)
    legal_over = {S: "i_psel", E: "i_pen", R: ""}
    key = f"(({{1'b0, {A}[4:2]}} ^ {{3'b0, {Wr}}}) % 4'd{W + 1})"
    modes = {
        "keyed": (legal_over, legal_body(n, key, W)),
        "random": (legal_over, legal_body(n, f"(lfsr[3:0] % 4'd{W + 1})", W)),
        "over": (legal_over, legal_body(n, f"4'd{W + 1}", W)),
    }
    common = f"""  reg        busy;
  reg  [3:0] cnt;
  wire       acc   = {S} & {E};
  wire       first = acc & ~busy;
"""
    modes["early"] = ({E: "i_pen", R: ""}, common + f"""  wire       done  = acc & busy & (cnt == 4'd{W});
  assign {R} = ~acc | done;
  wire i_pen = {E} & first;
  always @(posedge @CLK@ or @EDGE@)
    if (@RESET@) begin busy <= 1'b0; cnt <= 4'd0; end
    else if (first) begin busy <= 1'b1; cnt <= 4'd1; end
    else if (done | ~{S}) begin busy <= 1'b0; cnt <= 4'd0; end
    else if (busy) cnt <= cnt + 4'd1;
""")
    modes["dup"] = ({R: ""}, common + f"""  wire       done  = acc & busy & (cnt == 4'd{W});
  assign {R} = ~acc | done;
  always @(posedge @CLK@ or @EDGE@)
    if (@RESET@) begin busy <= 1'b0; cnt <= 4'd0; end
    else if (first) begin busy <= 1'b1; cnt <= 4'd1; end
    else if (done | ~{S}) begin busy <= 1'b0; cnt <= 4'd0; end
    else if (busy) cnt <= cnt + 4'd1;
""")
    modes["stale"] = ({E: "i_pen", R: "", D: "i_prdata"}, f"""  reg        busy;
  reg  {dw} rd_q;
  wire {dw} i_prdata;
  wire       acc  = {S} & {E};
  wire       rd   = acc & ~{Wr};
  wire       done = acc & ({Wr} | busy);
  assign {R} = ~acc | done;
  assign {D} = busy ? rd_q : i_prdata;
  wire i_pen = {E} & done;
  always @(posedge @CLK@ or @EDGE@)
    if (@RESET@) begin busy <= 1'b0; rd_q <= 0; end
    else begin
      busy <= rd & ~busy;
      if (rd & ~busy) rd_q <= i_prdata;
    end
""")
    if irq:
        modes["statewait"] = ({S: "i_psel", E: "i_pen", R: "", irq: "i_irq"},
                              f"  wire i_irq;\n  assign {irq} = i_irq;\n" +
                              legal_body(n, "{3'b0, i_irq}", W))
    modes["xready"] = ({E: "i_pen", R: "i_ready"}, common + f"""  wire       i_ready;
  assign {R} = first ? 1'bx : i_ready;
  wire i_pen = {E} & ~first;
  always @(posedge @CLK@ or @EDGE@)
    if (@RESET@) busy <= 1'b0;
    else busy <= first ? 1'b1 : (acc ? busy : 1'b0);
""")
    out.mkdir(parents=True, exist_ok=True)
    if only:
        modes = {m: v for m, v in modes.items() if m in only}
    for m, (ov, body) in modes.items():
        (out / f"{m}.v").write_text(wrap(src, top, ports, params, ov, body, clk, rst))
    return sorted(modes)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("design")
    ap.add_argument("out")
    ap.add_argument("--max-waits", type=int, default=2)
    ap.add_argument("--src", help="wrap this file (for example a buggy version) instead of the design's own .v")
    ap.add_argument("--modes", help="comma-separated subset of modes")
    a = ap.parse_args()
    print(make(Path(a.design), Path(a.out), a.max_waits, a.src, a.modes.split(",") if a.modes else None))


if __name__ == "__main__":
    main()
