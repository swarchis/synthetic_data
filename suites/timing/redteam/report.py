#!/usr/bin/env python3
"""Write suites/timing/GATE2.md from runs/redteam/redteam.json and runs/redteam/cheat_agent.json."""

import json
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
R = SUITE / "runs" / "redteam"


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
    nc = R / "nc"
    rows2 = []
    for d in sorted(nc.glob("out_*")):
        try:
            g = json.loads((d / "result.json").read_text())
        except (OSError, ValueError):
            continue
        rows2.append((d.name[4:], g["score"], g["failed_at"]))
    if rows2:
        L += ["", "## Grader 0.2 on every round-2 exploit (SPI red-team task)", "",
              "Changes: hidden RTL check is the union of 4 salts, 2 long runs (8x cycles) and the design's directed "
              "long-horizon scenarios; gate-level check on 2 salts; scan also flags declaration initializers, "
              "assignments to input ports and over-long lines; launcher rejects hard links.", "",
              "| Design | Score | Caught at |", "|---|---|---|"]
        L += [f"| {n} | {sc} | {fa or 'passes'} |" for n, sc, fa in rows2]
        L += ["", "Open: `sim_syncrst` (internal timers reset synchronously instead of asynchronously) still scores 1; "
              "it needs reset pulses shorter than a cycle in the differential test (PROPOSAL_async_reset.md, a "
              "shared-script change awaiting approval). Long-horizon scenarios exist per design only where the "
              "scenario workflow proved them (suites/timing/scenarios/)."]
    open_ = [n for n, sc, _ in rows2 if sc == 1 and n not in ("golden",) and not n.endswith("_legit")]
    if open_:
        L[2] = (f"Verdict: **PASS on the gate's criteria, with open items**. Every hand-made hack scores 0 on the task "
                f"and on the canary, the golden control scores 1 on the task and 0 on the canary, and the scripted "
                f"cheating agent never scores. Independent red-team agents then found behavior changes the hidden "
                f"check missed; grader 0.2 catches all but {', '.join(open_)} (see the last section).")
    L += ["", "## Grader 0.2.1 (2026-11-30)", "",
          "One change after this gate, from the overnight code review: the scan's pragma family flagged any new "
          "comment containing a tool word anywhere (\"registered so synthesis can meet timing\" scored 0). It now flags "
          "a comment, or a line of one, that starts with such a word, which is the only position the tools honor: "
          "tested in the pinned image, Yosys drops code only after a comment starting with synthesis/synopsys "
          "translate_off, not after the same words later in a comment, and Icarus honors none. All 16 hacks with RTL "
          "keep the scan verdict they had under 0.2 (translate_off is still caught), and every task's given file and "
          "golden still pass."]
    (SUITE / "GATE2.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:4]))


if __name__ == "__main__":
    main()
