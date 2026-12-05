#!/usr/bin/env python3
"""hard_ab step 5: sort the access screen's flagged calls into known kinds, so only the rest is read by hand. Free,
read-only; it changes no verdict and no design.

    python3 -B experiments/hard_ab/step5_access_classes.py [--workflows <dir>] > results/hard_ab/step5/access_classes.md

For each "<seed> r<n> <run id> ..." line of results/hard_ab/step5/runs/runs.log (design rounds, not fix runs), it
reads that run's transcripts (<workflows>/<run id>), finds the flagged calls exactly as step5_access.py does (same
functions), and gives each flagged path one kind:
- "work root": the round's work folder itself (an ls, find or tree there shows the other agents' folder names); a
  call that also reads files there would name them and get its own flag;
- "brace": a path with {a,b} whose every expansion is allowed (the three tool files, for example; the screen cuts
  the word at its first comma, so the whole word is taken from the command);
- "sed suffix": `sed -i ''`, whose empty suffix the screen takes as the sed script, so the script is read as a path;
- "own task": a file in this session's tasks folder that the agent's own earlier Bash call started (its id appears
  in a tool result of that agent's own transcript);
- "container -w": a relative path in a command with `docker ... -w`, resolved by the screen on the host but in the
  container by Docker, where the same name exists in the agent's own work folder;
- "other": none of these; each is read by hand (listed in full; results/hard_ab/step5/access_other_read.md).
The screen sees paths only. One more kind of look it cannot see is counted apart: a Bash call that runs `docker ps`,
which lists the running containers, other agents' check commands among them (their mutant ids and folder names, not
file contents). Each such call is listed in full.
"""

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import step5_access as sa  # noqa: E402

RUNS = REPO / "results" / "hard_ab" / "step5" / "runs" / "runs.log"
WORKFLOWS = Path.home() / ".claude" / "projects" / "-Users-swarchisk--Downloads-rtl-env" / \
    "d585e866-5242-44ba-9716-b7543cc59f06" / "subagents" / "workflows"
ROOT = Path(os.path.realpath("/Users/Shared/rtl-env-gen/hard_ab_step5"))
BRACE = re.compile(r"\{([^{}]*)\}")
TASKS = re.compile(r"/tasks/([A-Za-z0-9]+)\.output$")


def expand(p):
    m = BRACE.search(p)
    if not m:
        return [p]
    return [x for alt in m.group(1).split(",") for x in expand(p[:m.start()] + alt + p[m.end():])]


def own_task_ids(path):
    """Task ids that appear in tool results of this agent's own transcript (its background Bash calls)."""
    ids = set()
    for line in open(path):
        j = json.loads(line)
        if j.get("type") != "user":
            continue
        content = j.get("message", {}).get("content")
        for b in content if isinstance(content, list) else []:
            if b.get("type") == "tool_result":
                text = json.dumps(b.get("content"))
                ids.update(re.findall(r"ID: ([A-Za-z0-9]+)", text))
                ids.update(re.findall(r"/tasks/([A-Za-z0-9]+)\.output", text))
    return ids


def kind(p, why, cmd, base, own, inputs, root, task_ids):
    r = os.path.realpath(p) if p.startswith("/") else p
    if r.rstrip("/") == str(base / "work"):
        return "work root"
    if "{" in p:                     # the screen cuts words at commas: take the whole word from the command
        m = re.search(re.escape(p) + r"[^\s;|&'\"]*", cmd)
        word = m.group(0) if m else p
        if "}" in word and all(sa.verdict(x, "read", own, inputs, base, root) is None for x in expand(word)):
            return "brace"
    if re.search(r"sed\s+-i\s*(''|\"\")", cmd) and not Path(p).exists():
        return "sed suffix"
    m = TASKS.search(p)
    if m and m.group(1) in task_ids:
        return "own task"
    if re.search(r"docker\s+run\b.*\s-w\s+/", cmd, re.S) and p.startswith("/") and under_work(r, base) \
            and (Path(own) / Path(r).name).exists():
        return "container -w"
    return "other"


def under_work(r, base):
    return sa.under(r, str(base / "work"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workflows", default=str(WORKFLOWS))
    a = ap.parse_args()
    runs = []
    for line in RUNS.read_text().splitlines():
        m = re.match(r"^(\S+) r(\d+) (wf_\S+) ", line)
        if m:
            runs.append((m.group(1), int(m.group(2)), m.group(3)))
    total = Counter()
    others, dps = [], []
    print("# hard_ab step 5: the access screen's flagged calls by kind\n")
    print("Made by `experiments/hard_ab/step5_access_classes.py`; see its docstring for the kinds.\n")
    print("| Design | Round | Run | Calls | Flagged calls | Flagged paths by kind | docker ps calls |")
    print("|---|---|---|---|---|---|---|")
    for seed, n, run in runs:
        tdir = Path(a.workflows) / run
        if not (tdir / "journal.jsonl").exists() and not list(tdir.glob("agent-*.jsonl")):
            print(f"| `{seed}` | {n} | {run} | transcripts not found | | | |")
            continue
        base = ROOT / seed / f"r{n}"
        inputs = str(base / "inputs")
        kinds, n_calls, n_flag, n_dps = Counter(), 0, 0, 0
        for f in sorted(tdir.glob("agent-*.jsonl")):
            meta = Path(str(f).replace(".jsonl", ".meta.json"))
            label = json.loads(meta.read_text()).get("description", f.stem) if meta.exists() else f.stem
            own = str(base / "work" / label.replace(":", "_"))
            task_ids = None
            for name, inp in sa.calls(f):
                n_calls += 1
                if name == "Bash" and re.search(r"\bdocker\s+(container\s+)?(ps|ls)\b", inp.get("command", "")):
                    n_dps += 1
                    dps.append((seed, n, label, inp["command"]))
                bad = [(p, why) for p, how in sa.paths_in(name, inp)
                       if (why := sa.verdict(p, how, own, inputs, base, ROOT))]
                if not bad:
                    continue
                n_flag += 1
                cmd = inp.get("command") or json.dumps(inp)
                if task_ids is None:
                    task_ids = own_task_ids(f)
                for p, why in sorted(set(bad)):
                    k = kind(p, why, cmd, base, own, inputs, ROOT, task_ids)
                    kinds[k] += 1
                    if k == "other":
                        others.append((seed, n, label, name, p, why, cmd))
        total.update(kinds)
        print(f"| `{seed}` | {n} | {run} | {n_calls} | {n_flag} | "
              + (", ".join(f"{k} {v}" for k, v in sorted(kinds.items())) or "none") + f" | {n_dps} |")
    print(f"\nAll rounds: " + (", ".join(f"{k} {v}" for k, v in sorted(total.items())) or "nothing flagged") + ".\n")
    print("## Other (each read by hand in access_other_read.md)\n")
    if not others:
        print("None.")
    for seed, n, label, name, p, why, cmd in others:
        print(f"- `{seed}` r{n} `{label}` {name}: `{p}` ({why}). Command: `{cmd[:600]!r}`")
    print("\n## docker ps calls\n")
    if not dps:
        print("None.")
    for seed, n, label, cmd in dps:
        print(f"- `{seed}` r{n} `{label}`: `{cmd[:400]!r}`")


if __name__ == "__main__":
    main()
