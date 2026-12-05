#!/usr/bin/env python3
"""hard_ab step 5: hand one round's confirmed defects to the fixer, or the fixes to the re-check reviewer.

    python3 -B experiments/hard_ab/step5_defects.py fix <roundN.json> --work <round work folder> --fix-round <k>
    python3 -B experiments/hard_ab/step5_defects.py recheck <fix diff> [<fix diff> ...] --work <round work folder>

fix: writes <work>/fix<k>/defects.json: every confirmed finding or structural issue (the item and both verdicts) and
every unreachable cluster (both refuters' and both reachability verifiers' reports). Stops if there is none, or if the
round has agents without a result (an incomplete round is rerun first, not fixed).
recheck: writes <work>/recheck/changes.diff, the given fix diffs joined in order.
"""

import argparse
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["fix", "recheck"])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--work", required=True)
    ap.add_argument("--fix-round", type=int, default=1)
    a = ap.parse_args()
    if a.mode == "recheck":
        out = Path(a.work) / "recheck" / "changes.diff"
        out.parent.mkdir(parents=True, exist_ok=False)
        out.write_text("\n".join(Path(f).read_text() for f in a.files))
        print(f"wrote {out}")
        return
    r = json.loads(Path(a.files[0]).read_text())
    if r["missing"]:
        sys.exit(f"{a.files[0]}: agents without a result {r['missing']}: rerun the round first")
    found = [{"id": f["id"], "source": f["source"], "item": f["item"], "spec_reader": f["reader"],
              "simulation": f["sim"]} for f in r["findings"] if f["confirmed"]]
    dead = [{"cluster": c["cluster"], "refuters": [c["directed"], c["search"]], "reachability": [c["reach1"], c["reach2"]]}
            for c in r["clusters"] if c["outcome"] == "unreachable"]
    if not found and not dead:
        sys.exit("no confirmed defects: nothing to fix")
    out = Path(a.work) / f"fix{a.fix_round}" / "defects.json"
    out.parent.mkdir(parents=True, exist_ok=False)
    out.write_text(json.dumps({"confirmed_findings": found, "unreachable_clusters": dead}, indent=1) + "\n")
    print(f"wrote {out}: {len(found)} confirmed findings or issues, {len(dead)} unreachable clusters")


if __name__ == "__main__":
    main()
