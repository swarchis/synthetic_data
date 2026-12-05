#!/usr/bin/env python3
"""hard_ab certifier dry-run estimate (GATE 1): what dryrun.sh would spend, from certify.py itself. Sends nothing.

    python3 -B experiments/hard_ab/dryrun_estimate.py --json results/hard_ab/gate1/certify_dryrun_estimate.json \
        > results/hard_ab/gate1/certify_dryrun_estimate.txt

Reads BUDGET, MODELS, MAX_OUTPUT, EFFORT, BUGS and --jobs from dryrun.sh and checks that dryrun.sh uses them the way
this estimate assumes: init gets every model, --budget "$BUDGET", --max-output "$MAX_OUTPUT" and --effort "$EFFORT";
ask gets --budget "$BUDGET"; attempts 1 and 2 each run two asks and a check. It exits if any of that differs. Then it
runs `certify.py init` and `certify.py ask --attempt 1` without --yes in a temporary run dir (no key is read, no request
is made) and prints their output as is. It splits attempt 1 by the bug list's S6 groups with certify.py's own prompt
and worst-case functions and the likely-cost formula of `ask` (input at len/4 tokens, 8,000 output tokens per
request), and checks that its totals equal the ones `ask` printed.

The play. Each ask is played on its own, in send order. A request is sent when its worst case fits in what is left of
the budget, and it then costs its likely cost. The first request that does not fit ends that ask: llm.run_pool does not
skip ahead to a cheaper request, and it holds a request that does not fit until the requests in flight settle, so 4
jobs send the same requests as this play. The next ask starts again at its own first request. Unless a line says
otherwise, the play assumes that every request costs its likely cost and that none fails. Two orders:

- dryrun.sh's order: the attempt-1 ask (bug by bug, S6-kept bugs first), then the attempt-2 ask;
- S6-kept first: the attempt-1 and attempt-2 asks of the S6-kept bugs, then those of the S6-dropped bugs (not what
  dryrun.sh does today).

Attempt 2 asks again only for a (bug, model) whose attempt-1 witness failed, so its size is unknown before the run:
each order is played with no attempt-1 failure and with every attempt-1 answer failing. Also printed, for dryrun.sh's
order: the smallest whole-cent budget that sends every request even if every attempt-1 answer fails (at the likely
cost), the budget that sends them all at their worst case, the output tokens per request above which the budget cuts
attempt 1 itself, and what one failed request does (certify.py books a failed request at its worst case; the second ask
of the attempt retries it only if that worst case still fits).

The JSON also records how it was made: the command, the time, the sha256 of every input file (the scripts that build
the prompts and the estimate, and each bug design's spec.md, meta.json, diff.json and RTL) and of the prompts, and the
bug keys. gate1_report.py checks the file hashes and says when the estimate is stale.
"""

import argparse
import glob
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import certify                                        # noqa: E402
import run_testgen                                    # noqa: E402  (certify.py put scripts/ on the path)

OUT_TOKENS = 8000                                     # cmd_ask's guess: 8,000 output tokens per request
SCALE = "results/gen/run3/final/*/terra/testgen_*/answers.jsonl"    # measured answers, for scale (suites, not witnesses)
INPUTS = ("experiments/hard_ab/dryrun_estimate.py", "experiments/hard_ab/certify.py", "experiments/hard_ab/dryrun.sh",
          "experiments/hard_ab/prompts/certify.md", "experiments/hard_ab/witness.py", "scripts/run_testgen.py",
          "scripts/testgen.py", "scripts/llm.py", "scripts/build_tasks.py", "scripts/grade.py", "scripts/holes.py",
          "scripts/inject.py", "scripts/sim.py")
DESIGN_FILES = ("spec.md", "meta.json", "diff.json", "tests/diff.json")     # with <top>.v; the ones that exist


def settings():
    """dryrun.sh's settings, after checking that it passes them on as this estimate assumes (exits if not)."""
    src = (HERE / "dryrun.sh").read_text()
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))

    def one(pattern, text=code):
        m = re.findall(pattern, text, re.M)
        if len(m) != 1:
            sys.exit(f"dryrun.sh: expected one match of {pattern!r}, found {len(m)}")
        return m[0]
    s = {"budget": one(r"^BUDGET=(\S+)$"), "models": one(r"^MODELS=\((.+)\)$").split(),
         "max_output": one(r"^MAX_OUTPUT=(\d+)$"), "effort": one(r"^EFFORT=(\S+)$"),
         "bugs": one(r"^BUGS=(\S+)$"), "jobs": one(r"--jobs (\d+)")}
    init = one(r"^\s*python3 experiments/hard_ab/certify\.py init .*\n.*$")
    ask = one(r"certify\.py ask .*$")
    want = {"init passes every model": init.count('--model "${MODELS[') == len(s["models"])
            and all(f'--model "${{MODELS[{i}]}}"' in init for i in range(len(s["models"]))),
            'init passes --budget "$BUDGET"': '--budget "$BUDGET"' in init,
            'init passes --max-output "$MAX_OUTPUT"': '--max-output "$MAX_OUTPUT"' in init,
            'init passes --effort "$EFFORT"': '--effort "$EFFORT"' in init,
            'init passes --bugs "$BUGS"': '--bugs "$BUGS"' in init,
            'ask passes --attempt "$1" and --budget "$BUDGET"': '--attempt "$1" --budget "$BUDGET"' in ask,
            "attempts 1 and 2, each two asks and a check": bool(re.search(
                r'^for attempt in 1 2; do\n(.*\n)*?\s*ask "\$attempt".*\n\s*ask "\$attempt".*\n(.*\n)*?'
                r'\s*check\b.*\n(.*\n)*?done$', code, re.M))}
    bad = [k for k, ok in want.items() if not ok]
    if bad:
        sys.exit(f"dryrun.sh does not do what this estimate assumes: {'; '.join(bad)}")
    return s


def run(cmd):
    p = subprocess.run([sys.executable, "-B", str(HERE / "certify.py"), *cmd], cwd=REPO, capture_output=True,
                       text=True)
    out = (p.stdout + p.stderr).rstrip()
    if p.returncode != 0:
        sys.exit(f"certify.py {cmd[0]} failed ({p.returncode}):\n{out}")
    return out


def play(asks, budget):
    """asks: one list per ask of (group, attempt, model, likely, worst), in send order. Returns (sent, spent, cuts):
    each ask sends while the next request's worst case fits; the first that does not fit ends that ask (cuts lists
    it), and the next ask starts at its own first request."""
    spent, sent, cuts = 0.0, [], []
    for ask in asks:
        for r in ask:
            if spent + r[4] > budget:
                cuts.append(r)
                break
            spent += r[3]
            sent.append(r)
    return sent, spent, cuts


def cents_up(x):
    return math.ceil(x * 100 - 1e-9) / 100


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", help="also write the numbers here (gate1_report.py reads them)")
    a = ap.parse_args()
    s = settings()
    tmp = Path(tempfile.mkdtemp(prefix="dryrun_estimate_"))
    try:
        rd = str(tmp / "run")
        init = run(["init", rd, "--bugs", s["bugs"], *[x for m in s["models"] for x in ("--model", m)],
                    "--budget", s["budget"], "--max-output", s["max_output"], "--effort", s["effort"],
                    "--jobs", s["jobs"]])
        ask = run(["ask", rd, "--attempt", "1", "--budget", s["budget"]])
        init, ask = init.replace(rd, "<tmp run dir>"), ask.replace(rd, "<tmp run dir>")
        config = json.loads((tmp / "run" / "config.json").read_text())
        todo = certify.todo_units(config, tmp / "run", 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"dryrun.sh settings: budget ${float(s['budget']):.2f}, models {', '.join(s['models'])}, max_output "
          f"{s['max_output']}, effort {s['effort']}, jobs {s['jobs']}, bugs {s['bugs']}")
    print(f"\n$ certify.py init <tmp run dir> (dryrun.sh's arguments)\n{init}")
    print(f"\n$ certify.py ask <tmp run dir> --attempt 1 --budget {s['budget']}   (no --yes: nothing sent)\n{ask}")

    budget = float(s["budget"])
    prompts, rows, inp = {}, [], {}
    for _, model, b in todo:                          # todo_units order: bug by bug, then model
        if b["key"] not in prompts:
            prompts[b["key"]] = certify.build_prompt(b)
        pin, pout = config["models"][model]["price_in"], config["models"][model]["price_out"]
        p = prompts[b["key"]]
        likely = (len(run_testgen.SYSTEM + p) / 4 * pin + OUT_TOKENS * pout) / 1e6
        worst = certify.worst_cost(p, pin, pout, config["max_output"])
        group = "s6_kept" if certify.GROUPS["s6_kept"](b) else "s6_dropped"
        rows.append((group, model.split(":")[-1], likely, worst, b["key"]))
        inp[len(rows) - 1] = (len(run_testgen.SYSTEM + p) / 4 * pin, pout)     # input cost x 1e6, output price

    tot_l, tot_w = sum(r[2] for r in rows), sum(r[3] for r in rows)
    m = re.search(r"likely cost\s+~\$([\d.]+).*\n\s*worst case\s+\$([\d.]+)", ask)
    if not m or (f"{tot_l:.2f}", f"{tot_w:.2f}") != m.groups():
        sys.exit(f"this split's totals (${tot_l:.2f} likely, ${tot_w:.2f} worst) differ from certify.py ask's")

    est = {"settings": s, "attempt1": {"requests": len(rows), "likely": tot_l, "worst": tot_w}, "groups": {},
           "left_for_attempt2": budget - tot_l, "orders": []}
    print("\nAttempt 1 by group (same formulas as ask; totals match its output):")
    print(f"  {'group':<11}{'bugs':>5}{'requests':>10}{'likely':>9}{'worst':>9}")
    for g in ("s6_kept", "s6_dropped", "all"):
        rs = [r for r in rows if g == "all" or r[0] == g]
        est["groups"][g] = {"bugs": len({r[4] for r in rs}), "requests": len(rs), "likely": sum(r[2] for r in rs),
                            "worst": sum(r[3] for r in rs)}
        print(f"  {g:<11}{len({r[4] for r in rs}):>5}{len(rs):>10}{'$%.2f' % sum(r[2] for r in rs):>9}"
              f"{'$%.2f' % sum(r[3] for r in rs):>9}")
    est["per_request"] = {mod: {"likely": max(r[2] for r in rows if r[1] == mod),
                                "worst": max(r[3] for r in rows if r[1] == mod)} for mod in dict.fromkeys(r[1] for r in rows)}
    print("  per request (largest prompt): " + "; ".join(
        f"{mod} likely ${v['likely']:.3f}, worst ${v['worst']:.3f}" for mod, v in est["per_request"].items()))
    print(f"  after a likely attempt 1, the ${budget:.2f} budget leaves ${budget - tot_l:.2f} for attempt 2")

    a1 = [(g, 1, mod, l, w) for g, mod, l, w, _ in rows]
    a2 = [(g, 2, mod, l, w) for g, mod, l, w, _ in rows]
    k1, k2 = [r for r in a1 if r[0] == "s6_kept"], [r for r in a2 if r[0] == "s6_kept"]
    d1, d2 = [r for r in a1 if r[0] == "s6_dropped"], [r for r in a2 if r[0] == "s6_dropped"]
    orders = {"dryrun.sh's order (all of attempt 1, then attempt 2)": ([a1], [a1, a2]),
              "S6-kept first (both attempts of S6-kept bugs, then S6-dropped)": ([k1, d1], [k1, k2, d1, d2])}
    print(f"\nThe ${budget:.2f} guard played forward (each ask on its own; every request at its likely cost, none "
          f"failing; see the docstring):")
    cnt = lambda rs, g, at: sum(1 for r in rs if r[0] == g and r[1] == at)     # noqa: E731
    for name, (none_fail, all_fail) in orders.items():
        print(f"  {name}:")
        o = {"order": name, "cases": {}}
        for case, asks in (("no attempt-1 failure", none_fail), ("every attempt-1 answer fails", all_fail)):
            seq = [r for ask_ in asks for r in ask_]
            sent, spent, cuts = play(asks, budget)
            parts = [f"{g} a{at} {cnt(sent, g, at)}/{cnt(seq, g, at)}" for g in ("s6_kept", "s6_dropped")
                     for at in (1, 2) if cnt(seq, g, at)]
            print(f"    {case}: sent {len(sent)} of {len(seq)} ({', '.join(parts)}), spent ${spent:.2f}"
                  + (f"; cut at: {', '.join(f'{c[0]} a{c[1]} {c[2]}' for c in cuts)}" if cuts else ""))
            o["cases"][case] = {"sent": len(sent), "of": len(seq), "spent": spent,
                                "by_group": {f"{g} a{at}": [cnt(sent, g, at), cnt(seq, g, at)]
                                             for g in ("s6_kept", "s6_dropped") for at in (1, 2) if cnt(seq, g, at)},
                                "stops_at": [list(c[:3]) for c in cuts]}
        seq = [r for ask_ in all_fail for r in ask_]
        exact = max(sum(r[3] for r in seq[:k]) + seq[k][4] for k in range(len(seq)))
        need = cents_up(exact)
        while len(play(all_fail, need)[0]) < len(seq):          # float order: never print a budget that falls short
            need = round(need + 0.01, 2)
        print(f"    smallest whole-cent budget that sends every request even if every attempt-1 answer fails: "
              f"${need:.2f} (exactly ${exact:.7f})")
        o["budget_for_all"], o["budget_for_all_exact"] = need, exact
        est["orders"].append(o)

    worst_all = cents_up(2 * tot_w)
    wa = [[(g, at, mod, w, w) for g, mod, l, w, _ in rows] for at in (1, 2)]
    while len(play(wa, worst_all)[0]) < 2 * len(rows):
        worst_all = round(worst_all + 0.01, 2)
    print(f"\nWith every request at its worst case ({int(config['max_output']):,} output tokens), a budget of "
          f"${worst_all:.2f} sends all {2 * len(rows)} (both attempts).")

    def a1_sent(tokens):                                # dryrun.sh's attempt-1 ask, every request at `tokens` output
        r1 = [(g, 1, mod, (inp[i][0] + tokens * inp[i][1]) / 1e6, w) for i, (g, mod, _, w, _) in enumerate(rows)]
        return len(play([r1], budget)[0])
    lo, hi = 0, int(s["max_output"])                    # largest output tokens per request that sends all of attempt 1
    if a1_sent(hi) == len(rows):
        lo = hi
    else:
        while hi - lo > 1:
            mid = (lo + hi) // 2
            lo, hi = (mid, hi) if a1_sent(mid) == len(rows) else (lo, mid)
    print(f"The ${budget:.2f} budget sends all {len(rows)} attempt-1 requests if every answer has at most {lo:,} "
          f"output tokens (input at len/4). The limit is on the total cost, so a longer answer fits if others are "
          f"shorter; with every answer above it, the budget cuts attempt 1 itself"
          + (f" (every answer at {hi:,}: {a1_sent(hi)} of {len(rows)} sent)." if lo < int(s["max_output"]) else "."))

    one_fail = {}                                       # one failed attempt-1 request, the rest at the likely cost
    for mod in dict.fromkeys(r[1] for r in rows):
        answered, spent_first = [], []
        for j in (i for i, r in enumerate(rows) if r[1] == mod):
            ask1 = [(g, 1, md, w if i == j else l, w, i) for i, (g, md, l, w, _) in enumerate(rows)]
            sent1, spent1, _ = play([ask1], budget)
            got = {x[5] for x in sent1} - {j}           # answered by the first ask (request j failed)
            retry = [(rows[i][0], 1, rows[i][1], rows[i][2], rows[i][3], i) for i in range(len(rows)) if i not in got]
            sent2, _, _ = play([retry], budget - spent1)    # the second ask: every unanswered unit, in order
            answered.append(len(got) + len(sent2))
            spent_first.append(spent1)
        one_fail[mod] = {"answered_min": min(answered), "answered_max": max(answered), "of": len(rows),
                         "spent_after_first_ask_min": min(spent_first), "spent_after_first_ask_max": max(spent_first)}
        print(f"One failed {mod} request in attempt 1 (any one of its {len(answered)}; billed at its worst case, the "
              f"rest at the likely cost): ${min(spent_first):.2f}"
              + (f" to ${max(spent_first):.2f}" if f"{max(spent_first):.2f}" != f"{min(spent_first):.2f}" else "")
              + f" spent after the first ask; {min(answered)}"
              + (f" to {max(answered)}" if max(answered) != min(answered) else "")
              + f" of {len(rows)} attempt-1 units answered after the retry ask"
              + (" (its retry fits)." if min(answered) == len(rows) else
                 " (the retry's worst case no longer fits: that bug gets no answer from this model, and no attempt 2)."))
    files_scale = sorted(glob.glob(str(REPO / SCALE)))
    toks = [json.loads(l)["output_tokens"] for f in files_scale for l in Path(f).read_text().splitlines() if l.strip()]
    if toks:
        est["scale"] = {"source": SCALE, "answers": len(toks), "mean": round(sum(toks) / len(toks)), "max": max(toks),
                        "above_cut": sum(x > lo for x in toks)}
        print(f"For scale (suite answers, not witnesses): {SCALE} has {len(toks)} answers, "
              f"{est['scale']['mean']:,} output tokens on average, at most {max(toks):,}; {est['scale']['above_cut']} "
              f"above {lo:,}.")
    est["worst_case_budget_for_all"] = worst_all
    est["attempt1_max_output_tokens"] = lo
    est["one_failed_request"] = one_fail

    files = list(INPUTS) + [s["bugs"]] + sorted({str(Path(b["design"]) / f)
                                                for b in json.loads((REPO / s["bugs"]).read_text())
                                                for f in DESIGN_FILES if (REPO / b["design"] / f).exists()})
    tops = {b["design"]: json.loads((REPO / b["design"] / "meta.json").read_text())["top"]
            for b in json.loads((REPO / s["bugs"]).read_text())}
    files += sorted(f"{d}/{t}.v" for d, t in tops.items())
    hashes = {f: sha(REPO / f) for f in files}
    prompt_sha = hashlib.sha256("".join(f"{k}\0{p}\0" for k, p in prompts.items()).encode()).hexdigest()
    print(f"\nInputs (sha256): " + "; ".join(f"{f} {h[:12]}" for f, h in hashes.items())
          + f"; the {len(prompts)} prompts {prompt_sha[:12]}")
    est["made"] = {"command": "python3 -B experiments/hard_ab/dryrun_estimate.py" + (f" --json {a.json}" if a.json else ""),
                   "time": datetime.now().astimezone().isoformat(timespec="seconds"), "sha256": hashes,
                   "prompts_sha256": prompt_sha, "bug_keys": list(prompts)}
    if a.json:
        Path(a.json).write_text(json.dumps(est, indent=1) + "\n")


if __name__ == "__main__":
    main()
