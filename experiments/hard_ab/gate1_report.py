#!/usr/bin/env python3
"""hard_ab GATE 1 report (PREREG.md, step 2): every number comes from the files the checks wrote.

    python3 experiments/hard_ab/gate1_report.py > results/hard_ab/gate1/GATE1.md

(a) S6 off with nov15's salt reproduces nov15's kill runs and tiers (first 30 candidates of gen_r3_opus).
(b) The current-set freeze for gen_r7_opus equals run3's final Terra mutants.json.
(c) The spend guard test (test_spend_guard.py) against the fake server.
(d) Screen and audit on nov15's gen_r3_opus hard queue, against nov15's own audit, and the screen against the same
    screen without -undef when check_d/screen_noundef.json exists.
Kill-rate time limits on designs_dec04 (PREREG item 4's formula against nov15's rule), Verilator usability, and the
certifier dry run: its bug list, dryrun_estimate.py's estimate (checked against the sha256 of the files it was made
from) and, once it has run, certified/total per model, with a warning when an answered witness was never checked.
"""

import hashlib
import json
import math
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import bugs                                          # noqa: E402

G1 = REPO / "results" / "hard_ab" / "gate1"
NOV = REPO / "experiments" / "nov15" / "bugs" / "gen_r3_opus"


def load(p):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else None


def check_a():
    ours, theirs = load(G1 / "check_a" / "gen_r3_opus" / "candidates.json"), load(NOV / "candidates.json")
    if not ours:
        return ["- (a) not run"]
    n = len(ours["candidates"])
    nov = {c["idx"]: c for c in theirs["candidates"]}
    same = [c for c in ours["candidates"] if (c["status"], c["kill_runs"], sorted(c["killed_by_runs"]))
            == (nov[c["idx"]]["status"], nov[c["idx"]]["kill_runs"], sorted(nov[c["idx"]]["killed_by_runs"]))
            and c["op"] == nov[c["idx"]]["op"]]
    tier = lambda c: None if c["kill_runs"] is None else bugs.tier(c["kill_runs"], c["runs"])      # noqa: E731
    tiers = sum(tier(c) == tier(nov[c["idx"]]) for c in ours["candidates"])          # no kill rate: same if both have none
    secs = [c["seconds"] for c in ours["candidates"]]
    retried = sum(c.get("retried_timeout", False) for c in ours["candidates"])
    nov_retried = sum(nov[c["idx"]].get("retried_timeout", False) for c in ours["candidates"])
    return [f"- (a) **{'PASS' if len(same) == n and tiers == n else 'FAIL'}**: {len(same)} of {n} candidates have the "
            f"same operator, status, kill_runs and killing runs as nov15; {tiers} of {n} the same tier. Salt "
            f"`{ours['salt']}`, {ours['runs']} runs x {ours['cycles']} cycles, time limit {ours['timeout']} s "
            f"({'nov15' if ours.get('nov15_limit') else 'PREREG item 4'}'s rule), {ours['jobs']} jobs: {ours['minutes']} min "
            f"({statistics.mean(secs):.0f} s mean, {max(secs):.0f} s max per candidate), {retried} timeout retries. "
            f"nov15's own run retried {nov_retried} of these {n} after a timeout"
            + (", so the match is on final values; this run did not exercise the retry path." if nov_retried and not
               retried else ".")]


def check_b():
    ours = load(G1 / "check_b" / "current_gen_r7_opus.json")
    run3 = load(REPO / "results/gen/run3/final/gen_r7_opus/terra/testgen_openai-gpt-6.1-terra_20261116-1251/mutants.json")
    if not ours:
        return ["- (b) not run"]
    a, b = ours["gen_r7_opus"], run3["gen_r7_opus"]
    return [f"- (b) **{'PASS' if a == b else 'FAIL'}**: the current-set freeze picks {len(a)} bug tasks for gen_r7_opus; "
            f"{'identical to' if a == b else 'different from'} run3's final Terra mutants.json ({len(b)}), order "
            f"included."]


def check_c():
    p = G1 / "check_c" / "test_spend_guard.log"
    if not p.exists():
        return ["- (c) not run"]
    lines = p.read_text().splitlines()
    ok = [l for l in lines if l.startswith("ok ")]
    bad = [l for l in lines if l.startswith("FAIL ")]          # not the closing "FAILED: [...]" line
    stopped = re.search(r"tight: stopped early (\d+) requests", p.read_text())
    bill = re.search(r"tight: server bill <= budget \$([\d.]+) \((\d+) requests worst \$([\d.]+)\)", p.read_text())
    budget = re.search(r'init\("tight", ([\d.]+)\)', (HERE / "test_spend_guard.py").read_text())
    tight = (f"Tight budget ${float(budget.group(1)):.2f} (test_spend_guard.py) with greedy billing: stopped after "
             f"{stopped.group(1)} of {bill.group(2)} requests, server bill ${bill.group(1)} (all {bill.group(2)} at "
             f"their worst case: ${bill.group(3)})." if stopped and bill and budget
             else "Tight-budget lines not found in the log.")
    return [f"- (c) **{'PASS' if lines and lines[-1] == 'ALL OK' else 'FAIL'}**: {len(ok)} checks ok, {len(bad)} failed "
            f"(`{p.relative_to(REPO)}`). {tight}"]


def proofs(scr):
    """What a screen file's results show ran. With "undef": true in its header, equiv_screen.py stops a candidate whose
    golden or mutant has an x or z literal, runs the plain proof on the others, and the -undef proof only on those
    whose plain proof passed (a round with "undef": true)."""
    res = scr["results"]
    if not scr.get("undef"):
        return "plain proof only, without -undef"
    lit = sum(r["why"].startswith("x or z literal") for r in res)
    und = [r for r in res if any(x.get("undef") for x in r.get("rounds", []))]
    passed = sum(r["verdict"] == "equivalent" for r in und)
    return (f"x/z-literal rule stopped {lit}; plain proof on {len(res) - lit} ({len(und)} passed), "
            + (f"then -undef proof on those {len(und)} ({passed} passed)" if und else "so no -undef proof ran"))


def check_d():
    out = []
    scr = load(G1 / "check_d" / "screen.json")
    old = load(G1 / "check_d" / "screen_noundef.json")
    kept8 = load(G1 / "check_d" / "screen_kept8.json")
    queue = load(NOV / "queue.json")["queue"]["hard"]
    nov_verdict = {c["idx"]: (load(NOV / "audit" / f"m{c['idx']:04d}.json") or {}).get("verdict") for c in queue}
    sel = load(NOV / "selected.json")
    nov_kept = {r["idx"] for r in sel if r["tier"] == "hard"}
    if kept8:
        k = Counter(r["verdict"] for r in kept8["results"])
        out.append(f"- (d) soundness: the screen on nov15's {len(kept8['results'])} kept kill_runs 0 hard bugs: "
                   f"{k['equivalent']} equivalent, "
                   f"{k['unproven']} unproven ({kept8['minutes']} min; {proofs(kept8)}). Must be 0 equivalent: "
                   f"**{'PASS' if k['equivalent'] == 0 else 'FAIL'}**.")
    else:
        out.append("- (d) soundness: not run")
    if scr:
        res = scr["results"]
        eq = [r for r in res if r["verdict"] == "equivalent"]
        why = Counter(r["why"].split(":")[0] for r in res if r["verdict"] != "equivalent")
        eq_nov = Counter(nov_verdict.get(r["idx"]) for r in eq)
        ops = Counter(next(c["op"] for c in queue if c["idx"] == r["idx"]) for r in eq)
        secs = [r["seconds"] for r in res]
        out.append(f"- (d) screen: {len(res)} kill_runs 0 hard candidates screened in {scr['minutes']} min "
                   f"(-seq {scr['seq']}; {proofs(scr)}; {statistics.mean(secs):.0f} s mean, {max(secs):.0f} s max each): "
                   f"**{len(eq)} proven equivalent** ({', '.join(f'{o} {n}' for o, n in ops.most_common())}), "
                   f"{len(res) - len(eq)} to the audit ({', '.join(f'{w} {n}' for w, n in why.most_common())}).")
        out.append(f"  - Against nov15's audit: of the {len(eq)} screened out, nov15 dropped {eq_nov.get('drop', 0)} and "
                   f"kept {eq_nov.get('keep', 0)} (must be 0). nov15 dropped {sum(v == 'drop' for v in nov_verdict.values())}"
                   f" of the {len(queue)} hard candidates; the screen proves {eq_nov.get('drop', 0)} of those.")
        if old:
            was, now = {r["idx"]: r["verdict"] for r in old["results"]}, {r["idx"]: r["verdict"] for r in res}
            changed = sorted(i for i in was.keys() & now.keys() if was[i] != now[i])
            moves = Counter(f"{was[i]} to {now[i]}" for i in changed)
            only = sorted(was.keys() ^ now.keys())
            out.append(f"  - Against the earlier screen in `screen_noundef.json` ({len(was)} candidates, {proofs(old)}): "
                       f"**{len(changed)} changed verdict**"
                       + (f" ({', '.join(f'{m} {n}' for m, n in moves.most_common())}): idx {changed}" if changed else "")
                       + (f"; in one file only: idx {only}" if only else "") + ".")
    else:
        out.append("- (d) screen: not run")
    summ = load(G1 / "check_d" / "audit" / "summary.json")
    state = load(G1 / "check_d" / "audit" / "state.json")
    if not summ:
        out.append("- (d) audit: not run" + (" (state.json exists: started, not finished)" if state else ""))
        return out
    cands = (state or {}).get("candidates", {})
    kept = set(summ["kept"])
    op = {c["idx"]: c["op"] for c in queue}
    s6 = {i for i in kept if op[i] not in ("blocking_assign", "reset_missing")}
    nov_s6 = {i for i in nov_kept if op[i] not in ("blocking_assign", "reset_missing")}
    lost = sorted(nov_kept - kept)
    verdicts = ", ".join(f"{k} {v}" for k, v in summ["verdicts"].items() if v)
    if "valid_audits" not in summ:
        out.append(f"- (d) audit: **summary.json has the old format** (minutes_per_candidate_audit, no valid_audits), so "
                   f"valid audits, pending candidates and minutes per valid audit are not shown (its audited count "
                   f"includes candidates with no valid audit, and its minutes per candidate divide by call slots). "
                   f"{summ['calls']} calls ({summ['calls_failed']} failed), {summ['plan_minutes']} plan minutes. "
                   f"Verdicts: {verdicts}.")
    else:
        num = lambda k: "n/a" if summ[k] is None else summ[k]          # null when nothing to divide by
        out.append(f"- (d) audit: {summ['done']} candidates done: {summ['valid_audits']} with a valid audit, "
                   f"{summ['no_valid_audit']} with none after {summ['settings'].get('max_tries', '?')} tries; "
                   f"{summ['pending']} pending; selection "
                   f"{'complete' if summ['selection_complete'] else '**not complete**'}. {summ['calls']} calls "
                   f"({summ['calls_failed']} failed), {summ['plan_minutes']} plan minutes: "
                   f"**{num('minutes_per_valid_audit')} min per valid audit** ({num('minutes_per_call_slot')} per "
                   f"call slot). Verdicts: {verdicts}."
                   + (f" **Stopped: {summ['stopped']}**." if summ.get("stopped") else ""))
    out.append(f"  - **Kept {len(kept)}** (nov15 kept {len(nov_kept)}): both kept {len(kept & nov_kept)}, new "
               f"{sorted(kept - nov_kept)}, nov15's not kept {lost}.")
    for i in lost:
        o = (cands.get(str(i)) or {}).get("outcome") or {}
        out.append(f"    - m{i:04d} ({op[i]}): {o.get('verdict')}; "
                   f"{(o.get('problems') or ['-'])[0][:200]}")
    if "valid_audits" in summ:
        sel, q = summ["selected"], summ["quota"]
        if not summ["selection_complete"]:
            out.append("  - Selected: not known, the selection is not complete.")
        elif len(sel) < q:
            out.append(f"  - Selected: all {len(sel)} kept, **{q - len(sel)} short of the {q} quota** (all "
                       f"{summ['to_audit']} candidates left after the screen are done): {sel}.")
        else:
            out.append(f"  - Selected (the first {q} kept, in queue order): {sel}.")
    out.append(f"  - Without blocking_assign and reset_missing (what S6 keeps of these operators): kept {len(s6)}, "
               f"nov15 {len(nov_s6)}.")
    return out


RUNS, CYCLES = 200, 1500                              # tier_bugs.py killrate's defaults, PREREG's run length


def time_limits():
    """PREREG item 4's kill-rate time limit against nov15's rule (3 x T) on every designs_dec04 design."""
    rows, missing, dec04 = [], [], REPO / "designs_dec04"
    for d in sorted(dec04.iterdir()) if dec04.is_dir() else []:
        if (d / "diff.json").exists():
            diff = json.loads((d / "diff.json").read_text())
            rows.append((d.name, bugs.killrate_limit(diff, RUNS, CYCLES)[0],
                         bugs.killrate_limit(diff, RUNS, CYCLES, nov15_limit=True)[0]))
        elif (d / "meta.json").exists():                 # a design, but tier_bugs.py killrate needs its diff.json
            missing.append(d.name)
    none = f" **No diff.json, so no kill rate: {', '.join(missing)}.**" if missing else ""
    if not rows:
        return ["- Kill-rate time limits: no designs_dec04 design with a diff.json." + none]
    hi, eq, lo = ([r for r in rows if r[1] > r[2]], [r for r in rows if r[1] == r[2]], [r for r in rows if r[1] < r[2]])
    big = max(rows, key=lambda r: r[1])
    top = max(hi, key=lambda r: r[1] / r[2]) if hi else None
    return [f"- Kill-rate time limits on the {len(rows)} designs_dec04 designs with a diff.json ({RUNS} runs x {CYCLES} "
            f"cycles, PREREG item 4's formula against nov15's 3 x T; table in "
            f"`results/hard_ab/gate1/tests/screen/time_limits.txt`): higher on {len(hi)}"
            + (f" (up to {top[1] / top[2]:.1f}x: {top[0]} {top[1]} s against {top[2]} s)" if top else "")
            + f", equal on {len(eq)} ({', '.join(r[0] for r in eq) or '-'}), lower on {len(lo)} "
            f"({', '.join(f'{r[0]} {r[1]} against {r[2]}' for r in lo) or '-'}). A mutant that times out, and times "
            f"out again on the retry at 4x, holds one job slot for 5x the limit: up to {5 * big[1] / 3600:.1f} h "
            f"({big[0]}, {big[1]} s)." + none]


def verilator():
    p = G1 / "verilator.log"
    if not p.exists():
        return ["- Verilator: not tested"]
    t = p.read_text()
    usable = "golden under verilator: pass" in t
    reason = next((l.split("*** ")[-1] for l in t.splitlines() if "***" in l), "")
    return [f"- Verilator: **{'usable' if usable else 'not usable'}** in rtl-env ({reason or 'see log'}). "
            + ("" if usable else "PREREG item 3: every blocking_assign candidate is dropped from the tiered sets.")]


GROUPS = (("all", "all"), ("s6_kept", "S6 kept"), ("s6_dropped", "S6 dropped"), ("hard", "hard"),
          ("medium", "medium"), ("s6_kept_hard", "S6 kept hard"))


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def cents_up(x):
    """A budget rounded up to the cent (a budget rounded down can fall short of the last request)."""
    return math.ceil(x * 100 - 1e-9) / 100


def stale(est, keys):
    """Why the estimate may not describe the current files (None if every recorded input is unchanged)."""
    made = est.get("made")
    if not made:
        return "it has no record of the files it was made from"
    changed = [f for f, h in made["sha256"].items()
               if not (REPO / f).exists() or hashlib.sha256((REPO / f).read_bytes()).hexdigest() != h]
    why = [f"changed since it was made: {', '.join(changed)}"] if changed else []
    if made.get("bug_keys") is not None and sorted(made["bug_keys"]) != sorted(keys):
        why.append("it was made from other bugs")
    return "; ".join(why) or None


def dryrun():
    """The certifier dry run (PREREG "Certificates"): the bug list, then certify.py report's numbers per model."""
    p, rp = G1 / "certify_dryrun_bugs.json", G1 / "certify_dryrun" / "report.json"
    bl, rep = load(p), load(rp)
    if bl is None:
        return ["- Certifier dry run: no bug list; dry run: not run"]
    s6 = [b for b in bl if b.get("s6_kept_op")]
    tiers = lambda bs: ", ".join(f"{t} {n}" for t, n in sorted(Counter(b.get("tier") for b in bs).items()))
    lp = p.with_suffix(".log")
    out = [f"- Certifier dry-run bug list (`{p.relative_to(REPO)}`): {len(bl)} bugs ({tiers(bl)}), {len(s6)} with "
           f"operators S6 keeps ({tiers(s6)}); {sum(b.get('auditor_witness_ok') is True for b in bl)} with a working "
           f"auditor witness."
           + (f" `{lp.name}`: \"{lp.read_text().splitlines()[0]}\"" if lp.exists() and lp.read_text().strip() else "")]
    ep = G1 / "certify_dryrun_estimate.json"
    est = load(ep)
    if est:
        g, a1 = est["groups"], est["attempt1"]
        why = stale(est, [b["key"] for b in bl])
        out.append(f"- Certifier dry-run estimate (`{ep.relative_to(REPO)}`, from certify.py init and ask without --yes "
                   f"in a temporary run dir, nothing sent; likely cost = certify.py's guess of 8,000 output tokens per "
                   f"request): attempt 1 is {a1['requests']} requests, likely "
                   f"${a1['likely']:.2f} (S6-kept {g['s6_kept']['bugs']} bugs ${g['s6_kept']['likely']:.2f}, S6-dropped "
                   f"{g['s6_dropped']['bugs']} bugs ${g['s6_dropped']['likely']:.2f}), worst case ${a1['worst']:.2f}. "
                   f"Of the ${float(est['settings']['budget']):.2f} budget, ${est['left_for_attempt2']:.2f} is left "
                   f"for attempt 2 after a likely attempt 1 with no failed request; a request is sent only if its "
                   f"worst case fits ("
                   + "; ".join(f"{m} ${v['worst']:.3f}" for m, v in est["per_request"].items()) + "). Every "
                   f"dollar figure here is in guard dollars, at twice list price as dryrun.sh sets the prices, so "
                   f"the OpenAI bill is about half."
                   + (f" **The estimate is stale: {why}. Rerun dryrun_estimate.py.**" if why else ""))
        for o in est["orders"]:
            c = o["cases"]["every attempt-1 answer fails"]
            out.append(f"  - {o['order']}, if every attempt-1 answer fails (every request at its likely cost, none "
                       f"failing): sent {c['sent']} of {c['of']} ("
                       + ", ".join(f"{k} {v[0]}/{v[1]}" for k, v in c["by_group"].items())
                       + f"); a budget of ${cents_up(o['budget_for_all']):.2f} sends all {c['of']}.")
        if "attempt1_max_output_tokens" in est:
            fails = "; ".join(f"one failed {m} request: "
                              + (f"${v['spent_after_first_ask_min']:.2f}"
                                 + (f" to ${v['spent_after_first_ask_max']:.2f}"
                                    if f"{v['spent_after_first_ask_max']:.2f}" != f"{v['spent_after_first_ask_min']:.2f}"
                                    else "") + " spent after the first ask, "
                                 if "spent_after_first_ask_min" in v else "")
                              + f"{v['answered_min']}"
                              + (f" to {v['answered_max']}" if v["answered_max"] != v["answered_min"] else "")
                              + f" of {v['of']} attempt-1 units answered" for m, v in est["one_failed_request"].items())
            sc = est.get("scale")
            out.append(f"  - The margins: the ${float(est['settings']['budget']):.2f} budget sends all of attempt 1 "
                       f"if every answer has at most {est['attempt1_max_output_tokens']:,} output tokens"
                       + (f" (for scale: the {sc['answers']} suite answers in `{sc['source']}` had {sc['mean']:,} on "
                          f"average, at most {sc['max']:,})" if sc else "")
                       + "; the limit is on the total cost, so a longer answer fits if others are shorter"
                       + f"; {fails} (a failed request is billed at its worst case, and its retry is sent only if that "
                       f"fits); every request at its worst case needs "
                       f"${cents_up(est['worst_case_budget_for_all']):.2f}.")
    run = rp.parent
    if rep is None and not ((run / "config.json").exists() or (run / "ledger.jsonl").exists()):
        return out + ["- Certifier dry run: not run"]
    import certify                                   # noqa: E402  only here: the ledger and the checks of the run
    spent, done, sent = certify.Ledger(run).state()
    checked = certify.checks_by_unit(run)
    if rep is None:                                  # started, but stopped (or still running) before certify.py report
        config = load(run / "config.json") or {}
        lg = G1 / "certify_dryrun.log"
        last = lg.read_text().strip().splitlines()[-1] if lg.exists() and lg.read_text().strip() else ""
        out.append(f"- Certifier dry run (`{run.relative_to(REPO)}`): **started, not finished: no report.json** "
                   f"(dryrun.sh stopped, or is still running). ${spent:.4f} spent"
                   + (f" of ${float(config['budget']):.2f}" if "budget" in config else "")
                   + " (from the ledger; a request that never finished counts at its worst case)."
                   + (f" Last log line: \"{last}\"" if last else ""))
        models = list(config.get("models", {})) or sorted({u.split("|")[0] for u in set(done) | set(sent)})
        for m in models:
            mine = [u for u in set(done) | set(sent) if u.startswith(m + "|")]
            answered = sum(any(r["status"] == "answered" for r in done.get(u, [])) for u in mine)
            unchecked = sum(any(r["status"] == "answered" for r in done.get(u, [])) and u not in checked for u in mine)
            unfinished = sum(sent[u] - len(done.get(u, [])) for u in mine if sent[u] > len(done.get(u, [])))
            ok = sum(1 for u in mine if checked.get(u, {}).get("ok"))
            out.append(f"  - `{m}`: {plural(sum(sent[u] for u in mine), 'request', 'requests')} sent, "
                       f"{plural(answered, 'unit', 'units')} answered, "
                       f"{sum(u in checked for u in mine)} checked ({ok} certified)"
                       + (f"; **{plural(unchecked, 'answered witness was', 'answered witnesses were')} never "
                          f"checked**" if unchecked else "")
                       + (f"; **{plural(unfinished, 'request', 'requests')} never finished (counted at the worst "
                          f"case)**" if unfinished else "") + ".")
        return out
    out.append(f"- Certifier dry run (`{rp.relative_to(REPO)}`): ${rep['spent']:.4f} spent of ${rep['budget']:.2f}. "
               f"Certified/bugs per model:")
    for m, d in rep["models"].items():
        g = d.get("groups")
        counts = (", ".join(f"{label} {g[k]['certified']}/{g[k]['bugs']}" if k in g else f"{label} -"
                            for k, label in GROUPS) if g else "report.json has no groups (old format)")
        mine = [u for u in set(done) | set(sent) if u.startswith(m + "|")]
        unchecked = sum(any(r["status"] == "answered" for r in done[u]) and u not in checked for u in mine)
        unfinished = sum(sent[u] - len(done[u]) for u in mine if sent[u] > len(done[u]))
        n, tok = d.get("requests") or 0, d.get("output_tokens_mean")
        out.append(f"  - `{m}`: {counts}; {n} requests ({d.get('errors', '?')} failed), cost ${d['cost']:.4f}"
                   + (f" (${d['cost'] / n:.4f} per request), " if n else ", ")
                   + (f"{tok:,} output tokens per answer on average, " if isinstance(tok, (int, float)) else "")
                   + f"{d.get('hit_token_limit', '?')} at the output limit."
                   + (f" **Incomplete: {plural(unchecked, 'answered witness was', 'answered witnesses were')} never "
                      f"checked, so the certified counts are low.**" if unchecked else "")
                   + (f" **{plural(unfinished, 'request', 'requests')} never finished (billed at the worst case).**"
                      if unfinished else ""))
    listed, reported = {b["key"] for b in bl}, set(next(iter(rep["models"].values()), {}).get("bugs", {}))
    if listed != reported:
        out.append(f"  - **The report's bugs are not the bug list's**: {len(reported - listed)} only in report.json, "
                   f"{len(listed - reported)} only in `{p.name}`.")
    return out


def main():
    print("# hard_ab GATE 1: bug-set tooling checks\n")
    for part in (check_a(), check_b(), check_c(), check_d(), time_limits(), verilator(), dryrun()):
        print("\n".join(part))


if __name__ == "__main__":
    main()
