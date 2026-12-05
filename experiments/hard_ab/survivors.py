#!/usr/bin/env python3
"""hard_ab step 5: rebuild each design's install survivors and group them into clusters (PREREG "Validity gate",
item 3). Free: no model calls, no simulation, no change to any design.

    docker run --rm --network none -v "$PWD":/work:ro -v "$PWD/results/hard_ab/step5":/work/results/hard_ab/step5 \
        -w /work rtl-env python3 -B experiments/hard_ab/survivors.py [seed ...]

Survivors are the candidates the install build did not catch, as build_tasks.py logged them in
tasks_gen/<seed>/survivors.txt: single bugs (inject.mutate, after the seed's presample_per_op spread) and holes
(holes.holes) whose tests still passed. Both generators are deterministic, so each logged survivor is rebuilt by
matching its kind, line and text against a fresh run of the same generator on the installed golden design, which
must be byte-identical to designs_dec04/<seed>/<top>.v. Each logged line must match exactly one candidate.

A cluster is the survivors whose edit lies in the same always block or continuous assignment (PREREG). Always
blocks come from yosys (read_verilog -sv; each process's src line range; the innermost range wins; kind "always").
Yosys makes no process for an initial block, so initial blocks (to their matching "end", or to the ";" of a single
statement) come from the tokens, kind "initial". Two additions the PREREG does not name: a function or task is one
cluster (kind "function" or "task"), like an always block; and a line outside all of these gets the statement
around it, from the token after the previous ";", "begin", "end", "endcase", "endfunction", "endtask",
"endgenerate" or "endmodule" (and after a block label such as "begin : g") to the next ";". An "assign" statement
or a net declaration with "=" is a continuous assignment (kind "assign"); a statement that starts with a name that
is not a keyword is a module instance (kind "instance": its port and parameter connections); anything else is kind
"other". A hole's edit starts at its first removed line.

Writes results/hard_ab/step5/<seed>/survivors/: survivors.json, clusters.json, and for each survivor <id>.v (the
mutant) and <id>.diff (golden to mutant, 3 lines of context).
"""

import argparse
import difflib
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from build_tasks import spread             # noqa: E402  the same spread build_seed uses
from holes import holes                    # noqa: E402
from inject import mutate, tokenize        # noqa: E402

DESIGNS = REPO / "designs_dec04"
TASKS = REPO / "tasks_gen"
OUT = REPO / "results" / "hard_ab" / "step5"
HEAD = re.compile(r"^(\S+)\s+(bug|hole|multi\d+)\s+(\S+)\s+L(\d+)\s(.*)$")
ARROW = re.compile(r"^\s{22}-> (.*)$")
BOUNDARY = {";", "begin", "end", "endcase", "endfunction", "endtask", "endgenerate", "endmodule"}
NETS = {"wire", "tri", "wand", "wor", "triand", "trior", "tri0", "tri1", "supply0", "supply1", "uwire"}
KEYWORDS = NETS | {"assign", "reg", "logic", "integer", "genvar", "localparam", "parameter", "input", "output",
                   "inout", "if", "else", "for", "case", "casez", "casex", "always", "always_ff", "always_comb",
                   "always_latch", "initial", "function", "task", "generate", "module", "begin", "end", "default"}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def logged(seed):
    """The survivors.txt entries for this seed: (what, kind, line, first text, second text)."""
    lines = (TASKS / seed / "survivors.txt").read_text().splitlines()
    out = []
    for i, line in enumerate(lines):
        m = HEAD.match(line)
        if not m or m.group(1) != seed:
            continue
        a = ARROW.match(lines[i + 1]) if i + 1 < len(lines) else None
        if not a:
            sys.exit(f"{seed}: survivors.txt line {i + 1} has no '->' line after it")
        out.append((m.group(2), m.group(3), int(m.group(4)), m.group(5).strip(), a.group(1).strip()))
    return out


def installed_golden(seed, golden):
    """The installed tasks' golden.v must equal the design file: else the survivors are someone else's."""
    seen = {sha(p.read_text()) for p in sorted((TASKS / seed).glob("t_*/golden.v"))}
    if seen != {sha(golden)}:
        sys.exit(f"{seed}: tasks_gen/{seed}/t_*/golden.v ({len(seen)} distinct) is not {DESIGNS.name}'s {seed} design")


def candidates(meta, golden):
    mutants, _ = mutate(golden)
    presample = meta.get("build", {}).get("presample_per_op")
    if presample:
        by_op = defaultdict(list)
        for m in mutants:
            by_op[m["op"]].append(m)
        mutants = [m for op in sorted(by_op) for m in spread(by_op[op], presample)]
    return mutants, holes(golden)


def rebuild(seed, meta, golden):
    mutants, hs = candidates(meta, golden)
    out = []
    for k, (what, kind, line, a, b) in enumerate(logged(seed), 1):
        if what == "bug":
            hits = [m for m in mutants if m["op"] == kind and m["line"] == line and m["before"] == a
                    and m["after"] == b]
            rec = lambda m: {"what": "bug", "kind": kind, "line": line, "end_line": line, "before": a, "after": b}
        elif what == "hole":
            hits = [h for h in hs if h["kind"] == kind and h["line"] == line
                    and (h["removed"].strip().splitlines() or [""])[0].strip() == b]
            rec = lambda h: {"what": "hole", "kind": kind, "line": line, "end_line": h["end_line"],
                             "removed": h["removed"]}
        else:
            sys.exit(f"{seed}: survivor kind {what} ({kind} L{line}) is not handled")
        if len(hits) != 1:
            sys.exit(f"{seed}: survivor {what} {kind} L{line} {b!r} matches {len(hits)} candidates, not 1")
        out.append(dict(id=f"s{k:02d}", **rec(hits[0]), source=hits[0]["source"]))
    return out


def always_ranges(top_file, top_text):
    """(kind, first line, last line) of every always (or initial) block, from yosys's process src attributes."""
    with tempfile.TemporaryDirectory() as d:
        Path(d, top_file).write_text(top_text)
        p = subprocess.run(["yosys", "-q", "-p", f"read_verilog -sv {top_file}; write_rtlil rtlil.il"], cwd=d,
                           capture_output=True, text=True, timeout=300)
        if p.returncode != 0:
            sys.exit(f"yosys failed on {top_file}: {p.stderr[-2000:]}")
        il = Path(d, "rtlil.il").read_text().splitlines()
    ranges = set()
    for prev, line in zip(il, il[1:]):
        if line.strip().startswith("process "):
            m = re.search(r'attribute \\src "[^"]*?:(\d+)\.\d+-(\d+)\.\d+"', prev)
            if not m:
                sys.exit(f"yosys process without a src range: {line.strip()}")
            ranges.add((int(m.group(1)), int(m.group(2))))
    return sorted(("always", a, b) for a, b in ranges)


def token_blocks(src, toks):
    """(kind, first line, last line) of every function, task and initial block."""
    lineof = lambda t: src.count("\n", 0, t.start) + 1
    out, start = [], None
    for i, t in enumerate(toks):
        if t.text in ("function", "task") and start is None:
            start = (t.text, lineof(t))
        elif t.text in ("endfunction", "endtask") and start is not None:
            out.append((start[0], start[1], lineof(t)))
            start = None
        elif t.text == "initial":
            depth, k = 0, i + 1
            while k < len(toks):
                depth += (toks[k].text == "begin") - (toks[k].text == "end")
                if depth == 0 and (toks[k].text == "end" or (toks[i + 1].text != "begin" and toks[k].text == ";")):
                    break
                k += 1
            out.append(("initial", lineof(t), lineof(toks[min(k, len(toks) - 1)])))
    return out


def statement(src, toks, line):
    """(kind, first line, last line) of the statement around a line outside every always block."""
    lineof = lambda t: src.count("\n", 0, t.start) + 1
    at = next((i for i, t in enumerate(toks) if lineof(t) >= line), None)
    if at is None:
        sys.exit(f"no token at or after line {line}")
    s = at
    while s > 0 and toks[s - 1].text not in BOUNDARY:
        s -= 1
    if toks[s - 1].text in ("begin", "end") and toks[s].text == ":" and s + 2 <= at:
        s += 2                                  # skip a block label: "begin : g_match"
    e = at
    while e < len(toks) - 1 and toks[e].text != ";":
        e += 1
    words = [t.text for t in toks[s:e + 1]]
    if words[0] == "assign" or (words[0] in NETS and "=" in words):
        kind = "assign"
    elif re.fullmatch(r"[A-Za-z_]\w*", words[0]) and words[0] not in KEYWORDS and "(" in words:
        kind = "instance"
    else:
        kind = "other"
    return kind, lineof(toks[s]), lineof(toks[e])


def clusters(src, ranges, survivors):
    toks = list(tokenize(src))
    blocks = ranges + token_blocks(src, toks)
    keyed = defaultdict(list)
    for s in survivors:
        inside = [r for r in blocks if r[1] <= s["line"] <= r[2]]
        key = min(inside, key=lambda r: r[2] - r[1]) if inside else statement(src, toks, s["line"])
        keyed[key].append(s["id"])
    lines = src.splitlines()
    out = []
    for k, (kind, a, b) in enumerate(sorted(keyed, key=lambda x: (x[1], x[2], x[0])), 1):
        out.append({"cluster": f"c{k:02d}", "kind": kind, "lines": [a, b], "first_line": lines[a - 1].strip(),
                    "survivors": keyed[(kind, a, b)]})
    return out


def run(seed, out_root):
    meta = json.loads((DESIGNS / seed / "meta.json").read_text())
    top_file = f"{meta['top']}.v"
    golden = (DESIGNS / seed / top_file).read_text()
    installed_golden(seed, golden)
    survivors = rebuild(seed, meta, golden)
    cl = clusters(golden, always_ranges(top_file, golden), survivors)
    of = {sid: c["cluster"] for c in cl for sid in c["survivors"]}
    out = out_root / seed / "survivors"
    out.mkdir(parents=True, exist_ok=True)
    for s in survivors:
        (out / f"{s['id']}.v").write_text(s["source"])
        diff = difflib.unified_diff(golden.splitlines(keepends=True), s["source"].splitlines(keepends=True),
                                    f"golden/{top_file}", f"mutant/{top_file}", n=3)
        (out / f"{s['id']}.diff").write_text("".join(diff))
    rows = [{k: v for k, v in s.items() if k != "source"} | {"cluster": of[s["id"]], "sha256": sha(s["source"])}
            for s in survivors]
    (out / "survivors.json").write_text(json.dumps({"seed": seed, "golden_sha256": sha(golden), "survivors": rows},
                                                   indent=1) + "\n")
    (out / "clusters.json").write_text(json.dumps(cl, indent=1) + "\n")
    kinds = defaultdict(int)
    for c in cl:
        kinds[c["kind"]] += 1
    print(f"{seed}: {len(survivors)} survivors ({sum(s['what'] == 'bug' for s in survivors)} bugs, "
          f"{sum(s['what'] == 'hole' for s in survivors)} holes), {len(cl)} clusters "
          f"({', '.join(f'{k} {v}' for k, v in sorted(kinds.items()))})", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seeds", nargs="*", help="seeds in the designs folder (default: all)")
    ap.add_argument("--out", default=str(OUT), help="output root (default results/hard_ab/step5)")
    ap.add_argument("--designs", default="designs_dec04", help="designs folder (default designs_dec04)")
    a = ap.parse_args()
    global DESIGNS
    DESIGNS = REPO / a.designs
    seeds = a.seeds or sorted(p.parent.name for p in DESIGNS.glob("*/meta.json"))
    for seed in seeds:
        run(seed, Path(a.out))


if __name__ == "__main__":
    main()
