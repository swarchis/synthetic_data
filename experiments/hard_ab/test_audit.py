#!/usr/bin/env python3
"""Checks for audit.py's stop, resume and bookkeeping rules (hard_ab step 2 review fixes). No real Claude call.

    python3 -B experiments/hard_ab/test_audit.py [--audit-py <copy of audit.py>] \
        2>&1 | tee results/hard_ab/gate1/tests/audit/test_audit.log

Each audit.py run is a child process (this file with --child) whose CLAUDE is a fake claude -p: it reads its batch
from the sandbox's meta.json, copies check (d)'s records and witnesses (results/hard_ab/gate1/check_d/audit/records,
read only) into audit.json and witness/, and prints claude-style JSON. control.json picks its mode per batch and call:
ok, slow, nowit, nothing, fail (an API error after some output), outage (the JSON real claude -p printed on
2026-12-04 for calls that never reached the API: num_turns 1, no modelUsage), limit, other (another model), hang,
stubborn (ignores SIGTERM), one_then_hang (writes its first record, then hangs), docker_dies (Docker stops as the call
ends), blip (Docker stops, the sandbox's ./check.sh fails, the call writes not_in_spec as prompts/audit.md allows,
Docker comes back). DOCKER (and docker on PATH, so also in ./check.sh) is a wrapper that adds --label
hard_ab_test=audit to every container, fails while a flag file exists and logs each docker info, so final_check
really runs in rtl-env with no network. Everything is written under /Users/Shared/rtl-env-gen/test_audit_<random>/
(deleted at the end); designs_nov15/gen_r3_opus, experiments/nov15/bugs/gen_r3_opus and check (d)'s screen.json are
read only.

--audit-py runs the same checks on another copy of audit.py, for example the code before the fixes, to show which
checks it fails. That copy is loaded as experiments/hard_ab/audit.py; one shim lets it take an out_dir outside the
repository.
"""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import types
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DESIGN, BUGS = "designs_nov15/gen_r3_opus", "experiments/nov15/bugs/gen_r3_opus"
SCREEN = "results/hard_ab/gate1/check_d/screen.json"
CHECK_D = REPO / "results" / "hard_ab" / "gate1" / "check_d" / "audit"
ORDER = [98, 240, 144, 16, 103, 272, 315, 20, 288, 290, 287]     # check (d)'s hard queue after the screen
LABEL = "hard_ab_test=audit"
REAL_DOCKER = shutil.which("docker") or "/usr/local/bin/docker"
AUDITED = ("ok", "slow", "nowit")                                # fake modes whose records the harness accepts

FAKE_CLAUDE = r'''
"""Fake claude -p for test_audit.py. It never calls Claude."""
import json, os, shutil, signal, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.stdin.read()
sb = Path.cwd()
names = json.loads((sb / "meta.json").read_text())["candidates"]
key = "_".join(str(int(n[1:])) for n in names)
ctl = json.loads((HERE / "control.json").read_text())
seq = ctl["calls"].get(key) or ctl["default"]
counter = HERE / f"count_{key}"
n = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(n + 1))
mode = seq[min(n, len(seq) - 1)]
with open(HERE / "invocations.jsonl", "a") as f:
    f.write(json.dumps({"key": key, "mode": mode, "pid": os.getpid(), "pgid": os.getpgid(0), "call": sb.name,
                        "t": time.time()}) + "\n")


def reply(result, ok=True, turns=7, model="claude-opus-5-5"):
    usage = {model: {"inputTokens": 50, "outputTokens": 1200, "cacheReadInputTokens": 0,
                     "cacheCreationInputTokens": 0}} if model else {}
    print(json.dumps({"type": "result", "subtype": "success" if ok else "error_during_execution",
                      "is_error": not ok, "num_turns": turns, "result": result, "modelUsage": usage,
                      "permission_denials": []}), flush=True)
    sys.exit(0 if ok else 1)


def write_records(witness=True):
    src, recs = Path(ctl["src"]), {}
    for nm in names:
        recs[nm] = json.loads((src / f"{nm}.json").read_text())
        if witness and (src / f"{nm}_witness.py").exists():
            shutil.copy(src / f"{nm}_witness.py", sb / "witness" / f"{nm}.py")
    (sb / "audit.json").write_text(json.dumps(recs, indent=1) + "\n")


if mode == "outage":
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "num_turns": 1,
                      "result": "API Error: Unable to connect to API: SSL certificate hostname mismatch",
                      "modelUsage": {}, "permission_denials": [], "terminal_reason": "api_error",
                      "duration_api_ms": 0, "total_cost_usd": 0}), flush=True)
    sys.exit(1)
if mode == "blip":
    Path(ctl["docker_flag"]).write_text("down\n")
    chk = subprocess.run(["./check.sh", names[0]], capture_output=True, text=True)
    with open(HERE / "checksh.log", "a") as f:
        f.write(json.dumps({"call": sb.name, "rc": chk.returncode, "out": (chk.stdout + chk.stderr)[-300:]}) + "\n")
    (sb / "audit.json").write_text(json.dumps({nm: {
        "verdict": "not_in_spec", "reason": "./check.sh could not run my witness, so I could not show the difference.",
        "spec_quote": [], "input_limits": [], "effect": ""} for nm in names}, indent=1) + "\n")
    Path(ctl["docker_flag"]).unlink()
    reply("DONE")
if mode in ("arm_blip", "runfail_blip"):
    # arm_blip: Docker goes down right after ./check.sh's docker info (so its run cannot create a container);
    # runfail_blip: docker run exits 125 while docker info answers. Both end before the call does.
    trigger = Path(ctl["docker_arm"] if mode == "arm_blip" else ctl["docker_runfail"])
    trigger.write_text("1\n")
    chk = subprocess.run(["./check.sh", names[0]], capture_output=True, text=True)
    with open(HERE / "checksh.log", "a") as f:
        f.write(json.dumps({"call": sb.name, "rc": chk.returncode, "out": (chk.stdout + chk.stderr)[-300:]}) + "\n")
    (sb / "audit.json").write_text(json.dumps({nm: {
        "verdict": "not_in_spec", "reason": "./check.sh could not run my witness, so I could not show the difference.",
        "spec_quote": [], "input_limits": [], "effect": ""} for nm in names}, indent=1) + "\n")
    for f in (trigger, Path(ctl["docker_flag"])):
        if f.exists():
            f.unlink()
    reply("DONE")
if mode == "one_then_hang":
    src, nm = Path(ctl["src"]), names[0]
    shutil.copy(src / f"{nm}_witness.py", sb / "witness" / f"{nm}.py")
    (sb / "audit.json").write_text(json.dumps({nm: json.loads((src / f"{nm}.json").read_text())}, indent=1) + "\n")
    (HERE / f"wrote_{sb.name}").write_text("1\n")
    mode = "hang"
if mode == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
while mode in ("hang", "stubborn"):
    time.sleep(1)
if mode == "slow":
    time.sleep(ctl.get("slow_seconds", 8))
if mode in ("ok", "slow", "other", "docker_dies"):
    write_records()
if mode == "nowit":
    write_records(witness=False)
if mode == "docker_dies":
    Path(ctl["docker_flag"]).write_text("down\n")
if mode == "fail":
    reply("API Error: Connection error.", ok=False, turns=3)
if mode == "limit":
    reply("You've hit your usage limit. Your limit will reset at 3am.", ok=False, turns=1)
reply("DONE", model="claude-fable-5-2" if mode == "other" else "claude-opus-5-5")
'''

DOCKER_WRAP = """#!/bin/sh
# test_audit.py's docker: every container gets --label {label}. While {flag} exists, Docker is "down".
# While {left} exists, each "docker info" uses up one of its count, and fails at 0.
# Each "docker info" is logged in {infolog}; while {slow} exists, it first sleeps 3 s.
if [ "$1" = info ]; then echo info >> "{infolog}"; if [ -e "{slow}" ]; then sleep 3; fi; fi
# While {arm} exists, the next "docker info" answers, removes it and takes Docker down.
if [ "$1" = info ] && [ -e "{arm}" ]; then rm -f "{arm}"; echo down > "{flag}"; exit 0; fi
if [ -e "{flag}" ]; then echo "Cannot connect to the Docker daemon (test_audit.py stub)" >&2; exit 1; fi
if [ "$1" = info ] && [ -e "{left}" ]; then
  n=$(cat "{left}")
  if [ "$n" -le 0 ]; then echo "Cannot connect to the Docker daemon (test_audit.py stub)" >&2; exit 1; fi
  echo $((n - 1)) > "{left}"
fi
# While {runfail} exists, docker run fails as Docker does on its own errors (exit 125); docker info still answers.
if [ "$1" = run ] && [ -e "{runfail}" ]; then
  echo "docker: Error response from daemon: no space left on device (test_audit.py stub)" >&2; exit 125
fi
if [ "$1" = run ]; then shift; exec "{docker}" run --label {label} "$@"; fi
exec "{docker}" "$@"
"""

CHECKSH_DOCKER = """#!/bin/sh
# test_audit.py's docker for the ./check.sh unit checks. {mode} holds "<info> <run>": docker info answers when info is
# "up"; run says what docker run does. Like docker, run refuses a --cidfile that already exists (exit 125).
read info run < "{mode}"
if [ "$1" = info ]; then
  [ "$info" = up ] && exit 0
  echo "Cannot connect to the Docker daemon (test_audit.py stub)" >&2; exit 1
fi
[ "$1" = run ] || exit 0
cid=
while [ $# -gt 0 ]; do
  case "$1" in --cidfile) cid="$2"; shift 2 ;; *) shift ;; esac
done
if [ -n "$cid" ] && [ -e "$cid" ]; then echo "docker: container ID file found (test_audit.py stub)" >&2; exit 125; fi
create() {{ [ -z "$cid" ] || echo 0123456789abcdef > "$cid"; }}
case "$run" in
  ok) create; echo "m0001: record OK"; exit 0 ;;
  pyfail) create; echo "Traceback (test_audit.py stub)" >&2; exit 1 ;;
  noconnect) echo "failed to connect to the docker API (test_audit.py stub)" >&2; exit 1 ;;
  refused125) echo "docker: Error response from daemon: no space left on device (stub)" >&2; exit 125 ;;
  created125) create; echo "docker: Error response from daemon: failed to start (stub)" >&2; exit 125 ;;
  created127) create; exit 127 ;;
  argerr) create; echo "audit_check.py: error: the following arguments are required: ids (stub)" >&2; exit 2 ;;
  exit124) create; exit 124 ;;
  killed128) create; exit 128 ;;
  killed137) create; exit 137 ;;
  killed137down) create; echo "down killed137down" > "{mode}"; exit 137 ;;
  dies) create; echo "down dies" > "{mode}"; echo "error waiting for container: unexpected EOF (stub)" >&2; exit 1 ;;
esac
exit 0
"""

FAILS = []
AUDIT_PY = None                    # --audit-py


def check(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f": {detail}" if detail else ""), flush=True)
    if not ok:
        FAILS.append(name)


def wait_for(cond, timeout, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(step)
    return False


def group_alive(pgid):
    try:
        os.killpg(pgid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Case:
    """One out_dir with its own fake claude, docker wrapper and control file."""

    def __init__(self, root, name, calls=None, default=("ok",), **ctl):
        self.root, self.name, self.dir = root, name, root / name
        self.fake, self.out, self.n = self.dir / "fake", self.dir / "out", 0
        self.fake.mkdir(parents=True)
        (self.fake / "claude").write_text(f"#!{sys.executable} -B\n" + FAKE_CLAUDE)
        (self.fake / "docker").write_text(DOCKER_WRAP.format(
            label=LABEL, flag=self.flag, docker=REAL_DOCKER, left=self.fake / "docker_info_left",
            infolog=self.fake / "docker_info.log", slow=self.fake / "slow_info", arm=self.fake / "docker_arm",
            runfail=self.fake / "docker_runfail"))
        for f in ("claude", "docker"):
            os.chmod(self.fake / f, 0o755)
        self.control(calls, default, **ctl)

    @property
    def flag(self):
        return self.fake / "docker_down"

    def control(self, calls=None, default=("ok",), **ctl):
        (self.fake / "control.json").write_text(json.dumps(
            {"src": str(CHECK_D / "records"), "calls": calls or {}, "default": list(default),
             "docker_flag": str(self.flag), "docker_arm": str(self.fake / "docker_arm"),
             "docker_runfail": str(self.fake / "docker_runfail"), **ctl}))

    def start(self, *args, patch=None, **extra):
        self.n += 1
        cfg = {"audit_py": AUDIT_PY, "args": [DESIGN, BUGS, str(self.out), "--tier", "hard", *map(str, args)],
               "patch": {"CLAUDE": str(self.fake / "claude"), "DOCKER": str(self.fake / "docker"),
                         "SB_ROOT": str(self.root / "sb"), "FAIL_WAIT": 1.5, "LIMIT_WAIT": 2, "KILL_GRACE": 2,
                         "WATCH_EVERY": 3600, **(patch or {})}, **extra}
        cfg_path, log_path = self.dir / f"child_{self.n}.json", self.dir / f"child_{self.n}.log"
        cfg_path.write_text(json.dumps(cfg))
        env = {**os.environ, "PATH": f"{self.fake}:{os.environ.get('PATH', '')}", "PYTHONDONTWRITEBYTECODE": "1"}
        with open(log_path, "w") as log:
            p = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--child", str(cfg_path)],
                                 cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
        p.log_path = log_path
        return p

    def finish(self, p, timeout=600):
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            return None, p.log_path.read_text() + f"\n[test: killed after {timeout} s]"
        return p.returncode, p.log_path.read_text()

    def run(self, *args, timeout=600, **kw):
        return self.finish(self.start(*args, **kw), timeout)

    def state(self):
        return json.loads((self.out / "state.json").read_text())

    def summary(self):
        return json.loads((self.out / "summary.json").read_text())

    def invocations(self):
        p = self.fake / "invocations.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []


def tail(out, n=400):
    return out[-n:].replace("\n", " | ")


def statuses(st, idxs):
    return [st["candidates"][str(i)]["status"] for i in idxs]


def audited_counts(inv):
    """How many accepted audits (calls whose records the harness takes) each candidate got."""
    n = {}
    for v in inv:
        if v["mode"] in AUDITED:
            for i in v["key"].split("_"):
                n[int(i)] = n.get(int(i), 0) + 1
    return n


def check_d_outcomes():
    st = json.loads((CHECK_D / "state.json").read_text())
    return {int(k): (c["outcome"]["verdict"], c["outcome"]["kept"]) for k, c in st["candidates"].items()}


# ---------------------------------------------------------------- the checks
def t_normal(root):
    c = Case(root, "normal")
    rc, out = c.run("--screen", SCREEN)
    st, s, inv = c.state(), c.summary(), c.invocations()
    want = json.loads((CHECK_D / "summary.json").read_text())["kept"]
    check("normal: exit 0", rc == 0, tail(out))
    check("normal: one call per batch", sorted(v["key"] for v in inv)
          == ["103_272_315_20", "288_290_287", "98_240_144_16"], str([v["key"] for v in inv]))
    d = check_d_outcomes()
    check("normal: final_check really ran (verdicts and kept as check (d))",
          all((st["candidates"][str(i)]["outcome"]["verdict"], st["candidates"][str(i)]["outcome"]["kept"]) == d[i]
              for i in ORDER) and all(st["candidates"][str(i)]["outcome"]["witness"]["ok"] for i in want))
    check("normal: summary kept, selection", s.get("kept") == want and s.get("selection_complete") is True
          and s.get("selected") == want, f"kept {s.get('kept')} selected {s.get('selected')}")
    counts = {k: s.get(k) for k in ("queue", "screened_out", "to_audit", "done", "valid_audits", "audited",
                                    "no_valid_audit", "pending", "calls", "calls_failed", "limit_waits")}
    check("normal: summary counts", counts == {"queue": 76, "screened_out": 65, "to_audit": 11, "done": 11,
                                               "valid_audits": 11, "audited": 11, "no_valid_audit": 0, "pending": 0,
                                               "calls": 3, "calls_failed": 0, "limit_waits": 0}, str(counts))
    check("normal: summary verdicts", s.get("verdicts") == {"keep": 9, "equivalent": 2, "not_in_spec": 0, "null": 0})
    mins = sum(x["minutes"] for x in st["calls"])
    check("normal: minutes per valid audit and per call slot", "minutes_per_candidate_audit" not in s
          and s.get("minutes_per_valid_audit") == round(mins / 11, 2)
          and s.get("minutes_per_call_slot") == round(mins / 11, 2),
          f"{s.get('minutes_per_valid_audit')} {s.get('minutes_per_call_slot')} from {mins:.2f} min")
    check("normal: settings record the screen file and its sha256", s["settings"].get("screen") == SCREEN
          and s["settings"].get("screen_sha256") == sha256(REPO / SCREEN))
    check("normal: state", set(statuses(st, ORDER)) == {"done"} and st.get("running") == {}
          and st.get("next_call") == 4 and sorted(x["name"][:4] for x in st["calls"]) == ["001_", "002_", "003_"],
          f"running {st.get('running')} next_call {st.get('next_call')}")
    rc, out = c.run("--screen", SCREEN)
    check("normal: a resume with everything done makes no call", rc == 0 and len(c.invocations()) == 3, tail(out))


def t_quota(root):
    c = Case(root, "quota")
    rc, out = c.run("--screen", SCREEN, "--quota", 3, "--parallel", 1)
    s = c.summary()
    check("quota: stops once the first 3 kept are known", rc == 0 and len(c.invocations()) == 1, tail(out))
    check("quota: selected is the first 3 kept, selection complete", s.get("selection_complete") is True
          and s.get("selected") == [98, 240, 144] and s.get("kept") == [98, 240, 144, 16] and s.get("pending") == 7,
          f"{s.get('selection_complete')} {s.get('selected')} {s.get('kept')} {s.get('pending')}")


def t_drain_model_check(root):
    c = Case(root, "drain", calls={"98_240_144_16": ["slow"], "103_272_315_20": ["other", "ok"]}, slow_seconds=13)
    rc, out = c.run("--screen", SCREEN)
    st = c.state()
    first, second = (98, 240, 144, 16), (103, 272, 315, 20)
    check("drain: stops nonzero on the model check", rc not in (0, None) and "model check failed" in out, tail(out))
    check("drain: the call still running was waited for and applied", statuses(st, first) == ["done"] * 4
          and all(st["candidates"][str(i)]["outcome"]["kept"] for i in first), str(statuses(st, first)))
    check("drain: the wrong-model call counts for nothing", statuses(st, second) == ["pending"] * 4
          and all(st["candidates"][str(i)]["attempts"] == 0 for i in second)
          and not any((c.out / "records" / f"m{i:04d}.json").exists() for i in second))
    check("drain: both calls are recorded", len(st["calls"]) == 2, str([x["name"] for x in st["calls"]]))
    s = c.summary() if (c.out / "summary.json").exists() else {}
    check("drain: summary of the stopped run", s.get("selection_complete") is False and s.get("selected") is None
          and s.get("pending") == 7 and s.get("done") == 4 and bool(s.get("stopped")),
          f"{s.get('selection_complete')} {s.get('selected')} {s.get('pending')} {s.get('done')}")
    rc, out = c.run("--screen", SCREEN)
    st, inv = c.state(), c.invocations()
    check("drain: the resume finishes", rc == 0 and set(statuses(st, ORDER)) == {"done"}, tail(out))
    n = audited_counts(inv)
    check("drain: no candidate is audited twice", all(n.get(i) == 1 for i in ORDER), str(n))
    check("drain: the resume uses new call names", sorted(x["name"][:4] for x in st["calls"])
          == ["001_", "002_", "003_", "004_"], str([x["name"] for x in st["calls"]]))
    s, mins = c.summary(), sum(x["minutes"] for x in st["calls"])
    check("drain: minutes per valid audit (11) and per call slot (4+4+4+3)", mins > 0
          and s.get("minutes_per_valid_audit") == round(mins / 11, 2)
          and s.get("minutes_per_call_slot") == round(mins / 15, 2) and s.get("calls_failed") == 1,
          f"{s.get('minutes_per_valid_audit')} {s.get('minutes_per_call_slot')} from {mins} min")


def t_ctrl_c(root):
    c = Case(root, "ctrlc", default=("slow",), slow_seconds=8)
    p = c.start("--only", "98,240,144,16", "--batch", 2, "--parallel", 2)
    wait_for(lambda: len(c.invocations()) == 2, 60)
    p.send_signal(signal.SIGINT)
    rc, out = c.finish(p, 300)
    st = c.state()
    check("ctrl-c: the run stops nonzero", rc not in (0, None) and "SIGINT" in out, tail(out))
    four = (98, 240, 144, 16)
    check("ctrl-c: both running calls were waited for and applied",
          statuses(st, four) == ["done"] * 4 and len(st["calls"]) == 2, str(statuses(st, four)))
    rc, out = c.run("--only", "98,240,144,16", "--batch", 2, "--parallel", 2)
    check("ctrl-c: the resume audits nothing again", rc == 0 and len(c.invocations()) == 2, tail(out))


def t_force_and_lock(root):
    c = Case(root, "force", default=("hang", "ok"))
    args = ("--only", "98,240,144,16", "--batch", 2, "--parallel", 2)
    p = c.start(*args, patch={"CALL_TIMEOUT": 120})
    wait_for(lambda: len(c.invocations()) == 2, 60)
    wait_for(lambda: len(c.state()["running"]) == 2, 10)
    pg = [v["pgid"] for v in c.invocations()]
    rc2, out2 = c.run(*args, patch={"CALL_TIMEOUT": 120}, timeout=60)
    check("lock: a second audit.py on the same out_dir is refused", rc2 not in (0, None)
          and "another audit.py is running" in out2 and len(c.invocations()) == 2, tail(out2))
    p.send_signal(signal.SIGINT)
    time.sleep(3)
    check("force: after one Ctrl-C the run waits for its calls", p.poll() is None)
    p.send_signal(signal.SIGINT)
    t0 = time.time()
    rc, out = c.finish(p, 60)
    st = c.state()
    check("force: a second Ctrl-C kills the calls and exits", rc not in (0, None) and time.time() - t0 < 30
          and not any(group_alive(g) for g in pg), f"rc {rc} in {time.time() - t0:.0f} s; {tail(out, 200)}")
    check("force: killed calls are recorded, cost no try, nothing left running", st.get("running") == {}
          and len(st["calls"]) == 2 and all(st["candidates"][str(i)]["attempts"] == 0 for i in (98, 240, 144, 16))
          and statuses(st, (98, 240, 144, 16)) == ["pending"] * 4)
    rc, out = c.run(*args, patch={"CALL_TIMEOUT": 120})
    st = c.state()
    check("force: the resume audits them with new call names", rc == 0
          and statuses(st, (98, 240, 144, 16)) == ["done"] * 4
          and sorted(x["name"][:4] for x in st["calls"]) == ["001_", "002_", "003_", "004_"], tail(out))


def t_third_signal(root):
    c = Case(root, "third", calls={"98": ["stubborn", "ok"]})
    p = c.start("--only", "98", "--batch", 1, patch={"KILL_GRACE": 60})
    wait_for(lambda: len(c.invocations()) == 1, 60)
    wait_for(lambda: len(c.state()["running"]) == 1, 10)
    pgid = c.invocations()[0]["pgid"]
    p.send_signal(signal.SIGTERM)
    time.sleep(1)
    p.send_signal(signal.SIGTERM)                 # the call ignores SIGTERM: the run now waits KILL_GRACE for it
    time.sleep(2)
    t0 = time.time()
    p.send_signal(signal.SIGINT)
    rc, out = c.finish(p, 30)
    st = c.state()
    check("signals: SIGTERM stops the run, a third signal exits at once", rc == 1 and time.time() - t0 < 10
          and "SIGTERM" in out and list(st.get("running") or {}) == ["001_98"], f"rc {rc}; {tail(out, 200)}")
    rc, out = c.run("--only", "98", "--batch", 1)
    check("signals: the resume kills what the third signal left and finishes", rc == 0 and not group_alive(pgid)
          and statuses(c.state(), (98,)) == ["done"], tail(out))


def t_kill_resume(root):
    c = Case(root, "kill9", calls={"98_240": ["stubborn", "ok"]})
    args = ("--only", "98,240", "--batch", 2, "--parallel", 1)
    p = c.start(*args, patch={"CALL_TIMEOUT": 120})
    wait_for(lambda: len(c.invocations()) == 1, 60)
    wait_for(lambda: len(c.state()["running"]) == 1, 10)
    pgid = c.invocations()[0]["pgid"]
    p.send_signal(signal.SIGKILL)
    p.wait()
    check("kill: the call outlives a killed audit.py", group_alive(pgid))
    rc, out = c.run(*args, patch={"CALL_TIMEOUT": 120})
    st = c.state()
    check("kill: the resume kills the leftover process group (SIGTERM, then SIGKILL)", not group_alive(pgid)
          and "left running" in out, tail(out))
    check("kill: the resume uses a new call name", [x["name"] for x in st["calls"]] == ["002_98_240"]
          and (c.out / "calls" / "001_98_240.json").exists(), str([x["name"] for x in st["calls"]]))
    check("kill: the resume finishes", rc == 0 and statuses(st, (98, 240)) == ["done"] * 2
          and st.get("running") == {}, tail(out))
    before_boot = subprocess.Popen(["sleep", "300"], start_new_session=True)    # stands for a reused group number
    this_boot = subprocess.Popen(["sleep", "300"], start_new_session=True)
    st["running"] = {"900_98": {"pgid": before_boot.pid, "started": 1.0},
                     "901_98": {"pgid": this_boot.pid, "started": time.time()}}
    (c.out / "state.json").write_text(json.dumps(st, indent=1) + "\n")
    rc, out = c.run(*args, patch={"CALL_TIMEOUT": 120})
    killed, spared = this_boot.poll() is not None, before_boot.poll() is None
    for q in (before_boot, this_boot):          # never left behind, whatever the resume did
        q.kill()
        q.wait()
    check("kill: a group recorded before the last boot is not signalled", rc == 0 and killed and spared
          and c.state().get("running") == {}, f"killed {killed}, spared {spared}; {tail(out, 200)}")


def t_crash_before_final(root):
    c = Case(root, "crash")
    args = ("--only", "98,240", "--batch", 2, "--parallel", 1)
    rc, out = c.run(*args, crash_final=True)
    st = c.state()
    check("received: a crash before the harness check leaves the candidates received", rc == -signal.SIGKILL
          and statuses(st, (98, 240)) == ["received"] * 2 and st["candidates"]["98"].get("call") == "001_98_240"
          and (c.out / "records" / "m0098.json").exists(), f"rc {rc}, {statuses(st, (98, 240))}")
    rc, out = c.run(*args)
    st = c.state()
    check("received: the resume runs the harness check only, no claude call", rc == 0 and len(c.invocations()) == 1
          and statuses(st, (98, 240)) == ["done"] * 2 and all(st["candidates"][k]["outcome"]["kept"]
                                                              for k in ("98", "240")), tail(out))


def t_docker(root):
    c = Case(root, "docker_start")
    c.flag.write_text("down\n")
    rc, out = c.run("--only", "98", "--batch", 1)
    check("docker: preflight at start stops before any call", rc not in (0, None)
          and "Docker preflight failed" in out and not c.invocations(), tail(out))

    c = Case(root, "docker_before_call")
    (c.fake / "docker_info_left").write_text("4\n")  # start, call 98, its end, check 98: up; before call 240: down
    rc, out = c.run("--only", "98,240", "--batch", 1, "--parallel", 1)
    st = c.state()
    check("docker: no call starts while Docker is down", rc not in (0, None) and "before a call" in out
          and len(c.invocations()) == 1 and statuses(st, (98, 240)) == ["done", "pending"]
          and st["candidates"]["240"]["attempts"] == 0, f"rc {rc}, {statuses(st, (98, 240))}; {tail(out, 200)}")

    c = Case(root, "docker_after_call")
    (c.fake / "docker_info_left").write_text("3\n")  # start, the call, its end: up; before the harness check: down
    args = ("--only", "98,240", "--batch", 2, "--parallel", 1)
    rc, out = c.run(*args)
    st = c.state()
    check("docker: Docker down before final_check stops the run without a verdict", rc not in (0, None)
          and statuses(st, (98, 240)) == ["received"] * 2
          and all(st["candidates"][k]["outcome"] is None for k in ("98", "240")), f"rc {rc}, {tail(out)}")
    (c.fake / "docker_info_left").unlink()
    rc, out = c.run(*args)
    st = c.state()
    check("docker: the resume checks them, no claude call", rc == 0 and len(c.invocations()) == 1
          and statuses(st, (98, 240)) == ["done"] * 2
          and all(st["candidates"][k]["outcome"]["kept"] for k in ("98", "240")), tail(out))

    def not_counted(c, rc, out):
        st = c.state()
        return (rc not in (0, None) and "Docker failed during the call" in out
                and statuses(st, (98, 240)) == ["pending"] * 2
                and [st["candidates"][k]["attempts"] for k in ("98", "240")] == [0, 0]
                and all(st["candidates"][k]["outcome"] is None for k in ("98", "240"))
                and not any((c.out / "records" / f).exists() for f in ("m0098.json", "m0240.json"))
                and st["calls"][0].get("docker_problem") and not st["calls"][0]["ok"])

    def audited_once(c, rc, out):
        st, d = c.state(), check_d_outcomes()
        got = {i: (st["candidates"][str(i)]["outcome"] or {}) for i in (98, 240)}
        return (rc == 0 and len(c.invocations()) == 2 and statuses(st, (98, 240)) == ["done"] * 2
                and all((got[i].get("verdict"), got[i].get("kept")) == d[i] for i in (98, 240))
                and [x["name"] for x in st["calls"]] == ["001_98_240", "002_98_240"])

    c = Case(root, "docker_blip", calls={"98_240": ["blip", "ok"]})
    rc, out = c.run(*args)
    chk = (c.fake / "checksh.log").read_text() if (c.fake / "checksh.log").exists() else ""
    check("docker: ./check.sh failing during a call (Docker back when it ends): the not_in_spec records do not "
          "count, no try, the run stops", "Cannot connect to the Docker daemon" in chk and "./check.sh found Docker"
          in out and not_counted(c, rc, out), f"rc {rc}; check.sh: {chk[:150]}; {tail(out, 300)}")
    rc, out = c.run(*args)
    check("docker: the resume audits them, once, as check (d) did", audited_once(c, rc, out), tail(out))

    c = Case(root, "docker_runfail", calls={"98_240": ["runfail_blip", "ok"]})
    rc, out = c.run(*args)
    chk = (c.fake / "checksh.log").read_text() if (c.fake / "checksh.log").exists() else ""
    check("docker: docker run failing with exit 125 while docker info answers (gone when the call ends): the "
          "not_in_spec records do not count, no try, the run stops", '"rc": 125' in chk
          and "docker run exited 125" in out and "docker run exited 125 without" not in out
          and not_counted(c, rc, out), f"rc {rc}; check.sh: {chk[:150]}; "
          f"{tail(out, 300)}")
    rc, out = c.run(*args)
    check("docker: the resume after the docker run failure audits them, once", audited_once(c, rc, out), tail(out))

    c = Case(root, "docker_arm", calls={"98_240": ["arm_blip", "ok"]})
    rc, out = c.run(*args)
    chk = (c.fake / "checksh.log").read_text() if (c.fake / "checksh.log").exists() else ""
    check("docker: Docker down right after ./check.sh's docker info and back before the call ends: the "
          "not_in_spec records do not count, no try, the run stops", "without creating a container" in out
          and not_counted(c, rc, out), f"rc {rc}; check.sh: {chk[:150]}; {tail(out, 300)}")
    rc, out = c.run(*args)
    check("docker: the resume after that blip audits them, once", audited_once(c, rc, out), tail(out))

    c = Case(root, "docker_dies", calls={"98_240": ["docker_dies", "ok"]})
    rc, out = c.run(*args)
    check("docker: Docker down when a call ends: its records do not count, no try, the run stops",
          "Docker check when the call ended" in out and not_counted(c, rc, out), f"rc {rc}; {tail(out, 300)}")
    c.flag.unlink()
    rc, out = c.run(*args)
    check("docker: with Docker back, the resume audits them, once", audited_once(c, rc, out), tail(out))

    c = Case(root, "docker_watch", default=("slow",), slow_seconds=6)
    info = c.fake / "docker_info.log"
    p = c.start(*args, patch={"WATCH_EVERY": 0.3})
    wait_for(lambda: len(c.invocations()) == 1, 60)
    c.flag.write_text("down\n")                     # Docker is down for 2 s in the middle of the call
    time.sleep(2)
    c.flag.unlink()
    rc, out = c.finish(p, 120)
    check("docker: the watchdog sees Docker down during a call: its records do not count, no try, the run stops",
          "a Docker check while the call ran" in out and not_counted(c, rc, out), f"rc {rc}; {tail(out, 300)}")
    n = len(info.read_text().splitlines())
    rc, out = c.run(*args, patch={"WATCH_EVERY": 0.3})
    polls = len(info.read_text().splitlines()) - n
    check("docker: with Docker up, the watchdog (a check every 0.3 s) lets the resume finish",
          audited_once(c, rc, out) and polls >= 6, f"{polls} docker info; {tail(out)}")

    c = Case(root, "docker_late")
    rc, out = c.run(*args, late_mark=True)
    check("docker: a watchdog mark that comes after the copy still voids the call and deletes its records",
          "a watchdog mark after the copy" in out and not_counted(c, rc, out), f"rc {rc}; {tail(out, 300)}")

    c = Case(root, "final_timeout")
    rc, out = c.run(*args, patch={"FINAL_TIMEOUT": 0.5})
    st = c.state()
    check("docker: a final_check timeout leaves them received and stops", rc not in (0, None)
          and statuses(st, (98, 240)) == ["received"] * 2 and "timed out" in out, f"rc {rc}, {tail(out)}")
    rc, out = c.run(*args)
    st = c.state()
    check("docker: the resume after the timeout checks them", rc == 0 and len(c.invocations()) == 1
          and statuses(st, (98, 240)) == ["done"] * 2, tail(out))


def t_checksh(root):
    """The generated ./check.sh alone, with a stub docker: each way a docker run can end leaves exactly the note
    (or no note) its branch should write, and no .check_cid file is left behind."""
    audit = load_audit(AUDIT_PY)
    d = root / "checksh"
    (d / "bin").mkdir(parents=True)
    mode = d / "mode"
    (d / "bin" / "docker").write_text(CHECKSH_DOCKER.format(mode=mode))
    os.chmod(d / "bin" / "docker", 0o755)
    a = types.SimpleNamespace(rules="RULES\n")
    env = {**os.environ, "PATH": f"{d / 'bin'}:/usr/bin:/bin"}
    cases = [   # (what happens, "<info> <run>", a directory squats the cidfile name, exit code, notes)
        ("Docker up, the check runs: no note", "up ok", False, 0, []),
        ("the check itself fails (exit 1), Docker answers: no note", "up pyfail", False, 1, []),
        ("docker info fails before a run that works: the pre-run note", "down ok", False, 0,
         ["Docker did not answer"]),
        ("the daemon cannot be reached (exit 1, no container)", "up noconnect", False, 1,
         ["docker run exited 1 without creating a container"]),
        ("Docker refuses the run (exit 125, no container)", "up refused125", False, 125, ["docker run exited 125"]),
        ("a container was created but could not start (exit 125)", "up created125", False, 125,
         ["docker run exited 125"]),
        ("the container's command cannot be found (exit 127)", "up created127", False, 127,
         ["docker run exited 127"]),
        ("a killed container (exit 137), Docker answers: no note (the harness kills timed-out calls)",
         "up killed137", False, 137, []),
        ("the auditor's bad arguments (audit_check.py exits 2), Docker answers: no note", "up argerr", False, 2, []),
        ("exit 124, just below Docker's own codes, Docker answers: no note", "up exit124", False, 124, []),
        ("exit 128, just above Docker's own codes, Docker answers: no note", "up killed128", False, 128, []),
        ("a killed container (exit 137), Docker gone right after", "up killed137down", False, 137,
         ["Docker did not answer after docker run exited 137"]),
        ("Docker dies during the run (exit 1, container created)", "up dies", False, 1,
         ["Docker did not answer after docker run exited 1"]),
        ("a directory squatting the cidfile name is removed: the run works, no note", "up ok", True, 0, []),
    ]
    for k, (what, m, squat, want_rc, want_notes) in enumerate(cases):
        sb = d / "root" / f"sb{k}"
        try:
            audit.build_sandbox(sb, a, "dut", "module dut(input a); endmodule\n", "spec\n", ["m0001"],
                                {"m0001": "module dut(input a); endmodule\n"})
        except Exception as e:
            check(f"check.sh: {what}", False, f"build_sandbox failed: {type(e).__name__}: {e}")
            continue
        mode.write_text(m + "\n")
        cmd = ["/bin/sh", "-c", ("mkdir .check_cid.$$ && " if squat else "") + "exec ./check.sh m0001"]
        p = subprocess.run(cmd, cwd=sb, env=env, capture_output=True, text=True, timeout=60)
        notes_p = sb / "docker_errors.txt"
        notes = [l[20:] for l in notes_p.read_text().splitlines() if l.strip()] if notes_p.exists() else []
        left = sorted(x.name for x in sb.iterdir() if x.name.startswith(".check_cid"))
        check(f"check.sh: {what}", p.returncode == want_rc and notes == want_notes and not left,
              f"rc {p.returncode}, notes {notes}, left {left}; {(p.stdout + p.stderr)[-160:]!r}")


def t_sandbox_keep(root):
    c = Case(root, "sandbox_keep")
    args = ("--only", "98", "--batch", 1)
    rc1, out1 = c.run(*args)
    roots = [x for x in (root / "sb").iterdir() if "sandbox_keep__out" in x.name and "__before_" not in x.name]
    first = roots[0] / "001_98" if len(roots) == 1 else None
    first_rec = (first / "audit.json").read_text() if first and (first / "audit.json").exists() else None
    shutil.move(str(c.out), str(c.dir / "out_moved"))       # as gate1_rerun.sh keeps an earlier out_dir
    rc2, out2 = c.run(*args)
    kept = [x for x in (root / "sb").iterdir() if "sandbox_keep__out" in x.name and "__before_" in x.name]
    old = kept[0] / "001_98" / "audit.json" if len(kept) == 1 else None
    check("sandboxes: a new out_dir at a path used before keeps the earlier run's sandboxes, renamed",
          rc1 == 0 and rc2 == 0 and first_rec is not None and "an earlier run's sandboxes were kept as" in out2
          and old is not None and old.exists() and old.read_text() == first_rec
          and (roots[0] / "001_98" / "audit.json").exists(),
          f"rc {rc1} {rc2}, kept {[x.name for x in kept]}; {tail(out2, 300)}")


def t_sandbox_unique(root):
    """Two out_dirs whose paths are the same with "/" as "__" (<root>/uq/out and <root>/uq__out): a fresh run on the
    second keeps its own sandbox folder and leaves the first run's alone (the out_dir lock guards only one)."""
    a, b = Case(root, "uq"), Case(root, "uq_b")
    b.out = root / "uq__out"
    args = ("--only", "98", "--batch", 1)
    rc1, out1 = a.run(*args)
    rc2, out2 = b.run(*args)
    roots = sorted(x for x in (root / "sb").iterdir() if "__uq__out" in x.name)
    recs = [x / "001_98" / "audit.json" for x in roots]
    check("sandboxes: two out_dirs with the same name once '/' is '__' get their own folders; neither is renamed",
          rc1 == 0 and rc2 == 0 and len(roots) == 2 and all(r.exists() for r in recs)
          and not any("__before_" in x.name for x in roots) and "sandboxes were kept as" not in out2,
          f"rc {rc1} {rc2}, folders {[x.name[-40:] for x in roots]}; {tail(out2, 200)}")


def t_container_labels(root):
    """kill_containers with one sandbox's label kills that sandbox's check containers only, not those of a sandbox of
    another run with the same call name."""
    audit = load_audit(AUDIT_PY)
    sbs = [root / "labels" / f"{root.name}_{r}__0123abcd" / "001_98_240" for r in ("run_a", "run_b")]
    ids = []
    for sb in sbs:
        p = subprocess.run([REAL_DOCKER, "run", "-d", "--rm", "--network", "none", "--label", LABEL, "--label",
                            f"hard_ab_audit={audit.container_label(sb)}", "rtl-env", "sleep", "120"],
                           capture_output=True, text=True, timeout=120)
        ids.append(p.stdout.strip())
    audit.DOCKER = REAL_DOCKER
    audit.kill_containers(audit.container_label(sbs[0]))
    alive = lambda i: i in subprocess.run([REAL_DOCKER, "ps", "-q", "--no-trunc"], capture_output=True,  # noqa: E731
                                          text=True).stdout.split()
    wait_for(lambda: not alive(ids[0]), 30)
    check("containers: the label names the run's sandbox folder and the call; a kill by one run's label spares the "
          "other run's container with the same call name", all(ids) and not alive(ids[0]) and alive(ids[1])
          and audit.container_label(sbs[0]) == f"{root.name}_run_a__0123abcd.001_98_240",
          f"ids {[i[:12] for i in ids]}, alive {[alive(i) for i in ids]}")
    subprocess.run([REAL_DOCKER, "kill", *[i for i in ids if i]], capture_output=True, timeout=120)


def t_label_wiring(root):
    """The label ./check.sh puts on its check containers is the one kill_calls and a timed-out run_claude look for.
    Two out_dirs, one sandbox each with the same call name, in sandbox roots from sandbox_root: each sandbox's
    ./check.sh runs with a docker stub that logs its arguments, then kill_calls (as on resume) and a run_claude whose
    fake claude hangs past CALL_TIMEOUT run with DOCKER as the same stub. Every label they use must be
    container_label(sb), and the two runs' labels must differ."""
    audit = load_audit(AUDIT_PY)
    d = root / "wiring"
    (d / "bin").mkdir(parents=True)
    argslog = d / "docker_args.txt"
    (d / "bin" / "docker").write_text(f'#!/bin/sh\necho "$@" >> "{argslog}"\nexit 0\n')
    (d / "bin" / "claude").write_text("#!/bin/sh\nexec sleep 60\n")
    for f in ("docker", "claude"):
        os.chmod(d / "bin" / f, 0o755)
    saved = {k: getattr(audit, k) for k in ("SB_ROOT", "DOCKER", "CLAUDE", "CALL_TIMEOUT")}
    audit.SB_ROOT, audit.DOCKER, audit.CLAUDE, audit.CALL_TIMEOUT = d / "sb", str(d / "bin" / "docker"), \
        str(d / "bin" / "claude"), 2
    env = {**os.environ, "PATH": f"{d / 'bin'}:/usr/bin:/bin"}
    a = types.SimpleNamespace(rules="RULES\n")
    seen = {}
    try:
        for r in ("run_a", "run_b"):
            out = d / r / "out"
            out.mkdir(parents=True)
            sb_root = audit.sandbox_root(out)
            sb = sb_root / "001_98"
            audit.build_sandbox(sb, a, "dut", "module dut(input a); endmodule\n", "spec\n", ["m0001"],
                                {"m0001": "module dut(input a); endmodule\n"})
            argslog.write_text("")
            subprocess.run(["./check.sh", "m0001"], cwd=sb, env=env, capture_output=True, timeout=60)
            run_lines = [l for l in argslog.read_text().splitlines() if l.startswith("run ")]
            checksh = [w.split("=", 1)[1] for l in run_lines for w in l.split() if w.startswith("hard_ab_audit=")]
            argslog.write_text("")
            g = subprocess.Popen(["sleep", "30"], start_new_session=True)
            audit.kill_calls({"001_98": {"pgid": g.pid, "started": time.time()}}, sb_root)
            g.wait(timeout=30)
            killed = [l.split("label=hard_ab_audit=", 1)[1].split()[0] for l in argslog.read_text().splitlines()
                      if "label=hard_ab_audit=" in l]
            argslog.write_text("")
            calls = d / r / "calls"
            calls.mkdir()
            ra = types.SimpleNamespace(calls_dir=calls, forced=False, state={"running": {}}, out=out)
            rec = audit.run_claude(ra, sb, "task\n", "001_98")
            timed = [l.split("label=hard_ab_audit=", 1)[1].split()[0] for l in argslog.read_text().splitlines()
                     if "label=hard_ab_audit=" in l]
            seen[r] = (audit.container_label(sb), checksh, killed, timed, rec.get("timed_out"))
    finally:
        for k, v in saved.items():
            setattr(audit, k, v)
    for r, (want, checksh, killed, timed, to) in seen.items():
        check(f"label wiring ({r}): ./check.sh's container label, kill_calls' and a timed-out call's kill filter are "
              f"all container_label(sb)", checksh == [want] and killed == [want] and timed == [want] and to is True,
              f"want {want}; check.sh {checksh}, kill_calls {killed}, timeout {timed}, timed_out {to}")
    labels = [v[0] for v in seen.values()]
    check("label wiring: two runs' sandboxes with the same call name get different labels",
          len(labels) == 2 and labels[0] != labels[1], f"{labels}")


def t_rules_text(root):
    """The auditor's RULES.md text states hard_ab's three own rules as witness.rules_text words them: no wraps in the
    functools line, the name wraps banned anywhere, names spelled with compatibility characters, and a coding
    declaration for any encoding but UTF-8."""
    audit = load_audit(AUDIT_PY)
    try:
        top = json.loads((REPO / DESIGN / "meta.json").read_text())["top"]
        text = audit.rules_text(REPO / DESIGN, (REPO / DESIGN / f"{top}.v").read_text(), top)
    except Exception as e:
        check("rules text: built", False, f"{type(e).__name__}: {e}")
        return
    fl = [l for l in text.splitlines() if "total_ordering" in l]
    check("rules text: the functools line lists no wraps; the wraps, compatibility-character and coding-declaration "
          "rules are stated", len(fl) == 1 and "wraps" not in fl[0] and "the name wraps anywhere" in text
          and "compatibility characters" in text and "declaration for any encoding but UTF-8" in text, f"{fl}")


def t_failures(root):
    c = Case(root, "backoff", calls={"98_240": ["outage", "fail", "fail", "fail"]})
    args = ("--only", "98,240", "--batch", 2, "--parallel", 1)
    rc, out = c.run(*args)
    st, inv = c.state(), c.invocations()
    gaps = [round(b["t"] - a["t"], 2) for a, b in zip(inv, inv[1:])]
    check("failures: 3 failed calls in a row stop the run", rc not in (0, None) and len(inv) == 3
          and "3 failed calls in a row" in out, f"rc {rc}, {len(inv)} calls; {tail(out, 200)}")
    check("failures: the next call waits 1x, then 2x FAIL_WAIT", len(gaps) == 2 and gaps[0] >= 1.4
          and gaps[1] >= 2.9, str(gaps))
    check("failures: an outage call (num_turns 1, no model output) is not a try; a failed call with output is",
          [st["candidates"][k]["attempts"] for k in ("98", "240")] == [2, 2]
          and statuses(st, (98, 240)) == ["pending"] * 2 and st["calls"][0]["num_turns"] == 1,
          f"{[st['candidates'][k]['attempts'] for k in ('98', '240')]} {statuses(st, (98, 240))}")
    rc, out = c.run(*args)
    st, s = c.state(), c.summary()
    check("failures: the third try ends with no valid audit", rc == 0 and statuses(st, (98, 240)) == ["done"] * 2
          and st["candidates"]["98"]["outcome"]["problems"] == ["no valid audit after 3 tries"], tail(out))
    check("failures: summary counts them as no valid audit", s.get("no_valid_audit") == 2
          and s.get("valid_audits") == 0 and s.get("audited") == 0 and s.get("minutes_per_valid_audit") is None
          and s.get("selection_complete") is True and s.get("selected") == [],
          f"{s.get('no_valid_audit')} {s.get('valid_audits')} {s.get('minutes_per_valid_audit')}")

    c = Case(root, "limit", calls={"144_16": ["limit", "ok"]})
    rc, out = c.run("--only", "144,16", "--batch", 2, "--parallel", 1)
    st, s, inv = c.state(), c.summary(), c.invocations()
    check("failures: a usage limit waits and is not a try", rc == 0 and len(inv) == 2
          and inv[1]["t"] - inv[0]["t"] >= 1.9 and [st["candidates"][k]["attempts"] for k in ("144", "16")] == [1, 1]
          and s.get("limit_waits") == 1 and statuses(st, (144, 16)) == ["done"] * 2, tail(out))

    c = Case(root, "nothing", calls={"98": ["nothing", "ok"]})
    rc, out = c.run("--only", "98", "--batch", 1)
    st, s = c.state(), c.summary()
    check("failures: a call that ends well but writes no record is a try", rc == 0 and len(c.invocations()) == 2
          and st["candidates"]["98"]["attempts"] == 2 and statuses(st, (98,)) == ["done"]
          and st["candidates"]["98"]["outcome"]["kept"] and s.get("calls_failed") == 0, tail(out))

    c = Case(root, "timeout", calls={"98": ["hang", "ok"]})
    rc, out = c.run("--only", "98", "--batch", 1, patch={"CALL_TIMEOUT": 3})
    st, inv = c.state(), c.invocations()
    check("failures: a timed-out call is a try, and is killed", rc == 0 and st["calls"][0]["timed_out"]
          and st["candidates"]["98"]["attempts"] == 2 and statuses(st, (98,)) == ["done"]
          and not group_alive(inv[0]["pgid"]), tail(out))

    c = Case(root, "crashcall")
    rc, out = c.run("--only", "98", "--batch", 1, crash_call=True)
    st = c.state()
    check("failures: a crashed call is recorded as failed and stops the run", rc not in (0, None)
          and "crashed" in out and len(st["calls"]) == 1 and st["calls"][0].get("crashed")
          and st["candidates"]["98"]["attempts"] == 0 and statuses(st, (98,)) == ["pending"], tail(out))


def t_outage(root):
    c = Case(root, "outage1", calls={"98_240": ["outage", "outage", "outage", "ok"]})
    args = ("--only", "98,240", "--batch", 2, "--parallel", 1)
    rc, out = c.run(*args)
    st, inv = c.state(), c.invocations()
    tries = [st["candidates"][k]["attempts"] for k in ("98", "240")]
    check("outage: 3 calls that never reached the API (as claude -p reports them) stop the run and cost no try",
          rc not in (0, None) and len(inv) == 3 and "3 failed calls in a row" in out and tries == [0, 0]
          and statuses(st, (98, 240)) == ["pending"] * 2
          and all(x["num_turns"] == 1 and x["models"] == [] for x in st["calls"]),
          f"rc {rc}, {len(inv)} calls, tries {tries}, {statuses(st, (98, 240))}; {tail(out, 200)}")
    rc, out = c.run(*args)
    st = c.state()
    check("outage: after it, the resume audits them once", rc == 0 and len(c.invocations()) == 4
          and statuses(st, (98, 240)) == ["done"] * 2
          and all(st["candidates"][k]["outcome"]["kept"] for k in ("98", "240"))
          and [st["candidates"][k]["attempts"] for k in ("98", "240")] == [1, 1], tail(out))

    c = Case(root, "outage2", default=("outage",))
    four = (98, 240, 144, 16)
    args = ("--only", "98,240,144,16", "--batch", 2, "--parallel", 2)
    rc1, out1 = c.run(*args)
    rc2, out2 = c.run(*args)
    st = c.state()
    tries = [st["candidates"][str(i)]["attempts"] for i in four]
    check("outage: at --parallel 2, a run and a resume during the outage stop and cost no try",
          rc1 not in (0, None) and rc2 not in (0, None) and tries == [0] * 4
          and statuses(st, four) == ["pending"] * 4, f"rc {rc1} {rc2}, tries {tries}; {tail(out2, 200)}")
    c.control(default=("ok",))
    rc, out = c.run(*args)
    st = c.state()
    check("outage: once it is over, all four are audited and kept", rc == 0 and statuses(st, four) == ["done"] * 4
          and all(st["candidates"][str(i)]["outcome"]["kept"] for i in four), tail(out))


def t_force_try(root):
    c = Case(root, "force_try", calls={"98_240": ["fail", "fail", "one_then_hang", "ok"]})
    args = ("--only", "98,240", "--batch", 2, "--parallel", 1)
    p = c.start(*args, patch={"CALL_TIMEOUT": 300})
    wrote = wait_for(lambda: any(c.fake.glob("wrote_*")), 90)
    wait_for(lambda: len(c.state()["running"]) == 1, 10)
    p.send_signal(signal.SIGINT)
    time.sleep(2)
    p.send_signal(signal.SIGINT)
    rc, out = c.finish(p, 60)
    st = c.state()
    tries = [st["candidates"][k]["attempts"] for k in ("98", "240")]
    check("force: a killed call's record is received; its candidate without a record costs no try", wrote
          and rc not in (0, None) and statuses(st, (98, 240)) == ["received", "pending"] and tries == [3, 2]
          and st["calls"][-1].get("killed") and st["calls"][-1]["records_written"] == ["m0098"],
          f"rc {rc}, {statuses(st, (98, 240))}, tries {tries}; {tail(out, 300)}")
    rc, out = c.run(*args, patch={"CALL_TIMEOUT": 300})
    st = c.state()
    check("force: the resume checks the received one and audits the other once more", rc == 0
          and len(c.invocations()) == 4 and c.invocations()[-1]["key"] == "240"
          and statuses(st, (98, 240)) == ["done"] * 2
          and all(st["candidates"][k]["outcome"]["kept"] for k in ("98", "240"))
          and st["candidates"]["240"]["attempts"] == 3, tail(out))


def t_signal_in_preflight(root):
    c = Case(root, "sigpre")
    (c.fake / "slow_info").write_text("1\n")        # each docker info takes 3 s
    info = c.fake / "docker_info.log"
    p = c.start("--only", "98", "--batch", 1, "--parallel", 1)
    wait_for(lambda: len(info.read_text().splitlines()) >= 2, 60, step=0.05)   # the start check, then the call's
    time.sleep(0.5)
    p.send_signal(signal.SIGTERM)
    rc, out = c.finish(p, 60)
    st = c.state()
    check("signals: a SIGTERM during the Docker check before a call: no call starts", rc not in (0, None)
          and "SIGTERM" in out and not c.invocations() and statuses(st, (98,)) == ["pending"]
          and st["candidates"]["98"]["attempts"] == 0, f"rc {rc}, {len(c.invocations())} calls; {tail(out, 200)}")


def t_stale_witness(root):
    c = Case(root, "stale", calls={"98": ["nowit"]})
    (c.out / "records").mkdir(parents=True)
    for f in ("m0098.json", "m0098_witness.py"):            # what an earlier, uncounted call left
        shutil.copy(CHECK_D / "records" / f, c.out / "records" / f)
    rc, out = c.run("--only", "98", "--batch", 1)
    o = c.state()["candidates"]["98"]["outcome"] or {}
    check("stale: an earlier call's witness is deleted, never paired with the new record", rc == 0
          and not (c.out / "records" / "m0098_witness.py").exists() and o.get("kept") is False
          and o.get("problems") == ["witness file missing"], f"{o.get('kept')} {o.get('problems')}")


def t_settings_and_screen(root):
    c = Case(root, "settings")
    scr = c.dir / "screen.json"
    data = json.loads((REPO / SCREEN).read_text())
    assert all(r["idx"] != 287 for r in data["results"])
    data["results"].append({"idx": 287, "verdict": "equivalent", "why": "test: a kill_runs 1 candidate", "rounds": [],
                            "seconds": 0})
    scr.write_text(json.dumps(data, indent=1) + "\n")
    rc, out = c.run("--screen", scr, "--max-calls", 1, "--batch", 1)
    st, s = c.state(), c.summary()
    check("screen: equivalent is ignored for a kill_runs 1 candidate", rc == 0 and s.get("to_audit") == 11
          and s.get("screened_out") == 65 and "287" in st["candidates"] and "m0287" in out and "warning" in out,
          f"to_audit {s.get('to_audit')}; {tail(out, 200)}")
    check("screen: an unfinished selection has selected null", s.get("selection_complete") is False
          and s.get("selected") is None and s.get("pending") == 10 and s.get("done") == 1)
    before = (c.out / "state.json").read_bytes()
    rc, out = c.run("--screen", scr, "--max-calls", 1, "--batch", 2)
    check("settings: a resume with another batch size is refused", rc not in (0, None) and "batch: stored 1, now 2"
          in out and (c.out / "state.json").read_bytes() == before and len(c.invocations()) == 1, tail(out))
    scr.write_text(scr.read_text() + "\n")
    rc, out = c.run("--screen", scr, "--max-calls", 1, "--batch", 1)
    check("settings: a resume with a changed screen file is refused", rc not in (0, None)
          and "screen_sha256" in out and (c.out / "state.json").read_bytes() == before, tail(out))
    scr.write_text(json.dumps(data, indent=1) + "\n")
    rc, out = c.run("--screen", scr, "--max-calls", 1, "--batch", 1, "--parallel", 1)
    check("settings: --parallel may change", rc == 0 and len(c.invocations()) == 2
          and statuses(c.state(), (98, 240)) == ["done"] * 2, tail(out))


# ---------------------------------------------------------------- child and main
def load_audit(path):
    sys.path.insert(0, str(HERE))
    if not path:
        import audit
        return audit
    src = Path(path).read_text().replace("a.out.relative_to(REPO).as_posix()", "a.out.as_posix().lstrip('/')")
    mod = types.ModuleType("audit")
    mod.__file__ = str(HERE / "audit.py")
    sys.modules["audit"] = mod
    exec(compile(src, str(path), "exec"), mod.__dict__)
    return mod


def child(cfg_path):
    cfg = json.loads(Path(cfg_path).read_text())
    audit = load_audit(cfg["audit_py"])
    fake = cfg["patch"]["CLAUDE"]
    audit.runner.CLAUDE = fake                   # the code before the fixes calls runner.CLAUDE
    for k, v in cfg["patch"].items():
        setattr(audit, k, Path(v) if k == "SB_ROOT" else v)
    if audit.claude_cmd(Path("/nonexistent"))[2] != fake:
        sys.exit("test_audit.py: claude_cmd does not run the fake claude; refusing to start")
    if cfg.get("crash_final"):                  # a crash right before the harness check
        audit.final_check = lambda *x, **k: os.kill(os.getpid(), signal.SIGKILL)
    if cfg.get("crash_call"):
        def boom(*x, **k):
            raise RuntimeError("test: the sandbox could not be built")
        audit.build_sandbox = boom
    if cfg.get("late_mark"):                     # the watchdog's mark lands after the records were copied
        batch = audit.audit_batch

        def marked(a, idxs, call_no):
            rec = batch(a, idxs, call_no)
            with audit.LOCK:
                a.watch[rec["name"]] = "test: a watchdog mark after the copy"
            return rec
        audit.audit_batch = marked
    sys.argv = ["audit.py", *cfg["args"]]
    audit.main()


def cleanup(root):
    ps = subprocess.run(["ps", "-A", "-o", "pid=,command="], capture_output=True, text=True).stdout
    for line in ps.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if str(root) in cmd and pid.isdigit() and int(pid) != os.getpid():
            try:
                os.kill(int(pid), signal.SIGKILL)
                print(f"cleanup: killed leftover {pid}: {cmd[:120]}")
            except OSError:
                pass
    ids = subprocess.run([REAL_DOCKER, "ps", "-q", "--filter", f"label={LABEL}"], capture_output=True,
                         text=True).stdout.split()
    if ids:
        subprocess.run([REAL_DOCKER, "kill", *ids], capture_output=True)
    subprocess.run(["chflags", "-R", "nouchg", str(root)], capture_output=True)
    shutil.rmtree(root, ignore_errors=True)


def main():
    global AUDIT_PY
    if "--audit-py" in sys.argv:
        AUDIT_PY = str(Path(sys.argv[sys.argv.index("--audit-py") + 1]).resolve())
    root = Path(f"/Users/Shared/rtl-env-gen/test_audit_{uuid.uuid4().hex[:8]}")
    root.mkdir(parents=True)
    under_test = Path(AUDIT_PY or HERE / "audit.py")
    print(f"audit.py under test: {under_test} (sha256 {sha256(under_test)}); test_audit.py sha256 "
          f"{sha256(Path(__file__).resolve())}; scratch {root}", flush=True)
    t0 = time.time()
    try:
        for t in (t_normal, t_quota, t_drain_model_check, t_ctrl_c, t_force_and_lock, t_force_try, t_third_signal,
                  t_signal_in_preflight, t_kill_resume, t_crash_before_final, t_docker, t_checksh,
                  t_sandbox_keep, t_sandbox_unique, t_container_labels, t_label_wiring, t_rules_text, t_failures,
                  t_outage, t_stale_witness,
                  t_settings_and_screen):
            try:
                t(root)
            except Exception as e:
                check(f"{t.__name__} ran to the end", False, f"{type(e).__name__}: {e}")
        running = lambda: subprocess.run([REAL_DOCKER, "ps", "-q", "--filter", f"label={LABEL}"],  # noqa: E731
                                         capture_output=True, text=True).stdout.split()
        wait_for(lambda: not running(), 60, step=2)
        check("no test container left running", not running(), str(running()))
    finally:
        cleanup(root)
    print(f"\n{time.time() - t0:.0f} s")
    print("ALL OK" if not FAILS else f"FAILED: {FAILS}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        child(sys.argv[2])
    else:
        main()
