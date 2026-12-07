#!/usr/bin/env python3
"""Offline test of report.py on synthetic rows (PREREG: the report script is run on synthetic rows before the first
solver call). Builds results trees in a temp folder for the 16 real seeds and arms, runs report.py on them, and checks
numbers worked out by hand. Scenario A is the base tree; B to G change it to pin the review's fixes: short tiers and
the paired bug-set effect, listings and booked Terra charges (B), incomplete step 7 inputs (C), an audit missing a
check and a second review's defect missing from the causes (D), the stop rule's OR without causes.json (E), a
design whose suites from a family all have no answer counting 0 in P(golden-clean), strict and partial (F), and two
designs whose audits reuse a cause id, each check taking its own design's cause (G).

    python3 experiments/hard_ab/test_report.py
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report as R                                   # noqa: E402

ORDER = json.loads((HERE / "step5_order.json").read_text())["order"]
CUR = [(f"t_c{i:02d}", t) for i, t in enumerate(["easy"] * 13 + ["medium"] * 13 + ["hard"] * 13 + [None])]
TIE = [(f"t_t{i:02d}", t) for i, t in enumerate(["easy"] * 13 + ["medium"] * 13 + ["hard"] * 14)]


def kills(arm, ids):
    """Arm A suites kill every easy and medium bug and the first 7 hard ones of each set; arm B only easy ones."""
    out = []
    hard_seen = 0
    for t, tier in ids:
        if tier == "easy" or (arm == "A" and tier == "medium"):
            out.append(t)
        elif arm == "A" and tier == "hard":
            hard_seen += 1
            if hard_seen <= 7:
                out.append(t)
    return out


def write_rows(p, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))


def build(root, tie=None, kill_override=None, status=None, no_final=(), causes=True, drop_checks=0,
          defect_rule=None, charges=None, unanswered=(), shared_ids=False, cause_class=None):
    """tie: {seed: tiered set} overrides; kill_override(arm, seed, set, ids) -> killed ids or None (default kills());
    status: {(seed, fam, k): "error" | "mismatch" | "fails_golden"}; no_final: (seed, fam) without final.json or
    grades; causes: False for no causes.json; drop_checks: leave out the last n auto checks; defect_rule: (seed, fam)
    whose auto rule's second review says "defect" (its cause stays model_error unless cause_class says otherwise);
    charges: {seed: cost} booked; unanswered: (seed, fam) whose final.json lists every suite with no answer (so no
    grade rows); shared_ids: name the auto causes and rules by family alone (c_<fam>, r_<fam>), so designs reuse
    them; cause_class: {(seed, fam): class} of the auto causes (default model_error)."""
    status = status or {}
    auto = []                                    # (seed, fam, uid, tests) of the fails_golden rows written here
    for o in ORDER:
        seed, arm = o["seed"], o["arm"]
        sets = {"current": CUR, "tiered": (tie or {}).get(seed, TIE)}
        d6 = root / "step6" / seed
        d6.mkdir(parents=True)
        (d6 / "frozen_bugs.json").write_text(json.dumps({
            "seed": seed, "current": [{"task_id": t, "tier": tier} for t, tier in sets["current"]],
            "tiered": [{"task_id": t, "tier": tier} for t, tier in sets["tiered"]]}))
        for fam, n in R.SAMPLES.items():
            if (seed, fam) in no_final:
                continue
            d7 = root / "step7" / seed / fam
            run = d7 / "run"
            answers, suites, mism = [], {}, []
            rows = {"current": [], "tiered": []}
            for k in range(n):
                uid = f"{seed}#{k}"
                no_answer = (seed == "gen_r8_opus" and fam == "terra" and k == 7) or (seed, fam) in unanswered
                fails = seed == "gen_r8_opus" and fam == "opus" and k == 3
                st = status.get((seed, fam, k))
                suites[uid] = {"answered": not no_answer}
                answers.append({"task_id": uid, "status": "error" if no_answer else "answered",
                                "cut_off": fam == "fable" and k == 0})
                if no_answer:
                    continue
                for w, ids in sets.items():
                    fg = fails or st == "fails_golden" or (st == "mismatch" and w == "tiered")
                    if st == "error":
                        rows[w].append({"task_id": uid, "status": "error", "score": 0.0, "partial_score": 0.0,
                                        "reason": "grader crashed: RuntimeError: x"})
                    elif fg:
                        tests = ["test_x", "test_y"] if fails else ["test_f"]
                        rows[w].append({"task_id": uid, "status": "fails_golden", "score": 0.0, "partial_score": 0.5,
                                        "tests": 5, "golden_failed": tests})
                        if not fails and (seed, fam, uid, tests) not in auto:
                            auto.append((seed, fam, uid, tests))
                    else:
                        kl = (kill_override and kill_override(arm, seed, w, ids))
                        kl = kills(arm, ids) if kl is None else kl
                        rows[w].append({"task_id": uid, "status": "graded", "score": len(kl) / len(ids),
                                        "partial_score": len(kl) / len(ids), "tests": 5, "golden_failed": [],
                                        "killed": kl, "missed": [t for t, _ in ids if t not in kl]})
                if st == "mismatch":
                    mism.append({"task_id": uid, "current": {"status": "graded"}, "tiered": {"status": "fails_golden"}})
            write_rows(run / "answers.jsonl", answers)
            (d7 / "final.json").write_text(json.dumps({"seed": seed, "solver": fam, "run": str(run),
                                                        "suites": suites}))
            for w in ("current", "tiered"):
                write_rows(d7 / f"grade_{w}" / "results.jsonl", rows[w])
            (d7 / "golden_check.json").write_text(json.dumps({"mismatches": mism}))
    for seed, cost in (charges or {}).items():
        write_rows(root / "step7" / seed / "terra" / "charges.jsonl", [{"ask": 0, "cost": cost}])
    if not causes:
        return
    checks = [{"seed": "gen_r8_opus", "solver": "opus", "task_id": "gen_r8_opus#3", "test": t, "cause": "c1",
               "rule": "r1"} for t in ("test_x", "test_y")]
    def cid(s, f):
        return f"c_{f}" if shared_ids else f"c_{s}_{f}"

    def rid(s, f):
        return f"r_{f}" if shared_ids else f"r_{s}_{f}"
    auto_checks = [{"seed": s, "solver": f, "task_id": u, "test": t, "cause": cid(s, f), "rule": rid(s, f)}
                   for s, f, u, tests in auto for t in tests]
    checks += auto_checks[:len(auto_checks) - drop_checks]
    pairs = sorted({(s, f) for s, f, _, _ in auto})
    ga = root / "step7" / "golden_audit"
    ga.mkdir(parents=True)
    ga.joinpath("causes.json").write_text(json.dumps({
        "complete": True,
        "checks": checks,
        "causes": [{"id": "c1", "seed": "gen_r8_opus", "class": "model_error", "summary": "x"}]
        + [{"id": cid(s, f), "seed": s, "class": (cause_class or {}).get((s, f), "model_error"), "summary": "x"}
           for s, f in pairs],
        "rules": [{"id": "r1", "seed": "gen_r8_opus", "family": "opus", "summary": "x", "second_review": None}]
        + [{"id": rid(s, f), "seed": s, "family": f, "summary": "x",
            "second_review": "defect" if (s, f) == defect_rule else "consistent"} for s, f in pairs]}))


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    return cond


def run(**opts):
    """Build a tree with these options, run report.py on it; (results JSON, RESULTS.md text)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        build(root, **opts)
        out = root / "RESULTS.md"
        p = subprocess.run([sys.executable, str(HERE / "report.py"), "--root", str(root), "--out", str(out)],
                           capture_output=True, text=True)
        if p.returncode != 0:
            print(p.stderr[-3000:])
            sys.exit("report.py failed")
        return json.loads(out.with_suffix(".json").read_text()), out.read_text()


A_SEEDS = [o["seed"] for o in ORDER if o["arm"] == "A"]
B_SEEDS = [o["seed"] for o in ORDER if o["arm"] == "B"]
SHORT = [(t, tier) for t, tier in TIE if tier == "easy"] + [(t, tier) for t, tier in TIE if tier == "medium"][:2]


def scenario_b():
    """Short tiers (3 of 8 arm A designs and 6 of 8 arm B designs have no tiered hard bug), arm A's opus suites
    catching every current hard bug on the short designs (so pairing matters), a grader error, a golden-check
    mismatch and a booked Terra charge."""
    short = A_SEEDS[:3] + B_SEEDS[:6]

    def kill_override(arm, seed, w, ids):
        if arm == "A" and seed in short and w == "current":
            return [t for t, tier in ids if tier in ("easy", "medium", "hard")]
        return None
    res, text = run(tie={s: SHORT for s in short}, kill_override=kill_override,
                    status={(B_SEEDS[7], "terra", 0): "error", (B_SEEDS[7], "terra", 1): "mismatch"},
                    charges={A_SEEDS[0]: 0.4})
    t, eff, crit = res["arm_table"], res["effects"], res["criteria"]
    ok = True
    ok &= check(t["opus|A|tiered|hard"][1] == 5 and t["opus|B|tiered|hard"][1] == 2,
                "B: lenient hard tiered uses only designs with tiered hard bugs (A 5, B 2)")
    pe = eff["prompt|opus|tiered|hard"]
    ok &= check(pe[1] is not None and abs(pe[0] + 0.5) < 1e-12 and abs(pe[1][0] + 0.5) < 1e-12,
                "B: prompt effect opus hard tiered = -50 points with an interval (resamples draw designs with the tier)")
    be = eff["bugset|opus|A|hard"]
    ok &= check(be[1] is not None and abs(be[0] - (0.5 - 7 / 13)) < 1e-12,
                "B: bug-set effect opus A hard is paired: only designs with hard bugs in both sets (0.5 - 7/13)")
    ok &= check(t["opus|A|current|hard"][1] == 8 and abs(t["opus|A|current|hard"][0] - (5 * 7 / 13 + 3) / 8) < 1e-12,
                "B: lenient hard current still uses all 8 arm A designs")
    ok &= check(crit["harder"]["pass"] is True and not crit["incomplete"], "B: complete inputs, Harder decided")
    ok &= check(f"{B_SEEDS[7]} terra {B_SEEDS[7]}#0 (current)" in text and f"{B_SEEDS[7]} terra {B_SEEDS[7]}#0 (tiered)"
                in text, "B: the grader-error suite is listed")
    ok &= check(f"{B_SEEDS[7]} terra {B_SEEDS[7]}#1 (current graded, tiered fails_golden)" in text,
                "B: the golden-check mismatch is listed")
    ok &= check("current-set bugs with no measured tier (left out of every tier): t_c39" in text,
                "B: untiered current bugs are listed")
    ok &= check(abs(res["spend"]["step 7 Terra, booked as possibly billed (asks that ended early)"] - 0.4) < 1e-12,
                "B: booked Terra charges are in the spend")
    return ok


def scenario_c():
    """Opus's final.json is missing on one arm B design: nothing is decided."""
    res, text = run(no_final={(B_SEEDS[2], "opus")})
    crit = res["criteria"]
    ok = True
    ok &= check(any("no final.json" in x for x in crit["incomplete"]), "C: the missing final.json makes it incomplete")
    ok &= check(crit["harder"]["pass"] is None and all(v["pass"] is None for v in crit["harder"]["families"].values())
                and crit["not_one_family"]["pass"] is None and crit["fair"]["pass"] is None
                and crit["stop_rule"]["triggered"] is None, "C: no criterion and no stop rule is decided")
    ok &= check(crit["harder"]["families"]["terra"]["change_points"] is not None,
                "C: the numbers are still shown (provisional)")
    ok &= check("INCOMPLETE: no criterion and no stop rule is decided" in text, "C: RESULTS.md says so at the top")
    return ok


def scenario_d():
    """Every fable suite on every arm B design fails golden; the audit leaves out one failing check, and one rule's
    second review found a defect that its cause does not carry."""
    fails = {(s, "fable", k): "fails_golden" for s in B_SEEDS for k in range(4)}
    res, text = run(status=fails, drop_checks=1, defect_rule=(B_SEEDS[0], "fable"))
    crit = res["criteria"]
    ok = True
    ok &= check(crit["fair"]["pass"] is None and crit["fair"]["audit_complete"] is False,
                "D: an audit missing a failing check leaves Fair undecided")
    ok &= check("Failing checks missing from the audit (1)" in text, "D: the missing check is reported")
    ok &= check(f"('{B_SEEDS[0]}', 'fable', 'r_{B_SEEDS[0]}_fable', 'model_error')" in text,
                "D: a second review's defect whose cause is model_error is reported")
    sr = crit["stop_rule"]
    ok &= check(sr["rate_trigger"] is None and sr["step7"] == {"A": None, "B": None},
                "D: the rate part needs a complete audit")
    ok &= check(sr["zero_golden_clean"]["fable"] is True and sr["zero_trigger"] is True and sr["triggered"] is True,
                "D: fable has no golden-clean suite on any arm B design: the stop rule triggers (OR)")
    return ok


def scenario_e():
    """No causes.json, and fable never golden-clean in arm B: the stop rule still triggers."""
    fails = {(s, "fable", k): "fails_golden" for s in B_SEEDS for k in range(4)}
    res, _ = run(status=fails, causes=False)
    crit = res["criteria"]
    ok = True
    ok &= check(crit["fair"]["pass"] is None and "no golden-failure audit" in crit["fair"]["why"],
                "E: no causes.json: Fair not decided")
    ok &= check(crit["stop_rule"]["triggered"] is True and crit["stop_rule"]["rate_trigger"] is None,
                "E: the P(golden-clean) part triggers the stop rule without the audit")
    return ok


def scenario_f():
    """Fable's final.json on one arm B design lists its 4 suites, none answered (so no grade rows). PREREG: a suite
    with no answer is not golden-clean, scores 0 and "stays in every denominator", so the design counts 0 in fable's
    P(golden-clean), strict and partial (arm values, designs used, effects and their bootstrap pools); lenient still
    leaves it out (no golden-clean suite). Arm B's suites kill easy and medium bugs on the tiered set (26 of 40), easy
    only on the current set (13 of 40), so the bug-set effect is not 0 and the design's 0 shows in it.

    By hand, fable arm B (7 designs with every suite golden-clean, plus the unanswered one):
      P(golden-clean) 7/8 = 0.875 in both sets; strict and partial tiered 7 * 26/40 / 8 = 0.56875, current
      7 * 13/40 / 8 = 0.284375; 8 designs used. Lenient tiered 26/40 over 7 designs.
    Fable arm A (untouched): P(golden-clean) 1, strict and partial 33/40 in both sets, 8 designs.
      Prompt effect: P(golden-clean) -0.125 in both sets; strict and partial tiered 0.56875 - 0.825 = -0.25625,
      current 0.284375 - 0.825 = -0.540625. Bug-set effect: arm B strict and partial 0.56875 - 0.284375 = 0.284375
      (= 7/8 * 13/40), P(golden-clean) 0; arm A 0. Interaction 0.284375 - 0 = 0.284375.
    Intervals: every arm A resample is the same; an arm B resample that draws the unanswered design k times out of 8
      has P(golden-clean) (8 - k)/8, k ~ Binomial(8, 1/8): P(k >= 4) ~ 1.1% (about 113 of 10,000) and P(k >= 3) ~ 6.7%
      (about 674), so sorted value 250 has k = 3, and value 9749 has k = 0 (P(k = 0) ~ 34%). Prompt effect
      P(golden-clean) tiered: [-3/8, 0]. Bug-set effect arm B strict, (8 - k)/8 * 13/40: [5/8 * 13/40, 13/40]
      = [0.203125, 0.325]. Without the design both intervals would be single points (0 and 0.325)."""
    seed = B_SEEDS[0]

    def kill_override(arm, s, w, ids):
        if arm == "B" and w == "tiered":
            return [t for t, tier in ids if tier in ("easy", "medium")]
        return None
    opts = {"kill_override": kill_override, "unanswered": {(seed, "fable")}}
    res, _ = run(**opts)
    t, eff, crit = res["arm_table"], res["effects"], res["criteria"]
    ok = True

    def near(x, y):
        return x is not None and abs(x - y) < 1e-12

    def near_ci(ci, lo, hi):
        return ci is not None and near(ci[0], lo) and near(ci[1], hi)
    ok &= check(not crit["incomplete"], "F: suites with no answer are not missing inputs (nothing incomplete)")
    exp = {("tiered", "pgc"): 0.875, ("current", "pgc"): 0.875, ("tiered", "strict"): 0.56875,
           ("current", "strict"): 0.284375, ("tiered", "partial"): 0.56875, ("current", "partial"): 0.284375}
    for (w, m), v in exp.items():
        val, n = t[f"fable|B|{w}|{m}"]
        ok &= check(near(val, v) and n == 8, f"F: fable B {w} {m} = {v} over 8 designs (unanswered design as 0)")
        val, n = t[f"fable|A|{w}|{m}"]
        ok &= check(near(val, 1.0 if m == "pgc" else 33 / 40) and n == 8, f"F: fable A {w} {m} unchanged, 8 designs")
    val, n = t["fable|B|tiered|lenient"]
    ok &= check(near(val, 26 / 40) and n == 7, "F: fable B lenient tiered still leaves the design out (26/40, 7)")
    for w, m, v in (("tiered", "pgc", -0.125), ("current", "pgc", -0.125), ("tiered", "strict", -0.25625),
                    ("current", "strict", -0.540625), ("tiered", "partial", -0.25625),
                    ("current", "partial", -0.540625)):
        ok &= check(near(eff[f"prompt|fable|{w}|{m}"][0], v), f"F: prompt effect fable {w} {m} = {v}")
    for m, v in (("pgc", 0.0), ("strict", 0.284375), ("partial", 0.284375)):
        ok &= check(near(eff[f"bugset|fable|B|{m}"][0], v), f"F: bug-set effect fable B {m} = {v}")
        ok &= check(near(eff[f"interaction|fable|None|{m}"][0], v), f"F: interaction fable {m} = {v}")
    ok &= check(near_ci(eff["prompt|fable|tiered|pgc"][1], -0.375, 0.0),
                "F: prompt effect fable P(golden-clean) tiered interval [-3/8, 0] (resamples draw the design)")
    ok &= check(near_ci(eff["bugset|fable|B|strict"][1], 5 / 8 * 13 / 40, 13 / 40),
                "F: bug-set effect fable B strict interval [5/8 * 13/40, 13/40] (paired pool has the design)")
    # the pools themselves: the design is in, with 4 zero suites, for one set and for the paired sets
    with tempfile.TemporaryDirectory() as tmp:
        build(Path(tmp), **opts)
        data = R.Data(Path(tmp))
        for m in ("pgc", "strict", "partial"):
            for sets in (("current",), ("tiered",), R.SETS):
                p = R.pool(data, "fable", "B", m, sets)
                d = [x for x in p if x["seed"] == seed]
                ok &= check(len(p) == 8 and len(d) == 1 and d[0]["suites"] == [{w: 0.0 for w in sets}] * 4,
                            f"F: {m} pool {'+'.join(sets)} has the unanswered design with 4 zero suites")
        p = R.pool(data, "fable", "B", "lenient", R.SETS)
        ok &= check(len(p) == 7 and seed not in [x["seed"] for x in p], "F: lenient pool leaves the design out")
    return ok


def scenario_g():
    """Two designs' audits reuse a cause id. Causes are counted "one per distinct root cause per design" (PREREG) and
    each carries its seed, so an id need only be unique within its design. Every fable suite on gen_r8_opus (arm A)
    and on gen_r9_opus (arm B) fails golden (test_f, one check per suite); both audits name their cause c_fable and
    their rule r_fable. gen_r8_opus's cause is a spec defect and its rule's second review found the defect;
    gen_r9_opus's cause is a model error and its rule's review says consistent. Each check must take its own design's
    cause. The causes list has gen_r8_opus's c_fable before gen_r9_opus's, so a lookup by id alone gives gen_r8_opus's
    checks the model error (a second review's defect without a spec-defect cause: audit not complete) and counts its
    4 checks as model errors.

    By hand: arm A, model_error 1 cause (c1) / 1 suite / 2 checks, spec_defect 1 / 4 / 4; arm B, model_error 1 / 4 / 4.
    Audit complete. Fair: part 1 (arm B confirmed defects 0) and part 3 pass, part 2 fails as in A (r1 has no second
    review), so Fair is decided: fail. Stop rule: step 7 adds A 1, B 0; rate A (7 + 1)/8 = 1.0, B 6/8 = 0.75."""
    a0, b0 = "gen_r8_opus", "gen_r9_opus"
    fails = {(s, "fable", k): "fails_golden" for s in (a0, b0) for k in range(4)}
    opts = {"status": fails, "shared_ids": True, "defect_rule": (a0, "fable"),
            "cause_class": {(a0, "fable"): "spec_defect"}}
    ok = True
    with tempfile.TemporaryDirectory() as tmp:          # the tree really reuses the id, with the order above
        build(Path(tmp), **opts)
        cs = json.loads((Path(tmp) / "step7" / "golden_audit" / "causes.json").read_text())["causes"]
        ok &= check([(c["seed"], c["class"]) for c in cs if c["id"] == "c_fable"]
                    == [(a0, "spec_defect"), (b0, "model_error")], "G: both designs name their cause c_fable")
    res, text = run(**opts)
    fr, sr = res["criteria"]["fair"], res["criteria"]["stop_rule"]
    ok &= check("| A | 1 / 1 / 2 | 1 / 4 / 4 | 0 / 0 / 0 |" in text,
                "G: arm A causes / suites / checks: model_error 1 / 1 / 2, spec_defect 1 / 4 / 4")
    ok &= check("| B | 1 / 4 / 4 | 0 / 0 / 0 | 0 / 0 / 0 |" in text, "G: arm B: model_error 1 / 4 / 4")
    ok &= check("Audit complete: True." in text and "Rules whose second review found a defect" not in text,
                "G: the audit is complete and consistent")
    ok &= check(fr["audit_complete"] is True and fr["part1_arm_b_confirmed_defects"] == 0 and fr["part1"] is True
                and fr["part2"] is False and fr["part3"] is True and fr["pass"] is False,
                "G: Fair decided: part 1 pass, part 2 fails (r1), part 3 pass")
    ok &= check(sr["step7"] == {"A": 1, "B": 0} and sr["rate"] == {"A": 1.0, "B": 0.75}
                and sr["rate_trigger"] is False and sr["triggered"] is False,
                "G: stop rule step 7 A 1, B 0; rate A 1.0, B 0.75; not triggered")
    return ok


def main():
    res, text = run()
    t, eff, crit = res["arm_table"], res["effects"], res["criteria"]
    ok = True
    # P(golden-clean): terra arm A: gen_r8_opus 7 of 8 (one no answer), the other 7 designs 1.0
    ok &= check(abs(t["terra|A|tiered|pgc"][0] - (0.875 + 7) / 8) < 1e-12, "terra A P(golden-clean) = 0.984375")
    # opus arm A: gen_r8_opus 3 of 4 golden-clean
    ok &= check(abs(t["opus|A|tiered|pgc"][0] - (0.75 + 7) / 8) < 1e-12, "opus A P(golden-clean) = 0.96875")
    # lenient tiered: arm A kills 13 + 13 + 7 of 40, arm B 13 of 40
    ok &= check(abs(t["terra|A|tiered|lenient"][0] - 33 / 40) < 1e-12, "terra A lenient tiered = 0.825")
    ok &= check(abs(t["terra|B|tiered|lenient"][0] - 13 / 40) < 1e-12, "terra B lenient tiered = 0.325")
    # lenient current: arm A kills 13 + 13 + 7 of 40 (one untiered bug in the set), arm B 13 of 40
    ok &= check(abs(t["fable|A|current|lenient"][0] - 33 / 40) < 1e-12, "fable A lenient current = 0.825")
    # lenient hard: tiered 7/14 in arm A, current 7/13; untiered bug left out of tiers
    ok &= check(abs(t["opus|A|tiered|hard"][0] - 0.5) < 1e-12, "opus A lenient hard tiered = 0.5")
    ok &= check(abs(t["opus|A|current|hard"][0] - 7 / 13) < 1e-12, "opus A lenient hard current = 7/13")
    # strict: opus A: gen_r8_opus (3 * 33/40 + 0) / 4, others 33/40
    ok &= check(abs(t["opus|A|tiered|strict"][0] - ((3 * 33 / 40) / 4 + 7 * 33 / 40) / 8) < 1e-12,
                "opus A strict tiered counts the golden failure as 0")
    # partial: the failing suite keeps its partial score 0.5; the no-answer suite counts 0
    ok &= check(abs(t["terra|A|tiered|partial"][0] - ((7 * 33 / 40) / 8 + 7 * 33 / 40) / 8) < 1e-12,
                "terra A partial counts the no-answer suite as 0")
    # prompt effect on lenient tiered: -0.5 for every family; every design is alike, so the interval is a point
    pe = eff["prompt|terra|tiered|lenient"]
    ok &= check(abs(pe[0] + 0.5) < 1e-12 and abs(pe[1][0] + 0.5) < 1e-12 and abs(pe[1][1] + 0.5) < 1e-12,
                "prompt effect terra lenient tiered = -50 points [-50, -50]")
    # bug-set effect, arm A lenient hard: 0.5 - 7/13
    be = eff["bugset|opus|A|hard"]
    ok &= check(abs(be[0] - (0.5 - 7 / 13)) < 1e-12, "bug-set effect opus A lenient hard = 0.5 - 7/13")
    ok &= check(crit["harder"]["pass"] is True, "Harder passes (every family -50 points)")
    ok &= check(crit["harder"]["families"]["terra"]["designs"] == {"A": 8, "B": 8}, "Harder counts 8 designs per arm")
    # Not one-family: arm B lenient tiered 0.325 <= 0.5 for all 3 families: 8 hard designs; arm A 0.825: none
    ok &= check(crit["not_one_family"]["hard_designs"] == {"A": 0, "B": 8} and crit["not_one_family"]["pass"],
                "Not one-family: A 0, B 8 hard designs, pass")
    # Fair: rule r1 is behind all of opus's golden-failing suites on gen_r8_opus and has no second review
    fr = crit["fair"]
    ok &= check(fr["part1"] is True and fr["part2"] is False and fr["part3"] is True and fr["pass"] is False,
                "Fair: part 1 pass, part 2 fails (a rule lacks its second review), part 3 pass")
    # stop rule: step 5 is A 7, B 6 (DEVIATIONS entry 8); step 7 adds 0
    sr = crit["stop_rule"]
    ok &= check(sr["step5"] == {"A": 7, "B": 6} and sr["triggered"] is False, "stop rule: step 5 A 7, B 6; not triggered")
    ok &= check("## Pass criteria" in text and "**Harder: PASS.**" in text, "RESULTS.md has the criteria")
    # fable cut-off: one per design (k = 0): 8 of 32 answered suites per arm
    ok &= check("Claude Fable 5.2 cut-off rate, arm A: 8 of 32 answered suites." in text, "cut-off rate line")
    ok &= check(not crit["incomplete"] and "INCOMPLETE" not in text, "A: complete inputs, no INCOMPLETE banner")
    for sc in (scenario_b, scenario_c, scenario_d, scenario_e, scenario_f, scenario_g):
        ok &= sc()
    print("all checks passed" if ok else "SOME CHECKS FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
