#!/usr/bin/env python3
"""hard_ab witness checks (PREREG.md, Bug sets, items 3 and 9): does a witness test pass golden and fail a mutant?

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 experiments/hard_ab/witness.py <golden.v> <mutant.v> <witness.py> <top> [--sim icarus,verilator]

The test runs the way scripts/testgen.py runs a suite (run_test: fresh folder, minimal environment, the suite
Makefile), with SIM set per simulator. The suite rules (testgen.check_source) are checked first, plus three rules
of hard_ab's own (own_rules): no coding declaration for an encoding other than UTF-8 (the checks read the text, but
Python decodes the written file by its declaration, so another encoding can hide code from every check; see
DEVIATIONS.md), no name `wraps`, however it is spelled (functools.wraps with assigned/updated arguments copies another
function's globals into the test's, past check_source, and from there it reaches os), and no name spelled with
compatibility characters (Python reads such a name as its plain spelling, past any rule that compares raw text).
rules_text() tells the model all three rules, so the prompt and the check agree.
Icarus gets the suite time limit (run_testgen.TIMEOUT, 120 s). Verilator gets VERILATOR_TIMEOUT, because it compiles
the design before the test runs; a mutant that does not build under Verilator counts as not failing (PREREG item 3).
"""

import argparse
import codecs
import io
import json
import os
import re
import shutil
import sys
import tempfile
import tokenize
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from sim import run_once                                         # noqa: E402
from testgen import MAKEFILE, SEED, check_source, first_failure  # noqa: E402

ICARUS_TIMEOUT = 120         # run_testgen.TIMEOUT, the suite limit
VERILATOR_TIMEOUT = 600      # compile plus run
COOKIE = re.compile(r"coding[:=][ \t]*([-\w.]+)", re.ASCII)   # PEP 263's pattern, searched anywhere in a line


def run_sim(design_src, test_src, top, sim):
    """testgen.run_test with SIM=<sim>: same Makefile, same minimal environment, same seed."""
    work = Path(tempfile.mkdtemp(prefix="wit_"))
    try:
        (work / "Makefile").write_text(MAKEFILE.format(top=top))
        (work / "design.v").write_text(design_src)
        (work / "test_dut.py").write_text(test_src)
        base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "VIRTUAL_ENV", "PYTHONHOME")
                if k in os.environ}
        env = {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED, "PYTHONDONTWRITEBYTECODE": "1", "SIM": sim}
        timeout = VERILATOR_TIMEOUT if sim == "verilator" else ICARUS_TIMEOUT
        return run_once(work, [], env, timeout, base_env=base)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def utf8_name(name):
    """Does a coding declaration's encoding name mean UTF-8 (as Python's tokenizer reads it: utf-8, utf_8, UTF8,
    utf-8-<anything>, or an alias)?"""
    n = name.lower().replace("_", "-")
    if n == "utf-8" or n.startswith("utf-8-"):
        return True
    try:
        return codecs.lookup(name).name == "utf-8"
    except LookupError:
        return False


def encoding_rule(test_src):
    """The checks read the witness as text; run_sim writes it to test_dut.py and Python decodes that file by its PEP 263
    coding declaration. Under another encoding (utf-7, for one) the same bytes can be a different program, with code
    the checks never saw. So the file must decode as UTF-8: tokenize.detect_encoding on the UTF-8 bytes must say
    UTF-8, and no coding declaration in the first two lines (split at \\n; a line split at \\r falls inside them) may
    name another encoding, whatever comes before it on its line or on line 1."""
    try:
        data = test_src.encode("utf-8")
    except UnicodeEncodeError:
        return ["text that is not valid UTF-8 (the file is written and read as UTF-8)"]
    try:
        enc = tokenize.detect_encoding(io.BytesIO(data).readline)[0]
    except SyntaxError:
        enc = None
    head = "\n".join(test_src.split("\n", 2)[:2])
    if enc is None or not utf8_name(enc) or not all(utf8_name(m.group(1)) for m in COOKIE.finditer(head)):
        return ["coding declaration for an encoding other than UTF-8 (Python would read a different program)"]
    return []


def own_rules(test_src):
    """hard_ab's rules on top of check_source:
    - encoding_rule: no coding declaration for an encoding other than UTF-8.
    Then, on the file's name tokens as Python reads them (NFKC-normalized, as the parser normalizes every identifier):
    - no name `wraps`, anywhere (import, attribute, alias, variable, argument). getattr, vars, every name containing
      "__" and a module used as a value are refused already, so the name is the only way to reach functools.wraps.
    - no name that NFKC normalization changes (a fullwidth or other compatibility spelling). Python reads it as the
      plain name, so a rule that compares raw text, like check_source's ban on names containing "__", misses it.
    A file that cannot be tokenized gets no name reason here: check_source refuses it."""
    bad = encoding_rule(test_src)
    if bad:
        return bad                                  # the name rules read the file as UTF-8 text
    try:
        names = [t.string for t in tokenize.generate_tokens(io.StringIO(test_src).readline) if t.type == tokenize.NAME]
    except (tokenize.TokenError, SyntaxError):
        return bad                                  # check_source reports it ("file could not be tokenized")
    plain = {n: unicodedata.normalize("NFKC", n) for n in names}
    if "wraps" in plain.values():
        bad.append("name wraps (functools.wraps can copy another function's globals)")
    odd = sorted(n for n, p in plain.items() if p != n)
    if odd:
        bad.append(f"name spelled with compatibility characters ({odd[0]!r} reads as {plain[odd[0]]!r})")
    return bad


def rules_text(rules):
    """run_testgen.RULES (formatted) as hard_ab's checks apply it: wraps leaves the functools list, and own_rules' three
    rules join the banned list. Stops if the text no longer has the two places it edits."""
    old_api = ", total_ordering, wraps\n"
    old_ban = '  Also banned: names or strings containing "__"'
    if rules.count(old_api) != 1 or rules.count(old_ban) != 1:
        sys.exit("witness.rules_text: run_testgen.RULES changed; update the wraps rule text")
    return (rules.replace(old_api, ", total_ordering\n")
            .replace(old_ban, '  Also banned: the name wraps anywhere (also as a variable or attribute), names\n'
                              '  spelled with compatibility characters (such as fullwidth letters), a coding\n'
                              '  declaration for any encoding but UTF-8, names or strings containing "__"'))


def check(golden, mutant, test_src, top, sims=("icarus",)):
    """{"ok": golden passes and the mutant fails under every simulator in sims, "refused": check_source problems
    and own_rules', "<sim>": {"golden", "mutant", "golden_failure", "mutant_failure"}}."""
    # encoding_rule first: check_source raises on text that is not UTF-8
    bad = encoding_rule(test_src) or (check_source(test_src) + own_rules(test_src))
    if bad:
        return {"ok": False, "refused": bad[:8]}
    jobs = [(sim, which, src) for sim in sims for which, src in (("golden", golden), ("mutant", mutant))]
    with ThreadPoolExecutor(len(jobs)) as pool:
        runs = list(pool.map(lambda j: run_sim(j[2], test_src, top, j[0]), jobs))
    out, ok = {"refused": []}, True
    for (sim, which, _), r in zip(jobs, runs):
        d = out.setdefault(sim, {})
        d[which] = r["status"]
        d[f"{which}_failed_tests"] = r["failed"][:5]
        d[f"{which}_failure"] = first_failure(r["log"]) if r["status"] != "pass" else ""
        if r["status"] == "compile_error":
            d[f"{which}_log_tail"] = r["log"][-1500:]
    for sim in sims:
        ok = ok and out[sim]["golden"] == "pass" and out[sim]["mutant"] == "fail"
    out["ok"] = ok
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("golden")
    ap.add_argument("mutant")
    ap.add_argument("witness")
    ap.add_argument("top")
    ap.add_argument("--sim", default="icarus")
    a = ap.parse_args()
    r = check(Path(a.golden).read_text(), Path(a.mutant).read_text(), Path(a.witness).read_text(), a.top,
              tuple(a.sim.split(",")))
    print(json.dumps(r, indent=1))


if __name__ == "__main__":
    main()
