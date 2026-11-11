#!/usr/bin/env python3
"""Overnight run: AI-generated APB designs, cross-solved. The spec is RUN_OVERNIGHT.md in this folder.

    python3 experiments/gen_designs/runner.py smoke [--stop-after gen]     # throwaway seed gen_smoke
    nohup caffeinate -i python3 experiments/gen_designs/runner.py run >> experiments/gen_designs/nohup.out 2>&1 &
    python3 experiments/gen_designs/runner.py report                        # rewrite REPORT.md from state.json
    python3 experiments/gen_designs/runner.py status

Resumable: every step's result is saved in state.json (state_smoke.json for the smoke test) before the next
step starts; rerunning continues where it stopped (a step that was running starts again). Log: log.txt.
Raw Claude JSON and prompts: calls/<seed>/. Generator outputs per call: snapshots/<seed>/.

Sandboxes live in /Users/Shared/rtl-env-gen/sandboxes (experiments/gen_designs/sandboxes links there):
Claude Code always asks before writing under /Users/swarchisk./ (the trailing dot), and in -p mode nobody
can answer, so a generator in the repo could not write any file.

Hard rules kept here: no git, never opens .env (only passes it to `docker run --env-file`), paid spend only
through run_testgen.py ask with --budget under a global $15 ledger, Claude only through `claude -p` on the
subscription, at most 3 Claude calls at once, capped retries with waits.
"""

import argparse
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from contextlib import ExitStack, contextmanager
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXP = REPO / "experiments" / "gen_designs"
sys.path.insert(0, str(REPO / "scripts"))
import run_testgen                      # noqa: E402  SYSTEM, build_prompt, extract, pick_units
from llm import worst_case_cost         # noqa: E402

SHARED = Path("/Users/Shared/rtl-env-gen")
SB_ROOT = SHARED / "sandboxes"
SOLVER_CWD = SHARED / "solver_cwd"
CLAUDE = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
MODELS = {"opus": "claude-opus-5-5", "fable": "claude-fable-5-2"}
TERRA = "openai:gpt-6.1-terra"
PRICE_IN, PRICE_OUT, MAX_OUTPUT = 2.0, 10.0, 24000
TERRA_CAP = 15.0
CLAUDE_SLOTS = 3
GEN_TIMEOUT, SOLVE_TIMEOUT = 90 * 60, 40 * 60   # solver: same as Terra's per-request deadline (llm.py, 2400 s)
LIMIT_WAIT, MAX_LIMIT_WAITS = 30 * 60, 8
MAX_GATE_RETRIES, MAX_DISPUTES, MAX_TOO_EASY, TOO_EASY = 3, 1, 2, 0.75
MAX_STEP_FAILURES = 3
MUTANTS = 40
GRADE_JOBS, BUILD_JOBS = 6, 6
GEN_CHECK_JOBS = 6                 # simulations per generator check.sh (the runner's own gate uses 8)
TERRA_ERROR_ROW_CAP = 16           # failed Terra requests per night before Terra pauses (each counts its worst case)
TERRA_JOBS = 4                     # Terra requests in flight per ask: an outage costs at most 4 failed rows per try
OUTAGE_WAITS = (15 * 60, 30 * 60)  # waits after a Terra ask that got only failed requests
LOCK_PATH = EXP / "runner.lock"    # one runner at a time, smoke or run
LOCK_FD = None
EXAMPLE_SEED = "ef_gpio8"
REFERENCES = {"uart_spec.md": "ef_uart", "i2c_spec.md": "oc_i2c", "ac97_spec.md": "oc_ac97"}

ROUNDS = [
    {"round": 1, "top": "gen_uart", "pins": "rxd_i:in:1,txd_o:out:1",
     "brief": "A UART in the style of a 16550: 16-entry TX and RX FIFOs; 16-bit baud divisor with 16x oversampling; "
              "5 to 8 data bits, none/even/odd/stick parity, 1 or 2 stop bits; majority-vote sampling and a glitch "
              "filter on the receive pin; per-character parity, framing and break flags stored with the data; receiver "
              "timeout based on character time; programmable RX FIFO trigger level; overrun; interrupt identification "
              "with fixed priorities; internal loopback. Pins: `rxd_i`, `txd_o`, `IRQ`."},
    {"round": 2, "top": "gen_spiflash", "pins": "sck_o:out:1,cs_n_o:out:1,mosi_o:out:1,miso_i:in:1",
     "brief": "A SPI NOR flash controller: software command register (opcode, 0/3/4 address bytes, 0 to 15 dummy "
              "cycles, data length, direction); SCK divider; SPI modes 0 and 3; programmable chip-select setup, hold "
              "and minimum deselect times; 8-entry TX and RX data FIFOs with backpressure; automatic status polling "
              "(repeat a status read at a programmable interval until a chosen bit clears, with a timeout); done, error "
              "and timeout interrupts; abort. Pins: `sck_o`, `cs_n_o`, `mosi_o`, `miso_i`, `IRQ`."},
    {"round": 3, "top": "gen_timer", "pins": "cap_i:in:4,pwm_o:out:4",
     "brief": "A general-purpose timer in the style of a microcontroller timer: 32-bit counter, 16-bit prescaler; up, "
              "down and center-aligned modes; 4 channels, each capture or compare/PWM; capture input filter "
              "(programmable sample count) and edge select; preload (shadow) registers applied at the update event; "
              "software update event; one-pulse mode; per-channel flags, write-1-to-clear, with overcapture flags; "
              "interrupt enables. Pins: `cap_i[3:0]`, `pwm_o[3:0]`, `IRQ`."},
]


class Mode:
    """Settings that differ between the real run and the smoke test."""

    def __init__(self, name):
        self.name = name
        smoke = name == "smoke"
        self.state_path = EXP / ("state_smoke.json" if smoke else "state.json")
        self.results = REPO / "results" / "gen" / ("smoke" if smoke else "")
        self.prefix = "[smoke] " if smoke else ""
        self.gen_effort = "medium" if smoke else "xhigh"
        self.probe_samples = 1 if smoke else 4
        self.final_samples = 1 if smoke else 8
        self.hardness_loop = not smoke


MODE = None
STOP = threading.Event()
STOP_REASON = [None]
LOG_LOCK, STATE_LOCK, CALLS_LOCK, ANS_LOCK = threading.Lock(), threading.RLock(), threading.Lock(), threading.Lock()
CLAUDE_POOL = None                             # PrioritySlots(CLAUDE_SLOTS), made below
HEAVY = threading.BoundedSemaphore(2)          # docker jobs started by the runner (gate, build, grade)
QUIET = threading.Lock()                       # a regrade that holds both HEAVY slots
CHILDREN = {}                                  # pid -> what, for every running subprocess group
STATE = {}


class Stopped(Exception):
    pass


class PrioritySlots:
    """At most n holders. A high-priority request (generator or grouping call) is served before any waiting
    low-priority one (solver), so a round's critical path never queues behind a design's 16 solver calls."""

    def __init__(self, n):
        self.free, self.high_waiting, self.cond = n, 0, threading.Condition()

    @contextmanager
    def slot(self, high):
        with self.cond:
            self.high_waiting += int(high)
            try:
                while self.free == 0 or (not high and self.high_waiting > 0):
                    if STOP.is_set():
                        raise Stopped(STOP_REASON[0])
                    self.cond.wait(10)
                self.free -= 1
            finally:
                self.high_waiting -= int(high)
                self.cond.notify_all()
        try:
            yield
        finally:
            with self.cond:
                self.free += 1
                self.cond.notify_all()


CLAUDE_POOL = PrioritySlots(CLAUDE_SLOTS)


# ---------------------------------------------------------------- basics
def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    line = f"[{now()}] {MODE.prefix if MODE else ''}{msg}"
    with LOG_LOCK:
        with (EXP / "log.txt").open("a") as f:
            f.write(line + "\n")
        try:
            print(line, flush=True)
        except OSError:
            pass


def save_state():
    with STATE_LOCK:
        for attempt in range(20):        # indent= uses the pure-Python encoder; retry if another thread mutates
            try:
                text = json.dumps(STATE, indent=1) + "\n"
                break
            except RuntimeError:
                time.sleep(0.05)
        tmp = MODE.state_path.with_suffix(".tmp")
        tmp.write_text(text)
        os.replace(tmp, MODE.state_path)


def rel(p):
    return str(Path(p).resolve().relative_to(REPO.resolve()))


def stop_run(reason):
    if not STOP.is_set():
        STOP_REASON[0] = reason
        log(f"STOPPING THE RUN: {reason}")
        with STATE_LOCK:
            STATE["stopped"] = {"at": now(), "reason": reason}
            save_state()
        STOP.set()
        kill_children()


def check_stop():
    if STOP.is_set():
        raise Stopped(STOP_REASON[0])


def sleep(seconds):
    end = time.time() + seconds
    while time.time() < end:
        check_stop()
        time.sleep(min(10, max(0, end - time.time())))
    check_stop()


def kill_children():
    for pid, what in list(CHILDREN.items()):
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError:              # gone, or only an unreaped leader left (macOS then says EPERM)
            pass
    time.sleep(5)
    for pid in list(CHILDREN):
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    kill_containers()


def kill_containers(seed=None):
    """seed=None: every container of this mode, including check containers a generator's check.sh started (found by
    their seed label); otherwise every container of that seed."""
    if seed is None:
        filters = [f"label=gen_mode={MODE.name}"] + [f"label=gen_seed={s}" for s in list(STATE.get("designs", {}))]
    else:
        filters = [f"label=gen_seed={seed}"]
    for flt in filters:
        try:
            ids = subprocess.run(["docker", "ps", "-q", "--filter", flt], capture_output=True, text=True,
                                 timeout=60).stdout.split()
            if ids:
                subprocess.run(["docker", "kill", *ids], capture_output=True, timeout=120)
        except Exception:
            pass


def run_proc(cmd, timeout, what, cwd=None, env=None, stdin_path=None, out_path=None, err_path=None):
    """Run a command in its own process group. Returns (rc, stdout_text, timed_out). Killed on stop."""
    check_stop()
    fin = open(stdin_path) if stdin_path else subprocess.DEVNULL
    fout = open(out_path, "w") if out_path else subprocess.PIPE
    ferr = open(err_path, "w") if err_path else subprocess.STDOUT
    try:
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=fin, stdout=fout, stderr=ferr, text=True,
                             start_new_session=True)
        CHILDREN[p.pid] = what
        with STATE_LOCK:
            STATE.setdefault("running_pgids", {})[str(p.pid)] = what
            save_state()
        timed_out = False
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:          # gone, or only an unreaped leader left (macOS then says EPERM)
                pass
            try:
                out, _ = p.communicate(timeout=10)      # reaps the leader and drains a pipe while waiting
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
                out, _ = p.communicate()
            if cmd and cmd[0] == "docker" and "--name" in cmd:     # the container outlives its client
                subprocess.run(["docker", "kill", cmd[cmd.index("--name") + 1]], capture_output=True, timeout=120)
        return p.returncode, out or "", timed_out
    finally:
        for f in (fin, fout, ferr):
            if hasattr(f, "close"):
                f.close()
        if "p" in locals():
            CHILDREN.pop(p.pid, None)
            with STATE_LOCK:
                STATE.get("running_pgids", {}).pop(str(p.pid), None)
                save_state()


def ensure_docker():
    for k in range(7):
        check_stop()
        try:
            if subprocess.run(["docker", "info"], capture_output=True, timeout=60).returncode == 0:
                return
        except Exception:
            pass
        if k == 6:
            break
        log("docker is not responding; waiting 5 minutes")
        sleep(300)
    stop_run("Docker is not running (30 minutes of retries)")
    raise Stopped("docker")


def docker_cmd(name, seed, *args):
    return ["docker", "run", "--rm", "--name", f"{name}_{seed}_{os.getpid()}_{int(time.time() * 1000) % 10**7}",
            "--label", f"gen_mode={MODE.name}", "--label", f"gen_seed={seed}", *args]


# ---------------------------------------------------------------- prompts and sandboxes
def load_prompts():
    text = (EXP / "generate_prompt.md").read_text()
    text = re.sub(r"\A\s*<!--.*?-->\s*", "", text, flags=re.S)
    main, retry = text.split("=== RETRY PROMPTS ===")
    parts = re.split(r"^--- RETRY: (GATES|SPEC DISPUTES|TOO EASY) ---[ \t]*$", retry, flags=re.M)
    retries = {parts[i]: parts[i + 1].strip() + "\n" for i in range(1, len(parts), 2)}
    assert set(retries) == {"GATES", "SPEC DISPUTES", "TOO EASY"}, retries.keys()
    return main.strip() + "\n", retries


def fill(text, **values):
    for k, v in values.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def preflight():
    doc = re.sub(r"\s+", " ", (EXP / "RUN_OVERNIGHT.md").read_text())
    for r in ROUNDS:
        assert re.sub(r"\s+", " ", r["brief"]) in doc, f"round {r['round']} brief does not match RUN_OVERNIGHT.md"
    main, retries = load_prompts()
    assert "{BRIEF}" in main and "{CHECK_OUTPUT}" in retries["GATES"]
    assert "{GOLDEN_FAILURES}" in retries["SPEC DISPUTES"] and "{CAUGHT_PCT}" in retries["TOO EASY"]
    assert (REPO / ".env").exists(), ".env is missing (Terra asks need it)"
    assert Path(CLAUDE).exists(), f"claude not found at {CLAUDE}"
    for d in (SB_ROOT, SOLVER_CWD, REPO / "tasks_gen", MODE.results, EXP / "calls", EXP / "snapshots"):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(SHARED, 0o700)
    link = EXP / "sandboxes"
    if not link.exists() and not link.is_symlink():
        link.symlink_to(SB_ROOT)
    ensure_docker()


def ensure_sandbox(seed, rnd):
    sb = SB_ROOT / seed
    if (sb / "TASK.md").exists() and (sb / "check.sh").exists():
        return sb
    (sb / "examples").mkdir(parents=True, exist_ok=True)
    (sb / "references").mkdir(exist_ok=True)
    for f in ("spec.md", "diff.json", "meta.json"):
        shutil.copy(REPO / "designs" / EXAMPLE_SEED / f, sb / "examples" / f)
    # TASK.md asks for diff.json phases, rules and timeouts, which the example file does not show.
    shutil.copy(EXP / "diff_format.md", sb / "examples" / "diff_format.md")
    for name, src in REFERENCES.items():
        shutil.copy(REPO / "designs" / src / "spec.md", sb / "references" / name)
    main, _ = load_prompts()
    (sb / "TASK.md").write_text(fill(main, SEED=seed, TOP=rnd["top"], BRIEF=rnd["brief"]))
    (sb / "check.sh").write_text(
        "#!/bin/bash\n# Checks the design in this folder as TASK.md describes. Takes about 5 to 20 minutes.\n"
        f'exec env GEN_MODE={MODE.name} GEN_CHECK_JOBS={GEN_CHECK_JOBS} "{EXP}/check_design.sh" "{sb}" {seed} '
        f'{rnd["top"]} "{rnd["pins"]}"\n')
    os.chmod(sb / "check.sh", 0o755)
    # Neither file can be changed by the generator: deny rules in the call, and the user-immutable flag here.
    subprocess.run(["chflags", "uchg", str(sb / "check.sh"), str(sb / "TASK.md")], check=True)
    return sb


# ---------------------------------------------------------------- Claude calls
LIMIT = {"until": 0.0}
LIMIT_LOCK = threading.Lock()
AUTH_RE = re.compile(r"not logged in|please run /login|/login|invalid api key|oauth token|authentication_error|"
                     r"\b401\b|credentials? (?:are |is )?(?:missing|invalid|expired)", re.I)
LIMIT_KINDS = {"usage_limit_reached", "model_requires_usage_credits", "model_substitution_disabled",
               "no_allowed_fallback", "consent_unanswered"}
LIMIT_RE = re.compile(r"usage limit|limit reached|hit your [\w' ]{0,40}?(?:limit|budget)|reached your \w+ limit|"
                      r"requires usage credits|out of (?:extra )?usage|resets? (?:at |in )?\d|limit will reset", re.I)


def clean_env(generator):
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TMPDIR") if k in os.environ}
    env.update(SHELL="/bin/zsh", LANG=os.environ.get("LANG", "en_US.UTF-8"),
               PATH=f"{Path(CLAUDE).parent}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
               CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_NO_MODEL_FALLBACK="1",
               CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK="1")
    if generator:   # check.sh takes up to 20 minutes; keep it a plain foreground command
        env.update(BASH_DEFAULT_TIMEOUT_MS="1500000", BASH_MAX_TIMEOUT_MS="1500000",
                   CLAUDE_CODE_DISABLE_BACKGROUND_TASKS="1")
    return env


def generator_cmd(model_key, effort, sb):
    deny = ",".join(f"{t}(/{sb}/{f})" for f in ("check.sh", "TASK.md") for t in ("Write", "Edit"))
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", MODELS[model_key], "--effort", effort,
            "--restricted", "--tools", "Read,Write,Edit,Bash", "--allowedTools", "Bash(./check.sh),Read,Write,Edit",
            "--disallowedTools", deny, "--settings", '{"autoMemoryEnabled": false}',
            "--permission-mode", "dontAsk", "--strict-mcp-config", "--disable-slash-commands",
            "--no-session-persistence", "--output-format", "json"]


def solver_cmd(model_key, system=None):
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", MODELS[model_key], "--effort", "medium",
            "--restricted", "--tools", "", "--system-prompt", system or run_testgen.SYSTEM,
            "--settings", '{"autoMemoryEnabled": false}', "--permission-mode", "dontAsk", "--strict-mcp-config",
            "--disable-slash-commands", "--no-session-persistence", "--output-format", "json"]


def next_call_name(seed, tag):
    with STATE_LOCK:
        n = STATE.setdefault("call_counter", {}).get(seed, 0) + 1
        STATE["call_counter"][seed] = n
        save_state()
    return f"{n:03d}_{re.sub(r'[^A-Za-z0-9_.-]+', '-', tag)}"


def claude_once(seed, model_key, prompt, *, cmd, cwd, timeout, tag, generator):
    d = EXP / "calls" / seed
    d.mkdir(parents=True, exist_ok=True)
    name = next_call_name(seed, tag)
    (d / f"{name}.prompt.txt").write_text(prompt)
    t0 = time.time()
    rc, _, timed_out = run_proc(cmd, timeout, f"claude {seed} {tag}", cwd=cwd, env=clean_env(generator),
                                stdin_path=d / f"{name}.prompt.txt", out_path=d / f"{name}.json",
                                err_path=d / f"{name}.err.txt")
    if generator and timed_out:
        kill_containers(seed)
    raw = (d / f"{name}.json").read_text(errors="replace")
    err = (d / f"{name}.err.txt").read_text(errors="replace")
    try:
        data = json.loads(raw)
    except Exception:
        data = {}
    mu = data.get("modelUsage") or {}
    rec = {"seed": seed, "tag": tag, "name": name, "model": MODELS[model_key], "start": datetime.fromtimestamp(t0)
           .isoformat(timespec="seconds"), "minutes": round((time.time() - t0) / 60, 2), "rc": rc,
           "timed_out": timed_out, "is_error": data.get("is_error"), "subtype": data.get("subtype"),
           "stop_reason": data.get("stop_reason"), "num_turns": data.get("num_turns"),
           "models": sorted(mu), "duration_ms": data.get("duration_ms"),
           "input_tokens": sum(v.get("inputTokens", 0) + v.get("cacheReadInputTokens", 0)
                               + v.get("cacheCreationInputTokens", 0) for v in mu.values()),
           "output_tokens": sum(v.get("outputTokens", 0) for v in mu.values()),
           "thinking_tokens": sum(v.get("thinkingTokens", 0) for v in mu.values()),
           "denials": len(data.get("permission_denials") or []),
           "result_chars": len(data.get("result") or "")}
    rec["ok"] = rc == 0 and bool(data) and not data.get("is_error") and data.get("subtype") == "success"
    rec["api_error"], rec["api_error_status"] = data.get("api_error"), data.get("api_error_status")
    rec["safety_stops"] = data.get("safety_stops")
    # Only error text is searched: the result of a failed call, stderr, and the raw output when it is not JSON.
    msg = (data.get("result") or "") if not rec["ok"] else ""
    text = f"{msg}\n{data.get('subtype', '')}\n{err[-3000:]}\n{raw[-2000:] if not data else ''}"
    rec["limited"] = (not rec["ok"]) and not timed_out and (
        rec["api_error"] in LIMIT_KINDS or rec["api_error_status"] == 429 or bool(LIMIT_RE.search(text)))
    rec["auth"] = (not rec["ok"]) and not timed_out and not rec["limited"] and bool(AUTH_RE.search(text))
    rec["error"] = "" if rec["ok"] else (("timed out; " if timed_out else "") + text.strip()[:400])
    # The requested model must have done the work. Another model may appear only as a tiny helper; more than that
    # means a fallback model answered, and the answer would be credited to the wrong model.
    want = MODELS[model_key]
    outs = {re.sub(r"\[[^\]]*\]$", "", k): v.get("outputTokens", 0) for k, v in mu.items()}
    wrong = bool(outs) and outs.get(want, 0) == 0
    mixed = {k: o for k, o in outs.items() if k != want and o > max(500, 0.02 * outs.get(want, 0))}
    if wrong:
        rec.update(ok=False, error=f"model check failed: asked for {want}, the call used {sorted(mu)}")
    elif mixed:
        rec.update(ok=False, error=f"mixed models: {want} plus {mixed} (a fallback answered part of the call)")
    with CALLS_LOCK:
        with (EXP / "calls.jsonl").open("a") as f:
            f.write(json.dumps({**rec, "mode": MODE.name}) + "\n")
    if wrong:
        stop_run(f"model check failed: asked for {want}, the call used {sorted(mu)} ({name})")
        raise Stopped("model")
    rec["result"] = data.get("result") or ""
    return rec


def limit_hit(rec):
    with LIMIT_LOCK:
        if time.time() < LIMIT["until"]:
            return                                    # another call already started this wait
        with STATE_LOCK:
            used = STATE.get("limit_waits", 0)
            if used >= MAX_LIMIT_WAITS:
                stop_run(f"plan usage limit hit again after {MAX_LIMIT_WAITS} waits ({rec['name']})")
                raise Stopped("limit")
            STATE["limit_waits"] = used + 1
            save_state()
        LIMIT["until"] = time.time() + LIMIT_WAIT
        log(f"plan usage limit ({rec['name']}: {rec['error'][:160]!r}); wait {used + 1}/{MAX_LIMIT_WAITS}, 30 minutes")


def wait_limit():
    while time.time() < LIMIT["until"]:
        sleep(min(30, LIMIT["until"] - time.time() + 1))


def claude_call(seed, model_key, prompt, *, kind, cwd, timeout, tag, generator, effort="medium", system=None):
    """claude -p with retries: usage limits wait 30 minutes (global cap 8), other failures retry after a wait,
    at most MAX_STEP_FAILURES tries. A generator call that times out is returned (its files may pass the gates)."""
    failures = timeouts = 0
    cmd = generator_cmd(model_key, effort, cwd) if generator else solver_cmd(model_key, system)
    while True:
        check_stop()
        wait_limit()
        with CLAUDE_POOL.slot(high=generator or kind.startswith("group")):
            wait_limit()
            log(f"{seed}: claude {kind} {MODELS[model_key]} ({tag}) started")
            rec = claude_once(seed, model_key, prompt, cmd=cmd, cwd=cwd, timeout=timeout, tag=tag, generator=generator)
        check_stop()
        log(f"{seed}: claude {kind} ({rec['name']}) {'ok' if rec['ok'] else 'TIMED OUT' if rec['timed_out'] else 'FAILED'}"
            f" in {rec['minutes']} min, {rec['output_tokens']} out tokens, {rec['num_turns']} turns"
            + ("" if rec["ok"] else f": {rec['error'][:200]!r}"))
        if rec["limited"]:
            limit_hit(rec)
            continue
        if rec["auth"]:     # every later call would fail the same way: stop instead of dropping designs
            stop_run(f"Claude authentication failed ({rec['name']}): {rec['error'][:200]}")
            raise Stopped("auth")
        if rec["ok"] or (generator and rec["timed_out"]):
            return rec
        if rec["timed_out"]:            # a solver that ran out of time once gets one more try, not two
            timeouts += 1
            if timeouts >= 2:
                return rec
        failures += 1
        if failures >= MAX_STEP_FAILURES:
            return rec
        sleep(120 * failures)


# ---------------------------------------------------------------- Terra spend ledger
class Ledger:
    """Global cap across every Terra ask of the night: money granted to running asks is reserved, so
    concurrent asks can never add up past the cap. Spent = sum of costs in every answers.jsonl of a
    Terra run under results/gen (the costs run_testgen.py counts at --price-in 2 --price-out 10)."""

    def __init__(self, cap):
        self.cap, self.reserved, self.lock = cap, 0.0, threading.Lock()

    def spent(self):
        total = 0.0
        for cfg in (REPO / "results" / "gen").rglob("config.json"):
            try:
                if json.loads(cfg.read_text()).get("model") != TERRA:
                    continue
            except (FileNotFoundError, ValueError):
                continue
            total += sum(r.get("cost", 0) for r in read_rows(cfg.parent / "answers.jsonl"))
        return total + STATE.get("terra_unrecorded", 0.0)

    def reserve(self, want, at_least):
        with self.lock:
            avail = self.cap - self.spent() - self.reserved
            grant = min(want, avail)
            if grant < at_least:
                return 0.0
            self.reserved += grant
            return grant

    def release(self, grant):
        with self.lock:
            self.reserved -= grant

    def available(self):
        with self.lock:
            return self.cap - self.spent() - self.reserved

    def in_flight(self):
        with self.lock:
            return self.reserved


LEDGER = Ledger(TERRA_CAP)


def host_config(seed, samples):
    return {"mode": "suite", "tasks": str(REPO / "tasks_gen" / seed), "seeds": seed, "samples": samples}


def read_rows(path):
    """Rows of a .jsonl file; a line still being written (or broken) is skipped."""
    rows = []
    if Path(path).exists():
        for l in Path(path).read_text().splitlines():
            try:
                rows.append(json.loads(l))
            except ValueError:
                pass
    return rows


def run_cost(out_dir):
    """Recorded cost of the latest Terra run in out_dir."""
    runs = sorted(Path(out_dir).glob("testgen_*"))
    return sum(r.get("cost", 0) for r in read_rows(runs[-1] / "answers.jsonl")) if runs else 0.0


def settle_ask(name, clean):
    """Close an ask's reservation. An ask that did not end cleanly (killed, timed out, crashed) may have had requests
    in flight that OpenAI still bills but no row records: what was granted and not recorded is counted as spent."""
    with STATE_LOCK:
        e = dict(STATE.get("terra_inflight", {}).get(name) or {})
    if not e:
        return
    unrec = 0.0
    if not clean:
        subprocess.run(["docker", "kill", name], capture_output=True, timeout=120)
        unrec = max(0.0, e["grant"] - (run_cost(REPO / e["out_dir"]) - e["cost_at_start"]))
        log(f"Terra ask {name} did not end cleanly: ${unrec:.2f} of its grant counted as spent but unrecorded")
    with STATE_LOCK:
        STATE.get("terra_inflight", {}).pop(name, None)
        STATE["terra_unrecorded"] = round(STATE.get("terra_unrecorded", 0.0) + unrec, 4)
        save_state()
    if e.get("pid") == os.getpid():
        LEDGER.release(e["grant"])


def terra_ask(seed, samples, out_dir):
    """Ask Terra for `samples` suites into out_dir (resumes the run there). Returns the run dir or None.
    An attempt that gets only failed requests is an outage, not a failure: long waits, and after
    TERRA_ERROR_ROW_CAP failed requests in the night Terra pauses. When another ask holds the remaining money,
    wait for it to settle instead of skipping."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = host_config(seed, samples)
    units = run_testgen.pick_units(cfg)
    worst = max(worst_case_cost(run_testgen.SYSTEM, run_testgen.build_prompt(u, cfg)[1], PRICE_IN, PRICE_OUT,
                                MAX_OUTPUT) for u in units)
    latest = lambda: (sorted(out_dir.glob("testgen_*")) or [None])[-1]
    attempts = outages = waited = 0
    while attempts < MAX_STEP_FAILURES:
        check_stop()
        run_dir = latest()
        if STATE.get("terra_paused"):
            log(f"{seed}: Terra is paused for the night ({STATE['terra_paused']}); not asking")
            return run_dir
        rows = read_rows(run_dir / "answers.jsonl") if run_dir else []
        answered = {r["task_id"] for r in rows if r["status"] != "error"}
        left = [u for u in units if u[0] not in answered]
        if not left:
            return run_dir
        spent_here = sum(r.get("cost", 0) for r in rows)
        ensure_docker()
        grant = LEDGER.reserve(len(left) * worst * 1.02 + 0.01, worst * 1.02)
        if grant <= 0:
            if LEDGER.in_flight() > 0 and waited < 3600:      # another ask holds the money: wait for it to settle
                sleep(60)
                waited += 60
                continue
            log(f"{seed}: Terra cap ${TERRA_CAP} reached (spent ${LEDGER.spent():.2f}); skipping {len(left)} Terra suites")
            with STATE_LOCK:
                STATE.setdefault("notes", []).append(f"{now()} {seed}: Terra cap reached, {len(left)} suites not asked")
                save_state()
            return run_dir
        budget = round(spent_here + grant, 4)
        common = ["--budget", str(budget), "--jobs", str(TERRA_JOBS), "--yes"]
        if run_dir:
            args = ["--resume", f"/work/{rel(run_dir)}"] + common
        else:
            args = ["--model", TERRA, "--effort", "medium", "--mode", "suite", "--samples", str(samples),
                    "--seeds", seed, "--tasks", f"/work/tasks_gen/{seed}", "--results-dir", f"/work/{rel(out_dir)}",
                    "--price-in", str(PRICE_IN), "--price-out", str(PRICE_OUT), "--max-output", str(MAX_OUTPUT)] + common
        cmd = docker_cmd("genask", seed, "--env-file", str(REPO / ".env"), "-v", f"{REPO}:/work", "-w", "/work",
                         "rtl-env", "python3", "scripts/run_testgen.py", "ask", *args)
        name = cmd[cmd.index("--name") + 1]
        check_stop()
        with STATE_LOCK:
            STATE.setdefault("terra_inflight", {})[name] = {"out_dir": rel(out_dir), "grant": grant,
                                                            "cost_at_start": spent_here, "pid": os.getpid(),
                                                            "started": now()}
            save_state()
        log(f"{seed}: Terra ask {len(left)} suites -> {rel(out_dir)} (budget for this call ${grant:.2f}, "
            f"night total spent ${LEDGER.spent():.2f} of ${TERRA_CAP})")
        rc, out, timed_out = -1, "", False
        try:
            rc, out, timed_out = run_proc(cmd, 3600, f"terra ask {seed}")
        finally:
            settle_ask(name, clean=rc in (0, 2) and not timed_out)
        (out_dir / f"ask_{attempts}_{outages}.log").write_text(out)
        tail = " | ".join(l.strip() for l in out.strip().splitlines()[-3:])
        log(f"{seed}: Terra ask finished rc={rc}{' TIMED OUT' if timed_out else ''}: {tail[:300]}")
        check_stop()
        now_dir = latest()
        after = read_rows(now_dir / "answers.jsonl") if now_dir else []
        new = after[len(rows):] if now_dir == run_dir else after
        if not [u for u in units if u[0] not in {r["task_id"] for r in after if r["status"] != "error"}]:
            return now_dir
        new_err = sum(r["status"] == "error" for r in new)
        if new_err and not any(r["status"] != "error" for r in new):      # only failed requests: an outage
            with STATE_LOCK:
                n = STATE["terra_error_rows"] = STATE.get("terra_error_rows", 0) + new_err
                pause = outages >= len(OUTAGE_WAITS) and n >= TERRA_ERROR_ROW_CAP
                if pause:        # only after both long waits failed: a sustained outage, not a blip
                    STATE["terra_paused"] = f"{n} failed Terra requests by {now()}"
                save_state()
            if outages >= len(OUTAGE_WAITS):
                log(f"{seed}: Terra ask got only failed requests ({new_err}; night total {n})"
                    + ("; Terra paused for the night" if pause else "; giving up this ask"))
                return now_dir
            log(f"{seed}: Terra ask got only failed requests ({new_err}; night total {n}); "
                f"waiting {OUTAGE_WAITS[outages] // 60} minutes")
            sleep(OUTAGE_WAITS[outages])
            outages += 1
            continue
        attempts += 1
        sleep(120)
    return latest()


def grade(run_dir, seed, jobs=GRADE_JOBS, exclusive=False):
    """run_testgen.py grade in the no-network container (resumes). Returns results rows or None."""
    for attempt in range(MAX_STEP_FAILURES):
        answers = [r for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"]
        graded = {r["task_id"] for r in read_rows(run_dir / "results.jsonl")}
        if answers and all(a["task_id"] in graded for a in answers):
            break
        if not answers:
            return []
        ensure_docker()
        with ExitStack() as held:
            if exclusive:
                held.enter_context(QUIET)
                held.enter_context(HEAVY)
            held.enter_context(HEAVY)
            log(f"{seed}: grading {rel(run_dir)} ({len(answers) - len(graded & {a['task_id'] for a in answers})} suites)")
            cmd = docker_cmd("gengrade", seed, "--network", "none",
                             "-v", f"{REPO}/scripts:/work/scripts:ro", "-v", f"{REPO}/tasks_gen:/work/tasks_gen:ro",
                             "-v", f"{REPO}/results/gen:/work/results/gen", "-w", "/work", "rtl-env",
                             "python3", "scripts/run_testgen.py", "grade", rel(run_dir), "--mutants", str(MUTANTS),
                             "--jobs", str(jobs))
            rc, out, timed_out = run_proc(cmd, 4 * 3600, f"grade {seed}")
        (run_dir / f"grade_{attempt}.log").write_text(out)
        if rc != 0:
            log(f"{seed}: grade rc={rc}{' TIMED OUT' if timed_out else ''}: {out.strip()[-300:]!r}")
            sleep(60)
    answers = {r["task_id"] for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"}
    rows = [r for r in read_rows(run_dir / "results.jsonl") if r["task_id"] in answers]
    return rows if {r["task_id"] for r in rows} == answers else None


def regrade_timeouts(run_dir, seed):
    """A suite that timed out on the golden design while the machine was busy scores 0 for a reason that is not
    the model's. Such suites are graded once more, alone (both runner slots held, fewer jobs). Returns rows."""
    marker = run_dir / "regraded_timeouts.json"
    rows = read_rows(run_dir / "results.jsonl")
    bad = [r["task_id"] for r in rows if "did not finish within" in r.get("reason", "") or "timed out)" in r.get("reason", "")]
    if bad and not marker.exists():
        log(f"{seed}: {len(bad)} suites had timeouts in {rel(run_dir)}; grading them again with the runner's other "
            f"heavy jobs held off")
        backup = run_dir / "results.before_regrade.jsonl"
        if not backup.exists():
            backup.write_text((run_dir / "results.jsonl").read_text())
        (run_dir / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows if r["task_id"] not in bad))
        regraded = grade(run_dir, seed, jobs=4, exclusive=True)
        if regraded is not None:          # only a finished regrade counts; otherwise it happens again next time
            marker.write_text(json.dumps(bad) + "\n")
        return regraded
    answers = {r["task_id"] for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"}
    return [r for r in rows if r["task_id"] in answers]


def golden_details(run_dir, seed):
    """{task_id: {grade_reason, status, failures: [{test, message, line, context}]}} for suites failing golden."""
    if not any(r.get("golden_failed") for r in read_rows(run_dir / "results.jsonl")):
        return {}
    cmd = docker_cmd("gendetail", seed, "--network", "none",
                     "-v", f"{REPO}/scripts:/work/scripts:ro", "-v", f"{REPO}/tasks_gen:/work/tasks_gen:ro",
                     "-v", f"{REPO}/results/gen:/work/results/gen:ro", "-v", f"{EXP}/golden_detail.py:/gd/gd.py:ro",
                     "-w", "/work", "rtl-env", "python3", "/gd/gd.py", rel(run_dir))
    for attempt in range(2):
        ensure_docker()
        rc, out, _ = run_proc(cmd, 3600, f"golden detail {seed}")
        try:
            d = json.loads(out.strip().splitlines()[-1])
            (run_dir / "golden_detail.json").write_text(json.dumps(d, indent=1) + "\n")
            return d
        except Exception:
            log(f"{seed}: golden detail failed rc={rc}: {out.strip()[-300:]!r}")
            sleep(30)
    return {}


def summarize_rows(rows):
    n = len(rows)
    return {"n": n, "strict": sum(r["score"] for r in rows) / n if n else None,
            "partial": sum(r["partial_score"] for r in rows) / n if n else None,
            "scores": [round(r["score"], 3) for r in rows], "partials": [round(r["partial_score"], 3) for r in rows],
            "statuses": dict(Counter(r["status"] for r in rows)),
            "golden_fail": [r["task_id"] for r in rows if r.get("golden_failed")]}


# ---------------------------------------------------------------- per-design steps
def D(seed):
    return STATE["designs"][seed]


def set_stage(seed, stage, **extra):
    with STATE_LOCK:
        D(seed).update(stage=stage, **extra)
        save_state()
    log(f"{seed}: -> {stage}")


def write_prompt(seed, kind, text):
    d = EXP / "calls" / seed
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"next_prompt_{len(D(seed)['gen_calls']) + 1:02d}_{kind}.txt"
    p.write_text(text)
    with STATE_LOCK:
        D(seed)["next_prompt"] = {"kind": kind, "file": rel(p)}
        save_state()


def step_failed(seed, step, why):
    """Count a failure of one step; after MAX_STEP_FAILURES the design is given up. A stop is never a failure."""
    check_stop()
    with STATE_LOCK:
        f = D(seed).setdefault("step_failures", {})
        f[step] = f.get(step, 0) + 1
        n = f[step]
        save_state()
    log(f"{seed}: {step} failed ({n}/{MAX_STEP_FAILURES}): {why}")
    if n >= MAX_STEP_FAILURES:
        give_up(seed, f"{step} failed {n} times: {why}")
        return True
    sleep(60 * n)
    return False


def step_ok(seed, step):
    with STATE_LOCK:
        D(seed).setdefault("step_failures", {})[step] = 0
        save_state()


def give_up(seed, why):
    """Drop the design, or, if an earlier version passed the gates and is installed, keep that one and go on
    to the final solve with it."""
    st = D(seed)
    if st.get("versions") and st["stage"] != "final":
        v = st["versions"][-1]["v"]
        with STATE_LOCK:
            st.setdefault("notes", []).append(f"{now()} redesign abandoned ({why}); final uses installed version v{v}")
        log(f"{seed}: redesign abandoned ({why}); continuing with installed version v{v}")
        set_stage(seed, "final")
    else:
        set_stage(seed, "dropped", dropped_reason=why)


def snapshot(seed, name, files_from, extra=None):
    d = EXP / "snapshots" / seed / name
    d.mkdir(parents=True, exist_ok=True)
    for f in (f"{seed}.v", "spec.md", "diff.json", "meta.json"):
        if (files_from / f).exists():
            shutil.copy(files_from / f, d / f)
    for k, v in (extra or {}).items():
        (d / k).write_text(v)
    return d


def do_gen(seed, rnd, maker):
    st = D(seed)
    np = st["next_prompt"]
    prompt = (REPO / np["file"]).read_text()
    sb = SB_ROOT / seed
    rec = claude_call(seed, maker, prompt, kind=f"generate ({np['kind']})", cwd=sb, timeout=GEN_TIMEOUT,
                      tag=f"gen_{np['kind']}", generator=True, effort=MODE.gen_effort)
    snap = snapshot(seed, rec["name"], sb, {"final_message.txt": rec.get("result", "")})
    with STATE_LOCK:
        st["gen_calls"].append({k: rec[k] for k in ("name", "tag", "model", "start", "minutes", "ok", "timed_out",
                                                     "input_tokens", "output_tokens", "thinking_tokens", "num_turns",
                                                     "denials", "error")} | {"kind": np["kind"], "snapshot": rel(snap)})
        save_state()
    if not rec["ok"] and not rec["timed_out"]:
        give_up(seed, f"generator call failed {MAX_STEP_FAILURES} times: {rec['error'][:200]}")
        return
    set_stage(seed, "gate")


def do_gate(seed, rnd):
    st = D(seed)
    ensure_docker()
    with HEAVY:
        log(f"{seed}: gate check started")
        rc, out, timed_out = run_proc([str(EXP / "check_design.sh"), str(SB_ROOT / seed), seed, rnd["top"], rnd["pins"]],
                                      1400, f"gate {seed}", env=dict(os.environ, GEN_MODE=MODE.name, GEN_CHECK_JOBS="8"))
    check_stop()                       # a gate killed by a stop is not a result
    name = st["gen_calls"][-1]["name"] if st["gen_calls"] else "pre"
    snapshot(seed, name, SB_ROOT / seed, {"gate.txt": out})
    last = [l for l in out.splitlines() if l.startswith("RESULT:")]
    if not last:
        step_failed(seed, "gate", f"check did not report a result (rc={rc}): {out.strip()[-200:]!r}")
        return
    step_ok(seed, "gate")
    if rc == 0 and last[-1].startswith("RESULT: PASS"):
        log(f"{seed}: gates PASS: {last[-1]}")
        with STATE_LOCK:
            st["gate_retries_phase"] = 0
            st["last_gate"] = last[-1]
        set_stage(seed, "install")
        return
    log(f"{seed}: gates FAIL: {last[-1][:200]}")
    if st["gate_retries_phase"] >= MAX_GATE_RETRIES:
        give_up(seed, f"gates still failing after {MAX_GATE_RETRIES} retries: {last[-1][:200]}")
        return
    with STATE_LOCK:
        st["gate_retries_phase"] += 1
        st["gate_retries_total"] = st.get("gate_retries_total", 0) + 1
    _, retries = load_prompts()
    write_prompt(seed, "gates", fill(retries["GATES"], CHECK_OUTPUT=out.strip()))
    set_stage(seed, "gen")


def summary_counts(tasks_dir):
    """caught single bugs (bugfix kept + capped) and the hidden-bug pool, from build_tasks' summary.txt."""
    text = (tasks_dir / "summary.txt").read_text()
    row = next(l for l in text.splitlines() if l.split() and l.split()[0] not in ("seed", "TOTAL", "by"))
    v = row.split()
    made, nocomp, hang, survived, capped, bugfix, m2, m3, m4, comp, mod, total = map(int, v[1:13])
    return {"made": made, "no_compile": nocomp, "hang": hang, "survived": survived, "caught": bugfix + capped,
            "bugfix": bugfix, "multibug": m2 + m3 + m4, "pool": bugfix + m2 + m3 + m4, "total_tasks": total}


def do_install(seed, rnd):
    st = D(seed)
    top = rnd["top"]
    sb = SB_ROOT / seed
    staging = EXP / "install_staging" / seed
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    shutil.copy(sb / f"{seed}.v", staging / f"{top}.v")          # build_tasks reads designs/<seed>/<top>.v
    for f in ("spec.md", "diff.json", "meta.json"):
        shutil.copy(sb / f, staging / f)
    tmp_tasks = REPO / "tasks_gen" / f"_staging_{seed}"
    ensure_docker()
    with HEAVY:
        log(f"{seed}: building tasks (install)")
        cmd = docker_cmd("genbuild", seed, "--network", "none", "-e", "PYTHONDONTWRITEBYTECODE=1",
                         "-v", f"{REPO}/scripts:/work/scripts:ro", "-v", f"{staging}:/work/designs/{seed}:ro",
                         "-v", f"{REPO}/tasks_gen:/work/tasks_gen", "-w", "/work", "rtl-env", "python3",
                         "scripts/build_tasks.py", seed, "--out", f"/work/tasks_gen/_staging_{seed}",
                         "--jobs", str(BUILD_JOBS))
        rc, out, timed_out = run_proc(cmd, 3600, f"build {seed}")
    check_stop()
    try:
        counts = summary_counts(tmp_tasks)
    except Exception as e:
        step_failed(seed, "install", f"build rc={rc}{' timed out' if timed_out else ''}, no summary ({e}): "
                                     f"{out.strip()[-300:]!r}")
        return
    if counts["caught"] < 40 or counts["pool"] < 40:
        step_failed(seed, "install", f"build gave {counts['caught']} caught / {counts['pool']} bug tasks (< 40)")
        return
    # Swap in the new version only now, so a failed install leaves the last good one in place.
    dest, tasks = REPO / "designs" / seed, REPO / "tasks_gen" / seed
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(staging, dest)
    if tasks.exists():
        shutil.rmtree(tasks)
    tmp_tasks.rename(tasks)
    shutil.rmtree(staging, ignore_errors=True)
    step_ok(seed, "install")
    lines = len((dest / f"{top}.v").read_text().splitlines())
    with STATE_LOCK:
        v = len(st["versions"]) + 1
        st["versions"].append({"v": v, "lines": lines, **counts, "installed": now(), "probes": [],
                               "from_call": st["gen_calls"][-1]["name"] if st["gen_calls"] else None})
        save_state()
    log(f"{seed}: installed v{v}: {lines} lines, {counts['caught']} caught bugs, pool {counts['pool']}")
    set_stage(seed, "probe")


def do_probe(seed):
    st = D(seed)
    ver = st["versions"][-1]
    out_dir = MODE.results / "probe" / seed / f"v{ver['v']}_p{len(ver['probes'])}"
    run_dir = terra_ask(seed, MODE.probe_samples, out_dir)
    if run_dir is None or not [r for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"]:
        if STATE.get("terra_paused") or LEDGER.available() < 0.35:
            why = f"Terra paused ({STATE['terra_paused']})" if STATE.get("terra_paused") else "no Terra budget left"
            log(f"{seed}: {why}; no probe, going to the final solve")
            with STATE_LOCK:
                D(seed).setdefault("notes", []).append(f"{now()} probe skipped: {why}")
            set_stage(seed, "final")
        else:
            step_failed(seed, "probe", "no Terra answers")
        return
    rows = grade(run_dir, seed)
    if rows is not None:
        rows = regrade_timeouts(run_dir, seed)
    if rows is None:
        step_failed(seed, "probe", f"grading {rel(run_dir)} did not finish")
        return
    s = summarize_rows(rows)
    details = golden_details(run_dir, seed) if s["golden_fail"] else {}
    step_ok(seed, "probe")
    with STATE_LOCK:
        ver["probes"].append({"dir": rel(run_dir), **s, "golden_detail": bool(details)})
        save_state()
    log(f"{seed}: probe v{ver['v']}: strict {s['strict']:.1%} partial {s['partial']:.1%} over {s['n']} suites, "
        f"{len(s['golden_fail'])} failing golden" if s["n"] else f"{seed}: probe graded 0 suites")
    set_stage(seed, "decide" if MODE.hardness_loop else "final")


def format_failures(details, limit=20):
    items = [(tid, d, f) for tid, d in sorted(details.items()) for f in (d["failures"] or [{"test": "?", "message": "",
                                                                                          "line": None, "context": []}])]
    blocks = []
    for n, (tid, d, f) in enumerate(items[:limit], 1):
        b = [f"Failure {n} (suite {tid.split('#')[-1]}, test `{f['test']}`):"]
        if f.get("context"):
            b.append(f"  the failing check is test file line {f['line']} (marked >), with the lines before it:")
            b += ["    " + c for c in f["context"]]
        b.append(f"  what happened: {f.get('message') or d.get('grade_reason', '')}")
        blocks.append("\n".join(b))
    if len(items) > limit:
        blocks.append(f"({len(items) - limit} more failures not shown)")
    return "\n\n".join(blocks)


def do_decide(seed):
    st = D(seed)
    ver = st["versions"][-1]
    p = ver["probes"][-1] if ver["probes"] else None
    _, retries = load_prompts()
    if p and p["golden_fail"] and st["disputes_used"] < MAX_DISPUTES:
        det = json.loads((REPO / p["dir"] / "golden_detail.json").read_text()) if p.get("golden_detail") else {}
        if not det:      # no rerun detail: fall back to the grade output's first failure per suite
            det = {r["task_id"]: {"grade_reason": r.get("reason", ""), "failures": [
                {"test": t.split(":")[-1], "message": r.get("reason", ""), "line": None, "context": []}
                for t in r["golden_failed"]]} for r in read_rows(REPO / p["dir"] / "results.jsonl") if r.get("golden_failed")}
        with STATE_LOCK:
            st["disputes_used"] += 1
            st["gate_retries_phase"] = 0
        write_prompt(seed, "disputes", fill(retries["SPEC DISPUTES"], GOLDEN_FAILURES=format_failures(det)))
        log(f"{seed}: {len(p['golden_fail'])} probe suites failed golden -> RETRY: SPEC DISPUTES")
        set_stage(seed, "gen")
    elif p and p["n"] and p["strict"] >= TOO_EASY and st["too_easy_used"] < MAX_TOO_EASY:
        with STATE_LOCK:
            st["too_easy_used"] += 1
            st["gate_retries_phase"] = 0
        write_prompt(seed, "too_easy", fill(retries["TOO EASY"], CAUGHT_PCT=round(100 * p["strict"])))
        log(f"{seed}: probe strict {p['strict']:.1%} >= 75% -> RETRY: TOO EASY ({st['too_easy_used']}/{MAX_TOO_EASY})")
        set_stage(seed, "gen")
    else:
        set_stage(seed, "final")


def solver_state(seed, solver):
    with STATE_LOCK:
        return D(seed).setdefault("final", {}).setdefault(solver, {})


def final_terra(seed):
    fs = solver_state(seed, "terra")
    if fs.get("done"):
        return
    run_dir = terra_ask(seed, MODE.final_samples, MODE.results / "final" / seed / "terra")
    if run_dir is None:
        with STATE_LOCK:
            fs.update(done=True, error="no Terra run (cap?)")
            save_state()
        return
    finish_solver(seed, "terra", run_dir)


def make_claude_run(seed, model_key, samples, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    runs = sorted(out_dir.glob("testgen_*"))
    if runs:
        return runs[-1]
    run_dir = out_dir / f"testgen_claude-code-{MODELS[model_key]}_{datetime.now().strftime('%Y%m%d-%H%M')}"
    run_dir.mkdir()
    cfg = {"model": f"claude-code:{MODELS[model_key]}", "effort": "medium", "mode": "suite",
           "prompt_version": run_testgen.SUITE_PROMPT_VERSION, "started": datetime.now().isoformat(timespec="seconds"),
           "tasks": f"/work/tasks_gen/{seed}", "seeds": seed, "per_seed": 5, "samples": samples, "max_output": None,
           "price_in": 0.0, "price_out": 0.0, "budget": 0.0,
           "via": "claude -p on the subscription: " + shlex.join(
               [x if x != run_testgen.SYSTEM else "<run_testgen.SYSTEM>" for x in solver_cmd(model_key)[2:]])}
    (run_dir / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    return run_dir


def final_claude(seed, model_key):
    fs = solver_state(seed, model_key)
    if fs.get("done"):
        return
    run_dir = make_claude_run(seed, model_key, MODE.final_samples, MODE.results / "final" / seed / model_key)
    cfg = host_config(seed, MODE.final_samples)
    units = run_testgen.pick_units(cfg)
    done = {r["task_id"] for r in read_rows(run_dir / "answers.jsonl") if r["status"] != "error"}
    todo = [u for u in units if u[0] not in done]

    def one(u):
        meta, prompt = run_testgen.build_prompt(u, cfg)
        rec = claude_call(seed, model_key, prompt, kind="solve", cwd=SOLVER_CWD, timeout=SOLVE_TIMEOUT,
                          tag=f"solve_{model_key}_{u[0].split('#')[-1]}", generator=False)
        row = {"task_id": u[0], "seed": meta["seed"], "task_type": "suite", "label": "suite", "prompt_task": u[1].name}
        if rec["ok"]:
            text = rec["result"]
            row.update(status="answered", prompt_tokens=rec["input_tokens"], output_tokens=rec["output_tokens"],
                       reasoning_tokens=rec["thinking_tokens"], hit_token_limit=rec["stop_reason"] == "max_tokens",
                       answer=text, thinking="", code=run_testgen.extract(text), cost=0.0, minutes=rec["minutes"],
                       call=f"{seed}/{rec['name']}")
        else:
            row.update(status="error", reason=f"claude call failed: {rec['error'][:300]}", cost=0.0,
                       call=f"{seed}/{rec['name']}")
        with ANS_LOCK:
            with (run_dir / "answers.jsonl").open("a") as f:
                f.write(json.dumps(row) + "\n")

    if todo:
        log(f"{seed}: {MODELS[model_key]} solving {len(todo)} suites -> {rel(run_dir)}")
        with ThreadPoolExecutor(len(todo)) as pool:
            list(pool.map(one, todo))
    check_stop()
    finish_solver(seed, model_key, run_dir)


def finish_solver(seed, solver, run_dir):
    fs = solver_state(seed, solver)
    rows = grade(run_dir, seed)
    if rows is not None:
        rows = regrade_timeouts(run_dir, seed)
    if rows is None:
        raise RuntimeError(f"grading {rel(run_dir)} did not finish")
    s = summarize_rows(rows)
    details = golden_details(run_dir, seed) if s["golden_fail"] else {}
    with STATE_LOCK:
        fs.update(dir=rel(run_dir), done=True, golden_detail=bool(details), **s)
        save_state()
    if s["n"]:
        log(f"{seed}: final {solver}: strict {s['strict']:.1%} partial {s['partial']:.1%} over {s['n']} suites")


def do_final(seed):
    st = D(seed)
    with STATE_LOCK:
        st.setdefault("final", {})
    jobs = [("terra", lambda: final_terra(seed)), ("opus", lambda: final_claude(seed, "opus")),
            ("fable", lambda: final_claude(seed, "fable"))]
    errors = []
    with ThreadPoolExecutor(3) as pool:
        futs = {name: pool.submit(fn) for name, fn in jobs}
        for name, f in futs.items():
            try:
                f.result()
            except Stopped:
                raise
            except Exception as e:
                errors.append(f"{name}: {type(e).__name__}: {e}")
                log(f"{seed}: final {name} error: {traceback.format_exc()[-600:]}")
    check_stop()
    if errors:
        step_failed(seed, "final", "; ".join(errors))
        return
    step_ok(seed, "final")
    try:
        cluster_spec_errors(seed)
    except Stopped:
        raise
    except Exception as e:
        log(f"{seed}: spec-error grouping failed: {e}")
    set_stage(seed, "done")
    write_report()


CLUSTER_PROMPT = """Below is the specification of a hardware block, then checks from independent test suites that FAILED on
the block's reference implementation (the implementation is ground truth for scoring). Each check has an id and the
solver that wrote it.

Group the failed checks that are about the same specified behavior: the same register, field, flag, output or event,
governed by the same spec rule, even when the checks exercise it in different ways (for example two checks that both
expect an output to change at a different cycle than the implementation does). Every id goes in at most one group; a
check that matches no other check is left out. Reply with only a JSON list in a ```json block:
[{{"behavior": "<one sentence, naming the spec section>", "ids": ["<id>", ...]}}]

## Specification

{spec}

## Failed checks

{items}
"""


def cluster_spec_errors(seed):
    st = D(seed)
    items, by_id = [], {}
    for solver, fs in st.get("final", {}).items():
        if not fs.get("golden_detail"):
            continue
        det = json.loads((REPO / fs["dir"] / "golden_detail.json").read_text())
        for tid, d in sorted(det.items()):
            for k, f in enumerate(d["failures"]):
                i = f"{solver}.{tid.split('#')[-1]}.{k}"
                by_id[i] = {"solver": solver, "suite": tid, "test": f["test"], "message": f["message"][:300]}
                ctx = "\n".join("    " + c for c in f["context"][-3:])
                items.append(f"[{i}] solver {solver}, test {f['test']}:\n{ctx}\n    -> {f['message'][:300]}")
    solvers = {v["solver"] for v in by_id.values()}
    if len(solvers) < 2:
        with STATE_LOCK:
            st["spec_error_groups"] = []
            save_state()
        return
    spec = (REPO / "designs" / seed / "spec.md").read_text()
    prompt = CLUSTER_PROMPT.format(spec=spec, items="\n\n".join(items[:120]))
    rec = claude_call(seed, "opus", prompt, kind="group golden failures", cwd=SOLVER_CWD, timeout=SOLVE_TIMEOUT,
                      tag="cluster", generator=False, system="You are an expert hardware verification engineer.")
    groups = []
    m = re.findall(r"```(?:json)?\s*\n(.*?)```", rec.get("result", ""), re.S)
    try:
        raw = json.loads(m[-1] if m else rec.get("result", ""))
        for g in raw:
            ids = [i for i in g.get("ids", []) if i in by_id]
            if len({by_id[i]["solver"] for i in ids}) >= 2:
                groups.append({"behavior": g.get("behavior", ""), "items": [by_id[i] | {"id": i} for i in ids]})
    except Exception as e:
        log(f"{seed}: could not parse the grouping answer: {e}")
        groups = None
    with STATE_LOCK:
        st["spec_error_groups"] = groups
        save_state()


def pipeline(seed, rnd, maker):
    try:
        with STATE_LOCK:
            st = STATE["designs"].setdefault(seed, {
                "round": rnd["round"], "maker": maker, "top": rnd["top"], "stage": "gen", "gen_calls": [],
                "versions": [], "gate_retries_phase": 0, "gate_retries_total": 0, "disputes_used": 0,
                "too_easy_used": 0, "final": {}, "notes": [], "crashes": 0})
            save_state()
        sb = ensure_sandbox(seed, rnd)
        if not st.get("next_prompt"):
            write_prompt(seed, "initial", (sb / "TASK.md").read_text())
        steps = {"gen": lambda: do_gen(seed, rnd, maker), "gate": lambda: do_gate(seed, rnd),
                 "install": lambda: do_install(seed, rnd), "probe": lambda: do_probe(seed),
                 "decide": lambda: do_decide(seed), "final": lambda: do_final(seed)}
        while True:
            check_stop()
            stage = D(seed)["stage"]
            if stage in ("done", "dropped"):
                log(f"{seed}: {stage}" + (f" ({D(seed).get('dropped_reason')})" if stage == "dropped" else ""))
                write_report()
                return
            order = ["gen", "gate", "install", "probe", "decide", "final"]
            if MODE.stop_after and order.index(stage) > order.index(MODE.stop_after):
                log(f"{seed}: already past {MODE.stop_after} (at {stage}); stopping as asked")
                return
            try:
                steps[stage]()
                if MODE.stop_after == stage:
                    log(f"{seed}: stopping after {stage} as asked")
                    return
            except Stopped:
                raise
            except Exception:
                tb = traceback.format_exc()
                log(f"{seed}: CRASH in {stage}: {tb[-1500:]}")
                with STATE_LOCK:
                    D(seed)["crashes"] = D(seed).get("crashes", 0) + 1
                    n = D(seed)["crashes"]
                    save_state()
                if n >= MAX_STEP_FAILURES:
                    set_stage(seed, "dropped", dropped_reason=f"runner crashed {n} times (last in {stage}): "
                                                              f"{tb.strip().splitlines()[-1][:200]}")
                else:
                    sleep(60)
    except Stopped:
        log(f"{seed}: stopped ({STOP_REASON[0]})")


# ---------------------------------------------------------------- report
def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}"


def cell(fs):
    if not fs or not fs.get("n"):
        return "n/a"
    return f"{pct(fs['strict'])} / {pct(fs['partial'])} (n={fs['n']})"


REPORT_LOCK = threading.Lock()


def write_report():
    with REPORT_LOCK:
        _write_report()


def _write_report():
    if MODE.name != "run":
        path = EXP / "REPORT_smoke.md"
    else:
        path = EXP / "REPORT.md"
    with STATE_LOCK:
        S = json.loads(json.dumps(STATE))
    designs = S.get("designs", {})
    calls = [json.loads(l) for l in (EXP / "calls.jsonl").read_text().splitlines()] if (EXP / "calls.jsonl").exists() else []
    calls = [c for c in calls if c.get("mode") == MODE.name]
    L = [f"# AI-generated designs, cross-solved ({'smoke test' if MODE.name != 'run' else 'overnight run'})", "",
         f"Started {S.get('started')}, report written {now()}. "
         + (f"Run STOPPED: {S['stopped']['reason']} ({S['stopped']['at']})." if S.get("stopped") else
            "All rounds finished." if designs and all(d["stage"] in ("done", "dropped") for d in designs.values())
            and len(designs) == 2 * len(ROUNDS) else "Run in progress or not finished."),
         "", "Scores are strict / partial % caught of 40 hidden bugs, mean over the suites (n). "
         + (S["audit"]["summary"] if S.get("audit") else
            "All results are unaudited: a low score is not trusted until its failures are checked."), "",
         "| design | made by | lines | gate retries | regenerations (disputes, too easy) | caught bugs (bug tasks) "
         "| probe strict % by version | Opus | Fable | Terra |", "|---|---|---|---|---|---|---|---|---|---|"]
    for seed, d in designs.items():
        v = d["versions"][-1] if d.get("versions") else {}
        probes = "; ".join(f"v{x['v']}: " + ", ".join(pct(p["strict"]) for p in x["probes"]) for x in d.get("versions", [])
                           if x["probes"]) or "n/a"
        f = d.get("final", {})
        status = "" if d["stage"] == "done" else f" ({d['stage']})"
        L.append(f"| {seed}{status} | {d['maker']} | {v.get('lines', 'n/a')} | {d.get('gate_retries_total', 0)} "
                 f"| {d.get('disputes_used', 0)}, {d.get('too_easy_used', 0)} | {v.get('caught', 'n/a')} ({v.get('pool', 'n/a')}) "
                 f"| {probes} | {cell(f.get('opus'))} | {cell(f.get('fable'))} | {cell(f.get('terra'))} |")
    L += ["", "## Own design vs the other model's design", ""]
    for solver in ("opus", "fable"):
        own = [d["final"][solver]["strict"] for d in designs.values() if d["maker"] == solver
               and d.get("final", {}).get(solver, {}).get("n")]
        other = [d["final"][solver]["strict"] for d in designs.values() if d["maker"] != solver
                 and d.get("final", {}).get(solver, {}).get("n")]
        mean = lambda xs: sum(xs) / len(xs) if xs else None
        pc = lambda x: "n/a" if x is None else f"{pct(x)}%"
        L.append(f"- {solver.capitalize()} as solver: own designs {pc(mean(own))} strict over {len(own)} design(s), "
                 f"the other model's designs {pc(mean(other))} over {len(other)}.")
        for d_seed, d in designs.items():
            fs = d.get("final", {}).get(solver, {})
            if fs.get("n"):
                L.append(f"  - {d_seed} ({'own' if d['maker'] == solver else 'other'}): {pct(fs['strict'])}% strict, "
                         f"{pct(fs['partial'])}% partial, suites {fs['scores']}")
    hard = [s for s, d in designs.items() if d.get("final", {}).get("terra", {}).get("n")
            and d["final"]["terra"]["strict"] < 0.5]
    L += ["", "## Hard designs (Terra final strict mean under 50%)", "",
          ", ".join(f"{s} ({pct(designs[s]['final']['terra']['strict'])}%)" for s in hard) or "none so far"]
    L += ["", "## Likely spec errors" + (" (flagged during the run, then audited)" if S.get("audit") else " (unaudited)"), "",
          "Checks that failed on the golden design for 2 or more solvers on the same behavior (grouped by an Opus "
          "call over the failing checks; verify before trusting any of it)."]
    if S.get("audit"):
        L += ["", S["audit"]["spec_errors"], ""]
    for s, d in designs.items():
        groups = d.get("spec_error_groups")
        if groups is None and d.get("stage") == "done":
            L.append(f"- {s}: grouping failed; see golden_detail.json in each final run dir")
        for g in groups or []:
            L.append(f"- {s}: {g['behavior']}")
            for it in g["items"][:6]:
                L.append(f"  - {it['solver']} {it['suite']} `{it['test']}`: {it['message'][:220]}")
    L += ["", "## Dropped designs", ""]
    dropped = [f"- {s}: {d.get('dropped_reason')}" for s, d in designs.items() if d["stage"] == "dropped"]
    L += dropped or ["none"]
    notes = [f"- {s}: {n}" for s, d in designs.items() for n in d.get("notes", [])] + [f"- {n}" for n in S.get("notes", [])]
    if notes:
        L += ["", "## Notes", ""] + notes
    runs = []
    for c in sorted((REPO / "results" / "gen").rglob("config.json")):
        try:
            if json.loads(c.read_text()).get("model") == TERRA:
                runs.append(c.parent)
        except ValueError:
            pass
    rowsets = {r: read_rows(r / "answers.jsonl") for r in runs}
    ok_cost = sum(x.get("cost", 0) for rs in rowsets.values() for x in rs if x["status"] != "error")
    err_rows = [x for rs in rowsets.values() for x in rs if x["status"] == "error"]
    unrec = S.get("terra_unrecorded", 0.0)
    L += ["", "## Terra spend", "",
          f"${ok_cost + sum(x.get('cost', 0) for x in err_rows) + unrec:.2f} counted against the ${TERRA_CAP:.0f} cap, at "
          f"$2/$10 per 1M tokens in/out (twice the list price): answered requests ${ok_cost:.2f}; failed requests "
          f"charged at their worst case ${sum(x.get('cost', 0) for x in err_rows):.2f} ({len(err_rows)} rows); asks "
          f"killed before finishing ${unrec:.2f} (granted, not recorded)."
          + (f" Terra was paused: {S['terra_paused']}." if S.get("terra_paused") else ""),
          "", "Per run: " + "; ".join(f"{rel(r)} ${sum(x.get('cost', 0) for x in rs):.3f}" for r, rs in rowsets.items())]
    L += ["", "## Claude usage", "", "Generator calls:", "",
          "| design | call | model | minutes | input tokens (incl. cache) | output tokens | turns | ok |",
          "|---|---|---|---|---|---|---|---|"]
    for c in calls:
        if c["tag"].startswith("gen_"):
            L.append(f"| {c['seed']} | {c['name']} | {c['model']} | {c['minutes']} | {c['input_tokens']:,} "
                     f"| {c['output_tokens']:,} | {c['num_turns']} | {'yes' if c['ok'] else 'TIMEOUT' if c['timed_out'] else 'no'} |")
    agg = defaultdict(list)
    for c in calls:
        if c["tag"].startswith("solve_"):
            agg[(c["seed"], c["model"])].append(c)
    L += ["", "Solver calls (each row is one design and model; every call is in calls.jsonl):", "",
          "| design | model | calls | failed | minutes mean / max | input tokens mean | output tokens mean |",
          "|---|---|---|---|---|---|---|"]
    for (s, m), cs in sorted(agg.items()):
        ok = [c for c in cs if c["ok"]]
        mm = [c["minutes"] for c in ok] or [0]
        L.append(f"| {s} | {m} | {len(cs)} | {len(cs) - len(ok)} | {sum(mm) / len(mm):.1f} / {max(mm):.1f} "
                 f"| {sum(c['input_tokens'] for c in ok) // max(len(ok), 1):,} | {sum(c['output_tokens'] for c in ok) // max(len(ok), 1):,} |")
    other = [c for c in calls if not c["tag"].startswith(("gen_", "solve_"))]
    if other:
        L.append(f"\nOther calls (failure grouping): {len(other)}, {sum(c['minutes'] for c in other):.1f} minutes.")
    L.append(f"\nPlan usage-limit waits: {S.get('limit_waits', 0)} of {MAX_LIMIT_WAITS}.")
    sb = "/<sandbox>"
    L += ["", "## Exact flags", "",
          "Generator (cwd = the sandbox, prompt on stdin):", "", "```",
          shlex.join(generator_cmd("opus", MODE.gen_effort, Path(sb))).replace(MODELS["opus"], "<claude-opus-5-5|claude-fable-5-2>"),
          "```", "",
          "Solver (cwd = an empty folder, prompt from run_testgen.build_prompt on stdin):", "", "```",
          shlex.join(solver_cmd("opus")).replace(MODELS["opus"], "<model>"), "```", "",
          "Both run with a clean environment: HOME, USER, LOGNAME, TMPDIR, LANG, SHELL, PATH, "
          "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1, CLAUDE_CODE_NO_MODEL_FALLBACK=1, CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK=1; "
          "generators also BASH_DEFAULT_TIMEOUT_MS=BASH_MAX_TIMEOUT_MS=1500000 and CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1. "
          "Generator check.sh runs use 6 parallel simulations, the runner's gates 8.", "",
          "Changes from RUN_OVERNIGHT.md, all found in the smoke test or before it:",
          "- `--model fable` resolves to claude-fable-5-1 in this Claude Code version (2.1.301); `--model "
          "claude-fable-5-2` reaches Fable 5.2, so it is used, and every call's modelUsage is checked (the run stops "
          "on a mismatch).",
          "- Sandboxes are in /Users/Shared/rtl-env-gen/sandboxes (experiments/gen_designs/sandboxes links there): "
          "Claude Code always asks before writing under /Users/swarchisk./ (trailing dot), and in -p mode that is a "
          "denial, so a generator in the repo could not write files.",
          "- `--allowedTools` also lists Read,Write,Edit (dontAsk otherwise denies every write); `--restricted` keeps "
          "them inside the sandbox. check.sh and TASK.md are denied to Write/Edit and carry the macOS uchg flag.",
          "- The installed RTL is designs/<seed>/<top>.v (build_tasks.py reads <top>.v), copied from <seed>.v.",
          "- A probe is repeated after a SPEC DISPUTES retry, so the too-easy decision uses the current design.",
          "- Solver calls time out after 40 minutes, not 20 (the same deadline Terra's requests get in llm.py): the "
          "smoke test's Fable suite took 16.3 minutes at medium effort (100k output tokens), so 20 would have cut many "
          "Fable suites on larger designs. A solver call that times out gets one more try.",
          "- Each sandbox's examples/ also has diff_format.md, a reference of every diff.json field the checker reads "
          "(TASK.md asks for phases, rules and timeouts, which examples/diff.json does not show; the smoke-test "
          "generator could not find the phases format).",
          "- The gate's self-check also fails when a compared output is X or Z (TASK.md bans behavior that depends "
          "on undefined values).",
          "- Solvers see, besides SYSTEM and the prompt: Claude Code's one-line SDK identity before SYSTEM, the "
          "account email, and a short environment block (cwd, platform, date)."]
    path.write_text("\n".join(L) + "\n")


# ---------------------------------------------------------------- main
def cleanup_stale():
    """Kill process groups and containers left by an earlier runner of the same mode, and count the reservations of
    Terra asks that runner left unfinished (killed or rebooted: their in-flight requests may be billed)."""
    for name in list(STATE.get("terra_inflight", {})):
        settle_ask(name, clean=False)
    for pid, what in list(STATE.get("running_pgids", {}).items()):
        try:
            os.killpg(int(pid), signal.SIGTERM)
            log(f"killed leftover process group {pid} ({what})")
        except (ProcessLookupError, PermissionError):
            pass
    STATE["running_pgids"] = {}
    kill_containers()


def runner_alive():
    try:
        with open(LOCK_PATH, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError:
        return True


def main():
    global MODE, LOCK_FD
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["run", "smoke", "report", "status"])
    ap.add_argument("--stop-after", choices=["gen", "gate", "install", "probe"])
    ap.add_argument("--smoke", action="store_true", help="report/status for the smoke test")
    a = ap.parse_args()
    if a.cmd in ("run", "smoke"):      # one runner at a time (they share the Terra ledger and the Claude limit)
        LOCK_FD = open(LOCK_PATH, "a+")
        try:
            fcntl.flock(LOCK_FD, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sys.exit(f"another runner is running (it holds {LOCK_PATH}); not starting a second one")
    MODE = Mode("smoke" if a.cmd == "smoke" or a.smoke else "run")
    MODE.stop_after = a.stop_after
    if MODE.state_path.exists():
        STATE.update(json.loads(MODE.state_path.read_text()))
    STATE.setdefault("designs", {})
    if a.cmd == "report":
        write_report()
        print(f"wrote {'REPORT.md' if MODE.name == 'run' else 'REPORT_smoke.md'}")
        return
    if a.cmd == "status":
        for s, d in STATE["designs"].items():
            print(f"{s:<14} {d['stage']:<8} calls {len(d['gen_calls'])} versions {len(d['versions'])} "
                  f"gate retries {d.get('gate_retries_total', 0)} disputes {d['disputes_used']} easy {d['too_easy_used']}")
        print(f"runner alive: {runner_alive()} (last pid {STATE.get('runner_pid')}); Terra counted ${LEDGER.spent():.2f}; "
              f"limit waits {STATE.get('limit_waits', 0)}; stopped: {STATE.get('stopped')}")
        return
    try:
        os.setsid()          # own session: survives the terminal or app that launched it
    except OSError:
        pass
    keep_awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], start_new_session=True)
    STATE.pop("stopped", None)
    STATE.setdefault("started", now())
    STATE["runner_pid"] = os.getpid()
    try:
        preflight()
        cleanup_stale()
    except Stopped:
        log(f"runner {MODE.name} could not start: {STOP_REASON[0]}")
        write_report()
        return
    save_state()
    log(f"runner {MODE.name} started (pid {os.getpid()})")

    def on_signal(signum, frame):
        threading.Thread(target=stop_run, args=(f"signal {signum}",), daemon=False).start()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    if MODE.name == "smoke":
        jobs = [[("gen_smoke", ROUNDS[0], "opus")]]
    else:
        jobs = [[(f"gen_r{r['round']}_{m}", r, m) for m in ("opus", "fable")] for r in ROUNDS]
    for round_jobs in jobs:
        if STOP.is_set():
            break
        threads = [threading.Thread(target=pipeline, args=j, name=j[0]) for j in round_jobs]
        for t in threads:
            t.start()
        while any(t.is_alive() for t in threads):
            for t in threads:
                t.join(timeout=5)
        if MODE.stop_after:
            break
    if STOP.is_set():
        kill_children()                # idempotent; the signal thread may still be on its way
    write_report()
    log(f"runner {MODE.name} finished" + (f" (stopped: {STOP_REASON[0]})" if STOP.is_set() else ""))


if __name__ == "__main__":
    main()
