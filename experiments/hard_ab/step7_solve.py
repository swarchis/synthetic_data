#!/usr/bin/env python3
"""hard_ab step 7: ask the suites and grade them (PREREG.md, "Solvers and samples (step 7)" and "Grading").

Per design: 8 GPT-6.1 Terra suites, 4 Claude Opus 5.5 suites and 4 Claude Fable 5.2 suites; spec-only suite mode,
prompt ts3, effort medium. A suite is asked once, from tasks_gen/<seed> (its prompt task is byte-identical in
results/hard_ab/tasks_tiered/<seed>), and graded twice with no network: against the current set and against the
tiered set (step 6's frozen lists). Results: results/hard_ab/step7/<seed>/<solver>/.

    python3 experiments/hard_ab/step7_solve.py plan                 order, Terra estimate, frozen-file checks
    python3 experiments/hard_ab/step7_solve.py status
    caffeinate -i -s python3 experiments/hard_ab/step7_solve.py chain --yes [--past-projection]
        Terra and Claude side by side, and each (design, solver) graded both ways once its suites are final.
    python3 experiments/hard_ab/step7_solve.py terra --yes [--past-projection] | claude | grade
        one part alone (same rules); like the chain, exits 1 if the part stopped

Terra (paid): scripts/run_testgen.py ask in the rtl-env container (--env-file .env, the repository read-only, only
the design's results folder writable), --max-output 24000, --jobs 4, prices 2x list (the runner's PRICE_IN and
PRICE_OUT), one design at a time in step5_order.json's order (arms alternate). Each ask's budget is TERRA_ALLOCATION
minus what every other step 7 Terra run spent, so all of them stay within it; run_testgen.py reserves each request's
worst case first. At most 3 tries per suite: a failed request (API error or timeout) is a try, and so is a request
that an ask which ended early may have had in flight (below), so no suite is asked a 4th time. A suite with tries left
is asked again by a resume; a resume asks every unanswered suite, so none is run while one of them has had its 3
tries. A design is final (final.json) only when every suite is answered or has had 3 failed requests: a suite whose 3
tries count a request that may have been in flight is not made final as no answer (PREREG counts failed requests:
needs a decision). A suite with no answer after its 3 tries stops the Terra part (reported), and so does every way a
design cannot go on: a budget refusal; an ask that stops early (run_testgen.py stops sending after 3 errors in a row,
an API outage: the design is not final and a rerun resumes it), or whose new rows are all errors (an ask of 1 or 2
suites never has 3 errors in a row; the same). Only that all-failed ask stops: an ask that wrote both answers and
errors (an outage that starts mid-ask, or 1 or 2 failed requests with no 3 in a row) is followed at once, in the same
run, by an ask of its failed suites, a try each (and so on while each ask mixes them), so such a suite can spend 2,
or all 3, of its tries back to back. Also stopping: tries that ran out for some unanswered suites and not for others
(needs a decision); an ask that records nothing.
Before a design's first ask, once 2 designs are final: the projection (the spend so far, plus the mean spend per suite
of the final designs times the suites of the designs not final) must not pass TERRA_ALLOCATION, nor may the projection
less one mean suite plus the largest request worst case over every design not yet final (the guard reserves the last
request's worst case before it sends it), or the Terra part stops before the design (the arms need every Terra suite);
--past-projection goes on.

Claude (free, the plan): claude -p with no tools, run_testgen.SYSTEM, stream-json with every assistant turn joined
(nov15's cut-off handling), CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000, a 40-minute timeout, SLOTS calls at a time, in an
order that interleaves rounds, designs (arms alternate) and the two models. At most 2 tries per suite; the second only
if the first failed (error, nonzero exit, timeout, another model wrote more than a tiny share) or its joined code does
not parse; a rerun does not ask again after a counted try that answered with code that parses (the suite's row is
written from that try). A usage-limit hit pauses every call, a suite's second try included, for 30 minutes and is not
a try (at most MAX_LIMIT_WAITS waits). These stop the Claude part and are not tries (a rerun asks the suite again): a
call that the named model did not answer at all, that is another model answered, or no model wrote anything and the
call did not time out (an API or connection failure, an outage: it must not use up tries back to back; needs a
DEVIATIONS entry, as PREREG counts an error as a try); an authentication failure; a call that died by SIGHUP, SIGINT,
SIGKILL or SIGTERM (rc -s, or 128 + s from a wrapper) that this script did not send, with no result line (an outside
kill: a pkill, a memory kill; at a logout or shutdown, when the script got the signal too, the suite is only stopped).
A CLI that crashes by itself (another signal: SIGABRT, SIGSEGV, SIGBUS) exited nonzero: a failed try, unless no model
wrote anything (above). A failed call's error names its rc and signal (a timed-out call's: "timed out") and keeps at
most 300 characters of its diagnostics, the start and the end, so the CLI's last line reaches calls.jsonl, chain.log
and the answers row; a timed-out call keeps its whole stderr in .err.txt. The run's config.json is written once, when
missing (a temp file, then a rename).
The usage-limit and login checks read the result line (unless it is the model's answer), stderr and output that is
not the stream's transcript, never the model's own text. Every saved prompt is checked for run_testgen.TIMING_TS3
before it is sent; FABLE_API_KEY must not be set. The Claude part ends with "every suite final" only when every cell
is; a cell left without a row for each suite stops the part, naming it.

Before each Terra ask, each Claude call, each design's gradings and each grading (after its wait, right before its
docker run), and again after each grading once no container or docker client labelled hard_ab=step7_grade runs (a
client can exit while its container grades on): SOLVER_FILES (the grader and every scripts/ module it imports, this
script and what it imports, step5_order.json, report.py and what it imports) must match their latest hashes in FROZEN.md, and
so must the design's per-design freeze (step6_tasks.py freeze-list); every file that the latest FROZEN.md section
listing anything under one of those paths lists must still exist; and step6_tasks.py check must pass for the design.
Right before its docker run a grading writes grading.open.json in its grade dir (start = the size of results.jsonl; a
temp file, then a rename); it is removed once the check after the grading passes. A grading whose check after it
fails stops the grading part, and the rows it wrote (past start) are moved from results.jsonl to
results.jsonl.unfrozen.txt (those suites have no row, so a rerun grades them as that same grading or regrade); the set
is not marked done. A marker left behind (this script died mid-grading: the third signal, kill -9, a crash; or the
wait before the check after it stopped) means the rows past its start were never checked: before any check or grading
in that grade dir (grade_pair's own preflight included), a run waits until no grading container or client runs, then
checks. If the check passes, the rows are kept (logged) and the marker goes; if it fails, or the marker records a
failed check, they are moved aside the same way and the grading part stops. The move records the failed check in the
marker, appends the rows to unfrozen.txt, cuts results.jsonl back to its first start bytes, then removes the marker,
so after a kill at any step the next run does it again (the copy in unfrozen.txt may then repeat). Not covered (these
are point checks): an edit made and undone inside one grading, between the check before it and the check after it;
and an edit that the check after a grading found, when this script was killed before the marker recorded that and the
edit was undone before the next run. The rows graded then are kept.

Grading: run_testgen.py grade in the rtl-env container with --network none, --jobs 6, one grading at a time, in
grade_current/ and grade_tiered/: copies that differ only in config.json's tasks and in mutants.json (the frozen
lists); answers.jsonl is the same file in both (one row per suite: its answer, or its last failed try). These three
inputs are written once, when missing (a temp file, then a rename), and a rerun stops if one differs. In each
grading, a suite whose grade reports a timeout (the runner's regrade_timeouts test) or a grader error is graded once
more, alone, at 4 jobs; the regraded row is final. Before the regrade, the first grading's rows go to
results.before_regrade.jsonl, the timed-out rows are taken out of results.jsonl and regrading.json marks that done
(each file written whole: a temp file, then a rename), so a regrade that stops goes on as the same regrade. A grading
killed while it wrote a row leaves a partial last line: before the next grading it is moved to
results.jsonl.partial.txt (that suite has no row, so it is graded, not regraded). grade.log records the rtl-env image
id of each grading. Then the golden check: status, tests and golden_failed must match between the two gradings
(golden_check.json lists any suite where they differ).

One run of this script at a time (results/hard_ab/step7/.solve.lock; plan and status excepted); it works from the
repository root wherever it is started. A Terra ask or a grading does not start while a container labelled
hard_ab=step7_terra or hard_ab=step7_grade, or a docker run with that label, still runs (one an earlier run left); it
waits. run_testgen.py ask writes a suite's answer only when its request ends, so a Terra ask is never killed by this
script: a request in flight would be billed with no answer row, and asked (billed) again. It runs under its own
caffeinate. Before each ask, its suites to ask and the number of answer rows so far go to <seed>/terra/asks.jsonl.
An ask in ask.log that printed "N to ask, " but never its last line ("answers in ") may have left requests billed with
no answer row: run_testgen.py sends its suites in order, at most TERRA_JOBS at a time, so those are among the first
(rows it wrote + TERRA_JOBS) of its suites, less the ones with a row. Before each ask, and after it once no container
or client labelled hard_ab=step7_terra runs (its docker client, or caffeinate, can exit while its container goes on),
such an ask gets one row in <seed>/terra/charges.jsonl: those suites (a try each) and the sum of their worst cases,
counted against TERRA_ALLOCATION. If the wait after an ask stops (a signal, or Docker does not answer), that ask is not
booked yet and the Terra spend shown leaves it out: the stop says so, and the next run books it after its wait, before
it computes a budget. With no asks.jsonl record of the ask, the row books the design's largest worst cases
and the Terra part stops (whose tries they were is not known: needs a decision); so does an answers.jsonl that ends
with a partial row (run_testgen.py cannot resume it), and so does a charges.jsonl (any design's) or the design's
asks.jsonl that ends with a cut-off row, before it is read or appended to.
An unexpected error in a part stops that part, with its traceback in chain.log (the chain then exits 1).
chain, terra, claude and grade exit 1 when a part stopped (any STOP: a signal, a refusal, an outage, a failed
grading, an unexpected error) and 0 only when none did, so a script that chains them does not go on after a stop.
Stopping: SIGINT or SIGTERM (Ctrl-C, kill <pid>). The first starts nothing new; a running Terra ask finishes its
requests (their answers are recorded), and running Claude calls and gradings finish. The second kills the Claude
calls (SIGKILL to their process groups; not counted as tries, a rerun asks those suites again) and the grading
containers (a rerun grades on; a docker kill that fails or hangs past 120 s is logged and the containers may still
run, so a rerun waits for them; a docker ps that fails or does not answer within 60 s sends no docker kill and is
logged the same way, never as no containers). An error while the main thread acts on a signal is logged with its
traceback, and it watches on, so the chain still ends with its status in chain.log. The third kills the Claude calls
and exits at once; a running Terra ask, and a grading, go on in their containers (the next run checks that grading's
rows before it keeps them: grading.open.json above). Children run in their own sessions, so a Ctrl-C reaches only
this script. A rerun picks up where it stopped.
"""

import argparse
import ast
import fcntl
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "experiments" / "gen_designs"))
import run_testgen                                                     # noqa: E402
import step6_tasks                                                     # noqa: E402  freeze_paths, check_seed
from llm import worst_case_cost                                        # noqa: E402
import runner                                                          # noqa: E402  pops FABLE_API_KEY
from runner import (AUTH_RE, CLAUDE, LIMIT_KINDS, LIMIT_RE, MAX_OUTPUT, MODELS, PRICE_IN, PRICE_OUT,  # noqa: E402
                    SOLVER_CWD, clean_env)

STEP6 = REPO / "results" / "hard_ab" / "step6"
STEP7 = REPO / "results" / "hard_ab" / "step7"
TIERED = REPO / "results" / "hard_ab" / "tasks_tiered"
FROZEN = HERE / "FROZEN.md"
_ORDER = json.loads((HERE / "step5_order.json").read_text())["order"]
ORDER = [o["seed"] for o in _ORDER]                 # arms alternate: A, B, A, B, ...
ARM = {o["seed"]: o["arm"] for o in _ORDER}
TERRA_MODEL = "openai:gpt-6.1-terra"
SOLVERS = ("terra", "opus", "fable")
SAMPLES = {"terra": 8, "opus": 4, "fable": 4}
EFFORT, PROMPT_VERSION = "medium", "ts3"
TERRA_JOBS, TERRA_TRIES = 4, 3                      # one ask and at most 2 more for a failed request
TERRA_ALLOCATION = 14.19                            # DEVIATIONS entry 9: 128 Terra suites (guard dollars, 2x list)
SOLVE_TIMEOUT, CLAUDE_TRIES, SLOTS = 40 * 60, 2, 3
MAX_TOKENS_ENV = "128000"
LIMIT_WAIT, MAX_LIMIT_WAITS = 30 * 60, 16
GRADE_JOBS, REGRADE_JOBS = 6, 4
OPEN_MARK = "grading.open.json"                     # in a grade dir while a grading's rows have not passed a check
SOLVER_FILES = (
    # the grader: run_testgen.py and every scripts/ module it imports (the grading container mounts scripts/)
    "scripts/run_testgen.py", "scripts/testgen.py", "scripts/llm.py", "scripts/build_tasks.py", "scripts/holes.py",
    "scripts/grade.py", "scripts/inject.py", "scripts/sim.py", "scripts/diffcheck.py",
    # this script, what it imports (prices, model ids, limit patterns, the per-design checks) and the design order
    "experiments/hard_ab/step7_solve.py", "experiments/gen_designs/runner.py", "experiments/hard_ab/step6_tasks.py",
    "experiments/hard_ab/bugs.py", "experiments/hard_ab/step6_killrates.py", "scripts/inject_subtle.py",
    "experiments/hard_ab/step5_order.json",
    # the analysis and what it imports
    "experiments/hard_ab/report.py", "experiments/hard_ab/step5_summary.py", "experiments/hard_ab/certify.py",
    "experiments/hard_ab/witness.py")
LOG_LOCK, GRADE_LOCK, PREFLIGHT_LOCK = threading.Lock(), threading.Lock(), threading.Lock()
OPTS = {"past_projection": False}                   # --past-projection
STOP = {}                                           # part -> reason; a stopped part starts nothing new
SIGNALS = []                                        # signals received (on_signal only appends to it)
CHILDREN, CHILD_LOCK, KILLED = {}, threading.Lock(), set()     # pid: (Popen, kind); pids the second signal killed
HANDLED = [0]                                       # signals watch() has acted on
LOCK_FILE = None
CONTAINER_POLL = 30                                 # seconds between checks for an earlier run's containers
ASK_HEAD = re.compile(r"^# \S+ \$ (caffeinate -i -s )?docker run .*$", re.M)   # the line before each ask in ask.log


class Stop(Exception):
    pass


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(msg):
    line = f"{now()} {msg}"
    with LOG_LOCK:
        STEP7.mkdir(parents=True, exist_ok=True)
        with open(STEP7 / "chain.log", "a") as f:
            f.write(line + "\n")
        print(line, flush=True)


def rel(p):
    return str(Path(p).resolve().relative_to(REPO.resolve()))


def read_json(p):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else None


def read_rows(p):
    p = Path(p)
    out = []
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def append_row(p, row):
    with open(p, "a") as f:
        f.write(json.dumps(row) + "\n")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def write_atomic(p, text):
    """The whole file or nothing: a temp file in the same folder, then a rename."""
    p = Path(p)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, p)


def jsonl_whole(p):
    """False if the file ends with a partial row (a writer killed while it wrote one)."""
    p = Path(p)
    data = p.read_bytes() if p.exists() else b""
    if not data:
        return True
    if not data.endswith(b"\n"):
        return False
    try:
        json.loads(data.splitlines()[-1])
        return True
    except ValueError:
        return False


def ceil4(x):
    """Up to the next $0.0001 (a charge), past float noise."""
    return math.ceil(round(x * 1e4, 6)) / 1e4


def floor4(x):
    """Down to the $0.0001 (a budget), past float noise."""
    return math.floor(round(x * 1e4, 6)) / 1e4


def stopping():
    return bool(SIGNALS)


def on_signal(signum, frame):
    """Only records the signal (the main thread acts on it, watch()), except the third: kill the Claude calls and exit
    at once. A Terra ask is never killed: its container goes on and records the answers it paid for. No lock here (the
    main thread may hold CHILD_LOCK)."""
    SIGNALS.append(signum)
    if len(SIGNALS) >= 3:
        try:
            kids = [pid for pid, (_, kind) in list(CHILDREN.items()) if kind == "claude"]
        except Exception:
            kids = []
        for pid in kids:                             # each alone: a call that already ended must not spare the rest
            try:
                os.killpg(pid, signal.SIGKILL)
            except Exception:
                pass
        os.write(2, b"third signal: Claude calls killed; exiting at once (a running Terra ask or grading goes on in "
                    b"its container)\n")
        os._exit(130)


def start_child(cmd, kind, **kw):
    """Popen in its own session, registered for the second signal (kill_children). After a signal nothing new
    starts: checked under CHILD_LOCK, so a child that starts as a signal comes is still seen."""
    with CHILD_LOCK:
        if stopping():
            raise Stop("stopped by a signal")
        p = subprocess.Popen(cmd, start_new_session=True, **kw)
        CHILDREN[p.pid] = (p, kind)
    return p


def end_child(p):
    """Unregister a finished child; True if the second signal killed it."""
    with CHILD_LOCK:
        CHILDREN.pop(p.pid, None)
    return p.pid in KILLED


def run_logged(cmd, logf, kind):
    """Run cmd from the repository root, output appended to the open file logf; its exit code."""
    p = start_child(cmd, kind, cwd=REPO, stdout=logf, stderr=subprocess.STDOUT)
    try:
        return p.wait()
    finally:
        end_child(p)


def containers(label):
    """Running containers with this label; None if Docker does not answer."""
    try:
        p = subprocess.run(["docker", "ps", "-q", "--filter", f"label={label}"], capture_output=True, text=True,
                           timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.split() if p.returncode == 0 else None


def clients(label):
    """Processes whose command line carries --label <label> (a docker run client, or its caffeinate)."""
    p = subprocess.run(["pgrep", "-f", "--", f"--label {label}( |$)"], capture_output=True, text=True)
    return p.stdout.split()


def wait_no_containers(label, part, what):
    """Wait while containers with this label, or docker run clients for one, run (an earlier run's)."""
    said = False
    while True:
        ids = containers(label)
        if ids is None:
            raise Stop(f"Docker did not answer before {what}")
        procs = clients(label)
        if not ids and not procs:
            return
        if not said:
            log(f"{part}: {len(ids)} container(s) and {len(procs)} docker client process(es) labelled {label} still "
                f"run (left by an earlier run?); waiting before {what}")
            said = True
        for _ in range(CONTAINER_POLL):
            if stopping() or part in STOP:
                raise Stop(STOP.get(part, "stopped by a signal"))
            time.sleep(1)


def docker_kill(ids):
    """docker kill the grading containers. A failure (Docker hangs or is gone) is logged, never raised: the main thread
    must keep watching. A container left running holds the next grading back (wait_no_containers)."""
    try:
        p = subprocess.run(["docker", "kill", *ids], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        log(f"docker kill {' '.join(ids)} failed: {type(e).__name__}: {e}; those grading containers may still run (a "
            f"rerun waits for them)")
        return
    if p.returncode != 0:
        log(f"docker kill {' '.join(ids)} exited {p.returncode}: {p.stderr.strip()[-500:]}; those grading containers "
            f"may still run (a rerun waits for them)")


def kill_children():
    """The second signal: Claude calls (SIGKILL to their process groups) and the grading containers; never a Terra
    ask."""
    with CHILD_LOCK:
        kids = [(p, kind) for p, kind in CHILDREN.values() if kind == "claude"]
        KILLED.update(p.pid for p, _ in kids)
    for p, _ in kids:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
    ids = containers("hard_ab=step7_grade")
    if ids:
        docker_kill(ids)
    return ids                                       # None: Docker did not answer docker ps (nothing killed)


def unit_ids(seed, solver):
    return [f"{seed}#{k}" for k in range(SAMPLES[solver])]


def parses(code):
    try:
        ast.parse(code or "")
        return True
    except (SyntaxError, ValueError):
        return False


# ---- frozen files ----
def frozen_sections():
    """[(title, {path: sha256})], FROZEN.md's sections in order."""
    secs = [("", {})]
    for line in FROZEN.read_text().splitlines():
        if line.startswith("## "):
            secs.append((line[3:].strip(), {}))
            continue
        m = re.match(r"\| `([^`]+)` \| `([0-9a-f]{64})` \|", line)
        if m:
            secs[-1][1][m.group(1)] = m.group(2)
    return secs


def frozen_hashes():
    """{path: sha256}, the latest FROZEN.md section listing each path."""
    out = {}
    for _, files in frozen_sections():
        out.update(files)
    return out


def frozen_problems(paths):
    """Each file under paths must have its latest FROZEN.md hash, and every file that the latest section listing
    anything under a path lists must still exist."""
    secs = frozen_sections()
    fh = {}
    for _, files in secs:
        fh.update(files)
    probs = []
    for p in paths:
        def under(k, p=p):
            return k == p or k.startswith(p.rstrip("/") + "/")
        listing = [files for _, files in secs if any(under(k) for k in files)]
        if listing:
            probs += [f"{k}: missing (FROZEN.md lists it)" for k in sorted(listing[-1])
                      if under(k) and not (REPO / k).is_file()]
        ap = REPO / p
        if ap.is_file():
            files = [ap]
        elif ap.is_dir():
            files = sorted(f for f in ap.rglob("*") if f.is_file()
                           and not {"__pycache__", ".DS_Store"} & set(f.relative_to(ap).parts))
        else:
            if not listing:
                probs.append(f"{p}: missing")
            continue
        for f in files:
            r = rel(f)
            if r not in fh:
                probs.append(f"{r}: not in FROZEN.md")
            elif fh[r] != sha(f):
                probs.append(f"{r}: changed since FROZEN.md hashed it")
    return probs


def preflight(seed):
    """Why no solver call or grading may go out for this design now, or [] if one may. One at a time:
    step6_tasks.prompt_task changes the working directory."""
    with PREFLIGHT_LOCK:
        probs = frozen_problems(SOLVER_FILES)
        if not (STEP6 / seed / "frozen_bugs.json").exists():
            return probs + [f"{seed}: no frozen bug sets (step6_tasks.py build)"]
        probs += frozen_problems(step6_tasks.freeze_paths(seed))
        probs += [f"{seed}: {p}" for p in step6_tasks.check_seed(seed)]
        return probs


def check_prompt(prompt, where):
    if run_testgen.TIMING_TS3 not in prompt:
        raise Stop(f"{where}: the prompt lacks run_testgen.TIMING_TS3 (prompt version is not ts3)")


def host_config(seed, solver):
    return {"mode": "suite", "tasks": str(REPO / "tasks_gen" / seed), "seeds": seed, "samples": SAMPLES[solver],
            "prompt_version": PROMPT_VERSION}


def units(seed, solver):
    us = run_testgen.pick_units(host_config(seed, solver))
    assert [u[0] for u in us] == unit_ids(seed, solver), us
    return us


# ---- Terra ----
def terra_dir(seed):
    runs = sorted((STEP7 / seed / "terra").glob("testgen_*"))
    if len(runs) > 1:
        raise Stop(f"{seed}: more than one Terra run dir: {[r.name for r in runs]}")
    return runs[0] if runs else None


def terra_charges():
    """Rows booked for asks that ended before their last line (see the docstring), every design's."""
    return [r for p in sorted(STEP7.glob("*/terra/charges.jsonl")) for r in read_rows(p)]


def ask_blocks(logf):
    """The text of each ask in ask.log, in order: from the line terra_design writes before it to the next one."""
    if not logf.exists():
        return []
    text = logf.read_text(errors="replace")
    starts = [m.start() for m in ASK_HEAD.finditer(text)]
    return [text[a:b] for a, b in zip(starts, starts[1:] + [len(text)])]


def book_unfinished(seed, worst):
    """One charges.jsonl row for each ask in ask.log that started asking ("N to ask, ") and never printed its last
    line ("answers in "): the suites it may have had in flight (the docstring) and the sum of their worst cases. Only
    while no ask of this design runs (after wait_no_containers, also after the ask's end). Returns the cost booked
    now. First, every design's charges.jsonl and this design's asks.jsonl must end with a whole row: read_rows skips a
    cut-off one, and a row appended after it would be lost too."""
    out = STEP7 / seed / "terra"
    cut = [rel(p) for p in [*sorted(STEP7.glob("*/terra/charges.jsonl")), out / "asks.jsonl"] if not jsonl_whole(p)]
    if cut:
        raise Stop(f"{seed}: {cut} end(s) with a cut-off row (a write cut short), so the Terra charges or asks it "
                   f"held are not known: not booking or asking, needs a decision")
    booked = {r.get("ask") for r in read_rows(out / "charges.jsonl")}
    asks = {r["ask"]: r for r in read_rows(out / "asks.jsonl")}
    d = terra_dir(seed)
    rows = read_rows(d / "answers.jsonl") if d else []
    tot = 0.0
    for k, text in enumerate(ask_blocks(out / "ask.log")):
        m = re.search(r"^(\d+) to ask, ", text, re.M)
        if k in booked or not m or "answers in " in text:
            continue
        n_ask, a = int(m.group(1)), asks.get(k)
        if a is not None and len(a["todo"]) == n_ask:
            end = asks[k + 1]["rows_before"] if k + 1 in asks else len(rows)
            mine = rows[a["rows_before"]:end]                # the rows this ask wrote
            got = {r["task_id"] for r in mine}
            suites = [u for u in a["todo"][:len(mine) + TERRA_JOBS] if u not in got]
            n, cost = len(suites), ceil4(sum(worst[u] for u in suites))
            what = f"may have had {suites} in flight"
        else:                                        # no record of what it asked: the design's largest worst cases
            n = min(n_ask, TERRA_JOBS)
            suites, cost = None, ceil4(sum(sorted(worst.values(), reverse=True)[:n]))
            what = f"may have had up to {n} requests in flight (asks.jsonl does not say which suites)"
        append_row(out / "charges.jsonl", {"at": now(), "ask": k, "cost": cost, "requests": n, "suites": suites,
                                           "reason": f"ask {k} in ask.log started {n_ask} requests and never "
                                                     f"printed its last line: it {what}, billed with no answer row"})
        log(f"{seed}: Terra ask {k} in ask.log ended before its last line: ${cost:.4f} booked as possibly billed"
            + (f" ({n} suites, a try each)" if suites is not None else " (which suites is not known)"))
        tot += cost
    return tot


def terra_spent(exclude=None):
    """Every Terra run's answers.jsonl costs but exclude's (that ask counts its own), plus every booked charge."""
    tot = sum(r["cost"] for r in terra_charges())
    for d in STEP7.glob("*/terra/testgen_*"):
        if exclude is None or d.resolve() != Path(exclude).resolve():
            tot += sum(r.get("cost", 0) for r in read_rows(d / "answers.jsonl"))
    return tot


def terra_state(seed):
    """{suite id: {"answered", "failed", "in_flight"}}: failed requests (error rows) and requests an ask that ended
    early may have had in flight (charges.jsonl's suites); each is a try."""
    d = terra_dir(seed)
    st = {u: {"answered": False, "failed": 0, "in_flight": 0} for u in unit_ids(seed, "terra")}
    for r in read_rows(d / "answers.jsonl") if d else []:
        if r["task_id"] in st:
            if r["status"] == "error":
                st[r["task_id"]]["failed"] += 1
            else:
                st[r["task_id"]]["answered"] = True
    for c in read_rows(STEP7 / seed / "terra" / "charges.jsonl"):
        for u in c.get("suites") or []:
            if u in st:
                st[u]["in_flight"] += 1
    return st


def tries(s):
    return s["failed"] + s["in_flight"]


def terra_worst_each(seed):
    """{suite id: worst case of one request}; every prompt is checked for TIMING_TS3."""
    cfg = {**host_config(seed, "terra"), "max_output": MAX_OUTPUT}
    out = {}
    for u in units(seed, "terra"):
        prompt = run_testgen.build_prompt(u, cfg)[1]
        check_prompt(prompt, f"{seed} Terra {u[0]}")
        out[u[0]] = worst_case_cost(run_testgen.SYSTEM, prompt, PRICE_IN, PRICE_OUT, MAX_OUTPUT)
    return out


def terra_worst(seed):
    return sum(terra_worst_each(seed).values())


def design_spent(seed):
    d = terra_dir(seed)
    return ((sum(r.get("cost", 0) for r in read_rows(d / "answers.jsonl")) if d else 0.0)
            + sum(r["cost"] for r in read_rows(STEP7 / seed / "terra" / "charges.jsonl")))


def terra_projection():
    """(projected total, mean per suite, final designs): the spend so far plus the mean spend per suite of the final
    designs times the suites of the designs not final. None before 2 designs are final."""
    fin = [s for s in ORDER if (STEP7 / s / "terra" / "final.json").exists()]
    if len(fin) < 2:
        return None
    mean = sum(design_spent(s) for s in fin) / (SAMPLES["terra"] * len(fin))
    return terra_spent() + mean * SAMPLES["terra"] * (len(ORDER) - len(fin)), mean, len(fin)


def projection_check(seed, worst):
    """Before a design's first ask: not past TERRA_ALLOCATION's projection (no arm is ever run in part, so a Terra set
    that cannot be finished is money spent for nothing), unless --past-projection. The last request needs room for its
    worst case, not its mean cost (run_testgen.py reserves the worst case first): the projection less one mean suite
    plus the largest request worst case over every design not yet final (this one included; whichever request is
    last) must fit too."""
    p = terra_projection()
    if p is None:
        return
    big = max([max(worst.values())] + [max(terra_worst_each(s).values()) for s in ORDER
                                       if s != seed and not (STEP7 / s / "terra" / "final.json").exists()])
    need = p[0] - p[1] + big
    msg = (f"Terra projection ${p[0]:.2f} for all {len(ORDER)} designs (${p[1]:.4f} per suite over {p[2]} final "
           f"designs; ${need:.2f} with the last request at the largest worst case of the designs not final, "
           f"${big:.4f}), allocation ${TERRA_ALLOCATION}")
    log(f"{seed}: {msg}")
    if max(p[0], need) > TERRA_ALLOCATION:
        if not OPTS["past_projection"]:
            raise Stop(f"{seed}: {msg}: not starting this design (the arms need every Terra suite); "
                       f"--past-projection goes on")
        log(f"{seed}: past the projection; going on (--past-projection)")


def terra_design(seed):
    """Ask the design's Terra suites until each is answered or has had its tries; write terra/final.json."""
    out = STEP7 / seed / "terra"
    out.mkdir(parents=True, exist_ok=True)
    logf = out / "ask.log"
    while True:
        wait_no_containers("hard_ab=step7_terra", "terra", f"{seed}'s Terra ask")
        worst = terra_worst_each(seed)               # every prompt carries TIMING_TS3
        book_unfinished(seed, worst)                 # an earlier ask of this design that ended early
        st = terra_state(seed)
        todo = [u for u, s in st.items() if not s["answered"]]
        if not todo:
            break
        if any(c.get("suites") is None for c in read_rows(out / "charges.jsonl")):
            raise Stop(f"{seed}: an ask that ended early left no asks.jsonl record, so which suites it had in flight "
                       f"(a try each) is not known: needs a decision")
        used = [u for u in todo if tries(st[u]) >= TERRA_TRIES]
        if used:
            left = [u for u in todo if tries(st[u]) < TERRA_TRIES]
            if left:
                raise Stop(f"{seed}: Terra: {used} had their {TERRA_TRIES} tries and {left} did not; a resume asks "
                           f"every unanswered suite, so it would ask {used} again: not final, needs a decision")
            maybe = [u for u in used if st[u]["in_flight"]]
            if maybe:                                # PREREG counts failed requests; these may never have gone out
                raise Stop(f"{seed}: Terra: {maybe} reached {TERRA_TRIES} tries only by counting requests that an ask "
                           f"which ended early may have had in flight (charges.jsonl); not asked again and not final "
                           f"as no answer: needs a decision")
            break                                    # every unanswered suite had its tries: no answer
        if "terra" in STOP:
            raise Stop(STOP["terra"])
        d = terra_dir(seed)
        if d is None:
            projection_check(seed, worst)
        probs = preflight(seed)
        if probs:
            raise Stop(f"{seed}: preflight: " + "; ".join(probs[:6]))
        if d is not None and not jsonl_whole(d / "answers.jsonl"):
            raise Stop(f"{rel(d)}/answers.jsonl ends with a partial row (an ask killed while it wrote one), which "
                       f"run_testgen.py cannot resume: needs a decision")
        budget = floor4(TERRA_ALLOCATION - terra_spent(exclude=d))
        if budget <= 0:
            raise Stop(f"Terra allocation used up (${terra_spent():.4f} spent of ${TERRA_ALLOCATION})")
        if d is None:
            args = ["ask", "--model", TERRA_MODEL, "--effort", EFFORT, "--mode", "suite", "--prompt-version",
                    PROMPT_VERSION, "--samples", str(SAMPLES["terra"]), "--seeds", seed, "--tasks",
                    f"/work/tasks_gen/{seed}", "--results-dir", f"/work/{rel(out)}", "--price-in", str(PRICE_IN),
                    "--price-out", str(PRICE_OUT), "--max-output", str(MAX_OUTPUT)]
        else:
            args = ["ask", "--resume", f"/work/{rel(d)}"]
        cmd = ["caffeinate", "-i", "-s", "docker", "run", "--rm", "--env-file", str(REPO / ".env"), "--label",
               "hard_ab=step7_terra",
               "-v", f"{REPO}:/work:ro", "-v", f"{out}:/work/{rel(out)}", "-w", "/work", "rtl-env",
               "python3", "scripts/run_testgen.py", *args, "--budget", str(budget), "--jobs", str(TERRA_JOBS),
               "--yes"]
        before = len(read_rows(d / "answers.jsonl")) if d else 0
        append_row(out / "asks.jsonl", {"ask": len(ask_blocks(logf)), "at": now(), "todo": todo,
                                        "rows_before": before})
        log(f"{seed}: Terra {'ask' if d is None else 'resume'}: {len(todo)} suites"
            + (f" (tries so far: {dict(sorted(Counter(tries(st[u]) for u in todo).items()))})" if d else "")
            + f", budget ${budget:.4f} (all step 7 Terra runs: ${terra_spent():.4f} of ${TERRA_ALLOCATION})")
        start = logf.stat().st_size if logf.exists() else 0
        with open(logf, "a") as f:
            f.write(f"\n# {now()} $ {' '.join(cmd)}\n")
            f.flush()
            rc = run_logged(cmd, f, "terra")
        with open(logf, errors="replace") as f:
            f.seek(start)
            new = f.read()
        # this ask, if it ended early; only once its container ended too (its client, or caffeinate, can exit first):
        # if the wait stops, the next run's loop top books it after its own wait
        try:
            wait_no_containers("hard_ab=step7_terra", "terra", f"booking {seed}'s Terra ask that ended")
        except Stop as e:
            raise Stop(f"{e}; {seed}'s Terra ask that just ended, if it ended before its last line, is not booked yet "
                       f"(charges.jsonl; the Terra spend shown leaves it out): the next run books it after its "
                       f"wait") from None
        book_unfinished(seed, worst)
        d = terra_dir(seed)
        if d is None:
            raise Stop(f"{seed}: Terra ask made no run dir (exit {rc}); see {rel(logf)}")
        cfg = read_json(d / "config.json") or {}
        if cfg.get("prompt_version") != PROMPT_VERSION or cfg.get("model") != TERRA_MODEL:
            raise Stop(f"{seed}: {rel(d)}/config.json is not {TERRA_MODEL} with prompt {PROMPT_VERSION}")
        m = re.search(r"^STOPPED: (.*)$", new, re.M)
        if m:
            if m.group(1).startswith("budget:"):     # llm.Budget.why_not: the guard refused a reservation
                raise Stop(f"{seed}: the Terra spend guard refused a request: {m.group(1)[:300]}")
            raise Stop(f"{seed}: the Terra ask stopped early ({m.group(1)[:200]}); the design is not final and a "
                       f"rerun resumes it")
        if rc != 0:
            raise Stop(f"{seed}: Terra ask exited {rc}; see {rel(logf)}")
        if terra_state(seed) == st:
            raise Stop(f"{seed}: a Terra ask ended with nothing recorded; not asking again")
        mine = read_rows(d / "answers.jsonl")[before:]
        # 1-2 suites: run_testgen.py never says STOPPED. Only an ask whose new rows are all errors stops; one that
        # also wrote answers goes on, and the loop asks its failed suites again at once (the docstring)
        if mine and all(r.get("status") == "error" for r in mine):
            raise Stop(f"{seed}: every request of the Terra ask failed ({len(mine)}; an API outage?); not asking "
                       f"again at once: the design is not final and a rerun resumes it")
    st = terra_state(seed)
    final = {"seed": seed, "solver": "terra", "run": rel(terra_dir(seed)), "at": now(),
             "suites": {u: {"answered": s["answered"], "failed_tries": s["failed"], "maybe_in_flight": s["in_flight"]}
                        for u, s in st.items()}}
    write_atomic(out / "final.json", json.dumps(final, indent=1) + "\n")
    missing = [u for u, s in st.items() if not s["answered"]]
    log(f"{seed}: Terra final: {len(st) - len(missing)} of {len(st)} answered; spent ${terra_spent():.4f} of "
        f"${TERRA_ALLOCATION}")
    if missing:
        raise Stop(f"{seed}: Terra suites with no answer after their tries: {missing}")


def terra_part():
    try:
        for seed in ORDER:
            if not (STEP7 / seed / "terra" / "final.json").exists():
                terra_design(seed)
        log("Terra: every design final")
    except Stop as e:
        STOP["terra"] = str(e)
        log(f"Terra STOPPED: {e}")
    except Exception as e:                           # a bug must not end the part silently
        STOP["terra"] = f"unexpected error: {type(e).__name__}: {e}"
        log(f"Terra STOPPED: unexpected error:\n{traceback.format_exc()}")


# ---- Claude ----
def claude_dir(seed, solver):
    return STEP7 / seed / solver / "run"


def claude_config(seed, solver):
    return {"model": f"claude-code:{MODELS[solver]}", "effort": EFFORT, "mode": "suite",
            "prompt_version": PROMPT_VERSION, "started": now(), "tasks": f"/work/tasks_gen/{seed}", "seeds": seed,
            "per_seed": 5, "samples": SAMPLES[solver], "max_output": None, "price_in": 0.0, "price_out": 0.0,
            "budget": 0.0, "via": "claude -p (stream-json, all turns joined, CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000)"}


def claude_order():
    """(seed, solver, k): rounds, then designs in ORDER (arms alternate), the two models alternating first."""
    out = []
    for k in range(SAMPLES["opus"]):
        for seed in ORDER:
            for solver in (("opus", "fable") if k % 2 == 0 else ("fable", "opus")):
                out.append((seed, solver, k))
    return out


def solver_cmd(solver):
    return ["caffeinate", "-i", CLAUDE, "-p", "--model", MODELS[solver], "--effort", EFFORT,
            "--restricted", "--tools", "", "--system-prompt", run_testgen.SYSTEM,
            "--settings", '{"autoMemoryEnabled": false}', "--permission-mode", "dontAsk", "--strict-mcp-config",
            "--disable-slash-commands", "--no-session-persistence", "--output-format", "stream-json", "--verbose"]


def stitch(texts):
    """nov15's join: after an output-limit stop the model reopens the code fence it was inside; drop that reopened
    fence so the code joins back into one block, and close a block the answer ended inside."""
    acc = ""
    for t in texts:
        if acc.count("```") % 2 == 1:
            t = re.sub(r"^\s*```(?:python|py)?[ \t]*\n", "", t, count=1)
        acc += t
    if acc.count("```") % 2 == 1:
        acc += "\n```"
    return acc


KILL_SIGNALS = (signal.SIGHUP, signal.SIGINT, signal.SIGKILL, signal.SIGTERM)   # an outside kill, not a crash


def rc_note(rc):
    """'rc -6, SIGABRT', or 'rc 143 (128 + SIGTERM)' (a wrapper's exit code), or 'rc 1'."""
    try:
        if rc < 0:
            return f"rc {rc}, {signal.Signals(-rc).name}"
        if rc > 128:
            return f"rc {rc} (128 + {signal.Signals(rc - 128).name})"
    except ValueError:
        pass
    return f"rc {rc}"


def clip(s, n=300):
    """At most n characters, both ends kept: a diagnostic's start and the CLI's last line."""
    if len(s) <= n:
        return s
    head = n // 4
    return s[:head] + " [...] " + s[-(n - head - 7):]


def claude_once(solver, prompt, base):
    """One claude -p call. Files: base.prompt.txt, .jsonl (stream), .err.txt, .answer.txt. Returns a record."""
    base.with_suffix(".prompt.txt").write_text(prompt)
    env = {**clean_env(False), "CLAUDE_CODE_MAX_OUTPUT_TOKENS": MAX_TOKENS_ENV}
    if any(k in env for k in ("ANTHROPIC_API_KEY", "FABLE_API_KEY")):
        raise Stop("an API key reached the solver environment")
    t0, timed_out = time.time(), False
    p = start_child(solver_cmd(solver), "claude", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True, cwd=SOLVER_CWD, env=env)
    try:
        raw, err = p.communicate(prompt, timeout=SOLVE_TIMEOUT)
        rc = p.returncode
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        raw, err = p.communicate()                   # keep what the CLI wrote on stderr before the hang
        err, rc, timed_out = "\n".join(x for x in ((err or "").rstrip(), "timed out") if x), -1, True
    finally:
        killed = end_child(p)
    raw, err = raw or "", err or ""
    base.with_suffix(".jsonl").write_text(raw)
    if err:
        base.with_suffix(".err.txt").write_text(err)
    texts, stops, final, other, model_wrote = [], [], {}, [], False
    for line in raw.splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            d = None
        if not isinstance(d, dict):
            other.append(line)                       # not the stream: something the CLI printed
            continue
        if d.get("type") == "assistant":
            msg = d.get("message") or {}
            if msg.get("model") != "<synthetic>" and not d.get("is_api_error_message"):
                model_wrote = True                   # a model turn, not the CLI's API error message
            texts += [c.get("text", "") for c in msg.get("content") or []
                      if isinstance(c, dict) and c.get("type") == "text"]
            if msg.get("stop_reason"):
                stops.append(msg["stop_reason"])
        elif d.get("type") == "result":
            final = d
        elif d.get("type") not in ("user", "system"):
            other.append(line)                       # an error event, say; never the model's text
    joined = stitch(texts)
    base.with_suffix(".answer.txt").write_text(joined)
    mu = final.get("modelUsage") or {}
    outs = {re.sub(r"\[[^\]]*\]$", "", k): v.get("outputTokens", 0) for k, v in mu.items()}
    turns = final.get("num_turns", 1) or 1
    ok = rc == 0 and bool(final) and not final.get("is_error") and final.get("subtype") == "success"
    rec = {"minutes": round((time.time() - t0) / 60, 1), "rc": rc, "timed_out": timed_out, "ok": ok,
           "input_tokens": sum(v.get("inputTokens", 0) + v.get("cacheReadInputTokens", 0)
                               + v.get("cacheCreationInputTokens", 0) for v in mu.values()),
           "output_tokens": sum(outs.values()), "models": outs, "turns": turns,
           "cut_off": turns > 1 or "max_tokens" in stops or final.get("stop_reason") == "max_tokens",
           "api_error": final.get("api_error"), "api_error_status": final.get("api_error_status")}
    answer_line = final.get("subtype") == "success" and not final.get("is_error")    # its result is the answer
    msg = (final.get("result") or "") if not ok and not answer_line else ""
    tail = "\n".join(other)[-2000:] if not final else ""
    text = f"{msg}\n{final.get('subtype', '')}\n{err[-3000:]}\n{tail}"         # never the model's own text
    # killed by a kill signal this script did not send (a logout or shutdown, a pkill, a memory kill): the call died
    # with no result line; not the model's failure, not a try (unit() stops the part unless the script is stopping).
    # A crash signal (SIGABRT, SIGSEGV, SIGBUS: the CLI failed by itself) is a nonzero exit: a failed try.
    signalled = rc in {-s for s in KILL_SIGNALS} | {128 + s for s in KILL_SIGNALS}
    rec["external_kill"] = not killed and not ok and not timed_out and not final and signalled
    rec["killed"] = (killed or rec["external_kill"]) and not ok   # by the second signal: not a try
    rec["limited"] = (not ok) and not timed_out and not rec["killed"] and (
        rec["api_error"] in LIMIT_KINDS or rec["api_error_status"] == 429 or bool(LIMIT_RE.search(text)))
    rec["auth"] = (not ok) and not timed_out and not rec["killed"] and not rec["limited"] and bool(AUTH_RE.search(text))
    rcn = "" if timed_out else rc_note(rc)           # a timed-out call's rc (-1) is this script's, not the CLI's
    head = (([f"killed by a signal this script did not send ({rcn})"] if rec["external_kill"] else
             [f"killed by a signal ({rcn})" if rcn else "killed by a signal"] if rec["killed"] else
             [rcn] if rc != 0 else []) + (["timed out"] if timed_out else []))
    rec["error"] = "" if ok else "; ".join(x for x in head + [clip(text.strip())] if x) or rc_note(rc)
    want = MODELS[solver]
    # the runner's model check: the named model did the work; another model only as a tiny helper
    if outs and outs.get(want, 0) == 0 and not rec["killed"]:
        rec.update(ok=False, fatal=True, error=f"model check failed: asked for {want}, the call used {sorted(outs)}")
    elif not (ok or timed_out or rec["killed"] or rec["limited"] or rec["auth"] or model_wrote or outs.get(want)):
        # no model wrote anything: an API or connection failure (or the CLI failed); not a try, the part stops
        rec.update(fatal=True, error=f"the named model wrote nothing (an API or connection failure?): {rec['error']}")
    else:
        mixed = {k: o for k, o in outs.items() if k != want and o > max(500, 0.02 * outs.get(want, 0))}
        if mixed:
            rec.update(ok=False, error=f"mixed models: {want} plus {mixed} (a fallback answered part of the call)")
    rec["code_parses"] = parses(run_testgen.extract(joined)) if rec["ok"] else None
    rec["result"] = joined
    return rec


class ClaudePart:
    def __init__(self, todo):
        self.q = deque(todo)
        self.lock = threading.Lock()
        self.pause_until = 0.0
        self.limit_waits = 0

    def stopped(self):
        return "claude" in STOP

    def stop(self, why, tb=None):
        with self.lock:
            STOP.setdefault("claude", why)
        log(f"Claude STOPPED: {why}" + (f"\n{tb}" if tb else ""))

    def wait_pause(self):
        while not self.stopped():
            left = self.pause_until - time.time()    # one read of the clock: a stall cannot make the sleep negative
            if left <= 0:
                return
            time.sleep(min(30, left + 1))

    def limit(self, name, err):
        with self.lock:
            if time.time() < self.pause_until:
                return
            over = self.limit_waits >= MAX_LIMIT_WAITS
            if not over:
                self.limit_waits += 1
                self.pause_until = time.time() + LIMIT_WAIT
        if over:
            self.stop(f"plan usage limit hit again after {MAX_LIMIT_WAITS} waits ({name})")
            return
        log(f"Claude: plan usage limit ({name}: {clip(err, 160)!r}); wait {self.limit_waits} of {MAX_LIMIT_WAITS}, "
            f"{LIMIT_WAIT // 60} minutes")

    def worker(self):
        while True:
            with self.lock:
                if self.stopped() or not self.q:
                    return
                u = self.q.popleft()
            try:
                self.wait_pause()
                if self.stopped():
                    return
                if self.unit(*u) == "limited":
                    with self.lock:
                        self.q.appendleft(u)
            except Stop as e:
                self.stop(str(e))
            except Exception as e:                   # a bug here must not leave the other slots running blind
                self.stop(f"{u}: {type(e).__name__}: {e}", traceback.format_exc())

    def unit(self, seed, solver, k):
        d = claude_dir(seed, solver)
        uid = f"{seed}#{k}"
        if any(r["task_id"] == uid for r in read_rows(d / "answers.jsonl")):
            return "done"
        calls = d / "calls"
        calls.mkdir(parents=True, exist_ok=True)
        with self.lock:
            if not (d / "config.json").exists():
                write_atomic(d / "config.json", json.dumps(claude_config(seed, solver), indent=2) + "\n")
        u = units(seed, solver)[k]
        meta, prompt = run_testgen.build_prompt(u, host_config(seed, solver))
        check_prompt(prompt, f"{seed} {solver} {uid}")
        tried = [c for c in read_rows(d / "calls.jsonl") if c["task_id"] == uid and c["counted"]]
        if tried and tried[-1].get("ok") and tried[-1].get("code_parses"):
            log(f"{seed} {solver} {uid}: answered by {tried[-1]['name']} (an earlier run's try); not asked again")
        while len(tried) < CLAUDE_TRIES and not (tried and tried[-1].get("ok") and tried[-1].get("code_parses")):
            self.wait_pause()                        # a limit hit in another slot holds a second try too
            if self.stopped():
                return "stopped"
            probs = preflight(seed)
            if probs:
                raise Stop(f"{seed}: preflight: " + "; ".join(probs[:6]))
            with self.lock:
                n = len(read_rows(d / "calls.jsonl")) + 1
                name = f"{n:03d}_{k}_try{len(tried) + 1}"
                append_row(d / "calls.jsonl", {"task_id": uid, "name": name, "start": now(), "counted": False,
                                               "placeholder": True})
            rec = claude_once(solver, prompt, calls / name)
            counted = not (rec["limited"] or rec.get("fatal") or rec["auth"] or rec["killed"])
            row = {k2: v for k2, v in rec.items() if k2 != "result"}
            with self.lock:
                append_row(d / "calls.jsonl", {"task_id": uid, "name": name, "end": now(), "counted": counted,
                                               **row})
            log(f"{seed} {solver} {uid} {name}: {'ok' if rec['ok'] else 'FAILED'} {rec['minutes']} min, "
                f"{rec['output_tokens']} out, turns {rec['turns']}, cut_off {rec['cut_off']}, parses "
                f"{rec['code_parses']}" + (f": {clip(rec['error'])}" if rec["error"] else ""))
            if rec["killed"]:
                if rec["external_kill"] and not stopping():
                    raise Stop(f"{seed} {solver} {name}: {clip(rec['error'])} (not a try: a rerun asks it again)")
                return "stopped"
            if rec.get("fatal") or rec["auth"]:
                raise Stop(f"{seed} {solver} {name}: {clip(rec['error'])}")
            if rec["limited"]:
                self.limit(name, rec["error"])
                return "limited"
            tried.append({**row, "name": name, "counted": True})
        last_ok = next((c for c in reversed(tried) if c["ok"]), None)
        base = {"task_id": uid, "seed": meta["seed"], "task_type": "suite", "label": "suite",
                "prompt_task": u[1].name, "tries": len(tried)}
        if last_ok:
            answer = (calls / f"{last_ok['name']}.answer.txt").read_text()
            code = run_testgen.extract(answer)
            row = {**base, "status": "answered", "prompt_tokens": last_ok["input_tokens"],
                   "output_tokens": last_ok["output_tokens"], "answer": answer, "thinking": "", "code": code,
                   "cost": 0.0, "minutes": last_ok["minutes"], "turns": last_ok["turns"],
                   "cut_off": last_ok["cut_off"], "code_parses": parses(code), "call": last_ok["name"]}
        else:
            row = {**base, "status": "error", "cost": 0.0,
                   "reason": f"claude call failed: {clip(tried[-1]['error'])}" if tried else "no try"}
        with self.lock:
            append_row(d / "answers.jsonl", row)
        return "done"


def claude_final(seed, solver):
    d = claude_dir(seed, solver)
    got = {r["task_id"] for r in read_rows(d / "answers.jsonl")}
    return all(u in got for u in unit_ids(seed, solver))


def claude_part():
    try:
        claude_run()
    except Exception as e:                           # a bug must not end the part silently
        STOP["claude"] = f"unexpected error: {type(e).__name__}: {e}"
        log(f"Claude STOPPED: unexpected error:\n{traceback.format_exc()}")


def claude_run():
    if runner.FABLE_KEY is not None:
        STOP["claude"] = "FABLE_API_KEY is set: Claude runs only through claude -p on the plan"
        log(f"Claude STOPPED: {STOP['claude']}")
        return
    SOLVER_CWD.mkdir(parents=True, exist_ok=True)
    todo = [u for u in claude_order()
            if not any(r["task_id"] == f"{u[0]}#{u[2]}" for r in read_rows(claude_dir(u[0], u[1]) / "answers.jsonl"))]
    log(f"Claude: {len(todo)} suites to ask, {SLOTS} at a time")
    part = ClaudePart(todo)
    threads = [threading.Thread(target=part.worker) for _ in range(SLOTS)]
    for t in threads:
        t.start()
        time.sleep(5)
    for t in threads:
        t.join()
    for seed in ORDER:
        for solver in ("opus", "fable"):
            fp = STEP7 / seed / solver / "final.json"
            if claude_final(seed, solver) and not fp.exists():
                rs = {r["task_id"]: r for r in read_rows(claude_dir(seed, solver) / "answers.jsonl")}
                write_atomic(fp, json.dumps({"seed": seed, "solver": solver, "run": rel(claude_dir(seed, solver)),
                                             "at": now(), "suites": {u: {"answered": rs[u]["status"] == "answered",
                                                                         "tries": rs[u].get("tries")}
                                                                     for u in unit_ids(seed, solver)}}, indent=1)
                             + "\n")
    if "claude" in STOP:
        return
    open_cells = [f"{seed} {solver}" for seed in ORDER for solver in ("opus", "fable")
                  if not claude_final(seed, solver)]
    if open_cells:                                   # a suite lost on the way must not pass as final
        STOP.setdefault("claude", f"not final when the Claude part ended: {', '.join(open_cells[:6])}"
                                  + (f" and {len(open_cells) - 6} more" if len(open_cells) > 6 else ""))
        log(f"Claude STOPPED: {STOP['claude']}")
        return
    log("Claude: every suite final")


# ---- grading ----
def run_dir(seed, solver):
    return terra_dir(seed) if solver == "terra" else claude_dir(seed, solver)


def final_rows(seed, solver):
    """One answers row per suite: its answer, or its last failed try."""
    rows = read_rows(run_dir(seed, solver) / "answers.jsonl")
    out = {}
    for r in rows:
        if r["task_id"] in out and out[r["task_id"]]["status"] != "error":
            continue
        out[r["task_id"]] = r
    return [out[u] for u in unit_ids(seed, solver) if u in out]


def mutants_of(seed, which):
    return read_json(STEP6 / "current" / f"{seed}.json") if which == "current" else \
        read_json(STEP6 / seed / "mutants_tiered.json")


def tasks_of(seed, which):
    return f"/work/tasks_gen/{seed}" if which == "current" else f"/work/results/hard_ab/tasks_tiered/{seed}"


def image_id():
    """The rtl-env image's id, for grade.log."""
    try:
        p = subprocess.run(["docker", "image", "inspect", "rtl-env", "--format", "{{.Id}}"], capture_output=True,
                           text=True, timeout=60)
        return p.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def repair_tail(p):
    """A grading killed while it wrote its last row leaves a partial line that run_testgen.py cannot read: move it to
    <name>.partial.txt. That suite has no row, so the next grading grades it (not a regrade)."""
    p = Path(p)
    if jsonl_whole(p):
        return
    data = p.read_bytes()
    body = data[:-1] if data.endswith(b"\n") else data
    cut = body.rfind(b"\n") + 1
    with open(p.with_name(p.name + ".partial.txt"), "ab") as f:
        f.write(data[cut:].rstrip(b"\n") + b"\n")
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(data[:cut])
    os.replace(tmp, p)
    log(f"{rel(p)}: a partial last row (a grading killed while it wrote it) moved to {p.name}.partial.txt")


def grade_once(seed, solver, which, jobs):
    gd = STEP7 / seed / solver / f"grade_{which}"
    cmd = ["docker", "run", "--rm", "--network", "none", "--label", "hard_ab=step7_grade",
           "-v", f"{REPO}/scripts:/work/scripts:ro",
           "-v", f"{REPO}/tasks_gen/{seed}:/work/tasks_gen/{seed}:ro",
           "-v", f"{TIERED}/{seed}:/work/results/hard_ab/tasks_tiered/{seed}:ro",
           "-v", f"{gd}:/work/{rel(gd)}", "-w", "/work", "rtl-env",
           "python3", "scripts/run_testgen.py", "grade", rel(gd), "--jobs", str(jobs)]
    if "grade" in STOP:
        raise Stop(STOP["grade"])
    wait_no_containers("hard_ab=step7_grade", "grade", f"grading {rel(gd)}")
    settle_open(seed, gd)                            # an earlier grading's rows that no check has covered
    res = gd / "results.jsonl"
    repair_tail(res)                                 # only now: no grading of it runs
    probs = frozen_check(seed)                       # right before the docker run, after the wait
    if probs:
        raise Stop(f"{seed}: preflight before grading {rel(gd)}: " + "; ".join(probs[:6]))
    start = res.stat().st_size if res.exists() else 0
    write_atomic(gd / OPEN_MARK, json.dumps({"start": start, "at": now()}) + "\n")
    with open(gd / "grade.log", "a") as f:
        f.write(f"\n# {now()} image {image_id()} $ {' '.join(cmd)}\n")
        f.flush()
        try:
            rc = run_logged(cmd, f, "grade")
        except Stop:                                 # start_child refused (a signal came): nothing started
            (gd / OPEN_MARK).unlink()
            raise
    # its docker client can exit while its container grades on: check only once none runs (a Stop keeps the marker)
    wait_no_containers("hard_ab=step7_grade", "grade", f"the check after {rel(gd)}")
    probs = frozen_check(seed)                       # a file changed while it graded: its rows are not kept
    if probs:
        move_unchecked(gd, start, probs)
        raise Stop(f"{seed}: a frozen file changed while {rel(gd)} graded; the rows it wrote were moved to "
                   f"{res.name}.unfrozen.txt (a rerun grades those suites): " + "; ".join(probs[:6]))
    (gd / OPEN_MARK).unlink()
    return rc


def move_unchecked(gd, start, probs):
    """Move the rows past byte `start` of results.jsonl (one grading's, graded while a frozen file differed) to
    results.jsonl.unfrozen.txt. In this order, each step whole or not done, so a kill anywhere leaves the marker and
    the next run (settle_open) does it again: the marker records the failed check; the rows are appended to
    unfrozen.txt (again after such a kill: the audit copy may repeat); results.jsonl is cut back to its first start
    bytes; the marker goes."""
    res, mark = gd / "results.jsonl", gd / OPEN_MARK
    write_atomic(mark, json.dumps({"start": start, "failed": probs[:6], "at": now()}) + "\n")
    data = res.read_bytes() if res.exists() else b""
    if data[start:]:
        with open(res.with_name(res.name + ".unfrozen.txt"), "ab") as f:
            f.write(data[start:].rstrip(b"\n") + b"\n")
            f.flush()
            os.fsync(f.fileno())
        write_atomic(res, data[:start].decode())
    mark.unlink()
    return len(data[start:].splitlines())


def settle_open(seed, gd):
    """A grading.open.json left in gd: a grading whose check after it never ran or never finished (this script died
    mid-grading, or that check or its wait stopped, while the container may have graded on). Its rows (past `start`)
    have not been checked: wait until no grading container or client runs (a Stop keeps the marker), then check. If
    the check passes and the marker records no failed check, the rows are kept (logged) and the marker goes;
    otherwise they are moved aside (move_unchecked) and the grading part stops."""
    mark, res = gd / OPEN_MARK, gd / "results.jsonl"
    m = read_json(mark)
    if m is None:
        return
    wait_no_containers("hard_ab=step7_grade", "grade", f"checking the grading {rel(gd)} left open")
    start = m["start"]
    size = res.stat().st_size if res.exists() else 0
    if size < start:
        raise Stop(f"{rel(res)} is shorter ({size} bytes) than when the grading left open in {OPEN_MARK} started "
                   f"({start}); not grading over it (needs a look)")
    probs = m.get("failed") or frozen_check(seed)
    if probs:
        n = move_unchecked(gd, start, probs)
        raise Stop(f"{seed}: a grading of {rel(gd)} left open by an earlier run failed its frozen-file check (that "
                   f"grading's, or this one); its {n} rows still in results.jsonl were moved to "
                   f"{res.name}.unfrozen.txt (a rerun grades those suites): " + "; ".join(probs[:6]))
    mark.unlink()
    log(f"{rel(gd)}: a grading left open by an earlier run: its {size - start} bytes of rows (past byte {start}) "
        f"checked once no grading container ran; the frozen files match, kept")


def frozen_check(seed):
    """preflight(seed); a check that itself fails counts as a problem."""
    try:
        return preflight(seed)
    except Exception as e:
        return [f"the frozen-file check failed: {type(e).__name__}: {e}"]


def needs_regrade(r):
    reason = r.get("reason", "")
    return r.get("status") == "error" or "did not finish within" in reason or "timed out)" in reason


def grade_set(seed, solver, which):
    gd = STEP7 / seed / solver / f"grade_{which}"
    gd.mkdir(parents=True, exist_ok=True)
    rd = run_dir(seed, solver)
    cfg = {**read_json(rd / "config.json"), "tasks": tasks_of(seed, which)}
    answers = "".join(json.dumps(r) + "\n" for r in final_rows(seed, solver))
    mutants = json.dumps(mutants_of(seed, which), indent=1) + "\n"
    for name, text in (("config.json", json.dumps(cfg, indent=2) + "\n"), ("answers.jsonl", answers),
                       ("mutants.json", mutants)):
        p = gd / name
        if not p.exists():
            write_atomic(p, text)                    # whole or not at all, and never rewritten: a kill mid-write
        elif p.read_text() != text:                  # cannot leave a partial copy
            raise Stop(f"{rel(p)} differs from what this grading would write; not regrading over it")
    want = {r["task_id"] for r in final_rows(seed, solver) if r["status"] != "error"}
    if (gd / "regraded.json").exists():
        if {r["task_id"] for r in read_rows(gd / "results.jsonl")} >= want:
            return
        raise Stop(f"{rel(gd)}: regraded.json exists but suites are not graded")
    backup, mark = gd / "results.before_regrade.jsonl", gd / "regrading.json"
    if not backup.exists():                          # the first grading (a rerun after a stop grades on)
        rc = grade_once(seed, solver, which, GRADE_JOBS)
        got = {r["task_id"]: r for r in read_rows(gd / "results.jsonl")}
        if rc != 0 or not want <= set(got):
            raise Stop(f"{rel(gd)}: grading failed (exit {rc}, {len(want - set(got))} suites not graded)")
        bad = sorted(t for t, r in got.items() if needs_regrade(r))
        if bad:
            log(f"{seed} {solver} {which}: regrading {bad} alone at {REGRADE_JOBS} jobs")
            write_atomic(backup, (gd / "results.jsonl").read_text())
    else:                                            # an earlier run stopped before or during the regrade: it goes on
        bad = sorted(t for t, r in {r["task_id"]: r for r in read_rows(backup)}.items() if needs_regrade(r))
        log(f"{seed} {solver} {which}: the regrade of {bad} goes on at {REGRADE_JOBS} jobs")
    if bad and not mark.exists():                    # the first grading's rows less the regraded ones, from the backup
        kept = {r["task_id"]: r for r in read_rows(backup)}
        write_atomic(gd / "results.jsonl", "".join(json.dumps(r) + "\n" for t, r in kept.items() if t not in bad))
        write_atomic(mark, json.dumps({"regrading": bad, "at": now()}) + "\n")
    if bad:
        rc = grade_once(seed, solver, which, REGRADE_JOBS)
        got = {r["task_id"]: r for r in read_rows(gd / "results.jsonl")}
        if rc != 0 or not want <= set(got):
            raise Stop(f"{rel(gd)}: regrade failed (exit {rc})")
    write_atomic(gd / "regraded.json", json.dumps({"regraded": bad, "at": now()}) + "\n")


def golden_check(seed, solver):
    res = {w: {r["task_id"]: r for r in read_rows(STEP7 / seed / solver / f"grade_{w}" / "results.jsonl")}
           for w in ("current", "tiered")}
    keys = ("status", "tests", "golden_failed")
    diff = [{"task_id": t, "current": {k: res["current"][t].get(k) for k in keys},
             "tiered": {k: res["tiered"].get(t, {}).get(k) for k in keys}}
            for t in sorted(res["current"]) if any(res["current"][t].get(k) != res["tiered"].get(t, {}).get(k)
                                                   for k in keys)]
    out = {"seed": seed, "solver": solver, "suites": len(res["current"]), "mismatches": diff, "at": now()}
    write_atomic(STEP7 / seed / solver / "golden_check.json", json.dumps(out, indent=1) + "\n")
    return diff


def grade_pair(seed, solver):
    for which in ("current", "tiered"):              # before any check: rows an earlier run's grading left unchecked
        settle_open(seed, STEP7 / seed / solver / f"grade_{which}")
    probs = preflight(seed)
    if probs:
        raise Stop(f"{seed}: preflight before grading: " + "; ".join(probs[:6]))
    with GRADE_LOCK:
        for which in ("current", "tiered"):
            grade_set(seed, solver, which)
        diff = golden_check(seed, solver)
    log(f"{seed} {solver}: graded against both sets" + (f"; GOLDEN CHECK: {len(diff)} suites differ" if diff else ""))


def graded(seed, solver):
    return (STEP7 / seed / solver / "golden_check.json").exists()


def grade_part(wait_for_parts):
    """Grade each (design, solver) once its suites are final; with wait_for_parts, keep polling until the ask parts
    end."""
    try:
        grade_loop(wait_for_parts)
    except Stop as e:
        STOP["grade"] = str(e)
        log(f"grading STOPPED: {e}")
    except Exception as e:                           # a bug must not end the part silently
        STOP["grade"] = f"unexpected error: {type(e).__name__}: {e}"
        log(f"grading STOPPED: unexpected error:\n{traceback.format_exc()}")


def grade_loop(wait_for_parts):
    while True:
        did = False
        for seed in ORDER:
            for solver in SOLVERS:
                if "grade" in STOP:
                    return
                if (STEP7 / seed / solver / "final.json").exists() and not graded(seed, solver):
                    grade_pair(seed, solver)
                    did = True
        if did:
            continue
        if not wait_for_parts or not any(t.is_alive() for t in wait_for_parts):
            return
        for _ in range(60):
            if "grade" in STOP or not any(t.is_alive() for t in wait_for_parts):
                break
            time.sleep(1)


# ---- commands ----
def status_lines():
    L = [f"Terra spend ${terra_spent():.4f} of ${TERRA_ALLOCATION} (guard dollars)"]
    for seed in ORDER:
        cells = []
        for solver in SOLVERS:
            d = run_dir(seed, solver) if solver != "terra" or (STEP7 / seed / "terra").exists() else None
            rs = final_rows(seed, solver) if d is not None and d.exists() else []
            c = Counter(r["status"] for r in rs)
            g = "graded" if graded(seed, solver) else ("final" if (STEP7 / seed / solver / "final.json").exists()
                                                       else "")
            cells.append(f"{solver} {c.get('answered', 0)}/{SAMPLES[solver]}"
                         + (f" err {c['error']}" if c.get("error") else "") + (f" {g}" if g else ""))
        L.append(f"{seed:14} {ARM[seed]}  " + " | ".join(cells))
    p = terra_projection()
    if p:
        L.append(f"Terra projection ${p[0]:.2f} for all {len(ORDER)} designs (${p[1]:.4f} per suite over {p[2]} final "
                 f"designs) of ${TERRA_ALLOCATION}")
    if STOP:
        L.append(f"stopped: {STOP}")
    return L


def cmd_plan(a):
    tot = 0.0
    for seed in ORDER:
        probs = preflight(seed)
        w = terra_worst(seed) if (REPO / "tasks_gen" / seed).exists() else 0.0
        tot += w
        print(f"{seed:14} {ARM[seed]}  Terra worst case ${w:.2f} for {SAMPLES['terra']} suites; preflight: "
              + ("ok" if not probs else f"{len(probs)} problems: " + "; ".join(probs[:3])))
    print(f"Terra worst case over all designs ${tot:.2f}; allocation ${TERRA_ALLOCATION} (the guard reserves each "
          f"request's worst case, {TERRA_JOBS} at a time, and refuses past the allocation)")
    order = claude_order()
    print(f"Claude order ({len(order)} calls, {SLOTS} at a time): " + ", ".join(f"{s}/{m}#{k}" for s, m, k
                                                                               in order[:8]) + ", ...")


def take_lock():
    """One run of this script at a time (not plan or status), and the signal handlers."""
    global LOCK_FILE
    STEP7.mkdir(parents=True, exist_ok=True)
    LOCK_FILE = open(STEP7 / ".solve.lock", "a+")             # noqa: SIM115  held until this process exits
    try:
        fcntl.flock(LOCK_FILE, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("another step7_solve.py holds results/hard_ab/step7/.solve.lock: not starting a second one")
    for sg in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sg, on_signal)


def watch(threads):
    """The main thread: start the part threads and act on signals until they end."""
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        if len(SIGNALS) > HANDLED[0]:
            HANDLED[0] = handled = len(SIGNALS)
            try:
                name = signal.Signals(SIGNALS[-1]).name
                for part in ("terra", "claude", "grade"):
                    STOP.setdefault(part, f"stopped by {name}")
                if handled == 1:
                    log(f"{name}: stopping. Nothing new starts; a running Terra ask finishes its requests (their "
                        f"answers are paid for and recorded), and running Claude calls and gradings finish. A second "
                        f"signal kills the Claude calls (not counted as tries) and the gradings; a third exits at once "
                        f"(a Terra ask goes on in its container).")
                else:
                    ids = kill_children()
                    if ids is None:
                        what = ("Docker did not answer docker ps, so no docker kill was sent; grading containers may "
                                "still run (a rerun waits for them)")
                    else:
                        what = f"docker kill sent to the grading containers: {ids or 'none'}"
                    log(f"{name} (second): Claude calls killed; {what}; a running Terra ask still finishes")
            except Exception:                        # the main thread watches on: the chain still ends and logs it
                for part in ("terra", "claude", "grade"):
                    STOP.setdefault(part, "stopped by a signal")
                try:
                    log(f"error while acting on signal {handled} (every part stops; watching on):\n"
                        f"{traceback.format_exc()}")
                except Exception:
                    sys.stderr.write(traceback.format_exc())
        time.sleep(1)


def cmd_terra(a):
    if not a.yes:
        sys.exit("Terra is paid: run with --yes (plan shows the estimate)")
    OPTS["past_projection"] = a.past_projection
    take_lock()
    watch([threading.Thread(target=terra_part, name="terra")])
    print("\n".join(status_lines()))
    sys.exit(1 if STOP else 0)


def cmd_claude(a):
    take_lock()
    watch([threading.Thread(target=claude_part, name="claude")])
    print("\n".join(status_lines()))
    sys.exit(1 if STOP else 0)


def cmd_grade(a):
    take_lock()
    watch([threading.Thread(target=grade_part, args=(None,), name="grade")])
    print("\n".join(status_lines()))
    sys.exit(1 if STOP else 0)


def cmd_chain(a):
    if not a.yes:
        sys.exit("the chain asks Terra (paid): run with --yes (plan shows the estimate)")
    OPTS["past_projection"] = a.past_projection
    take_lock()
    log(f"chain start (pid {os.getpid()}): {len(ORDER)} designs; Terra ${terra_spent():.4f} of ${TERRA_ALLOCATION} "
        f"spent" + ("; --past-projection" if a.past_projection else ""))
    parts = [threading.Thread(target=terra_part, name="terra"), threading.Thread(target=claude_part, name="claude")]
    watch(parts + [threading.Thread(target=grade_part, args=(parts,), name="grade")])
    watch([threading.Thread(target=grade_part, args=(None,), name="grade_last")])
    log("chain end:\n" + "\n".join(status_lines()))
    sys.exit(1 if STOP else 0)


def cmd_status(a):
    print("\n".join(status_lines()))


def main():
    os.chdir(REPO)                                   # relative paths (step6_tasks.prompt_task) mean the repository root
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "status", "claude", "grade"):
        sub.add_parser(name)
    for name in ("terra", "chain"):
        sp = sub.add_parser(name)
        sp.add_argument("--yes", action="store_true")
        sp.add_argument("--past-projection", action="store_true",
                        help="start a design's Terra ask even if the projection passes TERRA_ALLOCATION")
    a = ap.parse_args()
    {"plan": cmd_plan, "status": cmd_status, "terra": cmd_terra, "claude": cmd_claude, "grade": cmd_grade,
     "chain": cmd_chain}[a.cmd](a)


if __name__ == "__main__":
    main()
