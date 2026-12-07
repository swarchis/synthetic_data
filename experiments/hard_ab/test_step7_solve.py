#!/usr/bin/env python3
"""Tests of step7_solve.py on fakes: no Docker, no claude -p, no request. Stop handling and the one-run lock; Terra
tries per suite, outages, charges for asks that ended early, the projection; Claude tries and the limit and login
checks; grading resume, regrade and partial rows; the frozen-file checks. A fake claude (a Python script) stands in
for the solver; sleep processes stand in for asks and gradings. Each test works in a temp folder (STEP7 and the like
point there).

    python3 experiments/hard_ab/test_step7_solve.py
"""

import builtins
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import step7_solve as S                          # noqa: E402

SEED, SEED2 = S.ORDER[0], S.ORDER[1]
REAL = {n: getattr(S, n) for n in ("preflight", "terra_worst_each", "wait_no_containers", "run_logged", "containers",
                                   "clients", "docker_kill", "solver_cmd", "units", "grade_once", "mutants_of",
                                   "kill_children", "SOLVE_TIMEOUT", "CONTAINER_POLL", "SOLVER_CWD", "REPO", "STEP6",
                                   "STEP7", "TIERED", "frozen_problems", "image_id", "FROZEN", "claude_once",
                                   "terra_design", "grade_pair", "ORDER", "SLOTS", "time", "take_lock",
                                   "terra_part", "claude_part", "grade_part")}
REAL_UNIT = S.ClaudePart.unit
REAL_BUILD = S.run_testgen.build_prompt
PROCS = []                                       # processes a test started, killed after it

FAKE_CLAUDE = r'''
import json, sys, time
mode, model = sys.argv[1], sys.argv[2]
sys.stdin.read()
if mode == "sleep":
    time.sleep(60)
if mode == "crash_text":          # dies with no result line after the model wrote limit- and login-like text
    print(json.dumps({"type": "system", "subtype": "init", "slash_commands": ["/login"]}))
    text = "```python\n# hold reset 5 cycles; the bus answers 401; limit reached\nimport cocotb\n```"
    print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}))
    sys.exit(1)
if mode == "limit_stderr":
    sys.stderr.write("Claude usage limit reached. Your limit will reset at 5pm\n")
    sys.exit(1)
if mode == "outage":              # nov15's 529 shape: retries, a synthetic message, an api_error result, no model usage
    print(json.dumps({"type": "system", "subtype": "init"}))
    print(json.dumps({"type": "system", "subtype": "api_retry", "attempt": 1, "error_status": 529}))
    msg = "API Error: Unable to connect to API: SSL certificate hostname mismatch"
    print(json.dumps({"type": "assistant", "message": {"model": "<synthetic>", "content": [{"type": "text",
                      "text": msg}]}, "error": "server_error", "is_api_error_message": True}))
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "terminal_reason": "api_error",
                      "num_turns": 1, "result": msg, "modelUsage": {}}))
    sys.exit(1)
if mode == "outage_bare":         # the CLI fails before the stream starts
    sys.stderr.write("API Error: Unable to connect to API: SSL certificate hostname mismatch\n")
    sys.exit(1)
if mode in ("term_self", "exit143"):   # killed from outside (a logout, a pkill) after the model wrote a turn
    text = "```python\nimport cocotb  # part one\n"
    print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}],
                                                       "stop_reason": "max_tokens"}}), flush=True)
    if mode == "exit143":         # a wrapper's exit code (128 + SIGTERM) when its claude dies by SIGTERM
        sys.exit(143)
    import os, signal
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(10)
if mode.startswith("crash_"):    # the CLI crashes by itself (SIGABRT, as node does on 'heap out of memory', SIGSEGV)
    text = "```python\nimport cocotb  # a long answer\n"
    print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}), flush=True)
    import os, signal
    os.kill(os.getpid(), getattr(signal, mode[len("crash_"):]))
    time.sleep(10)
if mode == "hang_long_stderr":    # a long stderr whose last line is the diagnostic, then a hang until the timeout
    sys.stderr.write("E" * 5000 + "\n[claude-code:last_diagnostic] stream closed by the server\n")
    sys.stderr.flush()
    time.sleep(60)
if mode == "hang_stderr":         # a diagnostic on stderr, then a hang until the timeout
    sys.stderr.write('[claude-code:unrecognized_model] {"model":"' + model + '"}\n')
    sys.stderr.flush()
    time.sleep(60)
text ="```python\nimport cocotb\n```"
print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}],
                                                   "stop_reason": "end_turn"}}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": text,
                  "modelUsage": {model: {"outputTokens": 100, "inputTokens": 10}}}))
'''


def rows(p):
    return S.read_rows(p)


def alive(pid, wait=3.0):
    """True if pid still runs after up to `wait` seconds (a killed child of a dead parent is reaped by launchd)."""
    end = time.time() + wait
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        if time.time() > end:
            return True
        time.sleep(0.1)


def setup(root):
    for k, v in REAL.items():
        setattr(S, k, v)
    S.run_testgen.build_prompt = REAL_BUILD
    S.ClaudePart.unit = REAL_UNIT
    S.REPO = root                                # rel() needs paths inside REPO
    S.STEP6, S.STEP7, S.TIERED = root / "step6", root / "results" / "hard_ab" / "step7", root / "tiered"
    S.STOP.clear()
    S.SIGNALS.clear()
    S.CHILDREN.clear()
    S.KILLED.clear()
    S.HANDLED[0] = 0
    S.OPTS["past_projection"] = False
    S.STEP7.mkdir(parents=True)


def fake_claude(root, mode):
    """solver_cmd -> the fake claude; units, prompts and preflight faked for SEED."""
    (root / "fake_claude.py").write_text(FAKE_CLAUDE)
    S.solver_cmd = lambda solver: [sys.executable, str(root / "fake_claude.py"), mode, S.MODELS[solver]]
    S.units = lambda seed, solver: [(f"{seed}#{k}", root / "task") for k in range(S.SAMPLES[solver])]
    S.run_testgen.build_prompt = lambda u, cfg: ({"seed": SEED}, "prompt\n" + S.run_testgen.TIMING_TS3)
    S.preflight = lambda seed: []
    S.SOLVER_CWD = root / "solver_cwd"
    S.SOLVER_CWD.mkdir(exist_ok=True)


def child(kind):
    p = S.start_child(["sleep", "60"], kind)
    PROCS.append(p)
    return p


# ---- signals ----
def t_first_signal_stops_every_part_and_kills_nothing(root):
    seen, kills = {}, []
    S.kill_children = lambda: kills.append(1) or []

    def part(name):
        while name not in S.STOP:
            time.sleep(0.05)
        seen[name] = S.STOP[name]

    S.SIGNALS.append(signal.SIGINT)
    S.watch([threading.Thread(target=part, args=(n,)) for n in ("terra", "claude", "grade")])
    assert seen == {n: "stopped by SIGINT" for n in ("terra", "claude", "grade")}, seen
    assert not kills


def t_second_signal_kills_claude_and_grading_never_terra(root):
    terra, claude, grade = child("terra"), child("claude"), child("grade")
    killed_ids = []
    S.containers = lambda label: ["c1"] if label == "hard_ab=step7_grade" else []
    S.docker_kill = lambda ids: killed_ids.extend(ids)

    def part():
        time.sleep(1.5)                          # the first signal is handled alone
        assert claude.poll() is None, "the first signal killed a Claude call"
        S.SIGNALS.append(signal.SIGTERM)
        end = time.time() + 10
        while claude.poll() is None and time.time() < end:
            time.sleep(0.1)

    S.SIGNALS.append(signal.SIGINT)
    S.watch([threading.Thread(target=part)])
    assert claude.wait(5) == -signal.SIGKILL, claude.returncode
    assert claude.pid in S.KILLED
    assert terra.poll() is None, "a Terra ask was killed"
    assert grade.poll() is None                  # its container is killed (docker_kill), not the client
    assert killed_ids == ["c1"], killed_ids


def t_second_watch_does_not_act_again(root):
    kills = []
    S.kill_children = lambda: kills.append(1) or []
    S.SIGNALS.extend([signal.SIGINT, signal.SIGINT])
    S.HANDLED[0] = 2                             # the chain's first watch acted on both
    S.watch([threading.Thread(target=time.sleep, args=(1.2,))])
    assert not kills, kills
    S.SIGNALS.append(signal.SIGINT)              # not a third signal through on_signal: only the watch's count
    S.watch([threading.Thread(target=time.sleep, args=(1.2,))])
    assert kills == [1], kills


def t_no_child_starts_after_a_signal(root):
    S.SIGNALS.append(signal.SIGTERM)
    try:
        S.start_child(["sleep", "60"], "claude")
    except S.Stop:
        pass
    else:
        raise AssertionError("a child started after a signal")
    assert not S.CHILDREN


def t_third_signal_kills_claude_and_exits(root):
    code = (f"import sys, signal\nsys.path.insert(0, {str(HERE)!r})\nimport step7_solve as S\n"
            "q = {'stdout': S.subprocess.DEVNULL, 'stderr': S.subprocess.DEVNULL}\n"
            "t = S.start_child(['sleep', '60'], 'terra', **q)\nc = S.start_child(['sleep', '60'], 'claude', **q)\n"
            "print(t.pid, c.pid, flush=True)\n"
            "for _ in range(3):\n    S.on_signal(signal.SIGINT, None)\nprint('not reached', flush=True)\n")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    tp, cp = map(int, p.stdout.split()[:2])
    try:
        assert p.returncode == 130, (p.returncode, p.stdout, p.stderr)
        assert "not reached" not in p.stdout
        assert not alive(cp), "the Claude call outlived the third signal"
        assert alive(tp, wait=0.5), "the Terra ask did not outlive the third signal"
    finally:
        for pid in (tp, cp):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


def t_part_commands_exit_1_after_their_part_stopped(root):
    """resume-3: terra, claude and grade exit 1 when their part stopped (a script that chains them must not go on with
    the next step), and 0 when it did not."""
    import argparse
    S.take_lock = lambda: None
    a = argparse.Namespace(yes=True, past_projection=False)
    for part, cmd in (("terra", S.cmd_terra), ("claude", S.cmd_claude), ("grade", S.cmd_grade)):
        for stops in (True, False):
            S.STOP.clear()

            def f(*args, part=part, stops=stops):
                if stops:
                    S.STOP[part] = f"{part}: a test stop"
            setattr(S, f"{part}_part", f)
            try:
                cmd(a)
                code = "returned"
            except SystemExit as e:
                code = e.code
            if stops:
                assert code == 1, f"{part}: exit {code!r} after its part stopped, want 1"
            else:
                assert code in (0, None, "returned"), f"{part}: exit {code!r} when its part did not stop, want 0"


def _chain_with_a_second_signal(root):
    """cmd_chain with stub parts: the first signal comes before it starts, the second once the parts have stopped,
    while they still run (each winds down 1.5 s after the second is handled). Returns (the exit code, or what
    cmd_chain raised; chain.log)."""
    import argparse
    S.take_lock = lambda: None
    S.containers = lambda label: ["c1"] if label == "hard_ab=step7_grade" else []
    threads = []

    def stub(name):
        def f(*args):
            threads.append(threading.current_thread())
            end = time.time() + 15
            while name not in S.STOP and time.time() < end:
                time.sleep(0.05)
            if name == "claude":
                time.sleep(0.2)
                S.SIGNALS.append(signal.SIGINT)
            while S.HANDLED[0] < 2 and time.time() < end:
                time.sleep(0.05)
            time.sleep(1.5)
        return f

    S.terra_part, S.claude_part, S.grade_part = stub("terra"), stub("claude"), stub("grade")
    log = S.STEP7 / "chain.log"
    log.unlink(missing_ok=True)
    S.STOP.clear()
    S.SIGNALS.clear()
    S.HANDLED[0] = 0
    S.SIGNALS.append(signal.SIGINT)
    try:
        S.cmd_chain(argparse.Namespace(yes=True, past_projection=False))
        out = "returned"
    except SystemExit as e:
        out = e.code
    except Exception as e:
        out = e
    finally:
        for t in list(threads):
            t.join(20)
    return out, log.read_text()


def t_watch_survives_a_docker_kill_that_fails(root):
    """resume-6: on the second signal, a docker kill of the grading containers that times out (Docker hangs) is logged
    and does not kill the main thread: the second signal is logged, the chain goes on to grade_last and 'chain end',
    and exits 1. Any other error while the main thread acts on a signal is logged with its traceback, and it keeps
    watching."""
    real_run = subprocess.run

    def run(cmd, *args, **kw):
        if list(cmd[:2]) == ["docker", "kill"]:
            raise subprocess.TimeoutExpired(cmd, 120)
        return real_run(cmd, *args, **kw)

    subprocess.run = run
    try:
        out, log = _chain_with_a_second_signal(root)
    finally:
        subprocess.run = real_run
    assert out == 1, f"chain ended with {out!r}, want exit 1"
    assert "(second)" in log and "chain end" in log, log
    assert "docker kill" in log and "c1" in log and "TimeoutExpired" in log, log
    # an error in the signal handling itself (here docker_kill raises): logged with its traceback, and watched on
    S.docker_kill = lambda ids: (_ for _ in ()).throw(OSError("docker: no such file"))
    out, log = _chain_with_a_second_signal(root)
    assert out == 1, f"chain ended with {out!r}, want exit 1"
    assert "Traceback" in log and "OSError: docker: no such file" in log and "chain end" in log, log


# ---- Claude calls ----
def t_claude_call_answers(root):
    fake_claude(root, "ok")
    assert S.ClaudePart([]).unit(SEED, "opus", 0) == "done"
    d = S.claude_dir(SEED, "opus")
    ans = rows(d / "answers.jsonl")
    assert len(ans) == 1 and ans[0]["status"] == "answered" and ans[0]["tries"] == 1 and ans[0]["code_parses"], ans
    ends = [c for c in rows(d / "calls.jsonl") if "end" in c]
    assert len(ends) == 1 and ends[0]["counted"] and ends[0]["ok"] and not ends[0]["killed"], ends
    assert not S.CHILDREN


def t_killed_claude_call_is_not_a_try(root):
    fake_claude(root, "sleep")
    part, res = S.ClaudePart([]), []
    th = threading.Thread(target=lambda: res.append(part.unit(SEED, "fable", 1)))
    th.start()
    end = time.time() + 20
    while not S.CHILDREN and time.time() < end:
        time.sleep(0.05)
    assert S.CHILDREN, "the fake claude did not start"
    S.SIGNALS.extend([signal.SIGINT, signal.SIGINT])
    S.containers = lambda label: []
    S.kill_children()
    th.join(20)
    assert res == ["stopped"], res
    d = S.claude_dir(SEED, "fable")
    ends = [c for c in rows(d / "calls.jsonl") if "end" in c]
    assert len(ends) == 1 and ends[0]["killed"] and not ends[0]["counted"], ends
    assert ends[0]["error"].startswith("killed by a signal"), ends[0]["error"]
    assert not (d / "answers.jsonl").exists()
    # a rerun asks the suite again, as its first try
    S.SIGNALS.clear()
    S.KILLED.clear()
    fake_claude(root, "ok")
    assert part.unit(SEED, "fable", 1) == "done"
    ans = rows(d / "answers.jsonl")
    assert ans[0]["status"] == "answered" and ans[0]["tries"] == 1 and ans[0]["call"].endswith("_1_try1"), ans


def t_timeouts_are_tries(root):
    fake_claude(root, "sleep")
    S.SOLVE_TIMEOUT = 1
    assert S.ClaudePart([]).unit(SEED, "opus", 2) == "done"
    d = S.claude_dir(SEED, "opus")
    ends = [c for c in rows(d / "calls.jsonl") if "end" in c]
    assert [c["counted"] for c in ends] == [True, True] and all(c["timed_out"] for c in ends), ends
    ans = rows(d / "answers.jsonl")
    assert ans[0]["status"] == "error" and ans[0]["tries"] == 2 and "timed out" in ans[0]["reason"], ans


def unit_or_stop(part, *u):
    try:
        return part.unit(*u)
    except S.Stop as e:
        return f"Stop: {e}"


def t_outage_is_not_a_try_and_stops_claude(root):
    """claude-1: an API or connection failure (the named model wrote nothing) must not use up tries."""
    d = S.claude_dir(SEED, "opus")
    for mode, k in (("outage", 0), ("outage_bare", 1)):
        fake_claude(root, mode)
        res = unit_or_stop(S.ClaudePart([]), SEED, "opus", k)
        assert res.startswith("Stop: ") and "wrote nothing" in res, (mode, res)
        ends = [c for c in rows(d / "calls.jsonl") if "end" in c and c["task_id"] == f"{SEED}#{k}"]
        assert len(ends) == 1 and not ends[0]["counted"], (mode, ends)
    assert not (d / "answers.jsonl").exists(), rows(d / "answers.jsonl")
    # the part stops at the first such call: the next suite in the queue is not asked
    fake_claude(root, "outage")
    part = S.ClaudePart([(SEED, "opus", 2), (SEED, "opus", 3)])
    part.worker()
    assert "wrote nothing" in S.STOP.get("claude", ""), S.STOP
    assert {c["task_id"] for c in rows(d / "calls.jsonl")} == {f"{SEED}#{k}" for k in range(3)}
    S.STOP.clear()
    fake_claude(root, "ok")                      # a rerun asks the suite again, as its first try
    assert S.ClaudePart([]).unit(SEED, "opus", 0) == "done"
    ans = rows(d / "answers.jsonl")
    assert ans[0]["status"] == "answered" and ans[0]["tries"] == 1 and ans[0]["call"].endswith("_0_try1"), ans


def t_external_kill_is_not_a_try(root):
    """claude-2: a call killed by a signal this script did not send is not a try."""
    d = S.claude_dir(SEED, "fable")
    for mode, k in (("term_self", 0), ("exit143", 1)):
        fake_claude(root, mode)
        res = unit_or_stop(S.ClaudePart([]), SEED, "fable", k)
        assert res.startswith("Stop: ") and "did not send" in res, (mode, res)
        ends = [c for c in rows(d / "calls.jsonl") if "end" in c and c["task_id"] == f"{SEED}#{k}"]
        assert len(ends) == 1 and ends[0]["killed"] and not ends[0]["counted"], (mode, ends)
        # v4-claude-1: the error and the Stop line name the rc and the signal (the operator tells a kill from a crash)
        want = "rc -15, SIGTERM" if mode == "term_self" else "rc 143 (128 + SIGTERM)"
        assert want in ends[0]["error"] and want in res, (mode, ends[0]["error"], res)
    assert not (d / "answers.jsonl").exists(), rows(d / "answers.jsonl")
    # a shutdown: the script gets its SIGTERM and so does the call; the unit stops with no try counted
    fake_claude(root, "sleep")
    part, res = S.ClaudePart([]), []
    th = threading.Thread(target=lambda: res.append(unit_or_stop(part, SEED, "fable", 2)))
    th.start()
    end = time.time() + 20
    while not S.CHILDREN and time.time() < end:
        time.sleep(0.05)
    assert S.CHILDREN, "the fake claude did not start"
    S.SIGNALS.append(signal.SIGTERM)
    os.killpg(next(iter(S.CHILDREN)), signal.SIGTERM)
    th.join(20)
    assert res == ["stopped"], res
    ends = [c for c in rows(d / "calls.jsonl") if "end" in c and c["task_id"] == f"{SEED}#2"]
    assert len(ends) == 1 and ends[0]["killed"] and not ends[0]["counted"], ends
    S.SIGNALS.clear()
    fake_claude(root, "ok")                      # a rerun: the first try again
    assert S.ClaudePart([]).unit(SEED, "fable", 0) == "done"
    ans = rows(d / "answers.jsonl")
    assert ans[0]["tries"] == 1 and ans[0]["call"].endswith("_0_try1"), ans


def t_timeout_keeps_the_stderr(root):
    """claude-4: what the CLI wrote on stderr before a timeout is kept."""
    fake_claude(root, "hang_stderr")
    S.SOLVE_TIMEOUT = 1
    assert S.ClaudePart([]).unit(SEED, "opus", 0) == "done"
    d = S.claude_dir(SEED, "opus")
    ends = [c for c in rows(d / "calls.jsonl") if "end" in c]
    assert [c["counted"] for c in ends] == [True, True] and all(c["timed_out"] for c in ends), ends
    assert all("unrecognized_model" in c["error"] and c["error"].startswith("timed out") for c in ends), ends
    err = (d / "calls" / f"{ends[0]['name']}.err.txt").read_text()
    assert "unrecognized_model" in err and "timed out" in err, err
    assert "unrecognized_model" in rows(d / "answers.jsonl")[0]["reason"]


def t_crash_signal_is_a_try(root):
    """v4-claude-1: a CLI that crashes by itself (SIGABRT, SIGSEGV, SIGBUS) is a failed try (PREREG: error, nonzero
    exit), not an outside kill: a crash that repeats reaches 'no answer' after 2 tries, and the part goes on."""
    d = S.claude_dir(SEED, "opus")
    for k, sig in enumerate(("SIGABRT", "SIGSEGV", "SIGBUS")):
        fake_claude(root, f"crash_{sig}")
        res = unit_or_stop(S.ClaudePart([]), SEED, "opus", k)
        assert res == "done", (sig, res)
        ends = [c for c in rows(d / "calls.jsonl") if "end" in c and c["task_id"] == f"{SEED}#{k}"]
        assert [c["counted"] for c in ends] == [True, True], (sig, ends)
        assert not any(c["killed"] or c["external_kill"] for c in ends), (sig, ends)
        want = f"rc {-getattr(signal, sig)}, {sig}"
        assert all(want in c["error"] for c in ends), (sig, want, ends)
        ans = [r for r in rows(d / "answers.jsonl") if r["task_id"] == f"{SEED}#{k}"]
        assert len(ans) == 1 and ans[0]["status"] == "error" and ans[0]["tries"] == 2, (sig, ans)
        assert want in ans[0]["reason"], (sig, ans)
    assert "claude" not in S.STOP, S.STOP


def t_error_keeps_the_last_diagnostic_line(root):
    """v4-claude-1 (nit): with a long stderr, the error, the answers reason and chain.log keep the CLI's last line."""
    fake_claude(root, "hang_long_stderr")
    S.SOLVE_TIMEOUT = 1
    assert S.ClaudePart([]).unit(SEED, "opus", 0) == "done"
    d = S.claude_dir(SEED, "opus")
    ends = [c for c in rows(d / "calls.jsonl") if "end" in c]
    assert [c["counted"] for c in ends] == [True, True] and all(c["timed_out"] for c in ends), ends
    last = "[claude-code:last_diagnostic] stream closed by the server"
    assert all(c["error"].startswith("timed out") and last in c["error"] for c in ends), ends
    assert all(len(c["error"]) <= 400 for c in ends), [len(c["error"]) for c in ends]
    assert last in rows(d / "answers.jsonl")[0]["reason"], rows(d / "answers.jsonl")
    log = (S.STEP7 / "chain.log").read_text()       # one FAILED line per try, each with the CLI's last line
    assert log.count("FAILED") == 2 and log.count(last) == 2, log


def t_claude_config_survives_a_kill_while_written(root):
    """v4-claude-2: a kill while unit() writes the Claude run's config.json must not leave a cut file (grade_set
    reads it, and a cut one makes every grading of the pair stop)."""
    fake_claude(root, "ok")
    d = S.claude_dir(SEED, "opus")
    real_write = Path.write_text

    def write_text(self, data, *a, **kw):        # dies halfway through the first write of d/config.json*
        if self.parent == d and self.name.startswith("config.json") and not fired:
            fired.append(self.name)
            with open(self, "w") as f:
                f.write(data[:len(data) // 2])
            raise Crash()
        return real_write(self, data, *a, **kw)
    fired = []
    Path.write_text = write_text
    try:
        try:
            S.ClaudePart([]).unit(SEED, "opus", 0)
        except Crash:
            pass
    finally:
        Path.write_text = real_write
    assert fired, "the write was not hit"
    assert S.ClaudePart([]).unit(SEED, "opus", 0) == "done"      # the rerun
    cfg = json.loads((d / "config.json").read_text())
    want = S.claude_config(SEED, "opus")
    assert {k: v for k, v in cfg.items() if k != "started"} == {k: v for k, v in want.items() if k != "started"}, cfg


def t_limit_pause_holds_a_second_try(root):
    """claude-5: a usage-limit pause set by another slot while try 1 ran holds try 2."""
    fake_claude(root, "crash_text")              # a counted failure: try 2 follows
    part, starts, pause = S.ClaudePart([]), [], []
    real = S.claude_once

    def once(solver, prompt, base):
        starts.append(time.time())
        rec = real(solver, prompt, base)
        if len(starts) == 1:                     # another slot hit the limit while try 1 ran
            part.pause_until = time.time() + 2
            pause.append(part.pause_until)
        return rec
    S.claude_once = once
    assert part.unit(SEED, "opus", 0) == "done"
    assert len(starts) == 2 and starts[1] >= pause[0], (starts, pause)


def t_claude_worker_errors_never_pass_silently(root):
    """resume-4: a worker that dies outside its unit, or a suite lost on the way, must not end as 'every suite
    final'."""
    class Clock:                                 # a stall (system sleep) between two reads of the clock
        def __init__(self, seq):
            self.seq = list(seq)

        def time(self):
            return self.seq.pop(0) if self.seq else time.time()

        def sleep(self, s):
            time.sleep(s)
    part = S.ClaudePart([])
    t0 = time.time()
    part.pause_until = t0 + 0.5
    S.time = Clock([t0, t0 + 2.0, t0 + 2.0])
    try:
        part.wait_pause()                        # must not raise (a negative sleep length)
    finally:
        S.time = time
    # an error in the wait (outside unit()) stops the part instead of killing the thread quietly
    part = S.ClaudePart([(SEED, "opus", 0)])

    def boom():
        raise ValueError("sleep length must be non-negative")
    part.wait_pause = boom
    th = threading.Thread(target=part.worker)
    th.start()
    th.join(20)
    assert "ValueError" in S.STOP.get("claude", ""), S.STOP
    S.STOP.clear()
    # claude_run reports 'every suite final' only if it is so
    fake_claude(root, "ok")
    S.ORDER, S.SLOTS = [SEED], 1
    S.ClaudePart.unit = lambda self, seed, solver, k: "done"   # a suite lost on the way: no answers row
    S.claude_run()
    log = (S.STEP7 / "chain.log").read_text()
    assert "every suite final" not in log, log
    assert SEED in S.STOP.get("claude", "") and "not final" in S.STOP["claude"], S.STOP
    assert not (S.STEP7 / SEED / "opus" / "final.json").exists()


def t_claude_unit_errors_log_the_traceback(root):
    """resume-7: an unexpected error in a Claude unit is logged with its traceback."""
    part = S.ClaudePart([(SEED, "opus", 0)])
    part.unit = lambda seed, solver, k: {}["result"]
    part.worker()
    assert S.STOP["claude"].endswith("KeyError: 'result'"), S.STOP
    log = (S.STEP7 / "chain.log").read_text()
    assert "Traceback" in log and "{}[\"result\"]" in log.replace("'", '"'), log


# ---- Terra ----
HEAD = "\n# 2026-12-05T10:00:00-08:00 $ caffeinate -i -s docker run --rm --label hard_ab=step7_terra rtl-env ask\n"


def t_unfinished_asks_are_booked_once(root):
    out = S.STEP7 / SEED / "terra"
    out.mkdir(parents=True)
    u = [f"{SEED}#{k}" for k in range(8)]
    run = out / "testgen_x"
    run.mkdir()
    rows0 = ([{"task_id": t, "status": "answered", "cost": 0.05} for t in u[:6]]
             + [{"task_id": t, "status": "error", "cost": 0.3} for t in u[6:]])
    rows3 = [{"task_id": u[6], "status": "answered", "cost": 0.05}]
    (run / "answers.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows0 + rows3))
    (out / "asks.jsonl").write_text("".join(json.dumps(r) + "\n" for r in (
        {"ask": 0, "todo": u, "rows_before": 0}, {"ask": 1, "todo": u[6:], "rows_before": 8},
        {"ask": 2, "todo": u[6:], "rows_before": 8}, {"ask": 3, "todo": u[6:], "rows_before": 8},
        {"ask": 4, "todo": u[7:], "rows_before": 9})))
    (out / "ask.log").write_text(
        HEAD + "8 to ask, 0 already answered, 4 at a time -> /work/x\n  [1/8] a\n\nanswers in /work/x/answers.jsonl\n"
        + HEAD + "2 to ask, 6 already answered, 4 at a time -> /work/x\n"                       # ended early, no row
        + HEAD + "usage: run_testgen.py ask: error: OPENAI_API_KEY is not set\n"                 # asked nothing
        + HEAD.replace("caffeinate -i -s ", "") + "2 to ask, 6 already answered, 4 at a time -> /work/x\n  [1/2] a\n"
        + HEAD + "1 to ask, 7 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
    worst = {t: 0.10 + 0.01 * k for k, t in enumerate(u)}
    got = S.book_unfinished(SEED, worst)
    ch = rows(out / "charges.jsonl")
    assert [(r["ask"], r["suites"]) for r in ch] == [(1, u[6:]), (3, u[7:])], ch       # ask 3 wrote u[6]'s row
    assert ch[0]["cost"] == 0.33 and ch[1]["cost"] == 0.17 and abs(got - 0.50) < 1e-9, ch
    assert S.book_unfinished(SEED, worst) == 0 and len(rows(out / "charges.jsonl")) == 2
    st = S.terra_state(SEED)
    assert st[u[6]] == {"answered": True, "failed": 1, "in_flight": 1}, st
    assert st[u[7]] == {"answered": False, "failed": 1, "in_flight": 2} and S.tries(st[u[7]]) == 3, st
    spent = sum(r["cost"] for r in rows0 + rows3)
    assert abs(S.terra_spent() - spent - 0.50) < 1e-9 and abs(S.terra_spent(exclude=run) - 0.50) < 1e-9


def t_unknown_in_flight_suites_need_a_decision(root):
    out = S.STEP7 / SEED / "terra"
    out.mkdir(parents=True)
    terra_run(SEED, [0])
    (out / "ask.log").write_text(HEAD + "8 to ask, 0 already answered, 4 at a time -> /work/x\n  [1/8] a\n")
    cmds = []
    fake_terra(root, lambda n, cmd, logf: 0, cmds)
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "needs a decision" in str(e), e
    else:
        raise AssertionError("no Stop when the suites in flight are not known")
    ch = rows(out / "charges.jsonl")
    assert len(ch) == 1 and ch[0]["suites"] is None and abs(ch[0]["cost"] - 0.8) < 1e-9 and not cmds, ch


def fake_terra(root, script, cmds):
    """run_logged for Terra asks: script(n, cmd, logf) plays the n-th ask."""
    S.preflight = lambda seed: []
    S.terra_worst_each = lambda seed: {f"{seed}#{k}": 0.2 for k in range(8)}
    S.wait_no_containers = lambda label, part, what: None

    def run_logged(cmd, logf, kind):
        assert kind == "terra"
        cmds.append(cmd)
        return script(len(cmds), cmd, logf)
    S.run_logged = run_logged


def terra_run(seed, answered, cost=0.1):
    d = S.STEP7 / seed / "terra" / "testgen_openai-gpt-6.1-terra_x"
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.json").write_text(json.dumps({"model": S.TERRA_MODEL, "prompt_version": S.PROMPT_VERSION}))
    with open(d / "answers.jsonl", "a") as f:
        for k in answered:
            f.write(json.dumps({"task_id": f"{seed}#{k}", "status": "answered", "cost": cost}) + "\n")
    return d


def t_crashed_ask_is_booked_and_resume_budget_counts_it(root):
    def script(n, cmd, logf):
        if n == 1:                               # starts, answers 2 suites, crashes
            logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n")
            terra_run(SEED, [0, 1])
            return 1
        logf.write("6 to ask, 2 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
        terra_run(SEED, range(2, 8))
        return 0
    cmds = []
    fake_terra(root, script, cmds)
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "exited 1" in str(e), e
    else:
        raise AssertionError("a crashed ask did not stop the Terra part")
    ch = rows(S.STEP7 / SEED / "terra" / "charges.jsonl")
    assert len(ch) == 1 and ch[0]["ask"] == 0 and abs(ch[0]["cost"] - 0.8) < 1e-9, ch
    assert ch[0]["suites"] == [f"{SEED}#{k}" for k in range(2, 6)], ch          # 2 rows written, 4 at a time
    assert cmds[0][:4] == ["caffeinate", "-i", "-s", "docker"], cmds[0][:4]
    assert cmds[0][cmds[0].index("--budget") + 1] == str(S.TERRA_ALLOCATION), cmds[0]
    S.terra_design(SEED)                         # the resume
    assert "--resume" in cmds[1]
    assert abs(float(cmds[1][cmds[1].index("--budget") + 1]) - (S.TERRA_ALLOCATION - 0.8)) < 1e-9, cmds[1]
    fin = json.loads((S.STEP7 / SEED / "terra" / "final.json").read_text())
    assert all(v["answered"] for v in fin["suites"].values()), fin
    assert [fin["suites"][f"{SEED}#{k}"]["maybe_in_flight"] for k in range(8)] == [0, 0, 1, 1, 1, 1, 0, 0], fin
    assert len(rows(S.STEP7 / SEED / "terra" / "charges.jsonl")) == 1


def t_signal_during_ask_lets_it_finish_then_stops(root):
    def script(n, cmd, logf):
        S.SIGNALS.append(signal.SIGINT)          # what watch() does on the signal
        S.STOP.setdefault("terra", "stopped by SIGINT")
        logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
        terra_run(SEED, range(8))
        return 0
    cmds = []
    fake_terra(root, script, cmds)
    S.terra_part()
    assert len(cmds) == 1, cmds
    assert (S.STEP7 / SEED / "terra" / "final.json").exists()
    assert not (S.STEP7 / SEED2 / "terra" / "final.json").exists()
    assert S.STOP["terra"] == "stopped by SIGINT", S.STOP
    assert not (S.STEP7 / SEED / "terra" / "charges.jsonl").exists()


def t_wait_for_an_earlier_runs_containers(root):
    S.CONTAINER_POLL = 1
    seq = iter([["x"], ["x"], [], []])
    procs = iter([[], [], ["123"], []])
    S.containers = lambda label: next(seq)
    S.clients = lambda label: next(procs)
    t0 = time.time()
    S.wait_no_containers("hard_ab=step7_grade", "grade", "a test")
    assert 2.5 < time.time() - t0 < 8, time.time() - t0
    assert "waiting before a test" in (S.STEP7 / "chain.log").read_text()
    S.containers, S.clients = (lambda label: ["x"]), (lambda label: [])
    S.SIGNALS.append(signal.SIGINT)
    try:
        S.wait_no_containers("hard_ab=step7_grade", "grade", "a test")
    except S.Stop:
        pass
    else:
        raise AssertionError("the wait went on after a signal")
    S.SIGNALS.clear()
    S.containers = lambda label: None
    try:
        S.wait_no_containers("hard_ab=step7_grade", "grade", "a test")
    except S.Stop as e:
        assert "Docker did not answer" in str(e)
    else:
        raise AssertionError("no Stop when Docker does not answer")


def t_clients_pattern(root):
    """v4-tests-1: a label unique to this run, and the fake client in its own session (main's killpg ends it), so a
    client left by a suite killed partway, or run outside the lock, is never seen here."""
    label = f"hard_ab=zz_t7_{os.getpid()}_{time.time_ns()}"
    p = subprocess.Popen(["bash", "-c", f'exec -a "dockerish run --label {label} rtl-env" sleep 60'],
                         start_new_session=True)
    PROCS.append(p)
    time.sleep(0.5)
    assert S.clients(label) == [str(p.pid)], S.clients(label)
    assert S.clients(label[:-1]) == []


def t_lock_refuses_a_second_run(root):
    try:
        S.take_lock()
        assert signal.getsignal(signal.SIGINT) is S.on_signal and signal.getsignal(signal.SIGTERM) is S.on_signal
        code = ("import fcntl, sys\nf = open(sys.argv[1], 'a+')\ntry:\n    fcntl.flock(f, fcntl.LOCK_EX | "
                "fcntl.LOCK_NB)\nexcept OSError:\n    sys.exit(3)\n")
        p = subprocess.run([sys.executable, "-c", code, str(S.STEP7 / ".solve.lock")], timeout=60)
        assert p.returncode == 3, "a second process took the lock"
    finally:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        if S.LOCK_FILE:
            S.LOCK_FILE.close()


def t_outage_stops_terra_and_a_rerun_resumes(root):
    def script(n, cmd, logf):
        if n == 1:                               # an outage: 4 requests fail, run_testgen stops sending (exit 0)
            logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n")
            d = terra_run(SEED, [])
            with open(d / "answers.jsonl", "a") as f:
                for k in range(4):
                    f.write(json.dumps({"task_id": f"{SEED}#{k}", "status": "error", "cost": 0.2,
                                        "reason": "model request failed: HTTP 503"}) + "\n")
            logf.write("\nSTOPPED: 3 errors in a row (see above); not retrying. Resume with: ask --resume /work/x\n"
                       "\nanswers in /work/x/answers.jsonl, $0.8000 spent.\n")
            return 0
        logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
        terra_run(SEED, range(8))
        return 0
    cmds = []
    fake_terra(root, script, cmds)
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "stopped early" in str(e) and "rerun resumes it" in str(e), e
    else:
        raise AssertionError("an outage did not stop the Terra part")
    assert len(cmds) == 1 and not (S.STEP7 / SEED / "terra" / "final.json").exists()
    S.terra_design(SEED)                         # later: the rerun resumes the design
    assert len(cmds) == 2 and "--resume" in cmds[1]
    fin = json.loads((S.STEP7 / SEED / "terra" / "final.json").read_text())
    assert all(v["answered"] for v in fin["suites"].values()), fin
    assert [fin["suites"][f"{SEED}#{k}"]["failed_tries"] for k in range(8)] == [1] * 4 + [0] * 4, fin
    asks = rows(S.STEP7 / SEED / "terra" / "asks.jsonl")
    assert [len(a["todo"]) for a in asks] == [8, 8] and [a["rows_before"] for a in asks] == [0, 4], asks


def t_tries_that_ran_out_unevenly_need_a_decision(root):
    d = terra_run(SEED, range(2, 8))
    with open(d / "answers.jsonl", "a") as f:
        for k in (0, 0, 0, 1):
            f.write(json.dumps({"task_id": f"{SEED}#{k}", "status": "error", "cost": 0.2}) + "\n")
    cmds = []
    fake_terra(root, lambda n, cmd, logf: 0, cmds)
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "needs a decision" in str(e) and f"{SEED}#0" in str(e) and f"{SEED}#1" in str(e), e
    else:
        raise AssertionError("no Stop when a resume would ask a suite a fourth time")
    assert not cmds and not (S.STEP7 / SEED / "terra" / "final.json").exists()
    with open(d / "answers.jsonl", "a") as f:    # #1 has had its 3 tries too: final, 2 suites with no answer
        for _ in range(2):
            f.write(json.dumps({"task_id": f"{SEED}#1", "status": "error", "cost": 0.2}) + "\n")
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "no answer after their tries" in str(e), e
    else:
        raise AssertionError("unanswered suites did not stop the Terra part")
    fin = json.loads((S.STEP7 / SEED / "terra" / "final.json").read_text())
    assert fin["suites"][f"{SEED}#0"] == {"answered": False, "failed_tries": 3, "maybe_in_flight": 0}, fin
    assert not cmds


def t_an_ask_that_records_nothing_stops(root):
    def script(n, cmd, logf):
        terra_run(SEED, [])
        logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
        return 0
    cmds = []
    fake_terra(root, script, cmds)
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "nothing recorded" in str(e), e
    else:
        raise AssertionError("an ask that recorded nothing was asked again")
    assert len(cmds) == 1


def t_projection_stops_before_a_design(root):
    assert S.terra_projection() is None
    for s in S.ORDER[:2]:                        # two final designs at $0.15 a suite
        terra_run(s, range(8), cost=0.15)
        (S.STEP7 / s / "terra" / "final.json").write_text("{}")
    total, mean, n = S.terra_projection()
    assert abs(total - (2.4 + 0.15 * 8 * 14)) < 1e-9 and abs(mean - 0.15) < 1e-9 and n == 2, (total, mean, n)
    cmds = []

    def script(n, cmd, logf):
        logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
        terra_run(S.ORDER[2], range(8), cost=0.15)
        return 0
    fake_terra(root, script, cmds)
    try:
        S.terra_design(S.ORDER[2])
    except S.Stop as e:
        assert "projection $19.20" in str(e) and "--past-projection" in str(e), e
    else:
        raise AssertionError("no Stop past the projection")
    assert not cmds
    S.OPTS["past_projection"] = True
    S.terra_design(S.ORDER[2])
    assert len(cmds) == 1 and (S.STEP7 / S.ORDER[2] / "terra" / "final.json").exists()


def t_money_rounds_toward_the_guard(root):
    assert S.ceil4(0.12341) == 0.1235 and S.floor4(0.12349) == 0.1234
    assert S.ceil4(0.17 + 0.16 + 0.15) == 0.48 and S.floor4(14.19 - 0.8) == 13.39


def append_rows(d, items):
    """(suite number, status) rows into the Terra run dir d's answers.jsonl."""
    with open(d / "answers.jsonl", "a") as f:
        for k, status in items:
            f.write(json.dumps({"task_id": f"{d.parents[1].name}#{k}", "status": status, "cost": 0.2}) + "\n")


def t_booking_after_an_ask_waits_for_its_container(root):
    """terra-1: the docker client exits (125) after #0's row while its container goes on; the booking after the ask
    waits for the container, so it books only what the container left with no row."""
    later = []                                   # what the container does after its client exited

    def wait(label, part, what):
        while later:
            later.pop(0)()

    def script(n, cmd, logf):
        seed = SEED if n <= 2 else SEED2
        if n in (1, 3):
            logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n  [1/8] a\n")
            d = terra_run(seed, [0])
            if n == 1:                           # A: #1 fails, #2-#7 answer, the container ends
                later.append(lambda: (append_rows(d, [(1, "error")]), terra_run(seed, range(2, 8))))
            else:                                # B: #1-#4 answer, then it is killed with #5-#7 in flight
                later.append(lambda: terra_run(seed, range(1, 5)))
            return 125
        logf.write("1 to ask, 7 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
        terra_run(seed, [1])
        return 0
    cmds = []
    fake_terra(root, script, cmds)
    S.wait_no_containers = wait
    u = [f"{SEED}#{k}" for k in range(8)]
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "exited 125" in str(e), e
    else:
        raise AssertionError("an ask whose client exited did not stop the Terra part")
    st = S.terra_state(SEED)
    assert st[u[1]] == {"answered": False, "failed": 1, "in_flight": 0}, st     # 1 real request, 1 try
    assert all(s["in_flight"] == 0 for s in st.values()), st
    ch = rows(S.STEP7 / SEED / "terra" / "charges.jsonl")
    assert [(r["ask"], r["suites"], r["cost"]) for r in ch] == [(0, [], 0.0)], ch
    S.terra_design(SEED)                         # the rerun asks #1 again: its second try
    assert len(cmds) == 2 and "--resume" in cmds[1]
    fin = json.loads((S.STEP7 / SEED / "terra" / "final.json").read_text())
    assert fin["suites"][u[1]] == {"answered": True, "failed_tries": 1, "maybe_in_flight": 0}, fin
    try:                                         # B
        S.terra_design(SEED2)
    except S.Stop as e:
        assert "exited 125" in str(e), e
    else:
        raise AssertionError("an ask whose client exited did not stop the Terra part")
    ch = rows(S.STEP7 / SEED2 / "terra" / "charges.jsonl")
    assert [(r["ask"], r["suites"]) for r in ch] == [(0, [f"{SEED2}#{k}" for k in range(5, 8)])], ch
    assert abs(ch[0]["cost"] - 0.6) < 1e-9, ch
    st = S.terra_state(SEED2)
    assert [st[f"{SEED2}#{k}"]["in_flight"] for k in range(8)] == [0] * 5 + [1] * 3, st


def t_cut_off_ledger_rows_need_a_decision(root):
    """terra-2: a charges.jsonl (any design's) or asks.jsonl that ends with a cut-off row stops the Terra part before
    anything reads or appends to it."""
    out = S.STEP7 / SEED / "terra"
    out.mkdir(parents=True)
    d = terra_run(SEED, range(6))                # #6 and #7 failed in asks 0 and 1; ask 2 had them in flight
    append_rows(d, [(6, "error"), (7, "error"), (6, "error"), (7, "error")])
    u = [f"{SEED}#{k}" for k in range(8)]
    asks = "".join(json.dumps(r) + "\n" for r in ({"ask": 0, "todo": u, "rows_before": 0},
                                                   {"ask": 1, "todo": u[6:], "rows_before": 8},
                                                   {"ask": 2, "todo": u[6:], "rows_before": 10}))
    (out / "asks.jsonl").write_text(asks)
    (out / "ask.log").write_text(
        HEAD + "8 to ask, 0 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n"
        + HEAD + "2 to ask, 6 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n"
        + HEAD + "2 to ask, 6 already answered, 4 at a time -> /work/x\n")
    cut = '{"at": "t", "ask": 2, "cost": 0.4, "r'  # ask 2's charge, cut off (a full disk while it was written)
    (out / "charges.jsonl").write_text(cut)

    def script(n, cmd, logf):
        logf.write("2 to ask, 6 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
        terra_run(SEED, [6, 7])
        return 0
    cmds = []
    fake_terra(root, script, cmds)
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "charges.jsonl" in str(e) and "needs a decision" in str(e), e
    else:
        raise AssertionError("a cut-off charges.jsonl row did not stop the Terra part")
    assert not cmds, cmds                        # #6 and #7 had their 3 tries: a 4th request
    assert (out / "charges.jsonl").read_text() == cut, "a row was appended onto the cut-off one"
    assert not (out / "final.json").exists()
    (out / "charges.jsonl").write_text("")       # now asks.jsonl's last row is cut off (ask 2 finished)
    with open(out / "ask.log", "a") as f:
        f.write("\nanswers in /work/x/answers.jsonl\n")
    (out / "asks.jsonl").write_text(asks[:-30])
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "asks.jsonl" in str(e) and "needs a decision" in str(e), e
    else:
        raise AssertionError("a cut-off asks.jsonl row did not stop the Terra part")
    assert not cmds and (out / "asks.jsonl").read_text() == asks[:-30], cmds
    (out / "asks.jsonl").write_text(asks)
    other = S.STEP7 / SEED2 / "terra"            # another design's charges count toward the budget too
    other.mkdir(parents=True)
    (other / "charges.jsonl").write_text(cut)
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert f"{SEED2}/terra/charges.jsonl" in str(e) and "needs a decision" in str(e), e
    else:
        raise AssertionError("a cut-off charges.jsonl row of another design did not stop the Terra part")
    assert not cmds, cmds


def t_projection_keeps_room_for_the_last_reservation(root):
    """terra-3: a projection under the allocation that leaves less than one request's worst case for the last
    request stops before the design."""
    for s in S.ORDER[:2]:                        # two final designs at $0.11 a suite: projection $14.08
        terra_run(s, range(8), cost=0.11)
        (S.STEP7 / s / "terra" / "final.json").write_text("{}")
    cmds = []

    def script(n, cmd, logf):
        logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
        terra_run(S.ORDER[2], range(8), cost=0.11)
        return 0
    fake_terra(root, script, cmds)
    S.terra_worst_each = lambda seed: {f"{seed}#{k}": 0.27 for k in range(8)}
    assert abs(S.terra_projection()[0] - 14.08) < 1e-9
    try:                                         # 14.08 - 0.11 + 0.27 = 14.24 > 14.19
        S.terra_design(S.ORDER[2])
    except S.Stop as e:
        assert "projection $14.08" in str(e) and "--past-projection" in str(e), e
    else:
        raise AssertionError("no Stop when the last request's worst case does not fit")
    assert not cmds
    S.OPTS["past_projection"] = True
    S.terra_design(S.ORDER[2])
    assert len(cmds) == 1 and (S.STEP7 / S.ORDER[2] / "terra" / "final.json").exists()


def t_an_ask_whose_requests_all_failed_stops(root):
    """terra-4: an outage that fails every request of an ask of 1-2 suites (no STOPPED line, exit 0) stops the Terra
    part as a STOPPED ask does: the design is not final and a rerun resumes it. No tries back to back."""
    terra_run(SEED, range(6))

    def script(n, cmd, logf):
        logf.write("2 to ask, 6 already answered, 4 at a time -> /work/x\n")
        append_rows(S.terra_dir(SEED), [(6, "error"), (7, "error")])
        logf.write("\nanswers in /work/x/answers.jsonl, $0.4000 spent.\n")
        return 0
    cmds = []
    fake_terra(root, script, cmds)
    out = S.STEP7 / SEED / "terra"
    for k in (1, 2, 3):
        try:
            S.terra_design(SEED)
        except S.Stop as e:
            assert "failed" in str(e) and "rerun resumes it" in str(e), e
        else:
            raise AssertionError("an ask whose requests all failed did not stop the Terra part")
        assert len(cmds) == k and not (out / "final.json").exists(), (len(cmds), k)
        st = S.terra_state(SEED)
        assert [S.tries(st[f"{SEED}#{j}"]) for j in (6, 7)] == [k, k], st
    try:                                         # each had its 3 tries, one per run: final, no answer
        S.terra_design(SEED)
    except S.Stop as e:
        assert "no answer after their tries" in str(e), e
    else:
        raise AssertionError("unanswered suites did not stop the Terra part")
    assert len(cmds) == 3
    fin = json.loads((out / "final.json").read_text())
    assert fin["suites"][f"{SEED}#7"] == {"answered": False, "failed_tries": 3, "maybe_in_flight": 0}, fin


def t_a_stopped_wait_after_an_ask_says_it_is_not_booked(root):
    """v4-terra-1: the ask exits 125 before its last line while its container goes on; a signal stops the wait after
    it. The Stop (chain.log, the status) says the ask is not booked yet and the next run books it after its wait;
    the next run does."""
    def script(n, cmd, logf):
        logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n  [1/8] a\n")
        terra_run(SEED, [0])
        return 125
    cmds = []
    fake_terra(root, script, cmds)
    waits = []

    def wait(label, part, what):
        waits.append(what)
        if len(waits) == 2:                      # the wait after the ask: a signal
            S.SIGNALS.append(signal.SIGINT)
            S.STOP.setdefault("terra", "stopped by SIGINT")
            raise S.Stop(S.STOP["terra"])
    S.wait_no_containers = wait
    S.terra_part()
    out = S.STEP7 / SEED / "terra"
    assert len(cmds) == 1 and not (out / "charges.jsonl").exists()
    why = S.STOP["terra"]
    assert "SIGINT" in why and "not booked yet" in why and "next run books it after its wait" in why, why
    log = (S.STEP7 / "chain.log").read_text()
    assert "not booked yet" in log and "next run books it after its wait" in log, log
    assert any("not booked yet" in line for line in S.status_lines()), S.status_lines()
    S.SIGNALS.clear()
    S.STOP.clear()
    spent = S.terra_spent()
    S.book_unfinished(SEED, S.terra_worst_each(SEED))   # what the next run's loop top does after its wait
    ch = rows(out / "charges.jsonl")
    assert [(r["ask"], r["suites"]) for r in ch] == [(0, [f"{SEED}#{k}" for k in range(1, 5)])], ch
    assert abs(S.terra_spent() - spent - 0.8) < 1e-9


def t_projection_room_uses_the_largest_worst_case_left(root):
    """v4-terra-3: the room kept for the last request is the largest request worst case over every design not yet
    final, not only the current design's: $14.08 - $0.11 + $0.20 fits $14.19, $14.08 - $0.11 + $0.30 does not."""
    for s in S.ORDER[:2]:                        # two final designs at $0.11 a suite: projection $14.08
        terra_run(s, range(8), cost=0.11)
        (S.STEP7 / s / "terra" / "final.json").write_text("{}")
    cmds = []

    def script(n, cmd, logf):
        logf.write("8 to ask, 0 already answered, 4 at a time -> /work/x\n\nanswers in /work/x/answers.jsonl\n")
        terra_run(S.ORDER[2], range(8), cost=0.11)
        return 0
    fake_terra(root, script, cmds)
    later = S.ORDER[5]
    S.terra_worst_each = lambda seed: {f"{seed}#{k}": (0.30 if seed == later and k == 3 else 0.20) for k in range(8)}
    try:
        S.terra_design(S.ORDER[2])
    except S.Stop as e:
        assert "projection $14.08" in str(e) and "$0.3000" in str(e) and "--past-projection" in str(e), e
    else:
        raise AssertionError("no Stop when a later design's largest worst case does not fit")
    assert not cmds
    (S.STEP7 / later / "terra").mkdir(parents=True)
    (S.STEP7 / later / "terra" / "final.json").write_text("{}")   # once that design is final, it no longer counts
    S.terra_design(S.ORDER[2])
    assert len(cmds) == 1 and (S.STEP7 / S.ORDER[2] / "terra" / "final.json").exists()


def t_second_signal_says_when_docker_did_not_answer(root):
    """v4-commands-1: on the second signal docker ps does not answer; chain.log says so (the grading containers may
    still run), never 'none'."""
    S.containers = lambda label: None
    S.SIGNALS.extend([signal.SIGINT, signal.SIGINT])
    S.watch([threading.Thread(target=time.sleep, args=(1.2,))])
    log = (S.STEP7 / "chain.log").read_text()
    line = [x for x in log.splitlines() if "(second)" in x]
    assert line and "none" not in line[0] and "Docker did not answer" in line[0], log
    assert "may still run" in line[0], log


def t_used_up_message_counts_every_run(root):
    """terra-6: on a resume, the 'allocation used up' stop names every step 7 Terra run's spend, the design's own
    rows included."""
    terra_run(SEED2, range(8), cost=2.0)         # $16.00 elsewhere
    terra_run(SEED, range(6), cost=0.1)          # $0.60 of this design's own
    cmds = []
    fake_terra(root, lambda n, cmd, logf: 0, cmds)
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "used up" in str(e) and "$16.6000 spent" in str(e), e
    else:
        raise AssertionError("no Stop with the allocation used up")
    assert not cmds


def t_in_flight_tries_do_not_make_a_suite_final(root):
    """resume-8: a suite whose 3 tries count a request that an ask which ended early may have had in flight is not
    made final as no answer (PREREG counts failed requests): needs a decision."""
    d = terra_run(SEED, range(1, 8))
    append_rows(d, [(0, "error"), (0, "error")])

    def script(n, cmd, logf):                    # dies after '1 to ask', perhaps before it sent anything
        logf.write("1 to ask, 7 already answered, 4 at a time -> /work/x\n")
        return 137
    cmds = []
    fake_terra(root, script, cmds)
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "exited 137" in str(e), e
    else:
        raise AssertionError("a killed ask did not stop the Terra part")
    st = S.terra_state(SEED)
    assert st[f"{SEED}#0"] == {"answered": False, "failed": 2, "in_flight": 1}, st
    try:
        S.terra_design(SEED)
    except S.Stop as e:
        assert "needs a decision" in str(e) and f"{SEED}#0" in str(e), e
    else:
        raise AssertionError("no Stop")
    assert len(cmds) == 1 and not (S.STEP7 / SEED / "terra" / "final.json").exists()


def t_limit_and_login_checks_skip_the_model_text(root):
    fake_claude(root, "crash_text")
    assert S.ClaudePart([]).unit(SEED, "opus", 3) == "done"
    d = S.claude_dir(SEED, "opus")
    ends = [c for c in rows(d / "calls.jsonl") if "end" in c]
    assert len(ends) == 2 and all(c["counted"] and not (c["limited"] or c["auth"] or c["ok"]) for c in ends), ends
    ans = rows(d / "answers.jsonl")
    assert ans[0]["status"] == "error" and ans[0]["tries"] == 2, ans
    fake_claude(root, "limit_stderr")            # a limit on stderr is still a limit, and not a try
    part = S.ClaudePart([])
    assert part.unit(SEED, "fable", 3) == "limited"
    ends = [c for c in rows(S.claude_dir(SEED, "fable") / "calls.jsonl") if "end" in c]
    assert len(ends) == 1 and ends[0]["limited"] and not ends[0]["counted"], ends
    assert part.pause_until > time.time()


def t_claude_rerun_keeps_a_good_first_try(root):
    fake_claude(root, "ok")
    d = S.claude_dir(SEED, "fable")
    (d / "calls").mkdir(parents=True)

    def earlier(k, parses):
        name = f"00{k + 1}_{k}_try1"
        (d / "calls" / f"{name}.answer.txt").write_text("```python\nimport cocotb  # first\n```")
        with open(d / "calls.jsonl", "a") as f:
            f.write(json.dumps({"task_id": f"{SEED}#{k}", "name": name, "start": "t", "counted": False,
                                "placeholder": True}) + "\n")
            f.write(json.dumps({"task_id": f"{SEED}#{k}", "name": name, "end": "t", "counted": True, "ok": True,
                                "code_parses": parses, "error": "", "input_tokens": 1, "output_tokens": 1,
                                "minutes": 1.0, "turns": 1, "cut_off": False, "killed": False, "limited": False,
                                "auth": False}) + "\n")
    earlier(0, True)                             # the run stopped after try 1 answered, before the answers row
    earlier(1, False)                            # try 1 answered with code that does not parse
    part = S.ClaudePart([])
    assert part.unit(SEED, "fable", 0) == "done"
    a0 = {r["task_id"]: r for r in rows(d / "answers.jsonl")}[f"{SEED}#0"]
    assert a0["tries"] == 1 and a0["call"] == "001_0_try1" and "# first" in a0["answer"], a0
    assert len([c for c in rows(d / "calls.jsonl") if c["task_id"] == f"{SEED}#0"]) == 2, "a new call went out"
    assert part.unit(SEED, "fable", 1) == "done"     # a second try, as before
    a1 = {r["task_id"]: r for r in rows(d / "answers.jsonl")}[f"{SEED}#1"]
    assert a1["tries"] == 2 and a1["call"].endswith("_1_try2") and a1["code_parses"], a1


def t_third_signal_kills_every_claude_call(root):
    code = (f"import sys, signal\nsys.path.insert(0, {str(HERE)!r})\nimport step7_solve as S\n"
            "q = {'stdout': S.subprocess.DEVNULL, 'stderr': S.subprocess.DEVNULL}\n"
            "gone = S.subprocess.Popen(['true'])\ngone.wait()\n"
            "S.CHILDREN[gone.pid] = (gone, 'claude')\n"        # ended, not yet unregistered: killpg fails on it
            "c = S.start_child(['sleep', '60'], 'claude', **q)\n"
            "print(c.pid, flush=True)\n"
            "for _ in range(3):\n    S.on_signal(signal.SIGINT, None)\n")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    cp = int(p.stdout.split()[0])
    try:
        assert p.returncode == 130, (p.returncode, p.stdout, p.stderr)
        assert not alive(cp), "a Claude call outlived the third signal"
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(cp, signal.SIGKILL)


def t_unexpected_errors_stop_the_part(root):
    S.terra_design = lambda seed: {}["boom"]
    S.terra_part()
    assert S.STOP["terra"].startswith("unexpected error: KeyError"), S.STOP
    assert "Traceback" in (S.STEP7 / "chain.log").read_text()
    (S.STEP7 / SEED / "opus").mkdir(parents=True)
    (S.STEP7 / SEED / "opus" / "final.json").write_text("{}")
    S.grade_pair = lambda seed, solver: None + 1
    S.grade_part(None)
    assert S.STOP["grade"].startswith("unexpected error: TypeError"), S.STOP


def t_frozen_problems_catch_missing_and_changed_files(root):
    d = root / "pkg"
    d.mkdir()
    (d / "a.txt").write_text("a")
    (d / "b.txt").write_text("b")
    S.FROZEN = root / "FROZEN.md"
    S.FROZEN.write_text("# t\n\n## one\n\n| path | sha256 |\n|---|---|\n"
                        + "".join(f"| `pkg/{n}` | `{S.sha(d / n)}` |\n" for n in ("a.txt", "b.txt")))
    assert S.frozen_problems(["pkg"]) == []
    (d / "b.txt").unlink()
    (d / "a.txt").write_text("A")
    (d / "c.txt").write_text("c")
    assert sorted(S.frozen_problems(["pkg"])) == ["pkg/a.txt: changed since FROZEN.md hashed it",
                                                   "pkg/b.txt: missing (FROZEN.md lists it)",
                                                   "pkg/c.txt: not in FROZEN.md"], S.frozen_problems(["pkg"])
    assert S.frozen_problems(["pkg/b.txt"]) == ["pkg/b.txt: missing (FROZEN.md lists it)"]
    assert S.frozen_problems(["nothing"]) == ["nothing: missing"]


def t_solver_files_cover_the_imports(root):
    import ast
    repo = REAL["REPO"]
    dirs = [repo / "scripts", repo / "experiments" / "hard_ab", repo / "experiments" / "gen_designs"]

    def closure(start):
        seen, todo = set(), [repo / start]
        while todo:
            f = todo.pop()
            if f in seen:
                continue
            seen.add(f)
            for n in ast.walk(ast.parse(f.read_text())):
                mods = ([a.name.split(".")[0] for a in n.names] if isinstance(n, ast.Import) else
                        [n.module.split(".")[0]] if isinstance(n, ast.ImportFrom) and n.module and n.level == 0
                        else [])
                for m in mods:
                    hit = next((d / f"{m}.py" for d in [f.parent] + dirs if (d / f"{m}.py").exists()), None)
                    if hit and hit not in seen:
                        todo.append(hit)
        return {str(x.relative_to(repo)) for x in seen}
    for start in ("experiments/hard_ab/step7_solve.py", "scripts/run_testgen.py", "experiments/hard_ab/report.py"):
        missing = closure(start) - set(S.SOLVER_FILES)
        assert not missing, (start, sorted(missing))
    assert "experiments/hard_ab/step5_order.json" in S.SOLVER_FILES


def t_preflight_runs_one_at_a_time(root):
    live, peak, lock = [0], [0], threading.Lock()

    def frozen_problems(paths):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.2)
        with lock:
            live[0] -= 1
        return []
    S.frozen_problems = frozen_problems
    ts = [threading.Thread(target=S.preflight, args=(SEED,)) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert peak[0] == 1, peak


# ---- grading ----
def t_grading_runs_the_preflight(root):
    rd = S.claude_dir(SEED, "opus")              # everything a grading needs, so only the preflight can stop it
    rd.mkdir(parents=True)
    (rd / "config.json").write_text(json.dumps(S.claude_config(SEED, "opus")))
    (rd / "answers.jsonl").write_text(json.dumps({"task_id": f"{SEED}#0", "status": "answered", "code": "x",
                                                  "prompt_task": "t"}) + "\n")
    S.mutants_of = lambda seed, which: {seed: ["t_1"]}
    S.preflight = lambda seed: ["scripts/testgen.py: changed since FROZEN.md hashed it"]
    S.grade_once = lambda *a: (_ for _ in ()).throw(AssertionError("graded despite the preflight"))
    try:
        S.grade_pair(SEED, "opus")
    except S.Stop as e:
        assert "preflight before grading" in str(e) and "testgen.py" in str(e), e
    else:
        raise AssertionError("no Stop")


def t_regrade_resumes_after_a_crash_between_writes(root):
    rd = S.claude_dir(SEED, "opus")
    rd.mkdir(parents=True)
    (rd / "config.json").write_text(json.dumps(S.claude_config(SEED, "opus")))
    (rd / "answers.jsonl").write_text("".join(json.dumps({"task_id": f"{SEED}#{k}", "status": "answered",
                                                          "code": "x", "prompt_task": "t"}) + "\n" for k in range(2)))
    S.mutants_of = lambda seed, which: {seed: ["t_1"]}
    gd = S.STEP7 / SEED / "opus" / "grade_current"
    S.grade_once = lambda *a: (_ for _ in ()).throw(S.Stop("not reached"))
    try:                                         # grade_set writes its inputs, then the first grading stops
        S.grade_set(SEED, "opus", "current")
    except S.Stop:
        pass
    first = [{"task_id": f"{SEED}#0", "status": "graded", "reason": "caught 3/40"},
             {"task_id": f"{SEED}#1", "status": "graded", "reason": "caught 1/40 (5 timed out)"}]
    text = "".join(json.dumps(r) + "\n" for r in first)
    (gd / "results.jsonl").write_text(text)      # a crash after the backup, before results.jsonl's rewrite
    (gd / "results.before_regrade.jsonl").write_text(text)
    calls = []

    def grade_once(seed, solver, which, jobs):   # like run_testgen grade: grades only suites with no row
        have = {r["task_id"] for r in rows(gd / "results.jsonl")}
        todo = sorted({f"{SEED}#{k}" for k in range(2)} - have)
        calls.append((jobs, todo))
        with open(gd / "results.jsonl", "a") as f:
            for t in todo:
                f.write(json.dumps({"task_id": t, "status": "graded", "reason": "caught 2/40"}) + "\n")
        return 0
    S.grade_once = grade_once
    S.grade_set(SEED, "opus", "current")
    assert calls == [(S.REGRADE_JOBS, [f"{SEED}#1"])], calls
    res = {r["task_id"]: r for r in rows(gd / "results.jsonl")}
    assert res[f"{SEED}#1"]["reason"] == "caught 2/40" and res[f"{SEED}#0"]["reason"] == "caught 3/40", res
    assert json.loads((gd / "regraded.json").read_text())["regraded"] == [f"{SEED}#1"]
    assert (gd / "regrading.json").exists() and not list(gd.glob("*.tmp"))


def t_partial_results_row_is_moved_aside(root):
    gd = S.STEP7 / SEED / "opus" / "grade_current"
    gd.mkdir(parents=True)
    good = json.dumps({"task_id": f"{SEED}#0", "status": "graded"}) + "\n"
    (gd / "results.jsonl").write_text(good + '{"task_id": "' + SEED + '#1", "sta')
    seen = []
    S.wait_no_containers = lambda label, part, what: None
    S.image_id = lambda: "sha256:test"
    S.preflight = lambda seed: []                # grade_once checks the frozen files before and after each grading

    def run_logged(cmd, logf, kind):
        seen.append((kind, (gd / "results.jsonl").read_text(), cmd))
        return 0
    S.run_logged = run_logged
    assert S.grade_once(SEED, "opus", "current", 6) == 0
    assert seen[0][0] == "grade" and seen[0][1] == good, seen
    assert seen[0][2][seen[0][2].index("--network") + 1] == "none"
    assert (gd / "results.jsonl.partial.txt").read_text().startswith('{"task_id"')
    assert "image sha256:test" in (gd / "grade.log").read_text()
    (gd / "results.jsonl").write_text(good + "not json\n")          # a whole last line that does not parse
    S.grade_once(SEED, "opus", "current", 6)
    assert (gd / "results.jsonl").read_text() == good
    S.grade_once(SEED, "opus", "current", 6)                         # a whole file is left alone
    assert seen[-1][1] == good and len((gd / "results.jsonl.partial.txt").read_text().splitlines()) == 2


def t_regrade_goes_on_at_regrade_jobs_after_a_stop(root):
    rd = S.claude_dir(SEED, "opus")
    rd.mkdir(parents=True)
    (rd / "config.json").write_text(json.dumps(S.claude_config(SEED, "opus")))
    (rd / "answers.jsonl").write_text("".join(json.dumps({"task_id": f"{SEED}#{k}", "status": "answered",
                                                          "code": "x", "prompt_task": "t"}) + "\n" for k in range(3)))
    S.mutants_of = lambda seed, which: {seed: ["t_1"]}
    calls = []

    def grade_once(seed, solver, which, jobs):
        calls.append((which, jobs))
        gd = S.STEP7 / seed / solver / f"grade_{which}"
        n = len(calls)
        with open(gd / "results.jsonl", "a") as f:
            if n == 1:                           # the first grading: suite 1 times out
                for k in range(3):
                    f.write(json.dumps({"task_id": f"{SEED}#{k}", "status": "graded", "reason":
                                        "did not finish within 600 s" if k == 1 else ""}) + "\n")
            elif n == 2:                         # the regrade is killed (second signal)
                return 137
            else:
                f.write(json.dumps({"task_id": f"{SEED}#1", "status": "graded", "reason": ""}) + "\n")
        return 0
    S.grade_once = grade_once
    try:
        S.grade_set(SEED, "opus", "current")
    except S.Stop as e:
        assert "regrade failed (exit 137)" in str(e), e
    else:
        raise AssertionError("a killed regrade did not stop")
    S.grade_set(SEED, "opus", "current")
    assert calls == [("current", S.GRADE_JOBS), ("current", S.REGRADE_JOBS), ("current", S.REGRADE_JOBS)], calls
    gd = S.STEP7 / SEED / "opus" / "grade_current"
    assert json.loads((gd / "regraded.json").read_text())["regraded"] == [f"{SEED}#1"]
    res = {r["task_id"]: r for r in rows(gd / "results.jsonl")}
    assert len(rows(gd / "results.jsonl")) == 3 and res[f"{SEED}#1"]["reason"] == ""
    S.grade_set(SEED, "opus", "current")         # done: no further grading
    assert len(calls) == 3


def grading_inputs(n):
    """A Claude run with n answered suites and a frozen list for both sets, for the real grade_pair and grade_set."""
    rd = S.claude_dir(SEED, "opus")
    rd.mkdir(parents=True)
    (rd / "config.json").write_text(json.dumps(S.claude_config(SEED, "opus")))
    (rd / "answers.jsonl").write_text("".join(json.dumps({"task_id": f"{SEED}#{k}", "status": "answered",
                                                          "code": "x", "prompt_task": "t"}) + "\n" for k in range(n)))
    S.mutants_of = lambda seed, which: {seed: [f"t_{which}"]}


def t_every_grading_checks_the_frozen_files(root):
    """grading-1: the frozen files are checked right before each grading's docker run and again after it; a grading
    whose later check fails stops the part, its rows are moved aside (a rerun grades those suites), and the pair is
    not marked graded."""
    grading_inputs(2)
    edited, calls, waits, hook = [False], [], [0], {}
    S.preflight = lambda seed: ["scripts/testgen.py: changed since FROZEN.md hashed it"] if edited[0] else []
    S.image_id = lambda: "sha256:test"

    def wait_no_containers(label, part, what):   # counts the waits before a grading, not those before a check
        waits[0] += what.startswith("grading")
    S.wait_no_containers = wait_no_containers

    def run_logged(cmd, logf, kind):             # like run_testgen grade: grades only suites with no row
        gd = S.REPO / cmd[cmd.index("grade") + 1]
        jobs = int(cmd[-1])
        calls.append((gd.name.split("_")[1], jobs))
        have = {r["task_id"] for r in rows(gd / "results.jsonl")}
        with open(gd / "results.jsonl", "a") as f:
            for k in range(2):
                t = f"{SEED}#{k}"
                if t not in have:                # a first grading times out on suite 1
                    slow = k == 1 and jobs == S.GRADE_JOBS
                    f.write(json.dumps({"task_id": t, "status": "graded",
                                        "reason": "did not finish within 600 s" if slow else "",
                                        "by": "edited" if edited[0] else "frozen"}) + "\n")
        if len(calls) in hook:
            hook[len(calls)]()
        return 0
    S.run_logged = run_logged
    cur, tie = (S.STEP7 / SEED / "opus" / f"grade_{w}" for w in ("current", "tiered"))

    # 1. the grader is edited while the first grading runs: the check after it fails
    hook[1] = lambda: edited.__setitem__(0, True)
    try:
        S.grade_pair(SEED, "opus")
    except S.Stop as e:
        assert "testgen.py" in str(e), e
    else:
        raise AssertionError("a grading that ran while a frozen file changed did not stop")
    assert calls == [("current", S.GRADE_JOBS)], calls
    assert not S.graded(SEED, "opus") and not (cur / "regraded.json").exists()
    assert not (cur / "results.before_regrade.jsonl").exists()
    assert rows(cur / "results.jsonl") == [], rows(cur / "results.jsonl")       # its rows are not kept
    assert len((cur / "results.jsonl.unfrozen.txt").read_text().splitlines()) == 2

    # 2. after the revert, a rerun grades those suites; the grader is edited during the wait before the regrade:
    # the check right before the regrade's docker run stops it
    edited[0], calls[:] = False, []
    hook.clear()
    S.wait_no_containers = lambda label, part, what: (wait_no_containers(label, part, what),
                                                      edited.__setitem__(0, waits[0] >= 3))
    try:
        S.grade_pair(SEED, "opus")
    except S.Stop as e:
        assert "testgen.py" in str(e), e
    else:
        raise AssertionError("a regrade started while a frozen file was changed")
    assert calls == [("current", S.GRADE_JOBS)], calls
    assert {r["by"] for r in rows(cur / "results.before_regrade.jsonl")} == {"frozen"}
    assert not S.graded(SEED, "opus") and not (tie / "results.jsonl").exists()

    # 3. reverted again: the regrade and the tiered gradings run; every final row was graded by the frozen grader
    edited[0], calls[:] = False, []
    S.wait_no_containers = lambda label, part, what: None
    S.grade_pair(SEED, "opus")
    assert calls == [("current", S.REGRADE_JOBS), ("tiered", S.GRADE_JOBS), ("tiered", S.REGRADE_JOBS)], calls
    assert S.graded(SEED, "opus")
    for gd in (cur, tie):
        assert {r["by"] for r in rows(gd / "results.jsonl")} == {"frozen"}, rows(gd / "results.jsonl")
        assert len(rows(gd / "results.jsonl")) == 2


class Crash(BaseException):
    """A kill in the middle of a write (the third signal's os._exit, kill -9)."""


def t_grading_inputs_survive_a_kill_while_written(root):
    """grading-2: a kill while grade_set writes config.json, answers.jsonl or mutants.json must not leave a file that
    makes every rerun stop ('differs from what this grading would write')."""
    grading_inputs(2)

    def grade_once(seed, solver, which, jobs):
        gd = S.STEP7 / seed / solver / f"grade_{which}"
        with open(gd / "results.jsonl", "a") as f:
            for k in range(2):
                f.write(json.dumps({"task_id": f"{SEED}#{k}", "status": "graded", "reason": ""}) + "\n")
        return 0
    S.grade_once = grade_once
    real_write = Path.write_text
    gdir = S.STEP7 / SEED / "opus"

    def killed_once(name):
        """Path.write_text that dies halfway through the first write of a file (in gdir) whose name starts with
        name."""
        fired = []

        def write_text(self, data, *a, **kw):
            if not fired and str(self).startswith(str(gdir)) and self.name.startswith(name):
                fired.append(self.name)
                with open(self, "w") as f:
                    f.write(data[:len(data) // 2])
                raise Crash()
            return real_write(self, data, *a, **kw)
        return write_text

    try:
        S.grade_set(SEED, "opus", "current")     # done once, whole
        want = {n: (gdir / "grade_current" / n).read_text() for n in ("config.json", "answers.jsonl", "mutants.json")}
        for which, name in (("current", "answers.jsonl"), ("tiered", "mutants.json"), ("tiered", "config.json")):
            Path.write_text = killed_once(name)
            try:                                 # a resume of a done set (current), or a first grading (tiered)
                S.grade_set(SEED, "opus", which)
            except Crash:
                pass
            finally:
                Path.write_text = real_write
            S.grade_set(SEED, "opus", which)    # the rerun goes on
        for n, text in want.items():
            assert (gdir / "grade_current" / n).read_text() == text, n
        assert (gdir / "grade_tiered" / "mutants.json").read_text() == \
            json.dumps({SEED: ["t_tiered"]}, indent=1) + "\n"
        assert (gdir / "grade_tiered" / "regraded.json").exists()
    finally:
        Path.write_text = real_write


def grading_fakes(n):
    """grading_inputs(n) and a fake grader for the real grade_pair, grade_set and grade_once. run_logged grades the
    suites with no row; each row says whether a frozen file was 'edited' or 'frozen' when it was graded. A call
    number in st['edit_at'] edits a frozen file as that grading starts; st['client_rows'][call] rows are written
    before the docker client exits and the rest later by its container, which grades on (one row each time Docker is
    asked about containers); a call number in st['crash'] kills this script (Crash) as the client exits."""
    grading_inputs(n)
    st = {"edited": False, "calls": [], "late": [], "edit_at": set(), "client_rows": {}, "crash": set()}
    S.preflight = lambda seed: ["scripts/testgen.py: changed since FROZEN.md hashed it"] if st["edited"] else []
    S.image_id = lambda: "sha256:test"
    S.CONTAINER_POLL = 0
    S.clients = lambda label: []

    def containers(label):
        if st["late"]:
            p, line = st["late"].pop(0)
            with open(p, "a") as f:
                f.write(line)
            return ["c1"]
        return []
    S.containers = containers

    def run_logged(cmd, logf, kind):
        gd = S.REPO / cmd[cmd.index("grade") + 1]
        st["calls"].append(gd.name.split("_")[1])
        k = len(st["calls"])
        if k in st["edit_at"]:
            st["edited"] = True
        have = {r["task_id"] for r in rows(gd / "results.jsonl")}
        lines = [json.dumps({"task_id": f"{SEED}#{i}", "status": "graded", "reason": "",
                             "by": "edited" if st["edited"] else "frozen"}) + "\n"
                 for i in range(n) if f"{SEED}#{i}" not in have]
        cut = st["client_rows"].get(k, len(lines))
        with open(gd / "results.jsonl", "a") as f:
            f.writelines(lines[:cut])
        st["late"] += [(gd / "results.jsonl", line) for line in lines[cut:]]
        if k in st["crash"]:
            raise Crash()
        return 0
    S.run_logged = run_logged
    return st


def graded_by_frozen_files(st, n):
    """The pair is graded, every final row was graded with the frozen files, and no grading is left open."""
    assert S.graded(SEED, "opus") and not st["late"]
    for w in ("current", "tiered"):
        gd = S.STEP7 / SEED / "opus" / f"grade_{w}"
        rs = rows(gd / "results.jsonl")
        assert sorted(r["task_id"] for r in rs) == [f"{SEED}#{i}" for i in range(n)], (w, rs)
        assert {r["by"] for r in rs} == {"frozen"}, (w, rs)
        assert not (gd / "grading.open.json").exists(), w


def unfrozen_ids(gd):
    p = gd / "results.jsonl.unfrozen.txt"
    return sorted(json.loads(line)["task_id"] for line in p.read_text().splitlines()) if p.exists() else []


def t_orphan_grading_rows_are_checked_on_resume(root):
    """v4-grading-1 (F): this script dies mid-grading (the third signal's os._exit, kill -9, a crash) while its
    container grades on, and a frozen file is edited meanwhile. The next run must not keep that grading's rows: its
    first check (grade_pair's, before the preflight) waits for the container, finds the edit and moves every row past
    the grading's start to results.jsonl.unfrozen.txt; after a revert, a rerun grades those suites with the frozen
    files. With no edit, the orphan's rows are checked, kept (logged) and not graded again."""
    st = grading_fakes(2)
    cur = S.STEP7 / SEED / "opus" / "grade_current"
    st["edit_at"], st["client_rows"], st["crash"] = {1}, {1: 1}, {1}
    try:
        S.grade_pair(SEED, "opus")
    except Crash:
        pass
    else:
        raise AssertionError("no crash")
    assert len(rows(cur / "results.jsonl")) == 1 and st["late"]
    try:                                         # the rerun, the edit still there
        S.grade_pair(SEED, "opus")
    except S.Stop as e:
        assert "testgen.py" in str(e), e
    else:
        raise AssertionError("a rerun with a frozen file changed did not stop")
    assert st["calls"] == ["current"], st["calls"]
    assert rows(cur / "results.jsonl") == [] and not st["late"], rows(cur / "results.jsonl")
    assert unfrozen_ids(cur) == [f"{SEED}#0", f"{SEED}#1"], unfrozen_ids(cur)
    st["edited"] = False                         # reverted: the rerun grades those suites
    S.grade_pair(SEED, "opus")
    assert st["calls"] == ["current", "current", "tiered"], st["calls"]
    graded_by_frozen_files(st, 2)

    # the same death with no edit: the orphan's rows are checked once it ends, kept, and not graded again
    shutil.rmtree(S.STEP7 / SEED)
    st = grading_fakes(2)
    st["client_rows"], st["crash"] = {1: 1}, {1}
    try:
        S.grade_pair(SEED, "opus")
    except Crash:
        pass
    S.grade_pair(SEED, "opus")
    assert st["calls"] == ["current", "current", "tiered"], st["calls"]
    graded_by_frozen_files(st, 2)
    assert unfrozen_ids(cur) == [] and "left open" in (S.STEP7 / "chain.log").read_text()


def t_a_grading_refused_by_a_signal_leaves_no_marker(root):
    """A signal before the docker run starts (start_child refuses): nothing graded, so no grading is left open."""
    gd = S.STEP7 / SEED / "opus" / "grade_current"
    gd.mkdir(parents=True)
    S.wait_no_containers = lambda label, part, what: None
    S.preflight = lambda seed: []
    S.image_id = lambda: "sha256:test"
    S.SIGNALS.append(signal.SIGINT)
    try:
        S.grade_once(SEED, "opus", "current", 6)
    except S.Stop as e:
        assert "signal" in str(e), e
    else:
        raise AssertionError("a grading started after a signal")
    assert not (gd / "grading.open.json").exists()


def t_rows_written_after_the_client_exits_are_checked(root):
    """v4-grading-1 (critic 6): the docker client exits while its container grades on. The check after the grading
    waits for the container, so the rows it writes later are moved aside with the rest when the check fails."""
    st = grading_fakes(2)
    cur = S.STEP7 / SEED / "opus" / "grade_current"
    st["edit_at"], st["client_rows"] = {1}, {1: 1}
    try:
        S.grade_pair(SEED, "opus")
    except S.Stop as e:
        assert "unfrozen" in str(e), e
    else:
        raise AssertionError("a grading that ran while a frozen file changed did not stop")
    assert not st["late"], f"the check after did not wait for the container: {st['late']}"
    assert rows(cur / "results.jsonl") == [], rows(cur / "results.jsonl")
    assert unfrozen_ids(cur) == [f"{SEED}#0", f"{SEED}#1"], unfrozen_ids(cur)
    st["edited"] = False
    S.grade_pair(SEED, "opus")
    graded_by_frozen_files(st, 2)


def t_a_kill_while_rows_move_aside_loses_nothing(root):
    """v4-grading-1 (nit): a kill (the third signal's os._exit, kill -9) at any step of moving a failed grading's rows
    aside leaves a state the next run handles: the rows reach results.jsonl.unfrozen.txt (perhaps twice: a rerun
    appends the copy again) and never become final. A kill before the failed check is recorded: the next run checks
    again (here, the edit still there). A kill after it: the next run moves the rows aside even after a revert, and
    stops."""
    real_wa, real_unlink = S.write_atomic, Path.unlink
    for k in range(4):
        shutil.rmtree(S.STEP7 / SEED, ignore_errors=True)
        st = grading_fakes(2)
        cur = S.STEP7 / SEED / "opus" / "grade_current"
        st["edit_at"] = {1}
        armed, steps, fired = [False], [0], []
        fake_run = S.run_logged
        S.run_logged = lambda *a: (fake_run(*a), armed.__setitem__(0, True))[0]

        def step(p):                             # the k-th write in the grade dir after the grading: killed before it
            if armed[0] and str(p).startswith(str(cur)) and not fired:
                if steps[0] == k:
                    fired.append(Path(p).name)
                    raise Crash()
                steps[0] += 1

        def write_atomic(p, text):
            step(p)
            return real_wa(p, text)

        def unlink(self, *a, **kw):
            step(self)
            return real_unlink(self, *a, **kw)

        def open_(p, mode="r", *a, **kw):
            if "a" in mode:
                step(p)
            return builtins.open(p, mode, *a, **kw)
        S.write_atomic, Path.unlink, S.open = write_atomic, unlink, open_
        try:
            S.grade_pair(SEED, "opus")
        except (Crash, S.Stop):
            pass
        finally:
            S.write_atomic, Path.unlink = real_wa, real_unlink
            del S.open
        assert fired, f"step {k}: no kill"
        st["edited"] = k == 0                    # k 0: the kill came before the failed check was recorded
        try:
            S.grade_pair(SEED, "opus")
        except S.Stop as e:
            assert "unfrozen" in str(e), (k, e)
        else:
            raise AssertionError(f"step {k} ({fired}): the rerun did not stop")
        assert rows(cur / "results.jsonl") == [], (k, fired, rows(cur / "results.jsonl"))
        assert set(unfrozen_ids(cur)) == {f"{SEED}#0", f"{SEED}#1"}, (k, fired, unfrozen_ids(cur))
        st["edited"] = False
        S.grade_pair(SEED, "opus")
        graded_by_frozen_files(st, 2)


def main():
    tests = [(n, f) for n, f in globals().items() if n.startswith("t_") and callable(f)]
    failed = []
    for name, f in tests:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            setup(root)
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    f(root)
                print(f"ok   {name}")
            except Exception:
                failed.append(name)
                print(f"FAIL {name}\n{traceback.format_exc()}--- its output:\n{buf.getvalue()[-3000:]}")
            finally:
                for p in PROCS:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(p.pid, signal.SIGKILL) if p.poll() is None else None
                    with contextlib.suppress(ProcessLookupError):   # not a group leader (t_clients_pattern's): it
                        p.kill() if p.poll() is None else None       # outlived the run and the next run saw it
                PROCS.clear()
    for k, v in REAL.items():
        setattr(S, k, v)
    S.run_testgen.build_prompt = REAL_BUILD
    print(f"{len(tests) - len(failed)} of {len(tests)} passed" + (f"; FAILED: {failed}" if failed else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
