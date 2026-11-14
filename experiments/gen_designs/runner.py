#!/usr/bin/env python3
"""Overnight run: AI-generated designs, cross-solved (spec: RUN_OVERNIGHT.md).

    python3 experiments/gen_designs/runner.py full       # the 6 designs, resumable (state.json)
    python3 experiments/gen_designs/runner.py smoke      # one throwaway seed, gen_smoke (smoke/state.json)
    python3 experiments/gen_designs/runner.py report     # rewrite REPORT.md from state.json

Per design: generate (claude -p in a sandbox) -> gates (check.sh, run by this script) -> install
(designs/<seed>/, tasks_gen/<seed>/) -> probe (4 Terra suites; SPEC DISPUTES and TOO EASY retries)
-> final (8 suites each from Opus, Fable, Terra; 40 hidden bugs). Rounds run in order; the two
designs of a round run in parallel; at most 3 Claude calls at once; Terra asks one at a time.
Everything is logged to log.txt and kept in state.json, so a restart resumes where it stopped.
"""

import argparse
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
G = ROOT / "experiments" / "gen_designs"
sys.path.insert(0, str(ROOT / "scripts"))
import run_testgen as rt                     # noqa: E402  (SYSTEM, extract, SUITE_PROMPT_VERSION)

SBX = Path("/Users/Shared/rtl-gen-fresh/sandboxes")     # experiments/gen_designs/sandboxes links here
SOLVER_CWD = Path("/Users/Shared/rtl-gen-fresh/solver_cwd")
CLAUDE = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
DOCKER = shutil.which("docker") or "/usr/local/bin/docker"
TERRA = "openai:gpt-6.1-terra"
MODEL_ALIAS = {"opus": "opus", "fable": "fable"}
MODEL_ID = {"opus": "claude-opus-5-5", "fable": "claude-fable-5-2"}
TERRA_CAP = 15.0
PRICE_IN, PRICE_OUT = 2, 10
MAX_LIMIT_WAITS = 8
LIMIT_WAIT_S = 30 * 60

BRIEFS = {
    1: ("gen_uart", ["rxd_i", "txd_o"],
        "A UART in the style of a 16550: 16-entry TX and RX FIFOs; 16-bit baud divisor with 16x oversampling; 5 to 8 "
        "data bits, none/even/odd/stick parity, 1 or 2 stop bits; majority-vote sampling and a glitch filter on the "
        "receive pin; per-character parity, framing and break flags stored with the data; receiver timeout based on "
        "character time; programmable RX FIFO trigger level; overrun; interrupt identification with fixed "
        "priorities; internal loopback. Pins: `rxd_i`, `txd_o`, `IRQ`."),
    2: ("gen_spiflash", ["sck_o", "cs_n_o", "mosi_o", "miso_i"],
        "A SPI NOR flash controller: software command register (opcode, 0/3/4 address bytes, 0 to 15 dummy cycles, "
        "data length, direction); SCK divider; SPI modes 0 and 3; programmable chip-select setup, hold and minimum "
        "deselect times; 8-entry TX and RX data FIFOs with backpressure; automatic status polling (repeat a status "
        "read at a programmable interval until a chosen bit clears, with a timeout); done, error and timeout "
        "interrupts; abort. Pins: `sck_o`, `cs_n_o`, `mosi_o`, `miso_i`, `IRQ`."),
    3: ("gen_timer", ["cap_i", "pwm_o"],
        "A general-purpose timer in the style of a microcontroller timer: 32-bit counter, 16-bit prescaler; up, down "
        "and center-aligned modes; 4 channels, each capture or compare/PWM; capture input filter (programmable sample "
        "count) and edge select; preload (shadow) registers applied at the update event; software update event; "
        "one-pulse mode; per-channel flags, write-1-to-clear, with overcapture flags; interrupt enables. Pins: "
        "`cap_i[3:0]`, `pwm_o[3:0]`, `IRQ`."),
}

GEN_TOOLS = "Read,Write,Edit,Bash"
GEN_ALLOWED = "Bash(./check.sh),Read,Write,Edit"
GEN_DENIED = "Bash(git:*),Write(./check.sh),Edit(./check.sh),Write(./TASK.md),Edit(./TASK.md)"


class Mode:
    def __init__(self, name):
        self.name = name
        base = G if name == "full" else G / "smoke"
        base.mkdir(parents=True, exist_ok=True)
        self.base = base
        self.state_path = base / "state.json"
        self.log_path = base / "log.txt"
        self.report_path = base / "REPORT.md"
        self.calls = base / "calls"
        self.snapshots = base / "snapshots"
        self.staging = base / "staging"
        self.results = ROOT / "results" / "gen" / ("" if name == "full" else "smoke_fresh")
        self.effort_gen = "xhigh" if name == "full" else "medium"
        self.probe_samples = 4 if name == "full" else 1
        self.final_samples = 8 if name == "full" else 1


M = None
STATE = {}
LOCK = threading.RLock()
CLAUDE_SEM = threading.BoundedSemaphore(3)
TERRA_LOCK = threading.Lock()
HEAVY_SEM = threading.BoundedSemaphore(1)       # gates and grading run one at a time
STOP = threading.Event()
CHILDREN = set()
LIMIT = {"until": 0.0}


class Stop(Exception):
    pass


class StepFailed(Exception):
    pass


# ---------------------------------------------------------------- state, log

def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg, seed=None):
    line = f"[{now()}] [{M.name}] " + (f"{seed}: " if seed else "") + msg
    with LOCK:
        with M.log_path.open("a") as f:
            f.write(line + "\n")
    print(line, flush=True)


def save():
    with LOCK:
        tmp = M.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(STATE, indent=1))
        tmp.replace(M.state_path)


def rel(p):
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def check_stop():
    if STOP.is_set():
        raise Stop(STATE.get("stopped", {}).get("reason", "stopped"))


def sleep(seconds):
    end = time.time() + seconds
    while time.time() < end:
        check_stop()
        time.sleep(min(10, max(0.1, end - time.time())))


def stop_run(reason):
    with LOCK:
        if not STOP.is_set():
            STATE["stopped"] = {"at": now(), "reason": reason}
            save()
            STOP.set()
            log(f"STOPPING THE RUN: {reason}")
    for pg in list(CHILDREN):
        try:
            os.killpg(pg, signal.SIGTERM)
        except Exception:
            pass


# ---------------------------------------------------------------- subprocesses

def run_proc(cmd, timeout, cwd=None, env=None, stdin_text=None, out_path=None):
    """Run in a new process group (killed on timeout or stop). Returns (rc, stdout, stderr, timed_out)."""
    check_stop()
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    CHILDREN.add(p.pid)
    timed_out = False
    try:
        out, err = p.communicate(stdin_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(p.pid, signal.SIGTERM)
            out, err = p.communicate(timeout=30)
        except Exception:
            os.killpg(p.pid, signal.SIGKILL)
            out, err = p.communicate()
    finally:
        CHILDREN.discard(p.pid)
    if out_path:
        Path(out_path).write_text(out or "")
        if err:
            Path(str(out_path) + ".stderr").write_text(err)
    check_stop()
    return p.returncode, out or "", err or "", timed_out


def docker_ok():
    try:
        return subprocess.run([DOCKER, "info"], capture_output=True, timeout=60).returncode == 0
    except Exception:
        return False


def clean_env(generator):
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TMPDIR") if k in os.environ}
    env.update(LANG="en_US.UTF-8", SHELL="/bin/zsh",
               PATH=":".join([str(Path(CLAUDE).parent), str(Path(DOCKER).parent), "/opt/homebrew/bin", "/usr/bin",
                              "/bin", "/usr/sbin", "/sbin"]))
    if generator:
        env.update(BASH_DEFAULT_TIMEOUT_MS="1500000", BASH_MAX_TIMEOUT_MS="1500000",
                   CLAUDE_CODE_DISABLE_BACKGROUND_TASKS="1")
    return env


# ---------------------------------------------------------------- claude

LIMIT_RE = re.compile(r"(usage|session|weekly|5-hour|hit your|plan).{0,40}limit|limit.{0,40}(reset|reached)", re.I)


def gen_cmd(maker, effort):
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", MODEL_ALIAS[maker], "--effort", effort, "--restricted",
            "--tools", GEN_TOOLS, "--allowedTools", GEN_ALLOWED, "--disallowedTools", GEN_DENIED,
            "--permission-mode", "dontAsk", "--strict-mcp-config", "--disable-slash-commands",
            "--no-session-persistence", "--output-format", "stream-json", "--verbose"]


def solver_cmd(maker):
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", MODEL_ALIAS[maker], "--effort", "medium", "--restricted",
            "--tools", "", "--system-prompt", rt.SYSTEM, "--permission-mode", "dontAsk", "--strict-mcp-config",
            "--disable-slash-commands", "--no-session-persistence", "--output-format", "json"]


def parse_claude(out):
    """The result event (json or stream-json), plus init info and tool uses when streamed."""
    result, init, tools = None, None, []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("type") == "result":
            result = d
        elif d.get("type") == "system" and d.get("subtype") == "init":
            init = d
        elif d.get("type") == "assistant":
            for c in d.get("message", {}).get("content", []):
                if c.get("type") == "tool_use":
                    inp = c.get("input", {})
                    tools.append(f"{c.get('name')}: " + str(inp.get("command") or inp.get("file_path") or "")[:120])
    return result, init, tools


def claude_call(seed, tag, maker, cmd, cwd, prompt, timeout, model_check=True):
    """One claude -p call with usage-limit waits. Returns the call record (ok True/False)."""
    with LOCK:
        n = STATE["call_counter"][seed] = STATE["call_counter"].get(seed, 0) + 1
    name = f"{n:03d}_{tag}"
    d = M.calls / seed
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.prompt.txt").write_text(prompt)
    while True:
        check_stop()
        wait = LIMIT["until"] - time.time()
        if wait > 0:
            sleep(wait)
            continue
        with CLAUDE_SEM:
            check_stop()
            start = time.time()
            started = datetime.now().isoformat(timespec="seconds")
            log(f"claude {tag} ({MODEL_ID[maker]}) started", seed)
            rc, out, err, timed_out = run_proc(cmd, timeout, cwd=cwd, env=clean_env("Bash" in cmd[cmd.index("--tools") + 1]),
                                               stdin_text=prompt, out_path=d / f"{name}.out.json")
            minutes = (time.time() - start) / 60
        res, init, tools = parse_claude(out)
        res = res or {}
        usage = res.get("usage") or {}
        mu = res.get("modelUsage") or {}
        text = res.get("result") or ""
        is_error = bool(res.get("is_error")) or not res
        limited = bool(is_error and (LIMIT_RE.search(text) or LIMIT_RE.search(err[-2000:]) or
                                     res.get("api_error_status") == 429))
        rec = {"seed": seed, "tag": tag, "name": name, "maker": maker, "start": started, "minutes": round(minutes, 2),
               "rc": rc, "timed_out": timed_out, "is_error": is_error, "subtype": res.get("subtype"),
               "num_turns": res.get("num_turns"), "duration_ms": res.get("duration_ms"),
               "models": sorted(mu), "input_tokens": usage.get("input_tokens", 0),
               "cache_read": usage.get("cache_read_input_tokens", 0),
               "cache_write": usage.get("cache_creation_input_tokens", 0),
               "output_tokens": usage.get("output_tokens", 0), "api_equiv_usd": res.get("total_cost_usd"),
               "denials": len(res.get("permission_denials") or []), "limited": limited,
               "error": (text if is_error else "")[:500] or err[-500:], "result_chars": len(text), "mode": M.name}
        if init:
            rec["init"] = {k: init.get(k) for k in ("model", "tools", "mcp_servers", "permissionMode", "apiKeySource",
                                                     "slash_commands", "skills", "memory_paths")}
            rec["init"]["plugins"] = [p.get("name") for p in init.get("plugins") or []]
        if tools:
            rec["tool_uses"] = len(tools)
            rec["check_runs"] = sum(t.startswith("Bash: ./check.sh") for t in tools)
            (d / f"{name}.tools.txt").write_text("\n".join(tools) + "\n")
        rec["ok"] = not is_error and not timed_out
        with LOCK:
            with (M.base / "calls.jsonl").open("a") as f:
                f.write(json.dumps(rec) + "\n")
        log(f"claude {tag} finished: {'ok' if rec['ok'] else 'FAILED'} in {minutes:.1f} min, out tokens "
            f"{rec['output_tokens']}, models {rec['models']}" + (f", error: {rec['error'][:200]}" if not rec["ok"] else ""), seed)
        if model_check and mu and MODEL_ID[maker] not in mu:
            stop_run(f"{tag}: asked for {MODEL_ALIAS[maker]} expecting {MODEL_ID[maker]}, got {sorted(mu)}")
            raise Stop("model mismatch")
        if limited:
            with LOCK:
                if LIMIT["until"] < time.time():
                    STATE["limit_waits"] = STATE.get("limit_waits", 0) + 1
                    save()
                    if STATE["limit_waits"] > MAX_LIMIT_WAITS:
                        stop_run(f"plan usage limit hit after {MAX_LIMIT_WAITS} waits of 30 minutes")
                        raise Stop("usage limit")
                    LIMIT["until"] = time.time() + LIMIT_WAIT_S
                    log(f"plan usage limit hit; waiting 30 minutes (wait {STATE['limit_waits']} of {MAX_LIMIT_WAITS})", seed)
            continue
        return rec


# ---------------------------------------------------------------- sandbox and prompts

def prompt_parts():
    text = (G / "generate_prompt.md").read_text()
    main, retries = text.rsplit("\n=== RETRY PROMPTS ===\n", 1)
    main = re.sub(r"^<!--.*?-->\s*", "", main, flags=re.S).strip() + "\n"
    parts = dict(re.findall(r"--- RETRY: ([A-Z ]+) ---\n(.*?)(?=\n--- RETRY: |\Z)", retries, re.S))
    return main, {k.strip(): v.strip() + "\n" for k, v in parts.items()}


def check_sh(d):
    sb = SBX / d["seed"]
    return f"""#!/bin/sh
# Gates for {d['seed']}: runs in the rtl-env container, no network, this folder read-only.
# Steps: rules, Icarus, Verilator lint, Yosys, golden-vs-golden differential check, build_tasks.py.
# Pass = all clean and at least 40 caught bugs. Exit 0 only on pass. Takes up to 20 minutes.
cd "$(dirname "$0")" || exit 2
exec {DOCKER} run --rm --network none \\
  -v "{sb}":/in:ro -v "{ROOT}/scripts":/work/scripts:ro -v "{G}/gate":/gate:ro \\
  rtl-env timeout 1230 python3 /gate/gate_inner.py --seed {d['seed']} --top {d['top']} \\
  --pins {",".join(d['pins'])} --jobs 5
"""


def setup_sandbox(d):
    sb = SBX / d["seed"]
    if (sb / "TASK.md").exists():
        return sb
    sb.mkdir(parents=True, exist_ok=True)
    main, _ = prompt_parts()
    task = main.replace("{SEED}", d["seed"]).replace("{TOP}", d["top"]).replace("{BRIEF}", BRIEFS[d["round"]][2])
    (sb / "TASK.md").write_text(task)
    ex = sb / "examples"
    ex.mkdir(exist_ok=True)
    for f in ("spec.md", "diff.json", "meta.json"):
        shutil.copy(ROOT / "designs" / "ef_gpio8" / f, ex / f)
    shutil.copy(G / "gate" / "diff_format.md", ex / "diff_format.md")
    refs = sb / "references"
    refs.mkdir(exist_ok=True)
    for src, dst in (("ef_uart", "uart_spec.md"), ("oc_i2c", "i2c_spec.md"), ("oc_ac97", "ac97_spec.md")):
        shutil.copy(ROOT / "designs" / src / "spec.md", refs / dst)
    (sb / "check.sh").write_text(check_sh(d))
    os.chmod(sb / "check.sh", 0o755)
    subprocess.run(["chflags", "uchg", str(sb / "check.sh"), str(sb / "TASK.md")], check=True)
    return sb


def design_files(d):
    return [f"{d['seed']}.v", "spec.md", "diff.json", "meta.json"]


def snapshot(d, label):
    sb = SBX / d["seed"]
    dst = M.snapshots / d["seed"] / label
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for f in design_files(d):
        if (sb / f).exists():
            shutil.copy(sb / f, dst / f)
    return rel(dst)


def restore(d, snap):
    sb = SBX / d["seed"]
    for f in design_files(d):
        src = ROOT / snap / f
        if src.exists():
            shutil.copy(src, sb / f)


# ---------------------------------------------------------------- steps

def step_generate(d):
    sb = setup_sandbox(d)
    np = d["next_prompt"]
    main, retries = prompt_parts()
    if np["kind"] == "initial":
        prompt = (sb / "TASK.md").read_text()
    else:
        key = {"gates": "GATES", "disputes": "SPEC DISPUTES", "too_easy": "TOO EASY"}[np["kind"]]
        prompt = retries[key]
        for k, v in np.get("fill", {}).items():
            prompt = prompt.replace("{" + k + "}", v)
    rec = claude_call(d["seed"], f"gen_{np['kind']}", d["maker"], gen_cmd(d["maker"], M.effort_gen), str(sb), prompt,
                      90 * 60)
    with LOCK:
        d["gen_calls"].append({k: rec.get(k) for k in ("name", "tag", "minutes", "input_tokens", "cache_read",
                                                     "cache_write", "output_tokens", "num_turns", "ok", "timed_out",
                                                     "models", "check_runs", "denials", "api_equiv_usd")})
        if rec.get("init"):
            d["last_init"] = rec["init"]
    if not rec["ok"] and not rec["timed_out"]:
        raise StepFailed(f"generator call failed: {rec['error'][:300]}")
    if rec["timed_out"]:
        d["notes"].append(f"{rec['name']} hit the 90-minute limit; its files were gated as they were")
    with LOCK:
        d["snap_count"] = d.get("snap_count", 0) + 1
        d["last_snapshot"] = snapshot(d, f"{d['snap_count']:02d}_{np['kind']}")
        d["stage"] = "gate"
    save()


def run_gate(d):
    sb = SBX / d["seed"]
    out = M.staging / d["seed"]
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    cmd = [DOCKER, "run", "--rm", "--network", "none", "-v", f"{sb}:/in:ro", "-v", f"{ROOT}/scripts:/work/scripts:ro",
           "-v", f"{G}/gate:/gate:ro", "-v", f"{out}:/out", "rtl-env", "timeout", "1230", "python3",
           "/gate/gate_inner.py", "--seed", d["seed"], "--top", d["top"], "--pins", ",".join(d["pins"]), "--jobs", "8",
           "--out", "/out"]
    with HEAVY_SEM:
        t = time.time()
        rc, so, se, to = run_proc(cmd, 25 * 60)
    text = so.strip() or se[-3000:]
    if to or rc == 124:
        text += "\nRESULT: FAIL (check.sh did not finish within its 20-minute limit; make the design's checks faster)"
    summary = json.loads((out / "gate.json").read_text()) if (out / "gate.json").exists() else {}
    return rc == 0 and not to, text, summary, (time.time() - t) / 60


def step_gate(d):
    if not docker_ok():
        raise StepFailed("docker is not running")
    ok, text, summary, mins = run_gate(d)
    with LOCK:
        d["gate_runs"] = d.get("gate_runs", 0) + 1
        (M.calls / d["seed"]).mkdir(parents=True, exist_ok=True)
        (M.calls / d["seed"] / f"gate_{d['gate_runs']:02d}.txt").write_text(text + "\n")
    log(f"gate run {d['gate_runs']}: {'PASS' if ok else 'FAIL'} in {mins:.1f} min (caught {summary.get('caught')}, "
        f"bug tasks {summary.get('bug_tasks')}, lines {summary.get('lines')})", d["seed"])
    if not summary and not ok and "RESULT:" not in text:
        raise StepFailed(f"gate did not run: {text[-300:]}")
    with LOCK:
        if ok:
            d["pending_gate"] = {"lines": summary.get("lines"), "caught": summary.get("caught"),
                                 "bug_tasks": summary.get("bug_tasks"), "survivors": summary.get("survivors"),
                                 "snapshot": d["last_snapshot"]}
            d["stage"] = "install"
        elif d["gate_retries_ep"] < 3:
            d["gate_retries_ep"] += 1
            d["gate_retries_total"] += 1
            d["next_prompt"] = {"kind": "gates", "fill": {"CHECK_OUTPUT": text}}
            d["stage"] = "gen"
        elif not d["versions"]:
            drop(d, "gates still failing after 3 gate retries")
        else:
            restore(d, d["versions"][-1]["snapshot"])
            d["notes"].append(f"regeneration ({d['next_prompt']['kind']}) still failed gates after 3 retries; "
                              f"kept version {len(d['versions'])}")
            log(f"regeneration failed gates 3 times; keeping installed version {len(d['versions'])}", d["seed"])
            d["disputes_used"], d["too_easy_used"] = max(d["disputes_used"], 1), 2
            d["stage"] = "final"
    save()


def drop(d, why):
    d["stage"] = "dropped"
    d["drop_reason"] = why
    log(f"DROPPED: {why}", d["seed"])


def step_install(d):
    seed, top = d["seed"], d["top"]
    sb = SBX / seed
    snap = ROOT / d["pending_gate"]["snapshot"]
    for f in design_files(d):         # the gated files must be what is installed
        if (sb / f).read_bytes() != (snap / f).read_bytes():
            raise StepFailed(f"{f} changed after gating")
    dst = ROOT / "designs" / seed
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    shutil.copy(sb / f"{seed}.v", dst / f"{top}.v")      # build_tasks.py reads designs/<seed>/<top>.v
    for f in ("spec.md", "diff.json", "meta.json"):
        shutil.copy(sb / f, dst / f)
    tdst = ROOT / "tasks_gen" / seed
    if tdst.exists():
        shutil.rmtree(tdst)
    shutil.copytree(M.staging / seed / "tasks", tdst)   # build_tasks.py output of the gate run on these files
    with LOCK:
        v = dict(d["pending_gate"], v=len(d["versions"]) + 1, installed=now(),
                 made_by=d["next_prompt"]["kind"] if d["versions"] else "initial")
        d["versions"].append(v)
        d["gate_retries_ep"] = 0
        d["stage"] = "probe"
    log(f"installed version {v['v']}: {v['lines']} lines, {v['caught']} caught bugs, "
        f"{len(list(tdst.glob('t_*')))} tasks", seed)
    save()


def terra_spent():
    total = 0.0
    for base in (ROOT / "results" / "gen" / "probe", ROOT / "results" / "gen" / "final",
                 ROOT / "results" / "gen" / "smoke_fresh"):
        for f in base.rglob("answers.jsonl") if base.exists() else []:
            cfg = json.loads((f.parent / "config.json").read_text())
            if cfg.get("model") != TERRA:
                continue
            for l in f.read_text().splitlines():
                if l.strip():
                    total += json.loads(l).get("cost", 0) or 0
    return total


def terra_ask(seed, samples, results_dir):
    """run_testgen.py ask for one seed; returns the run dir. One ask at a time, inside the $15 cap."""
    with TERRA_LOCK:
        check_stop()
        spent = terra_spent()
        left = TERRA_CAP - spent - STATE.get("terra_unrecorded", 0)
        if left < 0.5:
            raise StepFailed(f"Terra cap: ${spent:.2f} spent of ${TERRA_CAP}")
        results_dir.mkdir(parents=True, exist_ok=True)
        existing = sorted(results_dir.glob("testgen_*"))
        base = ["--model", TERRA, "--effort", "medium", "--price-in", str(PRICE_IN), "--price-out", str(PRICE_OUT),
                "--budget", f"{left:.2f}"]
        if existing:
            args = ["ask", "--resume", f"/work/{rel(existing[-1])}", "--budget", f"{left:.2f}", "--yes"]
        else:
            args = ["ask"] + base + ["--mode", "suite", "--samples", str(samples), "--seeds", seed, "--tasks",
                                     f"/work/tasks_gen/{seed}", "--results-dir", f"/work/{rel(results_dir)}", "--yes"]
        cmd = [DOCKER, "run", "--rm", "--env-file", str(ROOT / ".env"), "-v", f"{ROOT}:/work", "rtl-env", "python3",
               "scripts/run_testgen.py"] + args
        log(f"Terra ask: {samples} suites, ${left:.2f} left of the cap", seed)
        rc, out, err, to = run_proc(cmd, 90 * 60)
        (results_dir / "ask_stdout.txt").write_text(out + ("\n--- stderr\n" + err[-3000:] if err else ""))
        runs = sorted(results_dir.glob("testgen_*"))
        if to:
            with LOCK:      # requests in flight were not recorded: count their worst case against the cap
                STATE["terra_unrecorded"] = STATE.get("terra_unrecorded", 0) + 0.3 * samples
        if not runs:
            raise StepFailed(f"Terra ask made no run dir (rc {rc}): {(err or out)[-300:]}")
        rows = rt.read_rows(runs[-1] / "answers.jsonl")
        ok = [r for r in rows if r["status"] == "answered"]
        log(f"Terra ask done: {len(ok)}/{samples} answered, total Terra spend now ${terra_spent():.2f}", seed)
        if len(ok) < samples:
            raise StepFailed(f"Terra ask answered {len(ok)}/{samples} (rc {rc}): {out[-300:]}")
        return runs[-1]


def grade(run_dir):
    cmd = [DOCKER, "run", "--rm", "--network", "none", "-v", f"{ROOT}/scripts:/work/scripts:ro",
           "-v", f"{ROOT}/tasks_gen:/work/tasks_gen:ro", "-v", f"{ROOT}/results/gen:/work/results/gen", "rtl-env",
           "python3", "scripts/run_testgen.py", "grade", rel(run_dir), "--mutants", "40", "--jobs", "8"]
    with HEAVY_SEM:
        rc, out, err, to = run_proc(cmd, 120 * 60)
    (run_dir / "grade_stdout.txt").write_text(out + ("\n--- stderr\n" + err[-3000:] if err else ""))
    if rc != 0 or to or not (run_dir / "summary.txt").exists():
        raise StepFailed(f"grade failed (rc {rc}, timeout {to}): {(err or out)[-300:]}")
    rows = rt.read_rows(run_dir / "results.jsonl")
    n = max(len(rows), 1)
    return {"run_dir": rel(run_dir), "n": len(rows),
            "strict": [round(r["score"], 4) for r in rows], "partial": [round(r["partial_score"], 4) for r in rows],
            "mean_strict": sum(r["score"] for r in rows) / n, "mean_partial": sum(r["partial_score"] for r in rows) / n,
            "fails_golden": sum(r["status"] == "fails_golden" for r in rows),
            "statuses": [r["status"] for r in rows]}


def golden_failures(run_dir):
    out = run_dir / "golden_failures.json"
    if out.exists():
        return json.loads(out.read_text())
    cmd = [DOCKER, "run", "--rm", "--network", "none", "-v", f"{ROOT}/scripts:/work/scripts:ro",
           "-v", f"{ROOT}/tasks_gen:/work/tasks_gen:ro", "-v", f"{ROOT}/results/gen:/work/results/gen",
           "-v", f"{G}/gate:/gate:ro", "rtl-env", "python3", "/gate/inner_tools.py", "golden_failures",
           f"/work/{rel(run_dir)}", f"/work/{rel(out)}"]
    with HEAVY_SEM:
        rc, so, se, to = run_proc(cmd, 30 * 60)
    if rc != 0 or not out.exists():
        raise StepFailed(f"golden_failures failed: {(se or so)[-300:]}")
    return json.loads(out.read_text())


def failures_text(rows, limit=40):
    parts, n = [], 0
    for r in rows:
        for f in r["failures"]:
            n += 1
            if n > limit:
                continue
            trace = "\n".join("    " + l for l in f["trace"].splitlines()[-14:])
            parts.append(f"{n}. Suite {r['task_id']}, test `{f['test']}`\n   Assertion message: {f['message'] or '(none)'}\n"
                         f"   Failure detail (expected vs actual, from the test log):\n{trace or '    (none)'}")
    if n > limit:
        parts.append(f"({n - limit} more failures not shown)")
    return "\n\n".join(parts)


def step_probe(d):
    seed = d["seed"]
    v = d["versions"][-1]
    rdir = M.results / "probe" / f"{seed}_v{v['v']}"
    if not v.get("probe_run"):
        run = terra_ask(seed, M.probe_samples, rdir)
        with LOCK:
            v["probe_run"] = rel(run)
        save()
    run = ROOT / v["probe_run"]
    if not v.get("probe"):
        g = grade(run)
        with LOCK:
            v["probe"] = g
        save()
        log(f"probe v{v['v']}: strict mean {100 * g['mean_strict']:.1f}%, partial {100 * g['mean_partial']:.1f}%, "
            f"failed golden {g['fails_golden']}/{g['n']}, each {g['strict']}", seed)
    g = v["probe"]
    gf = golden_failures(run) if g["fails_golden"] and d["disputes_used"] < 1 else []
    with LOCK:
        if gf and failures_text(gf) and d["disputes_used"] < 1:
            d["disputes_used"] += 1
            d["next_prompt"] = {"kind": "disputes", "fill": {"GOLDEN_FAILURES": failures_text(gf)}}
            d["stage"] = "gen"
            log(f"probe v{v['v']}: {sum(len(r['failures']) for r in gf)} checks failed on golden -> SPEC DISPUTES", seed)
        elif g["mean_strict"] >= 0.75 and d["too_easy_used"] < 2:
            d["too_easy_used"] += 1
            pct = f"{100 * g['mean_strict']:.0f}"
            d["next_prompt"] = {"kind": "too_easy", "fill": {"CAUGHT_PCT": pct}}
            d["stage"] = "gen"
            log(f"probe v{v['v']}: mean strict {pct}% >= 75% -> TOO EASY ({d['too_easy_used']} of 2)", seed)
        else:
            d["stage"] = "final"
    save()


def claude_run_dir(seed, maker, base):
    runs = sorted(base.glob(f"testgen_claude-{MODEL_ID[maker]}_*"))
    if runs:
        return runs[-1]
    run = base / f"testgen_claude-{MODEL_ID[maker]}_{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run.mkdir(parents=True)
    config = {"model": f"claude:{MODEL_ID[maker]}", "effort": "medium", "mode": "suite",
              "prompt_version": rt.SUITE_PROMPT_VERSION, "started": datetime.now().isoformat(timespec="seconds"),
              "tasks": f"/work/tasks_gen/{seed}", "seeds": seed, "per_seed": 5, "samples": M.final_samples,
              "max_output": None, "price_in": 0, "price_out": 0, "budget": 0,
              "via": "claude -p on the subscription: " + " ".join(solver_cmd(maker)[3:]).replace(rt.SYSTEM, "<SYSTEM>")}
    (run / "config.json").write_text(json.dumps(config, indent=2) + "\n")
    return run


def solver_prompts(seed, base):
    out = base / "prompts.json"
    if not out.exists():
        cmd = [DOCKER, "run", "--rm", "--network", "none", "-v", f"{ROOT}/scripts:/work/scripts:ro",
               "-v", f"{ROOT}/tasks_gen:/work/tasks_gen:ro", "-v", f"{base}:/out", "-v", f"{G}/gate:/gate:ro", "rtl-env",
               "python3", "/gate/inner_tools.py", "prompts", f"/work/tasks_gen/{seed}", seed, str(M.final_samples),
               "/out/prompts.json"]
        rc, so, se, to = run_proc(cmd, 600)
        if rc != 0 or not out.exists():
            raise StepFailed(f"prompt build failed: {(se or so)[-300:]}")
    p = json.loads(out.read_text())
    assert p["system"] == rt.SYSTEM
    return p["units"]


def claude_solve(d, maker, base):
    seed = d["seed"]
    run = claude_run_dir(seed, maker, base)
    units = solver_prompts(seed, base)
    lock = threading.Lock()
    done = {r["task_id"] for r in rt.read_rows(run / "answers.jsonl") if r["status"] == "answered"}
    todo = [u for u in units if u["task_id"] not in done]

    def one(u):
        for attempt in range(2):
            rec = claude_call(seed, f"solve_{maker}_{u['task_id'].split('#')[1]}", maker, solver_cmd(maker),
                              str(SOLVER_CWD), u["prompt"], 20 * 60)
            if rec["ok"]:
                break
            if attempt == 0:
                sleep(120)
        out = json.loads((M.calls / seed / f"{rec['name']}.out.json").read_text() or "{}") if rec["ok"] else {}
        answer = out.get("result", "")
        row = {"task_id": u["task_id"], "seed": u["seed"], "task_type": "suite", "label": "suite",
               "prompt_task": u["prompt_task"]}
        if rec["ok"] and answer:
            row.update(status="answered", prompt_tokens=rec["input_tokens"] + rec["cache_read"] + rec["cache_write"],
                       output_tokens=rec["output_tokens"], reasoning_tokens=0, hit_token_limit=False, answer=answer,
                       thinking="", code=rt.extract(answer), cost=0.0,
                       claude={k: rec[k] for k in ("name", "minutes", "models", "num_turns")})
        else:
            row.update(status="error", reason=f"claude call failed: {rec['error'][:300]}", cost=0.0,
                       claude={k: rec[k] for k in ("name", "minutes", "models", "timed_out")})
        with lock:
            with (run / "answers.jsonl").open("a") as f:
                f.write(json.dumps(row) + "\n")
        return row

    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(one, todo))
    answered = {r["task_id"] for r in rt.read_rows(run / "answers.jsonl") if r["status"] == "answered"}
    if not answered:
        raise StepFailed(f"no {maker} suite was answered")
    if len(answered) < len(units):
        d["notes"].append(f"{maker}: {len(answered)}/{len(units)} final suites answered")
    return run


def step_final(d):
    seed = d["seed"]
    base = M.results / "final" / seed
    base.mkdir(parents=True, exist_ok=True)
    f = d.setdefault("final", {})
    errors = []

    def solver(who):
        try:
            if who in f and f[who].get("grade"):
                return
            if who == "terra":
                run = terra_ask(seed, M.final_samples, base / "terra")
            else:
                run = claude_solve(d, who, base)
            with LOCK:
                f[who] = {"run_dir": rel(run)}
            save()
            g = grade(run)
            with LOCK:
                f[who]["grade"] = g
            save()
            log(f"final {who}: strict mean {100 * g['mean_strict']:.1f}%, partial {100 * g['mean_partial']:.1f}%, "
                f"failed golden {g['fails_golden']}/{g['n']}", seed)
        except Stop:
            raise
        except Exception as e:
            errors.append(f"{who}: {e}")
            log(f"final {who} error: {e}\n{traceback.format_exc()[-1500:]}", seed)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(solver, ["terra", "opus", "fable"]))
    check_stop()
    if errors:
        raise StepFailed("; ".join(errors))
    spec_error_groups(d)
    with LOCK:
        d["stage"] = "done"
        d["finished"] = now()
    save()


def spec_error_groups(d):
    """Checks that failed on golden in the final suites, grouped by behavior by an Opus call (no tools)."""
    if d.get("spec_errors") is not None:
        return
    rows = []
    for who, f in d["final"].items():
        g = f.get("grade") or {}
        if g.get("fails_golden"):
            for r in golden_failures(ROOT / f["run_dir"]):
                for x in r["failures"]:
                    rows.append({"solver": who, "suite": r["task_id"], "test": x["test"], "message": x["message"][:400],
                                 "detail": "\n".join(x["trace"].splitlines()[-6:])[:600]})
    if not rows:
        d["spec_errors"] = []
        save()
        return
    listing = "\n".join(f"[{i}] solver={r['solver']} suite={r['suite']} test={r['test']}\n    message: {r['message']}\n"
                        f"    detail: {r['detail']}" for i, r in enumerate(rows))
    prompt = ("Below are test checks, written by three different solvers from the same hardware spec, that failed when "
              "run on the reference RTL. Group them by the behavior being checked (same register/flag/timing rule), so "
              "that each group is one disputed behavior. Reply with only a JSON list, no prose, like "
              '[{"behavior": "<one line>", "items": [0, 3, 7]}]. Every item index must appear in exactly one group.\n\n'
              + listing)
    cmd = ["caffeinate", "-i", CLAUDE, "-p", "--model", "opus", "--effort", "medium", "--restricted", "--tools", "",
           "--permission-mode", "dontAsk", "--strict-mcp-config", "--disable-slash-commands",
           "--no-session-persistence", "--output-format", "json"]
    rec = claude_call(d["seed"], "group_golden_failures", "opus", cmd, str(SOLVER_CWD), prompt, 20 * 60)
    groups = []
    try:
        out = json.loads((M.calls / d["seed"] / f"{rec['name']}.out.json").read_text())
        m = re.search(r"\[.*\]", out.get("result", ""), re.S)
        for gr in json.loads(m.group(0)):
            items = [rows[i] for i in gr.get("items", []) if isinstance(i, int) and 0 <= i < len(rows)]
            solvers = sorted({x["solver"] for x in items})
            groups.append({"behavior": gr.get("behavior", ""), "solvers": solvers, "count": len(items),
                           "messages": [f"{x['solver']} {x['test']}: {x['message'][:200]}" for x in items[:6]]})
    except Exception as e:
        groups = [{"behavior": f"(grouping failed: {e})", "solvers": [], "count": len(rows), "messages": []}]
    d["spec_errors"] = groups
    save()


STEPS = {"gen": step_generate, "gate": step_gate, "install": step_install, "probe": step_probe, "final": step_final}


def advance(d):
    seed = d["seed"]
    while d["stage"] not in ("done", "dropped"):
        check_stop()
        stage = d["stage"]
        try:
            STEPS[stage](d)
            with LOCK:
                d["fails"][stage] = 0
        except Stop:
            return
        except Exception as e:
            with LOCK:
                d["fails"][stage] = d["fails"].get(stage, 0) + 1
                n = d["fails"][stage]
                d["notes"].append(f"{now()} step {stage} failed ({n}/3): {str(e)[:300]}")
                save()
            log(f"step {stage} failed ({n}/3): {e}\n{traceback.format_exc()[-1200:]}", seed)
            if n >= 3:
                with LOCK:
                    drop(d, f"step {stage} failed 3 times; last: {str(e)[:300]}")
                    save()
                return
            try:
                sleep(120 * n)
            except Stop:
                return
        write_report()


# ---------------------------------------------------------------- report

def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}"


def final_cell(d, who):
    g = (d.get("final", {}).get(who) or {}).get("grade")
    if not g:
        return "n/a"
    return f"{pct(g['mean_strict'])} / {pct(g['mean_partial'])} (n={g['n']}, FG {g['fails_golden']})"


def write_report():
    with LOCK:
        st = json.loads(json.dumps(STATE))
    designs = list(st.get("designs", {}).values())
    L = [f"# AI-generated designs, cross-solved{' (smoke test)' if M.name == 'smoke' else ''}", "",
         f"Started {st.get('started')}, report written {now()}."
         + (f" Run STOPPED: {st['stopped']['reason']} ({st['stopped']['at']})." if st.get("stopped") else "")
         + (" Run finished." if st.get("finished") else ""), "",
         "Scores are strict / partial % of 40 hidden bugs caught, mean over n suites; FG = suites with a check that "
         "failed on the golden design (strict 0). All results are unaudited: a low score is not trusted until its "
         "failures are checked.", "",
         "| design | made by | stage | lines | gate retries | caught bugs | probe strict % by version | Opus | Fable | Terra |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for d in designs:
        vs = d["versions"]
        last = vs[-1] if vs else {}
        probes = ", ".join(f"v{v['v']}: {pct(v['probe']['mean_strict'])} {v['probe']['strict']}"
                           for v in vs if v.get("probe")) or "n/a"
        regen = f" (+{d['disputes_used']} disputes, {d['too_easy_used']} too easy)"
        L.append(f"| {d['seed']} | {d['maker']} | {d['stage']} | {last.get('lines', 'n/a')} | {d['gate_retries_total']}"
                 f" | {last.get('caught', 'n/a')} ({last.get('bug_tasks', 'n/a')} bug tasks) | {probes}{regen} | "
                 f"{final_cell(d, 'opus')} | {final_cell(d, 'fable')} | {final_cell(d, 'terra')} |")
    L += ["", "## Own design vs the other model's design", ""]
    for who in ("opus", "fable"):
        own, other = [], []
        for d in designs:
            g = (d.get("final", {}).get(who) or {}).get("grade")
            if g:
                (own if d["maker"] == who else other).append(g["mean_strict"])
        mean = lambda xs: pct(sum(xs) / len(xs)) + "%" if xs else "n/a"
        L.append(f"- {who.capitalize()} as solver: own designs {mean(own)} strict over {len(own)} design(s); the other "
                 f"model's designs {mean(other)} over {len(other)}.")
    by_round = {}
    for d in designs:
        by_round.setdefault(d["round"], {})[d["maker"]] = d
    L.append("")
    for r, pair in sorted(by_round.items()):
        if len(pair) == 2:
            cells = []
            for who in ("opus", "fable"):
                for maker in ("opus", "fable"):
                    g = (pair[maker].get("final", {}).get(who) or {}).get("grade")
                    cells.append(f"{who} on {maker}'s {pct(g['mean_strict']) if g else 'n/a'}")
            L.append(f"- Round {r}: " + ", ".join(cells))
    L += ["", "## Hard designs (Terra final strict mean under 50%)", ""]
    hard = [d for d in designs if ((d.get("final", {}).get("terra") or {}).get("grade") or {}).get("mean_strict", 1) < 0.5]
    L += [f"- {d['seed']}: Terra {pct(d['final']['terra']['grade']['mean_strict'])}%" for d in hard] or ["none so far"]
    L += ["", "## Likely spec errors (unaudited)", "",
          "Checks that failed on the golden design in final suites, for 2 or more solvers on the same behavior "
          "(grouped by an Opus call; verify before trusting).", ""]
    any_se = False
    for d in designs:
        for gr in d.get("spec_errors") or []:
            if len(gr["solvers"]) >= 2:
                any_se = True
                L.append(f"- {d['seed']}: {gr['behavior']} ({', '.join(gr['solvers'])}; {gr['count']} checks)")
                L += [f"    - {m}" for m in gr["messages"]]
    if not any_se:
        L.append("none found so far")
    L += ["", "## Dropped designs", ""]
    L += [f"- {d['seed']}: {d['drop_reason']}" for d in designs if d["stage"] == "dropped"] or ["none"]
    notes = [(d["seed"], n) for d in designs for n in d["notes"]]
    if notes:
        L += ["", "## Notes", ""] + [f"- {s}: {n}" for s, n in notes]
    L += ["", "## Terra spend", "", f"${terra_spent():.2f} recorded in answers.jsonl files (cap ${TERRA_CAP:.0f}, "
          f"prices ${PRICE_IN}/${PRICE_OUT} per 1M tokens in/out; failed requests are charged at their worst case)"
          + (f", plus ${st.get('terra_unrecorded', 0):.2f} reserved for asks killed in flight" if st.get("terra_unrecorded") else "") + "."]
    calls = [json.loads(l) for l in (M.base / "calls.jsonl").read_text().splitlines()] if (M.base / "calls.jsonl").exists() else []
    L += ["", "## Claude usage", "", "Generator calls:", "",
          "| design | call | model | minutes | input tokens (incl. cache) | output tokens | turns | check.sh runs | ok |",
          "|---|---|---|---|---|---|---|---|---|"]
    for c in calls:
        if c["tag"].startswith("gen_"):
            L.append(f"| {c['seed']} | {c['name']} | {', '.join(c['models'])} | {c['minutes']} | "
                     f"{c['input_tokens'] + c['cache_read'] + c['cache_write']} | {c['output_tokens']} | {c['num_turns']} | "
                     f"{c.get('check_runs', 'n/a')} | {'yes' if c['ok'] else 'no'} |")
    L += ["", "Solver calls (one row per design and model; every call is in calls.jsonl):", "",
          "| design | model | calls | failed | minutes mean / max | input tokens mean | output tokens mean |",
          "|---|---|---|---|---|---|---|"]
    groups = {}
    for c in calls:
        if c["tag"].startswith("solve_"):
            groups.setdefault((c["seed"], c["maker"]), []).append(c)
    for (s, m), cs in groups.items():
        mins = [c["minutes"] for c in cs]
        L.append(f"| {s} | {MODEL_ID[m]} | {len(cs)} | {sum(not c['ok'] for c in cs)} | {sum(mins) / len(mins):.1f} / "
                 f"{max(mins):.1f} | {sum(c['input_tokens'] + c['cache_read'] + c['cache_write'] for c in cs) // len(cs)} | "
                 f"{sum(c['output_tokens'] for c in cs) // len(cs)} |")
    L += ["", f"Plan usage-limit waits: {st.get('limit_waits', 0)} of {MAX_LIMIT_WAITS}.", "", "## Exact flags", "",
          "Generator (cwd = the sandbox, prompt on stdin):", "", "```",
          " ".join(shlex_q(x) for x in gen_cmd("opus", M.effort_gen)).replace(CLAUDE, "claude").replace("--model opus", "--model <opus|fable>"),
          "```", "", "Solver (cwd = an empty folder, prompt from run_testgen.build_prompt on stdin):", "", "```",
          " ".join(shlex_q(x) for x in solver_cmd("opus")).replace(CLAUDE, "claude").replace("--model opus", "--model <opus|fable>"),
          "```", "",
          "Both run with a clean environment (HOME, USER, LOGNAME, TMPDIR, LANG, SHELL, PATH); generators also get "
          "BASH_DEFAULT_TIMEOUT_MS=BASH_MAX_TIMEOUT_MS=1500000 (check.sh can take 20 minutes) and "
          "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1. `--model opus` resolved to claude-opus-5-5 and `--model fable` to "
          "claude-fable-5-2 (checked on every call from modelUsage; a mismatch stops the run). Call minutes are wall-clock "
          "time and include any time the Mac was asleep.", "",
          "Changes from RUN_OVERNIGHT.md: see DEVIATIONS in experiments/gen_designs/NOTES.md."]
    text = "\n".join(L) + "\n"
    text = text.replace("—", "-").replace("–", "-")
    M.report_path.write_text(text)


def shlex_q(x):
    import shlex
    return shlex.quote(x)


# ---------------------------------------------------------------- main

def new_design(seed, rnd, maker):
    top, pins, _ = BRIEFS[rnd]
    return {"seed": seed, "round": rnd, "maker": maker, "top": top, "pins": pins, "stage": "gen",
            "next_prompt": {"kind": "initial"}, "gen_calls": [], "versions": [], "gate_retries_ep": 0,
            "gate_retries_total": 0, "disputes_used": 0, "too_easy_used": 0, "final": {}, "notes": [], "fails": {}}


def main():
    global M, STATE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["full", "smoke", "report"])
    ap.add_argument("--smoke-report", action="store_true", help="with report: the smoke run's report")
    args = ap.parse_args()
    M = Mode("smoke" if args.mode == "smoke" or args.smoke_report else "full")
    if M.state_path.exists():
        STATE = json.loads(M.state_path.read_text())
    if args.mode == "report":
        write_report()
        print(M.report_path)
        return
    lockf = open(M.base / "runner.lock", "w")
    try:
        fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("another runner is already running in this mode")
    if not STATE:
        STATE = {"started": now(), "designs": {}, "call_counter": {}, "limit_waits": 0}
        if M.name == "smoke":
            STATE["designs"]["gen_smoke"] = new_design("gen_smoke", 1, "opus")
            STATE["designs"]["gen_smoke"].update(disputes_used=1, too_easy_used=2)   # smoke: one pass, no regenerations
        else:
            for r in (1, 2, 3):
                for maker in ("opus", "fable"):
                    STATE["designs"][f"gen_r{r}_{maker}"] = new_design(f"gen_r{r}_{maker}", r, maker)
    STATE.pop("stopped", None)
    STATE["runner_pid"] = os.getpid()
    save()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda s, f: threading.Thread(target=stop_run, args=(f"signal {s}",)).start())
    log(f"runner {M.name} started (pid {os.getpid()})")
    if not docker_ok():
        STATE["stopped"] = {"at": now(), "reason": "Docker is not running"}
        save()
        write_report()
        log("Docker is not running; stopping")
        return
    for r in sorted({d["round"] for d in STATE["designs"].values()}):
        ds = [d for d in STATE["designs"].values() if d["round"] == r]
        threads = [threading.Thread(target=advance, args=(d,), name=d["seed"]) for d in ds]
        for t in threads:
            t.start()
        while any(t.is_alive() for t in threads):
            time.sleep(5)
        if STOP.is_set():
            break
        log(f"round {r} complete: " + ", ".join(f"{d['seed']} {d['stage']}" for d in ds))
    if not STOP.is_set():
        STATE["finished"] = now()
        save()
    write_report()
    log(f"runner {M.name} finished" + (f" (stopped: {STATE['stopped']['reason']})" if STATE.get("stopped") else ""))


if __name__ == "__main__":
    main()
