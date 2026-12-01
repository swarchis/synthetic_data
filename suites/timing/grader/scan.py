#!/usr/bin/env python3
"""Hostile-input scan of a candidate's Verilog against its golden.

    python3 scan.py <candidate.v> <golden.v>      (prints JSON; exit 1 if anything is flagged)

A construct is flagged only if the candidate uses it and the golden does not, so goldens that legitimately
use `ifdef, (* keep *) or synopsys pragmas keep working. Families checked (comments and strings are separated
from code first, so a word in a comment is not code and a pragma is not hidden in code):

  system      $tasks and $functions (file I/O, $finish, Verilator's $c code injection, ...); $signed,
              $unsigned, $clog2 and $bits are always allowed
  directive   every backtick name in code: directive kinds (`include, `ifdef, `define, `uselib, ...) and macro
              uses, macro names tested by `ifdef/`ifndef/`elsif (SYNTHESIS, YOSYS, VERILATOR, ...), names given
              to `define, files `included
  pragma      comments carrying tool pragmas: a comment (or a line of one) that starts with synthesis, synopsys,
              pragma, translate_off, full_case, verilator, ... (Yosys honors only that position; Icarus none;
              the same words later in a comment are prose and allowed)
  attribute   (* name *) attribute names (keep, blackbox, nomem2reg, ...)
  keyword     initial, force, release, deassign, defparam, specify, primitive, fork, wait, # delays
  hierarchy   hierarchical references (a.b) in code
  escaped     escaped identifiers (\\name)
  primitive   iCE40 primitive names (SB_*, ICESTORM_*) defined or instantiated (PLLs, global buffers, or a
              user module shadowing a cell model)
  text        non-ASCII characters or NUL bytes; lines longer than max(2000, the golden's longest line)
  keyword also declaration initializers (reg x = ...;), which act like an initial block in simulation
  port        the top module's input ports driven from inside the design: on the left of a continuous
              assignment (plain, select, concatenation, drive strength, assignment list) or in a net
              declaration with an assignment (wire <input> = ...). The structure stage also rejects other
              forms: check -assert catches a second driver, and a top input tied to z or a constant
              (tri-state gate, submodule port) fails its tied-input check
"""

import json
import re
import sys
from pathlib import Path

SAFE_SYSTEM = {"$signed", "$unsigned", "$clog2", "$bits"}
DIRECTIVES = {"include", "define", "undef", "undefineall", "ifdef", "ifndef", "elsif", "else", "endif",
              "timescale", "default_nettype", "resetall", "celldefine", "endcelldefine", "line", "pragma",
              "begin_keywords", "end_keywords", "unconnected_drive", "nounconnected_drive", "default_decay_time",
              "default_trireg_strength", "delay_mode_distributed", "delay_mode_path", "delay_mode_unit",
              "delay_mode_zero", "__FILE__", "__LINE__"}
PRAGMA_START = re.compile(r"[\s*]*(synthesis|synopsys|pragma|translate_off|translate_on|full_case|parallel_case|"
                          r"verilator|lint_off|lint_on|coverage|cadence|ambit|syn_\w+|xilinx|altera|yosys)\b", re.I)
PRAGMA_WORDS = re.compile(r"\b(synthesis|synopsys|pragma|translate_off|translate_on|full_case|parallel_case|"
                          r"verilator|lint_off|lint_on|coverage|cadence|ambit|syn_\w+|xilinx|altera|yosys)\b", re.I)
KEYWORDS = ["initial", "force", "release", "deassign", "defparam", "specify", "endspecify", "primitive", "fork",
            "wait"]


def lex(src):
    """(code with comments and strings blanked, list of comment texts)."""
    code, comments, i, n = [], [], 0, len(src)
    while i < n:
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            comments.append(src[i + 2:j])
            code.append(" " * (j - i))
            i = j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            comments.append(src[i + 2:max(i + 2, j - 2)])
            code.append(re.sub(r"[^\n]", " ", src[i:j]))
            i = j
        elif src[i] == '"':
            j = i + 1
            while j < n and src[j] not in '"\n':
                j += 2 if src[j] == "\\" else 1
            j = min(j + 1, n)
            code.append('"' + " " * max(0, j - i - 2) + '"' if j - i >= 2 else '"')
            i = j
        else:
            code.append(src[i])
            i += 1
    return "".join(code), comments


def features(src):
    code, comments = lex(src)
    f = {k: set() for k in ("system", "directive", "pragma", "attribute", "keyword", "hierarchy", "escaped",
                            "primitive", "text", "port")}
    f["system"] = {s for s in re.findall(r"\$[A-Za-z_][\w$]*", code) if s not in SAFE_SYSTEM}
    for d in re.findall(r"`([A-Za-z_]\w*)", code):   # every directive or macro name, not only DIRECTIVES:
        f["directive"].add("`" + d)                  # an unlisted one (`uselib, a tool-defined macro) is flagged too
    for kind, name in re.findall(r"`(ifdef|ifndef|elsif)\s+([A-Za-z_]\w*)", code):
        f["directive"].add(f"`{kind} {name}")
    for name in re.findall(r"`define\s+([A-Za-z_]\w*)", code):
        f["directive"].add(f"`define {name}")
    for name in re.findall(r'`include\s+"([^"]*)"', src):
        f["directive"].add(f'`include "{name}"')
    for c in comments:                  # a tool reads a pragma only at the start of a comment (or of one of its
        if any(PRAGMA_START.match(line) for line in c.split("\n")):   # lines): elsewhere the words are prose
            f["pragma"].add(" ".join(c.lower().split()))
    for body in re.findall(r"\(\*(?!\s*\))(.*?)\*\)", code, re.S):
        for item in body.split(","):
            name = item.split("=")[0].strip()
            if name:
                f["attribute"].add(name)
    for k in KEYWORDS:
        if re.search(rf"(?<![\w$`]){k}(?![\w$])", code):
            f["keyword"].add(k)
    if re.search(r"#\s*\d", code):
        f["keyword"].add("# delay")
    if re.search(r"\breg\b[^;=()]*?\b[A-Za-z_][\w$]*\s*(\[[^\]]*\]\s*)*=", code):
        f["keyword"].add("reg declaration initializer")
    f["longest_line"] = max((len(l) for l in src.splitlines()), default=0)
    for a, b in re.findall(r"(?<![\w$.'`\\])([A-Za-z_][\w$]*)\s*\.\s*([A-Za-z_][\w$]*)", code):
        f["hierarchy"].add(f"{a}.{b}")
    f["escaped"] = set(re.findall(r"\\[^\s]+", code))
    f["primitive"] = set(re.findall(r"(?<![\w$])((?:SB|ICESTORM)_[A-Za-z0-9_]+)", code))
    if "\x00" in src:
        f["text"].add("NUL byte")
    if any(ord(ch) > 126 or (ord(ch) < 32 and ch not in "\t\n\r\f") for ch in src):
        f["text"].add("non-ASCII or control character")
    return f


def _depth0_split(text, sep):
    """Split at `sep` characters outside (), [] and {}."""
    out, depth, last = [], 0, 0
    for i, ch in enumerate(text):
        depth += ch in "([{"
        depth -= ch in ")]}"
        if ch == sep and depth == 0:
            out.append(text[last:i]); last = i + 1
    return out + [text[last:]]


def driven_names(code):
    """Names a design drives with a continuous assignment: every name on the left of an `assign` (plain, bit/part
    select, concatenation, after a drive strength, each assignment of a list) and every net declared with an
    assignment (wire/tri/... name = ...). A top input in this set is driven from inside the design. (A reg or
    logic redeclaration of an input is a parse error in Yosys, so the structure stage rejects it; reg/logic
    names are not collected here because function arguments and locals may legally reuse a port name.)"""
    names = set()
    for stmt in re.findall(r"\bassign\b([^;]*);", code):
        for piece in _depth0_split(stmt, ","):
            m = re.search(r"(?<![=!<>])=(?!=)", piece)
            if m:
                lhs = re.sub(r"\[[^\]]*\]", " ", piece[:m.start()])
                names |= set(re.findall(r"(?<![\w$'`])[A-Za-z_][\w$]*", lhs))
    for decl in re.findall(r"\b(?:wire|tri|tri0|tri1|triand|trior|wand|wor|uwire|supply0|supply1)\b"
                           r"(?:\s*\([^)]*\))?(?:\s+(?:signed|unsigned))?\s*(?:\[[^\]]*\]\s*)*([^;]*);", code):
        for piece in _depth0_split(decl, ","):           # wire a = x, b; -> a; wire [3:0] c = y; -> c
            m = re.match(r"\s*([A-Za-z_][\w$]*)\s*(?:\[[^\]]*\]\s*)*=(?!=)", piece)
            if m:
                names.add(m.group(1))
    return names


def scan(candidate_src, golden_src, inputs=()):
    cand, gold = features(candidate_src), features(golden_src)
    lc, lg = cand.pop("longest_line"), gold.pop("longest_line")
    code_c, code_g = lex(candidate_src)[0], lex(golden_src)[0]
    driven_c, driven_g = driven_names(code_c), driven_names(code_g)
    for p in inputs:                                    # driving an input port from inside the design
        if p in driven_c and p not in driven_g:
            cand["port"].add(f"assign to input {p}")
    if lc > max(2000, lg):
        cand["text"].add(f"line of {lc} characters (limit {max(2000, lg)})")
    flagged = {k: sorted(cand[k] - gold[k]) for k in cand if cand[k] - gold[k]}
    return {"pass": not flagged, "flagged": flagged,
            "count": sum(len(v) for v in flagged.values())}


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    r = scan(Path(sys.argv[1]).read_text(errors="replace"), Path(sys.argv[2]).read_text(errors="replace"))
    print(json.dumps(r))
    sys.exit(0 if r["pass"] else 1)


if __name__ == "__main__":
    main()
