#!/usr/bin/env python3
"""hard_ab: append one dated section of sha256 hashes to experiments/hard_ab/FROZEN.md.

    python3 experiments/hard_ab/freeze.py "<section title>" [--note "<text>"] [--print] <file or folder> ...

A folder is hashed file by file (sorted, recursively; __pycache__ and .DS_Store skipped). Each line gives the path,
the sha256, the size and the file's git state, so a later reader can tell which inputs exist only in the working
tree: "clean" (git ls-files lists it and git status shows no change), "modified (<status>)", "untracked", or
"ignored (not in git)" for a path .gitignore covers. Sections are only ever appended: an earlier freeze is never
rewritten. Every hash in FROZEN.md comes from this script. --print prints the section and leaves FROZEN.md as it is.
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


def git_states():
    """{path: status code} for every path git status lists, ignored ones included, and the set of tracked paths."""
    status, fields = {}, iter(git("status", "--porcelain", "-z", "--ignored", "--untracked-files=all").split("\0"))
    for f in fields:
        if f:
            status[f[3:]] = f[:2]
            if "R" in f[:2] or "C" in f[:2]:
                next(fields, None)                  # a rename or copy: the next field is the old path
    return status, set(git("ls-files", "-z").split("\0")) - {""}


def git_state(rel, status, tracked):
    """A file's git state. It is clean only when git tracks it and git status shows no change."""
    st = status.get(rel)
    if st is None and rel not in tracked:           # listed only as a folder (for example a nested repository)
        st = next((s for p, s in status.items() if p.endswith("/") and rel.startswith(p)), None)
    if st == "!!":
        return "ignored (not in git)"
    if st == "??" or rel not in tracked:
        return "untracked"
    return "clean" if st is None else f"modified ({st.strip()})"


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
    ap.add_argument("--print", action="store_true", help="print the section; FROZEN.md is not changed")
    a = ap.parse_args()

    status, tracked = git_states()
    rows = []
    for arg in a.paths:
        for f in files_under((REPO / arg).resolve()):
            rel = str(f.relative_to(REPO))
            rows.append((rel, hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_size,
                         git_state(rel, status, tracked)))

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
    if a.print:
        print("\n".join(out))
        return
    with FROZEN.open("a") as fh:
        fh.write("\n".join(out) + "\n")
    print(f"appended '{a.title}' with {len(rows)} files to {FROZEN.relative_to(REPO)}")


if __name__ == "__main__":
    main()
