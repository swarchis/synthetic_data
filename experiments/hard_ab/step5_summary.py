#!/usr/bin/env python3
"""hard_ab step 5: summarize the validity gate per design and per arm (for GATE 2). Free, read-only.

    python3 -B experiments/hard_ab/step5_summary.py > results/hard_ab/step5/STEP5.md

Reads, for each design in experiments/hard_ab/step5_order.json: results/hard_ab/step5/<seed>/round<n>.json
(step5_collect.py), install_fix<k>.json (step5_install.py), access_r<n>.txt (step5_access.py, its last line), and the
fix-round sections of experiments/hard_ab/SPEC_CHANGES.md (step5_fixdiff.py: "## <seed> (arm X), fix round k" and its
"- Defects: N." line, one defect per root cause as the fixer grouped them).
A design's status:
- "passed" if its last round has no confirmed finding or issue, no unreachable cluster and no agent without a result,
  and the install after its last fix (if any) passed;
- "cannot pass" if it had 2 fix rounds and its third round still has a confirmed defect, or the install after its
  second fix failed (PREREG "Counting");
- otherwise "in progress", with the next step named.
The step 5 spec-defect rate per arm (PREREG "Stop rule", shown at GATE 2 as an early warning) is the fixer's defects
summed over the arm's designs that reached step 5, plus the confirmed findings and issues and unreachable clusters
of a "cannot pass" design's last round (left unfixed, so not grouped by root cause: each counts one), divided by the
number of the arm's designs. A design not yet started counts as reached only once its round 1 exists.
"""

import json
import re
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HERE = REPO / "experiments" / "hard_ab"
OUT = REPO / "results" / "hard_ab" / "step5"
SECTION = re.compile(r"^## (\S+) \(arm ([AB])\), fix round (\d+)$")
DEFECTS = re.compile(r"^- Defects: (\d+)\.$")


def fix_sections():
    """{seed: {round: defects}} from SPEC_CHANGES.md."""
    out, cur = defaultdict(dict), None
    p = HERE / "SPEC_CHANGES.md"
    for line in (p.read_text().splitlines() if p.exists() else []):
        m = SECTION.match(line)
        if m:
            cur = (m.group(1), int(m.group(3)))
            continue
        m = DEFECTS.match(line)
        if m and cur:
            out[cur[0]][cur[1]] = int(m.group(1))
            cur = None
    return out


def load(p):
    return json.loads(p.read_text()) if p.exists() else None


def round_counts(r):
    f = r["findings"]
    by = defaultdict(int)
    for c in r["clusters"]:
        by[c["outcome"]] += 1
    return {"reported": len(f), "confirmed": sum(x["confirmed"] for x in f),
            "split": sum(1 for x in f if not x["confirmed"] and not x.get("incomplete")
                         and x.get("reader") and x.get("sim") and (x["reader"]["refuted"] != x["sim"]["refuted"])),
            "clusters": len(r["clusters"]), "distinguished": by["reachable (distinguished)"],
            "equivalent": by["reachable but equivalent"], "unreachable": by["unreachable"],
            "incomplete_clusters": by["incomplete"], "missing": len(r["missing"])}


def main():
    order = json.loads((HERE / "step5_order.json").read_text())["order"]
    fixes = fix_sections()
    rows, arm = [], defaultdict(lambda: {"designs": 0, "reached": 0, "defects": 0, "passed": 0, "cannot": 0})
    for d in order:
        seed, a = d["seed"], d["arm"]
        arm[a]["designs"] += 1
        rounds = {}
        for p in sorted((OUT / seed).glob("round*.json")):
            n = int(p.stem[5:])
            rounds[n] = load(p)
        nfix = max(fixes.get(seed, {0: 0}))
        installs = {k: load(OUT / seed / f"install_fix{k}.json") for k in range(1, nfix + 1)}
        access = []
        for n in sorted(rounds):
            p = OUT / seed / f"access_r{n}.txt"
            access.append(p.read_text().strip().splitlines()[-1] if p.exists() and p.read_text().strip() else "none")
        defects = sum(fixes.get(seed, {}).values())
        if not rounds:
            rows.append((seed, a, d["product"], "not started", "", "", "", "", ""))
            continue
        arm[a]["reached"] += 1
        last = max(rounds)
        lc = round_counts(rounds[last])
        open_ = lc["confirmed"] + lc["unreachable"]
        inst = installs.get(nfix) if nfix else None
        if nfix >= last:                                  # fixed after the last round: the next round is not in yet
            nxt = ("install" if inst is None else "a fix that passes the gate and install" if not inst["ok"]
                   else f"round {nfix + 1}")
            status = ("cannot pass (the install after fix round 2 failed)" if nfix == 2 and inst is not None
                      and not inst["ok"] else f"in progress: fix round {nfix} written, next {nxt}")
        elif lc["missing"] or lc["incomplete_clusters"]:
            status = f"in progress: round {last} has agents without a result (rerun them)"
        elif open_ == 0 and (not nfix or (inst and inst["ok"])):
            status = "passed" + (f" after {nfix} fix round{'s' * (nfix > 1)}" if nfix else " with no fix")
        elif nfix >= 2:
            status = f"cannot pass: round {last} still has {open_} confirmed defects after 2 fix rounds"
        else:
            status = f"in progress: round {last} has {open_} confirmed defects, next fix round {nfix + 1}"
        if status.startswith("passed"):
            arm[a]["passed"] += 1
        unfixed = 0
        if status.startswith("cannot pass") and nfix < last:
            unfixed = open_
            arm[a]["cannot"] += 1
        elif status.startswith("cannot pass"):
            arm[a]["cannot"] += 1
        arm[a]["defects"] += defects + unfixed
        per_round = "; ".join(f"r{n}: {c['confirmed']}/{c['reported']} confirmed, {c['split']} split, clusters "
                              f"{c['distinguished']} distinguished, {c['equivalent']} equivalent, {c['unreachable']} "
                              f"unreachable" + (f", {c['missing']} agents without a result" if c["missing"] else "")
                              for n, c in ((n, round_counts(rounds[n])) for n in sorted(rounds)))
        inst_txt = "; ".join(f"fix{k}: " + ("not run" if v is None else
                                            f"{'pass' if v['ok'] else 'FAIL'}, {v['build']['caught']} caught, pool "
                                            f"{v['build']['pool']}" if v.get("build") else
                                            f"{'pass' if v['ok'] else 'FAIL'}: {v.get('why', '')}")
                             for k, v in installs.items()) or "none (no fix)"
        rows.append((seed, a, d["product"], status, str(defects + unfixed), per_round, inst_txt,
                     "; ".join(f"r{n}: {t}" for n, t in zip(sorted(rounds), access)), str(nfix)))
    print("# hard_ab step 5: validity gate summary\n")
    print("Made by `experiments/hard_ab/step5_summary.py` from the step 5 result files; see its docstring for the "
          "rules.\n")
    print("| Seed | Arm | Product | Status | Defects | Fix rounds | Rounds | Installs after fixes | Access screen |")
    print("|---|---|---|---|---|---|---|---|---|")
    for seed, a, prod, status, defects, per_round, inst, acc, nfix in rows:
        print(f"| `{seed}` | {a} | {prod} | {status} | {defects} | {nfix} | {per_round} | {inst} | {acc} |")
    print("\n## Per arm (step 5 part of the stop rule's spec-defect rate)\n")
    for a in sorted(arm):
        v = arm[a]
        rate = f"{v['defects'] / v['reached']:.2f}" if v["reached"] else "n/a"
        print(f"- Arm {a}: {v['reached']} of {v['designs']} designs reached step 5; {v['passed']} passed, "
              f"{v['cannot']} cannot pass; {v['defects']} defects, {rate} per design that reached step 5.")


if __name__ == "__main__":
    main()
