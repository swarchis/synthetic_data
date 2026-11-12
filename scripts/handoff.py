"""Hand spec-only test-writing tasks ("suite requests") to an outside agent, and grade what comes back.

Export (no model code runs; host or container):
    python3 scripts/handoff.py export --designs heldout --suites-per-design 2 --out <dir>
  --designs: comma-separated design names, or "heldout" / "practice" (experiments/pilot_prep/split.json).
  One folder per suite request, <design>-<k>/:
    INSTRUCTIONS.md       what to write, tool versions, where to put the file, the rules our API models get
    spec.md               the design's specification (the same text our API models get)
    module_header.v       the top module's header (ports and parameters), no implementation
    test_dut_skeleton.py  the starting test file our API models get
    request.json          request id, design, top module, suite index
    tests/                empty; the agent saves its suite as tests/test_dut.py
  plus README.md and manifest.json at the top. The leak check then runs on the whole folder (export fails if it
  finds anything).

Leak check (also on its own, e.g. on the folder you are about to send):
    python3 scripts/handoff.py check-leaks --dir <dir>
  Fails (exit 1) if any file in the folder has a hidden file's name, an internal task id, the exact content of a
  hidden file, or 3 consecutive significant lines from a design's golden RTL (outside the module header we hand
  out), from any of its buggy versions, or from its hidden tests. Lines shared with the skeleton we hand out
  count as allowed boilerplate.

Grade (the suites are outside code: only in the no-network container, without .env; grade refuses otherwise):
    docker run --rm --network none --memory 8g --pids-limit 1024 -v "$(pwd)/scripts":/work/scripts:ro \\
        -v "$(pwd)/tasks":/work/tasks:ro -v "$(pwd)/tasks_gen":/work/tasks_gen:ro -v "<returned folder>":/in:ro \\
        -v "<our export folder>":/expected:ro -v "<results folder>":/out \\
        rtl-env python3 scripts/handoff.py grade --in /in --expected /expected --out /out [--label nex]
  --expected is what we sent (our export folder, or its manifest.json), so the returned copy cannot drop, add or
  relabel requests. For each exported request, tests/test_dut.py is graded with run_testgen.py's suite grader: the
  same 40 hidden buggy versions per design that run_testgen picks, strict and partial scores. A missing folder or
  file, or a symlink, is graded as no answer; other files are ignored; changed request files are noted. Writes one
  run folder per task set in the format of run_testgen runs (config.json, answers.jsonl, mutants.json,
  results.jsonl, summary.txt): <out>/main for designs
  in tasks/, <out>/<design> for each design in tasks_gen/<design>/. Plus <out>/summary.txt over everything.
  An optional run_info.json in a request folder ({"agent", "minutes", "cost_usd", ...}) is copied into the
  answer row. Grading resumes; it refuses a results folder that holds different answers.
"""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import run_testgen                                                     # noqa: E402
from testgen import MAKEFILE, SEED, TIMEOUT, header, skeleton          # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SPLIT = ROOT / "experiments" / "pilot_prep" / "split.json"
FORMAT = "rtl-env handoff v1"
MUTANTS = 40
ANSWER = "tests/test_dut.py"
PROTECTED = ("INSTRUCTIONS.md", "spec.md", "module_header.v", "test_dut_skeleton.py", "request.json")
# File names that only hidden material has. An exported folder holding any of these is a leak.
HIDDEN_NAMES = {"golden.v", "buggy.v", "mutants.json", "diff.json", "configs.json", "meta.json", "variants.json",
                "survivors.txt", "area.json", "stats.json", "simulated.jsonl", "results.jsonl", "answers.jsonl"}
TASK_ID = re.compile(r"\bt_[0-9a-f]{10}\b")
MIN_LINE = 12          # a line shorter than this (after collapsing spaces) is too generic to fingerprint
SHINGLE = 3            # consecutive significant lines that make a leak


# ------------------------------------------------------------------ designs and their tasks
def load_split():
    return json.loads(SPLIT.read_text())


def resolve_designs(spec):
    if spec in ("heldout", "practice"):
        return list(load_split()[spec])
    names = [s.strip() for s in spec.split(",") if s.strip()]
    known = {p.name for p in (ROOT / "designs").iterdir() if p.is_dir()}
    bad = [n for n in names if n not in known]
    if bad:
        sys.exit(f"unknown design(s): {', '.join(bad)}")
    return names


def tasks_root(design):
    """Where a design's tasks live: tasks_gen/<design>/ for the AI-written designs, else tasks/."""
    gen = ROOT / "tasks_gen" / design
    return gen if gen.is_dir() else ROOT / "tasks"


def design_tasks(design):
    """All task folders of a design (sorted), and its prompt task: the first bug task, as run_testgen picks it."""
    root = tasks_root(design)
    tasks, bugs = [], []
    for t in sorted(root.glob("t_*")):
        m = json.loads((t / "meta.json").read_text())
        if m["seed"] == design:
            tasks.append(t)
            if m["task_type"] in ("bugfix", "multibug"):
                bugs.append(t)
    if not bugs:
        sys.exit(f"{design}: no bug tasks under {root} (build the tasks first)")
    assert bugs[0] == run_testgen.bug_tasks({"tasks": str(root), "seeds": design})[design][0]
    return tasks, bugs[0]


# ------------------------------------------------------------------ export
def instructions(req_id, top, n_bugs="up to 40"):
    """INSTRUCTIONS.md: run_testgen's suite prompt with the spec, header and skeleton moved to their own files.
    The rules are run_testgen.RULES itself (generated from testgen.py's allow and ban lists), with only the two
    lines about the reply format changed for a file-based answer."""
    paragraphs = run_testgen.SUITE_PROMPT.split("\n\n")
    first, second = paragraphs[0], paragraphs[1]
    assert first.startswith("Write a cocotb test suite") and second.startswith("The suite is run"), \
        "run_testgen.SUITE_PROMPT changed: update handoff.instructions()"
    rules = run_testgen.RULES.format(top=top, timeout=TIMEOUT)
    swaps = [("- Start from the skeleton below; keep, change, or replace its helpers.",
              "- Start from the skeleton in `test_dut_skeleton.py`; keep, change, or replace its helpers."),
             ("- Reply with the complete test file in a single ```python code block.",
              f"- Save the complete test file as `{ANSWER}`.")]
    for old, new in swaps:
        assert rules.count(old) == 1, f"run_testgen.RULES changed: {old!r} not found; update handoff.instructions()"
        rules = rules.replace(old, new)
    intro = " ".join(first.split())
    for old, new in (("specified below", "specified in `spec.md`"),
                     ("its specification and its module header",
                      "its specification (`spec.md`) and its module header (`module_header.v`)")):
        assert intro.count(old) == 1, f"run_testgen.SUITE_PROMPT changed: {old!r}; update handoff.instructions()"
        intro = intro.replace(old, new)
    makefile = MAKEFILE.format(top=top).rstrip("\n")
    return f"""# Suite request {req_id}: a cocotb test suite for `{top}`

{intro}

{second}

## Files in this folder

| File | What it is |
|---|---|
| `spec.md` | the specification |
| `module_header.v` | the top module's header: its ports and parameters |
| `test_dut_skeleton.py` | a starting test file: clock, reset, input defaults (and bus helpers where the design has one) |
| `tests/` | your answer goes here |

## What to return

Save the complete suite as **`{ANSWER}`** (one file). Only that file is graded; any other file in `tests/` is
ignored. Do not change the other files in this folder.

## Work from this folder only

Write the suite from the files in this folder. Do not search for, download, read or run any implementation of this
design, including any open-source original its specification mentions, and do not look for one online. The task
measures how well a suite can be written from the specification alone.

## Rules (the same rules our API models get)

```text
{rules.rstrip()}
```

## How it is graded

- Environment: Icarus Verilog 12.0, cocotb 2.1.0, Python 3.12 (Ubuntu 24.04 Docker image).
- Your file runs as `test_dut.py` with this Makefile, once on a correct implementation and once on each of
  the hidden buggy versions ({n_bugs} for this design), with the design's default parameters and
  `COCOTB_RANDOM_SEED={SEED}`:

```make
{makefile}
```

- Each run gets {TIMEOUT} seconds of wall-clock time. A run that does not finish fails on the correct
  implementation, and does not count as catching a buggy version, so make a hang fail a test instead.
- Strict score: the share of the buggy versions in which at least one test fails, and 0 if any test
  fails on the correct implementation. Partial score: the same share, counting only the tests that pass on the
  correct implementation.
- A file that breaks the rules above is refused and scores 0.
"""


def readme(n, designs):
    return f"""# Suite requests ({n})

Each folder is one request: write a cocotb test suite from the spec, for a design whose implementation you do not
get. Read `INSTRUCTIONS.md` in the folder, then save the suite as `{ANSWER}` inside that same folder. Each folder
is independent; folders for the same design are separate attempts.

Work from each folder's files only: do not search for, download or run any implementation of these designs,
including open-source originals a spec mentions, and do not look for one online.

Return the whole folder tree as it is, with the `{ANSWER}` files added. If you want time or cost in the report,
add a `run_info.json` to a folder, for example `{{"agent": "NEX 1.4", "minutes": 12.5, "cost_usd": 0.80}}`.

Designs: {", ".join(designs)}.
"""


def cmd_export(args):
    designs = resolve_designs(args.designs)
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} exists and is not empty; choose a new folder")
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"format": FORMAT, "created": datetime.now().isoformat(timespec="seconds"),
                "suites_per_design": args.suites_per_design, "requests": []}
    for d in designs:
        _, prompt_task = design_tasks(d)
        meta = json.loads((prompt_task / "meta.json").read_text())
        top = meta["top"]
        spec = (prompt_task / "spec.md").read_text().strip() + "\n"
        bugs = len([t for t in design_tasks(d)[0]
                    if json.loads((t / "meta.json").read_text())["task_type"] in ("bugfix", "multibug")])
        n_bugs = (f"up to {min(MUTANTS, bugs)}" if (prompt_task / "tests" / "configs.json").exists()
                  else str(min(MUTANTS, bugs)))
        head = header(prompt_task)
        skel = skeleton(prompt_task)
        for k in range(args.suites_per_design):
            req_id = f"{d}-{k}"
            folder = out / req_id
            (folder / "tests").mkdir(parents=True)
            (folder / "INSTRUCTIONS.md").write_text(instructions(req_id, top, n_bugs))
            (folder / "spec.md").write_text(spec)
            (folder / "module_header.v").write_text(head)
            (folder / "test_dut_skeleton.py").write_text(skel)
            (folder / "request.json").write_text(json.dumps(
                {"format": FORMAT, "request": req_id, "design": d, "top": top, "suite_index": k}, indent=1) + "\n")
            manifest["requests"].append({"request": req_id, "design": d, "top": top, "suite_index": k})
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    (out / "README.md").write_text(readme(len(manifest["requests"]), designs))
    print(f"exported {len(manifest['requests'])} requests for {len(designs)} designs to {out}")
    leaks = check_leaks(out, designs)
    if leaks:
        print("\nLEAK CHECK FAILED; do not send this folder:")
        for line in leaks[:50]:
            print("  " + line)
        sys.exit(1)
    print("leak check: clean")


# ------------------------------------------------------------------ leak check
def significant(text):
    """Lines worth fingerprinting: whitespace collapsed, at least MIN_LINE characters, not a bare comment."""
    out = []
    for raw in text.splitlines():
        s = re.sub(r"\s+", " ", raw).strip()
        if len(s) >= MIN_LINE and not s.startswith(("//", "#", "*", "/*")):
            out.append(s)
    return out


def shingles(text):
    lines = significant(text)
    return {"\n".join(lines[i:i + SHINGLE]) for i in range(len(lines) - SHINGLE + 1)}


def hidden_material(design):
    """(shingles, whole-file hashes, task ids, allowed shingles) for a design. Hidden: the golden RTL, every buggy,
    incomplete or header-only version, the hidden tests and the seed's own files. Allowed: what we hand out on
    purpose and generate ourselves (the module header, the skeleton, the grading Makefile), so a hidden file that
    shares lines with them is not a leak."""
    tasks, prompt_task = design_tasks(design)
    top = json.loads((prompt_task / "meta.json").read_text())["top"]
    allowed = shingles(header(prompt_task)) | shingles(skeleton(prompt_task)) | shingles(MAKEFILE.format(top=top))
    sh, hashes, ids = set(), set(), set()
    files = [prompt_task / "golden.v"]
    for t in tasks:
        ids.add(t.name)
        files += [f for f in t.glob("*.v")]
        files += [f for f in (t / "tests").glob("*") if f.is_file()]
    files += [f for f in (ROOT / "designs" / design).iterdir()
              if f.is_file() and f.name not in ("spec.md", "LICENSE", "NOTICE.md", "meta.json", "spec_rules.md")]
    seen = set()
    for f in files:
        data = f.read_bytes()
        h = hashlib.sha256(data).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        hashes.add(h)
        sh |= shingles(data.decode(errors="replace"))
    return sh, hashes, ids, allowed


def check_leaks(folder, designs=None):
    """Problems found in an exported folder (empty list = clean)."""
    folder = Path(folder)
    if designs is None:
        manifest = json.loads((folder / "manifest.json").read_text())
        designs = sorted({r["design"] for r in manifest["requests"]})
    hidden_sh, hidden_hash, hidden_ids, allowed = set(), set(), set(), set()
    for d in designs:
        s, h, i, a = hidden_material(d)
        hidden_sh |= s
        hidden_hash |= h
        hidden_ids |= i
        allowed |= a
    problems = []
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        rel = f.relative_to(folder)
        data = f.read_bytes()
        text = data.decode(errors="replace")
        if f.name in HIDDEN_NAMES:
            problems.append(f"{rel}: file name {f.name} is a hidden file's name")
        if f.suffix == ".v" and f.name != "module_header.v":
            problems.append(f"{rel}: a Verilog file other than module_header.v")
        if hashlib.sha256(data).hexdigest() in hidden_hash:
            problems.append(f"{rel}: identical to a hidden file")
        ids = set(TASK_ID.findall(text)) & hidden_ids
        if ids:
            problems.append(f"{rel}: contains internal task id(s) {sorted(ids)[:3]}")
        hits = (shingles(text) & hidden_sh) - allowed
        if hits:
            first = sorted(hits)[0].replace("\n", " | ")
            problems.append(f"{rel}: {len(hits)} run(s) of {SHINGLE} lines from hidden material, e.g. {first[:160]!r}")
    return problems


def cmd_check_leaks(args):
    designs = resolve_designs(args.designs) if args.designs else None
    problems = check_leaks(args.dir, designs)
    if problems:
        print("LEAK CHECK FAILED:")
        for p in problems[:100]:
            print("  " + p)
        sys.exit(1)
    print(f"leak check: clean ({sum(1 for p in Path(args.dir).rglob('*') if p.is_file())} files)")


# ------------------------------------------------------------------ grade
def load_expected(path):
    """{request id: request} from what we exported: the export folder (or its manifest.json), never the returned
    copy, so a returned folder cannot drop, add or relabel requests. Also the exported files' hashes, when the
    export folder itself is given, to note which returned files were changed."""
    path = Path(path)
    manifest = path / "manifest.json" if path.is_dir() else path
    reqs = {r["request"]: r for r in json.loads(manifest.read_text())["requests"]}
    hashes = {}
    if path.is_dir():
        for name in reqs:
            for f in PROTECTED:
                if (path / name / f).is_file():
                    hashes[(name, f)] = hashlib.sha256((path / name / f).read_bytes()).hexdigest()
    return reqs, hashes


def safe_file(folder, rel):
    """folder/rel if it is a regular file reached without any symlink inside the folder, else None."""
    p = Path(folder)
    for part in Path(rel).parts:
        p = p / part
        if p.is_symlink():
            return None
    return p if p.is_file() else None


def read_info(folder):
    """The optional run_info.json, as far as it is readable: a bad file is reported and ignored, never fatal."""
    f = safe_file(folder, "run_info.json")
    if f is None:
        return {}, None
    try:
        info = json.loads(f.read_text(errors="replace"))
        if not isinstance(info, dict):
            raise ValueError("not a JSON object")
    except ValueError as e:
        return {}, f"run_info.json ignored ({e})"
    for key in ("cost_usd", "minutes", "api_equivalent_cost_usd"):
        if key in info:
            try:
                info[key] = float(info[key])
            except (TypeError, ValueError):
                info.pop(key)
    return info, None


def read_requests(inp, expected, hashes):
    """One entry per expected request. A missing folder or answer is graded as no answer; returned folders that
    were not requested are listed and ignored."""
    inp = Path(inp)
    returned = {q.name for q in inp.iterdir() if q.is_dir() and not q.is_symlink()}
    for extra in sorted(returned - set(expected)):
        if (inp / extra / "request.json").exists():
            print(f"  {extra}: not one of the exported requests; ignored", flush=True)
    reqs = []
    for name, r in sorted(expected.items()):
        p = inp / name
        notes = []
        if name not in returned:
            print(f"  {name}: folder not returned; graded as no answer", flush=True)
            reqs.append({"dir": p, "req": r, "code": None, "notes": ["request folder not returned"], "info": {}})
            continue
        rj = safe_file(p, "request.json")
        try:
            got = json.loads(rj.read_text()) if rj else None
        except ValueError:
            got = None
        if not got or any(got.get(k) != r[k] for k in ("request", "design", "suite_index")):
            notes.append("request.json missing or changed (graded as the exported request)")
        changed = [f for f in PROTECTED if (name, f) in hashes and (
            safe_file(p, f) is None or hashlib.sha256(safe_file(p, f).read_bytes()).hexdigest() != hashes[(name, f)])]
        if changed:
            notes.append("changed or removed: " + ", ".join(changed))
        answer = safe_file(p, ANSWER)
        if answer is None and (p / ANSWER).is_symlink():
            notes.append(f"{ANSWER} is a symlink; not read")
        code = None
        if answer is not None:
            code = answer.read_bytes().decode("utf-8", errors="replace")
            if code.startswith("\ufeff"):                     # a UTF-8 byte-order mark; Python itself ignores it
                code = code[1:]
        else:
            stray = sorted(str(f.relative_to(p)) for f in p.rglob("*.py")
                           if f.is_file() and f.name != "test_dut_skeleton.py" and not f.is_symlink())
            if stray:
                notes.append(f"no {ANSWER}; python files elsewhere (not graded): " + ", ".join(stray[:5]))
        extra = sorted(str(f.relative_to(p)) for f in (p / "tests").rglob("*") if f.is_file()
                       and str(f.relative_to(p)) != ANSWER) if (p / "tests").is_dir() else []
        if extra:
            notes.append("ignored in tests/: " + ", ".join(extra[:10]))
        info, bad = read_info(p)
        if bad:
            notes.append(bad)
        reqs.append({"dir": p, "req": r, "code": code, "notes": notes, "info": info})
    return reqs


class _Parser:
    def error(self, msg):
        sys.exit(msg)


def isolated():
    """Why grading must not run here (None if it may): outside code runs only in a container without network
    and without API keys."""
    import os
    keys = set(getattr(run_testgen, "KEY_VARS", {}).values()) | {k for k in os.environ if k.endswith("_API_KEY")}
    if any(os.environ.get(k) for k in keys) or (ROOT / ".env").exists():
        return "an API key is reachable (environment or .env)"
    if not Path("/.dockerenv").exists():
        return "not inside a Docker container"
    routes = Path("/proc/net/route")          # with --network none it holds only its header line
    if routes.exists() and len([l for l in routes.read_text().splitlines() if l.strip()]) > 1:
        return "the container has a network route (use --network none)"
    return None


def cmd_grade(args):
    why = isolated()
    if why:
        sys.exit(f"refusing to grade outside code: {why}. Run the documented docker command (rtl-env image, "
                 "--network none, only scripts/, tasks/, tasks_gen/ and the in/expected/out folders mounted)")
    expected, hashes = load_expected(args.expected)
    reqs = read_requests(args.input, expected, hashes)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    groups = defaultdict(list)
    for q in reqs:
        root = tasks_root(q["req"]["design"])
        groups["main" if root == ROOT / "tasks" else root.name].append(q)
    others = {p.name for p in out.iterdir() if (p / "answers.jsonl").exists()} - set(groups)
    if others:
        sys.exit(f"{out} already holds other graded runs ({', '.join(sorted(others))}); grade into a new --out folder")
    summaries = []
    for name, items in sorted(groups.items()):
        run_dir = out / name
        root = tasks_root(items[0]["req"]["design"])
        rows = []
        for q in items:
            d, k = q["req"]["design"], q["req"]["suite_index"]
            _, prompt_task = design_tasks(d)
            row = {"task_id": f"{d}#{k}", "seed": d, "task_type": "suite", "label": "suite",
                   "prompt_task": prompt_task.name, "status": "answered", "code": q["code"],
                   "cost": float(q["info"].get("cost_usd") or 0.0), "request": q["req"]["request"]}
            for key in ("agent", "model", "effort", "minutes", "input_tokens", "output_tokens", "num_turns",
                        "api_equivalent_cost_usd"):
                if key in q["info"]:
                    row[key] = q["info"][key]
            if "status" in q["info"]:
                row["agent_status"] = q["info"]["status"]
            if q["notes"]:
                row["handoff_notes"] = q["notes"]
                print(f"  {q['req']['request']}: " + "; ".join(q["notes"]), flush=True)
            rows.append(row)
        ids = [r["task_id"] for r in rows]
        assert len(ids) == len(set(ids)), f"two requests with the same design and suite index in {name}"
        answers_text = "".join(json.dumps(r) + "\n" for r in rows)
        if (run_dir / "answers.jsonl").exists():
            if (run_dir / "answers.jsonl").read_text() != answers_text:
                sys.exit(f"{run_dir} already holds different answers; grade into a new --out folder")
        else:
            run_dir.mkdir(parents=True, exist_ok=True)
            seeds = sorted({r["seed"] for r in rows})
            config = {"model": f"handoff:{args.label}", "effort": "n/a", "mode": "suite",
                      "prompt_version": f"handoff-{run_testgen.SUITE_PROMPT_VERSION}",
                      "started": datetime.now().isoformat(timespec="seconds"), "tasks": str(root),
                      "seeds": ",".join(seeds), "per_seed": 5,
                      "samples": max(sum(r["seed"] == s for r in rows) for s in seeds), "max_output": None,
                      "price_in": 0.0, "price_out": 0.0, "budget": 0.0,
                      "handoff": {"format": FORMAT, "in": str(Path(args.input)), "expected": str(Path(args.expected)),
                                  "label": args.label}}
            (run_dir / "config.json").write_text(json.dumps(config, indent=2) + "\n")
            (run_dir / "answers.jsonl").write_text(answers_text)
        print(f"== {name}: {len(rows)} suites -> {run_dir}", flush=True)
        run_testgen.cmd_grade(SimpleNamespace(run_dir=str(run_dir), jobs=args.jobs, mutants=MUTANTS), _Parser())
        summaries.append(run_dir)
    write_overall(out, summaries, args.label)


def write_overall(out, run_dirs, label):
    rows = []
    for rd in run_dirs:
        rows += run_testgen.read_rows(rd / "results.jsonl")
    by = defaultdict(list)
    for r in rows:
        by[r["seed"]].append(r)
    mean = lambda xs: 100 * sum(xs) / max(len(xs), 1)
    lines = [f"agent      handoff:{label}",
             f"suites     {len(rows)} over {len(by)} designs",
             f"strict     {mean([r['score'] for r in rows]):.1f}% mean (0 unless the suite passes on the correct design)",
             f"partial    {mean([r['partial_score'] for r in rows]):.1f}% mean (tests that fail on the correct design dropped)",
             "outcomes   " + ", ".join(f"{k} {v}" for k, v in Counter(r["status"] for r in rows).most_common()),
             "", "by design (strict mean; partial mean; each suite strict/partial)"]
    for d, rs in sorted(by.items()):
        lines.append(f"  {d:<16} {mean([r['score'] for r in rs]):5.1f}%  {mean([r['partial_score'] for r in rs]):5.1f}%   "
                     + " ".join(run_testgen.suite_cell(r) for r in rs))
    lines += ["", "run folders: " + ", ".join(str(Path(rd).name) for rd in run_dirs)]
    text = "\n".join(lines) + "\n"
    (Path(out) / "summary.txt").write_text(text)
    print("\n" + text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--designs", required=True, help='comma-separated names, or "heldout" / "practice"')
    e.add_argument("--suites-per-design", type=int, default=1)
    e.add_argument("--out", required=True)
    c = sub.add_parser("check-leaks")
    c.add_argument("--dir", required=True)
    c.add_argument("--designs", help="default: the designs in the folder's manifest.json")
    g = sub.add_parser("grade")
    g.add_argument("--in", dest="input", required=True, help="the returned folder")
    g.add_argument("--expected", required=True, help="what we exported: the export folder or its manifest.json "
                   "(not the returned copy); for self-scoring your own folder, the same path as --in")
    g.add_argument("--out", required=True)
    g.add_argument("--label", default="agent", help="names the run (e.g. nex, claude-opus-5-5)")
    g.add_argument("--jobs", type=int, default=None)
    args = ap.parse_args()
    if args.cmd == "export":
        if args.suites_per_design < 1:
            ap.error("--suites-per-design must be at least 1")
        cmd_export(args)
    elif args.cmd == "check-leaks":
        cmd_check_leaks(args)
    else:
        import os
        args.jobs = args.jobs or os.cpu_count()
        cmd_grade(args)


if __name__ == "__main__":
    main()
