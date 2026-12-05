#!/usr/bin/env python3
"""hard_ab certificates (PREREG.md, Bug sets, "Certificates (S2, paid)"): a non-Claude model writes its own witness.

The certifier gets spec.md, the module header and skeleton (as suites get them) and the auditor's effect text, never
RTL, and writes one test file. A bug is certified when that test passes on golden and fails on the bug's mutant
under the suite rules (witness.check, the same harness check as the audit). At most 2 attempts per bug and model.

    python3 experiments/hard_ab/certify.py init <run_dir> --bugs <bugs.json> --model openai:<name>:<in>:<out> ...
            --budget <usd> [--max-output 24000] [--effort medium] [--jobs 4]
    docker run --rm --env-file .env -v "$(pwd)":/work:ro -v "$(pwd)/<run_dir>":/work/<run_dir> -w /work rtl-env \
        python3 experiments/hard_ab/certify.py ask <run_dir> --attempt 1 [--budget <usd>] [--yes]
    docker run --rm --network none -v "$(pwd)/scripts":/work/scripts:ro \
        -v "$(pwd)/experiments/hard_ab":/work/experiments/hard_ab:ro -v "$(pwd)/<folder>":/work/<folder>:ro \
        -v "$(pwd)/<run_dir>":/work/<run_dir>:ro -v "$(pwd)/<run_dir>/checks":/work/<run_dir>/checks -w /work \
        rtl-env python3 experiments/hard_ab/certify.py check <run_dir>
    python3 experiments/hard_ab/certify.py report <run_dir>

<bugs.json>: [{"key", "design", "bugs", "idx", "tier", "op", "effect"}, ...] (design and bugs relative to the repo).
Prices are per million tokens and must already be 2x list (PREREG "Spend").

Spend guard (scripts/llm.py's Budget, reserve and settle, and run_pool, as run_testgen.py ask uses them):
- one budget for the whole run dir, over every model; spent = every finished request's cost (its usage at the
  config's prices; a failed request counts its worst case) plus the worst case of any request that was sent and
  never finished (a crash);
- before each request its worst case is reserved, and it is sent only if spent + reserved + worst fits the budget;
  the worst case is the prompt at 2 characters per token (counted on the JSON-escaped text) plus 100, and a full
  max_output answer; the budget and prices must be finite and positive;
- ledger.jsonl gets a "sent" row (fsynced) before the request, a "created" row with OpenAI's response id as soon as
  it is known, and a "done" row after it. A resume first polls every request with a "created" row and no "done" row
  to its end, with no new request, so a resumed run never bills a finished call again. A request with a "sent" row
  and no "created" row counts its worst case and may be retried once;
- polling retries connection errors, timeouts, HTTP 429 and 5xx with backoff; on any give-up (another HTTP error,
  too many errors, the deadline) the response is cancelled, best effort, and the request counts its worst case;
- retries are capped: at most 2 requests per (model, bug, attempt), and the ask stops after 3 failed requests in a
  row (run_pool); attempt 2 is asked only for a bug whose attempt-1 answer failed the check;
- one ask or check at a time per run dir: each holds an exclusive lock on <run_dir>/.lock. Docker Desktop shares
  that lock between containers but not between the host and a container, so ask --yes sends only inside Docker.
Without --yes, ask prints the estimate and sends nothing (on the host too); --budget changes config.json only after
--yes.
check runs model-written tests, so it refuses unless isolated: in Docker, no network, no API key and no .env in
the mounted repo, and the run dir read-only. It writes <run_dir>/checks/checks.jsonl.
"""

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(HERE))
from llm import KEY_VARS, OPENAI_URL, Budget, ask_paid, is_paid, key_var, post, run_pool    # noqa: E402
import run_testgen                                              # noqa: E402  SYSTEM, RULES, TIMING_TS3, extract
from testgen import header, skeleton                            # noqa: E402
import witness                                                  # noqa: E402  rules_text (prompt), check (cmd_check)

PROMPT = HERE / "prompts" / "certify.md"
MAX_ATTEMPTS = 2
MAX_REQUESTS_PER_ATTEMPT = 2
MAX_ERRORS_IN_A_ROW = 3
POLL_S, MAX_BACKOFF_S, MAX_POLL_ERRORS, DEADLINE_S = 5, 60, 20, 2400     # as llm.wait_response, plus backoff
DOCKERENV = Path("/.dockerenv")         # exists only inside a Docker container
GROUPS = {"all": lambda b: True,
          "s6_kept": lambda b: b.get("s6_kept_op") is True,
          "s6_dropped": lambda b: b.get("s6_kept_op") is False,
          "hard": lambda b: b.get("tier") == "hard",
          "medium": lambda b: b.get("tier") == "medium",
          "s6_kept_hard": lambda b: b.get("s6_kept_op") is True and b.get("tier") == "hard",
          "s6_kept_medium": lambda b: b.get("s6_kept_op") is True and b.get("tier") == "medium"}


def worst_cost(prompt, price_in, price_out, max_output):
    est_in = math.ceil(len(json.dumps(run_testgen.SYSTEM + prompt)) / 2) + 100
    return (est_in * price_in + max_output * price_out) / 1e6


def money_problem(config):
    """Why the config's budget, prices or max_output cannot bound spending (None if they can). NaN or infinity
    would turn the guard off: a reserve against them always succeeds."""
    nums = [config["budget"]] + [m[k] for m in config["models"].values() for k in ("price_in", "price_out")]
    if not all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in nums):
        return "--budget and prices must be positive numbers (not NaN or infinite)"
    if not (isinstance(config["max_output"], int) and config["max_output"] > 0):
        return "--max-output must be positive"
    return None


def task_dir_for(design_dir, golden, top):
    td = Path(tempfile.mkdtemp(prefix="cert_task_"))
    (td / "golden.v").write_text(golden)
    (td / "meta.json").write_text(json.dumps({"top": top}))
    (td / "tests").mkdir()
    for p in (design_dir / "diff.json", design_dir / "tests" / "diff.json"):
        if p.exists():
            shutil.copy(p, td / "tests" / "diff.json")
            break
    return td


def build_prompt(bug):
    sd = REPO / bug["design"]
    top = json.loads((sd / "meta.json").read_text())["top"]
    golden = (sd / f"{top}.v").read_text()
    td = task_dir_for(sd, golden, top)
    try:
        hdr, skel = header(td), skeleton(td)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    return PROMPT.read_text().format(effect=bug["effect"].strip(), timing=run_testgen.TIMING_TS3,
                                     rules=witness.rules_text(run_testgen.RULES.format(
                                         top=top, timeout=run_testgen.TIMEOUT)),
                                     spec=(sd / "spec.md").read_text().strip(), top=top, header=hdr, skeleton=skel)


def unit_id(model, key, attempt):
    return f"{model}|{key}|a{attempt}"


def read_jsonl(p):
    p = Path(p)
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def lock_run_dir(run_dir, nothing):
    """Hold an exclusive lock on <run_dir>/.lock until this process exits, so only one ask or check uses the run dir
    at a time. Exits if another process holds it. A read-only run dir (check) opens the file init made. On Docker
    Desktop the lock is shared between containers but not with the host: ask --yes and check run only in Docker."""
    path = Path(run_dir) / ".lock"
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError as e:
            sys.exit(f"cannot open {path} to lock the run dir ({e}); {nothing}")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(f"{run_dir} is in use: another certify.py ask or check holds {path}; {nothing}")
    except OSError as e:
        sys.exit(f"cannot lock {path} ({e}); {nothing}")
    return fd


class Ledger:
    """ledger.jsonl: a "sent" row before each request, a "created" row with OpenAI's response id as soon as it is
    known, and a "done" row after it. Appends are fsynced, and safe from worker threads."""

    def __init__(self, run_dir):
        self.path = Path(run_dir) / "ledger.jsonl"
        self.rows = read_jsonl(self.path)
        self.lock = threading.Lock()

    def append(self, row):
        with self.lock:
            with self.path.open("a") as f:
                f.write(json.dumps(row) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self.rows.append(row)

    def next_req(self, unit):
        """unit#n, n = requests already sent for the unit + 1: unique while the run dir lock is held."""
        with self.lock:
            return f"{unit}#{sum(r['event'] == 'sent' and r['unit'] == unit for r in self.rows) + 1}"

    def state(self):
        """spent, {unit: [done rows]}, {unit: number of requests sent}."""
        sent, done = Counter(), defaultdict(list)
        worst_open = defaultdict(list)
        for r in self.rows:
            if r["event"] == "sent":
                sent[r["unit"]] += 1
                worst_open[r["req"]].append(r["worst"])
            elif r["event"] == "done":
                done[r["unit"]].append(r)
                if worst_open[r["req"]]:
                    worst_open[r["req"]].pop(0)     # one done row settles one sent row with that id
        spent = sum(r["cost"] for rows in done.values() for r in rows)
        spent += sum(w for ws in worst_open.values() for w in ws)       # sent, never finished: its worst case
        return spent, done, sent

    def in_flight(self):
        """{req: (unit, rid, worst)}: requests OpenAI created (a "created" row) that have no "done" row yet."""
        worst = {r["req"]: r["worst"] for r in self.rows if r["event"] == "sent"}
        finished = {r["req"] for r in self.rows if r["event"] == "done"}
        return {r["req"]: (r["unit"], r["rid"], worst[r["req"]]) for r in self.rows
                if r["event"] == "created" and r["req"] not in finished}


def checks_by_unit(run_dir):
    """{unit: its last check row}, from <run_dir>/checks/checks.jsonl and the older <run_dir>/checks.jsonl."""
    run_dir = Path(run_dir)
    return {r["unit"]: r for p in (run_dir / "checks.jsonl", run_dir / "checks" / "checks.jsonl")
            for r in read_jsonl(p)}


class Failed(Exception):
    """A request that ended without an answer. rid: OpenAI's response id, if the response was created."""

    def __init__(self, reason, rid=None):
        super().__init__(reason)
        self.rid = rid


def openai_body(name, system, user, max_output, effort):
    """The request body llm.ask_openai sends (background mode)."""
    body = {"model": name, "instructions": system, "input": user, "max_output_tokens": max_output}
    if effort != "default":
        body["reasoning"] = {"effort": effort}
    body["background"] = True
    return body


def auth_for(model):
    return {"Authorization": f"Bearer {os.environ.get(key_var(model), '')}"}


def cancel(rid, auth):
    """Best effort: a cancelled background response stops costing."""
    try:
        post(f"{OPENAI_URL}/responses/{rid}/cancel", {}, auth, 60)
    except Exception:
        pass


def wait_for(rid, auth, r=None):
    """Poll GET /responses/<rid> until the response is finished. r is what creating it returned (None: it was
    created by an earlier run, so poll at once). Connection errors, timeouts, HTTP 429 and 5xx are retried with
    backoff, up to MAX_POLL_ERRORS in a row. Any give-up (another HTTP error, too many errors, the deadline)
    cancels the response, best effort, and raises Failed with its id."""
    start, errors = time.time(), 0
    while r is None or r.get("status") in ("queued", "in_progress"):
        if time.time() - start > DEADLINE_S:
            cancel(rid, auth)
            raise Failed(f"no result after {DEADLINE_S}s (response {rid} cancelled)", rid)
        if r is not None or errors:
            time.sleep(min(MAX_BACKOFF_S, POLL_S * 2 ** errors))
        try:
            req = urllib.request.Request(f"{OPENAI_URL}/responses/{rid}", headers=auth)
            with urllib.request.urlopen(req, timeout=60) as resp:
                got = json.load(resp)
            if not isinstance(got, dict):
                raise ValueError(f"not a JSON object: {str(got)[:100]}")
            r, errors = got, 0
            continue
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code}"
            if e.code != 429 and e.code < 500:
                try:
                    err += f": {e.read().decode(errors='replace')[:300]}"
                except Exception:
                    pass
                cancel(rid, auth)
                raise Failed(f"poll {err} (response {rid} cancelled)", rid)
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        errors += 1
        if errors > MAX_POLL_ERRORS:
            cancel(rid, auth)
            raise Failed(f"polling response {rid} failed {errors} times in a row ({err}); cancelled", rid)
    if r.get("status") in ("failed", "cancelled"):
        raise Failed(f"response {r.get('status')}: {str(r.get('error'))[:300]}", rid)
    return r


def finished(r, rid):
    """(answer, stats, rid) of a finished response, read as llm.ask_openai reads it."""
    answer = "".join(c.get("text", "") for item in r.get("output", []) if item.get("type") == "message"
                     for c in item.get("content", []) if c.get("type") == "output_text")
    usage = r.get("usage")
    if not usage:
        raise Failed("response had no usage information", rid)
    stats = {"prompt_tokens": usage.get("input_tokens", 0),
             "output_tokens": usage.get("output_tokens", 0),
             "reasoning_tokens": (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0),
             "hit_token_limit": r.get("status") == "incomplete"
             and (r.get("incomplete_details") or {}).get("reason") == "max_output_tokens"}
    return answer, stats, rid


def send(model, prompt, config, on_created):
    """One request: (answer, stats, rid). An OpenAI model gets llm.ask_openai's body in background mode, and
    on_created(rid) runs as soon as OpenAI returns the response id. Other providers go through llm.ask_paid,
    which answers in one call and leaves no id to collect later."""
    if not model.startswith("openai:"):
        answer, _, stats = ask_paid(model, run_testgen.SYSTEM, prompt, config["max_output"], config["effort"])
        return answer, stats, None
    auth = auth_for(model)
    body = openai_body(model.split(":", 1)[1], run_testgen.SYSTEM, prompt, config["max_output"], config["effort"])
    try:
        r = post(f"{OPENAI_URL}/responses", body, auth, 120)
    except urllib.error.HTTPError as e:
        raise Failed(f"HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    except Exception as e:
        raise Failed(f"{type(e).__name__}: {e}")
    rid = r.get("id")
    if not rid:
        raise Failed(f"the response has no id: {str(r)[:300]}")
    try:
        on_created(rid)
    except Exception as e:
        cancel(rid, auth)
        raise Failed(f"could not record response {rid} in the ledger ({e}); cancelled", rid)
    return finished(wait_for(rid, auth, r), rid)


def outcome(model, config, worst, call):
    """The done row's fields for call() -> (answer, stats, rid). A failed request counts its worst case."""
    try:
        answer, stats, rid = call()
    except Exception as e:
        rid = getattr(e, "rid", None)
        return {"status": "error", "reason": f"model request failed: {e}"[:500], "cost": worst,
                **({"rid": rid} if rid else {})}
    pin, pout = config["models"][model]["price_in"], config["models"][model]["price_out"]
    return {"status": "answered", **stats, "answer": answer, "code": run_testgen.extract(answer),
            "cost": (stats["prompt_tokens"] * pin + stats["output_tokens"] * pout) / 1e6,
            **({"rid": rid} if rid else {})}


def cmd_init(a):
    run_dir = Path(a.run_dir)
    if (run_dir / "config.json").exists():
        sys.exit(f"{run_dir}/config.json exists")
    models = {}
    for m in a.model:
        mid, pin, pout = m.rsplit(":", 2)
        if not is_paid(mid):
            sys.exit(f"{mid}: not a paid model id")
        models[mid] = {"price_in": float(pin), "price_out": float(pout)}
    bugs = json.loads(Path(a.bugs).read_text())
    for b in bugs:
        if not all(k in b for k in ("key", "design", "bugs", "idx", "effect")):
            sys.exit(f"bug entry missing fields: {b}")
    config = {"models": models, "budget": a.budget, "max_output": a.max_output, "effort": a.effort, "jobs": a.jobs,
              "max_attempts": MAX_ATTEMPTS, "max_requests_per_attempt": MAX_REQUESTS_PER_ATTEMPT,
              "prompt_sha256": hashlib.sha256(PROMPT.read_bytes()).hexdigest(), "bugs": bugs,
              "created": datetime.now().isoformat(timespec="seconds")}
    bad = money_problem(config)
    if bad:
        sys.exit(bad)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / ".lock").touch()             # check opens it in a read-only run dir
    (run_dir / "config.json").write_text(json.dumps(config, indent=1) + "\n")
    print(f"{run_dir}: {len(bugs)} bugs x {len(models)} models, budget ${a.budget:.2f}")


def todo_units(config, run_dir, attempt):
    """Units to ask for this attempt, bug by bug and then model: with the bugs list's order (S6-kept bugs first),
    every model's S6-kept units come before any S6-dropped unit. Never a unit with an answer, a request still to be
    collected, or MAX_REQUESTS_PER_ATTEMPT requests; attempt 2 only after a failed attempt-1 check."""
    ledger = Ledger(run_dir)
    _, done, sent = ledger.state()
    collecting = {u for u, _, _ in ledger.in_flight().values()}
    checks = checks_by_unit(run_dir)
    out = []
    for b in config["bugs"]:
        for model in config["models"]:
            u = unit_id(model, b["key"], attempt)
            if (u in collecting or any(r["status"] == "answered" for r in done.get(u, []))
                    or sent[u] >= MAX_REQUESTS_PER_ATTEMPT):
                continue
            if attempt > 1:
                prev = unit_id(model, b["key"], attempt - 1)
                c = checks.get(prev)
                if c is None or c["ok"]:
                    continue            # previous attempt certified it, or is not answered and checked yet
            out.append((u, model, b))
    return out


def cmd_ask(a):
    run_dir = Path(a.run_dir)
    if a.attempt < 1 or a.attempt > MAX_ATTEMPTS:
        sys.exit(f"--attempt must be 1 to {MAX_ATTEMPTS}")
    if not (run_dir / "config.json").exists():
        sys.exit(f"{run_dir}/config.json not found (run init first)")
    lock = lock_run_dir(run_dir, "nothing was sent")      # noqa: F841  held until this process exits
    config = json.loads((run_dir / "config.json").read_text())
    if hashlib.sha256(PROMPT.read_bytes()).hexdigest() != config["prompt_sha256"]:
        sys.exit("prompts/certify.md changed since init")
    if a.budget is not None:        # the run dir's new budget, in memory; config.json gets it only after --yes
        config["budget"] = a.budget
    bad = money_problem(config)
    if bad:
        sys.exit(bad)
    ledger = Ledger(run_dir)
    spent, _, _ = ledger.state()
    collect = ledger.in_flight()
    price = lambda m: (config["models"][m]["price_in"], config["models"][m]["price_out"])
    prompts = {}

    def plan():
        todo = todo_units(config, run_dir, a.attempt)
        for _, _, b in todo:
            if b["key"] not in prompts:
                prompts[b["key"]] = build_prompt(b)
        return todo, {u: worst_cost(prompts[b["key"]], *price(m), config["max_output"]) for u, m, b in todo}

    todo, worst = plan()
    typical = sum((len(run_testgen.SYSTEM + prompts[b["key"]]) / 4 * price(m)[0] + 8000 * price(m)[1]) / 1e6
                  for _, m, b in todo)
    print(f"attempt {a.attempt}: {len(todo)} requests "
          f"({', '.join(f'{m} {n}' for m, n in Counter(m for _, m, _ in todo).most_common())})")
    if collect:
        print(f"  plus {len(collect)} requests sent before and never finished: polled first, with no new request")
    print(f"  likely cost   ~${typical:.2f}  (guess: 8,000 output tokens per request incl. reasoning)")
    print(f"  worst case     ${sum(worst.values()):.2f}  (every answer uses all {config['max_output']} output tokens)")
    print(f"  budget         ${config['budget']:.2f}, already spent ${spent:.4f}")
    if not a.yes:
        print("\nEstimate only: nothing was sent. Re-run with --yes to start.")
        return
    if not DOCKERENV.exists():
        sys.exit("ask --yes sends requests only inside Docker, as dryrun.sh runs it. Docker Desktop does not share the "
                 f"lock on {run_dir}/.lock between the host and its containers, so an ask here could run beside one "
                 "there. Nothing was sent")
    for m in {m for _, m, _ in todo} | {u.split("|")[0] for u, _, _ in collect.values()}:
        if not os.environ.get(key_var(m)):
            sys.exit(f"{key_var(m)} is not set (in Docker, add: --env-file .env)")
    if a.budget is not None:
        (run_dir / "config.json").write_text(json.dumps(config, indent=1) + "\n")
    if collect:
        def poll(req):
            u, rid, w = collect[req]
            m = u.split("|")[0]
            return req, u, outcome(m, config, w, lambda: finished(wait_for(rid, auth_for(m)), rid))

        with ThreadPoolExecutor(max(1, config["jobs"])) as pool:
            for req, u, r in pool.map(poll, collect):
                m, key, att = u.split("|")
                ledger.append({"event": "done", "unit": u, "req": req, "model": m, "key": key,
                               "attempt": int(att[1:]), **r, "collected": True,
                               "time": datetime.now().isoformat(timespec="seconds")})
                print(f"  collected {u} {r['status']}", flush=True)
        spent, _, _ = ledger.state()
        todo, worst = plan()
    budget = Budget(config["budget"], spent)
    count, reqs = [0], {}

    def reserve(item):
        u, m, b = item
        w = worst[u]
        if not budget.reserve(w):
            return False, budget.why_not(w)
        req = reqs[u] = ledger.next_req(u)
        ledger.append({"event": "sent", "unit": u, "req": req, "worst": w,
                       "time": datetime.now().isoformat(timespec="seconds")})
        return True, (req, w)

    def work(item):
        u, m, b = item

        def created(rid):
            ledger.append({"event": "created", "unit": u, "req": reqs[u], "rid": rid,
                           "time": datetime.now().isoformat(timespec="seconds")})

        return outcome(m, config, worst[u], lambda: send(m, prompts[b["key"]], config, created))

    def on_done(item, r, token):
        u, m, b = item
        req, w = token
        budget.settle(w, r["cost"])
        ledger.append({"event": "done", "unit": u, "req": req, "model": m, "key": b["key"], "attempt": a.attempt,
                       **r, "time": datetime.now().isoformat(timespec="seconds")})
        count[0] += 1
        print(f"  [{count[0]}/{len(todo)}] {u} {r['status']}{'' if r.get('code') or r['status'] == 'error' else ' (no code block)'}"
              f"  ${budget.spent:.4f} spent", flush=True)
        return r["status"] == "error"

    stopped = run_pool(todo, work, config["jobs"], reserve, on_done, MAX_ERRORS_IN_A_ROW)
    if stopped:
        print(f"\nSTOPPED: {stopped}")
    print(f"\n${budget.spent:.4f} spent of ${config['budget']:.2f}")


def isolated(run_dir):
    """Why model-written tests must not run here (None if they may): only in Docker with no network, no API key in
    the environment and no .env in the mounted repo (as scripts/handoff.py isolated()), and with the run dir
    read-only, so the tests cannot reach the key or rewrite the ledger and config."""
    keys = set(KEY_VARS.values()) | {k for k in os.environ if k.endswith("_API_KEY")}
    if any(os.environ.get(k) for k in keys) or (REPO / ".env").exists():
        return "an API key is reachable (environment or .env)"
    if not DOCKERENV.exists():
        return "not inside a Docker container"
    routes = Path("/proc/net/route")          # with --network none it holds only its header line
    if routes.exists() and len([l for l in routes.read_text().splitlines() if l.strip()]) > 1:
        return "the container has a network route (use --network none)"
    if os.access(run_dir, os.W_OK):
        return f"{run_dir} is writable (mount it read-only, and only {run_dir}/checks read-write)"
    return None


def cmd_check(a):
    run_dir = Path(a.run_dir)
    why = isolated(run_dir)
    if why:
        sys.exit(f"refusing to run model-written tests: {why}. Run it as dryrun.sh check does: rtl-env image, "
                 "--network none, no --env-file, only scripts/, experiments/hard_ab/ and the bugs list's design and "
                 "bugs folders mounted read-only, the run dir read-only and <run_dir>/checks read-write")
    lock = lock_run_dir(run_dir, "nothing was checked")    # noqa: F841  held until this process exits
    config = json.loads((run_dir / "config.json").read_text())
    bugs = {b["key"]: b for b in config["bugs"]}
    _, done, _ = Ledger(run_dir).state()
    checks = checks_by_unit(run_dir)
    todo = [(u, [r for r in rows if r["status"] == "answered"][-1]) for u, rows in sorted(done.items())
            if u not in checks and any(r["status"] == "answered" for r in rows)]

    def one(item):
        u, ans = item
        b = bugs[ans["key"]]
        sd, bd = REPO / b["design"], REPO / b["bugs"]
        top = json.loads((sd / "meta.json").read_text())["top"]
        code = ans.get("code") or ""
        if not code.strip():
            r = {"ok": False, "refused": ["no code block"]}
        else:
            r = witness.check((sd / f"{top}.v").read_text(), (bd / "sources" / f"m{b['idx']:04d}.v").read_text(),
                              code, top)
        return {"unit": u, "key": b["key"], "model": ans["model"], "attempt": ans["attempt"], **r}

    (run_dir / "checks").mkdir(exist_ok=True)
    with (run_dir / "checks" / "checks.jsonl").open("a") as out, ThreadPoolExecutor(4) as pool:
        for row in pool.map(one, todo):
            out.write(json.dumps(row) + "\n")
            out.flush()
            print(f"  {row['unit']}: {'CERTIFIED' if row['ok'] else 'not certified'}"
                  + (f" (refused: {row['refused'][:2]})" if row.get("refused") else
                     f" (golden {row['icarus']['golden']}, mutant {row['icarus']['mutant']})" if not row["ok"]
                     else ""), flush=True)


def cmd_report(a):
    run_dir = Path(a.run_dir)
    config = json.loads((run_dir / "config.json").read_text())
    spent, done, sent = Ledger(run_dir).state()
    checks = checks_by_unit(run_dir)
    out = {"budget": config["budget"], "spent": round(spent, 4), "models": {}}
    for m in config["models"]:
        rows = [r for u, rs in done.items() if u.startswith(m + "|") for r in rs]
        per_bug = {}
        for b in config["bugs"]:
            atts = [checks.get(unit_id(m, b["key"], k)) for k in range(1, MAX_ATTEMPTS + 1)]
            per_bug[b["key"]] = {"tier": b.get("tier"), "op": b.get("op"), "s6_kept_op": b.get("s6_kept_op"),
                                 "certified": any(c and c["ok"] for c in atts),
                                 "attempts_checked": sum(c is not None for c in atts)}
        groups = {g: {"bugs": sum(map(keep, config["bugs"])),
                      "certified": sum(per_bug[b["key"]]["certified"] for b in config["bugs"] if keep(b))}
                  for g, keep in GROUPS.items()}
        out["models"][m] = {"requests": len(rows), "errors": sum(r["status"] == "error" for r in rows),
                            "cost": round(sum(r["cost"] for r in rows), 4), "bugs": per_bug,
                            "certified": sum(v["certified"] for v in per_bug.values()),
                            "output_tokens_mean": round(sum(r.get("output_tokens", 0) for r in rows
                                                            if r["status"] == "answered")
                                                        / max(1, sum(r["status"] == "answered" for r in rows))),
                            "hit_token_limit": sum(bool(r.get("hit_token_limit")) for r in rows),
                            "groups": groups}
    (run_dir / "report.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({m: {k: v for k, v in d.items() if k != "bugs"} for m, d in out["models"].items()}, indent=1))
    print(f"spent ${spent:.4f} of ${config['budget']:.2f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("run_dir")
    i.add_argument("--bugs", required=True)
    i.add_argument("--model", action="append", required=True, help="provider:name:price_in:price_out (2x list)")
    i.add_argument("--budget", type=float, required=True)
    i.add_argument("--max-output", type=int, default=24000)
    i.add_argument("--effort", default="medium")
    i.add_argument("--jobs", type=int, default=4)
    k = sub.add_parser("ask")
    k.add_argument("run_dir")
    k.add_argument("--attempt", type=int, required=True)
    k.add_argument("--yes", action="store_true")
    k.add_argument("--budget", type=float, help="new budget for the whole run dir (spent money still counts)")
    c = sub.add_parser("check")
    c.add_argument("run_dir")
    r = sub.add_parser("report")
    r.add_argument("run_dir")
    a = ap.parse_args()
    {"init": cmd_init, "ask": cmd_ask, "check": cmd_check, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
