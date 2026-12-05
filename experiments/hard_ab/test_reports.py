#!/usr/bin/env python3
"""Checks for the hard_ab report scripts: freeze.py, gate1_report.py, make_dryrun_bugs.py and dryrun_estimate.py's
dryrun.sh parsing (GATE 1 tooling).

    docker run --rm --network none --label hard_ab_test=reports -v "$(pwd)/scripts":/work/scripts:ro \
        -v "$(pwd)/experiments/hard_ab":/work/experiments/hard_ab:ro -v "$(pwd)/results/hard_ab":/work/results/hard_ab:ro \
        -w /work rtl-env python3 -B experiments/hard_ab/test_reports.py

Scratch inputs only. Each check points the scripts' paths (REPO, G1, NOV, DESIGN, RECORDS, FROZEN) at a new scratch
folder, and the real FROZEN.md and results/hard_ab files (gate1/tests aside) are hashed before and after: they must
not change. The freeze checks build a scratch git repository with a tracked clean file, tracked modified files, a
staged file, untracked files and ignored files. HARD_AB_CODE=<dir> loads the three scripts from <dir> instead, to run
the same checks on other copies of them.
"""

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CODE = Path(os.environ.get("HARD_AB_CODE") or HERE).resolve()
sys.path[:0] = [str(CODE), str(HERE), str(REPO / "scripts")]
import freeze                       # noqa: E402
import gate1_report                 # noqa: E402
import make_dryrun_bugs             # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="test_reports_")).resolve()
FAILS = []

QUEUE = [{"idx": 1, "op": "priority_swap", "kill_runs": 0}, {"idx": 2, "op": "reset_missing", "kill_runs": 0},
         {"idx": 3, "op": "width_trunc", "kill_runs": 0}, {"idx": 4, "op": "blocking_assign", "kill_runs": 0},
         {"idx": 5, "op": "stage_swap", "kill_runs": 1}]
NOV_VERDICTS = {1: "keep", 2: "keep", 3: "drop", 4: "drop", 5: "drop"}
SELECTED = [{"idx": 1, "tier": "hard", "op": "priority_swap"}, {"idx": 2, "tier": "hard", "op": "reset_missing"},
            {"idx": 11, "tier": "medium", "op": "priority_swap"}, {"idx": 12, "tier": "medium", "op": "blocking_assign"},
            {"idx": 21, "tier": "easy", "op": "stage_swap"}]
GOLDEN = ("module toy (input clk, input rst_n, input [3:0] a, output reg [3:0] y);\n"
          "  always @(posedge clk) if (!rst_n) y <= 4'd0; else y <= a;\nendmodule\n")
SPEC = "The output y follows input a one cycle later. When rst_n is low, y is zero.\n"
KEEP = {"verdict": "keep", "reason": "differs after reset", "spec_quote": ["When rst_n is low, y is zero."],
        "input_limits": [], "effect": "After reset the output y is not zero."}
EQUIV = {"verdict": "equivalent", "reason": "same outputs", "spec_quote": [], "input_limits": [], "effect": ""}
SENTINEL = "earlier list, must stay\n"


def check(name, cond, detail=""):
    detail = " | ".join(l.strip() for l in str(detail).splitlines() if l.strip())[:400]     # one line per check
    print(f"{'ok  ' if cond else 'FAIL'} {name} {detail}", flush=True)
    if not cond:
        FAILS.append(name)


@contextlib.contextmanager
def case(name):
    """A check block: an exception in it (for example on an older copy of a script) is one failed check."""
    try:
        yield
    except Exception as e:
        check(f"{name}: runs", False, f"{type(e).__name__}: {e}")


def real_files():
    """sha256 of the real files these scripts write or read: FROZEN.md and results/hard_ab (gate1/tests aside)."""
    res = REPO / "results" / "hard_ab"
    files = [REPO / "experiments" / "hard_ab" / "FROZEN.md"]
    if res.exists():
        files += sorted(p for p in res.rglob("*") if p.is_file() and "gate1/tests" not in p.relative_to(res).as_posix())
    return {str(p.relative_to(REPO)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.exists()}


def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data, indent=1) + "\n")
    return p


def run(mod, *argv):
    """mod.main() with sys.argv set: (stdout, exit status). Refuses unless every path the module writes is scratch."""
    paths = [getattr(mod, a) for a in ("REPO", "G1", "NOV", "DESIGN", "FROZEN") if hasattr(mod, a)]
    for p in paths + list(getattr(mod, "RECORDS", {}).values()):
        if not Path(p).resolve().is_relative_to(TMP):
            raise RuntimeError(f"{mod.__name__}: {p} is not a scratch path")
    buf, old, status = io.StringIO(), sys.argv, 0
    sys.argv = [str(mod.__file__), *map(str, argv)]
    try:
        with contextlib.redirect_stdout(buf):
            mod.main()
    except SystemExit as e:
        status = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        sys.argv = old
    return buf.getvalue(), status


def scratch():
    """A new scratch repository root with nov15-like inputs; gate1_report's and make_dryrun_bugs's paths point in it."""
    root = Path(tempfile.mkdtemp(dir=TMP)).resolve()
    g1 = root / "results" / "hard_ab" / "gate1"
    for mod in (gate1_report, make_dryrun_bugs):
        mod.REPO, mod.G1, mod.NOV = root, g1, root / "nov"
    make_dryrun_bugs.DESIGN = root / "design"
    make_dryrun_bugs.RECORDS = {"hard": g1 / "check_d" / "audit", "medium": g1 / "dryrun_descriptions" / "medium"}
    write(root / "nov" / "queue.json", {"queue": {"hard": QUEUE}})
    write(root / "nov" / "selected.json", SELECTED)
    for i, v in NOV_VERDICTS.items():
        write(root / "nov" / "audit" / f"m{i:04d}.json", {"idx": i, "verdict": v})
    write(root / "design" / "meta.json", {"top": "toy"})
    write(root / "design" / "toy.v", GOLDEN)
    write(root / "design" / "spec.md", SPEC)
    return g1


def report():
    return run(gate1_report)[0]


# ---- gate1_report.py ----

def summary_new(complete=True):
    """audit.py's summary.json in the new format: finding 6's case (a plan-limit call re-batched 4 candidates)."""
    return {"tier": "hard", "quota": 14, "queue": 5, "screened_out": 1, "to_audit": 4, "audited": 11, "kept": [1],
            "selected": [1] if complete else None, "selection_complete": complete, "done": 12, "valid_audits": 11,
            "no_valid_audit": 1, "pending": 0 if complete else 2, "limit_waits": 1,
            "verdicts": {"keep": 1, "equivalent": 10, "not_in_spec": 0, "null": 1}, "dropped_keep_verdicts": {},
            "calls": 4, "calls_failed": 1, "plan_minutes": 33.2, "minutes_per_valid_audit": 3.02,
            "minutes_per_call_slot": 2.21, "settings": {"max_tries": 3, "only": None}}


def summary_old():
    return {"tier": "hard", "quota": 14, "queue": 5, "screened_out": 1, "to_audit": 4, "audited": 11, "kept": [1],
            "selected": [1], "verdicts": {"keep": 1, "equivalent": 10, "not_in_spec": 0, "null": 0},
            "dropped_keep_verdicts": {}, "calls": 4, "calls_failed": 1, "plan_minutes": 33.2,
            "minutes_per_candidate_audit": 2.21, "settings": {"max_tries": 3, "only": None}}


def hard_state():
    out = {"1": {"attempts": 1, "status": "done", "outcome": {"verdict": "keep", "kept": True, "problems": []}},
           "2": {"attempts": 1, "status": "done", "outcome": {"verdict": "equivalent", "kept": False, "problems": []}}}
    return {"candidates": out, "calls": [], "limit_waits": 0}


def screen(verdicts, undef=True):
    """equiv_screen.py's output. A verdict is "equivalent", "unproven" (the plain proof fails), "xlit" (the x/z-literal
    rule stops it, no round) or "undef_fails" (the plain proof passes, the -undef proof does not)."""
    def one(i, v):
        rounds = {"equivalent": [False, True] if undef else [False], "unproven": [False], "xlit": [],
                  "undef_fails": [False, True]}[v]
        why = {"equivalent": "every match point proven", "unproven": "ports unproven: y",
               "xlit": "x or z literal in mutant: 1'bx", "undef_fails": "ports unproven (-undef): y"}[v]
        return {"idx": i, "verdict": "equivalent" if v == "equivalent" else "unproven", "why": why,
                "seconds": 10 + i, "kill_runs": 0, "rounds": [{"undef": u, "status": "ok"} for u in rounds]}
    return {"seq": 5, **({"undef": True} if undef else {}), "minutes": 1.5,
            "results": [one(i, v) for i, v in verdicts.items()]}


def dryrun_list():
    tiers = [("hard", "priority_swap"), ("hard", "width_trunc"), ("hard", "reset_missing"), ("medium", "stage_swap"),
             ("medium", "blocking_assign")]
    return [{"key": f"gen_r3_opus/m{i:04d}", "idx": i, "tier": t, "op": op,
             "s6_kept_op": op not in ("reset_missing", "blocking_assign"), "effect": "x", "auditor_witness_ok": True}
            for i, (t, op) in enumerate(tiers, 1)]


def dryrun_report(keys):
    def model(cost, n):
        g = {"all": (n[0], 5), "s6_kept": (n[1], 3), "s6_dropped": (n[2], 2), "hard": (n[3], 3), "medium": (n[4], 2),
             "s6_kept_hard": (n[5], 2), "s6_kept_medium": (n[6], 1)}
        return {"requests": 7, "errors": 1, "cost": cost, "certified": n[0], "output_tokens_mean": 5000,
                "hit_token_limit": 0, "bugs": {k: {"certified": True} for k in keys},
                "groups": {k: {"bugs": b, "certified": c} for k, (c, b) in g.items()}}
    return {"budget": 3.0, "spent": 1.2345, "models": {"openai:gpt-6-luna": model(0.1234, (3, 2, 1, 2, 1, 1, 1)),
                                                        "openai:gpt-6.1-terra": model(1.1111, (4, 3, 1, 3, 1, 2, 1))}}


def check_a_files(g1, nov_retried):
    """check (a)'s candidates.json for 2 candidates that match nov15's, and nov15's own, with nov15 retrying some."""
    cands = [{"idx": i, "op": "priority_swap", "status": "fail", "kill_runs": 3, "killed_by_runs": [1, 5, 9],
              "runs": 200} for i in (0, 1)]
    write(g1 / "check_a" / "gen_r3_opus" / "candidates.json",
          {"salt": "nov15-killrate", "runs": 200, "cycles": 1500, "timeout": 75, "nov15_limit": True, "jobs": 2,
           "minutes": 0.5, "candidates": [{**c, "seconds": 12.0 + c["idx"]} for c in cands]})
    write(g1.parents[2] / "nov" / "candidates.json",
          {"candidates": [{**c, **({"retried_timeout": True} if c["idx"] in nov_retried else {})} for c in cands]})


def test_gate1_report():
    with case("(a) nov15's own timeout retries"):
        g1 = scratch()
        check_a_files(g1, nov_retried={1})
        out = report()
        line = next((l for l in out.splitlines() if l.startswith("- (a)")), "")
        check("(a) PASS, the rule named, this run's retries and nov15's own among the same candidates",
              line.startswith("- (a) **PASS**: 2 of 2 candidates") and "time limit 75 s (nov15's rule)" in line
              and "0 timeout retries. nov15's own run retried 1 of these 2 after a timeout, so the match is on final "
              "values; this run did not exercise the retry path." in line, line)

    with case("(a) no kill rate (a timeout) on one or both sides"):
        g1 = scratch()
        check_a_files(g1, nov_retried=set())
        p = g1 / "check_a" / "gen_r3_opus" / "candidates.json"
        ours, nov_p = json.loads(p.read_text()), g1.parents[2] / "nov" / "candidates.json"
        nov = json.loads(nov_p.read_text())
        for c in ours["candidates"] + nov["candidates"]:
            if c["idx"] == 1:
                c.update(status="timeout", kill_runs=None, killed_by_runs=[])
        write(p, ours)
        write(nov_p, nov)
        line = next((l for l in report().splitlines() if l.startswith("- (a)")), "")
        check("(a) both sides without a kill rate: the same tier, PASS",
              line.startswith("- (a) **PASS**: 2 of 2 candidates") and "2 of 2 the same tier" in line, line)
        ours["candidates"][1].update(status="fail", kill_runs=3, killed_by_runs=[1, 5, 9])
        write(p, ours)
        line = next((l for l in report().splitlines() if l.startswith("- (a)")), "")
        check("(a) a kill rate on one side only: FAIL, no crash",
              line.startswith("- (a) **FAIL**: 1 of 2 candidates") and "1 of 2 the same tier" in line, line)

    with case("(c) the tight-budget lines"):
        g1 = scratch()
        write(g1 / "check_c" / "test_spend_guard.log", "ok   tight: stopped early 2 requests\nok   tight: server "
              "bill <= budget $0.0736 (8 requests worst $0.3)\n\nALL OK\n")
        out = report()
        check("(c) tight budget from test_spend_guard.py, requests sent, bill and worst case from the log",
              "Tight budget $0.10 (test_spend_guard.py) with greedy billing: stopped after 2 of 8 requests, server "
              "bill $0.0736 (all 8 at their worst case: $0.3)." in out, out.split("(c)")[1].split("\n")[0])
        write(g1 / "check_c" / "test_spend_guard.log", "ok   one \n\nALL OK\n")
        out = report()
        check("(c) no tight-budget lines: said", "Tight-budget lines not found in the log." in out)

    with case("(c) a failing log"):
        g1 = scratch()
        write(g1 / "check_c" / "test_spend_guard.log", "ok   one 1 request\nok   two \nFAIL three wrong\n\n"
                                                         "FAILED: ['three']\n")
        out = report()
        check("(c) a failing log: 2 ok, 1 failed (the closing FAILED line is not a check)",
              "(c) **FAIL**: 2 checks ok, 1 failed" in out, out.split("(c)")[1].split("\n")[0][:80])
        write(g1 / "check_c" / "test_spend_guard.log", "ok   one \n\nALL OK\n")
        out = report()
        check("(c) a passing log: 1 ok, 0 failed", "(c) **PASS**: 1 checks ok, 0 failed" in out)

    with case("(d) nothing run"):
        g1 = scratch()
        out = report()
        check("(d) no summary.json: '(d) audit: not run'", "- (d) audit: not run" in out,
              next((l for l in out.splitlines() if "(d) audit" in l), "no (d) audit line"))
        check("(d) no screen files: screen and soundness 'not run'",
              "- (d) screen: not run" in out and "- (d) soundness: not run" in out)
        write(g1 / "check_d" / "audit" / "state.json", hard_state())
        out = report()
        check("(d) state.json only: still 'not run', marked started", "- (d) audit: not run (state.json exists" in out)

    with case("(d) old summary format"):
        g1 = scratch()
        write(g1 / "check_d" / "audit" / "summary.json", summary_old())
        write(g1 / "check_d" / "audit" / "state.json", hard_state())
        out = report()
        line = next((l for l in out.splitlines() if l.startswith("- (d) audit")), "")
        check("(d) old format: says so", "old format" in line, line[:120])
        check("(d) old format: its audited count and minutes per candidate not printed",
              "2.21" not in out and "11 audited" not in out, line)
        check("(d) old format: kept compared with nov15", "**Kept 1** (nov15 kept 2): both kept 1, new [], nov15's "
                                                         "not kept [2]" in out)

    with case("(d) new summary format"):
        g1 = scratch()
        write(g1 / "check_d" / "audit" / "summary.json", summary_new())
        write(g1 / "check_d" / "audit" / "state.json", hard_state())
        out = report()
        line = next((l for l in out.splitlines() if l.startswith("- (d) audit")), "")
        check("(d) new format: minutes per valid audit, and per call slot apart",
              "**3.02 min per valid audit** (2.21 per call slot)" in line and "per candidate" not in out, line)
        check("(d) new format: done, valid audits, no valid audit, pending, selection",
              "12 candidates done: 11 with a valid audit, 1 with none after 3 tries; 0 pending; selection complete. "
              "4 calls (1 failed), 33.2 plan minutes" in line)
        check("(d) new format, fewer kept than the quota: the shortfall said",
              "  - Selected: all 1 kept, **13 short of the 14 quota** (all 4 candidates left after the screen are "
              "done): [1]." in out
              and "Selected (the first" not in out)
        write(g1 / "check_d" / "audit" / "summary.json", {**summary_new(), "quota": 1})
        out = report()
        check("(d) new format, the quota met: selected list", "Selected (the first 1 kept, in queue order): [1]." in out
              and "short of" not in out)
        write(g1 / "check_d" / "audit" / "summary.json", summary_new())
        check("(d) new format: nov15's lost bug explained", "    - m0002 (reset_missing): equivalent; -" in out)
        write(g1 / "check_d" / "audit" / "summary.json", summary_new(complete=False))
        out = report()
        check("(d) new format, selection not complete: said, no selected list",
              "2 pending; selection **not complete**" in out and "Selected: not known" in out
              and "Selected (the first" not in out)
        write(g1 / "check_d" / "audit" / "summary.json", {**summary_new(complete=False), "valid_audits": 0,
                                                           "minutes_per_valid_audit": None,
                                                           "minutes_per_call_slot": None, "stopped": "3 failed calls"})
        out = report()
        check("(d) new format, nothing to divide by and a stop reason: n/a, the reason shown",
              "**n/a min per valid audit** (n/a per call slot)" in out and "**Stopped: 3 failed calls**." in out)

    with case("(d) screen against screen_noundef.json"):
        g1 = scratch()
        write(g1 / "check_d" / "screen.json", screen({1: "unproven", 2: "unproven", 3: "equivalent", 4: "unproven"}))
        out = report()
        check("(d) screen.json alone: reported, what ran counted from the rounds, no comparison",
              "- (d) screen: 4 kill_runs 0 hard candidates" in out and "(-seq 5; x/z-literal rule stopped 0; plain "
              "proof on 4 (1 passed), then -undef proof on those 1 (1 passed); " in out and "screen_noundef" not in out)
        write(g1 / "check_d" / "screen.json", screen({1: "xlit", 2: "undef_fails", 3: "equivalent", 4: "unproven"}))
        out = report()
        check("(d) screen: an x-literal stop and an -undef failure counted",
              "(-seq 5; x/z-literal rule stopped 1; plain proof on 3 (2 passed), then -undef proof on those 2 (1 "
              "passed); " in out and "**1 proven equivalent**" in out, next((l for l in out.splitlines()
                                                                             if "(d) screen" in l), ""))
        write(g1 / "check_d" / "screen.json", screen({1: "unproven", 2: "unproven", 3: "equivalent", 4: "unproven"}))
        write(g1 / "check_d" / "screen_noundef.json",
              screen({1: "unproven", 2: "equivalent", 3: "equivalent", 4: "equivalent"}, undef=False))
        out = report()
        line = next((l for l in out.splitlines() if "screen_noundef.json" in l), "")
        check("(d) screen vs screen_noundef.json: 2 changed, idx [2, 4]",
              "(4 candidates, plain proof only, without -undef): **2 changed verdict** (equivalent to unproven 2): "
              "idx [2, 4]." in line,
              line)
        write(g1 / "check_d" / "screen_kept8.json", screen({1: "unproven", 2: "unproven", 5: "unproven"}))
        out = report()
        check("(d) soundness: the count of bugs comes from the file, and no -undef proof ran on them",
              "- (d) soundness: the screen on nov15's 3 kept kill_runs 0 hard bugs: 0 equivalent, 3 unproven "
              "(1.5 min; x/z-literal rule stopped 0; plain proof on 3 (0 passed), so no -undef proof ran). Must be 0 "
              "equivalent: **PASS**." in out)

    with case("kill-rate time limits"):
        g1 = scratch()
        out = report()
        check("time limits: no designs_dec04, said", "- Kill-rate time limits: no designs_dec04 design" in out)
        root = g1.parents[2]
        for name, diff in (("d_hi", {"timeout": 25, "runs": 6, "cycles": 8000}),
                           ("d_lo", {"timeout": 300, "runs": 8, "cycles": 40250}),
                           ("d_eq", {"timeout": 600, "runs": 10, "cycles": 30000}),
                           ("d_big", {"timeout": 300, "runs": 8, "cycles": 8000})):
            write(root / "designs_dec04" / name / "diff.json", diff)
        write(root / "designs_dec04" / "notes" / "x.txt", "no diff.json here\n")
        out = report()
        line = next((l for l in out.splitlines() if "Kill-rate" in l), "")
        check("time limits: higher, equal and lower counted with bugs.killrate_limit; the hang cost from the largest",
              "on the 4 designs_dec04 designs with a diff.json" in line and "higher on 2 (up to 6.2x: d_hi 468 s "
              "against 75 s), equal on 1 (d_eq), lower on 1 (d_lo 838 against 900)" in line
              and "up to 5.9 h (d_big, 4218 s)." in line and "No diff.json" not in line, line)
        write(root / "designs_dec04" / "d_nodiff" / "meta.json", {"top": "toy"})
        line = next((l for l in report().splitlines() if "Kill-rate" in l), "")
        check("time limits: a design folder (meta.json) with no diff.json is named, a folder that is no design is not",
              line.endswith("**No diff.json, so no kill rate: d_nodiff.**") and "notes" not in line, line)
        for name in ("d_hi", "d_big"):
            shutil.rmtree(root / "designs_dec04" / name)
        line = next((l for l in report().splitlines() if "Kill-rate" in l), "")
        check("time limits: none higher: no 'up to' ratio", "higher on 0, equal on 1 (d_eq), lower on 1" in line
              and "x:" not in line and "up to 2.5 h (d_eq, 1800 s)" in line, line)

    with case("dry-run estimate"):
        g1 = scratch()
        write(g1 / "certify_dryrun_bugs.json", dryrun_list())
        write(g1 / "certify_dryrun_bugs.log", "5 of 5 bugs have a new auditor description that passes the check\n")
        root = g1.parents[2]
        inp = write(root / "experiments" / "hard_ab" / "certify.py", "# certify\n")
        keys = [b["key"] for b in dryrun_list()]
        est = {"settings": {"budget": "3"}, "attempt1": {"requests": 10, "likely": 1.5, "worst": 4.0},
               "groups": {"s6_kept": {"bugs": 3, "likely": 0.9}, "s6_dropped": {"bugs": 2, "likely": 0.6}},
               "left_for_attempt2": 1.5, "per_request": {"luna": {"worst": 0.03}, "terra": {"worst": 0.29}},
               "orders": [{"order": "order A", "budget_for_all": 3.2001, "cases": {"every attempt-1 answer fails": {
                   "sent": 15, "of": 20, "by_group": {"s6_kept a1": [6, 6], "s6_kept a2": [1, 6]}}}}],
               "worst_case_budget_for_all": 8.0, "attempt1_max_output_tokens": 9233,
               "one_failed_request": {"luna": {"answered_min": 10, "answered_max": 10, "of": 10},
                                      "terra": {"answered_min": 8, "answered_max": 9, "of": 10}},
               "made": {"sha256": {"experiments/hard_ab/certify.py": hashlib.sha256(inp.read_bytes()).hexdigest()},
                        "bug_keys": keys}}
        write(g1 / "certify_dryrun_estimate.json", est)
        out = report()
        check("dry-run bug list: witnesses counted, the bug list log's first line quoted",
              "3 with operators S6 keeps (hard 2, medium 1); 5 with a working auditor witness. "
              "`certify_dryrun_bugs.log`: \"5 of 5 bugs have a new auditor description that passes the check\"" in out)
        check("dry-run estimate: from the json, after the bug list, the likely cost and the no-failure condition said",
              "- Certifier dry-run estimate (`results/hard_ab/gate1/certify_dryrun_estimate.json`, from certify.py init "
              "and ask without --yes in a temporary run dir, nothing sent; likely cost = certify.py's guess of 8,000 "
              "output tokens per request): attempt 1 is 10 requests, likely $1.50 (S6-kept 3 bugs $0.90, S6-dropped 2 "
              "bugs $0.60), worst case $4.00. Of the $3.00 budget, $1.50 is left for attempt 2 after a likely attempt 1 "
              "with no failed request; a request is sent only if its worst case fits (luna $0.030; terra $0.290). Every "
              "dollar figure here is in guard dollars, at twice list price as dryrun.sh sets the prices, so the OpenAI "
              "bill is about half." in out
              and out.index("dry-run bug list") < out.index("dry-run estimate") and "stale" not in out, out[-1500:])
        check("dry-run estimate: the budget that sends all is rounded up to the cent, with the play's conditions",
              "  - order A, if every attempt-1 answer fails (every request at its likely cost, none failing): sent 15 "
              "of 20 (s6_kept a1 6/6, s6_kept a2 1/6); a budget of $3.21 sends all 20." in out, out[-1500:])
        check("dry-run estimate: the margins line (tokens, one failed request, all at worst case)",
              "  - The margins: the $3.00 budget sends all of attempt 1 if every answer has at most 9,233 output "
              "tokens; the limit is on the total cost, so a longer answer fits if others are shorter; one failed luna "
              "request: 10 of 10 attempt-1 units answered; one failed terra request: 8 to 9 of 10 attempt-1 units "
              "answered (a failed request is billed at its worst case, and its retry is sent only if that fits); every "
              "request at its worst case needs $8.00." in out and "only while" not in out, out[-1500:])
        write(g1 / "certify_dryrun_estimate.json", {**est, "scale": {"source": "results/x/*.jsonl", "answers": 16,
                                                                     "mean": 7466, "max": 8442, "above_cut": 0}})
        out = report()
        check("dry-run estimate: measured answer lengths for scale, when the json has them",
              "if every answer has at most 9,233 output tokens (for scale: the 16 suite answers in "
              "`results/x/*.jsonl` had 7,466 on average, at most 8,442); the limit is on the total cost, so a longer "
              "answer fits if others are shorter; one failed luna request" in out, out[-900:])
        one = {"luna": {"answered_min": 10, "answered_max": 10, "of": 10, "spent_after_first_ask_min": 2.5512,
                        "spent_after_first_ask_max": 2.5549},
               "terra": {"answered_min": 8, "answered_max": 9, "of": 10, "spent_after_first_ask_min": 2.6,
                         "spent_after_first_ask_max": 2.7234}}
        write(g1 / "certify_dryrun_estimate.json", {**est, "one_failed_request": one})
        out = report()
        check("dry-run estimate: the spend after the first ask, one figure when min and max round alike",
              "; one failed luna request: $2.55 spent after the first ask, 10 of 10 attempt-1 units answered; one "
              "failed terra request: $2.60 to $2.72 spent after the first ask, 8 to 9 of 10 attempt-1 units "
              "answered (a failed request" in out, out[-900:])
        write(g1 / "certify_dryrun_estimate.json", est)
        write(inp, "# certify, changed\n")
        out = report()
        check("dry-run estimate: an input changed since: stale, the file named",
              "**The estimate is stale: changed since it was made: experiments/hard_ab/certify.py. Rerun "
              "dryrun_estimate.py.**" in out, out[-900:])
        write(inp, "# certify\n")
        write(g1 / "certify_dryrun_bugs.json", dryrun_list()[1:])
        out = report()
        check("dry-run estimate: other bugs in the list: stale", "**The estimate is stale: it was made from other "
                                                                 "bugs." in out, out[-900:])
        write(g1 / "certify_dryrun_bugs.json", dryrun_list())
        write(g1 / "certify_dryrun_estimate.json", {k: v for k, v in est.items() if k != "made"})
        out = report()
        check("dry-run estimate: no record of its inputs: stale",
              "**The estimate is stale: it has no record of the files it was made from." in out, out[-900:])

    with case("certifier dry run"):
        g1 = scratch()
        out = report()
        check("dry run: no bug list, not run", "dry run: not run" in out and "Certifier dry run" in out)
        write(g1 / "certify_dryrun_bugs.json", dryrun_list())
        out = report()
        check("dry run: bug list counted from the file", "Certifier dry-run bug list (`results/hard_ab/gate1/"
              "certify_dryrun_bugs.json`): 5 bugs (hard 3, medium 2), 3 with operators S6 keeps (hard 2, medium 1); 5 "
              "with a working auditor witness." in out)
        check("dry run: no report.json, 'dry run: not run'", "- Certifier dry run: not run" in out)
        keys = [b["key"] for b in dryrun_list()]
        write(g1 / "certify_dryrun" / "report.json", dryrun_report(keys))
        out = report()
        check("dry run: spent of budget", "- Certifier dry run (`results/hard_ab/gate1/certify_dryrun/report.json`): "
                                          "$1.2345 spent of $3.00." in out)
        check("dry run: per model certified/total, requests, cost per request and tokens",
              "  - `openai:gpt-6-luna`: all 3/5, S6 kept 2/3, S6 dropped 1/2, hard 2/3, medium 1/2, S6 kept hard 1/2; "
              "7 requests (1 failed), cost $0.1234 ($0.0176 per request), 5,000 output tokens per answer on average, 0 "
              "at the output limit." in out and
              "  - `openai:gpt-6.1-terra`: all 4/5, S6 kept 3/3, S6 dropped 1/2, hard 3/3, medium 1/2, "
              "S6 kept hard 2/2; 7 requests (1 failed), cost $1.1111 ($0.1587 per request), 5,000 output tokens per "
              "answer on average, 0 at the output limit." in out, out[-900:])
        check("dry run: no mismatch line when the report's bugs are the list's", "not the bug list's" not in out)
        check("dry run: no ledger rows: nothing incomplete", "Incomplete" not in out and "never finished" not in out)
        u = lambda m, k, a: f"openai:{m}|gen_r3_opus/m{k:04d}|a{a}"                           # noqa: E731
        rows = [{"event": "sent", "unit": u("gpt-6-luna", i, 1), "req": f"{u('gpt-6-luna', i, 1)}#1", "worst": 0.03}
                for i in (1, 2, 3)]
        rows += [{"event": "done", "unit": u("gpt-6-luna", i, 1), "req": f"{u('gpt-6-luna', i, 1)}#1",
                  "status": "answered", "cost": 0.01} for i in (1, 2)]
        write(g1 / "certify_dryrun" / "ledger.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        write(g1 / "certify_dryrun" / "checks" / "checks.jsonl", json.dumps({"unit": u("gpt-6-luna", 1, 1),
                                                                          "ok": True}) + "\n")
        out = report()
        line = next((l for l in out.splitlines() if "`openai:gpt-6-luna`" in l), "")
        check("dry run: an answered witness with no check row: incomplete; a sent request with no done row: said",
              line.endswith("**Incomplete: 1 answered witness was never checked, so the certified counts are low.** "
                            "**1 request never finished (billed at the worst case).**")
              and "Incomplete" not in next((l for l in out.splitlines() if "`openai:gpt-6.1-terra`" in l), ""), line)
        write(g1 / "certify_dryrun" / "report.json", dryrun_report(keys[1:] + ["gen_r3_opus/m0099"]))
        out = report()
        check("dry run: report's bugs differ from the list: said", "1 only in report.json, 1 only in "
                                                                    "`certify_dryrun_bugs.json`" in out)

    with case("certifier dry run, stopped"):
        g1 = scratch()
        write(g1 / "certify_dryrun_bugs.json", dryrun_list())
        run_dir = g1 / "certify_dryrun"
        write(run_dir / "config.json", {"models": {"openai:gpt-6-luna": {"price_in": 0.4, "price_out": 2.0},
                                                   "openai:gpt-6.1-terra": {"price_in": 2.5, "price_out": 15.0}},
                                        "budget": "3"})
        out = report()
        check("dry run stopped: config.json alone: started, nothing spent, each model named, no log line",
              "- Certifier dry run (`results/hard_ab/gate1/certify_dryrun`): **started, not finished: no report.json** "
              "(dryrun.sh stopped, or is still running). $0.0000 spent of $3.00 (from the ledger; a request that never "
              "finished counts at its worst case)." in out
              and "  - `openai:gpt-6-luna`: 0 requests sent, 0 units answered, 0 checked (0 certified)." in out
              and "  - `openai:gpt-6.1-terra`: 0 requests sent, 0 units answered, 0 checked (0 certified)." in out
              and "Last log line" not in out and "dry run: not run" not in out, out[-1200:])
        u = lambda m, k: f"openai:{m}|gen_r3_opus/m{k:04d}|a1"                                 # noqa: E731
        rows = [{"event": "sent", "unit": u("gpt-6-luna", i), "req": f"{u('gpt-6-luna', i)}#1", "worst": 0.03}
                for i in (1, 2, 3)]
        rows += [{"event": "done", "unit": u("gpt-6-luna", i), "req": f"{u('gpt-6-luna', i)}#1", "status": "answered",
                  "cost": 0.01} for i in (1, 2)]
        rows += [{"event": "sent", "unit": u("gpt-6.1-terra", i), "req": f"{u('gpt-6.1-terra', i)}#1", "worst": 0.29}
                 for i in (1, 2)]
        rows += [{"event": "done", "unit": u("gpt-6.1-terra", 1), "req": f"{u('gpt-6.1-terra', 1)}#1",
                  "status": "error", "cost": 0.29},
                 {"event": "done", "unit": u("gpt-6.1-terra", 2), "req": f"{u('gpt-6.1-terra', 2)}#1",
                  "status": "answered", "cost": 0.1}]
        write(run_dir / "ledger.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        write(run_dir / "checks" / "checks.jsonl", json.dumps({"unit": u("gpt-6-luna", 1), "ok": True}) + "\n"
              + json.dumps({"unit": u("gpt-6.1-terra", 2), "ok": False}) + "\n")
        last = ("dryrun stopped: attempt 1 has requests still in flight after both asks (exit 3); run dryrun.sh again "
                "to collect them 2026-12-05 09:00:00 PST")
        write(g1 / "certify_dryrun.log", f"start\n{last}\n")
        out = report()
        check("dry run stopped: spent from the ledger (an unfinished request at its worst case), the log's last line",
              "(dryrun.sh stopped, or is still running). $0.4400 spent of $3.00 (from the ledger; a request that never "
              f"finished counts at its worst case). Last log line: \"{last}\"" in out, out[-1200:])
        check("dry run stopped: per model sent, answered, checked and certified; unchecked and unfinished flagged",
              "  - `openai:gpt-6-luna`: 3 requests sent, 2 units answered, 1 checked (1 certified); **1 answered "
              "witness was never checked**; **1 request never finished (counted at the worst case)**." in out
              and "  - `openai:gpt-6.1-terra`: 2 requests sent, 1 unit answered, 1 checked (0 certified)." in out,
              out[-1200:])
        (run_dir / "config.json").unlink()
        out = report()
        check("dry run stopped: a ledger with no config.json: models from the ledger, no budget",
              "$0.4400 spent (from the ledger;" in out and "  - `openai:gpt-6-luna`: 3 requests sent" in out
              and "  - `openai:gpt-6.1-terra`: 2 requests sent" in out, out[-1200:])

    with case("report order"):
        scratch()
        out = report()
        heads = [l.split(" ")[1] for l in out.splitlines() if l.startswith("- ")]
        check("report: (a) to (d), time limits, Verilator, then the dry run, nothing raised",
              heads[:3] == ["(a)", "(b)", "(c)"] and heads[-3:] == ["Kill-rate", "Verilator:", "Certifier"], f"{heads}")


# ---- dryrun_estimate.py ----

def test_dryrun_estimate():
    """settings() reads dryrun.sh and exits when dryrun.sh does not pass its settings on as the estimate assumes."""
    with case("dryrun_estimate.settings()"):
        import dryrun_estimate
        src = (dryrun_estimate.HERE / "dryrun.sh").read_text()

        def settings_of(text):
            d = Path(tempfile.mkdtemp(dir=TMP))
            (d / "dryrun.sh").write_text(text)
            old, dryrun_estimate.HERE = dryrun_estimate.HERE, d
            try:
                return dryrun_estimate.settings(), None
            except SystemExit as e:
                return None, str(e.code)
            finally:
                dryrun_estimate.HERE = old
        s, err = settings_of(src)
        check("estimate settings: the real dryrun.sh parses", s is not None and s["budget"] == "3"
              and len(s["models"]) == 2 and s["jobs"] == "4", err or s)
        mutants = {"a third model": src.replace("MODELS=(", "MODELS=(openai:x:1:1 ", 1),
                   "one attempt": src.replace("for attempt in 1 2; do", "for attempt in 1; do"),
                   "a literal budget in init": src.replace('--budget "$BUDGET" --max-output', "--budget 5 --max-output"),
                   "no --budget in ask": src.replace('--attempt "$1" --budget "$BUDGET" --yes', '--attempt "$1" --yes'),
                   "one ask per attempt": src.replace('    ask "$attempt" || second=$?', "    true || second=$?"),
                   "no check": src.replace("    check || {", "    true || {"),
                   "two --jobs": src.replace("--jobs 4", "--jobs 4 --jobs 4")}
        for name, text in mutants.items():
            s, err = settings_of(text)
            check(f"estimate settings: exits on a dryrun.sh with {name}", text != src and s is None and bool(err),
                  err)


# ---- make_dryrun_bugs.py ----

def audit_dir(d, cands, summary):
    """An audit.py out dir: state.json, records/ for done candidates, and summary.json unless summary is None."""
    state = {}
    for i, (status, rec) in cands.items():
        done = status == "done"
        state[str(i)] = {"attempts": int(done), "status": status, "outcome": None if not done else
                         {"verdict": rec["verdict"], "kept": rec["verdict"] == "keep", "problems": [], "witness": None,
                          "call": "001_x"}}
        if done:
            write(d / "records" / f"m{i:04d}.json", rec)
    write(d / "state.json", {"candidates": state, "calls": [], "limit_waits": 0})
    if summary is not None:
        write(d / "summary.json", summary)


def dryrun_inputs(g1, hard=None, hard_summary="complete", medium=None, medium_summary="only"):
    """check (d)'s hard audit (1 kept, 2 equivalent) and the medium --only audit (11 and 12 kept), as asked."""
    sums = {"complete": summary_new(), "incomplete": summary_new(complete=False), "old": summary_old(),
            "only": {**summary_old(), "settings": {"only": "11,12", "max_tries": 3}}, None: None}
    audit_dir(g1 / "check_d" / "audit", hard or {1: ("done", KEEP), 2: ("done", EQUIV)}, sums[hard_summary])
    audit_dir(g1 / "dryrun_descriptions" / "medium", medium or {11: ("done", KEEP), 12: ("done", KEEP)},
              sums[medium_summary])
    return write(g1 / "certify_dryrun_bugs.json", SENTINEL)


def refused(name, out, status, lst, *want):
    check(f"make_dryrun_bugs {name}: exits nonzero", status != 0, f"exit {status}")
    check(f"make_dryrun_bugs {name}: writes nothing", lst.read_text() == SENTINEL)
    for w in want:
        check(f"make_dryrun_bugs {name}: says {w!r}", w in out, "" if w in out else out)


def test_make_dryrun_bugs():
    with case("make_dryrun_bugs: finished audits"):
        g1 = scratch()
        lst = dryrun_inputs(g1)
        out, status = run(make_dryrun_bugs)
        got = json.loads(lst.read_text()) if lst.read_text() != SENTINEL else []
        check("make_dryrun_bugs finished audits: exit 0, list written", status == 0 and got, f"exit {status}")
        check("make_dryrun_bugs finished audits: kept bugs in order (S6 kept first, hard first)",
              [(b["idx"], b["s6_kept_op"]) for b in got] == [(1, True), (11, True), (12, False)],
              f"{[(b['idx'], b['s6_kept_op']) for b in got]}")
        check("make_dryrun_bugs finished audits: m0002 reported as audited, not kept",
              "audited, not kept m0002 (hard, reset_missing): auditor verdict equivalent" in out
              and "not audited yet" not in out, out)

    with case("make_dryrun_bugs: no summary.json"):
        g1 = scratch()
        lst = dryrun_inputs(g1, hard_summary=None)
        out, status = run(make_dryrun_bugs)
        refused("no summary.json", out, status, lst, "check_d/audit: no summary.json")

    with case("make_dryrun_bugs: selection not complete"):
        g1 = scratch()
        lst = dryrun_inputs(g1, hard_summary="incomplete")
        out, status = run(make_dryrun_bugs)
        refused("selection not complete", out, status, lst, "the selection is not complete")

    with case("make_dryrun_bugs: old summary format"):
        g1 = scratch()
        lst = dryrun_inputs(g1, hard_summary="old")
        out, status = run(make_dryrun_bugs)
        refused("old summary format", out, status, lst, "old format")

    with case("make_dryrun_bugs: a needed bug still pending"):
        g1 = scratch()
        lst = dryrun_inputs(g1, hard={1: ("done", KEEP), 2: ("pending", None)})
        out, status = run(make_dryrun_bugs)
        refused("a needed bug still pending", out, status, lst,
                "not audited yet m0002 (hard, reset_missing): status pending")
        check("make_dryrun_bugs a needed bug still pending: not called 'audited, not kept'",
              "audited, not kept m0002" not in out)

    with case("make_dryrun_bugs: --only run with a candidate not done"):
        g1 = scratch()
        lst = dryrun_inputs(g1, medium={11: ("done", KEEP), 12: ("received", None)})
        out, status = run(make_dryrun_bugs)
        refused("--only run not done", out, status, lst, "listed candidates not done: [12]",
                "not audited yet m0012 (medium, blocking_assign): status received")


# ---- freeze.py ----

FREEZE_PATHS = ["clean.txt", "mod.txt", "sp ace.txt", "café.txt", "added.txt", "new.txt", "dir", "ign", "x.log"]
FREEZE_WANT = {"clean.txt": "clean", "mod.txt": "modified (M)", "sp ace.txt": "modified (M)",
               "café.txt": "modified (M)", "added.txt": "modified (A)", "new.txt": "untracked",
               "dir/new2.txt": "untracked", "ign/data.txt": "ignored (not in git)", "x.log": "ignored (not in git)"}
ROW = re.compile(r"^\| `(.+)` \| `[0-9a-f]{64}` \| \d+ \| (.+) \|$", re.M)


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                    "-c", "init.defaultBranch=main", *args], cwd=cwd, check=True, capture_output=True)


def scratch_git():
    """A scratch git repository: clean, modified, staged, untracked and ignored files."""
    r = Path(tempfile.mkdtemp(dir=TMP)).resolve() / "repo"
    r.mkdir()
    git(r, "init", "-q")
    first = {".gitignore": "ign/\n*.log\n", "clean.txt": "a\n", "mod.txt": "b\n", "sp ace.txt": "c\n",
             "café.txt": "d\n"}
    for n, t in first.items():
        write(r / n, t)
    git(r, "add", "--", *first)
    git(r, "commit", "-q", "-m", "scratch")
    for n, t in {"mod.txt": "b2\n", "sp ace.txt": "c2\n", "café.txt": "d2\n", "added.txt": "e\n", "new.txt": "f\n",
                 "dir/new2.txt": "g\n", "ign/data.txt": "h\n", "x.log": "i\n"}.items():
        write(r / n, t)
    git(r, "add", "--", "added.txt")
    return r


def test_freeze():
    with case("freeze labels"):
        r = scratch_git()
        frozen = r / "FROZEN.md"
        freeze.REPO, freeze.FROZEN = r, frozen
        out, status = run(freeze, "Scratch freeze", "--note", "a note", *FREEZE_PATHS)
        got = dict(ROW.findall(frozen.read_text()))
        for path, want in FREEZE_WANT.items():
            check(f"freeze: {path} is {want!r}", got.get(path) == want, f"got {got.get(path)!r}")
        check("freeze: one row per file, nothing else", set(got) == set(FREEZE_WANT), f"{sorted(got)}")
        first = frozen.read_text()
        out, status = run(freeze, "Second section", "clean.txt")
        text = frozen.read_text()
        check("freeze: a second freeze appends, header once", text.startswith(first) and "\n## Second section\n" in text
              and text.count("# hard_ab: frozen inputs") == 1 and status == 0)

    with case("freeze --print"):
        before = frozen.read_text()
        out, status = run(freeze, "Printed only", "--print", *FREEZE_PATHS)
        check("freeze --print: prints the section with the same labels",
              status == 0 and "## Printed only" in out and dict(ROW.findall(out)) == FREEZE_WANT,
              f"exit {status}, {len(ROW.findall(out))} rows")
        check("freeze --print: FROZEN.md unchanged", frozen.read_text() == before)
        freeze.FROZEN = r / "NEW_FROZEN.md"
        out, status = run(freeze, "Printed only", "--print", "clean.txt")
        check("freeze --print: no FROZEN.md is created", not freeze.FROZEN.exists())


def main():
    for k in [k for k in os.environ if k.startswith("GIT_")]:
        del os.environ[k]                    # git acts on the scratch repository only, with no user or system config
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=str(TMP))
    print(f"code under test: {CODE}")
    before = real_files()
    try:
        test_gate1_report()
        test_dryrun_estimate()
        test_make_dryrun_bugs()
        test_freeze()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    after = real_files()
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    check("the real FROZEN.md and results/hard_ab files are unchanged", before == after and before,
          f"{len(before)} files hashed; changed: {changed}")
    print("\nALL OK" if not FAILS else f"\nFAILED: {FAILS}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
