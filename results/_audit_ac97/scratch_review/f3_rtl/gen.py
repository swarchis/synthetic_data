"""Build a hidden-checker work dir exactly like scripts/diffcheck.diff_check does (golden as both
dut and ref, tag "" so instance names are u_dut / u_ref), with a short run for probing."""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path("/work")
sys.path.insert(0, str(ROOT / "scripts"))
from diffcheck import rename_modules, wrapper  # noqa: E402
from grade import interface  # noqa: E402

out = Path(__file__).resolve().parent / "chk"
out.mkdir(exist_ok=True)
golden = (ROOT / "designs/oc_ac97/ac97_top.v").read_text()
cfg = json.loads((ROOT / "designs/oc_ac97/diff.json").read_text())
top = cfg["top"]
ports, _ = interface(golden)[top]
cfg["inputs"] = [n for n, (d, _) in ports.items() if d == "input"]
cfg["outputs"] = [n for n, (d, _) in ports.items() if d == "output"]
cfg["inputs_rules"] = cfg.get("rules", {})
cfg["cycles"] = int(sys.argv[1]) if len(sys.argv) > 1 else 80
cfg["runs"] = 1
(out / "design.v").write_text(golden)
(out / "ref.v").write_text(rename_modules(golden, "__ref"))
(out / "diff_top.v").write_text(wrapper(golden, top, "__ref", ""))
(out / "diff_run.json").write_text(json.dumps(cfg))
for f in ("diff_test.py", "drivers.py"):
    shutil.copy(ROOT / "scripts" / f, out)
print("inputs order:", cfg["inputs"])
print("wrote", out)
