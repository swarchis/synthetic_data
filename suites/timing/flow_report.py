#!/usr/bin/env python3
"""Readable flow results: resource counts, Fmax per seed and the slowest seed's critical path in RTL terms.

Published into each task as flow/path_report.py (run_flow.sh calls it in flow/out) and used by the pilot's
run_flow tool. The path is located with Yosys src attributes: a logic stage gives the RTL lines of its cell, a
net gives its RTL signal names and lines. After technology mapping many LUTs carry only library sources, so
those stages have no RTL location; the report says how many.

    cd flow/out && python3 ../path_report.py 1,2,3
"""

import json
import re
import statistics
import sys
from pathlib import Path


class Netlist:
    def __init__(self, g_json):
        m = json.loads(Path(g_json).read_text())["modules"]["io_wrap"]
        self.cells, self.nets = m["cells"], m["netnames"]
        self.alias, self.dff_by_d = {}, {}
        for c in self.cells.values():
            if c["type"].startswith("SB_DFF"):
                for b in c["connections"].get("D", []):
                    self.dff_by_d[b] = c
        for name, n in self.nets.items():
            for b in n["bits"]:
                if isinstance(b, int):
                    self.alias.setdefault(b, []).append(name)

    def cell(self, name, flop=True):
        for suffix in ("", "_DFFLC", "_LC", "$CARRY", "_CARRYLC"):
            if suffix and not name.endswith(suffix):
                continue
            base = name[: len(name) - len(suffix)] if suffix else name
            if base in self.cells:
                c = self.cells[base]
                if c["type"] == "SB_LUT4" and flop:   # LUT + flop packed in one cell, named after the LUT
                    c = next((self.dff_by_d[b] for b in c["connections"]["O"] if b in self.dff_by_d), c)
                return c
        return None

    def net_aliases(self, name):
        name = name.split("$glb_")[0]
        m = re.fullmatch(r"(.*)\[(\d+)\]", name)
        base, idx = (m.group(1), int(m.group(2))) if m else (name, None)
        n = self.nets.get(base) or self.nets.get(name)
        if not n:
            return [name]
        bits = n["bits"] if idx is None or base not in self.nets else \
            n["bits"][idx - n.get("offset", 0): idx - n.get("offset", 0) + 1]
        return sorted({a for b in bits if isinstance(b, int) for a in self.alias.get(b, [])})


def rtl_lines(src):
    """{file: {line, ...}} for the RTL (rtl/<file>.v) parts of a Yosys src attribute."""
    out = {}
    for f, a, b in re.findall(r"rtl/([^:|]+\.v):(\d+)\.\d+-(\d+)\.\d+", src or ""):
        out.setdefault(f, set()).update(range(int(a), int(b) + 1) if int(b) - int(a) <= 2 else {int(a)})
    return out


def fmt_lines(d):
    def span(v):
        v = sorted(v)
        if len(v) == 1:
            return f"line {v[0]}"
        if v[-1] - v[0] + 1 == len(v):
            return f"lines {v[0]}-{v[-1]}"
        return "lines " + ", ".join(map(str, v[:4])) + (", ..." if len(v) > 4 else "")
    return "; ".join(f"{f} {span(v)}" for f, v in sorted(d.items()))


def endpoint(nl, cell_name):
    c = nl.cell(cell_name) or {}
    src = (c.get("attributes", {}).get("src", "") or "").split("|")[0]
    m = re.match(r"rtl/([^:]+\.v):(\d+)\.\d+-(\d+)", src)
    if m:
        return f"a flop from {m.group(1)} lines {m.group(2)}-{m.group(3)}"
    return "an IO-ring register (a port)" if "io_wrap" in src else cell_name[:60]


def path_lines(g_json, report, seed=None):
    """Lines describing report's worst critical path."""
    nl = Netlist(g_json)
    cp = report.get("critical_paths") or []
    path = cp[0]["path"] if cp else []
    if not path:
        return ["no critical path in the report"]
    t, rows, stages, unknown = 0.0, [], 0, 0
    for st in path:
        t += st["delay"]
        loc, names = {}, []
        if st["type"] == "routing":
            al = nl.net_aliases(st.get("net", ""))
            names = []
            for a in al:                    # RTL names; Yosys autonames keep the RTL name before "_SB_"
                if a.startswith("u_dut.") and "$" not in a and a.split(".", 1)[1].split("_SB_")[0] not in names:
                    names.append(a.split(".", 1)[1].split("_SB_")[0])
            for a in al:
                for f, v in rtl_lines(nl.nets.get(a, {}).get("attributes", {}).get("src")).items():
                    loc.setdefault(f, set()).update(v)
        elif st["type"] == "logic":
            stages += 1
            c = nl.cell(st["to"]["cell"], flop=False)
            loc = rtl_lines((c or {}).get("attributes", {}).get("src"))
            if not loc:
                unknown += 1
        if loc or names:
            desc = (", ".join(names[:3]) + "  " if names else "") + (f"[{fmt_lines(loc)}]" if loc else "")
            if not rows or rows[-1][1] != desc:
                rows.append((t, desc))
    head = (f"critical path{f' of seed {seed}' if seed is not None else ''}: {t:.2f} ns, from "
            f"{endpoint(nl, path[0]['from']['cell'])} to {endpoint(nl, path[-1]['to']['cell'])}")
    out = [head, "  along it (cumulative delay: RTL signals [RTL lines]):"]
    out += [f"  {tt:6.2f} ns  {d}" for tt, d in rows[:40]] or ["  (no RTL names or lines on this path)"]
    if unknown:
        out.append(f"  {unknown} of {stages} logic stages have no RTL location (logic merged by synthesis); "
                   "the lines above and around them are the place to look.")
    return out


def main():
    seeds = [s for s in re.split(r"[,\s]+", sys.argv[1]) if s] if len(sys.argv) > 1 else ["1", "2", "3"]
    stat = json.loads(Path("stat.json").read_text())["design"]["num_cells_by_type"]
    runs = []
    for s in seeds:
        try:
            r = json.loads(Path(f"r_{s}.json").read_text())
            (_, f), = r["fmax"].items()
            runs.append({"seed": s, "fmax": f["achieved"], "report": r})
        except (OSError, ValueError, KeyError):
            print(f"seed {s}: no timing report (see flow/out/pnr_{s}.log)")
    lc = runs[0]["report"].get("utilization", {}).get("ICESTORM_LC", {}).get("used") if runs else None
    print(f"LUT4 {stat.get('SB_LUT4', 0)}, FF {sum(v for k, v in stat.items() if k.startswith('SB_DFF'))}, "
          f"carry {stat.get('SB_CARRY', 0)}; logic cells {lc} of 7680")
    for r in runs:
        print(f"seed {r['seed']}: Fmax {r['fmax']:.2f} MHz")
    if not runs:
        sys.exit(1)
    if len(runs) > 1:
        print(f"median {statistics.median(r['fmax'] for r in runs):.2f} MHz")
    worst = min(runs, key=lambda r: r["fmax"])
    print("\n".join(path_lines("g.json", worst["report"], worst["seed"])).replace(
        "critical path of seed", "critical path of the slowest seed,", 1))


if __name__ == "__main__":
    main()
