#!/usr/bin/env python3
"""Tests for survivors.py (hard_ab step 5). Runs in the rtl-env image (yosys):

    docker run --rm --network none -v "$PWD":/work:ro -w /work rtl-env python3 -B experiments/hard_ab/test_survivors.py

1. Clusters on a hand-written module whose blocks are known: two always blocks (one with a case), an initial block,
   a two-line assign, a net declaration with "=", an assign inside a labelled generate-for, a function, a module
   instance with a parameter, and a localparam.
2. Every designs_dec04 design: each survivors.txt entry is rebuilt (the count matches), each mutant differs from the
   golden design only inside its edit's lines, each survivor is in exactly one cluster whose lines hold its edit,
   and each diff file is non-empty.
3. Tamper: a survivors.txt entry with one changed character, and a golden.v that is not the design, each stop the
   run with a message and write nothing.
"""

import difflib
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import survivors as sv  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name}{': ' + str(detail) if detail != '' else ''}", flush=True)
    if not ok:
        fails.append(name)


SAMPLE = """module leaf #(parameter W = 4) (input clk, input [W-1:0] a, output [W-1:0] y);
  assign y = a;
endmodule

module top (
  input clk,
  input rst,
  input [3:0] a,
  output reg [3:0] q,
  output [3:0] y,
  output [7:0] z
);
  localparam K = 4'd3;
  reg [3:0] r;
  reg [1:0] st;
  initial begin
    r = 4'd0;
  end
  always @(posedge clk) begin
    if (rst)
      q <= 4'd0;
    else
      q <= a + K;
  end
  always @(posedge clk) begin
    case (st)
      2'd0: st <= 2'd1;
      2'd1: st <= 2'd2;
      default: st <= 2'd0;
    endcase
  end
  assign y = (st == 2'd0) ? a :
             (st == 2'd1) ? ~a : 4'd0;
  wire [3:0] w = a & q;
  genvar g;
  generate
    for (g = 0; g < 2; g = g + 1) begin : g_bits
      assign z[g] = w[g] ^ r[g];
    end
  endgenerate
  function [3:0] inc;
    input [3:0] v;
    begin
      inc = v + 4'd1;
    end
  endfunction
  assign z[7:2] = {2'b0, inc(a)};
  leaf #(.W(4)) u_leaf (
    .clk (clk),
    .a   (a),
    .y   ()
  );
endmodule
"""

# line -> (kind, first line, last line) of the cluster that line's edit belongs to
WANT = {17: ("initial", 16, 18), 22: ("always", 19, 24), 27: ("always", 25, 31), 29: ("always", 25, 31),
        33: ("assign", 32, 33), 34: ("assign", 34, 34), 38: ("assign", 38, 38), 44: ("function", 41, 46),
        47: ("assign", 47, 47), 50: ("instance", 48, 52), 48: ("instance", 48, 52), 13: ("other", 13, 13)}


def t_sample():
    ranges = sv.always_ranges("top.v", SAMPLE)
    survivors = [{"id": f"s{k:02d}", "line": line} for k, line in enumerate(sorted(WANT), 1)]
    cl = sv.clusters(SAMPLE, ranges, survivors)
    got = {}
    for c in cl:
        for sid in c["survivors"]:
            line = next(s["line"] for s in survivors if s["id"] == sid)
            got[line] = (c["kind"], *c["lines"])
    for line in sorted(WANT):
        check(f"sample: line {line} ({SAMPLE.splitlines()[line - 1].strip()[:40]}) is in {WANT[line]}",
              got.get(line) == WANT[line], got.get(line))
    check("sample: lines 27 and 29 (one always block) share a cluster; 33 and 34 do not",
          got[27] == got[29] and got[33] != got[34])


def changed_lines(a, b):
    """Golden line numbers (1-based) that the mutant changes or deletes, and where it inserts."""
    out = set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            out |= set(range(i1 + 1, i2 + 1)) or {i1, i1 + 1}
    return out


def t_designs(out_root):
    seeds = sorted(p.parent.name for p in sv.DESIGNS.glob("*/meta.json"))
    check("designs: 16 designs_dec04 seeds", len(seeds) == 16, len(seeds))
    total = 0
    for seed in seeds:
        sv.run(seed, out_root)
        d = out_root / seed / "survivors"
        rows = json.loads((d / "survivors.json").read_text())
        cl = json.loads((d / "clusters.json").read_text())
        n_logged = len(sv.logged(seed))
        meta = json.loads((sv.DESIGNS / seed / "meta.json").read_text())
        golden = (sv.DESIGNS / seed / f"{meta['top']}.v").read_text()
        gl = golden.splitlines()
        bad_edit, bad_cluster, empty = [], [], []
        member = {}
        for c in cl:
            for sid in c["survivors"]:
                member.setdefault(sid, []).append(c)
        for s in rows["survivors"]:
            src = (d / f"{s['id']}.v").read_text()
            if hashlib.sha256(src.encode()).hexdigest() != s["sha256"]:
                bad_edit.append(f"{s['id']} sha")
            ch = changed_lines(gl, src.splitlines())
            if not ch or not ch <= set(range(s["line"], s["end_line"] + 2)):
                bad_edit.append(f"{s['id']} {sorted(ch)[:5]} not in L{s['line']}-{s['end_line']}")
            cs = member.get(s["id"], [])
            if len(cs) != 1 or not cs[0]["lines"][0] <= s["line"] <= cs[0]["lines"][1] \
                    or cs[0]["cluster"] != s["cluster"]:
                bad_cluster.append(s["id"])
            if not (d / f"{s['id']}.diff").read_text().strip():
                empty.append(s["id"])
        total += len(rows["survivors"])
        check(f"{seed}: {n_logged} logged survivors, {len(rows['survivors'])} rebuilt, each edit inside its lines, "
              f"each in one cluster that holds it, no empty diff",
              n_logged == len(rows["survivors"]) and not bad_edit and not bad_cluster and not empty
              and rows["golden_sha256"] == hashlib.sha256(golden.encode()).hexdigest(),
              f"{bad_edit[:3]} {bad_cluster[:3]} {empty[:3]}")
    print(f"total survivors: {total}")


def t_tamper(tmp):
    seed = "gen_r9_fable"
    fake = tmp / "tasks_gen"
    (fake / seed / "t_x").mkdir(parents=True)
    real = sv.TASKS / seed
    shutil.copy(next(real.glob("t_*/golden.v")), fake / seed / "t_x" / "golden.v")
    text = (real / "survivors.txt").read_text()
    i = text.index("-> ", text.index(f"{seed} ")) + 3
    (fake / seed / "survivors.txt").write_text(text[:i] + ("X" if text[i] != "X" else "Y") + text[i + 1:])
    out = tmp / "out_t1"
    code = run_child(fake, out, seed)
    check("tamper: one changed character in a survivors.txt entry stops the run, nothing written",
          code[0] != 0 and "matches 0 candidates" in code[1] and not out.exists(), code)
    (fake / seed / "survivors.txt").write_text(text)
    g = fake / seed / "t_x" / "golden.v"
    g.write_text(g.read_text() + "\n// not the design\n")
    out = tmp / "out_t2"
    code = run_child(fake, out, seed)
    check("tamper: an installed golden.v that is not the design stops the run, nothing written",
          code[0] != 0 and "is not designs_dec04's" in code[1] and not out.exists(), code)


def run_child(tasks, out, seed):
    prog = (f"import sys; sys.path.insert(0, {str(HERE)!r}); import survivors as sv; from pathlib import Path; "
            f"sv.TASKS = Path({str(tasks)!r}); sv.run({seed!r}, Path({str(out)!r}))")
    p = subprocess.run([sys.executable, "-B", "-c", prog], capture_output=True, text=True, timeout=600)
    return p.returncode, (p.stdout + p.stderr)[-300:]


def main():
    print(f"survivors.py sha256 {hashlib.sha256((HERE / 'survivors.py').read_bytes()).hexdigest()}; "
          f"test_survivors.py sha256 {hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}")
    with tempfile.TemporaryDirectory() as d:
        t_sample()
        t_designs(Path(d) / "out")
        t_tamper(Path(d))
    print("\nALL OK" if not fails else f"\nFAILED: {fails}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
