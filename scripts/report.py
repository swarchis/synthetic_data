"""Turn graded spec-only suite results into a customer report (Markdown, and HTML with --html).

    python3 scripts/report.py --graded <folder> --name "NEX" --out report.md [--html report.html]
        [--baselines experiments/pilot_prep/baselines.json] [--compare "Claude Opus 5.5 (agent)=<folder>"]
        [--details <golden_detail.json>]

--graded: the --out folder of `scripts/handoff.py grade` (or any folder holding run_testgen-style run folders with
results.jsonl and answers.jsonl). --compare adds another graded folder as a baseline (repeatable). --details: per-test
failure messages from experiments/gen_designs/golden_detail.py, for concrete examples of checks that failed on the
correct design (without it, the examples come from the grader's one-line reasons).

The report: overall and per-design strict and partial scores, the same numbers for our baselines on the same
designs, failure categories with concrete examples, which kinds of hidden bugs were missed, time and cost when the
answers carry them, and a short "what this means" section. Reads results only; runs no model code.
"""

import argparse
import html
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUG_KIND = {"arith_flip": "arithmetic operator swapped (+/-)", "compare_flip": "comparison flipped (< vs <=, == vs !=)",
            "const_change": "constant changed", "delete_stmt": "statement deleted", "drop_not": "a NOT dropped",
            "invert_if": "condition inverted", "logic_flip": "logic operator swapped (AND vs OR)",
            "signal_swap": "wrong signal used", "state_swap": "state machine transition swapped",
            "multi2": "two bugs at once", "multi3": "three bugs at once", "multi4": "four bugs at once",
            "multi5": "five bugs at once"}
CURRENT_PROMPT = "ts2"     # run_testgen.SUITE_PROMPT_VERSION; baselines made with an older revision are marked
CATEGORIES = [
    ("timeout", "Ran too long on the correct design",
     "The suite did not finish within the 120-second limit for the whole file on the correct design (usually a "
     "wait that never ends)."),
    ("no_run", "The file did not run",
     "An import or syntax error, or no tests found, so nothing ran on the correct design."),
    ("x_value", "Read an undefined value as a number",
     "A test converted an output that was X or Z (undefined, e.g. before reset or from an empty FIFO) to an integer."),
    ("assertion", "A check expected the wrong value",
     "A test's own expectation disagreed with the correct design: a wrong expected value, wrong timing, or a "
     "behavior the spec does not promise."),
    ("code_error", "Error in the test code",
     "Python or cocotb raised an error in the test itself (a type error, a bad attribute, a misuse of a trigger)."),
    ("other_fail", "Failed on the correct design (other)", "Failed on the correct design for another reason."),
    ("syntax", "Python syntax error", "The file could not be parsed, so it was refused and scores 0."),
    ("rejected", "Refused by the static check",
     "The file used a module, name or attribute the rules ban, so it was not run and scores 0."),
    ("no_answer", "No suite returned", "The request came back without tests/test_dut.py."),
    ("error", "Grader error", "The grader itself failed on this suite (our problem, not the agent's)."),
]
CAT = {k: (title, expl) for k, title, expl in CATEGORIES}


# ------------------------------------------------------------------ loading
def read_rows(path):
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()] if Path(path).exists() else []


def load_graded(folder, with_mutants=False):
    """(results rows, answers by task id[, hidden bugs per design]) from every run folder under a graded folder."""
    folder = Path(folder)
    run_dirs = [p.parent for p in folder.rglob("results.jsonl")]
    rows, answers, mutants = [], {}, {}
    for rd in sorted(run_dirs):
        rows += read_rows(rd / "results.jsonl")
        for a in read_rows(rd / "answers.jsonl"):
            answers[a["task_id"]] = a
        if (rd / "mutants.json").exists():
            mutants.update({k: len(v) for k, v in json.loads((rd / "mutants.json").read_text()).items()})
    if not rows:
        raise SystemExit(f"no results.jsonl under {folder}")
    return (rows, answers, mutants) if with_mutants else (rows, answers)


def load_baselines(path, extra):
    """[(label, {design: [rows]})] from baselines.json and --compare folders."""
    out = []
    if path and Path(path).exists():
        cfg = json.loads(Path(path).read_text())
        limit = cfg.get("run_designs", {})
        for b in cfg["baselines"]:
            by = defaultdict(list)
            for run in b["runs"]:
                keep = set(limit.get(run, [])) or None
                conf = ROOT / run / "config.json"
                version = json.loads(conf.read_text()).get("prompt_version") if conf.exists() else None
                for r in read_rows(ROOT / run / "results.jsonl"):
                    if keep is None or r["seed"] in keep:
                        by[r["seed"]].append({**r, "_prompt": version})
            out.append((b["label"], by))
    for spec in extra or []:
        label, _, folder = spec.partition("=")
        rows, _ = load_graded(folder)
        by = defaultdict(list)
        for r in rows:
            by[r["seed"]].append(r)
        out.append((label, by))
    return out


# ------------------------------------------------------------------ analysis
def row(cells):
    """One Markdown table row; a pipe inside a cell would split it, so it becomes a slash."""
    return "| " + " | ".join(str(c).replace("|", "/") for c in cells) + " |"


def bug_count(n_mut, designs):
    counts = {n_mut.get(d) for d in designs}
    if counts == {40}:
        return "40 per design"
    if None in counts:
        return "up to 40 per design"
    return ", ".join(f"{n_mut[d]} for {d}" for d in designs)


def mean(xs):
    return 100 * sum(xs) / len(xs) if xs else None


def pct(x):
    return "n/a" if x is None else f"{x:.1f}%"


def category(row, detail):
    """The failure category of a suite that scored 0 strict (None for a graded suite)."""
    s = row["status"]
    if s == "rejected" and "syntax error" in row.get("reason", ""):
        return "syntax"
    if s in ("rejected", "no_answer", "error"):
        return s
    if s != "fails_golden":
        return None
    reason = row.get("reason", "")
    msgs = " ".join(f.get("message", "") for f in (detail or {}).get("failures", [])) or reason
    if "did not finish within" in reason:
        return "timeout"
    if "test file did not run" in reason:
        return "no_run"
    if re.search(r"Cannot convert|Can't convert|non-0/1|Logic\('[XZxz]'\)|LogicArray.*[XZ]|resolve.*[XZ]", msgs):
        return "x_value"
    if re.search(r"AssertionError|assert ", msgs):
        return "assertion"
    if re.search(r"\w+Error|Exception|SimTimeoutError", msgs):
        return "code_error"
    return "other_fail"


def examples_for(rows, details, cat, limit=3, hide_values=False, answers=None):
    out = []
    for r in rows:
        if category(r, details.get(r["task_id"])) != cat:
            continue
        notes = ((answers or {}).get(r["task_id"]) or {}).get("handoff_notes")
        if cat == "no_answer" and notes:
            out.append((r["task_id"], "-", "; ".join(notes)[:220], ""))
            if len(out) >= limit:
                break
            continue
        d = details.get(r["task_id"])
        if d and d.get("failures"):
            f = d["failures"][0]
            ctx = f.get("context") or []
            lines = [l for l in (ctx.splitlines() if isinstance(ctx, str) else ctx) if l.strip()]
            mark = [l for l in lines if re.match(r"\s*\d+ >", l)]          # golden_detail marks the failing line
            code = re.sub(r"^\s*\d+ [>|]\s?", "", (mark or lines or [""])[-1]).strip()
            msg = f.get("message", "")
            if hide_values:
                msg, code = (re.match(r"\w+", msg).group(0) if re.match(r"\w+", msg) else "failed"), ""
            out.append((r["task_id"], f.get("test", "?"), msg[:220], code[:160]))
        else:
            tests = ", ".join(r.get("golden_failed", [])[:2])
            msg = r.get("reason", "")
            if hide_values:
                msg = msg.split(";")[0]
            out.append((r["task_id"], tests or "-", msg[:220], ""))
        if len(out) >= limit:
            break
    return out


def missed_kinds(rows, tasks_label):
    """{bug kind: [caught, tried]} over suites that passed on the correct design."""
    kinds = defaultdict(lambda: [0, 0])
    for r in rows:
        if r["status"] != "graded":
            continue
        for tid, hit in [(t, 1) for t in r.get("killed", [])] + [(t, 0) for t in r.get("missed", [])]:
            k = tasks_label(tid)
            kinds[k][0] += hit
            kinds[k][1] += 1
    return kinds


def label_lookup(answers):
    """Task id -> bug kind, from the task folders the graded runs used."""
    roots = {ROOT / "tasks"}
    roots |= {p for p in (ROOT / "tasks_gen").iterdir() if p.is_dir()} if (ROOT / "tasks_gen").is_dir() else set()
    cache = {}

    def lookup(tid):
        if tid not in cache:
            cache[tid] = "unknown"
            for root in roots:
                m = root / tid / "meta.json"
                if m.exists():
                    cache[tid] = json.loads(m.read_text()).get("label", "unknown")
                    break
        return cache[tid]
    return lookup


# ------------------------------------------------------------------ report
def build(args):
    all_rows, answers, n_mut = load_graded(args.graded, with_mutants=True)
    details = {}
    for f in args.details or []:
        details.update(json.loads(Path(f).read_text()))
    errors = [r for r in all_rows if r["status"] == "error"]          # our failure, not the agent's: not scored
    rows = [r for r in all_rows if r["status"] != "error"]
    if not rows:
        raise SystemExit("every suite is a grader error: regrade before reporting")
    baselines = load_baselines(args.baselines, args.compare)
    by = defaultdict(list)
    for r in rows:
        by[r["seed"]].append(r)
    designs = sorted(by)
    n = len(rows)
    passed = [r for r in rows if r["status"] == "graded"]
    strict, partial = mean([r["score"] for r in rows]), mean([r["partial_score"] for r in rows])
    macro = lambda per: mean([sum(x) / len(x) for x in per if x]) if any(per) else None
    subj_macro = macro([[r["score"] for r in by[d]] for d in designs])
    L = [f"# Spec-only test suites: results for {args.name}", ""]
    L += [f"{args.name} wrote {n} cocotb test suites for {len(designs)} design{'s' if len(designs) != 1 else ''}, "
          "given only each design's specification and port list, never its implementation. We ran every suite on the correct design and on "
          f"hidden buggy versions of it ({bug_count(n_mut, designs)}: wrong operators, constants, conditions, timing "
          "and similar).", "",
          "- **Strict score**: the share of buggy versions a suite catches (at least one test fails), and 0 if any "
          "test fails on the correct design. A suite that flags correct behavior would waste an engineer's time, so "
          "this is the main number.",
          "- **Partial score**: the same share, counting only the tests that pass on the correct design. It shows "
          "how much the suite checks once its wrong checks are set aside.", ""]
    L += ["## Overall", "",
          "| | Value |", "|---|---|",
          f"| Suites | {n} ({len(designs)} design{'s' if len(designs) != 1 else ''}) |",
          f"| Strict score, mean over suites | **{pct(strict)}** |",
          f"| Partial score, mean over suites | {pct(partial)} |",
          f"| Suites that pass on the correct design | {len(passed)} of {n} |",
          f"| Bugs caught by those suites, mean | {pct(mean([r['score'] for r in passed]))} |"]
    if errors:
        L.append(row(["Could not be graded (a grader error on our side; not counted above)",
                      ", ".join(r["task_id"] for r in errors)]))
    L.append("")
    # per design with baselines
    cols = [(label, data) for label, data in baselines if any(data.get(d) for d in designs)]
    head = "| Design | Suites | Strict | Partial | Pass on correct design |" + "".join(f" {l} strict |" for l, _ in cols)
    L += ["## By design, next to our baselines", "",
          "Baselines are our earlier runs of the same task on the same designs, graded with the same grader on the "
          "same hidden bugs" + (" (number of suites in brackets)." if cols else ".") + " They answered in a single "
          "reply with no tools, using the instructions and specs current at the time: cells marked * include runs "
          "made with an earlier revision of the instructions, and some specs have been corrected since.", "", head,
          "|" + "---|" * (5 + len(cols))]
    for d in designs:
        rs = by[d]
        cells = [d, str(len(rs)), pct(mean([r["score"] for r in rs])), pct(mean([r["partial_score"] for r in rs])),
                 f"{sum(r['status'] == 'graded' for r in rs)} of {len(rs)}"]
        for _, data in cols:
            b = data.get(d, [])
            old = any(r.get("_prompt") not in (None, CURRENT_PROMPT) for r in b)
            cells.append(f"{pct(mean([r['score'] for r in b]))} ({len(b)}){'*' if old else ''}" if b else "-")
        L.append(row(cells))
    avg = ["**Average over these designs**", "", f"**{pct(subj_macro)}**",
           pct(macro([[r['partial_score'] for r in by[d]] for d in designs])), ""]
    for _, data in cols:
        have = [d for d in designs if data.get(d)]
        val = macro([[r["score"] for r in data[d]] for d in have])
        avg.append(f"{pct(val)}" + ("" if len(have) == len(designs) else f" ({len(have)} of {len(designs)} designs)"))
    L += [row(avg), "",
          "The averages weight each design equally. Scores of 0 to 100% per suite are coarse; with few suites per "
          "design, a difference of 20 points or less between two agents is not reliable.", ""]
    # failure categories
    cats = Counter(category(r, details.get(r["task_id"])) for r in rows)
    cats.pop(None, None)
    L += ["## Why suites scored 0", ""]
    if not cats:
        L += ["Every suite passed on the correct design.", ""]
    else:
        L += ["| What went wrong | Suites |", "|---|---|"]
        L += [row([CAT[k][0], str(v)]) for k, v in cats.most_common()]
        L.append("")
        for k, v in cats.most_common():
            L += [f"### {CAT[k][0]} ({v})", "", CAT[k][1], ""]
            ex = examples_for(rows, details, k, hide_values=args.hide_values, answers=answers)
            for tid, test, msg, code in ex:
                line = f"- `{tid}`, test `{test}`: {msg}"
                if code:
                    line += f" (line: `{code}`)"
                L.append(line)
            L.append("")
    # missed bugs
    lookup = label_lookup(answers)
    kinds = missed_kinds(rows, lookup)
    if kinds:
        L += ["## Which hidden bugs were missed", "",
              "Over the suites that passed on the correct design, how often each kind of hidden bug was caught. Each "
              "hidden bug counts once per passing suite, so the numbers are suite and bug pairs.", "",
              "| Kind of bug | Caught (suite and bug pairs) |", "|---|---|"]
        for k, (c, t) in sorted(kinds.items(), key=lambda kv: kv[1][0] / max(kv[1][1], 1)):
            L.append(row([BUG_KIND.get(k, k), f"{c} of {t} ({100 * c / t:.0f}%)"]))
        L.append("")
    # time and cost
    ans = [answers[r["task_id"]] for r in rows if r["task_id"] in answers]
    mins = [a["minutes"] for a in ans if isinstance(a.get("minutes"), (int, float))]
    cost = [a.get("cost") for a in ans if a.get("cost")]
    api = [a["api_equivalent_cost_usd"] for a in ans if isinstance(a.get("api_equivalent_cost_usd"), (int, float))]
    L += ["## Time and cost", ""]
    if mins:
        L.append(f"- Time per suite: {sum(mins) / len(mins):.1f} minutes on average, {max(mins):.1f} at most "
                 f"({sum(mins):.0f} minutes in all, {len(mins)} suites).")
    if cost:
        L.append(f"- Cost reported: ${sum(cost):.2f} in all.")
    if api:
        L.append(f"- API-equivalent cost estimated by the agent's client: ${sum(api):.2f} in all "
                 f"(${sum(api) / len(api):.2f} per suite).")
    agents = sorted({a.get("agent") for a in ans if a.get("agent")})
    if agents:
        L.append(f"- Agent: {'; '.join(agents)}.")
    if not (mins or cost or api):
        L.append("- Not reported with the answers.")
    L.append("")
    # what this means
    L += ["## What this means", ""]
    fg = [r for r in rows if r["status"] == "fails_golden"]
    other0 = {k: v for k, v in cats.items() if k in ("rejected", "syntax", "no_answer")}
    bullets = []
    if passed:
        bullets.append(f"{len(passed)} of {n} suites passed on the correct design, and those caught "
                       f"{pct(mean([r['score'] for r in passed]))} of the hidden bugs on average.")
    if fg:
        fg_partial = mean([r["partial_score"] for r in fg])
        text = (f"{len(fg)} suite{'s' if len(fg) != 1 else ''} ran but failed on the correct design (a wrong check, "
                f"an error or a timeout), which sets the strict score to 0.")
        if fg_partial:
            text += f" Their passing tests still caught {pct(fg_partial)} of the hidden bugs on average (partial score)."
        bullets.append(text)
    if other0:
        low = lambda t: t if t.startswith("Python") else t[0].lower() + t[1:]
        bullets.append("Not run at all: " + ", ".join(f"{v} {low(CAT[k][0])}" for k, v in other0.items()) + ".")
    if cats:
        top, cnt = cats.most_common(1)[0]
        bullets.append(f"The most common reason for a 0 was \"{CAT[top][0].lower()}\" ({cnt} suites).")
    worst = min(kinds.items(), key=lambda kv: kv[1][0] / max(kv[1][1], 1)) if kinds else None
    if worst and worst[1][0] < worst[1][1]:
        bullets.append(f"The passing suites missed most often: {BUG_KIND.get(worst[0], worst[0])} "
                       f"(caught in {worst[1][0]} of {worst[1][1]} suite and bug pairs).")
    for label, data in cols:
        have = [d for d in designs if data.get(d)]
        if len(have) == len(designs):
            val = macro([[r["score"] for r in data[d]] for d in have])
            if val is not None and subj_macro is not None:
                gap = subj_macro - val
                if abs(gap) < 20:
                    bullets.append(f"On these designs, {args.name} and {label} are within 20 points ({pct(subj_macro)} "
                                   f"against {pct(val)}, average over designs): too close to call with this many suites.")
                else:
                    bullets.append(f"On these designs, {args.name} scored {'above' if gap > 0 else 'below'} {label} "
                                   f"({pct(subj_macro)} against {pct(val)}, average over designs).")
    L += [f"- {b}" for b in bullets] + [""]
    L += ["### Where to improve", ""]
    tips = []
    if cats.get("assertion"):
        tips.append("Check only what the spec states, at the cycle it states it, and leave alone any value or timing "
                    "the spec leaves open: one wrong check sets a suite's strict score to 0. (The causes of the wrong "
                    "checks above have not been analysed in this report.)")
    if cats.get("x_value"):
        tips.append("Do not convert outputs to integers before they are defined (before reset, from an empty FIFO); "
                    "check for X or Z first, or skip the check.")
    if cats.get("timeout"):
        tips.append("Bound every wait with a cycle limit or with_timeout, so a hang fails one test instead of the run.")
    if cats.get("code_error") or cats.get("no_run"):
        tips.append("Run the suite once against any model of the design before submitting: these errors are in the "
                    "test code itself.")
    if cats.get("rejected"):
        tips.append("Follow the rules list in INSTRUCTIONS.md: banned names make the whole file score 0.")
    if cats.get("syntax"):
        tips.append("Make sure the file parses (python3 -m py_compile tests/test_dut.py) before returning it.")
    if worst and worst[1][0] < worst[1][1]:
        tips.append("Add checks aimed at the bug kinds missed most often (table above), especially at corner cases "
                    "such as counter wrap, full and empty, and reset in the middle of an operation.")
    L += [f"- {t}" for t in tips] or ["- Nothing specific: every suite passed."]
    L.append("")
    small = min(len(v) for v in by.values())
    if small < 5:
        L += [f"_Few suites per design ({small} to {max(len(v) for v in by.values())}): per-design numbers are rough._",
              ""]
    return "\n".join(L)


# ------------------------------------------------------------------ HTML
def inline(text):
    """Markdown inline marks to HTML; code spans are left exactly as written."""
    out = []
    for i, part in enumerate(text.split("`")):
        t = html.escape(part, quote=False)
        if i % 2:
            out.append(f"<code>{t}</code>")
        else:
            t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
            t = re.sub(r"(?<![\w*])_([^_]+)_(?![\w*])", r"<em>\1</em>", t)
            out.append(t)
    return "".join(out)


def to_html(md, title):
    out, i, lines = [], 0, md.splitlines()
    while i < len(lines):
        l = lines[i]
        if l.startswith("#"):
            level = len(l) - len(l.lstrip("#"))
            out.append(f"<h{level}>{inline(l[level:].strip())}</h{level}>")
        elif l.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append("<div class='wrap'><table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in rows[0])
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>"
                                                          for r in rows[2:]) + "</tbody></table></div>")
            continue
        elif l.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(lines[i][2:])
                i += 1
            out.append("<ul>" + "".join(f"<li>{inline(x)}</li>" for x in items) + "</ul>")
            continue
        elif l.strip():
            out.append(f"<p>{inline(l)}</p>")
        i += 1
    css = ("body{font:15px/1.55 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1d2330;background:#fbfbf8;"
           "max-width:860px;margin:0 auto;padding:24px 16px}h1{font-size:26px}h2{margin-top:32px;border-bottom:1px solid"
           " #d9dccf;padding-bottom:4px}table{border-collapse:collapse;margin:8px 0}th,td{border:1px solid #d9dccf;"
           "padding:5px 9px;text-align:left;vertical-align:top}th{background:#eef0e6}.wrap{overflow-x:auto}"
           "code{background:#eef0e6;padding:1px 4px;border-radius:3px;font-size:13px}")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>{html.escape(title)}</title><style>{css}</style>"
            f"</head><body>{''.join(out)}</body></html>\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--graded", required=True)
    ap.add_argument("--name", required=True, help="the agent the report is about, e.g. NEX")
    ap.add_argument("--out", required=True)
    ap.add_argument("--html")
    ap.add_argument("--baselines", default=str(ROOT / "experiments" / "pilot_prep" / "baselines.json"))
    ap.add_argument("--compare", action="append", help='another graded folder as a baseline: "Label=folder"')
    ap.add_argument("--details", action="append", help="golden_detail.py output; repeat for several run folders")
    ap.add_argument("--hide-values", action="store_true", help="examples name the failing tests only, without the "
                    "values the correct design produced (for reports on held-out designs)")
    args = ap.parse_args()
    md = build(args)
    Path(args.out).write_text(md)
    print(f"wrote {args.out}")
    if args.html:
        Path(args.html).write_text(to_html(md, f"Spec-only test suites: {args.name}"))
        print(f"wrote {args.html}")


if __name__ == "__main__":
    main()
