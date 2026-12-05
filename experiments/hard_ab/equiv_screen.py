#!/usr/bin/env python3
"""hard_ab equivalence screen (PREREG.md, Bug sets, item 7): is a mutant provably equivalent to golden at the ports?

    python3 experiments/hard_ab/equiv_screen.py <design_dir> <bugs_dir>
            [--idx 3,17 [--allow-killed] | --queue-tier hard] [--jobs 2] [--out <json>]

For each candidate (bugs_dir/sources/m####.v) Yosys (rtl-env-eda image, no network) reads golden and mutant the
way the runner's gate does (plain read_verilog), then per design: hierarchy, proc, flatten, memory -nomap,
memory_map, async2sync (async resets mapped to sync for the proof), opt_clean. equiv_make matches the two,
equiv_simple -seq SEQ and equiv_induct -seq SEQ try to prove every match point.

equiv_make merges each matched pair, so logic past an unproven internal point sees one shared signal, and the
ports can come out "proven" for a mutant that is not equivalent. So unproven internal points are never removed
(equiv_remove / equiv_purge would be unsound): equiv_make is rerun with -blacklist naming every unproven internal
point so far, until a round adds no new name. A proof passes only if, in that last round, every match point is
proven, every output port included. A Yosys error, a timeout or the round cap fails it.

x is where Yosys and the diff test disagree. The diff test runs Icarus (4-state): a golden X is not checked, a mutant
X where golden is defined is a kill, and if (x) takes the else branch. So a mutant is "equivalent" only if all three
of these hold. Otherwise it is "unproven", and the candidate goes to the audit.
1. Neither source has an x or z literal (like 4'b1x0z, 1'bz, 'x or 8'h?0). Such a candidate gets no proof. A wildcard
   digit in an item label is not a value and does not count: z or ? in a casez label, x, z or ? in a casex label.
2. The proof passes without -undef, where Yosys reads x constants as 0. This is the screen as it ran before -undef.
3. The proof passes again with -undef, where Yosys models x: a point where golden is defined is proven only if the
   mutant is defined and equal there, and a point where golden is x is not checked.
Each rule catches what the other two miss (toy cases in test_screen.py). Without rule 3, a mutant that outputs x from
an out-of-range select where golden is 0 is proven. Without rule 2, a golden x from such a select that feeds an if is
not checked, though Icarus gives a defined output there. Without rule 1, an x literal that feeds a condition can hide
a difference from both proofs. Still not caught: an x with no literal behind it (an out-of-range select, a division
by zero, a register before its first write) that feeds an if or case in a way both proofs miss. The -undef proof runs
only if the plain one passes, so a candidate the plain proof fails costs what it did before.

Only kill_runs 0 candidates are screened: kill_runs 1 already has a witnessed difference. --idx refuses a candidate
whose kill_runs (from <bugs_dir>/candidates.json) is not 0, unless --allow-killed is given. Every result records the
candidate's kill_runs, and every round records whether it used -undef.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from grade import interface              # noqa: E402

IMAGE = "rtl-env-eda"
SEQ = 5                 # equiv_simple -seq and equiv_induct -seq
UNDEF = True            # after the plain proof passes, prove again with -undef (x modelled, not read as 0)
ROUND_TIMEOUT = 300     # seconds per Yosys run
MAX_ROUNDS = 25         # per proof
PREP = ["hierarchy -check -top {top}", "proc", "flatten", "memory -nomap", "memory_map", "async2sync", "opt_clean"]
# "Unproven $equiv <cell>: \\sig_gold \\sig_gate", with " [<bit>]" after each name for a bit of a multi-bit wire
UNPROVEN = re.compile(r"^\s*Unproven \$equiv \S+ (\S+)(?: \[\d+\])? (\S+)(?: \[\d+\])?\s*$", re.M)
UNPROVEN_ANY = re.compile(r"^\s*Unproven \$equiv ", re.M)
COUNTS = re.compile(r"Of those cells (\d+) are proven and (\d+) are unproven")
# Verilog tokens for xz_literal: comments and strings (skipped), based numbers (4'b1?0x, 8 'h z0, 'dx) and the
# unbased 'x / 'z, words, then any other character.
LEX = re.compile(r"""
    (?P<skip>//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*")
  | (?P<num>(?:\d[\d_]*\s*)?'[sS]?[bBoOdDhH]\s*[0-9a-fA-FxXzZ?_]+|'[xXzZ])
  | (?P<word>[A-Za-z_][\w$]*|\\\S+)
  | (?P<char>\S)
""", re.S | re.X)
WILDCARDS = {"casez": "z?", "casex": "xz?"}       # digits that are wildcards in an item label of these


def xz_literal(src):
    """The first x or z literal in src, as "<literal> (line <n>)", or None. '?' is a z digit. An item label is a
    number at the case statement's own bracket depth, after the case expression, a ';', 'end', 'endcase' or ',',
    and before a ':' or ','. Its wildcard digits do not count."""
    toks = [m for m in LEX.finditer(src) if m.lastgroup != "skip"]
    depth, cases = 0, []                 # cases: (keyword, bracket depth) of each open case statement
    for k, m in enumerate(toks):
        t = m.group()
        if m.lastgroup == "word" and t in ("case", "casez", "casex"):
            cases.append((t, depth))
        elif m.lastgroup == "word" and t == "endcase":
            cases = cases[:-1]
        elif t in ("(", "[", "{"):
            depth += 1
        elif t in (")", "]", "}"):
            depth -= 1
        elif m.lastgroup == "num":
            xz = {c for c in t[t.index("'") + 1:].lower() if c in "xz?"}
            if not xz:
                continue
            prev = toks[k - 1].group() if k else ""
            nxt = toks[k + 1].group() if k + 1 < len(toks) else ""
            label = (cases and cases[-1][1] == depth and prev in (")", ";", ",", "end", "endcase")
                     and nxt in (":", ","))
            if not (label and xz <= set(WILDCARDS.get(cases[-1][0], ""))):
                return f"{' '.join(t.split())} (line {src.count(chr(10), 0, m.start()) + 1})"
    return None


def script(top, blacklist, undef):
    lines = []
    for f, name in (("golden.v", "gold"), ("mutant.v", "gate")):
        lines += [f"read_verilog {f}"] + [p.format(top=top) for p in PREP] + [f"rename {top} {name}",
                                                                               f"design -stash {name}"]
    proof = f"-seq {SEQ}" + (" -undef" if undef else "")
    lines += ["design -copy-from gold -as gold gold", "design -copy-from gate -as gate gate",
              "equiv_make " + ("-blacklist blacklist.txt " if blacklist else "") + "gold gate equiv",
              "hierarchy -top equiv", f"equiv_simple {proof}", f"equiv_induct {proof}", "equiv_status"]
    return "\n".join(lines) + "\n"


def base_name(wire):
    """'\\g_pin[3].u_flt.sync1_gold' -> 'g_pin[3].u_flt.sync1'."""
    w = wire[1:] if wire.startswith("\\") else wire
    return re.sub(r"_gold$", "", w)


def yosys_round(work, top, blacklist, undef):
    (work / "blacklist.txt").write_text("".join(f"{n}\n" for n in sorted(blacklist)))
    (work / "screen.ys").write_text(script(top, blacklist, undef))
    if (work / "screen.log").exists():
        (work / "screen.log").unlink()
    cmd = ["docker", "run", "--rm", "--network", "none", "--label", "hard_ab=equiv", "-v", f"{work}:/w", "-w", "/w",
           IMAGE, "timeout", str(ROUND_TIMEOUT), "yosys", "-q", "-l", "screen.log", "-s", "screen.ys"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=ROUND_TIMEOUT + 60)
    except subprocess.TimeoutExpired:
        return {"status": "timeout"}
    log = (work / "screen.log").read_text(errors="replace") if (work / "screen.log").exists() else ""
    if p.returncode == 124:
        return {"status": "timeout"}
    m = COUNTS.search(log)
    if p.returncode != 0 or not m:
        err = [l for l in (log + p.stderr).splitlines() if "ERROR" in l][:3]
        return {"status": "error", "error": " | ".join(err) or (p.stderr or log)[-300:]}
    found = UNPROVEN.findall(log)
    if len(found) != int(m.group(2)) or len(UNPROVEN_ANY.findall(log)) != len(found):
        return {"status": "error", "error": f"parsed {len(found)} unproven lines, Yosys counts {m.group(2)}"}
    return {"status": "ok", "proven": int(m.group(1)), "unproven": int(m.group(2)),
            "unproven_names": sorted({base_name(g) for g, _ in found})}


def prove(golden, mutant, top, ports, undef):
    """One proof: the blacklist loop, with or without -undef. Returns verdict, why and rounds."""
    tag = " with -undef" if undef else ""
    work = Path(tempfile.mkdtemp(prefix="equiv_"))
    try:
        (work / "golden.v").write_text(golden)
        (work / "mutant.v").write_text(mutant)
        blacklist, rounds = set(), []
        for _ in range(MAX_ROUNDS):
            r = yosys_round(work, top, blacklist, undef)
            rounds.append({"undef": undef} | {k: v for k, v in r.items() if k != "unproven_names"}
                          | {"blacklisted": len(blacklist), "new_unproven": r.get("unproven_names", [])[:20]})
            if r["status"] != "ok":
                return {"verdict": "unproven", "why": r["status"] + tag, "rounds": rounds}
            if r["unproven"] == 0:        # the verdict comes from Yosys's own count, never from parsed names
                return {"verdict": "equivalent", "why": "every match point proven" + tag, "rounds": rounds}
            names = set(r["unproven_names"])
            port_bad = sorted(names & ports)
            internal_new = names - ports - blacklist
            if not internal_new:          # fixed point: what is still unproven includes a port (or a repeat)
                return {"verdict": "unproven", "why": f"ports unproven{tag}: " + ", ".join(port_bad[:6])
                        if port_bad else f"unproven points repeat{tag}", "rounds": rounds}
            blacklist |= internal_new
        return {"verdict": "unproven", "why": f"round cap {MAX_ROUNDS}{tag}", "rounds": rounds}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def screen_one(golden, mutant, top, ports):
    for name, src in (("golden", golden), ("mutant", mutant)):
        lit = xz_literal(src)
        if lit:
            return {"verdict": "unproven", "why": f"x or z literal in {name}: {lit}", "rounds": []}
    rounds = []
    for undef in (False, True) if UNDEF else (False,):
        r = prove(golden, mutant, top, ports, undef)
        rounds += r["rounds"]
        if r["verdict"] != "equivalent":
            return r | {"rounds": rounds}
    why = "every match point proven" + (", without and with -undef" if UNDEF else "")
    return {"verdict": "equivalent", "why": why, "rounds": rounds}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("design")
    ap.add_argument("bugs")
    ap.add_argument("--idx", help="comma-separated candidate indices (kill_runs 0 only, unless --allow-killed)")
    ap.add_argument("--allow-killed", action="store_true",
                    help="with --idx, also screen candidates whose kill_runs is not 0 (PREREG item 7 never screens "
                         "them out)")
    ap.add_argument("--queue-tier", help="screen this tier of <bugs>/queue.json (kill_runs 0 only)")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--out")
    a = ap.parse_args()
    sd, bd = REPO / a.design, REPO / a.bugs
    top = json.loads((sd / "meta.json").read_text())["top"]
    golden = (sd / f"{top}.v").read_text()
    ports = set(interface(golden)[top][0])
    if a.idx:
        todo = [int(x) for x in a.idx.split(",")]
        kill_runs = {c["idx"]: c["kill_runs"] for c in json.loads((bd / "candidates.json").read_text())["candidates"]}
        unknown = [i for i in todo if i not in kill_runs]
        if unknown:
            sys.exit(f"not in {a.bugs}/candidates.json: {unknown}")
        killed = [i for i in todo if kill_runs[i] != 0]
        if killed and not a.allow_killed:
            sys.exit("kill_runs is not 0 for " + ", ".join(f"m{i:04d} ({kill_runs[i]})" for i in killed)
                     + ": only kill_runs 0 candidates are screened (PREREG item 7). Nothing screened. "
                       "--allow-killed screens them anyway.")
    else:
        q = json.loads((bd / "queue.json").read_text())["queue"][a.queue_tier]
        kill_runs = {c["idx"]: c["kill_runs"] for c in q}
        todo = [c["idx"] for c in q if c["kill_runs"] == 0]
    lit = xz_literal(golden)
    if lit:
        print(f"golden has an x or z literal, {lit}: every candidate is unproven, with no proof", flush=True)

    def one(i):
        t0 = time.time()
        r = screen_one(golden, (bd / "sources" / f"m{i:04d}.v").read_text(), top, ports)
        r = {"idx": i, "kill_runs": kill_runs[i], **r, "seconds": round(time.time() - t0, 1)}
        print(f"  m{i:04d}: {r['verdict']:<10} {r['why'][:80]} ({len(r['rounds'])} rounds, {r['seconds']} s)",
              flush=True)
        return r

    t0 = time.time()
    with ThreadPoolExecutor(a.jobs) as pool:
        res = list(pool.map(one, todo))
    out = {"design": a.design, "bugs": a.bugs, "seq": SEQ, "undef": UNDEF, "round_timeout": ROUND_TIMEOUT,
           "max_rounds": MAX_ROUNDS, "prep": PREP, "image": IMAGE, "minutes": round((time.time() - t0) / 60, 1),
           "results": res}
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(out, indent=1) + "\n")
    n_eq = sum(r["verdict"] == "equivalent" for r in res)
    n_killed = sum(r["kill_runs"] != 0 for r in res)
    print(f"{len(res)} screened: {n_eq} equivalent, {len(res) - n_eq} to the audit ({out['minutes']} min)"
          + (f"; {n_killed} with kill_runs not 0, never screened out (PREREG item 7)" if n_killed else ""))


if __name__ == "__main__":
    main()
