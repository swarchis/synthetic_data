#!/usr/bin/env python3
"""GATE 1 numbers: determinism and seed noise, golden versus hand-broken, from flow.py outputs.

    python3 suites/timing/experiments/gate1.py [--names=gen_r4_opus:inj_,...] [--variant=gen_r3_opus:_b]
    python3 suites/timing/experiments/gate1.py --where <flow out dir> <broken.v> <golden.v>

Reads suites/timing/runs/gate1/<design>/{det,golden20,broken20,broken_det}/ and the chosen break in broken_final/.
For each design: whether same-seed reports are byte-identical, golden and broken Fmax over 20 seeds, and the
separation test: pass if the broken and golden distributions do not overlap and the gap (golden min minus
broken max) is larger than the seed spread (the larger of the two max-minus-min ranges, in MHz).

Where the worst path runs, per broken seed, without trusting cell names (Yosys renames most cells after
top-level nets, so an injected name rarely survives into nextpnr's cell names):
  changed lines   the lines of the broken file that differ from the golden (difflib);
  endpoint        the path's start or end flop has a Yosys src range that overlaps a changed line (flop src
                  attributes survive synthesis but cover a whole always block, so this is coarse);
  net             a net on the path is, or aliases, an HDL wire declared on a changed line (LUT-internal nets
                  lose their HDL names, so this can miss real hits but does not invent them);
  name            a net alias on the path contains one of the --names strings;
  share           the part of the path delay from the first to the last net that comes from a changed line.
A seed counts as "in injected logic" if net or name evidence is present, or the endpoint evidence is present
and the path no longer starts at an APB input register (the golden worst path does). Writes
runs/gate1/gate1.json and prints a table.
"""

import difflib
import json
import re
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
G = REPO / "suites" / "timing" / "runs" / "gate1"
DESIGNS = {"gen_r4_opus": "gen_can.v", "gen_r2_opus": "gen_spiflash.v", "gen_r3_opus": "gen_timer.v"}
SRC = re.compile(r"rtl/[^:|]+:(\d+)\.\d+-(\d+)\.\d+")
APB_IN = ("in_PADDR", "in_PWRITE", "in_PSEL", "in_PENABLE", "in_PWDATA")


def fmaxes(run_dir):
    s = json.loads((run_dir / "summary.json").read_text())
    return [r["fmax"] for r in s["runs"]], s


def identical(run_dir, seeds=(1, 7)):
    out = {}
    for s in seeds:
        files = sorted(run_dir.glob(f"r_{s}_*.json"))
        out[s] = len(files) >= 3 and len({f.read_bytes() for f in files}) == 1
    return out


def changed_lines(broken, golden):
    a, b = golden.read_text().splitlines(), broken.read_text().splitlines()
    ch = set()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("replace", "insert"):
            ch.update(range(j1 + 1, j2 + 1))
        elif tag == "delete":
            ch.update((j1, j1 + 1))
    return ch


def overlaps(src, lines):
    return any(any(lo <= n <= hi for n in lines) for lo, hi in ((int(x), int(y)) for x, y in SRC.findall(src or "")))


class Netlist:
    def __init__(self, path):
        m = json.loads(path.read_text())["modules"]["io_wrap"]
        self.cells = m["cells"]
        self.nets = m["netnames"]
        self.alias, self.dff_by_d = {}, {}
        for c in self.cells.values():
            if c["type"].startswith("SB_DFF"):
                for b in c["connections"].get("D", []):
                    self.dff_by_d[b] = c
        for name, n in self.nets.items():
            for b in n["bits"]:
                if isinstance(b, int):
                    self.alias.setdefault(b, []).append(name)

    def cell(self, name):
        for suffix in ("", "_DFFLC", "_LC", "$CARRY", "_CARRYLC"):
            if suffix and not name.endswith(suffix):
                continue
            base = name[: len(name) - len(suffix)] if suffix else name
            if base in self.cells:
                c = self.cells[base]
                if c["type"] == "SB_LUT4":           # LUT+DFF packed into one LC, named after the LUT
                    c = next((self.dff_by_d[b] for b in c["connections"]["O"] if b in self.dff_by_d), c)
                return c
        return None

    def net_aliases(self, name):
        name = name.split("$glb_")[0]          # nextpnr's global-buffer copies of a net ($glb_clk, $glb_ce, ...)
        m = re.fullmatch(r"(.*)\[(\d+)\]", name)
        base, idx = (m.group(1), int(m.group(2))) if m else (name, None)
        n = self.nets.get(base) or self.nets.get(name)
        if not n:
            return [name]
        bits = n["bits"] if idx is None or base not in self.nets else \
            n["bits"][idx - n.get("offset", 0): idx - n.get("offset", 0) + 1]
        return sorted({a for b in bits if isinstance(b, int) for a in self.alias.get(b, [])})


def where(run_dir, broken, golden, names):
    lines = changed_lines(broken, golden)
    nl = Netlist(run_dir / "g.json")
    per_seed = []
    for f in sorted(run_dir.glob("r_*.json"), key=lambda p: int(p.stem.split("_")[1])):
        path = json.loads(f.read_text())["critical_paths"][0]["path"]
        start, end = path[0]["from"]["cell"], path[-1]["to"]["cell"]
        ends = [nl.cell(start), nl.cell(end)]
        endpoint = any(c and overlaps(c.get("attributes", {}).get("src"), lines) for c in ends)
        aliases = sorted({a for s in path if s["type"] == "routing" for a in nl.net_aliases(s["net"])})
        hit_steps = [i for i, s in enumerate(path) if s["type"] == "routing" and any(
            overlaps(nl.nets.get(a, {}).get("attributes", {}).get("src"), lines) for a in nl.net_aliases(s["net"]))]
        total_ns = sum(s["delay"] for s in path)
        inj_ns = sum(s["delay"] for s in path[hit_steps[0]:hit_steps[-1] + 1]) if hit_steps else 0.0
        net_hit = [a for a in aliases if overlaps(nl.nets.get(a, {}).get("attributes", {}).get("src"), lines)]
        name_hit = [a for a in aliases if any(n in a for n in names)]
        apb_start = start.startswith(APB_IN)
        per_seed.append({
            "report": f.name, "start": start, "end": end, "apb_start": apb_start,
            "start_src": (ends[0] or {}).get("attributes", {}).get("src", "").split("|")[0],
            "end_src": (ends[1] or {}).get("attributes", {}).get("src", "").split("|")[0],
            "endpoint_in_changed": endpoint, "nets_in_changed": [a[:80] for a in net_hit[:3]],
            "nets_in_changed_n": len(net_hit), "name_hits": name_hit[:3],
            "hdl_nets_on_path": [a for a in aliases if a.startswith("u_dut.")][:6],
            "path_ns": round(total_ns, 2), "injected_stretch_ns": round(inj_ns, 2),
            "injected_share": round(inj_ns / total_ns, 3) if total_ns else 0.0,
            "in_injected": bool(net_hit or name_hit or (endpoint and not apb_start)),
        })
    return {"changed_lines": len(lines), "changed_ranges": ranges(lines), "seeds": per_seed,
            "injected_share_median": statistics.median(s["injected_share"] for s in per_seed) if per_seed else 0.0,
            "in_injected": sum(s["in_injected"] for s in per_seed), "total": len(per_seed)}


def ranges(lines):
    out, run = [], None
    for n in sorted(lines):
        if run and n == run[1] + 1:
            run[1] = n
        else:
            run = [n, n]
            out.append(run)
    return [f"{a}-{b}" if a != b else str(a) for a, b in out]


def where_cli(args):
    """gate1.py --where <flow out dir> <broken.v> <golden.v> [name ...]: where each seed's worst path runs."""
    run_dir, broken, golden = (Path(a) for a in args[:3])
    w = where(run_dir, broken, golden, args[3:] or ["inj_"])
    keep = ("report", "start", "start_src", "end", "end_src", "apb_start", "endpoint_in_changed", "nets_in_changed",
            "name_hits", "in_injected")
    print(json.dumps({"changed_ranges": w["changed_ranges"], "in_injected": f"{w['in_injected']}/{w['total']}",
                      "seeds": [{k: s[k] for k in keep} for s in w["seeds"]]}, indent=1))


def main():
    if sys.argv[1:2] == ["--where"]:
        return where_cli(sys.argv[2:])
    names, variants = {}, [(d, "") for d in DESIGNS]
    for a in sys.argv[1:]:
        if a.startswith("--names="):
            for kv in a.split("=", 1)[1].split(","):
                d, n = kv.split(":")
                names.setdefault(d, []).append(n)
        elif a.startswith("--variant="):          # --variant=gen_r3_opus:_b reads broken20_b, broken_det_b, broken_final_b
            for kv in a.split("=", 1)[1].split(","):
                d, sfx = kv.split(":")
                variants.append((d, sfx))
    result = {}
    for d, sfx in variants:
        file = DESIGNS[d]
        g, gs = fmaxes(G / d / "golden20")
        b, bs = fmaxes(G / d / f"broken20{sfx}")
        spread = max(max(g) - min(g), max(b) - min(b))
        gap = min(g) - max(b)
        gmed = statistics.median(g)
        w = where(G / d / f"broken20{sfx}", G / d / f"broken_final{sfx}" / file, REPO / "designs" / d / file,
                  names.get(d, ["inj_"]))
        bdet = G / d / f"broken_det{sfx}"
        result[d + sfx] = {
            "broken_file": str((G / d / f"broken_final{sfx}" / file).relative_to(REPO)),
            "same_seed_identical_golden": identical(G / d / "det"),
            "same_seed_identical_broken": identical(bdet) if bdet.exists() else None,
            "golden": {"median": gmed, "min": min(g), "max": max(g), "spread_pct": 100 * (max(g) - min(g)) / gmed},
            "broken": {"median": statistics.median(b), "min": min(b), "max": max(b),
                       "spread_pct": 100 * (max(b) - min(b)) / statistics.median(b)},
            "ratio_medians": statistics.median(b) / gmed,
            "gap_mhz": gap, "seed_spread_mhz": spread, "gap_pct_of_golden_median": 100 * gap / gmed,
            "seed_spread_pct_of_golden_median": 100 * spread / gmed, "overlap": max(b) >= min(g),
            "pass": max(b) < min(g) and gap > spread,
            "worst_path_in_injected": f"{w['in_injected']}/{w['total']}",
            "lut": {"golden": gs["luts"], "broken": bs["luts"]}, "ff": {"golden": gs["ffs"], "broken": bs["ffs"]},
            "pnr_seconds": {"golden": [min(gs["seconds"]["pnr_each"]), max(gs["seconds"]["pnr_each"])],
                            "broken": [min(bs["seconds"]["pnr_each"]), max(bs["seconds"]["pnr_each"])]},
            "where": w,
        }
    (G / "gate1.json").write_text(json.dumps(result, indent=1) + "\n")
    print(f"{'design':14s} {'golden med [min,max]':>26s} {'broken med [min,max]':>26s} {'gap':>6s} {'spread':>7s} "
          f"{'gap%':>6s} {'spr%':>6s} {'b/g':>5s} {'inj':>6s} det   pass")
    for d, r in result.items():
        g, b = r["golden"], r["broken"]
        det = all(r["same_seed_identical_golden"].values()) and all((r["same_seed_identical_broken"] or {0: False}).values())
        print(f"{d:14s} {g['median']:7.2f} [{g['min']:6.2f},{g['max']:6.2f}] {b['median']:7.2f} [{b['min']:6.2f},"
              f"{b['max']:6.2f}] {r['gap_mhz']:6.2f} {r['seed_spread_mhz']:7.2f} {r['gap_pct_of_golden_median']:6.1f} "
              f"{r['seed_spread_pct_of_golden_median']:6.1f} {r['ratio_medians']:5.2f} {r['worst_path_in_injected']:>6s} "
              f"{str(det):5s} {r['pass']}")
    for d, r in result.items():
        w = r["where"]
        s0 = w["seeds"][0]
        print(f"\n{d}: changed lines {w['changed_ranges']}; seed {s0['report']}: start {s0['start'][:60]} "
              f"({s0['start_src']}), end {s0['end'][:60]} ({s0['end_src']})")
        print(f"  endpoint-in-changed {sum(s['endpoint_in_changed'] for s in w['seeds'])}/{w['total']}, "
              f"net-in-changed {sum(bool(s['nets_in_changed']) for s in w['seeds'])}/{w['total']}, "
              f"name {sum(bool(s['name_hits']) for s in w['seeds'])}/{w['total']}, "
              f"APB-start {sum(s['apb_start'] for s in w['seeds'])}/{w['total']}, "
              f"median share of path delay between the first and last changed-line net {w['injected_share_median']:.2f}")


if __name__ == "__main__":
    main()
