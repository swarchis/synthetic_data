#!/usr/bin/env python3
"""hard_ab: append one dated section of sha256 hashes to experiments/hard_ab/FROZEN.md.

    python3 experiments/hard_ab/freeze.py "<section title>" [--note "<text>"] <file or folder> ...

A folder is hashed file by file (sorted, recursively; __pycache__ and .DS_Store skipped). Each line gives the path,
the sha256, the size and the file's git state (tracked and clean, modified, or untracked), so a later reader can
tell which inputs exist only in the working tree. Sections are only ever appended: an earlier freeze is never
rewritten. Every hash in FROZEN.md comes from this script.
"""

import argparse
import hashlib
import subprocess
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FROZEN = Path(__file__).resolve().parent / "FROZEN.md"
SKIP = {"__pycache__", ".DS_Store"}


def git(*args):
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True).stdout


def files_under(p):
    if p.is_file():
        return [p]
    if not p.is_dir():
        raise SystemExit(f"not found: {p}")
    return sorted(f for f in p.rglob("*") if f.is_file() and not SKIP & set(f.relative_to(p).parts))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("title")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--note", default="")
    a = ap.parse_args()

    status = {}
    for line in git("status", "--porcelain", "--untracked-files=all").splitlines():
        status[line[3:].strip().strip('"')] = line[:2].strip()
    rows = []
    for arg in a.paths:
        for f in files_under((REPO / arg).resolve()):
            rel = str(f.relative_to(REPO))
            st = status.get(rel)
            state = "clean" if st is None else "untracked" if st == "??" else f"modified ({st})"
            rows.append((rel, hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_size, state))

    head = git("rev-parse", "HEAD").strip()
    branch = git("branch", "--show-current").strip()
    when = datetime.now().astimezone().isoformat(timespec="seconds")
    out = []
    if not FROZEN.exists():
        out.append("# hard_ab: frozen inputs\n\nWritten only by `experiments/hard_ab/freeze.py`, one section per freeze, "
                   "appended in order. A path's git state says whether the hashed bytes are in a commit.\n")
    out.append(f"\n## {a.title}\n\n- Frozen at {when}, branch `{branch}`, HEAD `{head}`.")
    if a.note:
        out.append(f"- {a.note}")
    out.append(f"- {len(rows)} files.\n\n| File | sha256 | Bytes | Git state |\n|---|---|---|---|")
    out += [f"| `{r}` | `{h}` | {n} | {s} |" for r, h, n, s in rows]
    with FROZEN.open("a") as fh:
        fh.write("\n".join(out) + "\n")
    print(f"appended '{a.title}' with {len(rows)} files to {FROZEN.relative_to(REPO)}")


if __name__ == "__main__":
    main()
