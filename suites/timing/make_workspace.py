#!/usr/bin/env python3
"""Create an agent workspace for one timing task: a fresh git repository holding only the task's public files,
in a single commit.

    python3 suites/timing/make_workspace.py <task dir> <new workspace dir>

The hidden part (task.json with the target, seeds and salt; meta.json with the injected breaks) is never
copied. The commit has a fixed author and date, so every workspace of a task has the same commit id.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    task, ws = Path(sys.argv[1]), Path(sys.argv[2])
    if ws.exists():
        sys.exit(f"{ws} exists")
    shutil.copytree(task / "public", ws, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "out", "smoke_out"))
    env = {**os.environ, "GIT_AUTHOR_NAME": "timing-suite", "GIT_AUTHOR_EMAIL": "tasks@example.invalid",
           "GIT_COMMITTER_NAME": "timing-suite", "GIT_COMMITTER_EMAIL": "tasks@example.invalid",
           "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "task"]):
        subprocess.run(cmd, cwd=ws, env=env, check=True, capture_output=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ws, capture_output=True, text=True).stdout.strip()
    print(f"{ws}: {head}")


if __name__ == "__main__":
    main()
