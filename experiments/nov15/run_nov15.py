#!/usr/bin/env python3
"""nov15 step 4: the spec-only suite experiment on designs_nov15, with the cut-off fix.

Same prompt, mode, samples and grading as the gen_designs final step (experiments/gen_designs/runner.py and
rerun_hard.py). Differences, both for cut-off answers:
  - Claude answers are read from --output-format stream-json and the text of every assistant turn is joined,
    so an answer that overflows into a continuation turn is kept whole. CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000.
  - Every call logs cut_off (more than one turn, or a max_tokens stop) and whether the joined code parses.
Tasks: experiments/nov15/tasks/<seed>/ (built by make_tasks.py). Results: results/nov15/<seed>/<solver>/.

    python3 experiments/nov15/run_nov15.py claude <seed> opus|fable [--samples 8]
    python3 experiments/nov15/run_nov15.py terra <seed> [--samples 8] [--yes]   (paid; checks the $10 cap)
    python3 experiments/nov15/run_nov15.py grade <run_dir>                        (no network)
    python3 experiments/nov15/run_nov15.py rerun <run_dir> <task_id> [...]        (redo listed suites)
"""

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXP = REPO / "experiments" / "nov15"
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "experiments" / "gen_designs"))
import run_testgen                                                     # noqa: E402
from runner import CLAUDE, MODELS, MUTANTS, PRICE_IN, PRICE_OUT, MAX_OUTPUT, SOLVER_CWD, clean_env  # noqa: E402
from llm import worst_case_cost                                        # noqa: E402

OUT = REPO / "results" / "nov15"
TASKS = EXP / "tasks"
SPEND = EXP / "spend.json"
TERRA_CAP = 10.0
SOLVE_TIMEOUT = 40 * 60
SLOTS = 3
TRIES = 2
MAX_TOKENS_ENV = "128000"


def read_rows(p):
    rows = []
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


def host_config(seed, samples):
    return {"mode": "suite", "tasks": str(TASKS / seed), "seeds": seed, "samples": samples}


def need_tasks(seed):
    if not any((TASKS / seed).glob("t_*/meta.json")):
        sys.exit(f"{TASKS / seed} has no tasks: run make_tasks.py first")
    if not (EXP / "FROZEN.md").exists():
        sys.exit("experiments/nov15/FROZEN.md missing: freeze the bug set before any model call")


def solver_cmd(solver):
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", MODELS[solver], "--effort", "medium",
            "--restricted", "--tools", "", "--system-prompt", run_testgen.SYSTEM,
            "--settings", '{"autoMemoryEnabled": false}', "--permission-mode", "dontAsk", "--strict-mcp-config",
            "--disable-slash-commands", "--no-session-persistence", "--output-format", "stream-json", "--verbose"]


def run_dir_for(seed, solver, samples):
    out = OUT / seed / solver
    out.mkdir(parents=True, exist_ok=True)
    runs = sorted(out.glob("testgen_*"))
    if runs:
        return runs[-1]
    d = out / f"testgen_claude-code-{MODELS[solver]}_{datetime.now().strftime('%Y%m%d-%H%M')}"
    d.mkdir()
    cfg = {"model": f"claude-code:{MODELS[solver]}", "effort": "medium", "mode": "suite",
           "prompt_version": run_testgen.SUITE_PROMPT_VERSION, "started": datetime.now().isoformat(timespec="seconds"),
           "tasks": f"/work/experiments/nov15/tasks/{seed}", "seeds": seed, "per_seed": 5, "samples": samples,
           "max_output": None, "price_in": 0.0, "price_out": 0.0, "budget": 0.0,
           "via": "claude -p (stream-json, all turns joined, CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000)"}
    (d / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    shutil.copy(EXP / "bugs" / seed / "mutants.json", d / "mutants.json")
    return d


def parses(code):
    try:
        ast.parse(code or "")
        return True
    except SyntaxError:
        return False


def stitch(texts):
    """Join the text of every assistant turn. After an output-limit stop, Claude Code asks the model to resume
    mid-thought, and the model reopens the code fence it was inside; drop that reopened fence so the code joins
    back into one block (the cut can fall mid-token)."""
    acc = ""
    for t in texts:
        if acc.count("```") % 2 == 1:
            t = re.sub(r"^\s*```(?:python|py)?[ \t]*\n", "", t, count=1)
        acc += t
    if acc.count("```") % 2 == 1:        # the answer ended inside a block: close it so the code is extracted
        acc += "\n```"
    return acc


def claude_once(solver, prompt, log_base):
    log_base.with_suffix(".prompt.txt").write_text(prompt)
    env = {**clean_env(False), "CLAUDE_CODE_MAX_OUTPUT_TOKENS": MAX_TOKENS_ENV}
    t0 = time.time()
    try:
        p = subprocess.run(solver_cmd(solver), input=prompt, capture_output=True, text=True, cwd=SOLVER_CWD,
                           env=env, timeout=SOLVE_TIMEOUT)
        raw, err, rc = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        raw, err, rc = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""), "timed out", -1
    log_base.with_suffix(".jsonl").write_text(raw)
    if err:
        log_base.with_suffix(".err.txt").write_text(err)
    texts, stops, final = [], [], {}
    for line in raw.splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if d.get("type") == "assistant":
            msg = d.get("message", {})
            texts += [c.get("text", "") for c in msg.get("content", []) if c.get("type") == "text"]
            if msg.get("stop_reason"):
                stops.append(msg["stop_reason"])
        elif d.get("type") == "result":
            final = d
    joined = stitch(texts)
    mu = final.get("modelUsage") or {}
    outs = {re.sub(r"\[[^\]]*\]$", "", k): v.get("outputTokens", 0) for k, v in mu.items()}
    turns = final.get("num_turns", 1) or 1
    rec = {"minutes": round((time.time() - t0) / 60, 1), "result": joined, "last_turn_result": final.get("result") or "",
           "input_tokens": sum(v.get("inputTokens", 0) + v.get("cacheReadInputTokens", 0)
                               + v.get("cacheCreationInputTokens", 0) for v in mu.values()),
           "output_tokens": sum(outs.values()), "turns": turns,
           "cut_off": turns > 1 or "max_tokens" in stops or final.get("stop_reason") == "max_tokens",
           "ok": rc == 0 and bool(final) and not final.get("is_error") and final.get("subtype") == "success"}
    want = MODELS[solver]
    if rec["ok"] and outs and outs.get(want, 0) == 0:
        rec.update(ok=False, fatal=True, error=f"model check failed: asked for {want}, got {sorted(outs)}")
    elif not rec["ok"]:
        rec["error"] = ((final.get("result") or "") + "\n" + err[-1500:]).strip()[:400] or f"rc={rc}"
        rec["limited"] = bool(re.search(r"usage limit|rate limit|429|limit reached", rec["error"], re.I))
    return rec


def ask_claude(solver, run_dir, units, samples):
    calls = run_dir / "calls"
    calls.mkdir(exist_ok=True)
    stop = []

    def one(u):
        meta, prompt = run_testgen.build_prompt(u, host_config(meta_seed(u), samples))
        k = u[0].split("#")[-1]
        rec, tries = None, 0
        for t in range(TRIES):
            if stop:
                return
            tries = t + 1
            rec = claude_once(solver, prompt, calls / f"suite_{k}_try{t}")
            if rec.get("fatal") or rec.get("limited"):
                break
            if rec["ok"] and parses(run_testgen.extract(rec["result"])):
                break
        row = {"task_id": u[0], "seed": meta["seed"], "task_type": "suite", "label": "suite", "prompt_task": u[1].name}
        if rec["ok"]:
            code = run_testgen.extract(rec["result"])
            row.update(status="answered", prompt_tokens=rec["input_tokens"], output_tokens=rec["output_tokens"],
                       answer=rec["result"], thinking="", code=code, cost=0.0, minutes=rec["minutes"],
                       turns=rec["turns"], cut_off=rec["cut_off"], code_parses=parses(code), tries=tries)
        else:
            row.update(status="error", reason=f"claude call failed: {rec['error'][:300]}", cost=0.0, tries=tries)
            if rec.get("fatal") or rec.get("limited"):
                stop.append(rec["error"])
        with (run_dir / "answers.jsonl").open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"  {u[0]} {row['status']} {rec['minutes']} min {rec.get('output_tokens', 0)} out tokens, "
              f"turns {rec.get('turns')}, cut_off {rec.get('cut_off')}, parses {row.get('code_parses')}", flush=True)

    with ThreadPoolExecutor(SLOTS) as pool:
        list(pool.map(one, units))
    return stop


def meta_seed(u):
    return u[0].split("#")[0]


def cmd_claude(a):
    need_tasks(a.seed)
    SOLVER_CWD.mkdir(parents=True, exist_ok=True)
    run_dir = run_dir_for(a.seed, a.solver, a.samples)
    units = run_testgen.pick_units(host_config(a.seed, a.samples))
    done = {r["task_id"] for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"}
    todo = [u for u in units if u[0] not in done]
    print(f"{MODELS[a.solver]} on {a.seed}: {len(todo)} suites to ask ({len(done)} done) -> {run_dir.relative_to(REPO)}",
          flush=True)
    stop = ask_claude(a.solver, run_dir, todo, a.samples)
    if stop:
        sys.exit(f"STOPPED: {stop[0][:300]}\nRerun the same command later to resume.")
    print(f"done. Grade with: python3 experiments/nov15/run_nov15.py grade {run_dir.relative_to(REPO)}")


def spent():
    return json.loads(SPEND.read_text()) if SPEND.exists() else {"cap": TERRA_CAP, "runs": {}}


def cmd_terra(a):
    need_tasks(a.seed)
    cfg = {**host_config(a.seed, a.samples), "max_output": MAX_OUTPUT}
    units = run_testgen.pick_units(cfg)
    if a.only:
        units = [u for u in units if u[0] in a.only]
    worst = sum(worst_case_cost(run_testgen.SYSTEM, run_testgen.build_prompt(u, cfg)[1], PRICE_IN, PRICE_OUT, MAX_OUTPUT)
                for u in units)
    s = spent()
    total = sum(s["runs"].values())
    budget = round(worst * 1.02, 2)
    print(f"{len(units)} Terra calls on {a.seed}; worst case ${worst:.2f}; nov15 Terra spend so far ${total:.4f} "
          f"of ${TERRA_CAP:.2f} cap", flush=True)
    if total + budget > TERRA_CAP:
        sys.exit(f"refusing: worst case would pass the ${TERRA_CAP} cap")
    out = OUT / a.seed / "terra"
    out.mkdir(parents=True, exist_ok=True)
    rel = out.relative_to(REPO)
    args = ["python3", "scripts/run_testgen.py", "ask", "--model", "openai:gpt-6.1-terra", "--effort", "medium",
            "--mode", "suite", "--samples", str(a.samples), "--seeds", a.seed,
            "--tasks", f"/work/experiments/nov15/tasks/{a.seed}", "--results-dir", f"/work/{rel}",
            "--price-in", str(PRICE_IN), "--price-out", str(PRICE_OUT), "--max-output", str(MAX_OUTPUT),
            "--budget", str(budget)]
    if a.resume:
        args = ["python3", "scripts/run_testgen.py", "ask", "--resume", f"/work/{Path(a.resume).resolve().relative_to(REPO)}",
                "--budget", str(budget)]
    cmd = ["docker", "run", "--rm", "--env-file", str(REPO / ".env"), "-v", f"{REPO}:/work", "-w", "/work", "rtl-env",
           *args] + (["--yes"] if a.yes else [])
    if not a.yes:
        print(" ".join(cmd) + "\n(estimate only; add --yes to send)")
        return
    before = {p.name for p in out.glob("testgen_*")}
    rc = subprocess.run(cmd).returncode
    for d in sorted(out.glob("testgen_*")):
        rows = read_rows(d / "answers.jsonl") + read_rows(d / "superseded_answers.jsonl")
        s["runs"][str(d.relative_to(REPO))] = round(sum(r.get("cost", 0) for r in rows), 6)
        if d.name not in before and not (d / "mutants.json").exists():
            shutil.copy(EXP / "bugs" / a.seed / "mutants.json", d / "mutants.json")
    SPEND.write_text(json.dumps(s, indent=1) + "\n")
    print(f"nov15 Terra spend now ${sum(s['runs'].values()):.4f} of ${TERRA_CAP:.2f}")
    sys.exit(rc)


def cmd_grade(a):
    run_dir = (REPO / a.run_dir).resolve()
    rel = run_dir.relative_to(REPO)
    seed = json.loads((run_dir / "config.json").read_text())["seeds"]
    frozen = (EXP / "bugs" / seed / "mutants.json").read_text()
    if (run_dir / "mutants.json").read_text() != frozen:
        sys.exit(f"{rel}/mutants.json differs from the frozen bug set")
    cmd = ["docker", "run", "--rm", "--network", "none", "-v", f"{REPO}/scripts:/work/scripts:ro",
           "-v", f"{TASKS}:/work/experiments/nov15/tasks:ro", "-v", f"{OUT}:/work/results/nov15",
           "-w", "/work", "rtl-env", "python3", "scripts/run_testgen.py", "grade", str(rel), "--mutants", str(MUTANTS),
           "--jobs", str(a.jobs)]
    sys.exit(subprocess.run(cmd).returncode)


def cmd_rerun(a):
    """Redo listed suites after a spec fix: their old rows move to superseded.jsonl, then ask again."""
    run_dir = (REPO / a.run_dir).resolve()
    cfg = json.loads((run_dir / "config.json").read_text())
    seed = cfg["seeds"]
    for name in ("answers.jsonl", "results.jsonl"):
        rows = read_rows(run_dir / name)
        keep = [r for r in rows if r["task_id"] not in a.task_ids]
        gone = [r for r in rows if r["task_id"] in a.task_ids]
        with (run_dir / f"superseded_{name}").open("a") as f:
            for r in gone:
                f.write(json.dumps({**r, "superseded_at": datetime.now().isoformat(timespec="seconds")}) + "\n")
        (run_dir / name).write_text("".join(json.dumps(r) + "\n" for r in keep))
    print(f"moved {len(a.task_ids)} suites to superseded_*.jsonl in {run_dir.relative_to(REPO)}")
    if cfg["model"].startswith("claude-code:"):
        solver = next(k for k, v in MODELS.items() if cfg["model"].endswith(v))
        units = [u for u in run_testgen.pick_units(host_config(seed, cfg["samples"])) if u[0] in a.task_ids]
        stop = ask_claude(solver, run_dir, units, cfg["samples"])
        if stop:
            sys.exit(f"STOPPED: {stop[0][:300]}")
    else:
        print(f"Terra: run  python3 experiments/nov15/run_nov15.py terra {seed} --resume {run_dir.relative_to(REPO)} --yes")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("claude")
    c.add_argument("seed")
    c.add_argument("solver", choices=sorted(MODELS))
    c.add_argument("--samples", type=int, default=8)
    t = sub.add_parser("terra")
    t.add_argument("seed")
    t.add_argument("--samples", type=int, default=8)
    t.add_argument("--yes", action="store_true")
    t.add_argument("--resume")
    t.add_argument("--only", nargs="*")
    g = sub.add_parser("grade")
    g.add_argument("run_dir")
    g.add_argument("--jobs", type=int, default=6)
    r = sub.add_parser("rerun")
    r.add_argument("run_dir")
    r.add_argument("task_ids", nargs="+")
    a = ap.parse_args()
    {"claude": cmd_claude, "terra": cmd_terra, "grade": cmd_grade, "rerun": cmd_rerun}[a.cmd](a)


if __name__ == "__main__":
    main()
