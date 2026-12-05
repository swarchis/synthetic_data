#!/usr/bin/env python3
"""hard_ab GATE 2 (build prompt, step 5): the per-design table, the defects per arm, and the parts of the $30 estimate
that do not need the dry run. Free; prints Markdown. It writes only a temporary folder, which it removes, except with
--snapshot.

    python3 -B experiments/hard_ab/gate2_report.py --snapshot     (once, before the commit: writes RECORD)
    python3 -B experiments/hard_ab/gate2_report.py > results/hard_ab/gate2/GATE2.md.tmp &&
        mv results/hard_ab/gate2/GATE2.md.tmp results/hard_ab/gate2/GATE2.md ||
        { rm -f results/hard_ab/gate2/GATE2.md.tmp; false; }

Every input is in git once results/hard_ab/gate2 is committed together with experiments/hard_ab, results/hard_ab/step5
and the 13 designs_dec04 files step 5 fixed (the commit block in results/hard_ab/overnight_2026-12-05.md), so a clean
checkout rebuilds the same GATE2.md. A check that fails stops the script (exit 1, the reason on stderr), which can be
after part of the report is printed. So the command above writes through GATE2.md.tmp, as gate1_regen.sh does for
GATE1.md: a plain "> GATE2.md" would empty the last good GATE2.md before the script starts and leave only what was
printed. After a failure the command removes GATE2.md.tmp, which "git add results/hard_ab/gate2" would otherwise
commit, and still exits non-zero.

Per design (the seeds, arms and products of experiments/hard_ab/step5_order.json):
- generator, gate retries, and lines, caught bugs and pool at step 4: the runner's record of its last installed
  version. Read from RECORD (results/hard_ab/gate2/runner_record.json), which --snapshot writes: the fields this
  script uses from the 16 seeds' entries in experiments/gen_designs/state.json and from their generator calls in
  experiments/gen_designs/calls.jsonl, with both files' sha256, plus some the report does not read, kept as
  provenance: the installed version's v and installed (its install time), each kept call's timed_out (not compared
  with its calls.jsonl row) and each call's tag, start and error. PREREG keeps those runner logs out of experiment
  commits, and a run-mode launch rewrites them.
- generator calls and minutes: every generator call of the design in calls.jsonl (mode run, tag gen_*). state.json's
  gen_calls keeps only the call runner.claude_call returned, so a try that failed and that claude_call retried (an
  API error, for example) is only in calls.jsonl. The script stops unless each call state.json keeps is in
  calls.jsonl once with the same minutes and every other call is such a failed try (not ok, not timed out). "failed
  and retried" counts those tries. "timed out" marks a call the runner killed at its time limit; the runner then
  checked and installed the files that call had written.
- status, defects and fix rounds: experiments/hard_ab/step5_summary.py, run now (the rules of
  results/hard_ab/step5/STEP5.md). Every confirmed defect of a design that passed was fixed.
- caught bugs and pool after the last fix: results/hard_ab/step5/<seed>/install_fix<k>.json (step5_install.py).
- lines now: designs_dec04/<seed>/<top>.v, counted as the runner counts them (lines of the file's text). The script
  stops if a design whose RTL step 5 did not change counts differently from step 4.
- the note under the table: what experiments/hard_ab/DEVIATIONS.md entry 8 (the user's OK at GATE 2) leaves open.
  RELAXED and BEYOND are the arm B designs whose pass rests on a fix that entry 8 says needs that OK, with the fix
  rounds each used: RELAXED relaxed a spec rule on legal input timing (entry 8 does not call this beyond the fix
  rules), BEYOND changed diff.json beyond removing illegal stimulus (beyond what fix.md and PREREG allow, on the
  reading entry 8 gives). The script stops unless step5_summary.py gives each of them arm B, passed and those fix
  rounds. The structural issues that entry 8's 2-verifier rule left uncounted are read from
  results/hard_ab/step5/<seed>/round<n>.json (source structural, one verifier upheld and the other refuted), and the
  script stops unless gen_r11_fable's are 2 in round 1 and 1 in round 2, as the note says.

Per arm, after step5_summary.py's defect lines: the designs with a second fix round (step5_summary.py), whose
defects may count once per root cause across rounds (PREREG Counting; the user picks the reading by GATE 2 at the
latest), with each arm's count under each merge reading (each fix round's defects from SPEC_CHANGES.md, read by
step5_summary.py's fix_sections; the script stops unless they add up to its totals and each fix round 2 has 1); and
spec length, which PREREG (Known limits) reports alongside the defect rate. It is the mean per design of the words
and lines (Python's split() and splitlines()) of designs_dec04/<seed>/spec.md at step 4 (commit STEP4_COMMIT, the
text step 5's first round reviewed) and now.

The estimate is in guard dollars (the runner's PRICE_IN and PRICE_OUT for Terra, twice list price):
- A Terra suite's prompt is run_testgen.py's ts3 suite prompt for the design, built as the runner's Terra asks build
  it, from the 4 files it reads (meta.json's top, spec.md, golden.v, tests/diff.json) copied from designs_dec04/<seed>
  into a one-task folder. Where tasks_gen/<seed> (the runner's build, gitignored) exists, it must give the same
  prompt. Its tokens are its characters (with run_testgen.SYSTEM) times the highest tokens per character of run3's
  final Terra suite prompts (results/gen/run3/final/*/terra/testgen_*/answers.jsonl, each prompt rebuilt the same way
  from designs/<seed> for its config.json's seed).
- Its output tokens are priced at three points: the mean and the maximum of run3's final answers, and the maximum of
  all run3 Terra suites, the probes added (results/gen/run3/probe/*/*/testgen_openai-*/answers.jsonl). The script
  stops unless every run3 file has the runner's mode, prompt, prices and MAX_OUTPUT and all share one model and
  effort.
- One request's worst case is the runner's: llm.worst_case_cost with the runner's MAX_OUTPUT.
- 128 Terra suites are 8 per design. Up to 64 re-measures are 8 suites for each of up to 8 designs, priced here as
  the 8 designs with the dearest suites.
- PREREG (Spend) sets the step 7 and step 8 Terra estimate aside before any certificate is bought; which of the three
  figures is not chosen here. Listed as not counted: a failed request, which run_testgen.ask_one books at its worst
  case; the guard's send rule (llm.Budget.reserve), so the last suite under a guard budget needs its worst case minus
  its likely cost more; and certificates bought again when a later tool fix or a step 8 RTL fix rebuilds the tiered
  sets (PREREG).
- Certification at the step 3 rate waits for the dry run, so it is not computed here.
"""

import glob
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import run_testgen                                    # noqa: E402
from llm import worst_case_cost                       # noqa: E402

STATE = REPO / "experiments" / "gen_designs" / "state.json"
CALLS = REPO / "experiments" / "gen_designs" / "calls.jsonl"
RECORD = REPO / "results" / "hard_ab" / "gate2" / "runner_record.json"
RUNNER = REPO / "experiments" / "gen_designs" / "runner.py"
STEP5 = REPO / "results" / "hard_ab" / "step5"
RUN3 = "results/gen/run3/final/*/terra/testgen_*/answers.jsonl"
RUN3_PROBE = "results/gen/run3/probe/*/*/testgen_openai-*/answers.jsonl"
STEP4_COMMIT = "9094c61"                              # "hard_ab step 4: all 16 designs in designs_dec04"
CAP, DRYRUN_CAP, SUITES_PER_DESIGN, REMEASURE_DESIGNS = 30.0, 3.0, 8, 8
# DEVIATIONS entry 8, the user's OK at GATE 2: arm B passes that rest on a fix entry 8 says needs that OK, seed -> fix
# rounds used. RELAXED relaxed a spec rule on legal input timing; BEYOND changed diff.json beyond removing illegal
# stimulus, which entry 8 reads as beyond what fix.md and PREREG allow.
RELAXED = {"gen_r9_fable": 2, "gen_r15_opus": 1, "gen_r15_fable": 1}
BEYOND = {"gen_r13_opus": 1}


def runner_prices():
    """PRICE_IN, PRICE_OUT, MAX_OUTPUT and SUITE_PROMPT as runner.py sets them (read, not imported)."""
    src = RUNNER.read_text()
    m = re.findall(r"^PRICE_IN, PRICE_OUT, MAX_OUTPUT = ([\d.]+), ([\d.]+), (\d+)", src, re.M)
    p = re.findall(r'^SUITE_PROMPT = "(\w+)"', src, re.M)
    if len(m) != 1 or len(p) != 1:
        sys.exit("runner.py: could not read PRICE_IN, PRICE_OUT, MAX_OUTPUT and SUITE_PROMPT")
    return float(m[0][0]), float(m[0][1]), int(m[0][2]), p[0]


def suite_prompt(tasks, seed, version):
    """(characters of system + user prompt, the user prompt) of one Terra suite request, as the runner builds it."""
    cfg = {"mode": "suite", "tasks": str(tasks), "seeds": seed, "samples": SUITES_PER_DESIGN, "prompt_version": version}
    units = run_testgen.pick_units(cfg)
    prompts = {run_testgen.build_prompt(u, cfg)[1] for u in units}
    if len(units) != SUITES_PER_DESIGN or len(prompts) != 1:
        sys.exit(f"{seed}: expected {SUITES_PER_DESIGN} suite units with one prompt, "
                 f"got {len(units)} and {len(prompts)}")
    prompt = prompts.pop()
    return len(run_testgen.SYSTEM + prompt), prompt


def design_prompt(design, seed, version, tmp):
    """suite_prompt for a committed design folder, through a one-task folder holding the 4 files a suite prompt
    reads. tasks_gen/<seed>, if present, must give the same prompt."""
    top = json.loads((design / "meta.json").read_text())["top"]
    task = Path(tempfile.mkdtemp(dir=tmp)) / "t_0"
    (task / "tests").mkdir(parents=True)
    shutil.copyfile(design / f"{top}.v", task / "golden.v")
    shutil.copyfile(design / "spec.md", task / "spec.md")
    shutil.copyfile(design / "diff.json", task / "tests" / "diff.json")
    (task / "meta.json").write_text(json.dumps({"seed": seed, "top": top, "task_type": "bugfix"}))
    chars, prompt = suite_prompt(task.parent, seed, version)
    built = REPO / "tasks_gen" / seed
    if built.is_dir() and suite_prompt(built, seed, version)[1] != prompt:
        sys.exit(f"{seed}: tasks_gen/{seed} gives another suite prompt than {design.relative_to(REPO)}")
    return chars, prompt


def call_row(r, keys):
    return {k: r[k] for k in keys}


def snapshot(seeds):
    """--snapshot: the fields main() uses of the seeds' state.json entries and calls.jsonl generator calls, written
    to RECORD, plus some it does not read, kept as provenance: the installed version's v and installed, each kept
    call's timed_out, and each call's tag, start and error."""
    raw_state, raw_calls = STATE.read_bytes(), CALLS.read_bytes()
    designs = json.loads(raw_state)["designs"]
    calls = [json.loads(l) for l in raw_calls.decode().splitlines() if l.strip()]
    out = {}
    for s in seeds:
        st = designs[s]
        v = [x for x in st["versions"] if x.get("installed")][-1]
        out[s] = {"maker": st["maker"], "top": st["top"], "gate_retries_total": st["gate_retries_total"],
                  "installed": call_row(v, ("v", "installed", "lines", "caught", "pool")),
                  "kept_calls": [call_row(c, ("name", "minutes", "timed_out")) for c in st["gen_calls"]],
                  "calls": [call_row(r, ("name", "tag", "start", "ok", "timed_out", "minutes", "error"))
                            for r in calls
                            if r["seed"] == s and r.get("mode") == "run" and r["tag"].startswith("gen_")]}
    RECORD.write_text(json.dumps({
        "made_by": "experiments/hard_ab/gate2_report.py --snapshot",
        "sources": {str(p.relative_to(REPO)): hashlib.sha256(b).hexdigest()
                    for p, b in ((STATE, raw_state), (CALLS, raw_calls))},
        "designs": out}, indent=1) + "\n")
    print(f"wrote {RECORD.relative_to(REPO)} ({len(out)} designs)")


def gen_calls(seed, rec):
    """Every generator call of seed (RECORD's calls.jsonl rows). Each call state.json keeps must be there once with
    the same minutes, and every other call must be a failed try (not ok, not timed out)."""
    rows, kept = rec["calls"], rec["kept_calls"]
    minutes = {r["name"]: r["minutes"] for r in rows}
    if not kept or len(minutes) != len(rows) or any(minutes.get(c["name"]) != c["minutes"] for c in kept):
        sys.exit(f"{seed}: calls.jsonl does not hold state.json's generator calls once each, with the same minutes")
    names = {c["name"] for c in kept}
    if any(r["ok"] or r["timed_out"] for r in rows if r["name"] not in names):
        sys.exit(f"{seed}: calls.jsonl has a generator call that state.json does not keep and that did not fail")
    return rows


def step5_rows():
    """seed -> (status, defects, fix rounds, rounds text) from step5_summary.py's table, plus its per-arm lines."""
    out = subprocess.run([sys.executable, "-B", str(HERE / "step5_summary.py")], capture_output=True, text=True,
                         check=True).stdout
    rows = {}
    for line in out.splitlines():
        m = re.match(r"^\| `(\w+)` \| [AB] \| [^|]+ \| ([^|]+) \| (\d+) \| (\d+) \| ([^|]+) \|", line)
        if m:
            rows[m[1]] = (m[2].strip(), int(m[3]), int(m[4]), m[5].strip())
    arms = [l for l in out.splitlines() if l.startswith("- Arm ")]
    return rows, arms


def split_structural(order):
    """arm -> [(seed, round), ...] (one entry per issue, in step5_order.json's order, then by round) of the structural
    issues that one verifier upheld and the other refuted, from every results/hard_ab/step5/<seed>/round<n>.json."""
    rank = {d["seed"]: i for i, d in enumerate(order)}
    out = {}
    for f in sorted(STEP5.glob("gen_*/round*.json")):
        d = json.loads(f.read_text())
        for x in d["findings"]:
            if x["source"] == "structural" and x["reader"]["refuted"] != x["sim"]["refuted"]:
                out.setdefault(d["arm"], []).append((d["seed"], d["round"]))
    return {arm: sorted(v, key=lambda sr: (rank[sr[0]], sr[1])) for arm, v in out.items()}


def fix_round_defects():
    """{seed: {fix round: defects}}, read from SPEC_CHANGES.md by step5_summary.py's own fix_sections()."""
    spec = importlib.util.spec_from_file_location("step5_summary", HERE / "step5_summary.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.fix_sections()


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True).stdout


def spec_size(text):
    return len(text.split()), len(text.splitlines())


def run3_answers(pattern, settings):
    """[(seed, config, answered rows)] for each run3 answers.jsonl; stops unless its settings are the runner's."""
    found = []
    for f in sorted(glob.glob(str(REPO / pattern))):
        cfg = json.loads((Path(f).parent / "config.json").read_text())
        if (cfg["mode"], cfg["prompt_version"], cfg["price_in"], cfg["price_out"], cfg["max_output"]) != settings:
            sys.exit(f"{f}: run3 settings differ from the runner's ({cfg})")
        rows = [r for r in (json.loads(l) for l in open(f) if l.strip()) if r.get("status") == "answered"]
        found.append((cfg["seeds"], cfg, rows))
    return found


def money(x):
    return f"${x:.2f}"


def main():
    price_in, price_out, max_output, version = runner_prices()
    order = json.loads((HERE / "step5_order.json").read_text())["order"]
    if sys.argv[1:] == ["--snapshot"]:
        return snapshot([d["seed"] for d in order])
    if sys.argv[1:]:
        sys.exit("usage: gate2_report.py [--snapshot]")
    record = json.loads(RECORD.read_text())["designs"]
    s5, arm_lines = step5_rows()
    tmp = tempfile.TemporaryDirectory(prefix="gate2_")

    # Calibration from run3: measured prompt tokens over rebuilt prompt characters, and measured output tokens.
    settings = ("suite", version, price_in, price_out, max_output)
    finals, probes = run3_answers(RUN3, settings), run3_answers(RUN3_PROBE, settings)
    if len({(c["model"], c["effort"]) for _, c, _ in finals + probes}) != 1:
        sys.exit("run3: the final and probe Terra runs do not share one model and effort")
    ratios, outs = [], []
    for seed, cfg, rows in finals:
        if cfg["tasks"] != f"/work/tasks_gen/{seed}":
            sys.exit(f"run3 {seed}: tasks {cfg['tasks']} is not tasks_gen/{seed}")
        chars, _ = design_prompt(REPO / "designs" / seed, seed, version, tmp.name)
        ratios.append((seed, max(r["prompt_tokens"] for r in rows) / chars, chars))
        outs += [r["output_tokens"] for r in rows]
    probe_outs = [r["output_tokens"] for _, _, rows in probes for r in rows]
    every = outs + probe_outs
    tpc = max(q for _, q, _ in ratios)
    out_mean, out_max, all_max = sum(outs) / len(outs), max(outs), max(every)

    print("# hard_ab GATE 2 (step 5): designs, defects per arm, estimate\n")
    print("Made by `experiments/hard_ab/gate2_report.py`; see its docstring for every source and rule.\n")
    print("## Per design\n")
    print("| Seed | Arm | Generator | Product | Lines (step 4 / now) | Caught bugs (step 4 / now) "
          "| Pool (step 4 / now) | Gate retries | Generator minutes (calls) | Step 5 | Defects found and fixed "
          "| Fix rounds |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    est, spec = [], {}
    for d in order:
        seed, arm = d["seed"], d["arm"]
        st = record[seed]
        v = st["installed"]
        calls = gen_calls(seed, st)
        mins = sum(c["minutes"] for c in calls)
        retried = len(calls) - len(st["kept_calls"])
        timed = sum(1 for c in calls if c["timed_out"])
        gen_min = (f"{mins:.0f} ({len(calls)} call{'s' if len(calls) > 1 else ''}"
                   + (f", {retried} failed and retried" if retried else "")
                   + (f", {timed} timed out" if timed else "") + ")")
        top = st["top"]
        now_lines = len((REPO / "designs_dec04" / seed / f"{top}.v").read_text().splitlines())
        fixes = sorted(STEP5.glob(f"{seed}/install_fix*.json"), key=lambda p: int(re.search(r"(\d+)", p.stem)[1]))
        rtl_changed = any(re.search(rf"^\+\+\+ after/{re.escape(top)}\.v$", p.read_text(), re.M)
                          for p in STEP5.glob(f"{seed}/fix*.diff"))
        if not rtl_changed and now_lines != v["lines"]:
            sys.exit(f"{seed}: RTL unchanged in step 5 but {now_lines} lines now against {v['lines']} at step 4")
        if fixes:
            last = json.loads(fixes[-1].read_text())
            if not last.get("ok"):
                sys.exit(f"{seed}: {fixes[-1].name} did not pass")
            caught, pool = last["build"]["caught"], last["build"]["pool"]
        else:
            caught, pool = v["caught"], v["pool"]
        status, defects, nfix, _ = s5[seed]
        print(f"| `{seed}` | {arm} | {st['maker']} | {d['product']} | {v['lines']} / {now_lines} | {v['caught']} / "
              f"{caught} | {v['pool']} / {pool} | {st['gate_retries_total']} | {gen_min} | {status} | {defects} "
              f"| {nfix} |")
        spec_path = f"designs_dec04/{seed}/spec.md"
        spec.setdefault(arm, []).append((spec_size(git("show", f"{STEP4_COMMIT}:{spec_path}")),
                                         spec_size((REPO / spec_path).read_text())))
        chars, prompt = design_prompt(REPO / "designs_dec04" / seed, seed, version, tmp.name)
        tin = chars * tpc
        likely = (tin * price_in + out_mean * price_out) / 1e6
        at_max = (tin * price_in + out_max * price_out) / 1e6
        at_all = (tin * price_in + all_max * price_out) / 1e6
        worst = worst_case_cost(run_testgen.SYSTEM, prompt, price_in, price_out, max_output)
        est.append((seed, arm, round(tin), likely, at_max, at_all, worst))
    tmp.cleanup()

    arms = {d["seed"]: d["arm"] for d in order}
    for seed, k in {**RELAXED, **BEYOND}.items():
        if arms.get(seed) != "B" or not s5[seed][0].startswith("passed") or s5[seed][2] != k:
            sys.exit(f"{seed}: RELAXED or BEYOND no longer matches step5_summary.py (arm, status or fix rounds)")
    left_one = [x for x, k in {**RELAXED, **BEYOND}.items() if k < 2]
    left_none = [x for x, k in {**RELAXED, **BEYOND}.items() if k >= 2]
    split = split_structural(order)
    sa, sb = ([s for s, _ in split.get(arm, [])] for arm in ("A", "B"))
    if [r for s, r in split.get("B", []) if s == "gen_r11_fable"] != [1, 1, 2]:
        sys.exit("split structural issues: gen_r11_fable's are no longer 2 in round 1 and 1 in round 2 (the note)")
    need = {k: [d["seed"] for d in order if d["seed"] in set(sa + sb) and s5[d["seed"]][2] == k] for k in (0, 1, 2)}

    def names(seeds):
        s = [f"`{x}`" for x in seeds]
        return s[0] if len(s) == 1 else ", ".join(s[:-1]) + " and " + s[-1]

    def per_seed(seeds):
        return ", ".join(f"`{x}`" + (f" ({seeds.count(x)})" if seeds.count(x) > 1 else "")
                         for x in dict.fromkeys(seeds))

    print(f"\nNot settled until GATE 2: every step 5 result above follows DEVIATIONS entry 8, which needs the user's "
          f"OK at GATE 2. {len(RELAXED) + len(BEYOND)} arm B passes rest on a fix that entry 8 says needs that OK: "
          f"{names(RELAXED)} relaxed a spec rule on legal input timing, and {names(BEYOND)} changed diff.json beyond "
          f"removing illegal stimulus, which entry 8 reads as beyond what fix.md and PREREG allow. A no reopens that "
          f"defect: {names(left_one)} each have a fix round left; "
          f"{names(left_none)} {'has' if len(left_none) == 1 else 'have'} none, so it would be \"cannot pass\" and "
          f"left out of the analysis, its defects still counted for the stop rule (PREREG Counting), unless a third "
          f"fix round is allowed. For `gen_r15_opus`, entry 8 names an alternative to the relaxation: keep the spec "
          f"and drive cap_i with a schedule of const phases. It changes diff.json beyond removing illegal stimulus, "
          f"so it needs its own OK, and with no fix round left after it a finding confirmed in round 3 would make the "
          f"design \"cannot pass\". Entry 8 also counts a structural issue only if both verifiers uphold it, which "
          f"left {len(sa) + len(sb)} split structural issues uncounted: {len(sb)} in arm B ({per_seed(sb)}) and "
          f"{len(sa)} in arm A ({per_seed(sa)}). A no leaves PREREG's text, which does not settle these. If each "
          f"issue then counted as a defect, arm B would gain {len(sb)} ({len(sb) - 1} with `gen_r11_fable`'s round 2 "
          f"issue, which repeats its two round 1 issues, merged) and arm A {len(sa)}; {names(need[0])} would need a "
          f"first fix round and {names(need[1])} its second, and {names(need[2])}, with both fix rounds used, would "
          f"be \"cannot pass\" unless a third is allowed. This report counts all of these designs as passed and none "
          f"of the split issues as a defect.")

    print("\n## Defects per arm (step 5 part of the stop rule's spec-defect rate)\n")
    for line in arm_lines:
        print(line)
    two = [d["seed"] for d in order if s5[d["seed"]][2] >= 2]
    per_round = fix_round_defects()
    if any(sum(per_round.get(x, {}).values()) != s5[x][1] for x in s5) or any(per_round[x][2] != 1 for x in two):
        sys.exit("SPEC_CHANGES.md's fix round defects no longer add up to step5_summary.py's, or a fix round 2 does "
                 "not have exactly 1 (the second fix round line)")
    if [arms[x] for x in two] != ["B", "B"]:
        sys.exit("the second fix round line is written for two arm B designs; it no longer matches")
    ta, tb = (sum(s5[d["seed"]][1] for d in order if d["arm"] == arm) for arm in ("A", "B"))
    na, nb = (sum(1 for d in order if d["arm"] == arm) for arm in ("A", "B"))

    def rate(defects, designs):
        v = defects / designs
        return f"{v:.2f}" if round(v, 2) == round(v, 3) else f"{v:.3f}"

    readings = [("as counted", tb), ("with either one merged", tb - 1), ("with both merged", tb - 2)]
    above = [r for r, v in readings if v * na > ta * nb]
    print("- Designs with a second fix round: " + ", ".join(f"`{x}` (arm {arms[x]})" for x in two) + ". "
          "step5_summary.py adds up each fix round's defects, and each of these fix round 2s has 1 (SPEC_CHANGES.md); "
          "whether a fix round 2 defect is a root cause apart from fix round 1's (PREREG Counting: one defect per "
          "distinct root cause per design) is the user's choice, made by GATE 2 at the latest and to be written in "
          f"DEVIATIONS entry 8. Arm A has no fix round 2, so it is {ta} defects ({rate(ta, na)} per design) either "
          f"way. Arm B is {tb} ({rate(tb, nb)}) as counted, {tb - 1} ({rate(tb - 1, nb)}) with either one merged into "
          f"its fix round 1 root cause, and {tb - 2} ({rate(tb - 2, nb)}) with both. PREREG's early warning compares "
          f"the point values, so of these readings arm B is above arm A "
          + ("only " + above[0] if len(above) == 1 else "under " + ", ".join(above) if above else "under none")
          + ".")
    if not git("log", "-1", "--format=%s", STEP4_COMMIT).startswith("hard_ab step 4"):
        sys.exit(f"{STEP4_COMMIT} is not the hard_ab step 4 commit")
    mean = {arm: [sum(x[i][j] for x in sizes) / len(sizes) for i in (0, 1) for j in (0, 1)]
            for arm, sizes in spec.items()}
    a, b = mean["A"], mean["B"]
    print(f"- Spec length (PREREG's Known limits: reported alongside the rate; the rate stays per design), mean per "
          f"design of `designs_dec04/<seed>/spec.md`: at step 4 (commit {STEP4_COMMIT}, the text step 5's first "
          f"round reviewed) arm A {a[0]:,.0f} words and {a[1]:,.0f} lines, arm B {b[0]:,.0f} words and {b[1]:,.0f} "
          f"lines (B {100 * (b[0] / a[0] - 1):.0f}% more words, {100 * (b[1] / a[1] - 1):.0f}% more lines); now A "
          f"{a[2]:,.0f} and {a[3]:,.0f}, B {b[2]:,.0f} and {b[3]:,.0f}.")

    n = len(est)
    suites, n_re = SUITES_PER_DESIGN * n, SUITES_PER_DESIGN * REMEASURE_DESIGNS
    dear = sorted(est, key=lambda e: -e[3])[:REMEASURE_DESIGNS]
    s = [SUITES_PER_DESIGN * sum(e[k] for e in est) for k in (3, 4, 5)]
    r = [SUITES_PER_DESIGN * sum(e[k] for e in dear) for k in (3, 4, 5)]
    left = [CAP - DRYRUN_CAP - s[i] - r[i] for i in range(3)]

    def three(x):
        return f"{money(x[0])}, {money(x[1])} and {money(x[2])}"

    print("\n## Estimate under the $30 cap (guard dollars, twice list price): the parts that do not need the dry run\n")
    print(f"- Prices: Terra ${price_in:g} in and ${price_out:g} out per million tokens; at most {max_output:,} output "
          f"tokens per request (runner.py); prompt `{version}`.")
    print(f"- Calibration from run3's final step ({len(outs)} answered Terra suites): tokens per prompt character "
          + ", ".join(f"{s3} {q:.3f} ({c:,} characters)" for s3, q, c in ratios) + f"; using {tpc:.3f}.")
    print(f"- Output tokens per suite, three points: run3's final suites, mean {out_mean:,.0f} and max {out_max:,}; "
          f"all {len(every)} run3 Terra suites ({len(outs)} final, {len(probe_outs)} probe, same settings), max "
          f"{all_max:,} (mean {sum(every) / len(every):,.0f}). The money lines below give the three in that order.")
    print(f"- Per suite: prompt {min(e[2] for e in est):,} to {max(e[2] for e in est):,} tokens; likely "
          f"${min(e[3] for e in est):.3f} to ${max(e[3] for e in est):.3f} at the final mean, worst case per "
          f"request ${min(e[6] for e in est):.3f} to ${max(e[6] for e in est):.3f}.")
    print(f"- {suites} Terra suites ({SUITES_PER_DESIGN} per design): {three(s)}.")
    print(f"- Up to {n_re} re-measures ({SUITES_PER_DESIGN} suites for each of up to {REMEASURE_DESIGNS} designs, "
          f"priced as the {REMEASURE_DESIGNS} dearest): {three(r)}.")
    print(f"- Left of the ${CAP:g} cap after the dry run's ${DRYRUN_CAP:g} cap, the suites and the re-measures, for "
          f"certificates and cross-family survivor certificates: {three(left)}.")
    print(f"- PREREG (Spend) sets the step 7 and step 8 Terra estimate aside before any certificate is bought. This "
          f"report does not choose the figure: the final max sets aside {money(left[0] - left[1])} more than the "
          f"final mean, the all-run3 max {money(left[0] - left[2])} more, and the final mean keeps no margin for the "
          f"costs below.")
    per_k = 1000 * price_out / 1e6
    print(f"- Each 1,000 more output tokens per suite adds {money(per_k * suites)} over the {suites} suites and "
          f"{money(per_k * n_re)} over the {n_re} re-measures.")
    gap = [e[6] - e[3] for e in est]
    print(f"- Not counted, though the guard counts them against the cap: failed requests (run_testgen.py books each at "
          f"its worst case, ${min(e[6] for e in est):.3f} to ${max(e[6] for e in est):.3f}; PREREG asks a failed "
          f"Terra request at most 2 more times); the guard's send rule (a request goes only if spent, reserved and "
          f"its own worst case fit, so the last suite under each guard budget needs ${min(gap):.3f} to "
          f"${max(gap):.3f} more than its likely cost); and certificates bought again if a later tool fix or a "
          f"step 8 RTL fix rebuilds the tiered sets.")
    print("- Certification at the step 3 rate: waits for the dry run.")
    print("\n| Seed | Arm | Prompt tokens | At the final mean | At the final max | At the all-run3 max "
          "| Worst case per request |")
    print("|---|---|---|---|---|---|---|")
    for seed, arm, tin, likely, at_max, at_all, worst in est:
        print(f"| `{seed}` | {arm} | {tin:,} | ${likely:.3f} | ${at_max:.3f} | ${at_all:.3f} | ${worst:.3f} |")


if __name__ == "__main__":
    main()
