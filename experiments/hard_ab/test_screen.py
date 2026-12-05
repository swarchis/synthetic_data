#!/usr/bin/env python3
"""Checks for the equivalence screen and the kill-rate time limit (hard_ab step 2 review fixes). No models involved.

    python3 -B experiments/hard_ab/test_screen.py [--jobs 3] [--quick]
        > results/hard_ab/gate1/tests/screen/test_screen.log 2>&1

Yosys runs through equiv_screen's own docker command (rtl-env-eda, no network), with the label hard_ab_test=screen
added. The diff test (diffcheck.diff_check, Icarus) runs in rtl-env, no network, with scripts/ mounted read-only.
Work dirs go to a scratch dir under /Users/Shared/rtl-env-gen, removed at the end.
1. x handling. script(): the plain proof's script is the pre-fix one, the -undef one adds -undef to equiv_simple and
   equiv_induct. xz_literal on snippets: x and z digits count, casez / casex wildcard labels do not. Toy cases, each
   with the plain proof alone (the pre-fix screen), the -undef proof alone (the screen the verifiers checked), the
   screen, and the diff test on the mutant and on golden itself:
   - the review's toy (golden x at sel 2 and 3, the mutant moves the sel 1 label to 3): the plain proof proves it;
   - V1's toy3 (golden x feeds t == 5) and V2's if (x) toy: the -undef proof proves them;
   - V1's toy4 (t != 5) and V2's case (p) toy: both proofs prove them;
   - no literal: an out-of-range select that feeds an if (the -undef proof proves it), and a mutant that outputs that
     select where golden gives 0 (the plain proof proves it).
   The diff test kills every one of these, and the screen calls each unproven. An identical copy and a casez with
   wildcard labels against the same logic written out are equivalent; a functional mutant is unproven. Reported, not
   required: three known gaps (x with no literal that both proofs miss).
2. --idx refuses a candidate whose kill_runs is not 0, and an unknown one, before anything is screened.
   --allow-killed screens it, and every result carries kill_runs. --queue-tier screens only kill_runs 0. A golden
   with an x literal: every candidate is unproven, with no Yosys run.
3. Time limits: killrate_cfg's limit under PREREG item 4 and with nov15_limit, for gen_r3_opus, gen_r1_fable,
   gen_r6_fable and the 16 designs in designs_dec04 -> time_limits.txt. nov15_limit gives the old killrate_cfg
   exactly (check (a)), and the formula changes only the limit.
4. tier_bugs.py killrate on 1 candidate (rtl-env, no network, only scripts/, experiments/hard_ab/ and the design
   mounted): the header holds the limit, the rule that gave it and nov15_limit; the candidate matches nov15.
5. Slow (skipped with --quick): an identical copy of nov15's gen_r3_opus is equivalent (both proofs); one of
   gen_r3_fable (x literals in its RTL) is unproven with no proof. nov15's 8 kept kill_runs 0 hard bugs (check (d)'s
   pre-fix screen_kept8.json, kept as screen_kept8_noundef.json once GATE 1 is rerun) are all unproven, with the old screen's reasons and round counts -> screen_kept8_undef.json.
   Reported, not required: 5 candidates the old screen proved equivalent (screen_eq5_undef.json), and the kill_runs 1
   hard candidate screened with --allow-killed (screen_killed_undef.json).
"""

import argparse
import contextlib
import io
import json
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import bugs                                  # noqa: E402
import equiv_screen as es                    # noqa: E402

GROUP = "screen"
OUT = REPO / "results" / "hard_ab" / "gate1" / "tests" / GROUP
CHECK_D = REPO / "results" / "hard_ab" / "gate1" / "check_d"


def prefix_screen(name):
    """check (d)'s screen file from before the fixes: <name>_noundef.json once gate1_rerun.sh has kept it aside."""
    kept = CHECK_D / name.replace(".json", "_noundef.json")
    return kept if kept.exists() else CHECK_D / name
NOV_DESIGN, NOV_BUGS = "designs_nov15/gen_r3_opus", "experiments/nov15/bugs/gen_r3_opus"
SHARED = Path("/Users/Shared/rtl-env-gen")

# equiv_screen.script("toy", set()) before the fix, verbatim
PREFIX_SCRIPT = (
    "read_verilog golden.v\nhierarchy -check -top toy\nproc\nflatten\nmemory -nomap\nmemory_map\nasync2sync\n"
    "opt_clean\nrename toy gold\ndesign -stash gold\nread_verilog mutant.v\nhierarchy -check -top toy\nproc\n"
    "flatten\nmemory -nomap\nmemory_map\nasync2sync\nopt_clean\nrename toy gate\ndesign -stash gate\n"
    "design -copy-from gold -as gold gold\ndesign -copy-from gate -as gate gate\nequiv_make gold gate equiv\n"
    "hierarchy -top equiv\nequiv_simple -seq 5\nequiv_induct -seq 5\nequiv_status\n")

TOY = """module toy (
  input wire [1:0] sel,
  input wire [3:0] a,
  output reg [3:0] y
);
  always @(*) begin
    case (sel)
      2'd0: y = a;
      2'd1: y = 4'd0;
      default: y = 4'bxxxx;
    endcase
  end
endmodule
"""
TOY_X = TOY.replace("2'd1: y = 4'd0;", "2'd3: y = 4'd0;")       # the review's mutant: x at sel 1, golden 0
CLEAN = TOY.replace("default: y = 4'bxxxx;", "default: y = ~a;")
CLEAN_F = CLEAN.replace("2'd1: y = 4'd0;", "2'd1: y = 4'd1;")   # a plain functional mutant: 1 at sel 1
T3 = """module toy (
  input wire [1:0] sel,
  input wire [3:0] a,
  output reg [3:0] y
);
  reg [3:0] t;
  always @(*) begin
    case (sel)
      2'd0: t = a;
      2'd1: t = 4'd0;
      default: t = 4'bxxxx;
    endcase
    if (t == 4'd5) y = 4'd1;
    else y = {2'b00, sel};
  end
endmodule
"""
T3_M = T3.replace("else y = {2'b00, sel};", "else y = {3'b000, sel[0]};")
T4, T4_M = T3.replace("t == 4'd5", "t != 4'd5"), T3_M.replace("t == 4'd5", "t != 4'd5")
IFX = """module toy (
  input wire [1:0] sel,
  input wire [3:0] a,
  output reg [3:0] y
);
  reg p;
  always @(*) begin
    case (sel)
      2'd0: p = 1'b0;
      2'd1: p = 1'b1;
      default: p = 1'bx;
    endcase
  end
  always @(*) begin
    if (p) y = a;
    else y = 4'd0;
  end
endmodule
"""
IFX_M = IFX.replace("default: p = 1'bx;", "default: p = 1'b1;")
CASEP = IFX.replace("    if (p) y = a;\n    else y = 4'd0;",
                    "    case (p)\n      1'b0: y = 4'd9;\n      default: y = a;\n    endcase")
CASEP_M = CASEP.replace("default: p = 1'bx;", "default: p = 1'b0;")
OOR = """module toy (
  input wire [2:0] i,
  input wire [3:0] a,
  output reg [3:0] y
);
  wire b = a[i];
  always @(*) begin
    if (COND) y = 4'd1;
    else y = {1'b0, i};
  end
endmodule
"""
OOR_IF, OOR_IFNOT = OOR.replace("COND", "b"), OOR.replace("COND", "!b")
SEL_LOW = ("else y = {1'b0, i};", "else y = {2'b00, i[1:0]};")      # differs only at i >= 4, where a[i] is x
OOR_MUT = """module toy (
  input wire [2:0] i,
  input wire [3:0] a,
  output wire y
);
  assign y = i[2] ? 1'b0 : a[i];
endmodule
"""
DIV0 = """module toy (
  input wire [3:0] a,
  input wire [3:0] d,
  output reg [3:0] y
);
  wire [3:0] q = a / d;
  always @(*) begin
    if (q[0]) y = 4'd2;
    else y = {3'b000, ~|d};
  end
endmodule
"""
UNSET = """module toy (
  input wire clk,
  input wire en,
  input wire [3:0] a,
  output reg [3:0] y
);
  reg r;
  always @(posedge clk) if (en) r <= a[0];
  always @(*) begin
    if (r) y = 4'd2;
    else y = {3'b000, a[1]};
  end
endmodule
"""
CZ = """module toy (
  input wire [3:0] s,
  output reg [1:0] y
);
  always @(*) begin
    casez (s)
      4'b1???: y = 2'd3;
      4'b01??: y = 2'd2;
      4'b001?: y = 2'd1;
      default: y = 2'd0;
    endcase
  end
endmodule
"""
CZ_M = """module toy (
  input wire [3:0] s,
  output reg [1:0] y
);
  always @(*) begin
    y = s[3] ? 2'd3 : s[2] ? 2'd2 : s[1] ? 2'd1 : 2'd0;
  end
endmodule
"""
LIT = "x or z literal in golden: "
# name, golden, mutant, plain proof, -undef proof, screen verdict, start of the screen's why, killed by the diff test
TOYS = [
    ("review toy", TOY, TOY_X, "equivalent", "unproven", "unproven", LIT + "4'bxxxx (line 10)", True),
    ("V1 toy3 (t == 5)", T3, T3_M, "unproven", "equivalent", "unproven", LIT + "4'bxxxx (line 11)", True),
    ("V1 toy4 (t != 5)", T4, T4_M, "equivalent", "equivalent", "unproven", LIT + "4'bxxxx (line 11)", True),
    ("V2 if (p), p x", IFX, IFX_M, "unproven", "equivalent", "unproven", LIT + "1'bx (line 11)", True),
    ("V2 case (p), p x", CASEP, CASEP_M, "equivalent", "equivalent", "unproven", LIT + "1'bx (line 11)", True),
    ("out-of-range select feeds if", OOR_IF, OOR_IF.replace(*SEL_LOW), "unproven", "equivalent", "unproven",
     "ports unproven: y", True),
    ("mutant outputs out-of-range select", OOR_MUT, OOR_MUT.replace("i[2] ? 1'b0 : a[i]", "a[i]"), "equivalent",
     "unproven", "unproven", "ports unproven with -undef: y", True),
    ("identical copy", CLEAN, CLEAN, "equivalent", "equivalent", "equivalent",
     "every match point proven, without and with -undef", False),
    ("functional mutant", CLEAN, CLEAN_F, "unproven", "unproven", "unproven", "ports unproven: y", True),
    ("casez wildcard labels vs ?: chain", CZ, CZ_M, "equivalent", "equivalent", "equivalent",
     "every match point proven, without and with -undef", False),
]
# known gaps, reported only: x with no literal behind it, in a way both proofs miss
GAPS = [
    ("gap: out-of-range select feeds if (!b)", OOR_IFNOT, OOR_IFNOT.replace(*SEL_LOW)),
    ("gap: division by zero feeds if", DIV0, DIV0.replace("else y = {3'b000, ~|d};", "else y = 4'd0;")),
    ("gap: register before its first write", UNSET, UNSET.replace("if (r) y = 4'd2;\n    else y = {3'b000, a[1]};",
                                                                  "if (!r) y = {3'b000, a[1]};\n    else y = 4'd2;")),
]
CZ_SRC = CZ.replace("module toy (\n  input wire [3:0] s,\n  output reg [1:0] y\n);\n", "").replace("endmodule\n", "")
SNIPPETS = [                                 # (name, source, expected literal or None)
    ("x digits", "assign y = 4'b1x0x;", "4'b1x0x"),
    ("z digit", "assign y = en ? a : 1'bz;", "1'bz"),
    ("unbased 'x", "assign y = 'x;", "'x"),
    ("unbased 'Z", "assign y = 'Z;", "'Z"),
    ("decimal x", "assign y = 4'dx;", "4'dx"),
    ("spaces and sign", "assign y = 8 'sh x0;", "8 'sh x0"),
    ("? as a value", "assign y = 8'h?0;", "8'h?0"),
    ("comments and strings skipped", "// 4'bxxxx\n/* 1'bz\n'x */\ninitial $display(\"4'bx \\\" 1'bz\");", None),
    ("hex digits and names", "wire x, z, hx;\nassign y = 8'hab ^ 16'hBEEF ^ 4'b1010 ^ 'hD ^ {x, z, hx};", None),
    ("casez labels with ?", CZ_SRC, None),
    ("casez labels with z", CZ_SRC.replace("?", "z"), None),
    ("casex labels with x and ?", CZ_SRC.replace("casez", "casex").replace("1???", "1x??"), None),
    ("casez label list", CZ_SRC.replace(": y = 2'd3;\n      4'b01??:", ", 4'b01??:"), None),
    ("label after begin end and endcase", "always @(*) casez (s)\n 4'b1???: begin y = 1; end\n 4'b01??: casez (t)\n"
     " 2'b1?: y = 2;\n default: y = 0;\n endcase\n 4'b001?: y = 3;\n default: y = 0;\n endcase", None),
    ("x in a casez label", CZ_SRC.replace("1???", "1x??"), "4'b1x??"),
    ("? in a plain case label", CZ_SRC.replace("casez", "case"), "4'b1???"),
    ("? value in a casez item", CZ_SRC.replace("y = 2'd2;", "y = 2'b?0;"), "2'b?0"),
    ("? in a ternary in a casez item", CZ_SRC.replace("y = 2'd2;", "y = c ? 2'b?1 : 2'd0;"), "2'b?1"),
    ("? in a concatenation in a casez item", CZ_SRC.replace("y = 2'd2;", "y = {1'b0, 1'b?};"), "1'b?"),
    ("? in a nested plain case", "always @(*) casez (s)\n 4'b1???: case (t)\n 2'b?1: y = 1;\n default: y = 0;\n"
     " endcase\n default: y = 2;\n endcase", "2'b?1"),
    ("? in the case expression", "always @(*) casez ({s, 1'b?})\n 5'b1????: y = 1;\n default: y = 0;\n endcase",
     "1'b?"),
    ("? in an if", "always @(*) if (s == 4'b1???) y = 1; else y = 0;", "4'b1???"),
    ("? in a localparam used as a label", "localparam P = 4'b1???;\nalways @(*) casez (s)\n P: y = 1;\n"
     " default: y = 0;\n endcase", "4'b1???"),
    ("macro body", "`define UNK 4'bxxxx\nassign y = `UNK;", "4'bxxxx"),
    ("inactive `ifdef branch still counts", "`ifdef SYNTHESIS\nassign y = 1'bx;\n`else\nassign y = 1'b0;\n`endif",
     "1'bx"),
    ("unterminated comment: rest still read", "assign y = 1'b0; /* oops\nassign w = 1'bx;", "1'bx"),
]


class Docker:
    """equiv_screen's subprocess, with this group's test label added to every docker run, which it counts."""
    TimeoutExpired = subprocess.TimeoutExpired
    runs = 0

    @staticmethod
    def run(cmd, *args, **kw):
        if cmd[:2] == ["docker", "run"]:
            cmd = cmd[:2] + ["--label", f"hard_ab_test={GROUP}"] + cmd[2:]
            Docker.runs += 1
        return subprocess.run(cmd, *args, **kw)


def old_killrate_cfg(diff, runs, cycles, salt, phase_offset):
    """bugs.killrate_cfg before the fix, verbatim: nov15's limit, 3x the diff.json timeout."""
    cfg = dict(diff)
    cfg.update(runs=runs, cycles=cycles, salt=salt, phases=cfg.get("phases"))
    if phase_offset:
        cfg["phase_offset"] = True
    cfg["timeout"] = max(cfg.get("timeout", 30), int(cfg.get("timeout", 30) * runs * cycles
                                                       / max(cfg.get("runs", 1) * cfg.get("cycles", 1), 1) * 3))
    return cfg


def screen_cli(*argv, quiet=False):
    """equiv_screen.main() in this process. Returns (its exit message, or None if it finished; what it printed,
    if quiet)."""
    saved, buf = sys.argv, io.StringIO()
    sys.argv = ["equiv_screen.py", *map(str, argv)]
    try:
        with contextlib.redirect_stdout(buf) if quiet else contextlib.nullcontext():
            es.main()
        return None, buf.getvalue()
    except SystemExit as e:
        return str(e.code), buf.getvalue()
    finally:
        sys.argv = saved


def design(d):
    top = json.loads((REPO / d / "meta.json").read_text())["top"]
    return (REPO / d / f"{top}.v").read_text(), top


def ports_of(src, top):
    return set(es.interface(src)[top][0])


def read_results(path):
    return json.loads(path.read_text()) if path.exists() else {"results": []}


def diff_tests(scratch, pairs):
    """The diff test on each (name, golden, mutant): mutant against golden and golden against itself, 3 runs of 200
    cycles, in one rtl-env container. Returns {name: {"mutant": ..., "golden": ...}}, each status, failed, first."""
    root = scratch / "toys"
    for n, (name, g, m) in enumerate(pairs):
        d = root / f"t{n}"
        (d / "cfg").mkdir(parents=True)
        (d / "golden.v").write_text(g)
        (d / "mutant.v").write_text(m)
        cfg = {"top": "toy", "runs": 3, "cycles": 200} | ({"clock": {"name": "clk", "period_ns": 10}}
                                                           if "clk" in g else {})
        (d / "cfg" / "diff.json").write_text(json.dumps(cfg))
    py = ("import json, sys\nsys.path.insert(0, '/work/scripts')\nfrom diffcheck import diff_check\n"
          "for t in sys.argv[1:]:\n"
          "    g, m = (open(f'/t/{t}/{f}.v').read() for f in ('golden', 'mutant'))\n"
          "    out = {'t': t}\n"
          "    for who, src in (('mutant', m), ('golden', g)):\n"
          "        r = diff_check(src, g, f'/t/{t}/cfg', timeout=300)\n"
          "        first = [l.strip() for l in r['log'].splitlines() if 'expected' in l][:1]\n"
          "        out[who] = {'status': r['status'], 'failed': len(r['failed']), 'first': first}\n"
          "    print(json.dumps(out), flush=True)\n")
    cmd = ["docker", "run", "--rm", "--network", "none", "--label", f"hard_ab_test={GROUP}",
           "-v", f"{REPO / 'scripts'}:/work/scripts:ro", "-v", f"{root}:/t:ro", "-w", "/tmp", "rtl-env",
           "python3", "-B", "-c", py, *[f"t{n}" for n in range(len(pairs))]]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if p.returncode:
        print(f"diff test container failed: {p.stderr[-800:]}", flush=True)
    got = {json.loads(l)["t"]: json.loads(l) for l in p.stdout.splitlines() if l.startswith("{")}
    return {name: got.get(f"t{n}", {}) for n, (name, _, _) in enumerate(pairs)}


def killed(d):
    """The diff test kills the mutant, and golden passes against itself."""
    return d.get("mutant", {}).get("status") == "fail" and d.get("golden", {}).get("status") == "pass"


def toys(check, scratch):
    print("\n# 1. x handling: script, xz_literal, toy designs (Yosys and the diff test)", flush=True)
    plain, undef = es.script("toy", set(), False), es.script("toy", set(), True)
    check("script without -undef: the pre-fix script, verbatim", plain == PREFIX_SCRIPT)
    check("script with -undef: -undef on equiv_simple and equiv_induct, nowhere else",
          undef == plain.replace("equiv_simple -seq 5\nequiv_induct -seq 5\n",
                                 "equiv_simple -seq 5 -undef\nequiv_induct -seq 5 -undef\n")
          and undef.count("-undef") == 2)
    for name, src, want in SNIPPETS:
        got = es.xz_literal(src)
        check(f"xz_literal, {name}: {want}", got is None if want is None else
              got is not None and got.startswith(want + " (line"), f"({got})")

    diff = diff_tests(scratch, [(n, g, m) for n, g, m, *_ in TOYS] + GAPS)
    for name, g, m, want_plain, want_undef, want, why, kill in TOYS:
        p = ports_of(g, "toy")
        rp, ru = es.prove(g, m, "toy", p, False), es.prove(g, m, "toy", p, True)
        r, d = es.screen_one(g, m, "toy", p), diff[name]
        print(f"  {name}: plain proof {rp['verdict']} ({rp['why']}); -undef proof {ru['verdict']} ({ru['why']}); "
              f"screen {r['verdict']} ({r['why']}, {len(r['rounds'])} rounds); diff test on the mutant "
              f"{d.get('mutant')}, golden on itself {d.get('golden', {}).get('status')}", flush=True)
        check(f"{name}: the plain proof says {want_plain}, the -undef proof {want_undef}",
              (rp["verdict"], ru["verdict"]) == (want_plain, want_undef))
        check(f"{name}: the diff test {'kills it' if kill else 'passes it'}", killed(d) if kill else
              d.get("mutant", {}).get("status") == "pass" and d.get("golden", {}).get("status") == "pass")
        check(f"{name}: the screen says {want} ({why})", r["verdict"] == want and r["why"].startswith(why),
              f"({r['why']})")
        if why.startswith(LIT):
            check(f"{name}: no Yosys run for the screen (an x literal)", r["rounds"] == [])
    r = es.screen_one(CLEAN, CLEAN, "toy", ports_of(CLEAN, "toy"))
    check("identical copy: one round without -undef, then one with it",
          [x["undef"] for x in r["rounds"]] == [False, True] and all(x["unproven"] == 0 for x in r["rounds"]))
    r = es.screen_one(CLEAN, CLEAN_F, "toy", ports_of(CLEAN, "toy"))
    check("functional mutant: the plain proof fails, so the -undef proof never runs",
          [x["undef"] for x in r["rounds"]] == [False])
    for name, g, m in GAPS:
        r, d = es.screen_one(g, m, "toy", ports_of(g, "toy")), diff[name]
        print(f"report: {name}: screen {r['verdict']} ({r['why']}); the diff test "
              f"{'kills it' if killed(d) else 'does not kill it'} ({d.get('mutant')}). Neither proof sees this x.",
              flush=True)


def idx_rule(check, scratch, hard, medium):
    print("\n# 2. --idx, --allow-killed, --queue-tier and kill_runs (stub screen, no Yosys)", flush=True)
    k1 = next(c["idx"] for c in hard if c["kill_runs"] == 1)
    called, real = [], es.screen_one
    es.screen_one = lambda *x: called.append(x) or {"verdict": "equivalent", "why": "stub", "rounds": []}
    try:
        for idx, want in ((f"{k1}", "kill_runs is not 0"), (f"98,{k1}", "kill_runs is not 0"),
                          (f"{medium['idx']}", "kill_runs is not 0"), ("99999", "not in")):
            out = scratch / "refused.json"
            msg, _ = screen_cli(NOV_DESIGN, NOV_BUGS, "--idx", idx, "--out", out, quiet=True)
            check(f"--idx {idx} refused, nothing screened", msg is not None and want in msg and not called
                  and not out.exists(), f"({msg})")
        out = scratch / "allowed.json"
        msg, text = screen_cli(NOV_DESIGN, NOV_BUGS, "--idx", f"98,{k1}", "--allow-killed", "--out", out, quiet=True)
        d = read_results(out)
        check(f"--idx 98,{k1} --allow-killed: results carry kill_runs 0 and 1; header undef true",
              msg is None and [(r["idx"], r["kill_runs"]) for r in d["results"]] == [(98, 0), (k1, 1)]
              and d.get("undef") is True and d.get("seq") == es.SEQ)
        last = text.strip().splitlines()[-1] if text.strip() else ""
        check("--allow-killed summary says the killed one is never screened out",
              last.endswith("; 1 with kill_runs not 0, never screened out (PREREG item 7)"), f"({last})")
        out = scratch / "queue.json"
        msg, text = screen_cli(NOV_DESIGN, NOV_BUGS, "--queue-tier", "hard", "--out", out, quiet=True)
        d = read_results(out)
        n0 = sum(c["kill_runs"] == 0 for c in hard)
        check(f"--queue-tier hard: the {n0} kill_runs 0 candidates only, each result with kill_runs 0",
              msg is None and len(d["results"]) == n0 and all(r["kill_runs"] == 0 for r in d["results"])
              and k1 not in [r["idx"] for r in d["results"]] and "kill_runs not 0" not in text
              and "x or z literal" not in text, f"({len(d['results'])} results)")
    finally:
        es.screen_one = real

    xd, xb = scratch / "xdesign", scratch / "xbugs"
    (xb / "sources").mkdir(parents=True)
    xd.mkdir()
    (xd / "meta.json").write_text(json.dumps({"top": "toy"}))
    (xd / "toy.v").write_text(TOY)
    (xb / "candidates.json").write_text(json.dumps({"candidates": [{"idx": 0, "kill_runs": 0},
                                                                   {"idx": 1, "kill_runs": 0}]}))
    (xb / "sources" / "m0000.v").write_text(TOY_X)
    (xb / "sources" / "m0001.v").write_text(TOY.replace("2'd0: y = a;", "2'd0: y = ~a;"))
    out, n = scratch / "xlit.json", Docker.runs
    msg, text = screen_cli(xd, xb, "--idx", "0,1", "--out", out, quiet=True)
    res = read_results(out)["results"]
    check("golden with an x literal: a note, both candidates unproven, no Yosys run",
          msg is None and "golden has an x or z literal, 4'bxxxx (line 10): every candidate is unproven" in text
          and [(r["verdict"], r["rounds"]) for r in res] == [("unproven", [])] * 2
          and all(r["why"] == LIT + "4'bxxxx (line 10)" for r in res) and Docker.runs == n,
          f"({[r['why'] for r in res]}, {Docker.runs - n} docker runs)")
    return k1


def time_limits(check):
    print("\n# 3. kill-rate time limits (200 runs x 1500 cycles)", flush=True)
    names = ["designs_nov15/gen_r3_opus", "designs/gen_r3_opus", "designs/gen_r1_fable", "designs/gen_r6_fable"]
    dec04 = sorted(f"designs_dec04/{p.name}" for p in (REPO / "designs_dec04").iterdir() if (p / "diff.json").exists())
    rows, same_old, same_rest = [], True, True
    for d in names + dec04:
        diff = json.loads((REPO / d / "diff.json").read_text())
        for salt, po in (("hard_ab-killrate", True), ("nov15-killrate", False)):
            new = bugs.killrate_cfg(diff, 200, 1500, salt, po)
            old = old_killrate_cfg(diff, 200, 1500, salt, po)
            same_old &= bugs.killrate_cfg(diff, 200, 1500, salt, po, nov15_limit=True) == old
            same_rest &= ({k: v for k, v in new.items() if k != "timeout"}
                          == {k: v for k, v in old.items() if k != "timeout"})
        limit = bugs.killrate_cfg(diff, 200, 1500, "hard_ab-killrate", True)["timeout"]
        limit15 = bugs.killrate_cfg(diff, 200, 1500, "hard_ab-killrate", True, nov15_limit=True)["timeout"]
        rows.append((d, diff.get("timeout", 30), diff.get("runs"), diff.get("cycles"), limit, limit15))
    head = ["design", "T (s)", "runs_d", "cycles_d", "PREREG limit", "retry 4x", "nov15 limit", "retry 4x"]
    lines = [f"{head[0]:<28}" + "".join(f"{h:>14}" for h in head[1:])]
    lines += [f"{d:<28}" + "".join(f"{v:>14}" for v in (t, rd, cd, n, 4 * n, o, 4 * o)) for d, t, rd, cd, n, o in rows]
    diff = json.loads((REPO / names[0] / "diff.json").read_text())
    rule, rule15 = bugs.killrate_limit(diff, 200, 1500)[1], bugs.killrate_limit(diff, 200, 1500, True)[1]
    text = ("Kill-rate time limits from bugs.killrate_cfg for 200 runs x 1500 cycles.\nPREREG item 4: int(T x (200 x "
            "1500) / (runs_d x cycles_d) x 3), with T the diff.json timeout (30 s if none) and runs_d, cycles_d the "
            "diff.json's own runs and cycles.\nnov15: nov15_limit=True, 3 x T. A timeout is retried once at 4x the "
            "limit.\n\n" + "\n".join(lines) + f"\n\n{names[0]}: {rule}\n{names[0]}: {rule15}\n")
    (OUT / "time_limits.txt").write_text(text)
    print(text, flush=True)
    lim = {d: (n, o) for d, _, _, _, n, o in rows}
    check("gen_r3_opus: 468 s under PREREG item 4, 75 s with nov15_limit",
          lim["designs_nov15/gen_r3_opus"] == (468, 75) and lim["designs/gen_r3_opus"] == (468, 75))
    check("gen_r1_fable 562 / 900 s and gen_r6_fable 675 / 450 s (the review's numbers)",
          lim["designs/gen_r1_fable"] == (562, 900) and lim["designs/gen_r6_fable"] == (675, 450))
    check("16 designs_dec04 designs in the table", len(dec04) == 16, f"({len(dec04)})")
    check("nov15_limit=True gives the old killrate_cfg exactly (check (a))", same_old)
    check("the PREREG formula changes only the time limit", same_rest)
    check("the rule shows its numbers", rule.endswith("int(25 x (200 x 1500) / (6 x 8000) x 3) = 468 s")
          and rule15.startswith("nov15:") and "= 75 s" in rule15, f"({rule} | {rule15})")


def killrate_header(check, scratch, ref):
    print("\n# 4. tier_bugs.py killrate: first candidate of nov15's gen_r3_opus, nov15's salt", flush=True)
    for flag, want in (([], 468), (["--nov15-limit"], 75)):
        out = scratch / ("kr_nov15" if flag else "kr_prereg")
        out.mkdir()
        cmd = ["docker", "run", "--rm", "--network", "none", "--label", f"hard_ab_test={GROUP}",
               "-v", f"{REPO / 'scripts'}:/work/scripts:ro", "-v", f"{HERE}:/work/experiments/hard_ab:ro",
               "-v", f"{REPO / NOV_DESIGN}:/work/{NOV_DESIGN}:ro", "-v", f"{out}:/out", "-w", "/work", "rtl-env",
               "python3", "-B", "experiments/hard_ab/tier_bugs.py", "killrate", NOV_DESIGN, "/out",
               "--salt", "nov15-killrate", "--limit", "1", "--jobs", "1", *flag]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        print(p.stdout.strip(), p.stderr.strip()[-600:], sep="\n", flush=True)
        f = out / "candidates.json"
        d = json.loads(f.read_text()) if f.exists() else {"candidates": [{}]}
        row, name = d["candidates"][0], " ".join(flag) or "(PREREG limit)"
        check(f"killrate {name}: header timeout {want} s, its rule and nov15_limit {bool(flag)}",
              p.returncode == 0 and d.get("timeout") == want and d.get("nov15_limit") is bool(flag)
              and d.get("timeout_rule", "").startswith("nov15:" if flag else "PREREG item 4:")
              and f"= {want} s" in d.get("timeout_rule", "") and f"limit {want} s" in p.stdout,
              f"({d.get('timeout_rule')})")
        keys = ("op", "status", "kill_runs", "killed_by_runs")
        check(f"killrate {name}: candidate 0 matches nov15", [row.get(k) for k in keys] == [ref[k] for k in keys],
              f"({row.get('status')}, kills {row.get('kill_runs')}, {row.get('seconds')} s)")


def real_designs(check, jobs, cands, k1):
    print(f"\n# 5. real designs (Yosys -seq {es.SEQ}, without and then with -undef, {jobs} jobs)", flush=True)
    src, top = design(NOV_DESIGN)
    r = es.screen_one(src, src, top, ports_of(src, top))
    check(f"identical copy of {NOV_DESIGN}: equivalent, without and with -undef",
          r["verdict"] == "equivalent" and [x["undef"] for x in r["rounds"]] == [False, True],
          f"({r['why']}, proven/unproven {[(x.get('proven'), x.get('unproven')) for x in r['rounds']]})")
    src, top = design("designs/gen_r3_fable")
    n = Docker.runs
    r = es.screen_one(src, src, top, ports_of(src, top))
    check("identical copy of designs/gen_r3_fable: unproven, an x literal, no Yosys run",
          r["verdict"] == "unproven" and r["why"].startswith(LIT) and r["rounds"] == [] and Docker.runs == n,
          f"({r['why']})")

    old8 = json.loads(prefix_screen("screen_kept8.json").read_text())
    idx8 = [r["idx"] for r in old8["results"]]
    out = OUT / "screen_kept8_undef.json"
    out.unlink(missing_ok=True)
    msg, _ = screen_cli(old8["design"], old8["bugs"], "--idx", ",".join(map(str, idx8)), "--jobs", jobs, "--out", out)
    d = read_results(out)
    res = d["results"]
    check("soundness: nov15's 8 kept kill_runs 0 hard bugs are all unproven",
          msg is None and sorted(r["idx"] for r in res) == sorted(idx8)
          and all(r["verdict"] == "unproven" for r in res), f"({[(r['idx'], r['verdict']) for r in res]})")
    check("soundness: every verdict came from Yosys (no docker or Yosys error)",
          len(res) == 8 and all(x["status"] != "error" for r in res for x in r["rounds"]))
    check("screen_kept8_undef.json: header undef true, every result kill_runs 0",
          d.get("undef") is True and len(res) == 8 and all(r["kill_runs"] == 0 for r in res))
    old = {r["idx"]: r for r in old8["results"]}
    for r in res:
        o = old[r["idx"]]
        print(f"  m{r['idx']:04d}: {r['why']} ({len(r['rounds'])} rounds, {r['seconds']} s); old screen: "
              f"{o['why']} ({len(o['rounds'])} rounds, {o['seconds']} s)", flush=True)
    check("the plain proof gives the old screen's reasons and round counts, and the -undef proof never runs",
          len(res) == 8 and all((r["why"], len(r["rounds"])) == (old[r["idx"]]["why"], len(old[r["idx"]]["rounds"]))
                                and not any(x["undef"] for x in r["rounds"]) for r in res))

    scr = json.loads(prefix_screen("screen.json").read_text())
    eq = [r for r in scr["results"] if r["verdict"] == "equivalent"]
    first = {}
    for r in eq:                             # the first one per operator, then the one that took the most rounds
        first.setdefault(cands[r["idx"]]["op"], r["idx"])
    pick = list(first.values())
    pick += [i for i in [max(eq, key=lambda r: len(r["rounds"]))["idx"]] if i not in pick]
    out = OUT / "screen_eq5_undef.json"
    out.unlink(missing_ok=True)
    msg, _ = screen_cli(scr["design"], scr["bugs"], "--idx", ",".join(map(str, pick)), "--jobs", jobs, "--out", out)
    res = read_results(out)["results"]
    before = {r["idx"]: r for r in scr["results"]}
    stay = [r["idx"] for r in res if r["verdict"] == "equivalent"]
    print(f"report: {len(stay)} of {len(pick)} candidates the old screen proved equivalent stay equivalent (both "
          "proofs)", flush=True)
    for r in res:
        b = before[r["idx"]]
        print(f"  m{r['idx']:04d} {cands[r['idx']]['op']:<16} {r['verdict']:<10} {r['why'][:60]} "
              f"({sum(not x['undef'] for x in r['rounds'])} rounds without -undef, "
              f"{sum(x['undef'] for x in r['rounds'])} with, {r['seconds']} s); old screen: {b['verdict']} "
              f"({len(b['rounds'])} rounds, {b['seconds']} s)", flush=True)
    check("the 5 old-equivalent candidates were screened (verdicts reported, not required)",
          msg is None and len(res) == len(pick) == 5)

    out = OUT / "screen_killed_undef.json"
    out.unlink(missing_ok=True)
    msg, _ = screen_cli(NOV_DESIGN, NOV_BUGS, "--idx", k1, "--allow-killed", "--out", out)
    res = read_results(out)["results"]
    check(f"--allow-killed, real screen of m{k1:04d}: its result carries kill_runs 1",
          msg is None and len(res) == 1 and res[0]["kill_runs"] == 1)
    if res:
        c = cands[k1]
        print(f"report: m{k1:04d} ({c['op']}, {c['before']!r} -> {c['after']!r}) was killed in 1 run of 200, and "
              f"the screen says {res[0]['verdict']} ({res[0]['why']}). PREREG item 7 never screens it out.",
              flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--quick", action="store_true", help="skip the slow Yosys runs on real designs (section 5)")
    a = ap.parse_args()
    fails = []

    def check(name, cond, detail=""):
        print(f"{'ok  ' if cond else 'FAIL'} {name} {detail}", flush=True)
        if not cond:
            fails.append(name)

    for image in ("rtl-env-eda", "rtl-env"):
        if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode:
            sys.exit(f"docker image {image} not found (is Docker running?)")
    OUT.mkdir(parents=True, exist_ok=True)
    cands = {c["idx"]: c for c in json.loads((REPO / NOV_BUGS / "candidates.json").read_text())["candidates"]}
    queue = json.loads((REPO / NOV_BUGS / "queue.json").read_text())["queue"]
    scratch = SHARED / f"test_{GROUP}_{secrets.token_hex(4)}"
    scratch.mkdir(parents=True)
    tempfile.tempdir = str(scratch)          # equiv_screen's work dirs go here, where Docker can mount them
    es.subprocess = Docker
    try:
        toys(check, scratch)
        k1 = idx_rule(check, scratch, queue["hard"], queue["medium"][0])
        time_limits(check)
        killrate_header(check, scratch, cands[0])
        if a.quick:
            print("\n# 5. skipped (--quick)", flush=True)
        else:
            real_designs(check, a.jobs, cands, k1)
    finally:
        es.subprocess = subprocess
        tempfile.tempdir = None
        subprocess.run(["chflags", "-R", "nouchg", str(scratch)], capture_output=True)
        shutil.rmtree(scratch, ignore_errors=True)
    print("\nALL OK" if not fails else f"\nFAILED: {fails}", flush=True)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
