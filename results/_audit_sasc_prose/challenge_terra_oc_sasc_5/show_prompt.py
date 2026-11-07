"""Rebuild the exact prompt of oc_sasc#5 (run testgen_openai-gpt-6.1-terra_20261107-0815) and print it,
so the header/skeleton/rules can be checked for any statement about bit timing.
Run in the container (imports repo code only; no model-written code):
    python3 results/_audit_sasc_prose/challenge_terra_oc_sasc_5/show_prompt.py
"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import run_testgen as rt  # noqa: E402

run = ROOT / "results" / "testgen_openai-gpt-6.1-terra_20261107-0815"
config = json.loads((run / "config.json").read_text())
ans = [json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()]
a = [x for x in ans if x["task_id"] == "oc_sasc#5"][0]
meta, prompt = rt.build_prompt((a["task_id"], ROOT / "tasks" / a["prompt_task"]), config)
print(prompt)
