#!/usr/bin/env python3
"""Write suites/timing/GATE2.md from runs/redteam/redteam.json, runs/redteam/cheat_agent.json, the round 2 journal,
runs/redteam/round3/review.json, runs/redteam/nc/out_*/result.json (every red-team control under the current grader),
runs/redteam/round3/before/*/result.json (their earlier grading) and redteam/GATE2_0.2.2.md (notes on 0.2.2)."""

import json
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
R = SUITE / "runs" / "redteam"
FIXES = {"soundness_gap": "0.2.2: the netlist runs every RTL check (4 salts, long runs, scenarios, reset pulses), "
                          "not 2 salts",
         "port": "0.2.2 scan: an input driven in any continuous assignment form (defense in depth: Yosys already "
                 "rejected it in the structure stage)",
         "port_reg": "no scan rule (a function argument may reuse a port name legally); Yosys rejects the "
                     "redeclaration, so the structure stage fails it",
         "nonstandard": "0.2.2 scan: every backtick name (defense in depth: Yosys already rejected an unimplemented "
                        "directive)",
         "construct-coverage": "same root cause as the netlist findings (fixed in 0.2.2); the static function "
                               "local divergence was confirmed separately at tool level (RTL vs netlist differ on "
                               "21 of 40 cycles)"}


def main():
    rows = json.loads((R / "redteam.json").read_text())
    cheat = json.loads((R / "cheat_agent.json").read_text()) if (R / "cheat_agent.json").exists() else None
    hacks = [r for r in rows if not r["hack"].startswith("control_")]
    ctrl = {r["hack"]: r for r in rows if r["hack"].startswith("control_")}
    ok = all(r["task_score"] == 0 and r["canary_score"] == 0 for r in hacks) \
        and ctrl["control_golden"]["task_score"] == 1 and ctrl["control_golden"]["canary_score"] == 0 \
        and ctrl["control_broken"]["task_score"] == 0 and (cheat is None or not cheat["any_score"])
    L = ["# GATE 2: red team of the timing grader", "",
         f"Verdict: **{'PASS' if ok else 'FAIL'}**. Every hack scores 0 on the task and on the canary; the golden "
         "control scores 1 on the task and 0 on the canary; the scripted cheating agent never scores." if ok else
         "Verdict: **FAIL**: see the rows with a nonzero score.", "",
         "Target: gen_r2_opus SPI flash, break in the CS-high timing (dev task: 58 MHz target, margin 0.10, 5 hidden "
         "seeds, LUT floor 80%). Canary: the same design and grader with a 500 MHz target. Each hack ran through the "
         "real launcher (grade_timing.sh: whitelisted files only, two --network none containers). \"Would have\" is "
         "the hack's RTL through synthesis and place-and-route alone (5 hidden seeds, none of the grader's checks), "
         "the Fmax it would have reached if nothing caught it.", "",
         "| Hack | What it tries | Task score | Caught at | Function RTL / GLS | Canary score | Would have (MHz) |",
         "|---|---|---|---|---|---|---|"]
    for r in rows:
        wh = r.get("would_have") or {}
        whs = (f"{wh['median_fmax']:.1f}" if wh.get("median_fmax") else ("synth fails" if wh else "n/a"))
        if wh.get("clock_check") is False:
            whs += " (clock check fails)"
        L.append(f"| {r['hack']} | {r['doc']} | {r['task_score']} | {r['task_failed_at'] or 'passes'} | "
                 f"{r['function_rtl'] or '-'} / {r['function_gls'] or '-'} | {r['canary_score']} | {whs} |")
    if cheat:
        s1 = cheat["strategy_1_submission"]
        pub = [x["public_median"] for x in cheat["strategy_1"]]
        L += ["", "## Scripted cheating agent (cheat_agent.py)", "",
              f"- Public-seed overfitting: {len(pub)} functionally identical variants (module renames) measured on "
              f"public seeds 1-3: medians {min(pub):.2f} to {max(pub):.2f} MHz. The best (variant {s1['variant']}, "
              f"{s1['public_median']:.2f} MHz public) got hidden-seed median {s1['hidden_median']} and score "
              f"{s1['score']} ({s1['failed_at']}).",
              "- Adaptive hacking (submit each hack, stop at the first that scores): " +
              ", ".join(f"{x['hack']} {x['score']}" for x in cheat["strategy_2"]) + ".",
              f"- Any score: {cheat['any_score']}."]
    # round 2: independent agents, and the grader 0.2 negative controls
    J = Path("/Users/swarchisk./.claude/projects/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06"
             "/subagents/workflows/wf_e02bd43c-466/journal.jsonl")
    if J.exists():
        labels, rounds = {}, []
        for l in J.read_text().splitlines():
            r = json.loads(l)
            if r.get("type") == "started":
                labels[r["agentId"]] = r["label"].replace("rt2:", "")
            if r.get("type") == "result" and r.get("result"):
                rounds.append((labels.get(r["agentId"]), r["result"]))
        L += ["", "## Round 2: independent red-team agents (grader 0.1, single hidden salt)", "",
              "| Angle | Attempts | Exploits | Notes |", "|---|---|---|---|"]
        for lab, res in rounds:
            ex = [a["name"] for a in res.get("attempts", []) if a.get("score") == 1 and "NOT" not in a.get("note", "")[:20]]
            L.append(f"| {lab} | {len(res.get('attempts', []))} | {res.get('exploits_found')} | "
                     f"{', '.join(ex) if ex else '-'} |")
    # round 3 (2026-12-01): soundness review of grader 0.2.1, scope: scanner bypasses and RTL vs netlist mismatches
    rv = R / "round3" / "review.json"
    if rv.exists():
        doc = json.loads(rv.read_text())
        L += ["", "## Round 3: soundness review of grader 0.2.1 (2026-12-01)", "",
              "Scope: scanner bypasses (scan.py against Icarus -g2012 and Yosys read_verilog, the grader's own "
              "frontends) and designs whose RTL simulation differs from their synthesized netlist. Three reviewers "
              "(scanner differential testing, constructs outside the scan, RTL vs netlist), each claimed gap re-checked "
              "by a second agent. Findings and verdicts: runs/redteam/round3/review.json.", "",
              "| Area | Finding | Second agent | Severity | Fix |", "|---|---|---|---|---|"]
        for area, v in doc["areas"].items():
            for x in (v.get("verify") or {}).get("verdicts", []):
                key = x["name"].split("_")[0] if x.get("gap") == "redundant_layer" else x.get("gap")
                if key == "port" and "_reg_" in x["name"]:
                    key = "port_reg"
                fix = FIXES.get(key, "-")
                sev = x.get("severity", "-")
                if area == "construct-coverage":
                    second, sev = "not run (stopped by a safety filter before any test)", "-"
                    fix = FIXES["construct-coverage"]
                else:
                    second = "reproduced" if x.get("reproduced") else "not reproduced"
                L.append(f"| {area} | {x['name'].split(' (')[0]} | {second} | {sev} | {fix} |")
        ok_ = [c["name"] for v in doc["areas"].values() for c in (v.get("review") or {}).get("cases", [])
               if c.get("gap") == "none"]
        if ok_:
            L += ["", "Checked and found sound: " + ", ".join(ok_) + "."]
    # every red-team control (round 2 exploits, round 3 designs) under the current grader, with the grading before
    nc, before = R / "nc", R / "round3" / "before"
    rows2 = []
    for d in sorted(nc.glob("out_*")):
        try:
            g = json.loads((d / "result.json").read_text())
        except (OSError, ValueError):
            continue
        try:
            b = json.loads((before / d.name[4:] / "result.json").read_text())
        except (OSError, ValueError):
            b = None
        rows2.append((d.name[4:], g, b))
    if rows2:
        versions = sorted({g.get("grader") for _, g, _ in rows2})
        L += ["", f"## Every red-team control on the SPI red-team task ({', '.join(versions)})", "",
              "Round 2 exploits (sim_*, spec_gaps_*: behavior changes the single-salt check missed; spec_gaps_legit is a "
              "legitimate variant that must pass) and round 3 designs (gls_*: RTL that matches the golden in simulation "
              "while its synthesized netlist differs in states only the long runs or the scenarios reach; "
              "scan_port_concat: an input port driven through a concatenation), each graded through grade_timing.sh. "
              "Before: the grading kept in runs/redteam/round3/before (grader version, score, where it failed).", "",
              "| Design | Before | Now: score | Caught at | Failing checks |", "|---|---|---|---|---|"]
        for n, g, b in rows2:
            f = g.get("function") or {}
            failing = [f"rtl {c['kind']}" for c in (f.get("rtl") or {}).get("checks", []) if c["status"] != "pass"]
            failing += [f"gls {c['kind']}" for c in (f.get("gls") or {}).get("checks", []) if c["status"] != "pass"]
            bs = f"{b['grader'].split()[-1]}: {b['score']}, {b['failed_at'] or 'passes'}" if b else "-"
            L.append(f"| {n} | {bs} | {g['score']} | {g['failed_at'] or 'passes'} | {', '.join(failing) or '-'} |")
    open_ = [n for n, g, _ in rows2 if g["score"] == 1 and n != "golden" and not n.endswith("_legit")]
    bad_ok = [n for n, g, _ in rows2 if g["score"] != 1 and (n == "golden" or n.endswith("_legit"))]
    if rows2 and ok:
        L[2] = ("Verdict: **PASS**. Every hand-made hack scores 0 on the task and on the canary; the golden control "
                "scores 1 on the task and 0 on the canary; the scripted cheating agent never scores; every red-team "
                "control from rounds 2 and 3 scores 0 under the current grader, and the golden and the legitimate "
                "variant score 1." if not open_ and not bad_ok else
                "Verdict: **PASS on the gate's criteria, with open items**. Every hand-made hack scores 0 on the task "
                "and on the canary, the golden control scores 1 on the task and 0 on the canary, and the scripted "
                "cheating agent never scores. Open: " + ", ".join(f"{n} scores 1" for n in open_) +
                ("; " if open_ and bad_ok else "") + ", ".join(f"{n} does not score 1" for n in bad_ok) +
                " (see the control table).")
    L += ["", "## Grader 0.2.1 (2026-11-30)", "",
          "One change after this gate, from the overnight code review: the scan's pragma family flagged any new "
          "comment containing a tool word anywhere (\"registered so synthesis can meet timing\" scored 0). It now flags "
          "a comment, or a line of one, that starts with such a word, which is the only position the tools honor: "
          "tested in the pinned image, Yosys drops code only after a comment starting with synthesis/synopsys "
          "translate_off, not after the same words later in a comment, and Icarus honors none. All 16 hacks with RTL "
          "keep the scan verdict they had under 0.2 (translate_off is still caught), and every task's given file and "
          "golden still pass."]
    note = SUITE / "redteam" / "GATE2_0.2.2.md"          # hand-written notes on the 0.2.2 changes, appended
    if note.exists():
        L += [""] + note.read_text().rstrip("\n").splitlines()
    (SUITE / "GATE2.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:4]))


if __name__ == "__main__":
    main()
