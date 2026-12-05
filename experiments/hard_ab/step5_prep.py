#!/usr/bin/env python3
"""hard_ab step 5: make one design's read-only inputs folder for the validity-gate agents (PREREG "What agents
see": spec.md, the RTL, diff.json and, where an agent judges a mutant, the mutant's diff; never the generator's
messages, calls or notes).

    python3 -B experiments/hard_ab/step5_prep.py <seed> [--designs designs_dec04] [--round 1] [--root <folder>]

Writes <root>/<seed>/r<round>/inputs/ (default root /Users/Shared/rtl-env-gen/hard_ab_step5): spec.md, <top>.v and
diff.json from <designs>/<seed>; survivors/ (every survivor's <id>.v and <id>.diff, and clusters.json, from
results/hard_ab/step5/<seed>/survivors, made by survivors.py); prompts/ (the role files from
experiments/hard_ab/prompts/validity). The folder is made read-only. <root>/<seed>/r<round>/manifest.json records
where each file came from and its sha256. An existing inputs folder is never overwritten: if it differs from what
this run would write, the script stops.
"""

import argparse
import hashlib
import json
import shutil
import stat
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PROMPTS = REPO / "experiments" / "hard_ab" / "prompts" / "validity"
SURV = REPO / "results" / "hard_ab" / "step5"
ROOT = Path("/Users/Shared/rtl-env-gen/hard_ab_step5")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def plan(seed, designs, surv_root):
    """The design's meta, [(source path, path inside inputs)], and its clusters."""
    d = REPO / designs / seed
    meta = json.loads((d / "meta.json").read_text())
    files = [(d / "spec.md", "spec.md"), (d / f"{meta['top']}.v", f"{meta['top']}.v"), (d / "diff.json", "diff.json")]
    s = surv_root / seed / "survivors"
    rows = json.loads((s / "survivors.json").read_text())
    if rows["golden_sha256"] != sha(d / f"{meta['top']}.v"):
        sys.exit(f"{seed}: survivors.json was made from another RTL than {designs}/{seed}/{meta['top']}.v")
    for r in rows["survivors"]:
        files += [(s / f"{r['id']}.v", f"survivors/{r['id']}.v"), (s / f"{r['id']}.diff", f"survivors/{r['id']}.diff")]
    files += [(s / "clusters.json", "survivors/clusters.json")]
    files += [(p, f"prompts/{p.name}") for p in sorted(PROMPTS.glob("*.md"))]
    return meta, files, json.loads((s / "clusters.json").read_text())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seed")
    ap.add_argument("--designs", default="designs_dec04")
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--survivors", default=str(SURV), help="survivors.py output root (default results/hard_ab/step5)")
    a = ap.parse_args()
    meta, files, clusters = plan(a.seed, a.designs, Path(a.survivors))
    base = Path(a.root) / a.seed / f"r{a.round}"
    inputs = base / "inputs"
    want = {rel: sha(src) for src, rel in files}
    if inputs.exists():
        have = {str(p.relative_to(inputs)): sha(p) for p in inputs.rglob("*") if p.is_file()}
        if have != want:
            sys.exit(f"{inputs} exists and differs from what this run would write; not touching it")
        print(f"{inputs}: already made, same content")
        return
    inputs.mkdir(parents=True)
    for src, rel in files:
        (inputs / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, inputs / rel)
    for p in sorted(inputs.rglob("*"), reverse=True) + [inputs]:
        p.chmod(p.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    manifest = {"seed": a.seed, "round": a.round, "designs": a.designs, "top": meta["top"],
                "files": [{"path": rel, "from": str(Path(src).resolve()), "sha256": want[rel]} for src, rel in files]}
    (base / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    n = sum(r.startswith("survivors/") and r.endswith(".v") for r in want)
    print(f"{inputs}: {len(want)} files ({n} survivors, {len(clusters)} clusters)")


if __name__ == "__main__":
    main()
