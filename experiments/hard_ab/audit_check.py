#!/usr/bin/env python3
"""hard_ab audit checks (PREREG.md, Bug sets, items 8 and 9): is an audited candidate kept?

The auditor's sandbox runs this through ./check.sh, and audit.py runs it again as the harness's own check, with
golden, spec.md and the mutant taken from the repository, never from the sandbox. Both run in the rtl-env image
with no network.

    python3 experiments/hard_ab/audit_check.py sandbox <sandbox> m0016 [m0017 ...]
    python3 experiments/hard_ab/audit_check.py final <design_dir> <bugs_dir> <records_dir> 16 [17 ...]

A record (one entry of the auditor's audit.json) is kept only if:
  - it has every field with the right type, and its verdict is "keep";
  - every spec_quote (at least one) and every input_limits entry is found in spec.md (whitespace, backticks and case
    ignored, as nov15's select_bugs.py does);
  - its effect text names no RTL identifier: a word that is an identifier in the golden RTL (case ignored) is refused
    unless it is a port name or a word of spec.md;
  - its witness is allowed by testgen.check_source, passes on golden and fails on the mutant (witness.check, Icarus).
"""

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bugs                                 # noqa: E402  (puts scripts/ on the path)
import witness                              # noqa: E402
from grade import interface                 # noqa: E402
from inject import KEYWORDS, tokenize       # noqa: E402

VERDICTS = ("keep", "equivalent", "not_in_spec")
FIELDS = {"verdict": str, "reason": str, "spec_quote": list, "input_limits": list, "effect": str}
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")


class Context:
    """What the checks need about one design: golden, spec text, top, ports, RTL identifiers."""

    def __init__(self, golden, spec, top):
        self.golden, self.spec, self.top = golden, spec, top
        self.spec_norm = bugs.norm_quote(spec)
        self.spec_words = {w.lower() for w in WORD.findall(spec)}
        self.ports = {p.lower() for p in interface(golden)[top][0]}
        self.rtl_ids = {t.text.lower() for t in tokenize(golden)
                        if t.kind == "ident" and t.text not in KEYWORDS and not t.text.startswith("$")}


def description_problems(text, ctx):
    """RTL identifiers in the effect text that are neither port names nor words of spec.md."""
    bad = []
    for w in WORD.findall(text):
        k = w.lower()
        if k in ctx.rtl_ids and k not in ctx.ports and k not in ctx.spec_words and w not in bad:
            bad.append(w)
    return bad


def record_problems(rec, ctx):
    """Problems with a record as text: fields, verdict, quotes, input limits, description. [] when clean."""
    if not isinstance(rec, dict):
        return ["record is not an object"]
    out = [f"field {k!r} missing or not a {t.__name__}" for k, t in FIELDS.items() if not isinstance(rec.get(k), t)]
    if out:
        return out
    if rec["verdict"] not in VERDICTS:
        return [f"verdict {rec['verdict']!r} is not one of {', '.join(VERDICTS)}"]
    if rec["verdict"] != "keep":
        return []
    if not rec["spec_quote"]:
        out.append("spec_quote is empty")
    for name in ("spec_quote", "input_limits"):
        for q in rec[name]:
            if not isinstance(q, str) or not q.strip():
                out.append(f"{name}: empty or non-text entry")
            elif bugs.norm_quote(q) not in ctx.spec_norm:
                out.append(f"{name} not found in spec.md: {q[:120]!r}")
    if not rec["effect"].strip():
        out.append("effect is empty")
    bad = description_problems(rec["effect"], ctx)
    if bad:
        out.append("effect names RTL identifiers that are neither ports nor words of spec.md: " + ", ".join(bad[:8]))
    return out


def evaluate(rec, witness_src, mutant, ctx):
    """{"kept": bool, "verdict", "problems": [...], "witness": witness.check result or None}."""
    probs = record_problems(rec, ctx)
    verdict = rec.get("verdict") if isinstance(rec, dict) else None
    out = {"verdict": verdict, "problems": probs, "witness": None}
    if verdict != "keep" or probs:
        return {**out, "kept": False}
    if witness_src is None:
        return {**out, "kept": False, "problems": ["witness file missing"]}
    w = witness.check(ctx.golden, mutant, witness_src, ctx.top)
    out["witness"] = w
    if w.get("refused"):
        out["problems"] = ["witness refused by the suite rules: " + "; ".join(w["refused"][:4])]
    elif not w["ok"]:
        r = w["icarus"]
        out["problems"] = [f"witness on golden: {r['golden']}" + (f" ({r['golden_failure']})" if r["golden_failure"]
                                                                  else "")
                           + f"; on the mutant: {r['mutant']}"]
    return {**out, "kept": not out["problems"]}


def read_or_none(p):
    return Path(p).read_text() if Path(p).exists() else None


def cmd_sandbox(a):
    sb = Path(a.sandbox)
    meta = json.loads((sb / "meta.json").read_text())
    top = meta["top"]
    ctx = Context((sb / "golden" / f"{top}.v").read_text(), (sb / "spec.md").read_text(), top)
    try:
        records = json.loads((sb / "audit.json").read_text())
    except FileNotFoundError:
        records = {}
    except json.JSONDecodeError as e:
        print(f"audit.json is not valid JSON: {e}")
        return
    for name in a.ids:
        name = name if name.startswith("m") else f"m{int(name):04d}"
        if name not in meta["candidates"]:
            print(f"{name}: not a candidate of this audit ({', '.join(meta['candidates'])})")
            continue
        rec = records.get(name)
        if rec is None:
            print(f"{name}: no record in audit.json yet; checking the witness only")
            rec = {"verdict": "keep", "reason": "", "spec_quote": ["(none yet)"], "input_limits": [], "effect": ""}
            probs = []
        else:
            probs = record_problems(rec, ctx)
            print(f"{name}: record " + ("OK" if not probs else "PROBLEMS:\n  - " + "\n  - ".join(probs)))
            if rec.get("verdict") != "keep":
                continue
        wsrc = read_or_none(sb / "witness" / f"{name}.py")
        if wsrc is None:
            print(f"{name}: no witness/{name}.py")
            continue
        w = witness.check(ctx.golden, (sb / "mutants" / f"{name}.v").read_text(), wsrc, top)
        if w.get("refused"):
            print(f"{name}: witness REFUSED by the suite rules: " + "; ".join(w["refused"]))
            continue
        r = w["icarus"]
        print(f"{name}: witness on golden: {r['golden']}"
              + (f" (failed {r['golden_failed_tests']}: {r['golden_failure']})" if r["golden"] != "pass" else ""))
        print(f"{name}: witness on the mutant: {r['mutant']}"
              + (f" (failed {r['mutant_failed_tests']}: {r['mutant_failure']})" if r["mutant"] == "fail" else ""))
        for k in ("golden_log_tail", "mutant_log_tail"):
            if r.get(k):
                print(f"{name}: {k.split('_')[0]} log tail:\n{r[k][-800:]}")
        print(f"{name}: {'golden passes and the mutant fails: OK' if w['ok'] else 'NOT a witness yet'}"
              + ("" if not probs else " (fix the record problems above too)"))


def cmd_final(a):
    sd, bd, rd = Path(a.design), Path(a.bugs), Path(a.records)
    top = json.loads((sd / "meta.json").read_text())["top"]
    ctx = Context((sd / f"{top}.v").read_text(), (sd / "spec.md").read_text(), top)
    for i in (int(x) for x in a.idx):
        rec_p = rd / f"m{i:04d}.json"
        rec = json.loads(rec_p.read_text()) if rec_p.exists() else None
        r = evaluate(rec, read_or_none(rd / f"m{i:04d}_witness.py"), (bd / "sources" / f"m{i:04d}.v").read_text(),
                     ctx)
        print(json.dumps({"idx": i, **r}), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sandbox")
    s.add_argument("sandbox")
    s.add_argument("ids", nargs="+")
    f = sub.add_parser("final")
    f.add_argument("design")
    f.add_argument("bugs")
    f.add_argument("records")
    f.add_argument("idx", nargs="+")
    a = ap.parse_args()
    {"sandbox": cmd_sandbox, "final": cmd_final}[a.cmd](a)


if __name__ == "__main__":
    main()
