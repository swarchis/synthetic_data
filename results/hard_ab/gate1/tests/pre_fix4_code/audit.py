#!/usr/bin/env python3
"""hard_ab bug audit (PREREG.md, Bug sets, items 8 and 9): Claude Opus 5.5 audits candidates through claude -p.

    python3 experiments/hard_ab/audit.py <design_dir> <bugs_dir> <out_dir> --tier hard [--screen <screen.json>]
            [--quota 14] [--batch 4] [--parallel 2] [--max-calls N] [--only 16,98]

Order: <bugs_dir>/queue.json's list for the tier. A kill_runs 0 candidate the screen proved equivalent is skipped in
place; an equivalent verdict on any other candidate is ignored with a warning and the candidate is audited (PREREG
item 7). For the hard tier every kill_runs 0 candidate must have a screen verdict. Calls take the next unaudited
candidates in queue order, BATCH at a time, until the first QUOTA candidates of the queue that are kept are known
(later candidates may be audited by calls already running; they are recorded and not selected).

Each call: a sandbox outside the repository (/Users/Shared/rtl-env-gen/audit/...; claude -p cannot write under the
home folder) holding spec.md, golden, the candidates' diffs and full sources, RULES.md (the suite rules and skeleton)
and check.sh; everything but audit.json and witness/ is locked (chflags uchg). claude -p runs with the runner's
confinement, Bash limited to ./check.sh, reads under the home folder (the repository and its suites) denied.

After a call, a candidate with a well-formed record has had its one valid audit: its record and witness go to
out_dir/records (before each call, files an earlier call left there for its candidates are deleted) and it is saved
as "received". Then the harness checks it again with golden, spec.md and the mutant from the repository
(audit_check.py final, rtl-env, no network), and it is "done": kept or dropped with the reason. If the check cannot
run or its output cannot be read, the run stops and the candidate stays received.

Docker is checked at start, before each call, every WATCH_EVERY seconds while calls run, when each call ends and
before each harness check (docker info, the image, a trivial docker run), and ./check.sh notes in the sandbox each
time Docker does not answer it or a docker run fails because of Docker (exit 125 to 127, no container created, or
Docker not answering right after the failed run). A call during which Docker failed counts for nothing, as the
auditor may not have been able to run ./check.sh: none of its records is used, it costs no try, and the run stops. A
candidate without a well-formed record (failed, timed-out or unparseable call) is audited again, at most 2 more
times. Not counted as tries: a plan usage limit (the next call waits 30 minutes), an authentication failure, a call
that fails the model check (another model did the work; its records are not used and the run stops), a call the
harness could not run, a failed call with no model output and no records (it never reached the model, as in a
connection outage), and the candidates left without a record by a call that a second Ctrl-C or SIGTERM killed; a
timed-out call is counted. After a failed call that is not a usage limit, the next call waits 120 s times the number
of failed calls in a row, and 3 failed calls in a row stop the run.

Stopping (model check or authentication failure, too many usage-limit waits, 3 failed calls in a row, Docker not
answering, a harness error, Ctrl-C or SIGTERM): no new call starts, running calls are waited for and saved like any
other, then the run exits nonzero with the reason. A second Ctrl-C or SIGTERM kills the running calls and their
containers first; a third exits at once. Resumable: out_dir/state.json holds each candidate's status (pending,
received or done) and the process group of each running call. A resume kills what a killed run left running, never
reuses a call name, gives received candidates the harness check only, never audits a done candidate again, and
refuses to start if the stored settings differ (only --parallel may change). A new out_dir at a path an earlier run
used keeps that run's sandboxes under another name. One run at a time per out_dir (out_dir/.lock).
"""

import argparse
import difflib
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, FIRST_COMPLETED, wait
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "experiments" / "gen_designs"))
import audit_check                                         # noqa: E402
import witness                                             # noqa: E402  rules_text
import runner                                              # noqa: E402  LIMIT_RE, LIMIT_KINDS, AUTH_RE, CLAUDE
import run_testgen                                         # noqa: E402  RULES, TIMEOUT, TIMING_TS3
from testgen import skeleton                               # noqa: E402

MODEL, EFFORT = "claude-opus-5-5", "high"
BATCH, PARALLEL = 4, 2
CALL_TIMEOUT = 75 * 60
MAX_TRIES = 3                      # one audit, plus at most 2 retries of a failed or unparseable call
LIMIT_WAIT, MAX_LIMIT_WAITS = 30 * 60, 8
FAIL_WAIT, MAX_FAILED_CALLS = 120, 3   # after a failed call: wait FAIL_WAIT s per failed call in a row; stop at 3
FINAL_TIMEOUT = 1800               # the harness check of one candidate
KILL_GRACE = 5                     # seconds from SIGTERM to SIGKILL when a call's process group is killed
WATCH_EVERY = 30                   # seconds between Docker checks while calls run
DOCKER_NOTES = "docker_errors.txt"   # in a sandbox: ./check.sh adds a line each time Docker does not answer it
SB_ROOT = Path("/Users/Shared/rtl-env-gen/audit")
PROMPT = HERE / "prompts" / "audit.md"
HOME = str(Path.home())
CLAUDE, DOCKER = runner.CLAUDE, "docker"   # the tests replace both with fakes
LOCK = threading.RLock()           # the state dict and state.json: worker threads record running calls in it
SIGNALS = []                       # SIGINT and SIGTERM received while calls run


def log(out, msg):
    line = f"[{datetime.now().isoformat(sep=' ', timespec='seconds')}] {msg}"
    print(line, flush=True)
    with (out / "audit.log").open("a") as f:
        f.write(line + "\n")


def save(out, state):
    with LOCK:
        tmp = out / "state.json.tmp"
        tmp.write_text(json.dumps(state, indent=1) + "\n")
        tmp.replace(out / "state.json")


def rel(p):
    """p relative to the repository when it is inside it, else the absolute path."""
    p = Path(p).resolve()
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return str(p)


def sandbox_root(out):
    """The folder of an out_dir's sandboxes: the out_dir's path with "/" as "__" (readable), then 8 hex digits of the
    sha256 of its full path, so two out_dirs never share one (results/x/y and results/x__y would both be
    results__x__y): the out_dir lock then also guards the folder, which a fresh run renames."""
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", rel(out).strip("/").replace("/", "__"))
    return SB_ROOT / f"{name}__{hashlib.sha256(str(Path(out).resolve()).encode()).hexdigest()[:8]}"


def container_label(sb):
    """The hard_ab_audit label of a sandbox's check containers: its sandbox folder and call name. Call names repeat
    across runs (001_...), so a label of the call name alone let one run kill another run's containers."""
    return f"{sb.parent.name}.{sb.name}"


def rules_text(design_dir, golden, top):
    """The suite rules (run_testgen.RULES with ts3's timing paragraph, as witness.rules_text states hard_ab's two own
    rules) and the skeleton suites get."""
    td = Path(tempfile.mkdtemp(prefix="audit_task_"))
    try:
        (td / "golden.v").write_text(golden)
        (td / "meta.json").write_text(json.dumps({"top": top}))
        (td / "tests").mkdir()
        for p in (design_dir / "diff.json", design_dir / "tests" / "diff.json"):
            if p.exists():
                shutil.copy(p, td / "tests" / "diff.json")
                break
        skel = skeleton(td)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    rules = witness.rules_text(run_testgen.RULES.format(top=top, timeout=run_testgen.TIMEOUT))
    rules = "\n".join(l for l in rules.splitlines() if not l.startswith("- Reply with the complete test file"))
    return (f"# Test file rules\n\n{rules}\n\n{run_testgen.TIMING_TS3}\n\n"
            f"A file that breaks these rules is refused by ./check.sh and by the harness.\n\n"
            f"## Skeleton: test_dut.py\n\n```python\n{skel}```\n")


def build_sandbox(sb, a, top, golden, spec, names, sources):
    sb.mkdir(parents=True)
    os.chmod(sb, 0o700)
    for d in ("golden", "mutants", "candidates", "witness"):
        (sb / d).mkdir()
    (sb / "spec.md").write_text(spec)
    (sb / "golden" / f"{top}.v").write_text(golden)
    for n in names:
        (sb / "mutants" / f"{n}.v").write_text(sources[n])
        (sb / "candidates" / f"{n}.diff").write_text("".join(difflib.unified_diff(
            golden.splitlines(True), sources[n].splitlines(True), f"golden/{top}.v", f"mutants/{n}.v", n=6)))
    (sb / "RULES.md").write_text(a.rules)
    (sb / "meta.json").write_text(json.dumps({"top": top, "candidates": names}))
    (sb / "audit.json").write_text("{}\n")
    mounts = (f'-v "$PWD":/sb:ro -v "{REPO}/scripts":/work/scripts:ro '
              f'-v "{REPO}/experiments/hard_ab":/work/experiments/hard_ab:ro')
    # A note goes in DOCKER_NOTES when Docker does not answer before the run, or when the run fails because of
    # Docker: exit 125 to 127 (Docker's own errors: the daemon refused, the command could not be run or found), no
    # container created (no --cidfile; docker run exits 1 when the daemon cannot be reached, as audit_check.py does
    # when it fails), or Docker not answering right after the failed run. Exit 128 and up is a container killed by
    # a signal (the harness kills a timed-out call's containers): a note only if Docker does not answer after it.
    # rm -rf: the auditor can make a directory of that name (Write creates parent folders).
    (sb / "check.sh").write_text(
        "#!/bin/sh\n# ./check.sh <name> [<name> ...]: checks the audit.json record, then runs witness/<name>.py on "
        "golden and on the mutant\ncd \"$(dirname \"$0\")\" || exit 1\n"
        f"note() {{ date \"+%Y-%m-%d %H:%M:%S $1\" >> {DOCKER_NOTES}; }}\n"
        "docker info >/dev/null 2>&1 || note 'Docker did not answer'\n"
        "cid=\".check_cid.$$\"\nrm -rf \"$cid\"\n"
        f"docker run --cidfile \"$cid\" --rm --network none --label hard_ab_audit={container_label(sb)} {mounts} "
        "-w /work rtl-env python3 experiments/hard_ab/audit_check.py sandbox /sb \"$@\"\n"
        "rc=$?\n"
        "if [ \"$rc\" -ne 0 ]; then\n"
        "  if [ \"$rc\" -ge 125 ] && [ \"$rc\" -le 127 ]; then note \"docker run exited $rc\"\n"
        "  elif [ ! -s \"$cid\" ]; then note \"docker run exited $rc without creating a container\"\n"
        "  elif ! docker info >/dev/null 2>&1; then note \"Docker did not answer after docker run exited $rc\"\n"
        "  fi\nfi\nrm -rf \"$cid\"\nexit \"$rc\"\n")
    os.chmod(sb / "check.sh", 0o755)
    task = PROMPT.read_text().format(top=top, n=len(names), candidates=", ".join(names))
    (sb / "TASK.md").write_text(task)
    locked = [sb / f for f in ("spec.md", "RULES.md", "meta.json", "check.sh", "TASK.md")]
    locked += [p for d in ("golden", "mutants", "candidates") for p in (sb / d).iterdir()]
    subprocess.run(["chflags", "uchg", *map(str, locked)], check=True)
    for d in ("golden", "mutants", "candidates"):
        subprocess.run(["chflags", "uchg", str(sb / d)], check=True)
    return task


def claude_cmd(sb):
    deny = [f"{t}(/{HOME}/**)" for t in ("Read", "Write", "Edit")]
    deny += [f"{t}(/{sb}/{f})" for f in ("check.sh", "TASK.md", "spec.md", "RULES.md", "meta.json", DOCKER_NOTES)
             for t in ("Write", "Edit")]
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", MODEL, "--effort", EFFORT, "--restricted",
            "--tools", "Read,Write,Edit,Bash", "--allowedTools", "Bash(./check.sh:*),Read,Write,Edit",
            "--disallowedTools", ",".join(deny), "--settings", '{"autoMemoryEnabled": false}',
            "--permission-mode", "dontAsk", "--strict-mcp-config", "--disable-slash-commands",
            "--no-session-persistence", "--output-format", "json"]


def claude_env():
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TMPDIR") if k in os.environ}
    env.update(SHELL="/bin/zsh", LANG=os.environ.get("LANG", "en_US.UTF-8"),
               PATH=f"{Path(CLAUDE).parent}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
               CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_NO_MODEL_FALLBACK="1",
               CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK="1", BASH_DEFAULT_TIMEOUT_MS="600000",
               BASH_MAX_TIMEOUT_MS="600000", CLAUDE_CODE_DISABLE_BACKGROUND_TASKS="1")
    return env


def kill_containers(label):
    try:
        ids = subprocess.run([DOCKER, "ps", "-q", "--filter", f"label=hard_ab_audit={label}"],
                             capture_output=True, text=True, timeout=60).stdout.split()
        if ids:
            subprocess.run([DOCKER, "kill", *ids], capture_output=True, timeout=120)
    except Exception:                                # Docker down or not answering: nothing to kill
        pass


def docker_problem():
    """None when Docker answers and the rtl-env image is there, else what is wrong (the harness cannot check).
    Its commands run in their own session, so a Ctrl-C at the terminal does not make Docker look down."""
    try:
        if subprocess.run([DOCKER, "info"], capture_output=True, timeout=60,
                          start_new_session=True).returncode != 0:
            return "docker info failed (is Docker running?)"
        if subprocess.run([DOCKER, "image", "inspect", "rtl-env"], capture_output=True, timeout=60,
                          start_new_session=True).returncode != 0:
            return "the rtl-env image is missing"
        if subprocess.run([DOCKER, "run", "--rm", "--network", "none", "rtl-env", "true"], capture_output=True,
                          timeout=120, start_new_session=True).returncode != 0:
            return "docker run of the rtl-env image failed (docker info answers)"
    except Exception as e:
        return f"docker did not answer: {type(e).__name__}: {e}"
    return None


def watchdog(a, done):
    """While calls run, check Docker every WATCH_EVERY seconds. If it does not answer, every call running then is
    marked in a.watch (its records will not count) and a.docker_alarm stops the run."""
    while not done.wait(WATCH_EVERY):
        with LOCK:
            before = set(a.watch)
        if not before:
            continue
        prob = docker_problem()
        if prob:
            with LOCK:
                for n in before | set(a.watch):
                    if n in a.watch and not a.watch[n]:
                        a.watch[n] = f"a Docker check while the call ran: {prob}"
                a.docker_alarm = a.docker_alarm or prob


def docker_during_call(a, sb, name):
    """Why Docker may have failed the auditor during this call, else None: the notes ./check.sh left in the sandbox,
    the watchdog's mark, or Docker not answering now that the call has ended."""
    p = sb / DOCKER_NOTES
    notes = [l for l in p.read_text(errors="replace").splitlines() if l.strip()] if p.exists() else []
    if notes:
        return f"./check.sh found Docker failing {len(notes)} time(s), last: {notes[-1][:120]}"
    with LOCK:
        mark = a.watch.get(name)
    if mark:
        return mark
    prob = docker_problem()
    return f"Docker check when the call ended: {prob}" if prob else None


def boot_time():
    try:
        out = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=10).stdout
        return int(re.search(r"sec = (\d+)", out).group(1))
    except Exception:
        return None


def group_alive(pgid):
    try:
        os.killpg(pgid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def kill_calls(calls, sb_root):
    """Kill these calls' process groups ({name: {"pgid", "started"}}): SIGTERM, SIGKILL after KILL_GRACE seconds,
    then their check containers (sandboxes in sb_root). A group recorded before the last boot is gone, and its number
    may be reused now."""
    boot = boot_time()
    pgids = [c["pgid"] for c in calls.values()
             if not (boot and c.get("started", 0) < boot) and c["pgid"] != os.getpgrp()]
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for g in pgids:
            try:
                os.killpg(g, sig)
            except (ProcessLookupError, PermissionError):
                pass
        end = time.time() + KILL_GRACE
        while sig == signal.SIGTERM and time.time() < end and any(group_alive(g) for g in pgids):
            time.sleep(0.2)
    for name in calls:
        kill_containers(container_label(sb_root / name))


def track(a, name, pgid):
    """Record a running call's process group in state.json (pgid None: the call has ended)."""
    with LOCK:
        if pgid is None:
            a.state["running"].pop(name, None)
        else:
            a.state["running"][name] = {"pgid": pgid, "started": round(time.time(), 1)}
        save(a.out, a.state)


def run_claude(a, sb, task, name):
    """One claude -p call in the sandbox. Returns the call record (runner.claude_once's fields that matter here)."""
    calls_dir = a.calls_dir
    (calls_dir / f"{name}.prompt.txt").write_text(task)
    t0 = time.time()
    with open(calls_dir / f"{name}.prompt.txt") as fin, open(calls_dir / f"{name}.json", "w") as fout, \
            open(calls_dir / f"{name}.err.txt", "w") as ferr:
        p = subprocess.Popen(claude_cmd(sb), cwd=sb, env=claude_env(), stdin=fin, stdout=fout, stderr=ferr,
                             start_new_session=True)
        timed_out = False
        try:
            track(a, name, p.pid)
            if not a.forced:                         # forced: a second signal came as this call started
                p.wait(timeout=CALL_TIMEOUT)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            if p.poll() is None:                     # timed out, forced (or an error here): it must not live on
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    pass
                p.wait()
                kill_containers(container_label(sb))
            track(a, name, None)
    raw = (calls_dir / f"{name}.json").read_text(errors="replace")
    err = (calls_dir / f"{name}.err.txt").read_text(errors="replace")
    try:
        data = json.loads(raw)
    except Exception:
        data = {}
    mu = data.get("modelUsage") or {}
    rec = {"name": name, "start": datetime.fromtimestamp(t0).isoformat(timespec="seconds"),
           "minutes": round((time.time() - t0) / 60, 2), "rc": p.returncode, "timed_out": timed_out,
           "subtype": data.get("subtype"), "is_error": data.get("is_error"), "num_turns": data.get("num_turns"),
           "models": sorted(mu), "output_tokens": sum(v.get("outputTokens", 0) for v in mu.values()),
           "input_tokens": sum(v.get("inputTokens", 0) + v.get("cacheReadInputTokens", 0)
                               + v.get("cacheCreationInputTokens", 0) for v in mu.values()),
           "denials": [str(d)[:200] for d in (data.get("permission_denials") or [])][:10],
           "api_error": data.get("api_error"), "api_error_status": data.get("api_error_status")}
    rec["ok"] = p.returncode == 0 and bool(data) and not data.get("is_error") and data.get("subtype") == "success"
    msg = (data.get("result") or "") if not rec["ok"] else ""
    text = f"{msg}\n{data.get('subtype', '')}\n{err[-3000:]}\n{raw[-2000:] if not data else ''}"
    rec["limited"] = (not rec["ok"]) and not timed_out and (
        rec["api_error"] in runner.LIMIT_KINDS or rec["api_error_status"] == 429 or bool(runner.LIMIT_RE.search(text)))
    rec["auth"] = (not rec["ok"]) and not timed_out and not rec["limited"] and bool(runner.AUTH_RE.search(text))
    rec["error"] = "" if rec["ok"] else (("timed out; " if timed_out else "") + text.strip()[:400])
    outs = {k.split("[")[0]: v.get("outputTokens", 0) for k, v in mu.items()}
    if outs and outs.get(MODEL, 0) == 0:
        rec.update(ok=False, model_check=f"asked for {MODEL}, the call used {sorted(mu)}")
    elif any(k != MODEL and o > max(500, 0.02 * outs.get(MODEL, 0)) for k, o in outs.items()):
        rec.update(ok=False, model_check=f"mixed models {outs}")
    return rec


def final_check(a, records_dir, idxs):
    """The harness's own check of each candidate, from the repository's golden, spec.md and mutant. Returns
    ({idx: result}, {idx: why there is no result}): a check that could not run or be read gives no result."""
    mounts = ["-v", f"{REPO}/scripts:/work/scripts:ro",
              "-v", f"{REPO}/experiments/hard_ab:/work/experiments/hard_ab:ro",
              "-v", f"{a.design_dir}:/work/d:ro", "-v", f"{a.bugs_dir}:/work/b:ro", "-v", f"{records_dir}:/work/r:ro"]

    def one(i):
        cname = f"hard_ab_final_{os.getpid()}_{i}_{time.time_ns() % 10**9}"
        cmd = [DOCKER, "run", "--rm", "--name", cname, "--network", "none", "--label", "hard_ab_audit=final", *mounts,
               "-w", "/work", "rtl-env", "python3", "experiments/hard_ab/audit_check.py", "final", "/work/d",
               "/work/b", "/work/r", str(i)]
        try:                                         # own session: a Ctrl-C at the terminal does not kill the check
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=FINAL_TIMEOUT, start_new_session=True)
        except subprocess.TimeoutExpired:
            try:
                subprocess.run([DOCKER, "kill", cname], capture_output=True, timeout=120)
            except Exception:
                pass
            return i, None, f"timed out after {FINAL_TIMEOUT} s"
        try:
            r = json.loads(p.stdout.strip().splitlines()[-1])
        except Exception:
            r = None
        if (p.returncode == 0 and isinstance(r, dict) and r.get("idx") == i and isinstance(r.get("kept"), bool)
                and r.get("verdict") in audit_check.VERDICTS and isinstance(r.get("problems"), list)):
            return i, r, None
        return i, None, f"exit {p.returncode}: {(p.stderr or p.stdout)[-300:]!r}"

    with ThreadPoolExecutor(3) as pool:
        res = list(pool.map(one, idxs))
    return {i: r for i, r, _ in res if r is not None}, {i: e for i, _, e in res if e}


def final_batch(a, idxs):
    """Docker preflight, then the harness check of received candidates. Returns (results, error or None)."""
    prob = docker_problem()
    if prob:
        return {}, prob
    res, errs = final_check(a, a.out / "records", idxs)
    return res, "; ".join(f"m{i:04d}: {e}" for i, e in errs.items()) or None


def drop_records(a, idxs):
    """Delete records/m####.json and records/m####_witness.py of these candidates."""
    for i in idxs:
        for f in (f"m{i:04d}.json", f"m{i:04d}_witness.py"):
            (a.out / "records" / f).unlink(missing_ok=True)


def audit_batch(a, idxs, call_no):
    """One call on these candidates. Returns the call record; rec["received"] lists the candidates whose
    well-formed record (and witness, if there is one) is now in records/."""
    names = [f"m{i:04d}" for i in idxs]
    name = f"{call_no:03d}_{'_'.join(str(i) for i in idxs)}"
    rec_dir = a.out / "records"
    drop_records(a, idxs)                            # left by an earlier call whose record never counted
    sb = a.sb_root / name
    if sb.exists():                                  # call names are never reused (next_call); a guard only
        subprocess.run(["chflags", "-R", "nouchg", str(sb)], capture_output=True)
        shutil.rmtree(sb)
    task = build_sandbox(sb, a, a.top, a.golden, a.spec, names, {n: a.sources[i] for n, i in zip(names, idxs)})
    rec = run_claude(a, sb, task, name)
    rec["idxs"] = idxs
    prob = docker_during_call(a, sb, name)
    if prob:                                         # the auditor may not have been able to run ./check.sh
        rec.update(ok=False, docker_problem=prob, error="; ".join(
            e for e in (f"Docker failed during the call: {prob}", rec["error"]) if e)[:400])
    try:
        records = json.loads((sb / "audit.json").read_text())
        records = records if isinstance(records, dict) else {}
    except Exception:
        records = {}
    valid = []
    for i, n in zip(idxs, names):
        if rec.get("model_check") or prob:           # another model answered, or Docker failed: no record counts
            break
        r = records.get(n)
        probs = audit_check.record_problems(r, a.ctx) if isinstance(r, dict) else ["no record"]
        if not isinstance(r, dict) or any(p.startswith(("field ", "verdict ", "record ")) for p in probs):
            continue
        (rec_dir / f"{n}.json").write_text(json.dumps(r, indent=1) + "\n")
        w = sb / "witness" / f"{n}.py"
        if w.exists():
            shutil.copy(w, rec_dir / f"{n}_witness.py")
        valid.append(i)
    rec["records_written"] = sorted(n for n in records if n in names)
    rec["received"] = valid
    return rec


def selection_done(order, state, quota):
    """True when the first `quota` kept candidates of the queue are known (or every candidate is finished)."""
    kept = 0
    for i in order:
        c = state["candidates"][str(i)]
        if c["status"] != "done":
            return False
        kept += bool(c["outcome"] and c["outcome"].get("kept"))
        if kept >= quota:
            return True
    return True


def settings_diff(old, new):
    """What a resume would change, as lines; every setting but parallel must match the stored one."""
    keys = sorted((set(old) | set(new)) - {"parallel"})
    return [f"{k}: stored {old.get(k)!r}, now {new.get(k)!r}" for k in keys if old.get(k) != new.get(k)]


def last_call_no(a, state):
    """The highest call number used in this out_dir (state calls and calls/ files)."""
    names = [c.get("name", "") for c in state["calls"]] + [p.name for p in a.calls_dir.glob("*.prompt.txt")]
    return max((int(n.split("_")[0]) for n in names if n.split("_")[0].isdigit()), default=0)


def on_signal(signum, frame):
    SIGNALS.append(signum)
    if len(SIGNALS) >= 3:
        print(f"third {signal.Signals(signum).name}: exiting at once; state.json is as last saved", flush=True)
        os._exit(1)


def summarize(a, state, queue, order, stop):
    cands = state["candidates"]
    out = {i: cands[str(i)] for i in order}
    done = [i for i in order if out[i]["status"] == "done"]
    kept = [i for i in done if (out[i]["outcome"] or {}).get("kept")]
    valid = [i for i in done if (out[i]["outcome"] or {}).get("verdict") is not None]
    complete = len(done) == len(order) if a.only else selection_done(order, state, a.quota)
    calls = state["calls"]
    minutes = sum(c["minutes"] for c in calls)
    slots = sum(len(c["idxs"]) for c in calls)
    return {
        "tier": a.tier, "quota": a.quota, "queue": len(queue), "screened_out": len(queue) - len(order) if not a.only
        else None, "to_audit": len(order), "audited": len(valid), "done": len(done), "valid_audits": len(valid),
        "no_valid_audit": len(done) - len(valid),
        "pending": sum(out[i]["status"] in ("pending", "received") for i in order),
        "kept": kept, "selection_complete": complete, "selected": kept[:a.quota] if complete else None,
        "verdicts": {v: sum((out[i]["outcome"] or {}).get("verdict") == v for i in done)
                     for v in (*audit_check.VERDICTS, None)},
        "dropped_keep_verdicts": {str(i): out[i]["outcome"]["problems"] for i in done
                                  if out[i]["outcome"].get("verdict") == "keep" and not out[i]["outcome"]["kept"]},
        "calls": len(calls), "calls_failed": sum(not c["ok"] for c in calls), "limit_waits": state["limit_waits"],
        "plan_minutes": round(minutes, 1),
        "minutes_per_valid_audit": round(minutes / len(valid), 2) if valid else None,
        "minutes_per_call_slot": round(minutes / slots, 2) if slots else None,
        "stopped": stop, "settings": state["settings"]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("design_dir")
    ap.add_argument("bugs_dir")
    ap.add_argument("out")
    ap.add_argument("--tier", required=True)
    ap.add_argument("--screen")
    ap.add_argument("--quota", type=int)
    ap.add_argument("--batch", type=int, default=BATCH)
    ap.add_argument("--parallel", type=int, default=PARALLEL)
    ap.add_argument("--max-calls", type=int, default=0)
    ap.add_argument("--only", help="audit only these candidate indices (a smoke test), ignoring the quota")
    a = ap.parse_args()
    a.design_dir, a.bugs_dir = (REPO / a.design_dir).resolve(), (REPO / a.bugs_dir).resolve()
    a.out = (REPO / a.out).resolve()
    a.quota = a.quota or audit_check.bugs.QUOTA[a.tier]
    a.out.mkdir(parents=True, exist_ok=True)
    with open(a.out / ".lock", "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sys.exit(f"another audit.py is running on {a.out} (it holds .lock); not starting a second one")
        run(a)


def run(a):
    a.calls_dir = a.out / "calls"
    a.top = json.loads((a.design_dir / "meta.json").read_text())["top"]
    a.golden = (a.design_dir / f"{a.top}.v").read_text()
    a.spec = (a.design_dir / "spec.md").read_text()
    a.ctx = audit_check.Context(a.golden, a.spec, a.top)
    a.rules = rules_text(a.design_dir, a.golden, a.top)
    a.sb_root = sandbox_root(a.out)

    queue = json.loads((a.bugs_dir / "queue.json").read_text())["queue"][a.tier]
    screened = {}
    if a.screen:
        screened = {r["idx"]: r["verdict"] for r in json.loads(Path(a.screen).read_text())["results"]}
    if a.tier == "hard" and not a.only:
        missing = [c["idx"] for c in queue if c["kill_runs"] == 0 and c["idx"] not in screened]
        if missing:
            sys.exit(f"no screen verdict for kill_runs 0 candidates {missing[:10]}: run equiv_screen.py first")
    ignored = [c for c in queue if screened.get(c["idx"]) == "equivalent" and c["kill_runs"] != 0]
    order = [c["idx"] for c in queue if not (screened.get(c["idx"]) == "equivalent" and c["kill_runs"] == 0)]
    if a.only:
        order = [int(x) for x in a.only.split(",")]
    ignored = [c for c in ignored if c["idx"] in order]
    a.sources = {i: (a.bugs_dir / "sources" / f"m{i:04d}.v").read_text() for i in order}

    settings = {"model": MODEL, "effort": EFFORT, "batch": a.batch, "parallel": a.parallel,
                "call_timeout_min": CALL_TIMEOUT // 60, "max_tries": MAX_TRIES, "tier": a.tier,
                "quota": a.quota, "design": rel(a.design_dir), "bugs": rel(a.bugs_dir),
                "screen": rel(a.screen) if a.screen else None,
                "screen_sha256": hashlib.sha256(Path(a.screen).read_bytes()).hexdigest() if a.screen else None,
                "only": a.only, "prompt_sha256": hashlib.sha256(PROMPT.read_bytes()).hexdigest()}
    sp = a.out / "state.json"
    resumed = sp.exists()
    state = json.loads(sp.read_text()) if resumed else {"candidates": {}, "calls": [], "limit_waits": 0}
    diff = settings_diff(state.get("settings") or {}, settings) if resumed else []
    if diff:
        sys.exit(f"refusing to resume {a.out}: its settings differ from this run's (use a new out_dir, or the "
                 f"stored settings):\n  " + "\n  ".join(diff))
    for d in ("records", "calls"):
        (a.out / d).mkdir(parents=True, exist_ok=True)
    if not resumed and a.sb_root.exists() and any(a.sb_root.iterdir()):
        # a new out_dir at a path an earlier run used (its out_dir was moved aside): call numbers start at 1 again,
        # so keep that run's sandboxes under another name instead of deleting them call by call
        kept = a.sb_root.with_name(f"{a.sb_root.name}__before_{datetime.now():%Y%m%d-%H%M%S}")
        a.sb_root.rename(kept)
        log(a.out, f"an earlier run's sandboxes were kept as {kept}")
    a.sb_root.mkdir(parents=True, exist_ok=True)
    a.state = state
    state["settings"] = settings
    state["next_call"] = max(state.get("next_call", 1), last_call_no(a, state) + 1)
    left = state.setdefault("running", {})
    if left:                                         # a killed run's calls may still be running: kill them
        log(a.out, "killing what an earlier run left running: "
                   + ", ".join(f"{n} (pgid {v['pgid']})" for n, v in left.items()))
        kill_calls(left, a.sb_root)
        state["running"] = {}
    for i in order:
        state["candidates"].setdefault(str(i), {"attempts": 0, "status": "pending", "outcome": None})
    save(a.out, state)
    prob = docker_problem()
    if prob:
        log(a.out, f"Docker preflight failed: {prob}")
        sys.exit(f"Docker preflight failed: {prob}")
    log(a.out, f"audit {a.tier}: {len(queue)} in queue, {len(queue) - len(order) if not a.only else 0} screened "
               f"out, {len(order)} to audit in order; quota {a.quota}; batch {a.batch}, {a.parallel} parallel, "
               f"{MODEL} effort {EFFORT}")
    if resumed:
        st = [state["candidates"][str(i)]["status"] for i in order]
        log(a.out, f"resuming: {st.count('done')} done, {st.count('received')} received (harness check only), "
                   f"{st.count('pending')} pending; next call {state['next_call']}")
    for c in ignored:
        log(a.out, f"warning: m{c['idx']:04d} has kill_runs {c['kill_runs']}; its screen verdict equivalent is "
                   f"ignored and it is audited (PREREG item 7)")

    stop, stop_logged, force = None, False, False
    calls_run, finals_run, finals_tried, killed = {}, {}, set(), set()
    calls_made, failed_in_row = 0, 0
    limit_until = fail_until = 0.0
    a.watch, a.docker_alarm, a.forced = {}, None, False   # running calls for the watchdog; its alarm; second signal
    SIGNALS.clear()
    handlers = {s: signal.signal(s, on_signal) for s in (signal.SIGINT, signal.SIGTERM)}
    watch_done = threading.Event()
    threading.Thread(target=watchdog, args=(a, watch_done), daemon=True).start()
    try:
        with ThreadPoolExecutor(a.parallel) as pool:
            while True:
                if SIGNALS:
                    stop = stop or f"stopped by {signal.Signals(SIGNALS[0]).name}"
                if a.docker_alarm:
                    stop = stop or f"Docker did not answer while calls ran: {a.docker_alarm}"
                if stop and not stop_logged:
                    stop_logged = True
                    log(a.out, f"STOPPING ({stop}): no new calls; waiting for {len(calls_run)} running calls "
                               f"(Ctrl-C or SIGTERM twice kills them)")
                if len(SIGNALS) >= 2 and not force:
                    force = True
                    with LOCK:
                        a.forced = True              # a call starting now kills itself (run_claude)
                        running = {n: dict(v) for n, v in state["running"].items()}
                    killed.update(n for _, n, _ in calls_run.values())
                    log(a.out, f"second signal: killing the running calls {sorted(running)} and their containers")
                    kill_calls(running, a.sb_root)
                free = a.parallel - len(calls_run) - len(finals_run)
                groups = {}
                for i in order:
                    c = state["candidates"][str(i)]
                    if c["status"] == "received" and i not in finals_tried and not force:
                        groups.setdefault(c.get("call"), []).append(i)
                for name, idxs in list(groups.items())[:max(free, 0)]:
                    finals_tried.update(idxs)
                    finals_run[pool.submit(final_batch, a, idxs)] = (idxs, name)
                    free -= 1
                done_sel = (not a.only) and selection_done(order, state, a.quota)
                pending = [i for i in order if state["candidates"][str(i)]["status"] == "pending"
                           and not any(i in b for b, _, _ in calls_run.values())]
                can_call = not stop and not done_sel and (not a.max_calls or calls_made < a.max_calls)
                ready = time.time() >= max(limit_until, fail_until)
                while can_call and pending and free > 0 and ready:
                    prob = docker_problem()          # the auditor's ./check.sh needs Docker too
                    if prob:
                        stop = stop or f"Docker preflight failed before a call: {prob}"
                        break
                    if SIGNALS:                      # a signal that came during the preflight: start no call
                        stop = stop or f"stopped by {signal.Signals(SIGNALS[0]).name}"
                        break
                    if a.docker_alarm:
                        stop = stop or f"Docker did not answer while calls ran: {a.docker_alarm}"
                        break
                    batch, pending = pending[:a.batch], pending[a.batch:]
                    calls_made += 1
                    with LOCK:                       # saved before the call starts: a name is never used twice
                        call_no = state["next_call"]
                        state["next_call"] += 1
                        save(a.out, state)
                        name = f"{call_no:03d}_{'_'.join(str(i) for i in batch)}"
                        a.watch[name] = None         # the watchdog marks it if Docker fails while it runs
                    log(a.out, f"call {call_no}: candidates {batch}")
                    calls_run[pool.submit(audit_batch, a, batch, call_no)] = (batch, name, time.time())
                    free -= 1
                    can_call = not a.max_calls or calls_made < a.max_calls
                if not calls_run and not finals_run:
                    if can_call and pending and not ready:
                        time.sleep(1)                # a usage-limit or failure wait
                        continue
                    break
                finished, _ = wait([*calls_run, *finals_run], timeout=1, return_when=FIRST_COMPLETED)
                for f in finished:
                    if f in finals_run:
                        idxs, name = finals_run.pop(f)
                        try:
                            res, err = f.result()
                        except Exception as e:
                            res, err = {}, f"{type(e).__name__}: {e}"
                        with LOCK:
                            for i in idxs:
                                c, r = state["candidates"][str(i)], res.get(i)
                                if r is None:
                                    log(a.out, f"  m{i:04d}: harness check failed; it stays received")
                                    continue
                                o = {"verdict": r["verdict"], "kept": r["kept"], "problems": r["problems"],
                                     "witness": r.get("witness"), "call": name}
                                c.update(status="done", outcome=o)
                                log(a.out, f"  m{i:04d}: {o['verdict']}, {'KEPT' if o['kept'] else 'dropped'}"
                                           + (f": {o['problems'][0][:160]}" if o["problems"] else ""))
                            save(a.out, state)
                        if err:
                            stop = stop or f"harness check failed, candidates stay received: {err[:300]}"
                            log(a.out, f"harness check of {name} failed: {err[:300]}")
                        continue
                    batch, name, t0 = calls_run.pop(f)
                    try:
                        rec = f.result()
                    except Exception as e:           # a harness error: a failed call that stops the run
                        rec = {"name": name, "idxs": batch, "start": datetime.fromtimestamp(t0).isoformat(
                            timespec="seconds"), "minutes": round((time.time() - t0) / 60, 2), "ok": False,
                            "crashed": True, "timed_out": False, "limited": False, "auth": False, "num_turns": None,
                            "output_tokens": 0, "records_written": [], "received": [],
                            "error": f"harness error: {type(e).__name__}: {e}"[:400]}
                        stop = stop or f"call {name} crashed: {rec['error'][:200]}"
                    with LOCK:
                        late = a.watch.pop(name, None)
                        if late and not rec.get("docker_problem") and not rec.get("crashed"):
                            drop_records(a, rec["received"])     # the watchdog's mark came after the copy
                            rec.update(ok=False, docker_problem=late, received=[], error="; ".join(
                                e for e in (f"Docker failed during the call: {late}", rec["error"]) if e)[:400])
                        if name in killed:
                            rec["killed"] = True
                        state["calls"].append(rec)
                        killed_note = ", killed by the second signal" if rec.get("killed") else ""
                        log(a.out, f"call {rec['name']}: {'ok' if rec['ok'] else 'FAILED'} in {rec['minutes']} min, "
                                   f"{rec['output_tokens']} out tokens, {rec['num_turns']} turns, records "
                                   f"{rec['records_written']}{killed_note}"
                                   + ("" if rec["ok"] else f": {rec['error'][:200]!r} {rec.get('model_check', '')}"))
                        if rec.get("model_check"):
                            stop = stop or f"model check failed: {rec['model_check']}"
                        else:
                            # No model output and no records: the call never reached the model (in an outage
                            # claude -p reports num_turns 1 and no modelUsage), so it is not a try. Neither is a
                            # call during which Docker failed, nor what a call killed by the second signal left.
                            never_ran = (not rec["ok"] and not rec["timed_out"] and not rec["output_tokens"]
                                         and not rec["records_written"])
                            no_try = (rec["limited"] or rec["auth"] or rec.get("crashed") or rec.get("killed")
                                      or rec.get("docker_problem") or never_ran)
                            for i in batch:
                                c = state["candidates"][str(i)]
                                if i in rec["received"]:
                                    c.update(status="received", call=name, attempts=c["attempts"] + 1)
                                    log(a.out, f"  m{i:04d}: record received")
                                elif no_try:
                                    log(a.out, f"  m{i:04d}: no valid record (not a try)")
                                else:
                                    c["attempts"] += 1
                                    if c["attempts"] >= MAX_TRIES:
                                        c.update(status="done", outcome={
                                            "verdict": None, "kept": False, "call": name,
                                            "problems": [f"no valid audit after {MAX_TRIES} tries"]})
                                    log(a.out, f"  m{i:04d}: no valid record (try {c['attempts']} of {MAX_TRIES})")
                        if rec.get("docker_problem"):
                            stop = stop or (f"Docker failed during call {name}, so its records do not count: "
                                            f"{rec['docker_problem'][:200]}")
                        if rec["auth"]:
                            stop = stop or f"Claude authentication failed: {rec['error'][:200]}"
                        if rec["limited"]:
                            state["limit_waits"] += 1
                            if state["limit_waits"] > MAX_LIMIT_WAITS:
                                stop = stop or "plan usage limit: too many waits"
                            else:
                                limit_until = time.time() + LIMIT_WAIT
                                log(a.out, f"plan usage limit; waiting {LIMIT_WAIT // 60} minutes "
                                           f"(wait {state['limit_waits']})")
                        elif not rec["ok"]:
                            failed_in_row += 1
                            fail_until = time.time() + FAIL_WAIT * failed_in_row
                            if failed_in_row >= MAX_FAILED_CALLS:
                                stop = stop or f"{failed_in_row} failed calls in a row (last: {rec['error'][:200]!r})"
                            else:
                                log(a.out, f"{failed_in_row} failed calls in a row; the next call waits "
                                           f"{FAIL_WAIT * failed_in_row} s")
                        else:
                            failed_in_row = 0
                        save(a.out, state)
    finally:
        watch_done.set()
        for s, h in handlers.items():
            signal.signal(s, h)
    if SIGNALS:                                      # a signal that came as the loop ended
        stop = stop or f"stopped by {signal.Signals(SIGNALS[0]).name}"

    save(a.out, state)
    summary = summarize(a, state, queue, order, stop)
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    log(a.out, f"{'STOPPED (' + stop + ')' if stop else 'done'}: {summary['done']} done ({summary['valid_audits']} "
               f"valid audits), {summary['pending']} pending, {len(summary['kept'])} kept {summary['kept']}; "
               f"{summary['calls']} calls, {summary['plan_minutes']} plan minutes "
               f"({summary['minutes_per_valid_audit']} per valid audit)")
    if stop:
        sys.exit(f"audit stopped: {stop}")


if __name__ == "__main__":
    main()
