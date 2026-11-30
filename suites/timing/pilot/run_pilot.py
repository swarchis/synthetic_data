#!/usr/bin/env python3
"""Step 8 pilot: one OpenAI model as an agent on timing-closure tasks. Runs inside rtl-env-eda; the API key
comes from docker's --env-file (this script never reads .env):

    docker run --rm --env-file .env -v "$(pwd)":/work -w /work rtl-env-eda \\
        python3 suites/timing/pilot/run_pilot.py --model gpt-6.1-terra --price-in 2 --price-out 10 \\
        --budget 45 --tasks-file suites/timing/pilot/pilot_tasks.txt --max-steps 20 [--estimate] [--yes]

Nothing is sent without --yes; --estimate prints a cost estimate and exits.

Spending safeguards (shared Budget from scripts/llm.py): every request reserves its worst case before it is sent
(the whole conversation so far plus the new tool output at 2 chars/token plus a full --max-output answer, cached
input counted at full price); a request that does not fit stops the episode; no episode starts once the budget is
reached; a failed request is charged at its worst case; 3 failed episodes in a row stop the run. Every reservation
and every settled cost is appended (and fsynced) to spend.jsonl before and after the request, so --resume counts
requests of a killed process at their worst case and the hard budget holds across restarts.

Isolation: at start the API key and every other secret-looking variable (KEY, TOKEN, SECRET, PASSWORD) are
removed from the process environment, so tool programs (yosys, nextpnr, Icarus) never inherit them; the key
is kept only in memory for the HTTP requests. The tools also refuse to run a design the grader's scan rejects.

Writes suites/timing/runs/pilot/<run>/: config.json, spend.jsonl, episodes.jsonl (cost, tokens, transcript,
final design). Grading happens afterwards on the host: suites/timing/pilot/grade_pilot.py <run dir>.
"""

import argparse
import json
import math
import os
import re
import sys
import threading
import time
import urllib.error
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(HERE))
from llm import OPENAI_URL, Budget, RequestFailed, post  # noqa: E402
from timing_env import TOOLS, TimingEnv  # noqa: E402

PROMPT_VERSION = "timing-agent-v3"  # v2: public target, tools-vs-scripts note, RTL-line path report; v3: SYSTEM on every request
MAX_TEXT_TURNS = 2
RETRIES = 2                          # extra attempts for a transient API failure (429, 5xx, timeout, connection)
SYSTEM = ("You are an expert FPGA design engineer doing timing closure on an iCE40 HX8K design through tools. Make "
          "one tool call per turn. Use run_flow to find the critical path, read the RTL around it, restructure the "
          "logic so the path gets shorter without changing behavior at any port on any cycle (for example "
          "precompute or register values whose result is needed only later, replace a wide compare against a "
          "computed value by a counter that is loaded once, split long adder or compare chains), check with "
          "check_behavior and run_flow after each change, then call submit. The grader uses hidden seeds and "
          "longer hidden tests, so make sure the behavior is exactly that of the specification.")
NUDGE = "Use one of the tools. Call submit when the design is ready."
API_KEY = ""
SAME_ON_RESUME = ("model", "price_in", "price_out", "max_steps", "max_output", "effort", "prompt_version", "tasks_file")


def scrub_env():
    """Remove secrets from this process's environment (tool programs inherit it); keep the OpenAI key in memory."""
    global API_KEY
    secret = {k: os.environ.pop(k) for k in list(os.environ) if re.search(r"KEY|TOKEN|SECRET|PASSWORD", k, re.I)}
    API_KEY = secret.get("OPENAI_API_KEY", "")
    return sorted(secret)


def schemas():
    out = []
    for name, t in TOOLS.items():
        props, req = {}, []
        for p, ty in t["params"].items():
            props[p] = {"type": ty.rstrip("?")}
            if not ty.endswith("?"):
                req.append(p)
        out.append({"type": "function", "strict": False, "name": name, "description": t["description"],
                    "parameters": {"type": "object", "properties": props, "required": req}})
    return out


SCHEMAS = schemas()
SCHEMA_CHARS = len(json.dumps(SCHEMAS))


class BudgetStop(Exception):
    pass


class Ledger:
    """spend.jsonl: one line per reservation before a request, one per settled cost after it (fsynced)."""

    def __init__(self, path):
        self.path, self.lock = Path(path), threading.Lock()

    def _write(self, rec):
        with self.lock, self.path.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def reserve(self, task, turn, worst):
        rid = uuid.uuid4().hex
        self._write({"rid": rid, "task": task, "turn": turn, "reserve": worst, "t": time.time()})
        return rid

    def settle(self, rid, cost):
        self._write({"rid": rid, "cost": cost})

    def spent(self):
        """Settled costs plus the worst case of every request that was reserved but never settled."""
        if not self.path.exists():
            return 0.0
        res, cost = {}, {}
        for line in self.path.read_text().splitlines():
            r = json.loads(line)
            if "reserve" in r:
                res[r["rid"]] = r["reserve"]
            if "cost" in r:
                cost[r["rid"]] = r["cost"]
        return sum(cost.values()) + sum(w for rid, w in res.items() if rid not in cost)


class Chat:
    """OpenAI Responses API, one function call per turn, conversation kept server-side (previous_response_id).
    The instructions are sent with every request: the API does not carry them over from the previous response."""

    def __init__(self, model, max_output, effort):
        self.model, self.max_output, self.effort, self.prev = model, max_output, effort, None

    def send(self, inputs):
        body = {"model": self.model, "input": inputs, "tools": SCHEMAS, "parallel_tool_calls": False,
                "max_output_tokens": self.max_output, "instructions": SYSTEM}
        if self.prev:
            body["previous_response_id"] = self.prev
        if self.effort != "default":
            body["reasoning"] = {"effort": self.effort}
        try:
            r = post(f"{OPENAI_URL}/responses", body, {"Authorization": f"Bearer {API_KEY}"}, 900)
        except urllib.error.HTTPError as e:
            raise RequestFailed(f"HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
        except Exception as e:
            raise RequestFailed(f"{type(e).__name__}: {e}")
        usage = r.get("usage")
        if not usage:
            raise RequestFailed("response had no usage information")
        self.prev = r.get("id")
        text = "".join(c.get("text", "") for it in r.get("output", []) if it.get("type") == "message"
                       for c in it.get("content", []) if c.get("type") == "output_text")
        calls = [{"id": it.get("call_id"), "name": it.get("name"), "arguments": it.get("arguments", "")}
                 for it in r.get("output", []) if it.get("type") == "function_call"]
        return text, calls, {"prompt_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0),
                             "cached_tokens": (usage.get("input_tokens_details") or {}).get("cached_tokens", 0),
                             "reasoning_tokens": (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0),
                             "hit_token_limit": r.get("status") == "incomplete"}

    @staticmethod
    def tool_result(call, output):
        return {"type": "function_call_output", "call_id": call["id"], "output": output}

    @staticmethod
    def user(text):
        return {"role": "user", "content": text}


def transient(err):
    return bool(re.search(r"HTTP (429|5\d\d)|timed out|Timeout|URLError|Connection|RemoteDisconnected|IncompleteRead",
                          str(err)))


def parse_args(raw):
    try:
        a = json.loads(raw or "{}")
        return (a, None) if isinstance(a, dict) else ({}, "arguments must be a JSON object")
    except json.JSONDecodeError as e:
        return {}, f"arguments are not valid JSON ({e})"


def run_episode(task_dir, cfg, budget, ledger):
    env = TimingEnv(task_dir, max_steps=cfg["max_steps"])
    row = {"task_id": env.meta["task_id"], "tier": env.meta["label"], "cost": 0.0, "prompt_tokens": 0,
           "output_tokens": 0, "cached_tokens": 0, "turns": 0, "retries": 0, "transcript": []}
    t0 = time.time()
    max_turns = cfg["max_steps"] + MAX_TEXT_TURNS + 2
    try:
        obs = env.reset()
        chat = Chat(cfg["model"], cfg["max_output"], cfg["effort"])
        inputs, text_turns, last_ctx = [chat.user(obs)], 0, None
        while not env.done:
            if row["turns"] >= max_turns:                    # cannot happen with the step accounting; a backstop
                row["turn_limit"] = True
                break
            if last_ctx is None:
                est_in = math.ceil((len(SYSTEM) + len(obs) + SCHEMA_CHARS) / 2) + 200
            else:
                est_in = last_ctx + math.ceil((len(SYSTEM) + sum(len(json.dumps(i)) for i in inputs)) / 2) + 200
            worst = (est_in * cfg["price_in"] + cfg["max_output"] * cfg["price_out"]) / 1e6
            for attempt in range(RETRIES + 1):
                if not budget.reserve_wait(worst):
                    raise BudgetStop(budget.why_not(worst))
                rid = ledger.reserve(row["task_id"], row["turns"], worst)
                try:
                    text, calls, stats = chat.send(inputs)
                except RequestFailed as e:
                    budget.settle(worst, worst)              # a failed request is charged at its worst case
                    ledger.settle(rid, worst)
                    row["cost"] += worst
                    if attempt < RETRIES and transient(e):
                        row["retries"] += 1
                        time.sleep(15 * (attempt + 1))
                        continue
                    raise
                except BaseException:
                    budget.settle(worst, worst)
                    ledger.settle(rid, worst)
                    row["cost"] += worst
                    raise
                cost = (stats["prompt_tokens"] * cfg["price_in"] + stats["output_tokens"] * cfg["price_out"]) / 1e6
                budget.settle(worst, cost)
                ledger.settle(rid, cost)
                break
            row["cost"] += cost
            last_ctx = stats["prompt_tokens"] + stats["output_tokens"]
            row["turns"] += 1
            for k in ("prompt_tokens", "output_tokens", "cached_tokens"):
                row[k] += stats.get(k, 0)
            turn = {"text": text[:4000], "calls": [], "hit_token_limit": stats.get("hit_token_limit", False)}
            row["transcript"].append(turn)
            inputs = []
            if not calls:
                text_turns += 1
                if text_turns > MAX_TEXT_TURNS:
                    env.done, env.final = True, None
                    break
                inputs.append(chat.user(NUDGE))
                continue
            args, err = parse_args(calls[0]["arguments"])
            out = (env.bad_call(calls[0]["name"], f"Bad arguments for {calls[0]['name']}: {err}") if err
                   else env.step(calls[0]["name"], args))[0]   # either way the turn uses one tool call
            turn["calls"].append({"name": calls[0]["name"], "arguments": calls[0]["arguments"][:2000], "output": out[:3000]})
            inputs.append(chat.tool_result(calls[0], out))
            for extra in calls[1:]:
                inputs.append(chat.tool_result(extra, "Not run: make one tool call per turn."))
        row.update(status="submitted" if env.final is not None else "no_submit", steps=env.steps,
                   final_code=env.current_design() if env.final is not None else None)
    except BudgetStop as e:
        row.update(status="error", reason=str(e), budget_stop=True)
    except Exception as e:
        row.update(status="error", reason=f"{type(e).__name__}: {e}")
    finally:
        env.close()
    row["seconds"] = round(time.time() - t0, 1)
    row["tools"] = dict(Counter(c["name"] for t in row["transcript"] for c in t["calls"]))
    return row


def estimate(tasks, cfg):
    """Typical episode: context grows from the intro to intro + 3 reads of 400 lines + tool outputs; average
    context ~ intro + 18k tokens over max_steps turns; 2,500 output tokens per turn (with reasoning)."""
    rows = []
    for t in tasks:
        intro = TimingEnv(t, max_steps=cfg["max_steps"]).intro() if (t / "hidden").exists() else ""
        n_in = (len(SYSTEM) + len(intro) + SCHEMA_CHARS) / 3.5 + 18000
        rows.append((cfg["max_steps"] * n_in * cfg["price_in"] + cfg["max_steps"] * 2500 * cfg["price_out"]) / 1e6)
    return rows


def main():
    scrubbed = scrub_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="gpt-6.1-terra")
    ap.add_argument("--price-in", type=float, required=True, help="$ per 1M input tokens (cached counted in full)")
    ap.add_argument("--price-out", type=float, required=True, help="$ per 1M output tokens")
    ap.add_argument("--budget", type=float, required=True)
    ap.add_argument("--tasks-file", required=True)
    ap.add_argument("--max-steps", type=int, default=20)
    ap.add_argument("--max-output", type=int, default=16000)
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--resume")
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args()
    ids = [l.split()[0] for l in Path(a.tasks_file).read_text().splitlines() if l.strip() and not l.startswith("#")]
    tasks = [REPO / "suites/timing/tasks" / i for i in ids]
    missing = [t.name for t in tasks if not (t / "hidden" / "task.json").exists()]
    if not tasks or missing:
        sys.exit(f"no tasks in {a.tasks_file}" if not tasks else f"unknown task ids: {', '.join(missing)}")
    cfg = {"model": a.model, "price_in": a.price_in, "price_out": a.price_out, "budget": a.budget,
           "max_steps": a.max_steps, "max_output": a.max_output, "effort": a.effort, "prompt_version": PROMPT_VERSION,
           "tasks_file": a.tasks_file, "started": datetime.now().isoformat(timespec="seconds")}
    est = estimate(tasks, cfg)
    print(f"{len(tasks)} tasks; typical episode ${sum(est) / len(est):.2f}, all ${sum(est):.2f}; "
          f"worst case per turn ${(200000 * a.price_in + a.max_output * a.price_out) / 1e6:.2f} at 200k context; "
          f"hard budget ${a.budget:.2f}; secrets removed from the environment: {', '.join(scrubbed) or 'none'}")
    if a.estimate or not a.yes:
        print("nothing sent" + ("" if a.yes else " (add --yes to run)"))
        return
    if not API_KEY:
        sys.exit("OPENAI_API_KEY is not set (pass it with docker --env-file)")
    run = Path(a.resume) if a.resume else REPO / "suites/timing/runs/pilot" / f"{a.model}_{datetime.now():%Y%m%d-%H%M%S}"
    run.mkdir(parents=True, exist_ok=True)
    if a.resume and (run / "config.json").exists():
        old = json.loads((run / "config.json").read_text())
        diff = [k for k in SAME_ON_RESUME if old.get(k) != cfg[k]]
        if diff:
            sys.exit(f"--resume with other settings than the run's ({', '.join(diff)}); only --budget may change")
        old.setdefault("budget_history", [old["budget"]]).append(a.budget)
        old["budget"] = a.budget
        cfg = old
    (run / "config.json").write_text(json.dumps(cfg, indent=1) + "\n")
    ep, ledger = run / "episodes.jsonl", Ledger(run / "spend.jsonl")
    done = [json.loads(l) for l in ep.read_text().splitlines()] if ep.exists() else []
    spent = max(ledger.spent(), sum(r.get("cost", 0.0) for r in done))
    finished = {r["task_id"] for r in done if r.get("status") in ("submitted", "no_submit")}
    budget = Budget(a.budget, spent)
    print(f"spent so far ${spent:.4f}; {len(finished)} tasks already finished", flush=True)
    lock, errors, stop = threading.Lock(), [0], [False]

    def work(t):
        if stop[0]:
            return None
        r = run_episode(t, cfg, budget, ledger)
        with lock:
            with ep.open("a") as fh:
                fh.write(json.dumps(r) + "\n")
            errors[0] = errors[0] + 1 if r["status"] == "error" else 0
            if errors[0] >= 3 or r.get("budget_stop"):
                stop[0] = True
            print(f"{r['task_id']} {r['status']} steps {r.get('steps')} cost ${r['cost']:.3f} "
                  f"(total ${budget.spent:.2f}) {r.get('reason', '')[:120]}", flush=True)
        return r

    with ThreadPoolExecutor(a.jobs) as pool:
        list(pool.map(work, [t for t in tasks if t.name not in finished]))
    print(f"spent ${budget.spent:.4f} of ${a.budget:.2f}")


if __name__ == "__main__":
    main()
