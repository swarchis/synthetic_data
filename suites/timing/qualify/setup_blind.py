#!/usr/bin/env python3
"""Formal check that a golden ignores the APB setup phase: it depends on PSEL and PENABLE only through
PSEL & PENABLE. Run inside rtl-env-eda (needs yosys).

    python3 setup_blind.py <design dir> <work dir> [--golden <file.v>]

Builds two flattened copies of the golden: w_gold gets PSEL and PENABLE unchanged, w_gate gets PSEL & PENABLE
on both. Every other input is shared. Yosys equiv_make pairs the copies' registers by name, and equiv_simple
and equiv_induct prove every output and every register's next state equal for all states and inputs (with
-undef, so X is handled). If proven, an extended setup phase (PSEL = 1, PENABLE = 0 for several cycles) looks
exactly like idle to this golden, which is what the diff check's APB wait mode relies on: the golden sees an
extended setup while the candidate waits. Inner aliases of PSEL and PENABLE are excluded from name matching
(they differ between the copies by construction). Prints one JSON line; exit 1 if not proven.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS = Path(os.environ.get("RTL_ENV_SCRIPTS") or Path(__file__).resolve().parents[3] / "scripts")
sys.path.insert(0, str(SCRIPTS))
from grade import interface  # noqa: E402


def wrap(name, gate, top, ports, params, psel, pen):
    decl = ",\n".join(f"  {d} wire {w} {n}" for n, (d, w) in ports.items())
    plist = ", ".join(f"parameter {k} = {v}" for k, v in params.items())
    conn = [f".{n}(acc)" if gate and n in (psel, pen) else f".{n}({n})" for n in ports]
    body = f"  wire acc = {psel} & {pen};\n" if gate else ""
    hdr = f"module {name} #({plist}) (\n" if params else f"module {name} (\n"
    pov = f" #({', '.join(f'.{k}({k})' for k in params)})" if params else ""
    return f"{hdr}{decl}\n);\n{body}  {top}{pov} u ({', '.join(conn)});\nendmodule\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("design")
    ap.add_argument("work")
    ap.add_argument("--golden", help="check this file instead of the design's own .v files (negative controls)")
    a = ap.parse_args()
    design, work = Path(a.design), Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    top = json.loads((design / "meta.json").read_text())["top"]
    apb = json.loads((design / "diff.json").read_text()).get("apb") or {}
    psel, pen = apb.get("PSEL", "PSEL"), apb.get("PENABLE", "PENABLE")
    src = Path(a.golden).read_text() if a.golden else "".join(p.read_text() for p in sorted(design.glob("*.v")))
    ports, params = interface(src)[top]
    (work / "golden.v").write_text(src)
    (work / "wrap.v").write_text(wrap("w_gold", False, top, ports, params, psel, pen) +
                                 wrap("w_gate", True, top, ports, params, psel, pen))
    front = "read_verilog -noautowire golden.v\nread_verilog wrap.v\nhierarchy -check\nproc\nflatten\nopt_clean\n"
    (work / "aliases.ys").write_text(front + f"select -write aliases.txt w_gold/w:u.{psel} %a w_gold/w:u.{pen} %a %u\n")
    t0 = time.time()
    subprocess.run(["yosys", "-q", "-s", "aliases.ys"], cwd=work, capture_output=True, text=True)
    names = {f"u.{psel}", f"u.{pen}"}
    if (work / "aliases.txt").exists():
        for line in (work / "aliases.txt").read_text().splitlines():
            n = line.split("/", 1)[-1].strip().lstrip("\\")
            if "." in n:                      # inner names only; the wrapper's own ports stay matched
                names.add(n)
    (work / "blacklist.txt").write_text("\n".join(sorted(names)) + "\n")
    (work / "check.ys").write_text(front + "memory\nasync2sync\nopt -keepdc\n"
                                   "equiv_make -blacklist blacklist.txt w_gold w_gate equiv\nhierarchy -top equiv\n"
                                   "equiv_simple -undef\nequiv_induct -undef\nequiv_status -assert\n")
    r = subprocess.run(["yosys", "-q", "-l", "equiv.log", "-s", "check.ys"], cwd=work, capture_output=True, text=True)
    log = (work / "equiv.log").read_text() if (work / "equiv.log").exists() else ""
    m = re.findall(r"Of those cells (\d+) are proven and (\d+) are unproven", log)
    proven, unproven = (int(m[-1][0]), int(m[-1][1])) if m else (None, None)
    res = {"design": design.name, "file": a.golden or "golden", "setup_blind": r.returncode == 0,
           "proven": proven, "unproven": unproven, "seconds": round(time.time() - t0, 1),
           "detail": None if r.returncode == 0 else
           ([l.strip() for l in log.splitlines() if "unproven" in l.lower()][:8] or (r.stdout + r.stderr)[-800:])}
    print(json.dumps(res))
    sys.exit(0 if r.returncode == 0 else 1)


if __name__ == "__main__":
    main()
