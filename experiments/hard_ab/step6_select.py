#!/usr/bin/env python3
"""hard_ab step 6, part 2 (PREREG.md, Bug sets, items 8 and 9, and "Certificates (S2, paid)"): audit, keep rule and
certificates, until every tier's quota is met. Glue only: it runs the frozen audit.py and certify.py with their frozen
settings (FROZEN.md, "Step 6" sections) and picks, per tier, the first QUOTA candidates of the queue (queue order,
screened-out candidates skipped in place) that the audit kept and, in the medium and hard tiers, that have a
certificate (DEVIATIONS entry 9).

    caffeinate -i -s python3 experiments/hard_ab/step6_select.py --yes [--only seed,...] [--audits 2]
    python3 experiments/hard_ab/step6_select.py --status [--only seed,...]
    python3 experiments/hard_ab/step6_select.py --plan [--only seed,...]      (each design's next step; runs nothing)

A design starts once step6_killrates.py has written its queue.json and screen.json. Then, one step at a time:
  1. audit.py once per tier (results/hard_ab/step6/<seed>/audit_<tier>/), in queue order until the first QUOTA kept
     candidates are known; the hard tier with --screen.
  2. The walk, per tier: in queue order, a candidate is picked if its audit kept it and, in the medium and hard tiers,
     its certificate did not fail, until QUOTA picks. A candidate with no finished audit stops the walk short.
  3. Certificates for picked medium and hard candidates with no certificate yet: one certify.py run dir per round
     (results/hard_ab/step6/certify/<seed>_r<k>/), with the dry run's sequence (dryrun.sh): attempt 1 asked twice (the
     second ask sends only what the first left), no request left in flight, the check; the same for attempt 2; the
     report. A bug is certified if an attempt's witness passes the check, and failed if both attempts were checked
     and failed. Any other end (an attempt never answered and checked) stops this design: reported, not dropped.
  4. If a walk stopped short at a candidate with no audit (the queue continues after a dropped bug): audit.py --only
     audits the next BATCH unaudited candidates of that tier in queue order (audit_<tier>_refill<k>/, its list also
     in audit_<tier>_refill<k>.only beside it). Back to 2.
  5. When a walk is not short and nothing is left to certify: selected.json (per tier, the picks in queue order with
     their audit record, witness and certificate) and drops.json (every other audited or screened candidate, with
     the reason); a tier whose queue ran out stays short (PREREG: never filled from another tier).
Every step keeps its parameters in its own folder (audit.py's state.json, certify.py's config.json), so a rerun first
finishes an unfinished step with the same parameters, then decides the next. A candidate is never audited in two
runs, and a bug never gets a second certificate round.
Audit tries count across a tier's audit runs (PREREG item 8: one audit and at most 2 retries). audit.py counts them
per run, so a candidate that a run left pending after failed tries gets audit.py's tries again in a refill; an audit
it finishes there after more than max_tries tries in all counts as "no valid audit" (dropped, with that reason).
A candidate a finished run left "received" (its record's harness check failed) stops the design: not re-audited.

Paid: certificates, gpt-6-luna at 2x list prices ($0.20 in, $1.00 out per million tokens). Certificates get
ALLOCATION ($7.28 in guard dollars, DEVIATIONS entry 9) in all, step 6's rounds and step 7's cross-family survivor
certificates together; step 6's rounds may use all of it, and step 7's get what they leave. Rounds run one at a time,
and each gets ALLOCATION minus what every other step 6 round's ledger has spent (certify.py's guard keeps a round
within its budget), so all of them together stay within it. One --yes run at a time (results/hard_ab/step6/
.select.lock), and no round starts while a container labelled hard_ab=certify runs. Without --yes nothing is run.
All certificate work stops (designs that need it stop; the rest go on) if an ask gets failed requests and no answer
(an outage, a revoked key, an empty balance: stopped before the second ask, so each failed bug keeps its second
request for a rerun), if both asks of an attempt fail, if a bug due at an attempt has no answer after its two asks
(certify.py ask stops after 3 failed requests in a row or a budget refusal, and still exits 0), if a request is
still in flight after them, if a check fails, if a round ends with a bug not answered and checked, or if less than
MIN_ROUND is left. A round stopped before its report is finished by a rerun (resume_cert).
Stopping: SIGINT or SIGTERM (Ctrl-C, kill <pid>). The first starts no new audit run, ask, check, round or design,
and is passed on: audit.py runs get SIGTERM (they start no call and wait for running ones), a running certificate
ask gets SIGINT through docker run (it sends no new request and waits for those in flight; a rerun collects their
answers), a running check SIGINT. The second kills: audit.py runs get SIGTERM again (they kill their calls), and the
containers labelled hard_ab=certify are killed (a rerun collects their created requests; one sent but never created
stays booked at its worst case). The third exits at once. Children run in their own sessions, so a Ctrl-C reaches
only this script, which passes it on as above. A rerun picks up where it stopped.
Logs: results/hard_ab/step6/select.log (one line per event); audit.py and certify.py logs in their folders.
"""

import argparse
import fcntl
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import bugs                                       # noqa: E402  QUOTA, TIERS
import certify                                    # noqa: E402  Ledger, checks_by_unit, unit_id, MAX_ATTEMPTS
from step6_killrates import ORDER                 # noqa: E402

STEP6 = REPO / "results" / "hard_ab" / "step6"
DESIGNS = "designs_dec04"
NEEDS_CERT = ("medium", "hard")                   # DEVIATIONS entry 9
MODEL, PRICE_IN, PRICE_OUT = "openai:gpt-6-luna", 0.2, 1.0      # 2x list, as in the dry run's config.json
MAX_OUTPUT, EFFORT, JOBS = 24000, "medium", 4     # the dry run's settings (entry 9)
ALLOCATION = 7.28                                 # guard dollars for all certificates (entry 9)
MIN_ROUND = 0.50                                  # least budget a round may start with
BATCH = 4                                         # audit.py's BATCH: candidates per refill
AUDIT_MAX_TRIES = 3                               # audit.py's MAX_TRIES, if a state.json lacks it (PREREG item 8)
AUDIT_RESUMES, AUDIT_RESUME_WAIT = 2, 1200        # an audit.py run that stops: resumed at most twice, 20 min apart
LOCK_POLL = 30                                    # s between looks at an audit .lock another audit.py holds
KILLRATES_PROC = r"^[^ ]*[Pp]ython[0-9.]*( -[^ ]+)* ([^ ]*/)?experiments/hard_ab/step6_killrates\.py( |$)"
LOG_LOCK, CERT_LOCK, CHILD_LOCK = threading.Lock(), threading.Lock(), threading.Lock()
STOP_CERTS = threading.Event()
SIGNALS = []                                      # signals received (on_signal only appends to it)
CHILDREN = {}                                     # pid: (Popen, kind) of the children running now
AUDIT_SLOTS = threading.Semaphore(2)              # audit.py runs at a time (--audits)


class Stop(Exception):
    """This design cannot go on; the reason is logged and the other designs continue."""


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(msg):
    line = f"{now()} {msg}"
    with LOG_LOCK:
        with open(STEP6 / "select.log", "a") as f:
            f.write(line + "\n")
        print(line, flush=True)


def read(p):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else None


def rel(p):
    return str(Path(p).resolve().relative_to(REPO.resolve()))


def stopping():
    return bool(SIGNALS)


def pause(seconds):
    """Sleep, waking early for a signal."""
    end = time.time() + seconds
    while not stopping() and time.time() < end:
        time.sleep(min(5.0, max(0.0, end - time.time())))


def on_signal(signum, frame):
    """Only records the signal (the main loop acts on it), except the third: pass it on to audit.py runs, exit."""
    SIGNALS.append(signum)
    if len(SIGNALS) >= 3:
        try:
            for pid, (_, kind) in list(CHILDREN.items()):
                if kind == "audit":
                    os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
        os.write(2, b"third signal: exiting at once\n")
        os._exit(130)


def forward(n):
    """What the n-th signal does to running children (main thread). audit.py stops gracefully on its first SIGTERM
    and kills its calls on the second. On the first, a docker run child gets SIGINT, which it passes to the container
    (python3 is PID 1 there and has Python's SIGINT handler): certify.py ask then sends nothing new and waits for its
    requests in flight. From the second signal on, the certificate containers are killed."""
    with CHILD_LOCK:
        kids = list(CHILDREN.values())
    for p, kind in kids:
        sig = signal.SIGTERM if kind == "audit" else signal.SIGINT if kind == "docker" and n == 1 else None
        if sig is not None:
            try:
                p.send_signal(sig)
            except OSError:
                pass
    if n >= 2:
        ids = certify_containers() or []
        if ids:
            subprocess.run(["docker", "kill", *ids], capture_output=True, text=True, timeout=120)
        return ids
    return []


def run(cmd, logfile, kind="local"):
    """Run cmd from the repository root in its own session, output appended to logfile; its exit code. kind
    ("audit", "docker" or "local") says what a signal does to it (forward). After a signal, an audit or docker child
    is not started (Stop): checked under CHILD_LOCK, so forward() never misses one that starts as a signal comes."""
    with open(logfile, "a") as f:
        with CHILD_LOCK:
            if kind != "local" and stopping():
                raise Stop("stopped by a signal")
            f.write(f"\n# {now()} $ {' '.join(cmd)}\n")
            f.flush()
            p = subprocess.Popen(cmd, cwd=REPO, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
            CHILDREN[p.pid] = (p, kind)
        try:
            return p.wait()
        finally:
            with CHILD_LOCK:
                CHILDREN.pop(p.pid, None)


def cert_root():
    return STEP6 / "certify"


def cert_dirs(seed=None):
    """Certificate round dirs, of one design (in round order) or of all."""
    if seed is None:
        return sorted(p for p in cert_root().glob("*_r*") if p.is_dir())
    out, k = [], 1
    while (cert_root() / f"{seed}_r{k}").is_dir():
        out.append(cert_root() / f"{seed}_r{k}")
        k += 1
    return out


def spent(rd):
    return certify.Ledger(rd).state()[0]


def spent_except(rd):
    return sum(spent(r) for r in cert_dirs() if r.resolve() != Path(rd).resolve())


def spent_all():
    return sum(spent(r) for r in cert_dirs())


def certify_containers():
    """Running containers labelled hard_ab=certify; None if Docker does not answer."""
    try:
        p = subprocess.run(["docker", "ps", "-q", "--filter", "label=hard_ab=certify"], capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.split() if p.returncode == 0 else None


def round_status(rd):
    """{key: "certified" | "failed" | "incomplete"} for a round's bugs, from its checks."""
    config = read(rd / "config.json")
    checks = certify.checks_by_unit(rd)
    out = {}
    for b in config["bugs"]:
        cs = [checks.get(certify.unit_id(MODEL, b["key"], k)) for k in range(1, certify.MAX_ATTEMPTS + 1)]
        if any(c and c["ok"] for c in cs):
            out[b["key"]] = "certified"
        elif all(c is not None for c in cs):
            out[b["key"]] = "failed"
        else:
            out[b["key"]] = "incomplete"
    return out


def unanswered(rd, attempt):
    """Keys of the round's bugs due at this attempt that have no answered request: at attempt 1 every bug, at a later
    attempt the bugs whose previous attempt was answered, checked and failed."""
    config = read(rd / "config.json")
    _, done, _ = certify.Ledger(rd).state()
    checks = certify.checks_by_unit(rd)
    out = []
    for b in config["bugs"]:
        if attempt > 1:
            c = checks.get(certify.unit_id(MODEL, b["key"], attempt - 1))
            if c is None or c["ok"]:
                continue
        u = certify.unit_id(MODEL, b["key"], attempt)
        if not any(r["status"] == "answered" for r in done.get(u, [])):
            out.append(b["key"])
    return out


class Design:
    def __init__(self, seed):
        self.seed = seed
        self.d = STEP6 / seed
        self.design = f"{DESIGNS}/{seed}"
        q = read(self.d / "queue.json")
        scr = read(self.d / "screen.json")
        self.equivalent = sorted(r["idx"] for r in scr["results"]
                                 if r["verdict"] == "equivalent" and r["kill_runs"] == 0)
        eq = set(self.equivalent)
        # audit.py's order: the tier's queue, kill_runs 0 candidates the screen proved equivalent skipped in place
        self.order = {t: [c["idx"] for c in q["queue"][t] if not (c["idx"] in eq and c["kill_runs"] == 0)]
                      for t in bugs.TIERS}
        self.info = {c["idx"]: {**c, "tier": t} for t in bugs.TIERS for c in q["queue"][t]}
        self.runs = q["runs"]

    def key(self, i):
        return f"{self.seed}/m{i:04d}"

    # ---- audits ----
    def audit_dirs(self, tier):
        out = [self.d / f"audit_{tier}"] if (self.d / f"audit_{tier}").is_dir() else []
        k = 1
        while (self.d / f"audit_{tier}_refill{k}").is_dir():
            out.append(self.d / f"audit_{tier}_refill{k}")
            k += 1
        return out

    @staticmethod
    def audit_finished(ad):
        summ, st = read(ad / "summary.json"), read(ad / "state.json")
        if summ is None or st is None or summ.get("stopped"):
            return False
        only = (st.get("settings") or {}).get("only")
        if only:
            return all((st["candidates"].get(str(int(x))) or {}).get("status") == "done"
                       for x in str(only).split(","))
        return summ.get("selection_complete") is True

    def audits(self, tier):
        """{idx: (audit dir, outcome)} for every candidate with a finished audit, over the tier's audit runs. Tries
        add up over the runs: an audit finished after more than max_tries tries in all is "no valid audit"."""
        res, tries = {}, {}
        for ad in self.audit_dirs(tier):
            st = read(ad / "state.json") or {"candidates": {}}
            cap = (st.get("settings") or {}).get("max_tries") or AUDIT_MAX_TRIES
            for x, c in st["candidates"].items():
                i = int(x)
                before = tries.get(i, 0)
                tries[i] = before + (c.get("attempts") or 0)
                if c["status"] != "done":
                    continue
                if i in res:
                    raise Stop(f"m{i:04d} has a finished audit in both {res[i][0].name} and {ad.name}")
                o = c["outcome"]
                if before and tries[i] > cap:
                    o = {"verdict": None, "kept": False, "call": (o or {}).get("call"), "audit_outcome": o,
                         "problems": [f"no valid audit within {cap} tries across audit runs ({before} in earlier "
                                      f"runs, then {c.get('attempts') or 0} in {ad.name})"]}
                res[i] = (ad, o)
        return res

    def earlier_tries(self, tier, idxs):
        """{idx: [(audit dir, attempts, status)]} for these candidates in the tier's audit runs so far."""
        out = {}
        for ad in self.audit_dirs(tier):
            st = read(ad / "state.json") or {"candidates": {}}
            for i in idxs:
                c = st["candidates"].get(str(i))
                if c:
                    out.setdefault(i, []).append((ad, c.get("attempts") or 0, c["status"]))
        return out

    def wait_audit_lock(self, ad):
        """Wait, without counting a resume, while another audit.py (one a killed run of this script left) holds
        <ad>/.lock: audit.py would exit at once."""
        lf, said = ad / ".lock", False
        while lf.exists():
            with open(lf, "a+") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    held = True
                else:
                    fcntl.flock(f, fcntl.LOCK_UN)
                    held = False
            if not held:
                if said:
                    log(f"{self.seed}: {ad.name}/.lock is free again")
                return
            if not said:
                log(f"{self.seed}: another audit.py holds {ad.name}/.lock (left by an earlier run?); waiting for it")
                said = True
            if stopping():
                raise Stop("stopped by a signal")
            pause(LOCK_POLL)

    def run_audit(self, ad, tier, only=None):
        cmd = [sys.executable, "experiments/hard_ab/audit.py", self.design, rel(self.d), rel(self.d) + "/" + ad.name,
               "--tier", tier]
        if tier == "hard":
            cmd += ["--screen", rel(self.d / "screen.json")]
        if only:
            cmd += ["--only", only]
        k = 0
        while True:
            self.wait_audit_lock(ad)
            with AUDIT_SLOTS:
                if stopping():
                    raise Stop("stopped by a signal")
                log(f"{self.seed}: {ad.name} {'starts' if k == 0 and not (ad / 'state.json').exists() else 'resumes'}"
                    + (f" (--only {only})" if only else ""))
                rc = run(cmd, self.d / f"{ad.name}.log", "audit")
            if rc == 0 and self.audit_finished(ad):
                summ = read(ad / "summary.json")
                log(f"{self.seed}: {ad.name} done: {summ['done']} done, kept {summ['kept']}, {summ['calls']} calls, "
                    f"{summ['plan_minutes']} plan min")
                return
            log(f"{self.seed}: {ad.name} stopped (exit {rc}): " + str((read(ad / 'summary.json') or {}).get('stopped')))
            if stopping():
                raise Stop(f"{ad.name} stopped by a signal (a rerun resumes it)")
            if k >= AUDIT_RESUMES:
                raise Stop(f"{ad.name} did not finish after {AUDIT_RESUMES} resumes")
            k += 1
            pause(AUDIT_RESUME_WAIT)

    # ---- certificates ----
    def certs(self):
        """{key: status} over this design's certificate rounds."""
        out = {}
        for rd in cert_dirs(self.seed):
            if not (rd / "config.json").exists():
                continue
            for k, s in round_status(rd).items():
                if k in out:
                    raise Stop(f"{k} is in two certificate rounds")
                out[k] = s
        return out

    def record(self, i):
        """The audit record of candidate i (it has a finished, kept audit)."""
        ad, _ = self.audits(self.info[i]["tier"])[i]
        return read(ad / "records" / f"m{i:04d}.json"), ad

    def check_cert_work(self):
        """Call with CERT_LOCK held, before any certificate step."""
        if stopping():
            raise Stop("stopped by a signal")
        if STOP_CERTS.is_set():
            raise Stop("certificate work was stopped")

    def init_round(self, rd, bugs_file):
        """certify.py init for a round dir (call with CERT_LOCK held)."""
        budget = round(ALLOCATION - spent_except(rd), 4)
        if budget < MIN_ROUND:
            STOP_CERTS.set()
            raise Stop(f"certificate allocation used up: ${budget:.4f} left of ${ALLOCATION}")
        n = len(read(bugs_file))
        log(f"{self.seed}: certificate round {rd.name}: {n} bugs, budget ${budget:.4f}")
        rc = run([sys.executable, "experiments/hard_ab/certify.py", "init", rel(rd), "--bugs", rel(bugs_file),
                  "--model", f"{MODEL}:{PRICE_IN}:{PRICE_OUT}", "--budget", str(budget), "--max-output",
                  str(MAX_OUTPUT), "--effort", EFFORT, "--jobs", str(JOBS)], cert_root() / f"{rd.name}.log")
        if rc != 0 or not (rd / "config.json").exists():
            STOP_CERTS.set()
            raise Stop(f"certify.py init failed for {rd.name} (exit {rc})")

    def cert_round(self, items):
        with CERT_LOCK:
            self.check_cert_work()
            rd = cert_root() / f"{self.seed}_r{len(cert_dirs(self.seed)) + 1}"
            bl = []
            for t, i in items:
                rec, _ = self.record(i)
                c = self.info[i]
                bl.append({"key": self.key(i), "design": self.design, "bugs": rel(self.d), "idx": i, "tier": t,
                           "op": c["op"], "effect": rec["effect"]})
            bugs_file = cert_root() / f"{rd.name}.bugs.json"
            cert_root().mkdir(parents=True, exist_ok=True)
            bugs_file.write_text(json.dumps(bl, indent=1) + "\n")
            self.init_round(rd, bugs_file)
            self.cert_sequence(rd)

    def resume_round(self, rd):
        with CERT_LOCK:
            self.check_cert_work()
            try:
                read(rd / "config.json")
            except ValueError as e:
                raise Stop(f"{rd.name}/config.json does not parse ({e}): needs a look")
            if not (rd / "config.json").exists():
                bugs_file = cert_root() / f"{rd.name}.bugs.json"
                if not bugs_file.exists():
                    raise Stop(f"{rd.name} has no config.json and there is no {bugs_file.name}")
                log(f"{self.seed}: {rd.name} has no config.json (its init did not finish): init again")
                self.init_round(rd, bugs_file)
            log(f"{self.seed}: finishing certificate round {rd.name}")
            self.cert_sequence(rd)

    def cert_sequence(self, rd):
        """dryrun.sh's sequence on one round dir (also to finish a round a crash left); call with CERT_LOCK held."""
        logf = cert_root() / f"{rd.name}.log"
        config = read(rd / "config.json")
        for b in config["bugs"]:
            if b["design"] != self.design or b["bugs"] != rel(self.d):
                STOP_CERTS.set()
                raise Stop(f"{rd.name} names another design's folders: {b['design']}, {b['bugs']}")

        def halt(why):
            if stopping():
                raise Stop(f"{rd.name}: stopped by a signal {why} (a rerun finishes the round)")

        for attempt in range(1, certify.MAX_ATTEMPTS + 1):
            budget = round(ALLOCATION - spent_except(rd), 4)
            if budget < spent(rd) + MIN_ROUND / 10:
                STOP_CERTS.set()
                raise Stop(f"{rd.name}: certificate allocation used up (round budget ${budget:.4f}, spent "
                           f"${spent(rd):.4f})")
            rcs = []
            for _ in range(2):          # the second ask sends what the first left: retries, units never reached
                halt(f"before an attempt {attempt} ask")
                running = certify_containers()
                if running is None or running:
                    STOP_CERTS.set()
                    raise Stop(f"{rd.name}: Docker did not answer, or hard_ab=certify containers run: {running}")
                before = len(certify.Ledger(rd).rows)
                rcs.append(run(["docker", "run", "--rm", "--env-file", str(REPO / ".env"), "--label",
                                "hard_ab=certify", "-v", f"{REPO}:/work:ro", "-v", f"{rd}:/work/{rel(rd)}", "-w",
                                "/work", "rtl-env", "python3", "experiments/hard_ab/certify.py", "ask", rel(rd),
                                "--attempt", str(attempt), "--budget", str(budget), "--yes"], logf, "docker"))
                halt(f"during an attempt {attempt} ask")
                new = [r for r in certify.Ledger(rd).rows[before:] if r["event"] == "done"]
                if new and not any(r["status"] == "answered" for r in new):
                    STOP_CERTS.set()
                    raise Stop(f"{rd.name}: an attempt {attempt} ask got {len(new)} failed requests and no answer "
                               f"(see {logf.name}); a rerun finishes the round")
            if all(rc != 0 for rc in rcs):
                STOP_CERTS.set()
                raise Stop(f"{rd.name}: both asks of attempt {attempt} failed (exit {rcs})")
            left = certify.Ledger(rd).in_flight()
            if left:
                STOP_CERTS.set()
                raise Stop(f"{rd.name}: {len(left)} requests still in flight after attempt {attempt}'s asks; a rerun "
                           f"collects them without sending them again")
            mounts = []
            for p in ("scripts", "experiments/hard_ab", self.design, rel(self.d)):
                mounts += ["-v", f"{REPO / p}:/work/{p}:ro"]
            (rd / "checks").mkdir(exist_ok=True)
            halt(f"before attempt {attempt}'s check")
            rc = run(["docker", "run", "--rm", "--network", "none", "--label", "hard_ab=certify", *mounts,
                      "-v", f"{rd}:/work/{rel(rd)}:ro", "-v", f"{rd / 'checks'}:/work/{rel(rd)}/checks", "-w",
                      "/work", "rtl-env", "python3", "experiments/hard_ab/certify.py", "check", rel(rd)], logf,
                     "docker")
            halt(f"during attempt {attempt}'s check")
            if rc != 0:
                STOP_CERTS.set()
                raise Stop(f"{rd.name}: the attempt {attempt} check failed (exit {rc})")
            missing = unanswered(rd, attempt)
            if missing:
                STOP_CERTS.set()
                raise Stop(f"{rd.name}: {len(missing)} bug(s) due at attempt {attempt} have no answer after its two asks "
                           f"(an ask stops after {certify.MAX_ERRORS_IN_A_ROW} failed requests in a row or a budget "
                           f"refusal; see {logf.name}): {missing[:5]}")
        run([sys.executable, "experiments/hard_ab/certify.py", "report", rel(rd)], logf)
        st = round_status(rd)
        log(f"{self.seed}: {rd.name} done: " + ", ".join(f"{s} {sum(v == s for v in st.values())}"
                                                       for s in ("certified", "failed", "incomplete"))
            + f"; spent ${spent(rd):.4f}, all step 6 rounds ${spent_all():.4f} of ${ALLOCATION}")
        if "incomplete" in st.values():
            STOP_CERTS.set()
            raise Stop(f"{rd.name}: certificates not answered and checked for "
                       f"{[k for k, v in st.items() if v == 'incomplete']}: needs a look, not dropped")

    # ---- the walk ----
    def walk(self, tier, audits, certs):
        """(picks, short_at, to_certify): the tier's picks in queue order; the queue position of the first candidate
        with no finished audit that the walk reached before QUOTA picks (None if none); picks without a certificate."""
        picks, todo = [], []
        for pos, i in enumerate(self.order[tier]):
            if len(picks) >= bugs.QUOTA[tier]:
                break
            if i not in audits:
                return picks, pos, todo
            if not (audits[i][1] or {}).get("kept"):
                continue
            if tier in NEEDS_CERT:
                s = certs.get(self.key(i))
                if s == "failed":
                    continue
                if s == "incomplete":
                    raise Stop(f"m{i:04d}: its certificate was not answered and checked")
                if s is None:
                    todo.append(i)
            picks.append(i)
        return picks, None, todo

    def refill_list(self, ad):
        """The --only list of a refill run: its state.json's, else the .only file written before it started."""
        only = ((read(ad / "state.json") or {}).get("settings") or {}).get("only")
        side = ad.parent / f"{ad.name}.only"
        side = side.read_text().strip() if side.exists() else None
        if only and side and str(only) != side:
            raise Stop(f"{ad.name}: state.json's --only list {only} differs from {ad.name}.only ({side})")
        return str(only or side or "") or None

    def next_step(self):
        """("audit", tier, dir, only) | ("resume_audit", tier, dir, only) | ("resume_cert", dir) |
        ("certify", [(tier, idx)]) | ("done", None)."""
        for tier in bugs.TIERS:
            first = self.d / f"audit_{tier}"
            if not first.is_dir() or not self.audit_finished(first):
                return ("audit", tier, first, None) if not first.is_dir() else ("resume_audit", tier, first, None)
            for ad in self.audit_dirs(tier)[1:]:
                if not self.audit_finished(ad):
                    only = self.refill_list(ad)
                    if not only:
                        raise Stop(f"{ad.name} has no --only list (no state.json and no {ad.name}.only)")
                    return ("resume_audit", tier, ad, only)
        for rd in cert_dirs(self.seed):
            if not (rd / "report.json").exists():
                return ("resume_cert", rd)
        audits = {t: self.audits(t) for t in bugs.TIERS}
        certs = self.certs()
        bad = [k for k, s in certs.items() if s == "incomplete"]
        if bad:
            raise Stop(f"certificates not answered and checked: {bad}")
        to_certify, short = [], {}
        for t in bugs.TIERS:
            _, pos, todo = self.walk(t, audits[t], certs)
            to_certify += [(t, i) for i in todo]
            if pos is not None:
                short[t] = [i for i in self.order[t][pos:] if i not in audits[t]][:BATCH]
        if to_certify:
            return ("certify", to_certify)
        for t, idxs in short.items():
            seen = self.earlier_tries(t, idxs)
            got = [i for i in idxs if any(s == "received" for _, _, s in seen.get(i, []))]
            if got:
                raise Stop(f"{t}: {['m%04d' % i for i in got]} have a record whose harness check never finished "
                           f"(status received): needs a look, not audited again")
            return ("audit", t, self.d / f"audit_{t}_refill{len(self.audit_dirs(t))}", ",".join(map(str, idxs)))
        return ("done", None)

    def process(self):
        try:
            while True:
                if stopping():
                    raise Stop("stopped by a signal")
                step = self.next_step()
                kind = step[0]
                if kind in ("audit", "resume_audit"):
                    _, tier, ad, only = step
                    if kind == "audit" and only:
                        (self.d / f"{ad.name}.only").write_text(only + "\n")
                        self.note_earlier_tries(tier, only)
                    self.run_audit(ad, tier, only)
                elif kind == "resume_cert":
                    self.resume_round(step[1])
                elif kind == "certify":
                    self.cert_round(step[1])
                else:
                    self.write_selected()
                    return True
        except Stop as e:
            log(f"{self.seed}: STOPPED: {e}")
            return False
        except Exception as e:                      # a bug here must not take the other designs down
            log(f"{self.seed}: ERROR {type(e).__name__}: {e}")
            return False

    def note_earlier_tries(self, tier, only):
        for i, rows in self.earlier_tries(tier, [int(x) for x in only.split(",")]).items():
            n = sum(a for _, a, _ in rows)
            if n:
                log(f"{self.seed}: note: m{i:04d} had {n} failed audit tries before ("
                    + ", ".join(f"{a} in {ad.name}" for ad, a, _ in rows if a)
                    + f"); an audit its refill finishes after more than {AUDIT_MAX_TRIES} tries in all counts as "
                      f"no valid audit")

    # ---- output ----
    def write_selected(self):
        audits = {t: self.audits(t) for t in bugs.TIERS}
        certs = self.certs()
        cert_of = {}
        for rd in cert_dirs(self.seed):
            checks = certify.checks_by_unit(rd)
            for b in read(rd / "config.json")["bugs"]:
                for k in range(1, certify.MAX_ATTEMPTS + 1):
                    c = checks.get(certify.unit_id(MODEL, b["key"], k))
                    if c and c["ok"]:
                        cert_of[b["key"]] = {"round": rel(rd), "attempt": k}
                        break
        selected, drops = {}, []
        for t in bugs.TIERS:
            picks, pos, todo = self.walk(t, audits[t], certs)
            assert pos is None and not todo, (t, pos, todo)
            selected[t] = []
            for i in picks:
                ad, o = audits[t][i]
                c = self.info[i]
                src = (self.d / "sources" / f"m{i:04d}.v").read_bytes()
                selected[t].append({
                    "idx": i, "tier": t, "op": c["op"], "line": c["line"], "before": c["before"],
                    "after": c["after"], "kill_runs": c["kill_runs"], "runs": self.runs,
                    "source_sha256": hashlib.sha256(src).hexdigest(),
                    "audit": rel(ad), "record": read(ad / "records" / f"m{i:04d}.json"),
                    "witness": rel(ad / "records" / f"m{i:04d}_witness.py"),
                    "certificate": cert_of.get(self.key(i)) if t in NEEDS_CERT else None})
            for i in self.order[t]:
                if i in picks or i not in audits[t]:
                    continue
                ad, o = audits[t][i]
                if not (o or {}).get("kept"):
                    why = "audit: " + "; ".join((o or {}).get("problems") or [str((o or {}).get("verdict"))])
                elif certs.get(self.key(i)) == "failed":
                    why = "certificate failed both attempts"
                else:
                    why = "kept by the audit, after the quota was met"
                drops.append({"idx": i, "tier": t, "op": self.info[i]["op"], "audit": rel(ad), "why": why[:600]})
        for i in self.equivalent:
            drops.append({"idx": i, "tier": self.info[i]["tier"], "op": self.info[i]["op"], "audit": None,
                          "why": "screen: equivalent at the ports"})
        out = {"seed": self.seed, "design": self.design, "bugs": rel(self.d), "quota": bugs.QUOTA,
               "counts": {t: len(v) for t, v in selected.items()},
               "unaudited": {t: sum(i not in audits[t] for i in self.order[t]) for t in bugs.TIERS},
               "selected": selected}
        (self.d / "drops.json").write_text(json.dumps(drops, indent=1) + "\n")
        (self.d / "selected.json").write_text(json.dumps(out, indent=1) + "\n")    # last: it marks the design done
        log(f"{self.seed}: SELECTED " + ", ".join(f"{t} {len(v)}/{bugs.QUOTA[t]}" for t, v in selected.items()))


def ready(seed):
    """queue.json and screen.json both written and readable (a file read while it is written does not parse)."""
    try:
        return all(isinstance(read(STEP6 / seed / f), dict) for f in ("queue.json", "screen.json"))
    except (OSError, ValueError):
        return False


def killrates_running():
    """A Python process running step6_killrates.py (not a shell or caffeinate line that only names it)."""
    p = subprocess.run(["pgrep", "-f", KILLRATES_PROC], capture_output=True, text=True)
    return bool(p.stdout.split())


def status(seeds):
    tot = spent_all()
    print(f"certificates: {len(cert_dirs())} rounds, ${tot:.4f} of ${ALLOCATION} spent (guard dollars)")
    for s in seeds:
        if not ready(s):
            print(f"{s:14} waiting for kill rates, queue and screen")
            continue
        d = Design(s)
        sel = read(d.d / "selected.json")
        if sel:
            print(f"{s:14} SELECTED " + ", ".join(f"{t} {n}/{bugs.QUOTA[t]}" for t, n in sel["counts"].items()))
            continue
        try:
            step = d.next_step()
            audits = {t: d.audits(t) for t in bugs.TIERS}
            print(f"{s:14} next {step[0]:<12} audited " + ", ".join(f"{t} {len(audits[t])}" for t in bugs.TIERS)
                  + f"; {len(cert_dirs(s))} certificate rounds")
        except Stop as e:
            print(f"{s:14} stopped: {e}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true", help="run (certificates are paid)")
    ap.add_argument("--only", help="comma-separated seeds (default: step6_killrates.ORDER)")
    ap.add_argument("--audits", type=int, default=2, help="audit.py runs at a time")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--plan", action="store_true")
    a = ap.parse_args()
    seeds = a.only.split(",") if a.only else ORDER
    if a.status:
        return status(seeds)
    if a.plan:
        for s in seeds:
            if ready(s):
                try:
                    print(s, Design(s).next_step())
                except Stop as e:
                    print(s, "STOP:", e)
            else:
                print(s, "not ready")
        return
    if not a.yes:
        sys.exit("certificates are paid: run with --yes (or use --status / --plan)")
    lock = open(STEP6 / ".select.lock", "a+")                 # noqa: SIM115  held until this process exits
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("another step6_select.py --yes holds results/hard_ab/step6/.select.lock: not starting a second one")
    global AUDIT_SLOTS
    AUDIT_SLOTS = threading.Semaphore(a.audits)
    running = certify_containers()
    if running is None or running:
        sys.exit(f"Docker did not answer, or hard_ab=certify containers run ({running}): not starting")
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, on_signal)
    log(f"start (pid {os.getpid()}): {len(seeds)} designs, {a.audits} audit runs at a time, certificates {MODEL} on "
        f"{NEEDS_CERT}, allocation ${ALLOCATION}, spent so far ${spent_all():.4f}")
    results, futures, handled, last_look = {}, {}, 0, 0.0
    waiting = list(seeds)                           # designs not started yet
    pool = ThreadPoolExecutor(max(4, a.audits + 2))
    while True:
        if len(SIGNALS) > handled:
            handled = len(SIGNALS)
            STOP_CERTS.set()
            name = signal.Signals(SIGNALS[-1]).name
            if handled == 1:
                log(f"{name}: stopping. No new audit run, ask, check, round or design starts; running audit.py runs "
                    f"stop after their running calls, and a running certificate ask sends nothing new and waits for "
                    f"its requests in flight. A second signal kills them (a rerun collects created requests), a third "
                    f"exits at once.")
            killed = forward(handled)
            if handled >= 2:
                log(f"{name} (second): audit.py runs told to kill their calls; certificate containers killed: "
                    f"{killed or 'none running'}")
        if waiting and stopping():
            for s in waiting:
                log(f"{s}: not started (stopped by a signal)")
                results[s] = False
            waiting = []
        if waiting and time.time() - last_look >= 60:
            last_look = time.time()
            for s in list(waiting):
                if ready(s):
                    waiting.remove(s)
                    try:
                        d = Design(s)
                    except Exception as e:
                        log(f"{s}: ERROR reading its queue or screen: {type(e).__name__}: {e}")
                        results[s] = False
                        continue
                    log(f"{s}: ready (queue and screen done)")
                    futures[s] = pool.submit(d.process)
            if waiting and not killrates_running() and not any(ready(s) for s in waiting):
                for s in waiting:
                    log(f"{s}: never ready (step6_killrates.py is not running): skipped")
                    results[s] = False
                waiting = []
        if not waiting and all(f.done() for f in futures.values()):
            break
        time.sleep(1)
    pool.shutdown(wait=True)
    for s, f in futures.items():
        results[s] = f.result()
    ok = [s for s in seeds if results.get(s)]
    log(f"end: {len(ok)} of {len(seeds)} designs selected"
        + (f"; not done: {', '.join(s for s in seeds if not results.get(s))}" if len(ok) < len(seeds) else "")
        + f"; certificates spent ${spent_all():.4f} of ${ALLOCATION}"
        + ("; stopped by a signal" if stopping() else ""))
    sys.exit(0 if len(ok) == len(seeds) else 1)


if __name__ == "__main__":
    main()
