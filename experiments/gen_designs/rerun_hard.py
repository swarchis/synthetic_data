#!/usr/bin/env python3
"""Re-run the final solve of the gen_designs experiment on the kept hard designs (designs/HARD_DESIGNS.md).

Same prompts, flags and grading as runner.py's final step (RUN_OVERNIGHT.md, step 5), without the generate/probe
stages or state.json. Results go to results/gen/rerun_<date>/<seed>/<solver>/.

    # 1. hidden-bug tasks (no network, no spend):
    docker run --rm --network none -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/designs":/work/designs:ro \\
        -v "$(pwd)/tasks_gen":/work/tasks_gen -w /work rtl-env python3 scripts/build_tasks.py <seed> --out /work/tasks_gen/<seed>

    # 2. Opus / Fable answers via claude -p on the subscription (no API spend):
    python3 experiments/gen_designs/rerun_hard.py claude <seed> opus|fable [--samples 8]

    # 3. Terra answers (paid): prints the run_testgen.py ask command; run it yourself, adding --yes
    python3 experiments/gen_designs/rerun_hard.py terra-cmd <seed> [--samples 8]

    # 4. grade any run dir (no network, no .env)
    python3 experiments/gen_designs/rerun_hard.py grade <run_dir>

    # 5. table of every graded run under the rerun folder
    python3 experiments/gen_designs/rerun_hard.py summary
"""

import argparse
import json
import re
import shlex
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
import run_testgen                                                     # noqa: E402
from runner import (CLAUDE, MODELS, MUTANTS, PRICE_IN, PRICE_OUT, MAX_OUTPUT, SOLVER_CWD,  # noqa: E402
                    clean_env, solver_cmd)
from llm import worst_case_cost                                        # noqa: E402

OUT = REPO / "results" / "gen" / f"rerun_{datetime.now().strftime('%Y%m%d')}"
SOLVE_TIMEOUT = 40 * 60
SLOTS = 3                     # at most 3 Claude calls at once, as in the overnight run
TRIES = 2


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
    return {"mode": "suite", "tasks": str(REPO / "tasks_gen" / seed), "seeds": seed, "samples": samples}


def need_tasks(seed):
    if not any((REPO / "tasks_gen" / seed).glob("t_*/meta.json")):
        sys.exit(f"tasks_gen/{seed}/ has no tasks: build them first (see the docstring)")


def run_dir_for(seed, solver, samples):
    out = OUT / seed / solver
    out.mkdir(parents=True, exist_ok=True)
    runs = sorted(out.glob("testgen_*"))
    if runs:                      # resume
        return runs[-1]
    d = out / f"testgen_claude-code-{MODELS[solver]}_{datetime.now().strftime('%Y%m%d-%H%M')}"
    d.mkdir()
    cfg = {"model": f"claude-code:{MODELS[solver]}", "effort": "medium", "mode": "suite",
           "prompt_version": run_testgen.SUITE_PROMPT_VERSION, "started": datetime.now().isoformat(timespec="seconds"),
           "tasks": f"/work/tasks_gen/{seed}", "seeds": seed, "per_seed": 5, "samples": samples, "max_output": None,
           "price_in": 0.0, "price_out": 0.0, "budget": 0.0,
           "via": "claude -p on the subscription: " + shlex.join(
               [x if x != run_testgen.SYSTEM else "<run_testgen.SYSTEM>" for x in solver_cmd(solver)[2:]])}
    (d / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    return d


def claude_once(solver, prompt, log_base):
    log_base.with_suffix(".prompt.txt").write_text(prompt)
    t0 = time.time()
    try:
        p = subprocess.run(solver_cmd(solver), input=prompt, capture_output=True, text=True, cwd=SOLVER_CWD,
                           env=clean_env(False), timeout=SOLVE_TIMEOUT)
        raw, err, rc = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        raw, err, rc = "", "timed out", -1
    log_base.with_suffix(".json").write_text(raw)
    if err:
        log_base.with_suffix(".err.txt").write_text(err)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {}
    mu = data.get("modelUsage") or {}
    outs = {re.sub(r"\[[^\]]*\]$", "", k): v.get("outputTokens", 0) for k, v in mu.items()}
    rec = {"minutes": round((time.time() - t0) / 60, 1), "result": data.get("result") or "",
           "input_tokens": sum(v.get("inputTokens", 0) + v.get("cacheReadInputTokens", 0)
                               + v.get("cacheCreationInputTokens", 0) for v in mu.values()),
           "output_tokens": sum(outs.values()),
           "ok": rc == 0 and bool(data) and not data.get("is_error") and data.get("subtype") == "success"}
    want = MODELS[solver]
    if rec["ok"] and outs and outs.get(want, 0) == 0:
        rec.update(ok=False, fatal=True, error=f"model check failed: asked for {want}, got {sorted(outs)}")
    elif not rec["ok"]:
        rec["error"] = ((data.get("result") or "") + "\n" + err[-1500:]).strip()[:400] or f"rc={rc}"
        rec["limited"] = bool(re.search(r"usage limit|rate limit|429|limit reached", rec["error"], re.I))
    return rec


def cmd_claude(a):
    need_tasks(a.seed)
    SOLVER_CWD.mkdir(parents=True, exist_ok=True)
    run_dir = run_dir_for(a.seed, a.solver, a.samples)
    units = run_testgen.pick_units(host_config(a.seed, a.samples))
    done = {r["task_id"] for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"}
    todo = [u for u in units if u[0] not in done]
    calls = run_dir / "calls"
    calls.mkdir(exist_ok=True)
    print(f"{MODELS[a.solver]} on {a.seed}: {len(todo)} suites to ask ({len(done)} done) -> {run_dir.relative_to(REPO)}",
          flush=True)
    stop = []

    def one(u):
        meta, prompt = run_testgen.build_prompt(u, host_config(a.seed, a.samples))
        k = u[0].split("#")[-1]
        for t in range(TRIES):
            if stop:
                return
            rec = claude_once(a.solver, prompt, calls / f"suite_{k}_try{t}")
            if rec["ok"] or rec.get("fatal") or rec.get("limited"):
                break
        row = {"task_id": u[0], "seed": meta["seed"], "task_type": "suite", "label": "suite", "prompt_task": u[1].name}
        if rec["ok"]:
            row.update(status="answered", prompt_tokens=rec["input_tokens"], output_tokens=rec["output_tokens"],
                       answer=rec["result"], thinking="", code=run_testgen.extract(rec["result"]), cost=0.0,
                       minutes=rec["minutes"])
        else:
            row.update(status="error", reason=f"claude call failed: {rec['error'][:300]}", cost=0.0)
            if rec.get("fatal") or rec.get("limited"):
                stop.append(rec["error"])
        with (run_dir / "answers.jsonl").open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"  {u[0]} {row['status']} {rec['minutes']} min {rec.get('output_tokens', 0)} out tokens"
              + ("" if rec["ok"] else f": {rec['error'][:150]!r}"), flush=True)

    with ThreadPoolExecutor(SLOTS) as pool:
        list(pool.map(one, todo))
    if stop:
        sys.exit(f"STOPPED: {stop[0][:300]}\nRerun the same command later to resume.")
    print(f"done. Grade with: python3 experiments/gen_designs/rerun_hard.py grade {run_dir.relative_to(REPO)}")


def cmd_terra_cmd(a):
    need_tasks(a.seed)
    cfg = {**host_config(a.seed, a.samples), "max_output": MAX_OUTPUT}
    units = run_testgen.pick_units(cfg)
    worst = sum(worst_case_cost(run_testgen.SYSTEM, run_testgen.build_prompt(u, cfg)[1], PRICE_IN, PRICE_OUT, MAX_OUTPUT)
                for u in units)
    budget = round(worst * 1.02, 2)
    out = OUT / a.seed / "terra"
    print(f"{len(units)} Terra calls on {a.seed}; worst case ${worst:.2f} (every answer uses all {MAX_OUTPUT} output "
          f"tokens), budget set to ${budget:.2f}. The last run on this design cost about a third of the worst case.\n")
    print(f'mkdir -p {out.relative_to(REPO)} && docker run --rm --env-file .env -v "$(pwd)":/work -w /work rtl-env '
          f"python3 scripts/run_testgen.py ask --model openai:gpt-6.1-terra --effort medium --mode suite "
          f"--samples {a.samples} --seeds {a.seed} --tasks /work/tasks_gen/{a.seed} "
          f"--results-dir /work/{out.relative_to(REPO)} --price-in {PRICE_IN} --price-out {PRICE_OUT} "
          f"--max-output {MAX_OUTPUT} --budget {budget}")
    print("\nThis prints an estimate only; add --yes to send.")


def cmd_grade(a):
    run_dir = (REPO / a.run_dir).resolve()
    rel = run_dir.relative_to(REPO)
    cmd = ["docker", "run", "--rm", "--network", "none", "-v", f"{REPO}/scripts:/work/scripts:ro",
           "-v", f"{REPO}/tasks_gen:/work/tasks_gen:ro", "-v", f"{REPO}/results/gen:/work/results/gen",
           "-w", "/work", "rtl-env", "python3", "scripts/run_testgen.py", "grade", str(rel), "--mutants", str(MUTANTS),
           "--jobs", str(a.jobs)]
    sys.exit(subprocess.run(cmd).returncode)


def cmd_summary(a):
    print(f"{'design':<14} {'solver':<6} {'n':>2} {'strict':>7} {'partial':>8} {'fail golden':>11}  run")
    for res in sorted(OUT.glob("*/*/testgen_*/results.jsonl")):
        rows = read_rows(res)
        seed, solver = res.parts[-4], res.parts[-3]
        n = len(rows)
        if not n:
            continue
        s = sum(r["score"] for r in rows) / n
        p = sum(r["partial_score"] for r in rows) / n
        fg = sum(r["status"] == "fails_golden" for r in rows)
        print(f"{seed:<14} {solver:<6} {n:>2} {100 * s:6.1f}% {100 * p:7.1f}% {fg:>7}/{n:<3}  "
              f"{res.parent.relative_to(REPO)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("claude")
    c.add_argument("seed")
    c.add_argument("solver", choices=sorted(MODELS))
    c.add_argument("--samples", type=int, default=8)
    t = sub.add_parser("terra-cmd")
    t.add_argument("seed")
    t.add_argument("--samples", type=int, default=8)
    g = sub.add_parser("grade")
    g.add_argument("run_dir")
    g.add_argument("--jobs", type=int, default=6)
    sub.add_parser("summary")
    a = ap.parse_args()
    {"claude": cmd_claude, "terra-cmd": cmd_terra_cmd, "grade": cmd_grade, "summary": cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    main()
