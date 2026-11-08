"""Training data from the model's own verified fixes (rejection sampling), all on the local machine.

The local model answers each training task several times at temperature > 0; the simulator grades every
answer (the same grader as every other run); the answers that pass become fine-tuning examples. Whole
designs are held out, so a before/after comparison measures transfer to designs never trained on. CVDP is
the external check and is never used here.

  1. split    write experiments/rft/split.json (training designs, held-out designs, their task lists)
                python3 scripts/rft.py split
  2. ask      host only: talks to the local Ollama server, never runs model output
                python3 scripts/rft.py ask --run experiments/rft/runs/<name> --samples 4 [--limit N] [--jobs 2]
  3. grade    in the rtl-env container without network (model output is compiled and simulated here)
                docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env \
                    python3 scripts/rft.py grade --run experiments/rft/runs/<name>
  4. dataset  python3 scripts/rft.py dataset --run experiments/rft/runs/<name>
                -> <run>/data/train.jsonl, valid.jsonl (chat format: system, user prompt, model's passing answer)
  5. summary  python3 scripts/rft.py summary --run experiments/rft/runs/<name>

Prompts are exactly scripts/run_model.py's (same instructions, spec and buggy file), so a later evaluation
with run_model.py measures the same task. Every step resumes where it stopped.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from llm import post  # noqa: E402
from run_model import PROMPT_VERSION, SYSTEM, build_prompt, extract  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SPLIT = ROOT / "experiments" / "rft" / "split.json"
TRAIN_SEEDS = ["alu", "counter", "edge_detector", "priority_encoder", "pwm", "shift_reg", "uart_tx"]
HELDOUT_SEEDS = ["fifo", "traffic_light", "rr_arbiter"]
TASK_TYPES = ["bugfix", "multibug", "complete", "module"]


def read_jsonl(path):
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()] if Path(path).exists() else []


def append_jsonl(path, row):
    with open(path, "a") as f:
        f.write(json.dumps(row) + "\n")


def tasks_of(seeds, types, tasks_dir):
    out = []
    for t in sorted(Path(tasks_dir).glob("t_*")):
        m = json.loads((t / "meta.json").read_text())
        if m["seed"] in seeds and m.get("task_type", "bugfix") in types:
            out.append({"task_id": t.name, "seed": m["seed"], "task_type": m.get("task_type", "bugfix")})
    return out


def interleave(tasks):
    """Round-robin over designs, so a --limit slice covers every design."""
    by = defaultdict(list)
    for t in tasks:
        by[t["seed"]].append(t)
    out, i = [], 0
    while any(i < len(v) for v in by.values()):
        for s in sorted(by):
            if i < len(by[s]):
                out.append(by[s][i])
        i += 1
    return out


def cmd_split(a):
    train = tasks_of(a.train_seeds.split(","), a.task_types.split(","), a.tasks)
    held = tasks_of(a.heldout_seeds.split(","), a.task_types.split(","), a.tasks)
    assert not set(a.train_seeds.split(",")) & set(a.heldout_seeds.split(","))
    SPLIT.parent.mkdir(parents=True, exist_ok=True)
    SPLIT.write_text(json.dumps({"created": datetime.now().isoformat(timespec="seconds"),
                                 "train_seeds": a.train_seeds.split(","), "heldout_seeds": a.heldout_seeds.split(","),
                                 "task_types": a.task_types.split(","), "train_tasks": interleave(train),
                                 "heldout_tasks": interleave(held)}, indent=1))
    print(f"{SPLIT}: {len(train)} training tasks ({a.train_seeds}), {len(held)} held-out tasks ({a.heldout_seeds})")


def sample_seed(task_id, k):
    return int(hashlib.sha256(f"{task_id}:{k}".encode()).hexdigest()[:8], 16) & 0x7FFFFFFF


def ask_one(cfg, task, k, tasks_dir):
    task_dir = Path(tasks_dir) / task["task_id"]
    meta, prompt = build_prompt(task_dir)
    body = {"model": cfg["model"], "stream": False,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
            "options": {"temperature": cfg["temperature"], "top_p": cfg["top_p"], "top_k": cfg["top_k"],
                        "seed": sample_seed(task["task_id"], k), "num_ctx": cfg["num_ctx"],
                        "num_predict": cfg["num_predict"]}}
    t0 = time.time()
    try:
        if cfg.get("api", "ollama") == "openai":       # any OpenAI-compatible local server, e.g. mlx_lm.server
            o = body["options"]
            r = post(f"{cfg['ollama_url']}/v1/chat/completions",
                     {"model": cfg["model"], "messages": body["messages"], "temperature": o["temperature"],
                      "top_p": o["top_p"], "max_tokens": o["num_predict"], "seed": o["seed"]}, {}, 1800)
            ch = r["choices"][0]
            r = {"message": ch["message"], "prompt_eval_count": r.get("usage", {}).get("prompt_tokens", 0),
                 "eval_count": r.get("usage", {}).get("completion_tokens", 0), "done_reason": ch.get("finish_reason")}
        else:
            r = post(f"{cfg['ollama_url']}/api/chat", body, {}, 1800)
    except Exception as e:  # noqa: BLE001
        return {**task, "sample": k, "status": "error", "reason": f"{type(e).__name__}: {e}"}
    answer = r.get("message", {}).get("content", "")
    from grade import interface
    code = extract(answer, meta["top"], list(interface((task_dir / "golden.v").read_text())))
    return {**task, "sample": k, "status": "answered", "answer": answer, "code": code,
            "prompt_tokens": r.get("prompt_eval_count", 0), "output_tokens": r.get("eval_count", 0),
            "hit_token_limit": r.get("done_reason") == "length", "seconds": round(time.time() - t0, 1)}


def cmd_ask(a):
    run = Path(a.run)
    run.mkdir(parents=True, exist_ok=True)
    split = json.loads(SPLIT.read_text())
    cfg_file = run / "config.json"
    if cfg_file.exists():
        cfg = json.loads(cfg_file.read_text())
    else:
        cfg = {"model": a.model, "api": a.api, "temperature": a.temperature, "top_p": a.top_p, "top_k": a.top_k,
               "samples": a.samples, "num_ctx": a.num_ctx, "num_predict": a.num_predict, "set": a.set,
               "prompt_version": PROMPT_VERSION, "ollama_url": a.ollama_url,
               "tasks": os.path.relpath(Path(a.tasks).resolve(), ROOT.resolve()),
               "split_sha256": hashlib.sha256(SPLIT.read_bytes()).hexdigest(),
               "started": datetime.now().isoformat(timespec="seconds")}
        cfg_file.write_text(json.dumps(cfg, indent=1))
    tasks = split[f"{cfg['set']}_tasks"]
    if a.limit:
        tasks = tasks[:a.limit]
    done = {(r["task_id"], r["sample"]) for r in read_jsonl(run / "answers.jsonl") if r["status"] == "answered"}
    todo = [(t, k) for t in tasks for k in range(cfg["samples"]) if (t["task_id"], k) not in done]
    print(f"{len(todo)} answers to ask ({len(tasks)} tasks x {cfg['samples']} samples, {len(done)} done), "
          f"{a.jobs} at a time -> {run}")
    t0, n = time.time(), 0
    with ThreadPoolExecutor(a.jobs) as pool:
        futs = [pool.submit(ask_one, cfg, t, k, ROOT / cfg["tasks"]) for t, k in todo]
        for f in as_completed(futs):
            row = f.result()
            append_jsonl(run / "answers.jsonl", row)
            n += 1
            if n % 10 == 0 or n == len(todo):
                el = time.time() - t0
                print(f"  {n}/{len(todo)} answered, {el / n:.1f} s per answer overall", flush=True)


def grade_one(args):
    from grade import grade
    row, tasks_dir = args
    if not row.get("code"):
        return {"task_id": row["task_id"], "sample": row["sample"], "status": "no_answer",
                "reason": "no code block defining the module"}
    g = grade(Path(tasks_dir) / row["task_id"], row["code"])
    return {"task_id": row["task_id"], "sample": row["sample"], "status": g["status"], "reason": g["reason"][:500]}


def cmd_grade(a):
    run = Path(a.run)
    cfg = json.loads((run / "config.json").read_text())
    tasks_dir = ROOT / cfg["tasks"]          # stored relative to the repository, so it works in the container too
    done = {(r["task_id"], r["sample"]) for r in read_jsonl(run / "results.jsonl")}
    todo = [r for r in read_jsonl(run / "answers.jsonl")
            if r["status"] == "answered" and (r["task_id"], r["sample"]) not in done]
    print(f"{len(todo)} answers to grade, {a.jobs} at a time")
    with ProcessPoolExecutor(a.jobs) as pool:
        for i, res in enumerate(pool.map(grade_one, [(r, tasks_dir) for r in todo]), 1):
            append_jsonl(run / "results.jsonl", res)
            if i % 25 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} graded", flush=True)


def joined(run):
    ans = {(r["task_id"], r["sample"]): r for r in read_jsonl(run / "answers.jsonl") if r["status"] == "answered"}
    res = {(r["task_id"], r["sample"]): r for r in read_jsonl(run / "results.jsonl")}
    return [{**ans[k], "grade": res[k]["status"], "grade_reason": res[k].get("reason", "")} for k in ans if k in res]


def norm(code):
    return re.sub(r"\s+", " ", re.sub(r"//[^\n]*", "", code or "")).strip()


def cmd_dataset(a):
    run = Path(a.run)
    cfg = json.loads((run / "config.json").read_text())
    rows = joined(run)
    by_task = defaultdict(list)
    for r in rows:
        if r["grade"] == "pass" and not r.get("hit_token_limit"):
            by_task[r["task_id"]].append(r)
    out = {"train": [], "valid": []}
    for tid, rs in sorted(by_task.items()):
        seen, kept = set(), []
        for r in sorted(rs, key=lambda r: r["sample"]):
            key = norm(r["code"])
            if key not in seen:
                seen.add(key)
                kept.append(r)
        part = "valid" if int(hashlib.sha256(tid.encode()).hexdigest()[:4], 16) % 100 < a.valid_pct else "train"
        _, prompt = build_prompt(ROOT / cfg["tasks"] / tid)
        for r in kept[:a.per_task]:
            out[part].append({"messages": [{"role": "system", "content": SYSTEM},
                                           {"role": "user", "content": prompt},
                                           {"role": "assistant", "content": r["answer"]}]})
    d = run / "data"
    d.mkdir(exist_ok=True)
    for part, ex in out.items():
        (d / f"{part}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ex))
    stats = {"tasks_graded": len({r["task_id"] for r in rows}), "tasks_with_a_pass": len(by_task),
             "train_examples": len(out["train"]), "valid_examples": len(out["valid"]), "per_task_cap": a.per_task}
    (d / "stats.json").write_text(json.dumps(stats, indent=1))
    print(json.dumps(stats))


def cmd_summary(a):
    run = Path(a.run)
    cfg = json.loads((run / "config.json").read_text())
    rows = joined(run)
    by_task = defaultdict(list)
    for r in rows:
        by_task[(r["seed"], r["task_id"])].append(r["grade"] == "pass")
    per_seed = defaultdict(lambda: {"tasks": 0, "answers": 0, "passes": 0, "any": 0, "mixed": 0})
    for (seed, _), v in by_task.items():
        s = per_seed[seed]
        s["tasks"] += 1; s["answers"] += len(v); s["passes"] += sum(v)
        s["any"] += any(v); s["mixed"] += any(v) and not all(v)
    lines = [f"model {cfg['model']}, temperature {cfg['temperature']}, top_p {cfg['top_p']}, {cfg['samples']} samples "
             f"per task, set {cfg['set']}", "",
             f"{'design':16s} {'tasks':>5s} {'answers':>7s} {'pass rate':>9s} {'pass@k':>7s} {'mixed':>6s}"]
    tot = {"tasks": 0, "answers": 0, "passes": 0, "any": 0, "mixed": 0}
    for seed in sorted(per_seed):
        s = per_seed[seed]
        for k in tot:
            tot[k] += s[k]
        lines.append(f"{seed:16s} {s['tasks']:5d} {s['answers']:7d} {100 * s['passes'] / max(s['answers'], 1):8.1f}% "
                     f"{100 * s['any'] / max(s['tasks'], 1):6.1f}% {s['mixed']:6d}")
    lines.append(f"{'all':16s} {tot['tasks']:5d} {tot['answers']:7d} {100 * tot['passes'] / max(tot['answers'], 1):8.1f}% "
                 f"{100 * tot['any'] / max(tot['tasks'], 1):6.1f}% {tot['mixed']:6d}")
    timed = [r for r in read_jsonl(run / "answers.jsonl") if r["status"] == "answered"]
    if timed:
        sec = sum(r["seconds"] for r in timed) / len(timed)
        cut = sum(r.get("hit_token_limit", False) for r in timed)
        lines += ["", f"time: {sec:.1f} s per answer (as measured, including any parallel requests); "
                      f"{sum(r['output_tokens'] for r in timed) // len(timed)} output tokens per answer; "
                      f"{cut} answers cut at the token limit"]
        errs = sum(r["status"] == "error" for r in read_jsonl(run / "answers.jsonl"))
        if errs:
            lines.append(f"{errs} request errors")
    grades = defaultdict(int)
    for r in rows:
        grades[r["grade"]] += 1
    lines.append("grades: " + ", ".join(f"{k} {v}" for k, v in sorted(grades.items(), key=lambda x: -x[1])))
    text = "\n".join(lines) + "\n"
    (run / "summary.txt").write_text(text)
    print(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("split")
    s.add_argument("--train-seeds", default=",".join(TRAIN_SEEDS))
    s.add_argument("--heldout-seeds", default=",".join(HELDOUT_SEEDS))
    s.add_argument("--task-types", default=",".join(TASK_TYPES))
    s.add_argument("--tasks", default=str(ROOT / "tasks"))
    s = sub.add_parser("ask")
    s.add_argument("--run", required=True)
    s.add_argument("--model", default="qwen2.5-coder:7b")
    s.add_argument("--set", choices=["train", "heldout"], default="train")
    s.add_argument("--samples", type=int, default=4)
    s.add_argument("--temperature", type=float, default=0.7)
    s.add_argument("--top-p", type=float, default=0.8)
    s.add_argument("--top-k", type=int, default=20)
    s.add_argument("--num-ctx", type=int, default=8192)
    s.add_argument("--num-predict", type=int, default=4096)
    s.add_argument("--limit", type=int)
    s.add_argument("--jobs", type=int, default=1)
    s.add_argument("--tasks", default=str(ROOT / "tasks"))
    s.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", "http://localhost:11434"),
                   help="server URL (Ollama, or an OpenAI-compatible server with --api openai)")
    s.add_argument("--api", choices=["ollama", "openai"], default="ollama",
                   help="ollama: Ollama's /api/chat; openai: /v1/chat/completions (e.g. mlx_lm.server)")
    for name in ("grade", "dataset", "summary"):
        s = sub.add_parser(name)
        s.add_argument("--run", required=True)
        if name == "grade":
            s.add_argument("--jobs", type=int, default=6)
        if name == "dataset":
            s.add_argument("--per-task", type=int, default=2, help="at most this many distinct passing answers per task")
            s.add_argument("--valid-pct", type=int, default=10, help="share of tasks (by id hash) kept for validation")
    a = ap.parse_args()
    {"split": cmd_split, "ask": cmd_ask, "grade": cmd_grade, "dataset": cmd_dataset, "summary": cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    main()
