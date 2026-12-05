#!/usr/bin/env python3
"""hard_ab step 5: record one fix round's changes (PREREG "Fixes": every change goes in SPEC_CHANGES.md with its arm,
before any kill rate is measured).

    python3 -B experiments/hard_ab/step5_fixdiff.py <seed> --arm <A|B> --round <k> --inputs <inputs folder> \
        --fixed <the fixer's work folder> --transcripts <the fix workflow's transcript dir> [--write]

Reads the fixer's result (label fix<k>) from the workflow journal, compares the fixer's spec.md, <top>.v and diff.json
with the inputs folder's, and prints the unified diffs. It stops if no file changed, or if a file the fixer lists as
changed did not change (or the reverse). With --write it also saves the diffs to
results/hard_ab/step5/<seed>/fix<k>.diff and appends a section to experiments/hard_ab/SPEC_CHANGES.md: the design,
its arm, the round, each defect (id, what it covers, files, change, why) and each file's sha256 before and after.
Nothing is applied to any design here; step5_install.py does that after the gate and the install build pass.
"""

import argparse
import difflib
import hashlib
import html
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
from step5_collect import load  # noqa: E402

SPEC_CHANGES = HERE / "SPEC_CHANGES.md"
HEAD = """# hard_ab step 5: changes to the designs

Written only by `experiments/hard_ab/step5_fixdiff.py`, one section per fix round, appended in order. Each section
gives the design, its arm, the defects the fixer grouped (one per distinct root cause), and the sha256 of each changed
file before and after. The diffs are in `results/hard_ab/step5/<seed>/fix<k>.diff`.
"""


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seed")
    ap.add_argument("--arm", required=True)
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--fixed", required=True)
    ap.add_argument("--transcripts", required=True)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    inputs, fixed = Path(a.inputs), Path(a.fixed)
    manifest = json.loads((inputs.parent / "manifest.json").read_text())
    top = manifest["top"]
    names = ["spec.md", f"{top}.v", "diff.json"]
    res = load(a.transcripts).get(f"fix{a.round}", {}).get("result")
    if not res:
        sys.exit(f"no fixer result labelled fix{a.round} in {a.transcripts}")
    diffs, changed, shas = [], [], {}
    for n in names:
        old = (inputs / n).read_text()
        new = (fixed / n).read_text() if (fixed / n).exists() else None
        if new is None:
            sys.exit(f"{fixed / n} is missing: the fixer must leave all three files in its work folder")
        if new != old:
            changed.append(n)
            shas[n] = {"before": sha(old), "after": sha(new)}
            diffs.append("".join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                                      f"before/{n}", f"after/{n}", n=3)))
    listed = sorted({Path(f).name for f in res.get("changed_files", [])})
    if not changed:
        sys.exit("the fixer changed none of spec.md, the RTL and diff.json")
    if sorted(changed) != listed:
        sys.exit(f"the fixer lists {listed} as changed, but {sorted(changed)} differ from the inputs")
    text = "\n".join(diffs)
    print(text)
    if json.loads((fixed / "diff.json").read_text()) is None:
        sys.exit("diff.json does not parse")
    if not a.write:
        print(f"(not written; {len(changed)} files changed: {changed})")
        return
    out = REPO / "results" / "hard_ab" / "step5" / a.seed / f"fix{a.round}.diff"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    lines = [f"\n## {a.seed} (arm {a.arm}), fix round {a.round}\n",
             f"- Written {datetime.now().astimezone().isoformat(timespec='seconds')}; diffs in "
             f"`results/hard_ab/step5/{a.seed}/fix{a.round}.diff`.",
             f"- Files: " + "; ".join(f"`{n}` {shas[n]['before'][:12]} -> {shas[n]['after'][:12]}" for n in changed),
             f"- Defects: {len(res['defects'])}.", ""]
    for d in res["defects"]:
        files = ", ".join(Path(f).name for f in d["files"])
        lines.append(f"  - **{d['id']}** ({files}; covers {', '.join(d['covers'])}): {html.unescape(d['change'])} "
                     f"Why: {html.unescape(d['why'])}")
    if not SPEC_CHANGES.exists():
        SPEC_CHANGES.write_text(HEAD)
    with SPEC_CHANGES.open("a") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {out} and a section of {SPEC_CHANGES}")


if __name__ == "__main__":
    main()
