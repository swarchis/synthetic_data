"""Add the SPI (gen_r2_opus) scenario deselect_after_reset to scenarios/gen_r2_opus.json, to every kept gen_r2_opus
task's hidden task.json, and to the red-team and canary dev tasks. Prints what it changed. Idempotent."""
import json, sys
from pathlib import Path
SUITE = Path("/Users/swarchisk./Downloads/rtl-env/suites/timing")
sc = json.loads(Path(sys.argv[1]).read_text())
NOTE = (" deselect_after_reset (added 2026-12-01, grader 0.2.2): short read commands (opcode only, LEN 0) issued back "
        "to back at DIV 63 with CSD 15 (minimum deselect 1024 cycles), and rare reset pulses between two clock edges "
        "(subcycle_rate 0.0007). The spec says a command's first frame begins at L + 1 if no frame has ended since "
        "reset; a deselect timer that resets only on a clock edge keeps counting through such a pulse and delays the "
        "next frame (cs_n_o falls late): catches red-team control sim_syncrst.")
f = SUITE / "scenarios" / "gen_r2_opus.json"
d = json.loads(f.read_text())
if sc["name"] not in [s["name"] for s in d["scenarios"]]:
    d["scenarios"].append(sc)
    d["note"] = d["note"].rstrip() + NOTE
    f.write_text(json.dumps(d, indent=1) + "\n")
    print("added to", f)
dropped = json.loads((SUITE / "tasks" / "dropped.json").read_text())
targets = [t / "hidden" / "task.json" for t in sorted((SUITE / "tasks").glob("tm_*"))
           if t.name not in dropped and json.loads((t / "hidden" / "task.json").read_text())["design"] == "gen_r2_opus"]
targets += [SUITE / "tasks_dev" / "redteam_spi" / "task.json", SUITE / "tasks_dev" / "canary_spi" / "task.json"]
for p in targets:
    t = json.loads(p.read_text())
    scs = t["function"].setdefault("scenarios", [])
    if sc["name"] in [s["name"] for s in scs]:
        continue
    scs.append(sc)
    p.write_text(json.dumps(t, indent=1) + "\n")
    print("added to", p.relative_to(SUITE))
