"""Add the timer (gen_r3_opus) scenario deadtime_after_reset to scenarios/gen_r3_opus.json and to every kept
gen_r3_opus task's hidden task.json. Prints what it changed. Idempotent."""
import json, sys
from pathlib import Path
SUITE = Path("/Users/swarchisk./Downloads/rtl-env/suites/timing")
sc = json.loads(Path(sys.argv[1]).read_text())
NOTE = (" deadtime_after_reset (added 2026-12-01, grader 0.2.2, from the 0.2.2 code review): channel 0 in PWM mode 1 "
        "with complementary output and the maximum dead time (BDTR MOE=1 DTG=255, CTRL2 PAIR0, CCER all outputs on, "
        "ARR 511, CCR0 256, CEN), read-only bus traffic, and reset pulses between two clock edges (subcycle_rate "
        "0.002); every pulse replays the init writes. The spec makes PRESETn asynchronous; a dead-time block that "
        "resets only on a clock edge keeps its count through a pulse, and pwm_o[1] differs for a few cycles: catches "
        "the gen_r3_opus mutant whose dead-time block resets on a clock edge (mutation study m05_L955), which scored 1 "
        "on tm_timer_easy_50b3a6ef without it.")
f = SUITE / "scenarios" / "gen_r3_opus.json"
d = json.loads(f.read_text())
if sc["name"] not in [s["name"] for s in d["scenarios"]]:
    d["scenarios"].append(sc)
    d["note"] = d["note"].rstrip() + NOTE
    f.write_text(json.dumps(d, indent=1) + "\n")
    print("added to", f)
dropped = json.loads((SUITE / "tasks" / "dropped.json").read_text())
targets = [t / "hidden" / "task.json" for t in sorted((SUITE / "tasks").glob("tm_*"))
           if t.name not in dropped and json.loads((t / "hidden" / "task.json").read_text())["design"] == "gen_r3_opus"]
for p in targets:
    t = json.loads(p.read_text())
    scs = t["function"].setdefault("scenarios", [])
    if sc["name"] in [s["name"] for s in scs]:
        continue
    scs.append(sc)
    p.write_text(json.dumps(t, indent=1) + "\n")
    print("added to", p.relative_to(SUITE))
