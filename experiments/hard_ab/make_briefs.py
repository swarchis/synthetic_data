#!/usr/bin/env python3
"""hard_ab step 1: the 8 generator briefs, extracted from the prompt draft so nothing is retyped by hand.

    python3 experiments/hard_ab/make_briefs.py      -> experiments/hard_ab/briefs.json

Source: reports/Hard design generator prompt draft.md, Part 1, Examples 1 to 4 (one paragraph after each heading).
Arm A gets the product paragraph only: the brief up to "Mechanisms:" (generate_prompt.md). Arm B gets the whole
brief (prompts/hard_v2.md). Rounds alternate arms so the runner's launch order interleaves them.

One logged change to the draft (PREREG.md, "Deviations"): the watchdog paragraph names no pins, while the other three
do and both prompts expect the brief to name them. ADDED puts the pin sentence, in the timer brief's style, before
"Mechanisms:", so both arms get it.
"""

import hashlib
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DRAFT = REPO / "reports" / "Hard design generator prompt draft.md"
OUT = Path(__file__).resolve().parent / "briefs.json"

# Example number in the draft -> product key, top module (from the plan), pins (from the draft's heading)
PRODUCTS = [
    (1, "spi_tgt", "gen_spi_tgt", "SPI target"),
    (2, "lin", "gen_lin", "LIN responder"),
    (3, "wdt", "gen_wdt", "windowed watchdog"),
    (4, "timer", "gen_timer", "general-purpose timer (control)"),
]
PROMPTS = {"A": None, "B": "prompts/hard_v2.md"}     # None = the runner's default, generate_prompt.md
ADDED = {3: "Pins: `rst_req_o`, `freeze_i`, `IRQ`."}  # example number -> sentence added before " Mechanisms:"
FIRST_ROUND = 8


def main():
    text = DRAFT.read_text()
    rounds, rnd = [], FIRST_ROUND
    for n, key, top, name in PRODUCTS:
        m = re.search(rf"^### Example {n} \([^)]*\): [^\n]*?Pins `([^`]+)`[^\n]*\n\n(.+?)\n", text, re.M)
        if not m:
            raise SystemExit(f"Example {n} not found in {DRAFT}")
        pins, full = m.group(1), m.group(2).strip()
        if full.count(" Mechanisms:") != 1:
            raise SystemExit(f"Example {n}: expected exactly one ' Mechanisms:'")
        if n in ADDED:
            full = full.replace(" Mechanisms:", f" {ADDED[n]} Mechanisms:")
        product = full.split(" Mechanisms:")[0].strip()
        for arm, brief in (("A", product), ("B", full)):
            r = {"round": rnd, "product": key, "name": name, "arm": arm, "top": top, "pins": pins,
                 "prompt": PROMPTS[arm], "brief": brief, "added_to_draft": ADDED.get(n),
                 "seeds": [f"gen_r{rnd}_opus", f"gen_r{rnd}_fable"],
                 "brief_sha256": hashlib.sha256(brief.encode()).hexdigest()}
            rounds.append(r)
            rnd += 1
    OUT.write_text(json.dumps({"source": str(DRAFT.relative_to(REPO)),
                               "source_sha256": hashlib.sha256(DRAFT.read_bytes()).hexdigest(),
                               "rounds": rounds}, indent=1) + "\n")
    for r in rounds:
        print(f"round {r['round']:>2} {r['arm']} {r['top']:<12} {r['pins']:<62} {len(r['brief']):>5} chars "
              f"{r['prompt'] or 'generate_prompt.md'}")
    print(f"wrote {OUT.relative_to(REPO)}")


if __name__ == "__main__":
    main()
