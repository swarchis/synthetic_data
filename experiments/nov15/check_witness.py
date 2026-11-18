#!/usr/bin/env python3
"""Check one audited candidate exactly as select_bugs.py freeze will (for the auditor's own use).

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 experiments/nov15/check_witness.py <seed> <idx> [<idx> ...]

Per candidate: audit record present with verdict keep, every spec_quote found verbatim in spec.md (whitespace
and backticks ignored), witness test allowed by the suite rules (top-level ports only), passes on golden,
fails on the mutant. Prints one line per candidate.
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from testgen import check_source, first_failure, run_test   # noqa: E402

seed, idxs = sys.argv[1], [int(x) for x in sys.argv[2:]]
sd = ROOT / "designs_nov15" / seed
top = json.loads((sd / "meta.json").read_text())["top"]
golden = (sd / f"{top}.v").read_text()
norm = lambda s: " ".join(s.replace("`", "").split()).lower()
spec = norm((sd / "spec.md").read_text())
d = ROOT / "experiments" / "nov15" / "bugs" / seed


def one(i):
    rp, wp = d / "audit" / f"m{i:04d}.json", d / "audit" / f"m{i:04d}_witness.py"
    if not rp.exists():
        return f"m{i:04d}: no audit record"
    rec = json.loads(rp.read_text())
    if rec.get("verdict") != "keep":
        return f"m{i:04d}: verdict {rec.get('verdict')} ({rec.get('reason', '')[:80]})"
    q = rec.get("spec_quote") or []
    q = q if isinstance(q, list) else [q]
    missing = [x for x in q if norm(x) not in spec]
    if not q or missing:
        return f"m{i:04d}: QUOTE NOT FOUND: {missing[:1] or 'empty'}"
    if not wp.exists():
        return f"m{i:04d}: no witness file"
    test = wp.read_text()
    if bad := check_source(test):
        return f"m{i:04d}: WITNESS REFUSED: {bad[:4]}"
    g = run_test(golden, test, top)
    m = run_test((d / "sources" / f"m{i:04d}.v").read_text(), test, top)
    ok = g["status"] == "pass" and m["status"] == "fail"
    extra = "" if ok else f" golden_failed={g['failed'][:3]} {first_failure(g['log'])[:120]}"
    return f"m{i:04d}: {'OK' if ok else 'FAIL'} golden={g['status']} mutant={m['status']}{extra}"


with ThreadPoolExecutor(6) as pool:
    for line in pool.map(one, idxs):
        print(line, flush=True)
