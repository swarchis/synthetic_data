#!/usr/bin/env python3
"""Acceptance checks for the 2026-11-14 runner changes (no Docker, no model calls, no money):
winner rule, per-round prompt files, the run-scoped Terra ledger, and the ts3 solver prompt.

    python3 experiments/gen_designs/test_selection.py
"""

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import runner  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        FAILS.append(name)


# 1. Winner rule on the 2026-11-10 round 1 numbers (final scores standing in for probes).
#    gen_r1_opus: Terra 84.1 > 65, so no Claude probe. gen_r1_fable: Terra 22.2 <= 65, so the Opus probe (99.7) counts.
r1 = {"gen_r1_opus": {"terra": 0.841, "terra_partial": 0.841, "claude": None, "unresolved": False},
      "gen_r1_fable": {"terra": 0.222, "terra_partial": 0.653, "claude": 0.997, "unresolved": False}}
res = runner.choose_winner(r1)
check("round 1: winner gen_r1_opus, tier medium", res["winner"] == "gen_r1_opus" and res["tier"] == "medium", str(res))
check("round 1: hardness scores 84.1 and 99.7",
      abs(res["scores"]["gen_r1_opus"] - 0.841) < 1e-9 and abs(res["scores"]["gen_r1_fable"] - 0.997) < 1e-9)
old = min(r1, key=lambda s: r1[s]["terra"])
check("round 1: the old Terra-only rule would have picked gen_r1_fable", old == "gen_r1_fable")
tie = runner.choose_winner({"a": {"terra": 0.40, "terra_partial": 0.90, "claude": None},
                            "b": {"terra": 0.43, "terra_partial": 0.70, "claude": None}})
check("tie within 5 points: lower Terra partial wins, tier hard", tie["winner"] == "b" and tie["tier"] == "hard", str(tie))
unres = runner.choose_winner({"a": {"terra": 0.10, "terra_partial": 0.5, "claude": 0.2, "unresolved": True},
                              "b": {"terra": 0.60, "terra_partial": 0.5, "claude": 0.7, "unresolved": False}})
check("unresolved golden failures cannot beat a clean candidate", unres["winner"] == "b" and not unres["audit"], str(unres))
both = runner.choose_winner({"a": {"terra": 0.10, "terra_partial": 0.5, "claude": 0.2, "unresolved": True},
                             "b": {"terra": 0.60, "terra_partial": 0.5, "claude": 0.7, "unresolved": True}})
check("both unresolved: normal rule, product flagged for audit", both["winner"] == "a" and both["audit"], str(both))
check("bootstrap interval brackets the mean", (lambda ci: ci[0] <= 0.5 <= ci[1])(runner.interval([0, 1] * 4)))

# 2. load_prompts: accepts the per-round files, rejects a file missing a placeholder or a retry section.
for r in runner.ROUNDS:
    try:
        main, retries = runner.load_prompts(runner.prompt_path(r))
        check(f"round {r['round']}: {runner.prompt_path(r).name} accepted", True)
    except Exception as e:
        check(f"round {r['round']}: {runner.prompt_path(r).name} accepted", False, str(e))
good = runner.prompt_path(runner.ROUND_BY[4]).read_text()
bad_cases = {"no {BRIEF}": good.replace("{BRIEF}", "BRIEF"),
             "no SPEC DISPUTES section": good.replace("--- RETRY: SPEC DISPUTES ---", "--- RETRY: OTHER ---"),
             "no {CHECK_OUTPUT}": good.replace("{CHECK_OUTPUT}", "output"),
             "no retry marker": good.replace("=== RETRY PROMPTS ===", "")}
with tempfile.TemporaryDirectory() as td:
    for name, text in bad_cases.items():
        p = Path(td) / "bad.md"
        p.write_text(text)
        try:
            runner.load_prompts(p)
            check(f"rejects a prompt with {name}", False, "accepted")
        except ValueError as e:
            check(f"rejects a prompt with {name}", True, str(e)[:90])

# 3. Ledger: counts only this run's folder, and refuses an ask that would cross the cap.
with tempfile.TemporaryDirectory() as td:
    runner.MODE = runner.Mode("run")
    runner.MODE.results = Path(td)
    runner.STATE.clear()
    led = runner.Ledger(8.0)
    check("empty run folder: $8.00 available", abs(led.available() - 8.0) < 1e-9, f"{led.available():.2f}")
    run = Path(td) / "probe" / "x" / "testgen_openai-gpt-6.1-terra_1"
    run.mkdir(parents=True)
    (run / "config.json").write_text(json.dumps({"model": runner.TERRA}))
    (run / "answers.jsonl").write_text("".join(json.dumps({"status": "answered", "cost": 1.0}) + "\n" for _ in range(7)))
    check("spent counts this run's answers ($7)", abs(led.spent() - 7.0) < 1e-9, f"{led.spent():.2f}")
    worst = 0.7
    check("refuses an ask whose worst case would cross the cap", led.reserve(8 * worst, worst * 1.02 + 0.5) == 0.0)
    g = led.reserve(8 * worst, worst)
    check("grants at most what is left ($1.00), never more", abs(g - 1.0) < 1e-9, f"granted {g:.2f}")
    check("after that grant nothing is left", led.reserve(worst, worst) == 0.0 and abs(led.available()) < 1e-9)

# 4. ts3 prompt: ts2 unchanged, ts3 adds the timing paragraph once; the runner asks with ts3.
import run_testgen  # noqa: E402
t = sorted((runner.REPO / "tasks_gen" / "gen_r1_opus").glob("t_*"))[0]
_, p2 = run_testgen.build_prompt(("gen_r1_opus#0", t), {"mode": "suite", "prompt_version": "ts2"})
_, p0 = run_testgen.build_prompt(("gen_r1_opus#0", t), {"mode": "suite"})
_, p3 = run_testgen.build_prompt(("gen_r1_opus#0", t), {"mode": "suite", "prompt_version": "ts3"})
check("ts2 prompt identical to a config without prompt_version", p2 == p0)
check("ts3 = ts2 + the timing paragraph", p3.replace(run_testgen.TIMING_TS3 + "\n\n", "", 1) == p2)
check("runner asks with ts3", runner.host_config("x", 1)["prompt_version"] == "ts3" == runner.SUITE_PROMPT)

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
