#!/usr/bin/env python3
"""Step 5 of the pilot prep: build dist/practice/, the practice package for an outside team, and check it for leaks.

    python3 experiments/pilot_prep/build_practice.py [--out dist/practice]

Contents (practice designs only, from experiments/pilot_prep/split.json):
  designs/<design>/   spec, correct RTL, our own tests (test_*.py, Makefile, diff.json), LICENSE / NOTICE.md
  tasks/<task id>/    every task built from those designs (spec.md, buggy.v, golden.v, meta.json, tests/)
  requests/           one suite request per design, exported by scripts/handoff.py (the pilot's format)
  examples/counter-0/ a request with an example suite already in tests/test_dut.py
  scripts/            the grading code, copied from scripts/ (comment-only redactions, checked below)
  Dockerfile, README.md

Leak check (the build fails if it finds anything): no held-out design name, top-module name, file name or task
id anywhere in the package, no file identical to a held-out file, and no 3 consecutive significant lines that
occur in held-out material but nowhere in the practice designs' own sources (library code the designs share,
such as Efabless's ef_util modules, is allowed because the practice designs contain it themselves).
"""

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import handoff  # noqa: E402

SPLIT = json.loads((REPO / "experiments" / "pilot_prep" / "split.json").read_text())
SCRIPTS = ["handoff.py", "run_testgen.py", "testgen.py", "sim.py", "grade.py", "inject.py", "holes.py",
           "build_tasks.py", "diffcheck.py", "diff_test.py", "drivers.py", "llm.py"]
# Comment and docstring text in shipped scripts that names a held-out design. Code is checked unchanged.
REDACT = {"sim.py": [('{"top": "apb_intc",', '{"top": "my_design",')],
          "llm.py": [("RemoteDisconnected on long I2C prompts", "RemoteDisconnected on long prompts")]}
SKIP_DESIGN_FILES = {"spec_rules.md", "variants.json"}
EXAMPLE = REPO / "experiments" / "pilot_prep" / "example_counter_suite.py"


def code_only(src):
    """The script's AST without docstrings: equal for two sources that differ only in comments and docstrings."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            node.body = body[1:] or [ast.Pass()]
    return ast.dump(tree, include_attributes=False)


def copy_scripts(dst):
    dst.mkdir(parents=True)
    for name in SCRIPTS:
        src = (REPO / "scripts" / name).read_text()
        out = src
        for old, new in REDACT.get(name, []):
            assert out.count(old) == 1, f"{name}: redaction text {old!r} not found once"
            out = out.replace(old, new)
        assert code_only(out) == code_only(src), f"{name}: a redaction changed code, not just a comment"
        (dst / name).write_text(out)


def copy_designs(dst, designs):
    for d in designs:
        src = REPO / "designs" / d
        (dst / d).mkdir(parents=True)
        for f in sorted(src.iterdir()):
            if f.is_file() and f.name not in SKIP_DESIGN_FILES:
                shutil.copy2(f, dst / d / f.name)


def copy_tasks(dst, designs):
    dst.mkdir(parents=True)
    n = 0
    for t in sorted((REPO / "tasks").glob("t_*")):
        if json.loads((t / "meta.json").read_text())["seed"] in designs:
            shutil.copytree(t, dst / t.name, ignore=shutil.ignore_patterns("__pycache__"))
            n += 1
    return n


def export(designs, out):
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "handoff.py"), "export", "--designs", ",".join(designs),
                        "--suites-per-design", "1", "--out", str(out)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"export failed: {r.stdout}{r.stderr}")


# ------------------------------------------------------------------ leak check
def text_files(root):
    for f in sorted(p for p in Path(root).rglob("*") if p.is_file()):
        yield f, f.read_bytes()


def heldout_material(heldout):
    names, tops, files, ids, hashes, sh = set(heldout), set(), set(), set(), set(), set()
    for d in heldout:
        ddir = REPO / "designs" / d
        tops.add(json.loads((ddir / "meta.json").read_text())["top"])
        for f in ddir.iterdir():
            if f.is_file():
                files.add(f.name)
                data = f.read_bytes()
                hashes.add(hashlib.sha256(data).hexdigest())
                sh |= handoff.shingles(data.decode(errors="replace"))
        tasks, _ = handoff.design_tasks(d)
        for t in tasks:
            ids.add(t.name)
            for f in [*t.glob("*.v"), *(t / "tests").glob("*"), t / "spec.md"]:
                if f.is_file():
                    data = f.read_bytes()
                    h = hashlib.sha256(data).hexdigest()
                    if h not in hashes:
                        hashes.add(h)
                        sh |= handoff.shingles(data.decode(errors="replace"))
    generic = {"Makefile", "meta.json", "spec.md", "diff.json", "LICENSE", "NOTICE.md", "configs.json",
               "variants.json", "spec_rules.md"}
    return names, tops, files - generic, ids, hashes, sh


def practice_base(practice):
    """(shingles, hashes) of the repository material the package may legitimately contain, read from the repository
    (not from the package): the practice designs' own files, every task built from them, the scripts and the
    Dockerfile. Content that held-out designs share with it (Efabless's ef_util library and its buggy versions,
    the Apache license text) is therefore allowed; content found only in held-out material is a leak."""
    sh, hashes = set(), set()
    def add(f):
        data = f.read_bytes()
        h = hashlib.sha256(data).hexdigest()
        if h not in hashes:
            hashes.add(h)
            sh.update(handoff.shingles(data.decode(errors="replace")))
    for d in practice:
        for f in (REPO / "designs" / d).iterdir():
            if f.is_file():
                add(f)
        tasks, _ = handoff.design_tasks(d)
        for t in tasks:
            for f in [*t.glob("*"), *(t / "tests").glob("*")]:
                if f.is_file():
                    add(f)
    for name in SCRIPTS:
        add(REPO / "scripts" / name)
    add(REPO / "Dockerfile")
    return sh, hashes


def leak_check(pkg, practice, heldout):
    names, tops, files, ids, hashes, sh = heldout_material(heldout)
    base_sh, base_hashes = practice_base(practice)
    unique = sh - base_sh
    hashes = hashes - base_hashes
    name_re = re.compile("|".join(sorted(map(re.escape, names), key=len, reverse=True)))
    top_re = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(sorted(map(re.escape, tops), key=len, reverse=True))
                        + r")(?![A-Za-z0-9_])")
    problems, n = [], 0
    for f, data in text_files(pkg):
        n += 1
        rel = f.relative_to(pkg)
        text = data.decode(errors="replace")
        for part in rel.parts:
            if name_re.search(part):
                problems.append(f"{rel}: path names a held-out design")
        if f.name in files:
            problems.append(f"{rel}: file name of a held-out design's file")
        if m := name_re.search(text):
            problems.append(f"{rel}: names held-out design {m.group(0)!r}")
        if m := top_re.search(text):
            problems.append(f"{rel}: names held-out top module {m.group(1)!r}")
        if hit := set(handoff.TASK_ID.findall(text)) & ids:
            problems.append(f"{rel}: held-out task id(s) {sorted(hit)[:3]}")
        if hashlib.sha256(data).hexdigest() in hashes:
            problems.append(f"{rel}: identical to a held-out file")
        if hits := handoff.shingles(text) & unique:
            problems.append(f"{rel}: {len(hits)} run(s) of lines found only in held-out material, e.g. "
                            f"{sorted(hits)[0][:140]!r}")
    return problems, n, len(unique)


README = """# Practice set: spec-only test suites

This package is for tuning an agent on our test-writing task before the pilot. The pilot asks for a cocotb test
suite written from a design's spec alone; the suite is run on the correct design and on hidden buggy versions of
it. Here you get everything for {n_designs} practice designs, including the correct designs and the buggy versions,
so you can score your own suites exactly the way we will score the pilot.

## What's inside

| Folder | What it is |
|---|---|
| `requests/` | one suite request per design, in the pilot's exact format: `INSTRUCTIONS.md`, `spec.md`, `module_header.v`, `test_dut_skeleton.py` and an empty `tests/` |
| `examples/counter-0/` | the same kind of request, with an example suite already in `tests/test_dut.py` |
| `designs/<design>/` | the spec, the correct RTL, our own tests for it, and license files for third-party designs |
| `tasks/` | every task built from these designs ({n_tasks} folders: bug fix, multi-bug, fill-in and write-the-module tasks). The buggy versions of a design are the hidden bugs its suites are scored on |
| `scripts/` | our grader (the same code we grade the pilot with) |
| `Dockerfile` | the simulator image: Ubuntu 24.04, Icarus Verilog 12, cocotb 2.1.0, Python 3.12 |

Designs: {designs}.

## 1. Build the image (once; needs Docker)

```bash
docker build -t rtl-env-practice .
```

## 2. Score the example suite

```bash
docker run --rm --network none --memory 8g --pids-limit 1024 -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/tasks":/work/tasks:ro -v "$(pwd)/examples":/in:ro -v "$(pwd)/scores/example":/out rtl-env-practice python3 scripts/handoff.py grade --in /in --expected /in --out /out --label example
```

```bash
cat scores/example/summary.txt
```

The example suite catches every hidden bug of the counter design, so it should report a strict score of 100%.

## 3. Score your own suites

Give your agent one request folder at a time, copied somewhere outside this package: `designs/` and `tasks/` hold
the correct designs and the exact buggy versions the suites are scored on, and in the pilot your agent gets only
the request folder. Each request also asks the agent to work from its folder's files only.

Save the suite as `tests/test_dut.py` in its folder under `requests/` (a folder without one is scored as "no
answer"), then run the same command on `requests/`, with a new folder under `scores/` for each attempt (the grader
refuses to grade different answers into a folder that already holds some). `--expected /in` tells the grader to
take the list of requests from the folder itself; in the pilot we use the list we sent.

```bash
docker run --rm --network none --memory 8g --pids-limit 1024 -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/tasks":/work/tasks:ro -v "$(pwd)/requests":/in:ro -v "$(pwd)/scores/run1":/out rtl-env-practice python3 scripts/handoff.py grade --in /in --expected /in --out /out --label my-agent
```

## Reading the scores

`scores/<run>/summary.txt` has the overall numbers and one line per design; `scores/<run>/main/` holds the details
(`results.jsonl`: one line per suite with its outcome, the tests that failed on the correct design, and which
hidden bugs it caught).

- **Strict score**: the share of the design's hidden buggy versions in which at least one test fails, and 0 if
  any test fails on the correct design. This is the pilot's main number.
- **Partial score**: the same share, counting only the tests that pass on the correct design.
- **Outcomes**: `graded` (passed on the correct design), `fails_golden` (FG: a test failed on the correct design),
  `rejected` (RJ: the file broke a rule in INSTRUCTIONS.md), `no_answer` (NA).
- Hidden bugs per design: 40 picked evenly from its bug-fix and multi-bug tasks, or all of them when a design has
  fewer (counter has 8, priority_encoder 30). `scores/<run>/main/mutants.json` lists the ones used.

The grader runs your suite (model-written code) inside the container with no network; keep `--network none` (the
grader refuses to run without it).

To make more attempts per design, export more requests into a new folder, for example three per design for
counter and fifo:

```bash
docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env-practice python3 scripts/handoff.py export --designs counter,fifo --suites-per-design 3 --out more_requests
```

## Licenses

ef_gpio8 and ef_i2s are Efabless designs under the Apache License 2.0 (`LICENSE` and `NOTICE.md` in their
folders); oc_spi, oc_aes and oc_sasc contain OpenCores designs under their authors' notices (`NOTICE.md`, and the
notice in each source file's header). The buggy
and incomplete versions in `tasks/` are copies of those files that we changed (an injected bug or removed logic).
Everything else in this package is ours. TERMS OF USE: to be added before this package is shared.
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(REPO / "dist" / "practice"))
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if (REPO / "dist") not in out.parents:
        sys.exit("--out must be inside dist/")
    practice, heldout = SPLIT["practice"], SPLIT["heldout"]
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy2(REPO / "Dockerfile", out / "Dockerfile")
    copy_scripts(out / "scripts")
    copy_designs(out / "designs", practice)
    n_tasks = copy_tasks(out / "tasks", practice)
    export(practice, out / "requests")
    export(["counter"], out / "examples")
    shutil.copy(EXAMPLE, out / "examples" / "counter-0" / "tests" / "test_dut.py")
    (out / "README.md").write_text(README.format(n_designs=len(practice), n_tasks=n_tasks,
                                                 designs=", ".join(practice)))
    head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--", "scripts", "Dockerfile"],
                           capture_output=True, text=True).stdout.split("\n")
    (out / "BUILD_INFO.json").write_text(json.dumps({
        "built": __import__("datetime").datetime.now().isoformat(timespec="seconds"), "git_head": head,
        "uncommitted_changes_in_scripts": [l[3:] for l in dirty if l.strip()],
        "designs": practice, "task_folders": n_tasks,
        "scripts_sha256": {n: hashlib.sha256((out / "scripts" / n).read_bytes()).hexdigest() for n in SCRIPTS}},
        indent=1) + "\n")
    problems, n, n_unique = leak_check(out, practice, heldout)
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"built {out}: {n} files, {size / 1e6:.1f} MB, {n_tasks} task folders, {len(practice)} designs")
    print(f"leak check: {len(heldout)} held-out designs, {n_unique} held-out-only line runs fingerprinted")
    if problems:
        print("LEAK CHECK FAILED (the package was deleted):")
        for p in problems[:60]:
            print("  " + p)
        shutil.rmtree(out)
        sys.exit(1)
    print("leak check: clean")


if __name__ == "__main__":
    main()
