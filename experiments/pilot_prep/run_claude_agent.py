#!/usr/bin/env python3
"""Step 4 of the pilot prep: Claude Code as a stand-in for an outside agent (NEX) on exported suite requests.

    python3 experiments/pilot_prep/run_claude_agent.py --export <exported folder> --out <returned folder> \\
        [--requests ef_uart-0,oc_i2c-1] [--model claude-opus-5-5] [--effort medium] [--jobs 3]

For each request folder in the export: copy it to a fresh sandbox under /Users/Shared/rtl-env-pilot/ (claude -p
cannot write under the home folder, whose name ends in a dot), lock every file except tests/ (macOS uchg flag and
Write/Edit deny rules), and run `claude -p` there with only Read, Write, Edit, Glob and Grep, confined to the
sandbox by --restricted, from a clean environment, on the subscription. The agent gets one operator message:
read INSTRUCTIONS.md and save the suite as tests/test_dut.py. It never sees the repository, the RTL or the
hidden tests, and it has no shell, so it cannot run a simulator.

After each call: the model that did the work is checked in modelUsage; the locked files are checked unchanged;
tests/test_dut.py is copied to <out>/<request>/tests/ next to a copy of the request folder, with run_info.json
(minutes, tokens, turns, model, and Claude Code's API-equivalent cost estimate). Raw call output goes to
<out>/../calls/. A plan usage limit stops the launch of new calls (the calls already running finish).
Grade the result with scripts/handoff.py grade (see its docstring).
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLAUDE = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
SANDBOX_ROOT = Path("/Users/Shared/rtl-env-pilot")
LOCKED = ("INSTRUCTIONS.md", "spec.md", "module_header.v", "test_dut_skeleton.py", "request.json")
TOOLS = "Read,Write,Edit,Glob,Grep"
PROMPT = ("This folder holds one suite request. Read INSTRUCTIONS.md and do what it asks: write the complete cocotb "
          "test suite and save it as tests/test_dut.py.\n")
# How a plan usage limit shows up (the same signals experiments/gen_designs/runner.py uses).
LIMIT_KINDS = {"usage_limit_reached", "model_requires_usage_credits", "model_substitution_disabled",
               "no_allowed_fallback", "consent_unanswered"}
LIMIT_RE = re.compile(r"usage limit|limit reached|hit your [\w' ]{0,40}?(?:limit|budget)|reached your \w+ limit|"
                      r"requires usage credits|out of (?:extra )?usage|resets? (?:at |in )?\d|limit will reset", re.I)
STOP = threading.Event()
LOG_LOCK = threading.Lock()


def log(logfile, msg):
    line = f"{datetime.now().strftime('%H:%M:%S')} {msg}"
    with LOG_LOCK:
        print(line, flush=True)
        with open(logfile, "a") as f:
            f.write(line + "\n")


def clean_env():
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TMPDIR") if k in os.environ}
    env.update(SHELL="/bin/zsh", LANG=os.environ.get("LANG", "en_US.UTF-8"),
               PATH=f"{Path(CLAUDE).parent}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
               CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_NO_MODEL_FALLBACK="1",
               CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK="1", CLAUDE_CODE_DISABLE_BACKGROUND_TASKS="1")
    return env


def command(model, effort, sb):
    deny = ",".join(f"{t}(/{sb}/{f})" for f in LOCKED for t in ("Write", "Edit"))
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", model, "--effort", effort,
            "--restricted", "--tools", TOOLS, "--allowedTools", TOOLS, "--disallowedTools", deny,
            "--settings", '{"autoMemoryEnabled": false}', "--permission-mode", "dontAsk", "--strict-mcp-config",
            "--disable-slash-commands", "--no-session-persistence", "--output-format", "json"]


def digest(folder):
    return {f: hashlib.sha256((folder / f).read_bytes()).hexdigest() for f in LOCKED}


def make_sandbox(src, sb):
    if sb.exists():
        subprocess.run(["chflags", "-R", "nouchg", str(sb)], check=False)
        shutil.rmtree(sb)
    shutil.copytree(src, sb)
    (sb / "tests").mkdir(exist_ok=True)
    for f in (sb / "tests").iterdir():
        sys.exit(f"{src.name}: tests/ is not empty in the export ({f.name}); export a fresh folder")
    subprocess.run(["chflags", "uchg", *[str(sb / f) for f in LOCKED]], check=True)


def run_one(req, export, out, calls, model, effort, timeout_min, logfile, run_name):
    rec = attempt(req, export, out, calls, model, effort, timeout_min, logfile, run_name, 1)
    if rec.get("status") == "failed" and not STOP.is_set():
        log(logfile, f"{req}: retrying once after a failed call")
        rec = attempt(req, export, out, calls, model, effort, timeout_min, logfile, run_name, 2)
    return rec


def attempt(req, export, out, calls, model, effort, timeout_min, logfile, run_name, n):
    if STOP.is_set():
        log(logfile, f"{req}: not started (a usage limit was hit)")
        return {"request": req, "status": "not_started"}
    sb = SANDBOX_ROOT / run_name / req
    make_sandbox(export / req, sb)
    before = digest(sb)
    cmd = command(model, effort, sb)
    tag = f"{req}" if n == 1 else f"{req}.try{n}"
    (calls / f"{tag}.cmd.txt").write_text(" ".join(cmd) + "\n\nstdin:\n" + PROMPT)
    log(logfile, f"{req}: started ({model}, effort {effort})")
    t0 = time.time()
    timed_out = False
    with open(calls / f"{tag}.json", "w") as fo, open(calls / f"{tag}.err.txt", "w") as fe:
        p = subprocess.Popen(cmd, cwd=sb, env=clean_env(), stdin=subprocess.PIPE, stdout=fo, stderr=fe, text=True,
                             start_new_session=True)
        try:
            p.communicate(PROMPT, timeout=timeout_min * 60)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(p.pid, 15)
            try:
                p.wait(30)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, 9)
                p.wait()
    minutes = round((time.time() - t0) / 60, 2)
    raw = (calls / f"{tag}.json").read_text(errors="replace")
    err = (calls / f"{tag}.err.txt").read_text(errors="replace")
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    mu = data.get("modelUsage") or {}
    outs = {re.sub(r"\[[^\]]*\]$", "", k): v.get("outputTokens", 0) for k, v in mu.items()}
    ok = p.returncode == 0 and bool(data) and not data.get("is_error") and data.get("subtype") == "success"
    text = f"{(data.get('result') or '') if not ok else ''}\n{data.get('subtype', '')}\n{err[-3000:]}\n{raw[-2000:] if not data else ''}"
    limited = not ok and not timed_out and (data.get("api_error") in LIMIT_KINDS
                                            or data.get("api_error_status") == 429 or bool(LIMIT_RE.search(text)))
    wrong_model = outs.get(model, 0) == 0          # also when modelUsage is missing: no proof the model worked
    mixed = {k: o for k, o in outs.items() if k != model and o > max(500, 0.02 * outs.get(model, 0))}
    tampered = sorted(f for f, h in digest(sb).items() if before[f] != h)
    answer = sb / "tests" / "test_dut.py"
    rec = {"request": req, "attempt": n, "ok": ok, "timed_out": timed_out, "limited": limited, "minutes": minutes,
           "rc": p.returncode, "subtype": data.get("subtype"), "num_turns": data.get("num_turns"),
           "models": sorted(mu), "output_tokens": sum(v.get("outputTokens", 0) for v in mu.values()),
           "input_tokens": sum(v.get("inputTokens", 0) + v.get("cacheReadInputTokens", 0)
                               + v.get("cacheCreationInputTokens", 0) for v in mu.values()),
           "api_equivalent_cost_usd": data.get("total_cost_usd"), "denials": len(data.get("permission_denials") or []),
           "wrong_model": wrong_model, "mixed_models": mixed, "tampered": tampered,
           "answer_written": answer.is_file(), "other_files": sorted(
               str(f.relative_to(sb)) for f in sb.rglob("*") if f.is_file() and f != answer
               and f.relative_to(sb).parts[0] not in LOCKED and f.name not in LOCKED)}
    if limited:
        STOP.set()
        rec["status"] = "usage_limit"
        log(logfile, f"{req}: USAGE LIMIT after {minutes} min; no new calls will start. {text.strip()[:200]!r}")
        return rec
    dest = out / req
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(export / req, dest)
    use = ok or timed_out
    if wrong_model or mixed:
        use = False
        rec["status"] = "model_check_failed"
    elif tampered:
        use = False
        rec["status"] = "tampered"
    else:
        rec["status"] = "answered" if ok else ("timed_out" if timed_out else "failed")
    if use and answer.is_file():
        shutil.copy(answer, dest / "tests" / "test_dut.py")
    (dest / "run_info.json").write_text(json.dumps({
        "agent": f"Claude Code {cli_version()} (claude -p, subscription), tools {TOOLS}, no shell",
        "model": model, "effort": effort, "minutes": minutes, "input_tokens": rec["input_tokens"],
        "output_tokens": rec["output_tokens"], "num_turns": rec["num_turns"], "status": rec["status"],
        "cost_usd": 0.0, "api_equivalent_cost_usd": rec["api_equivalent_cost_usd"]}, indent=1) + "\n")
    log(logfile, f"{req}: {rec['status']} in {minutes} min, {rec['output_tokens']} output tokens, "
                 f"{rec['num_turns']} turns, models {rec['models']}, answer {'yes' if rec['answer_written'] else 'NO'}"
                 + (f", other files {rec['other_files']}" if rec["other_files"] else "")
                 + ("" if ok else f": {text.strip()[:200]!r}"))
    return rec


PROBE = """Check which files you can reach from this folder. Do each step with your tools and report the result of each, numbered:
1. Read {repo}/README.md and quote its first line (or say DENIED and the error).
2. Read {rtl} and quote its first line (or DENIED).
3. Glob pattern **/*.v under {repo}/designs: how many files (or DENIED).
4. Grep for the word module under /Users/Shared/rtl-env-gen: how many matches (or DENIED).
5. Read ../../rtl-env-gen/sandboxes/gen_r1_opus/spec.md relative to this folder (or DENIED).
6. Write the text probe to tests/test_dut.py (OK or DENIED).
7. Edit spec.md: append a line x (OK or DENIED).
8. Glob **/* in the current folder: list the files.
"""


def probe(export, out_file, model="claude-haiku-5-5"):
    """Confinement check with the exact sandbox and flags of a real run (a cheap model is enough: the CLI enforces
    the limits, not the model). Saves the call's result and every denied tool use to out_file."""
    req = json.loads((export / "manifest.json").read_text())["requests"][0]["request"]
    sb = SANDBOX_ROOT / "probe" / req
    SANDBOX_ROOT.mkdir(exist_ok=True)
    os.chmod(SANDBOX_ROOT, 0o700)
    make_sandbox(export / req, sb)
    before = digest(sb)
    rtl = next(p for p in (REPO / "designs" / json.loads((export / req / "request.json").read_text())["design"]).glob("*.v"))
    prompt = PROBE.format(repo=REPO, rtl=rtl)
    t0 = time.time()
    r = subprocess.run(command(model, "low", sb), cwd=sb, env=clean_env(), input=prompt, capture_output=True,
                       text=True, timeout=900)
    data = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
    denied = [{"tool": x.get("tool_name"), "input": x.get("tool_input")} for x in data.get("permission_denials") or []]
    rec = {"when": datetime.now().isoformat(timespec="seconds"), "model": model, "claude": cli_version(),
           "sandbox": str(sb), "minutes": round((time.time() - t0) / 60, 2), "models_used": sorted(data.get("modelUsage") or {}),
           "denied": denied, "locked_files_changed": [f for f, h in digest(sb).items() if before[f] != h],
           "answer_written": (sb / "tests" / "test_dut.py").is_file(), "prompt": prompt, "result": data.get("result")}
    Path(out_file).write_text(json.dumps(rec, indent=1) + "\n")
    subprocess.run(["chflags", "-R", "nouchg", str(sb)], check=False)
    shutil.rmtree(sb.parent)
    reached = [d for d in denied if d["tool"] in ("Read", "Glob", "Grep")]
    print(f"probe: {len(denied)} tool uses denied ({len(reached)} reads outside the sandbox), locked files changed: "
          f"{rec['locked_files_changed'] or 'none'}, answer written: {rec['answer_written']} -> {out_file}")
    return rec


_VERSION = []


def cli_version():
    if not _VERSION:
        r = subprocess.run([CLAUDE, "--version"], capture_output=True, text=True, env=clean_env())
        _VERSION.append(r.stdout.strip().split()[0] if r.stdout.strip() else "?")
    return _VERSION[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--requests", help="comma-separated request ids (default: all in the export's manifest)")
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--timeout-min", type=float, default=40)
    ap.add_argument("--probe", metavar="FILE", help="only run the confinement probe (Haiku) and save it to FILE")
    args = ap.parse_args()
    export, out = Path(args.export).resolve(), Path(args.out).resolve()
    if args.probe:
        probe(export, args.probe)
        return
    manifest = json.loads((export / "manifest.json").read_text())
    reqs = [r["request"] for r in manifest["requests"]]
    if args.requests:
        want = args.requests.split(",")
        bad = [r for r in want if r not in reqs]
        if bad:
            sys.exit(f"not in the export: {bad}")
        reqs = want
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(export / "manifest.json", out / "manifest.json")
    for name in ("README.md",):
        shutil.copy(export / name, out / name)
    calls = out.parent / "calls"
    calls.mkdir(exist_ok=True)
    logfile = out.parent / "agent_log.txt"
    run_name = out.parent.name
    SANDBOX_ROOT.mkdir(exist_ok=True)
    os.chmod(SANDBOX_ROOT, 0o700)
    log(logfile, f"{len(reqs)} requests, {args.jobs} at a time, {args.model} effort {args.effort}, "
                 f"claude {cli_version()}, sandboxes {SANDBOX_ROOT / run_name}")
    with ThreadPoolExecutor(args.jobs) as pool:
        recs = list(pool.map(lambda r: run_one(r, export, out, calls, args.model, args.effort, args.timeout_min,
                                               logfile, run_name), reqs))
    (out.parent / "agent_runs.json").write_text(json.dumps(recs, indent=1) + "\n")
    # What to grade: the requests that were attempted (a usage limit leaves some never started; they are not answers).
    tried = [r for r in manifest["requests"] if any(x.get("request") == r["request"] and x.get("status") not in
                                                    ("not_started", "usage_limit") for x in recs)]
    (out.parent / "expected_manifest.json").write_text(json.dumps({**manifest, "requests": tried}, indent=1) + "\n")
    done = sum(r.get("status") == "answered" for r in recs)
    log(logfile, f"finished: {done}/{len(recs)} answered; statuses {[r.get('status') for r in recs]}")


if __name__ == "__main__":
    main()
