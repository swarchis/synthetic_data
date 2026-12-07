#!/usr/bin/env python3
"""hard_ab: RESULTS.md (build prompt GATE 4; PREREG.md "Metrics", "Effects and intervals", "Pass criteria", "Stop
rule"). Every number in RESULTS.md comes from this script, which changes nothing it reads.

    python3 experiments/hard_ab/report.py [--root results/hard_ab] [--out results/hard_ab/RESULTS.md]

Reads, under --root:
  step6/<seed>/frozen_bugs.json           the two frozen bug sets: task ids and tiers (step6_tasks.py)
  step7/<seed>/<solver>/final.json        the suites asked, answered or not (step7_solve.py)
  step7/<seed>/<solver>/grade_<set>/results.jsonl and golden_check.json (step7_solve.py)
  the solver run's answers.jsonl          Claude's cut-off flags
  step7/golden_audit/causes.json          the golden-failure audit, format below
  step7/survivors/outcomes.json           cross-family survivor certificates, format below
  ledgers for spend: gate1/certify_dryrun, step6/certify/<seed>_r<k>, step7/*/terra/testgen_*,
  step7/*/terra/charges.jsonl (asks that ended before their last line; step7_solve.py's guard counts them),
  step7/survivors/certify/*
and from the repository: designs_dec04/<seed>/spec.md (length) and step 5's defects (step5_summary.py's reading of
SPEC_CHANGES.md, with DEVIATIONS entry 8's two merges). An input that is missing is reported as missing, not as 0.

causes.json: {"complete": bool,
  "checks": [{"seed", "solver", "task_id", "test", "cause", "rule"}]   every failing check of a golden-failing suite,
  "suites_without_checks": [{"seed", "solver", "task_id", "cause"}]     golden failures with no failing test named,
  "causes": [{"id", "seed", "class": "model_error" | "spec_defect" | "golden_bug", "summary"}]   one per distinct root
      cause per design, after both verifiers, the 2-family rule and any second review,
  "rules": [{"id", "seed", "family", "summary", "second_review": null | "defect" | "consistent"}]}
  A cause id need only be unique within its seed (as a rule id within its seed and family): a check's or suite's
  "cause" names a cause of its own seed.
outcomes.json: {"complete": bool, "bugs": {"<seed>/<task_id>": {"outcome": "certified" | "refuted" | "unresolved"}}}

Definitions (PREREG): a suite is golden-clean in a set if its grade there is "graded" (it passes golden) and the
golden check found no difference between the two gradings. Strict is the grade's kill share, 0 unless golden-clean;
no answer counts as 0 and not golden-clean, in every denominator. Lenient is bugs killed out of bugs in the set,
averaged over golden-clean suites; lenient by tier the same over one tier's bugs (the current set's untiered bugs
are left out of every tier). Partial is run_testgen's partial score (0 with no answer). An arm's value is the mean of
its designs' means; a design with no graded suite from a family is left out of that family's values, except that a
suite with no answer counts as graded at 0 here (so a design whose suites all have no answer counts 0 in
P(golden-clean), strict and partial), and lenient uses only designs with a golden-clean suite (a tier also needs the
design to have bugs in it). The per-design table, Fair part 3 and the stop rule still leave out a design with no
graded suite from a family.
A tier's value in a set uses only designs with bugs of that tier in that set (PREREG: "A design with no bugs in a
tier is left out of that tier"); so does its prompt effect, whose resamples draw only from those designs.
Intervals: a clustered bootstrap, RESAMPLES resamples with random.Random(0) for each interval; designs with
replacement within each arm, then suites with replacement within each drawn design (for lenient, only designs with
a golden-clean suite, and only their golden-clean suites; for a tier, only designs with bugs of the tier); the 95%
interval runs from sorted value 250 to 9749. The bug-set effect is paired within suites: both sets are computed on
the same resampled suites, so for a tier only designs with bugs of that tier in both sets take part; the
interaction uses the same paired designs.

Decisions (PREREG "No cell is analyzed with suites missing"): if step 7's inputs are incomplete (a kept design
without a family's final.json or golden_check.json, an answered suite without a grade row in a set, or a family with
a suite count other than PREREG's), every criterion and the stop rule are "not decided"; the numbers are shown as
provisional. The golden-failure audit must cover every failing check (PREREG: "audited, check by check"), and a rule
whose second review found a defect must have its checks' causes classed spec_defect or golden_bug (PREREG: it
"becomes a confirmed spec defect"); otherwise Fair and the stop rule's rate part are not decided. The stop rule is an
OR: its P(golden-clean) part triggers it even while the rate part is not decided.
A suite whose final grade row is a grader error ("error") counts as graded and not golden-clean, like a refused
suite (PREREG names no other treatment); such suites are listed.
"""

import argparse
import json
import math
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

FAMILIES = ("terra", "opus", "fable")
NAMES = {"terra": "GPT-6.1 Terra", "opus": "Claude Opus 5.5", "fable": "Claude Fable 5.2"}
SAMPLES = {"terra": 8, "opus": 4, "fable": 4}
ARMS = ("A", "B")
SETS = ("current", "tiered")
TIERS = ("easy", "medium", "hard")
METRICS = ("pgc", "lenient", "easy", "medium", "hard", "strict", "partial")
LABEL = {"pgc": "P(golden-clean)", "lenient": "Lenient", "easy": "Lenient easy", "medium": "Lenient medium",
         "hard": "Lenient hard", "strict": "Strict", "partial": "Partial"}
HARD_FLOOR = 0.50                  # the runner's HARD_FLOOR (experiments/gen_designs/runner.py)
HARDER_POINTS, MIN_DESIGNS = -15.0, 3
RESAMPLES, LO, HI = 10000, 250, 9749
CAP = 30.0
STEP5_MERGED = {"gen_r9_fable": 1, "gen_r11_fable": 1}   # DEVIATIONS entry 8: fix round 2 merged into fix round 1
CLASSES = ("model_error", "spec_defect", "golden_bug")


def read_json(p):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else None


def read_rows(p):
    out = []
    p = Path(p)
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def pct(x, digits=1):
    return "n/a" if x is None else f"{100 * x:.{digits}f}%"


def pts(x):
    return "n/a" if x is None else f"{100 * x:+.1f}"


def ci_text(ci):
    return "n/a" if ci is None else f"[{100 * ci[0]:+.1f}, {100 * ci[1]:+.1f}]"


# ---- loading ----
class Data:
    def __init__(self, root):
        self.root = Path(root)
        self.problems = []
        self.incomplete = []            # why step 7's inputs are incomplete: no criterion is decided
        order = json.loads((HERE / "step5_order.json").read_text())["order"]
        self.order = [o["seed"] for o in order]
        self.arm = {o["seed"]: o["arm"] for o in order}
        self.product = {o["seed"]: o.get("product", "") for o in order}
        self.kept = [s for s in self.order if (self.root / "step6" / s / "frozen_bugs.json").exists()]
        self.sets = {s: self.bug_sets(s) for s in self.kept}
        self.suites = {s: {f: self.family_suites(s, f) for f in FAMILIES} for s in self.kept}

    def bug_sets(self, seed):
        fb = read_json(self.root / "step6" / seed / "frozen_bugs.json")
        return {"current": {r["task_id"]: r.get("tier") for r in fb["current"]},
                "tiered": {r["task_id"]: r.get("tier") for r in fb["tiered"]}}

    def family_suites(self, seed, fam):
        """[suite] for the family on the design, or None if it has no final.json (not asked yet)."""
        d = self.root / "step7" / seed / fam
        final = read_json(d / "final.json")
        if final is None:
            self.problems.append(f"{seed} {fam}: no final.json (suites not asked or not final)")
            self.incomplete.append(f"{seed} {fam}: no final.json")
            return None
        grades = {w: {r["task_id"]: r for r in read_rows(d / f"grade_{w}" / "results.jsonl")} for w in SETS}
        gc = read_json(d / "golden_check.json")
        if gc is None:
            self.problems.append(f"{seed} {fam}: no golden_check.json (not graded)")
            self.incomplete.append(f"{seed} {fam}: no golden_check.json")
            mism = set()
        else:
            mism = {m["task_id"] for m in gc["mismatches"]}
        answers = {}
        run = final.get("run")
        if run:
            for r in read_rows(REPO / run / "answers.jsonl"):
                if r["status"] != "error" or r["task_id"] not in answers:
                    answers[r["task_id"]] = r
        out = []
        for uid, info in sorted(final["suites"].items()):
            s = {"seed": seed, "family": fam, "task_id": uid, "answered": bool(info.get("answered")),
                 "graded": False, "mismatch": uid in mism, "cut_off": (answers.get(uid) or {}).get("cut_off"),
                 "gc": {}, "strict": {}, "partial": {}, "len": {}, "tier": {}, "killed": {}, "row": {}}
            for w in SETS:
                row = grades[w].get(uid)
                if s["answered"] and row is None:
                    self.problems.append(f"{seed} {fam} {uid}: answered but no {w} grade row")
                    self.incomplete.append(f"{seed} {fam} {uid}: no {w} grade row")
                s["row"][w] = row
                s["graded"] = s["graded"] or row is not None
                clean = row is not None and row.get("status") == "graded" and uid not in mism
                bugset = self.sets[seed][w]
                killed = set(row.get("killed") or []) & set(bugset) if clean else set()
                if clean and set(row.get("killed") or []) - set(bugset):
                    self.problems.append(f"{seed} {fam} {uid} {w}: killed bugs outside the frozen set")
                s["gc"][w] = clean
                s["killed"][w] = killed
                s["strict"][w] = len(killed) / len(bugset) if clean else 0.0
                s["partial"][w] = float(row.get("partial_score") or 0.0) if row is not None else 0.0
                s["len"][w] = len(killed) / len(bugset) if clean else None
                tv = {}
                for t in TIERS:
                    ids = [b for b, tt in bugset.items() if tt == t]
                    tv[t] = (len(killed & set(ids)) / len(ids)) if (clean and ids) else None
                s["tier"][w] = tv
                if clean and abs(s["strict"][w] - float(row.get("score", 0.0))) > 1e-9:
                    self.problems.append(f"{seed} {fam} {uid} {w}: kill share {s['strict'][w]:.4f} differs from "
                                         f"the grade's score {row.get('score')}")
            out.append(s)
        if len(out) != SAMPLES[fam]:
            self.problems.append(f"{seed} {fam}: {len(out)} suites, PREREG asks {SAMPLES[fam]}")
            self.incomplete.append(f"{seed} {fam}: {len(out)} suites, not {SAMPLES[fam]}")
        return out

    def designs(self, arm):
        return [s for s in self.kept if self.arm[s] == arm]


def tier_has(data, seed, set_, tier):
    return any(t == tier for t in data.sets[seed][set_].values())


def suite_value(s, metric, set_):
    if metric == "pgc":
        return 1.0 if s["gc"][set_] else 0.0
    if metric in ("strict", "partial"):
        return s[metric][set_]
    if metric == "lenient":
        return s["len"][set_]
    return s["tier"][set_][metric]


def lenient_like(metric):
    return metric not in ("pgc", "strict", "partial")


def pool(data, fam, arm, metric, set_s):
    """[[suite values per set]] per eligible design: each design is a list of suites (dicts set -> value).
    Eligible: a suite from the family that is graded or has no answer (no answer counts 0); for lenient-like metrics,
    a golden-clean suite (only those suites); for a tier, bugs of that tier in every set of set_s (one set: that set's
    tier; both: the paired designs)."""
    out = []
    for seed in data.designs(arm):
        ss = data.suites[seed][fam]
        # PREREG: a suite with no answer "stays in every denominator", so a design whose suites all have no answer
        # counts 0 in P(golden-clean), strict and partial
        if not ss or not any(s["graded"] or not s["answered"] for s in ss):
            continue
        if lenient_like(metric):
            ss = [s for s in ss if s["gc"]["current"] or s["gc"]["tiered"]]
            if not ss:
                continue
        if metric in TIERS and not all(tier_has(data, seed, w, metric) for w in set_s):
            continue
        out.append({"seed": seed, "suites": [{w: suite_value(s, metric, w) for w in set_s} for s in ss]})
    return out


def design_mean(suites, w):
    return mean([x[w] for x in suites])


def arm_value(designs, w):
    return mean([design_mean(d["suites"], w) for d in designs])


def resample(rng, designs):
    out = []
    for _ in range(len(designs)):
        d = designs[rng.randrange(len(designs))]
        ss = d["suites"]
        out.append({"suites": [ss[rng.randrange(len(ss))] for _ in range(len(ss))]})
    return out


def interval(stat, pools):
    """95% interval of stat(resampled pools) with random.Random(0); None if a pool is empty or a value is None."""
    if any(not p for p in pools):
        return None
    rng = random.Random(0)
    vals = []
    for _ in range(RESAMPLES):
        v = stat(*[resample(rng, p) for p in pools])
        if v is None:
            return None
        vals.append(v)
    vals.sort()
    return vals[LO], vals[HI]


def sub(a, b):
    return None if a is None or b is None else a - b


# ---- metrics ----
def arm_table(data):
    """{(fam, arm, set, metric): (value, n designs)}."""
    out = {}
    for f in FAMILIES:
        for arm in ARMS:
            for m in METRICS:
                for w in SETS:
                    p = pool(data, f, arm, m, (w,))
                    out[(f, arm, w, m)] = (arm_value(p, w), len(p))
    return out


def effects(data):
    """prompt (B - A per set), bug set (tiered - current per arm), interaction: {key: (point, interval)}."""
    out = {}
    for f in FAMILIES:
        for m in METRICS:
            for w in SETS:
                qa, qb = pool(data, f, "A", m, (w,)), pool(data, f, "B", m, (w,))
                st = (lambda w: lambda a, b: sub(arm_value(b, w), arm_value(a, w)))(w)
                out[("prompt", f, w, m)] = (st(qa, qb), interval(st, [qa, qb]))
            pa, pb = pool(data, f, "A", m, SETS), pool(data, f, "B", m, SETS)     # paired: both sets
            for arm, p in (("A", pa), ("B", pb)):
                st = lambda a: sub(arm_value(a, "tiered"), arm_value(a, "current"))
                out[("bugset", f, arm, m)] = (st(p), interval(st, [p]))
            st = lambda a, b: sub(sub(arm_value(b, "tiered"), arm_value(a, "tiered")),
                                  sub(arm_value(b, "current"), arm_value(a, "current")))
            out[("interaction", f, None, m)] = (st(pa, pb), interval(st, [pa, pb]))
    return out


def per_design(data):
    """{seed: {fam: {...}}} per-design values on both sets."""
    out = {}
    for seed in data.kept:
        out[seed] = {}
        for f in FAMILIES:
            ss = data.suites[seed][f]
            if not ss or not any(s["graded"] for s in ss):
                out[seed][f] = None
                continue
            gcs = [s for s in ss if s["gc"]["tiered"]]
            graded = [s for s in ss if s["graded"]]
            out[seed][f] = {
                "suites": len(ss), "graded": len(graded), "golden_clean": len(gcs),
                "pgc": mean([1.0 if s["gc"]["tiered"] else 0.0 for s in ss]),
                "graded_clean_share": len(gcs) / len(graded) if graded else None,
                **{f"lenient_{w}": mean([s["len"][w] for s in ss if s["gc"][w]]) for w in SETS},
                **{f"strict_{w}": mean([s["strict"][w] for s in ss]) for w in SETS}}
    return out


# ---- golden-failure audit ----
def golden_failing(data, seed, fam):
    """{task_id: [failing tests]} of the family's golden-failing suites on the design (current grading's verdict; a
    suite whose two gradings differ is listed if either grading fails it)."""
    out = {}
    for s in data.suites[seed][fam] or []:
        rows = [r for r in s["row"].values() if r]
        if any(r.get("status") == "fails_golden" for r in rows):
            r = next(r for r in (s["row"]["current"], s["row"]["tiered"]) if r and r.get("status") == "fails_golden")
            out[s["task_id"]] = list(r.get("golden_failed") or [])
    return out


def audit_summary(data, audit):
    if audit is None:
        return None
    causes = {(c["seed"], c["id"]): c for c in audit["causes"]}     # ids are per design, so keyed with the seed
    by_arm = {arm: Counter() for arm in ARMS}
    for c in audit["causes"]:
        if c["seed"] in data.arm:
            by_arm[data.arm[c["seed"]]][c["class"]] += 1
    checks_by_arm = {arm: Counter() for arm in ARMS}
    suites_by_arm = {arm: defaultdict(set) for arm in ARMS}
    for ch in audit["checks"] + audit.get("suites_without_checks", []):
        arm = data.arm.get(ch["seed"])
        cls = causes[(ch["seed"], ch["cause"])]["class"]
        if "test" in ch:
            checks_by_arm[arm][cls] += 1
        suites_by_arm[arm][cls].add((ch["seed"], ch["solver"], ch["task_id"]))
    # every failing check of every golden-failing suite must be in the audit (a suite with no failing test named:
    # in suites_without_checks)
    checked = {(c["seed"], c["solver"], c["task_id"], c["test"]) for c in audit["checks"]}
    bare = {(c["seed"], c["solver"], c["task_id"]) for c in audit.get("suites_without_checks", [])}
    missing = []
    for seed in data.kept:
        for f in FAMILIES:
            for t, tests in golden_failing(data, seed, f).items():
                if tests:
                    missing += [(seed, f, t, test) for test in tests if (seed, f, t, test) not in checked]
                elif (seed, f, t) not in bare:
                    missing.append((seed, f, t, None))
    # a rule whose second review found a defect "becomes a confirmed spec defect": its checks' causes must say so
    defect_rules = {(r["seed"], r["family"], r["id"]) for r in audit["rules"] if r.get("second_review") == "defect"}
    inconsistent = sorted({(ch["seed"], ch["solver"], ch["rule"], causes[(ch["seed"], ch["cause"])]["class"])
                           for ch in audit["checks"] if (ch["seed"], ch["solver"], ch["rule"]) in defect_rules
                           and causes[(ch["seed"], ch["cause"])]["class"] not in ("spec_defect", "golden_bug")})
    return {"by_arm": by_arm, "checks": checks_by_arm,
            "suites": {a: {k: len(v) for k, v in d.items()} for a, d in suites_by_arm.items()},
            "missing": missing, "inconsistent": inconsistent,
            "complete": bool(audit.get("complete")) and not missing and not inconsistent, "causes": causes}


def fair_rules(data, audit):
    """Fair part 2: the rules that need a second review, and those without one."""
    if audit is None:
        return None
    rule_of = defaultdict(dict)
    for ch in audit["checks"]:
        rule_of[(ch["seed"], ch["solver"])][(ch["task_id"], ch["test"])] = ch["rule"]
    reviews = {(r["seed"], r["family"], r["id"]): r.get("second_review") for r in audit["rules"]}
    need, lacking = [], []
    for seed in data.kept:
        for f in FAMILIES:
            gf = {t: tests for t, tests in golden_failing(data, seed, f).items() if tests}
            if not gf:
                continue
            n_suites, n_checks = len(gf), sum(len(v) for v in gf.values())
            suites_of, checks_of = defaultdict(set), Counter()
            for t, tests in gf.items():
                for test in tests:
                    r = rule_of[(seed, f)].get((t, test))
                    if r is None:
                        continue
                    suites_of[r].add(t)
                    checks_of[r] += 1
            for r in sorted(suites_of):
                if len(suites_of[r]) > n_suites / 2 or checks_of[r] > n_checks / 2:
                    need.append((seed, f, r, len(suites_of[r]), n_suites, checks_of[r], n_checks))
                    if reviews.get((seed, f, r)) not in ("defect", "consistent"):
                        lacking.append((seed, f, r))
    return {"need": need, "lacking": lacking}


# ---- step 5 ----
def step5_defects(data):
    import step5_summary
    fs = step5_summary.fix_sections()
    out = {}
    for seed in data.order:
        out[seed] = sum(fs.get(seed, {}).values()) - STEP5_MERGED.get(seed, 0)
    return out


# ---- survivors ----
def survivors(data, outcomes):
    """[(seed, set, task_id, families survived)] for bugs that survive at least 2 families."""
    out = []
    for seed in data.kept:
        for w in SETS:
            for b in data.sets[seed][w]:
                fams = []
                for f in FAMILIES:
                    gcs = [s for s in data.suites[seed][f] or [] if s["gc"][w]]
                    if gcs and not any(b in s["killed"][w] for s in gcs):
                        fams.append(f)
                if len(fams) >= 2:
                    o = ((outcomes or {}).get("bugs") or {}).get(f"{seed}/{b}", {}).get("outcome")
                    out.append({"seed": seed, "set": w, "task_id": b, "tier": data.sets[seed][w][b],
                                "families": fams, "outcome": o})
    return out


# ---- spend ----
def spend(root):
    import certify
    out = {}
    dry = root / "gate1" / "certify_dryrun"
    out["certifier dry run (GATE 1)"] = certify.Ledger(dry).state()[0] if (dry / "ledger.jsonl").exists() else 0.0
    out["step 6 certificates"] = sum(certify.Ledger(rd).state()[0] for rd in sorted((root / "step6" / "certify")
                                     .glob("*_r*")) if rd.is_dir())
    out["step 7 Terra suites"] = sum(r.get("cost", 0) for d in (root / "step7").glob("*/terra/testgen_*")
                                     for r in read_rows(d / "answers.jsonl"))
    out["step 7 Terra, booked as possibly billed (asks that ended early)"] = sum(
        r.get("cost", 0) for p in (root / "step7").glob("*/terra/charges.jsonl") for r in read_rows(p))
    out["step 7 survivor certificates"] = sum(certify.Ledger(rd).state()[0] for rd in sorted(
        (root / "step7" / "survivors" / "certify").glob("*")) if rd.is_dir())
    return out


# ---- report ----
def build(root):
    data = Data(root)
    table = arm_table(data)
    eff = effects(data)
    pd = per_design(data)
    audit = read_json(Path(root) / "step7" / "golden_audit" / "causes.json")
    asum = audit_summary(data, audit)
    rules = fair_rules(data, audit)
    s5 = step5_defects(data)
    outcomes = read_json(Path(root) / "step7" / "survivors" / "outcomes.json")
    surv = survivors(data, outcomes)
    money = spend(Path(root))
    return data, table, eff, pd, asum, rules, s5, outcomes, surv, money


def criteria(data, table, eff, pd, asum, rules, s5):
    out = {}
    # Harder
    fams = {}
    for f in FAMILIES:
        point, ci = eff[("prompt", f, "tiered", "lenient")]
        n = {arm: table[(f, arm, "tiered", "lenient")][1] for arm in ARMS}
        enough = all(n[arm] >= MIN_DESIGNS for arm in ARMS)
        ok = enough and point is not None and ci is not None and 100 * point <= HARDER_POINTS and ci[1] < 0
        fams[f] = {"change_points": None if point is None else 100 * point, "interval": ci, "designs": n,
                   "enough_designs": enough, "pass": ok}
    out["harder"] = {"families": fams, "pass": sum(v["pass"] for v in fams.values()) >= 2}
    # Fair
    if asum is None:
        out["fair"] = {"pass": None, "why": "no golden-failure audit (step7/golden_audit/causes.json)"}
    else:
        b_defects = sum(asum["by_arm"]["B"][c] for c in ("spec_defect", "golden_bug"))
        p3 = {}
        for seed in data.kept:
            shares = [v["graded_clean_share"] for v in pd[seed].values() if v and v["graded_clean_share"] is not None]
            p3[seed] = any(x >= 0.5 for x in shares)
        out["fair"] = {"part1_arm_b_confirmed_defects": b_defects, "part1": b_defects == 0,
                       "part2_need_review": rules["need"], "part2_lacking": rules["lacking"],
                       "part2": not rules["lacking"], "part3_designs": p3, "part3": all(p3.values()),
                       "audit_complete": asum["complete"]}
        out["fair"]["pass"] = (out["fair"]["part1"] and out["fair"]["part2"] and out["fair"]["part3"]
                               if asum["complete"] else None)
    # Not one-family
    hard = {}
    for seed in data.kept:
        fams_hard = [f for f in FAMILIES if pd[seed][f] and pd[seed][f]["golden_clean"] > 0
                     and pd[seed][f]["lenient_tiered"] is not None and pd[seed][f]["lenient_tiered"] <= HARD_FLOOR]
        hard[seed] = fams_hard
    count = {arm: sum(len(hard[s]) >= 2 for s in data.designs(arm)) for arm in ARMS}
    out["not_one_family"] = {"hard_for": hard, "hard_designs": count, "pass": count["B"] > count["A"]}
    # Stop rule: the rate part needs a complete, consistent audit; the P(golden-clean) part does not
    s7 = {arm: (sum(asum["by_arm"][arm][c] for c in ("spec_defect", "golden_bug")) if asum and asum["complete"]
                else None) for arm in ARMS}
    reached = {arm: len([s for s in data.order if data.arm[s] == arm]) for arm in ARMS}
    s5a = {arm: sum(s5[s] for s in data.order if data.arm[s] == arm) for arm in ARMS}
    rate = {arm: (None if s7[arm] is None else (s5a[arm] + s7[arm]) / reached[arm]) for arm in ARMS}
    zero = {}
    for f in FAMILIES:
        designs = [s for s in data.designs("B") if pd[s][f]]
        zero[f] = None if not designs else not any(pd[s][f]["golden_clean"] > 0 for s in designs)
    trig_rate = None if rate["A"] is None or rate["B"] is None else rate["B"] > rate["A"]
    trig_zero = any(v for v in zero.values() if v)
    out["stop_rule"] = {"step5": s5a, "step7": s7, "designs": reached, "rate": rate, "rate_trigger": trig_rate,
                        "zero_golden_clean": zero, "zero_trigger": trig_zero,
                        "triggered": True if trig_zero else trig_rate}
    # PREREG: "No cell is analyzed with suites missing": nothing is decided on incomplete step 7 inputs
    out["incomplete"] = list(data.incomplete)
    if data.incomplete:
        for v in out["harder"]["families"].values():
            v["pass"] = None
        out["harder"]["pass"] = None
        for k in ("part1", "part2", "part3", "pass"):
            if k in out["fair"]:
                out["fair"][k] = None
        out["not_one_family"]["pass"] = None
        for k in ("rate_trigger", "zero_trigger", "triggered"):
            out["stop_rule"][k] = None
    return out


def mark(x):
    return "PASS" if x is True else "FAIL" if x is False else "not decided"


def render(root, data, table, eff, pd, asum, rules, s5, outcomes, surv, money, crit):
    L = ["# hard_ab: results", "",
         f"From `experiments/hard_ab/report.py` over `{root}`. Families: " + ", ".join(NAMES.values()) + ". "
         "Arm A: generate_prompt.md; arm B: hard_v2.md. Values are means over designs of each design's mean; "
         "intervals are 95% clustered bootstrap intervals (designs, then suites; 10,000 resamples).", ""]
    if crit["incomplete"]:
        L += [f"**INCOMPLETE: no criterion and no stop rule is decided** (PREREG: no cell is analyzed with suites "
              f"missing). Every number below is provisional. Missing ({len(crit['incomplete'])}): "
              + "; ".join(crit["incomplete"][:12]) + (" ..." if len(crit["incomplete"]) > 12 else "") + ".", ""]
    n_suites = Counter()
    for seed in data.kept:
        for f in FAMILIES:
            for s in data.suites[seed][f] or []:
                n_suites[(f, data.arm[seed], "asked")] += 1
                n_suites[(f, data.arm[seed], "answered")] += s["answered"]
                n_suites[(f, data.arm[seed], "mismatch")] += s["mismatch"]
    L += ["## Suites", "", "| Family | Arm | Designs | Suites | Answered | Golden check differs |", "|---|---|---|---|---|---|"]
    for f in FAMILIES:
        for arm in ARMS:
            nd = sum(1 for s in data.designs(arm) if data.suites[s][f])
            L.append(f"| {NAMES[f]} | {arm} | {nd} | {n_suites[(f, arm, 'asked')]} | {n_suites[(f, arm, 'answered')]} "
                     f"| {n_suites[(f, arm, 'mismatch')]} |")
    L += ["", "## Per family, arm and bug set", "",
          "| Family | Set | Arm | " + " | ".join(LABEL[m] for m in METRICS) + " |",
          "|---|---|---|" + "---|" * len(METRICS)]
    for f in FAMILIES:
        for w in SETS:
            for arm in ARMS:
                cells = [f"{pct(table[(f, arm, w, m)][0])} ({table[(f, arm, w, m)][1]})" for m in METRICS]
                L.append(f"| {NAMES[f]} | {w} | {arm} | " + " | ".join(cells) + " |")
    L += ["", "In parentheses: designs used. A design with no bugs of a tier in a set is left out of that tier.", ""]
    for title, kind, keys in (("Prompt effect (arm B minus arm A), points", "prompt", SETS),
                              ("Bug-set effect (tiered minus current, paired within suites), points", "bugset", ARMS),
                              ("Interaction ((B - A) on tiered minus (B - A) on current), points", "interaction",
                               (None,))):
        L += [f"## {title}", "", "| Family | " + ("Set" if kind == "prompt" else "Arm" if kind == "bugset" else "-")
              + " | " + " | ".join(LABEL[m] for m in METRICS) + " |", "|---|---|" + "---|" * len(METRICS)]
        for f in FAMILIES:
            for k in keys:
                cells = []
                for m in METRICS:
                    p, ci = eff[(kind, f, k, m)]
                    cells.append(f"{pts(p)} {ci_text(ci)}")
                L.append(f"| {NAMES[f]} | {k or ''} | " + " | ".join(cells) + " |")
        L.append("")
    L += ["## Certified hard bugs per design (tiered set; every medium and hard bug has a certificate)", "",
          "| Design | Arm | Product | Tiered easy/medium/hard | Current easy/medium/hard/untiered |", "|---|---|---|---|---|"]
    for seed in data.kept:
        t = Counter(data.sets[seed]["tiered"].values())
        c = Counter(data.sets[seed]["current"].values())
        L.append(f"| {seed} | {data.arm[seed]} | {data.product[seed]} | {t['easy']}/{t['medium']}/{t['hard']} | "
                 f"{c['easy']}/{c['medium']}/{c['hard']}/{c[None]} |")
    L += ["", "## Golden-failure causes per arm (one per distinct root cause per design)", ""]
    if asum is None:
        L.append("Not available: `step7/golden_audit/causes.json` is missing.")
    else:
        L += ["| Arm | " + " | ".join(f"{c} (causes / suites / checks)" for c in CLASSES) + " |", "|---|---|---|---|"]
        for arm in ARMS:
            L.append(f"| {arm} | " + " | ".join(f"{asum['by_arm'][arm][c]} / {asum['suites'][arm].get(c, 0)} / "
                                                f"{asum['checks'][arm][c]}" for c in CLASSES) + " |")
        if asum["missing"]:
            L.append(f"\nFailing checks missing from the audit ({len(asum['missing'])}): {asum['missing'][:20]}")
        if asum["inconsistent"]:
            L.append(f"\nRules whose second review found a defect, with checks whose cause is not a spec defect or "
                     f"golden bug: {asum['inconsistent'][:20]}")
        L.append(f"\nAudit complete: {asum['complete']}.")
    L += ["", "## Cross-family survivors (bugs no golden-clean suite of at least 2 families kills)", "",
          "| Arm | Set | Survivors | Certified | Refuted | Unresolved | No outcome yet |", "|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        for w in SETS:
            ss = [x for x in surv if data.arm[x["seed"]] == arm and x["set"] == w]
            o = Counter(x["outcome"] for x in ss)
            L.append(f"| {arm} | {w} | {len(ss)} | {o['certified']} | {o['refuted']} | {o['unresolved']} | {o[None]} |")
    L += ["", "The criteria use only the frozen sets; refuted survivors change no criterion.", "",
          "## Pass criteria", ""]
    h = crit["harder"]
    L += [f"**Harder: {mark(h['pass'])}.** Lenient on the tiered set, arm B minus arm A; a family passes at -15 "
          "points or lower with the interval's upper end below 0, and fails if either arm has fewer than 3 designs "
          "with a golden-clean suite from it.", "",
          "| Family | Change (points) | 95% interval | Designs A/B | Pass |", "|---|---|---|---|---|"]
    for f, v in h["families"].items():
        ch = "n/a" if v["change_points"] is None else f"{v['change_points']:+.1f}"
        L.append(f"| {NAMES[f]} | {ch} | {ci_text(v['interval'])} | {v['designs']['A']}/{v['designs']['B']} | "
                 f"{mark(v['pass'])} |")
    fr = crit["fair"]
    L += ["", f"**Fair: {mark(fr.get('pass'))}.**"]
    if "why" in fr:
        L.append(fr["why"])
    else:
        L += [f"1. Arm B golden failures with a confirmed spec defect or golden bug: {fr['part1_arm_b_confirmed_defects']}"
              f" ({mark(fr['part1'])}).",
              f"2. Rules behind more than half of a family's golden-failing suites or checks on a design: "
              f"{len(fr['part2_need_review'])}; without a second review: {len(fr['part2_lacking'])} "
              f"({mark(fr['part2'])}).",
              f"3. Designs with a family that has at least half its graded suites golden-clean: "
              f"{sum(fr['part3_designs'].values())} of {len(fr['part3_designs'])} ({mark(fr['part3'])})."]
        if not fr["audit_complete"]:
            L.append("The golden-failure audit is not complete (or a second review's defect is not in the causes), "
                     "so Fair is not decided.")
    n1 = crit["not_one_family"]
    L += ["", f"**Not one-family: {mark(n1['pass'])}.** A design is hard for a family if that family's lenient on "
          f"the tiered set is at most {pct(HARD_FLOOR, 0)} (with a golden-clean suite); it counts as hard if hard for "
          f"2 of 3 families. Hard designs: arm A {n1['hard_designs']['A']}, arm B {n1['hard_designs']['B']}.", ""]
    sr = crit["stop_rule"]
    L += ["## Stop rule", "",
          f"- Spec-defect rate per arm (step 5 + step 7, per design that reached step 5): arm A "
          f"{sr['step5']['A']} + {sr['step7']['A']} over {sr['designs']['A']} = "
          f"{'n/a' if sr['rate']['A'] is None else round(sr['rate']['A'], 3)}; arm B {sr['step5']['B']} + "
          f"{sr['step7']['B']} over {sr['designs']['B']} = {'n/a' if sr['rate']['B'] is None else round(sr['rate']['B'], 3)}"
          f". Triggered: {sr['rate_trigger']}.",
          f"- A family with P(golden-clean) 0 on every arm B design: "
          + ", ".join(f"{NAMES[f]} {v}" for f, v in sr["zero_golden_clean"].items()) + f". Triggered: {sr['zero_trigger']}.",
          f"- **Stop rule triggered: {sr['triggered']}.**", ""]
    L += ["## Per design (tiered set unless named)", "",
          "| Design | Arm | Family | Suites | Golden-clean | Lenient tiered | Lenient current | Strict tiered | Hard for it |",
          "|---|---|---|---|---|---|---|---|---|"]
    for seed in data.kept:
        for f in FAMILIES:
            v = pd[seed][f]
            if v is None:
                L.append(f"| {seed} | {data.arm[seed]} | {NAMES[f]} | - | - | - | - | - | - |")
                continue
            L.append(f"| {seed} | {data.arm[seed]} | {NAMES[f]} | {v['suites']} | {v['golden_clean']} | "
                     f"{pct(v['lenient_tiered'])} | {pct(v['lenient_current'])} | {pct(v['strict_tiered'])} | "
                     f"{'yes' if f in crit['not_one_family']['hard_for'][seed] else 'no'} |")
    L += ["", "## Also reported", ""]
    for f in ("opus", "fable"):
        for arm in ARMS:
            ans = [s for seed in data.designs(arm) for s in data.suites[seed][f] or [] if s["answered"]]
            cut = sum(bool(s["cut_off"]) for s in ans)
            L.append(f"- {NAMES[f]} cut-off rate, arm {arm}: {cut} of {len(ans)} answered suites.")
    for arm in ARMS:
        words = [len((REPO / "designs_dec04" / s / "spec.md").read_text().split()) for s in data.designs(arm)]
        L.append(f"- Spec length, arm {arm}: {round(mean(words)) if words else 'n/a'} words on average.")
    L += ["", "## Listed (PREREG)", ""]
    mism = [(seed, f, s["task_id"], (s["row"]["current"] or {}).get("status"), (s["row"]["tiered"] or {}).get("status"))
            for seed in data.kept for f in FAMILIES for s in data.suites[seed][f] or [] if s["mismatch"]]
    L.append(f"- Suites whose two gradings still differ after regrades (not golden-clean in either set): "
             + ("none." if not mism else "; ".join(f"{a} {b} {c} (current {d}, tiered {e})" for a, b, c, d, e in mism)
                + "."))
    errs = [(seed, f, s["task_id"], w) for seed in data.kept for f in FAMILIES for s in data.suites[seed][f] or []
            for w in SETS if (s["row"][w] or {}).get("status") == "error"]
    L.append(f"- Suites whose final grade row is a grader error (counted graded, not golden-clean): "
             + ("none." if not errs else "; ".join(f"{a} {b} {c} ({d})" for a, b, c, d in errs) + "."))
    for seed in data.kept:
        un = sorted(b for b, t in data.sets[seed]["current"].items() if t is None)
        if un:
            L.append(f"- {seed}: current-set bugs with no measured tier (left out of every tier): {', '.join(un)}.")
    tot = sum(money.values())
    L += ["", "## Spend (guard dollars, 2x list)", ""] + [f"- {k}: ${v:.4f}" for k, v in money.items()] + \
         [f"- Total: ${tot:.4f} of the ${CAP:.0f} cap.", ""]
    if data.problems:
        L += ["## Input problems", ""] + [f"- {p}" for p in data.problems[:60]] + \
             ([f"- ... and {len(data.problems) - 60} more"] if len(data.problems) > 60 else []) + [""]
    return "\n".join(L) + "\n"


def jsonable(x):
    if isinstance(x, dict):
        return {(k if isinstance(k, str) else "|".join(str(p) for p in k)): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    if isinstance(x, (set, frozenset)):
        return sorted(x)
    if isinstance(x, Counter):
        return dict(x)
    if isinstance(x, float) and math.isnan(x):
        return None
    return x


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(REPO / "results" / "hard_ab"))
    ap.add_argument("--out", default=None, help="default: <root>/RESULTS.md (and results.json beside it)")
    a = ap.parse_args()
    root = Path(a.root)
    data, table, eff, pd, asum, rules, s5, outcomes, surv, money = build(root)
    crit = criteria(data, table, eff, pd, asum, rules, s5)
    text = render(a.root, data, table, eff, pd, asum, rules, s5, outcomes, surv, money, crit)
    out = Path(a.out) if a.out else root / "RESULTS.md"
    out.write_text(text)
    out.with_suffix(".json").write_text(json.dumps(jsonable({
        "arm_table": table, "effects": eff, "per_design": pd, "criteria": crit, "spend": money,
        "survivors": surv, "problems": data.problems}), indent=1, default=str) + "\n")
    print(text)


if __name__ == "__main__":
    main()
