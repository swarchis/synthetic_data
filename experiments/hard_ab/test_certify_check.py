#!/usr/bin/env python3
"""certify.py check isolation and dryrun.sh's check mounts (hard_ab GATE 1, spend group). No model or API calls.

    python3 -B experiments/hard_ab/test_certify_check.py [--certify <certify.py>] [--dryrun <dryrun.sh>]

Runs on the host because it starts containers, each --rm --network none --label hard_ab_test=spend. No
model-written code runs on the host. It builds a scratch repo under /Users/Shared/rtl-env-gen/: copies of scripts/,
experiments/hard_ab/ (with the certify.py under test), designs_nov15/gen_r3_opus and the one mutant source needed,
plus a dummy .env (never the real one). Then:
1. on the host, check refuses (not in Docker) and writes nothing; that run dir's answer has no code, so a failed
   guard would still run nothing;
2. in a container that mounts the whole scratch repo, so the dummy .env is visible, and the run dir read-write (the
   old dryrun.sh mounts), check refuses and writes nothing;
3. dryrun.sh's own check() and bug_dirs(), copied out of the script with only the docker label changed: first with
   a probe in place of certify.py (.env not visible, run dir and ledger read-only, checks/ writable, network none),
   then for real on a run dir whose ledger has one answered unit, the auditor's witness for gen_r3_opus/m0098. It
   writes checks/checks.jsonl, and the ledger and config are unchanged;
4. while one container holds <run>/.lock, an ask or a check in another exits without sending or checking; while it
   still holds it, an ask --yes on the host, with a key set, is refused and sends nothing (Docker Desktop does not
   share the lock with the host, so the host ask gets past the lock and only the Docker check stops it; the key is a
   stand-in and the OpenAI URL a local port that refuses connections, so even a failing guard reaches nothing); once
   the lock is free, the container ask gets past it and stops at the missing key (no key and no network, so nothing
   can be sent). Last, for the log only: whether a lock held on the host stops a container.
5. dryrun.sh's config check, in a container, on configs made by init: only the one with the script's settings and
   bug list passes.
6. dryrun.sh's attempt loop, copied out of the script and run with stub ask(), in_flight() and check() (no
   container): it stops, with a "dryrun stopped" line in the log, when both asks of an attempt fail, when a request is
   still in flight after them, or when a check fails, and goes on when only the first ask fails. dryrun.sh's own
   in_flight(), on the host, exits 3 for a ledger with a created request that has no done row, and 0 once it has one.
7. witness.check refuses a witness that names functools.wraps (the route past testgen.check_source to os) before any
   simulator runs, also when the name is spelled with fullwidth or other compatibility characters (Python reads them
   as the plain name; each such probe must get both the wraps reason and the compatibility-character reason), and
   own_rules refuses the plain name as a variable too, but not a name like n_wraps or a Greek letter. The
   compatibility-character rule alone refuses `import random as _\uff3fbuiltins\uff3f\uff3f` (fullwidth low lines:
   Python binds __builtins__ to random, so a function defined after it finds random's _os as a builtin, shown here
   first; check_source's ban on names containing "__" compares raw text). A coding
   declaration for utf-7 (line 1, line 2 after a comment, vim style, after a \\r line end, or after a lone \\r or a
   form feed and a \\r that open line 1, which tokenize.detect_encoding misses, so only the scan of the first two
   lines catches them) is refused before any simulator runs: Python's import of such a file runs a statement that a
   UTF-8 reading sees as a comment, shown here first (for line 1 and for both openings). Declarations for UTF-8
   (utf-8, UTF8, utf_8, utf-8-foo; Python reads utf-8-<name> as UTF-8, shown here first) are allowed; latin-1 is
   refused too; text that is not valid UTF-8 (a lone surrogate) is refused instead of crashing check_source. The
   certifier prompt certify.py builds lists no wraps among the allowed names and states the three rules; the
   auditor's witness for m0098 breaks none of them, and neither does any witness saved under results/hard_ab/gate1
   (outside tests/).
--certify, --dryrun and --witness swap in other versions (for example the pre-fix ones) to show what these checks
catch.
"""

import argparse
import fcntl
import hashlib
import io
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import tokenize
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
G1 = REPO / "results" / "hard_ab" / "gate1"
SCRATCH = Path("/Users/Shared/rtl-env-gen")
LABEL = "hard_ab_test=spend"
KEY = "gen_r3_opus/m0098"
UNIT = f"openai:fake-a|{KEY}|a1"
PROBE = """import json, os, sys
run = "/work/" + sys.argv[1]
print("PROBE " + json.dumps({"env_visible": os.path.exists("/work/.env"), "run_writable": os.access(run, os.W_OK),
      "ledger_writable": os.access(run + "/ledger.jsonl", os.W_OK), "checks_writable": os.access(run + "/checks", os.W_OK),
      "scripts_writable": os.access("/work/scripts", os.W_OK),
      "network_route": len([l for l in open("/proc/net/route").read().splitlines() if l.strip()]) > 1,
      "work": sorted(os.listdir("/work"))}))
"""


def docker(*args, timeout=1200):
    p = subprocess.run(["docker", "run", "--rm", "--network", "none", "--label", LABEL, *map(str, args)],
                       capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def hold(run):
    """Start a container that holds <run>/.lock (as an ask or check would) and return its id once it does."""
    p = subprocess.run(["docker", "run", "-d", "--rm", "--network", "none", "--label", LABEL, "-v", f"{run}:/r",
                        "rtl-env", "python3", "-B", "-c",
                        "import fcntl, os, time\nfd = os.open('/r/.lock', os.O_RDWR | os.O_CREAT)\n"
                        "fcntl.flock(fd, fcntl.LOCK_EX)\nprint('held', flush=True)\ntime.sleep(120)"],
                       capture_output=True, text=True, timeout=120)
    cid = p.stdout.strip()
    for _ in range(60):
        if "held" in subprocess.run(["docker", "logs", cid], capture_output=True, text=True).stdout:
            break
        time.sleep(1)
    return cid


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def functions(script, names):
    """The text of the named bash functions (from 'name() {' to the first line that is '}')."""
    lines, out = Path(script).read_text().splitlines(), []
    for name in names:
        if f"{name}() {{" not in [l.split("#")[0].strip() for l in lines]:
            continue
        start = next(i for i, l in enumerate(lines) if l.split("#")[0].strip() == f"{name}() {{")
        end = next(i for i in range(start, len(lines)) if lines[i] == "}")
        out += lines[start:end + 1]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--certify", default=str(HERE / "certify.py"))
    ap.add_argument("--dryrun", default=str(HERE / "dryrun.sh"))
    ap.add_argument("--witness", default=str(HERE / "witness.py"))
    a = ap.parse_args()
    fails = []

    def check(name, cond, detail=""):
        print(f"{'ok  ' if cond else 'FAIL'} {name} {detail}", flush=True)
        if not cond:
            fails.append(name)

    s = SCRATCH / f"test_spend_{secrets.token_hex(4)}"
    repo = s / "repo"
    holder = None
    try:
        skip = shutil.ignore_patterns("__pycache__", ".env")
        shutil.copytree(REPO / "scripts", repo / "scripts", ignore=skip)
        shutil.copytree(HERE, repo / "experiments" / "hard_ab", ignore=skip)
        shutil.copy(a.certify, repo / "experiments" / "hard_ab" / "certify.py")
        shutil.copy(a.witness, repo / "experiments" / "hard_ab" / "witness.py")
        shutil.copytree(REPO / "designs_nov15" / "gen_r3_opus", repo / "designs_nov15" / "gen_r3_opus", ignore=skip)
        sources = repo / "experiments" / "nov15" / "bugs" / "gen_r3_opus" / "sources"
        sources.mkdir(parents=True)
        shutil.copy(REPO / "experiments" / "nov15" / "bugs" / "gen_r3_opus" / "sources" / "m0098.v", sources)
        bug = next(b for b in json.loads((G1 / "certify_dryrun_bugs.json").read_text()) if b["key"] == KEY)
        t = repo / "results" / "t"
        t.mkdir(parents=True)
        (t / "bugs.json").write_text(json.dumps([bug], indent=1) + "\n")
        witness_text = (G1 / "check_d" / "audit" / "records" / "m0098_witness.py").read_text()
        for name, code in (("run", witness_text), ("run_env", witness_text), ("run_host", ""), ("run_lock", None)):
            rc, out = docker("-v", f"{repo}:/work", "-w", "/work", "rtl-env", "python3", "-B",
                             "experiments/hard_ab/certify.py", "init", f"results/t/{name}", "--bugs", "results/t/bugs.json",
                             "--model", "openai:fake-a:1.0:6.0", "--budget", "1", timeout=300)
            assert rc == 0, out
            if code is not None:            # check reads only sent and done rows
                rows = [{"event": "sent", "unit": UNIT, "req": f"{UNIT}#1", "worst": 0.01},
                        {"event": "done", "unit": UNIT, "req": f"{UNIT}#1", "model": "openai:fake-a", "key": KEY,
                         "attempt": 1, "status": "answered", "answer": "", "code": code, "cost": 0.001,
                         "rid": "resp_test"}]
                (t / name / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        written = lambda d: [str(p.relative_to(d)) for p in (d / "checks.jsonl", d / "checks" / "checks.jsonl")
                             if p.exists()]

        # 1. on the host
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/tmp"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        p = subprocess.run([sys.executable, "-B", str(repo / "experiments/hard_ab/certify.py"), "check",
                            str(t / "run_host")], capture_output=True, text=True, env=env, timeout=600)
        out = p.stdout + p.stderr
        check("host: check refuses", p.returncode != 0 and "refusing to run model-written tests" in out
              and "not inside a Docker container" in out, out.split(". Run it")[0][-160:])
        check("host: nothing written", not written(t / "run_host"), f"{written(t / 'run_host')}")

        # 2. the whole scratch repo mounted, with a dummy .env (a stand-in, never the real one)
        (repo / ".env").write_text("DUMMY_NOT_A_KEY=1\n")
        rc, out = docker("-v", f"{repo}:/work:ro", "-v", f"{t / 'run_env'}:/work/results/t/run_env", "-w", "/work",
                         "rtl-env", "python3", "-B", "experiments/hard_ab/certify.py", "check", "results/t/run_env")
        check(".env visible: check refuses", rc != 0 and "refusing to run model-written tests" in out
              and "API key is reachable" in out, out.split(". Run it")[0][-160:])
        check(".env visible: nothing written", not written(t / "run_env"), f"{written(t / 'run_env')}")

        # 3. dryrun.sh's check(), with a probe and then for real; the dummy .env is still in the scratch repo
        text = functions(a.dryrun, ("bug_dirs", "check"))
        check("dryrun.sh: check() found, one docker label to swap", text.count("--label hard_ab=certify") == 1,
              f"{text.count('--label hard_ab=certify')} labels")
        text = text.replace("--label hard_ab=certify", f"--label {LABEL}")
        benv = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
        benv.update(REPO=str(repo), RUN="results/t/run", LOG=str(s / "check.log"), BUGS="results/t/bugs.json")

        def run_check(fn_text):
            p = subprocess.run(["/bin/bash", "-c", f'set -u\ncd "$REPO" || exit 1\n{fn_text}check\n'],
                               capture_output=True, text=True, env=benv, timeout=1800)
            log = (s / "check.log").read_text() if (s / "check.log").exists() else ""
            return p.returncode, p.stdout + p.stderr + log

        (repo / "experiments" / "hard_ab" / "_probe_mounts.py").write_text(PROBE)
        cmd = 'python3 experiments/hard_ab/certify.py check "$RUN"'
        rc, out = run_check(text.replace(cmd, 'python3 -B experiments/hard_ab/_probe_mounts.py "$RUN"'))
        line = next((l for l in out.splitlines() if l.startswith("PROBE ")), None)
        probe = json.loads(line[6:]) if line else {}
        check("dryrun.sh check() mounts: no .env, run dir and ledger read-only, checks/ writable, no network",
              cmd in text and probe and not probe["env_visible"] and not probe["run_writable"]
              and not probe["ledger_writable"] and probe["checks_writable"] and not probe["scripts_writable"]
              and not probe["network_route"], f"{probe or out[-300:]}")
        before = {f: sha(t / "run" / f) for f in ("ledger.jsonl", "config.json")}
        (s / "check.log").unlink(missing_ok=True)
        rc, out = run_check(text)
        rows = [json.loads(l) for l in (t / "run" / "checks" / "checks.jsonl").read_text().splitlines()] \
            if (t / "run" / "checks" / "checks.jsonl").exists() else []
        check("dryrun.sh check(): runs, writes checks/checks.jsonl, the auditor's witness is certified",
              rc == 0 and [(r["unit"], r["ok"]) for r in rows] == [(UNIT, True)] and "CERTIFIED" in out
              and rows[0]["icarus"]["golden"] == "pass" and rows[0]["icarus"]["mutant"] == "fail",
              f"rc {rc}, rows {[(r['unit'], r['ok'], r.get('icarus', {}).get('golden'), r.get('icarus', {}).get('mutant'), r.get('icarus', {}).get('mutant_failure', '')[:80]) for r in rows]}")
        check("dryrun.sh check(): ledger and config unchanged, nothing at the old checks.jsonl",
              before == {f: sha(t / "run" / f) for f in before} and not (t / "run" / "checks.jsonl").exists())
        check("dryrun.sh check(): the dummy .env was in the scratch repo the whole time", (repo / ".env").exists())

        # 4. the run dir lock: across containers, and an ask on the host while a container holds it
        lock_run = t / "run_lock"
        last = lambda out: out.strip().splitlines()[-1:] if out.strip() else ""
        holder = hold(lock_run)
        ask = ("-v", f"{repo / 'scripts'}:/work/scripts:ro", "-v", f"{repo / 'experiments/hard_ab'}:/work/experiments/hard_ab:ro",
               "-v", f"{repo / 'designs_nov15/gen_r3_opus'}:/work/designs_nov15/gen_r3_opus:ro",
               "-v", f"{lock_run}:/work/results/t/run_lock", "-w", "/work", "rtl-env", "python3", "-B",
               "experiments/hard_ab/certify.py", "ask", "results/t/run_lock", "--attempt", "1", "--yes")
        rc, out = docker(*ask, timeout=300)
        check("lock across containers: a second ask exits without sending", rc != 0 and "is in use" in out
              and not (lock_run / "ledger.jsonl").exists(), last(out))
        (lock_run / "checks").mkdir()
        mounts = [x for d in ("scripts", "experiments/hard_ab", "designs_nov15/gen_r3_opus",
                              "experiments/nov15/bugs/gen_r3_opus") for x in ("-v", f"{repo / d}:/work/{d}:ro")]
        rc, out = docker(*mounts, "-v", f"{lock_run}:/work/results/t/run_lock:ro",
                         "-v", f"{lock_run / 'checks'}:/work/results/t/run_lock/checks", "-w", "/work", "rtl-env",
                         "python3", "-B", "experiments/hard_ab/certify.py", "check", "results/t/run_lock", timeout=300)
        check("lock across containers: a check exits without checking", rc != 0 and "is in use" in out
              and "nothing was checked" in out and not (lock_run / "checks" / "checks.jsonl").exists(), last(out))
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]    # closed again here: nothing listens, so a connection is refused at once
        henv = dict(env, OPENAI_API_KEY="stand-in-not-a-key", no_proxy="*",      # no proxy: straight to that port
                    OPENAI_BASE_URL=f"http://127.0.0.1:{port}/v1")
        before = sha(lock_run / "config.json")
        p = subprocess.run([sys.executable, "-B", str(repo / "experiments/hard_ab/certify.py"), "ask", str(lock_run),
                            "--attempt", "1", "--yes"], capture_output=True, text=True, env=henv, timeout=600)
        out = p.stdout + p.stderr
        check("host ask --yes with a key set, while a container holds the lock: refused, nothing sent or written",
              p.returncode != 0 and "only inside Docker" in out and "Nothing was sent" in out
              and not (lock_run / "ledger.jsonl").exists() and sha(lock_run / "config.json") == before, last(out))
        print(f"info: that host ask {'stopped at' if 'is in use' in out else 'got past'} the lock the container held",
              flush=True)
        subprocess.run(["docker", "kill", holder], capture_output=True, text=True, timeout=120)
        holder = None
        time.sleep(2)
        rc, out = docker(*ask, timeout=300)
        check("lock free: the ask gets past it (and stops at the missing key, nothing sent)",
              "is in use" not in out and "OPENAI_API_KEY is not set" in out and not (lock_run / "ledger.jsonl").exists(),
              last(out))
        fd = os.open(lock_run / ".lock", os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, out = docker("-v", f"{lock_run}:/r", "rtl-env", "python3", "-B", "-c",
                             "import fcntl, os\nfd = os.open('/r/.lock', os.O_RDWR)\ntry:\n"
                             "    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                             "    print('container: got the lock')\n"
                             "except BlockingIOError:\n    print('container: lock in use')", timeout=300)
        finally:
            os.close(fd)
        print(f"info: while this host process held {lock_run.name}/.lock, {out.strip()}", flush=True)

        # 5. dryrun.sh's config check (copied out of the script with its BUDGET, MODELS, MAX_OUTPUT and EFFORT), in
        #    a container, on configs made by init: only one with the script's settings and bug list passes
        lines = Path(a.dryrun).read_text().splitlines()
        settings = [l for l in lines if l.split("=")[0] in ("BUDGET", "MODELS", "MAX_OUTPUT", "EFFORT")]
        start = next((i for i, l in enumerate(lines) if l.startswith('python3 - "$RUN/config.json"')), None)
        block = "\n".join(lines[start:lines.index("EOF", start) + 1]) if start is not None else ""
        ask_text = functions(a.dryrun, ("ask",))
        check("dryrun.sh: ask() passes --budget $BUDGET", '--budget "$BUDGET"' in ask_text and "--yes" in ask_text)
        shutil.copy(G1 / "certify_dryrun_bugs.json", t / "dryrun_bugs.json")
        same = {"budget": '"$BUDGET"', "max_output": '"$MAX_OUTPUT"', "effort": '"$EFFORT"', "bugs": "$BUGS",
                "models": '--model "${MODELS[0]}" --model "${MODELS[1]}"'}
        variants = {"match": {}, "budget": {"budget": "10"}, "max_output": {"max_output": "30000"},
                    "effort": {"effort": "high"}, "bugs": {"bugs": "results/t/dryrun_bugs_short.json"},
                    "models": {"models": '--model "${MODELS[1]}" --model "${MODELS[0]}"'},             # order swapped
                    "price": {"models": '--model "${MODELS[0]}" --model "${MODELS[1]%:*}:99.0"'}}       # Terra's output price
        script = ["set -u", "cd /work", *settings, "LOG=results/t/cfg.log", "BUGS=results/t/dryrun_bugs.json",
                  "python3 -B -c 'import json, sys; json.dump(json.load(open(sys.argv[1]))[:-1], open(sys.argv[2], \"w\"))' "
                  "$BUGS results/t/dryrun_bugs_short.json"]
        for name, change in variants.items():
            v = {**same, **change}
            script += [f"python3 -B experiments/hard_ab/certify.py init results/t/cfg_{name} --bugs {v['bugs']} {v['models']} "
                       f"--budget {v['budget']} --max-output {v['max_output']} --effort {v['effort']} --jobs 4 > /dev/null"
                       f" || echo INIT_FAILED {name}",
                       f"RUN=results/t/cfg_{name}", f"( {block}\n)", f"echo RESULT {name} $?"]
        (repo / "results" / "t" / "cfg_test.sh").write_text("\n".join(script) + "\n")
        rc, out = docker("-v", f"{repo}:/work", "-w", "/work", "rtl-env", "bash", "results/t/cfg_test.sh", timeout=600)
        results = dict(l.split()[1:3] for l in out.splitlines() if l.startswith("RESULT "))
        log = (t / "cfg.log").read_text() if (t / "cfg.log").exists() else ""
        check("dryrun.sh config check: passes only the config with the script's settings and bug list",
              block and "INIT_FAILED" not in out and results == {n: "0" if n == "match" else "1" for n in variants},
              f"{results} {out.strip().splitlines()[-1:] if not results else ''}")
        named = [l.split("dryrun.sh in: ")[1].split(".")[0] for l in log.splitlines() if "dryrun.sh in: " in l]
        check("dryrun.sh config check: names what differs (a price is part of models)",
              named == ["budget", "max_output", "effort", "bugs", "models", "models"], f"{named}")

        # 6. dryrun.sh's attempt loop with stub ask() and check(), on the host (nothing runs but bash)
        start = next((i for i, l in enumerate(lines) if l == "for attempt in 1 2; do"), None)
        loop = "\n".join(lines[start:lines.index("done", start) + 1]) if start is not None else ""
        check("dryrun.sh: the attempt loop found", bool(loop))

        def run_loop(name, ask_rcs, check_rcs, inflight_rcs=(0, 0)):
            d = s / "loop" / name
            d.mkdir(parents=True)
            script = (f"set -u\nLOG={d}/log\nn=0; m=0; k=0\nASK=({' '.join(map(str, ask_rcs))})\n"
                      f"CHK=({' '.join(map(str, check_rcs))})\nINF=({' '.join(map(str, inflight_rcs))})\n"
                      f'ask() {{ echo "ask $1" >> {d}/calls; rc=${{ASK[$n]}}; n=$((n+1)); return $rc; }}\n'
                      f'in_flight() {{ echo inflight >> {d}/calls; rc=${{INF[$k]}}; k=$((k+1)); return $rc; }}\n'
                      f'check() {{ echo check >> {d}/calls; rc=${{CHK[$m]}}; m=$((m+1)); return $rc; }}\n'
                      f"{loop}\necho after >> {d}/calls\n")
            p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
            read = lambda f: (d / f).read_text().splitlines() if (d / f).exists() else []     # noqa: E731
            return p.returncode, read("calls"), [l.split("] ")[-1] for l in read("log")]
        full = ["ask 1", "ask 1", "inflight", "check", "ask 2", "ask 2", "inflight", "check", "after"]
        rc, calls, log = run_loop("ok", [0, 0, 0, 0], [0, 0])
        check("dryrun.sh loop: all asks and checks work: both attempts, no stop line", rc == 0 and calls == full
              and not log, f"rc {rc}, {calls}, {log}")
        rc, calls, log = run_loop("first_ask", [1, 0, 1, 0], [0, 0])
        check("dryrun.sh loop: only the first ask of each attempt fails: goes on", rc == 0 and calls == full
              and not log, f"rc {rc}, {calls}, {log}")
        rc, calls, log = run_loop("both_asks", [1, 2, 0, 0], [0, 0])
        check("dryrun.sh loop: both asks of attempt 1 fail: stops before the check, says why",
              rc == 1 and calls == ["ask 1", "ask 1"] and len(log) == 1
              and log[0].startswith("dryrun stopped: both asks of attempt 1 failed (exit 1, 2)"), f"rc {rc}, {calls}, {log}")
        rc, calls, log = run_loop("inflight1", [0, 137, 0, 0], [0, 0], [3, 0])
        check("dryrun.sh loop: a request of attempt 1 is still in flight after both asks: stops before the check",
              rc == 1 and calls == ["ask 1", "ask 1", "inflight"] and len(log) == 1
              and log[0].startswith("dryrun stopped: attempt 1 has requests still in flight after both asks (exit 3)"),
              f"rc {rc}, {calls}, {log}")
        rc, calls, log = run_loop("inflight2", [0, 0, 0, 1], [0, 0], [0, 3])
        check("dryrun.sh loop: a request of attempt 2 is still in flight after both asks: stops before its check",
              rc == 1 and calls == full[:7] and len(log) == 1
              and log[0].startswith("dryrun stopped: attempt 2 has requests still in flight after both asks (exit 3)"),
              f"rc {rc}, {calls}, {log}")
        rc, calls, log = run_loop("check1", [0, 0, 0, 0], [3, 0])
        check("dryrun.sh loop: the attempt-1 check fails: stops before attempt 2, says why",
              rc == 1 and calls == ["ask 1", "ask 1", "inflight", "check"] and len(log) == 1
              and log[0].startswith("dryrun stopped: the attempt 1 check failed (exit 3)"), f"rc {rc}, {calls}, {log}")
        rc, calls, log = run_loop("check2", [0, 0, 0, 0], [0, 5])
        check("dryrun.sh loop: the attempt-2 check fails: stops before the report, says why",
              rc == 1 and calls == full[:-1] and len(log) == 1
              and log[0].startswith("dryrun stopped: the attempt 2 check failed (exit 5)"), f"rc {rc}, {calls}, {log}")

        inflight_fn = functions(a.dryrun, ["in_flight"])
        check("dryrun.sh: in_flight() found", "in_flight() {" in inflight_fn)
        if "in_flight() {" in inflight_fn:
            u = "openai:fake-a|gen_r3_opus/m0098|a1"
            fl = t / "run_inflight"
            fl.mkdir()
            rows = [{"event": "sent", "unit": u, "req": f"{u}#1", "worst": 0.01},
                    {"event": "created", "unit": u, "req": f"{u}#1", "rid": "resp_x"}]
            res = []
            for extra in ([], [{"event": "done", "unit": u, "req": f"{u}#1", "status": "answered", "cost": 0.001}]):
                (fl / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows + extra))
                p = subprocess.run(["bash", "-c", f"set -u\nRUN=results/t/run_inflight\n{inflight_fn}\nin_flight"],
                                   cwd=repo, capture_output=True, text=True, timeout=120)
                res.append((p.returncode, p.stdout.strip(), p.stderr.strip()[-300:]))
            check("dryrun.sh in_flight(): a created request with no done row exits 3; with its done row, 0",
                  [r[:2] for r in res] == [(3, "in flight: 1 requests"), (0, "in flight: 0 requests")], f"{res}")

        # 7. witness.check's own rules (no simulator runs for a refused witness), from the scratch repo's witness.py
        sys.path.insert(0, str(repo / "experiments" / "hard_ab"))
        import witness
        g = (REPO / "designs_nov15" / "gen_r3_opus" / "gen_timer.v").read_text()
        probe = ("import functools\nimport random\n\ng = '_' + '_glob' + 'als_' + '_'\n\n\ndef mine():\n    pass\n\n\n"
                 "functools.wraps(random.randint, assigned=(), updated=(g,))(mine)\nREACHED = _os.getcwd()\n")
        WRAPS, COMPAT = "name wraps", "name spelled with compatibility characters"
        CODING, NOT_UTF8 = "coding declaration for an encoding other than UTF-8", "text that is not valid UTF-8"

        def reasons(refused):
            return sorted(x.split(" (")[0] for x in refused)

        r = witness.check(g, g, probe, "gen_timer")
        check("witness: functools.wraps is refused before any simulator runs (check_source alone allows it)",
              r.get("ok") is False and reasons(r.get("refused", [])) == [WRAPS] and "icarus" not in r
              and witness.check_source(probe) == [], f"{r}")
        fw = "".join(chr(0xFF00 + ord(c) - 0x20) for c in "wraps")             # fullwidth letters
        mb = "".join(chr(0x1D41A + ord(c) - ord("a")) for c in "wraps")         # mathematical bold letters
        for name, src in (("fullwidth attribute", probe.replace("functools.wraps", f"functools.{fw}")),
                          ("fullwidth from-import", probe.replace("import functools\n", f"from functools import {fw}\n")
                           .replace("functools.wraps", fw)),
                          ("math-bold attribute", probe.replace("functools.wraps", f"functools.{mb}"))):
            r = witness.check(g, g, src, "gen_timer")
            check(f"witness: functools.wraps spelled with {name} is refused before any simulator runs, by the wraps "
                  "rule (after NFKC) and the compatibility-character rule",
                  r.get("ok") is False and reasons(r.get("refused", [])) == [COMPAT, WRAPS] and "icarus" not in r
                  and witness.check_source(src) == [], f"{r}")
        plain = "import cocotb\n\n\n@cocotb.test()\nasync def t(dut):\n    wraps = 0\n    assert wraps == 0\n"
        check("witness: the plain name wraps (a variable) is refused too, as the prompt says",
              reasons(witness.own_rules(plain)) == [WRAPS] and witness.check_source(plain) == [])
        fine = "import cocotb\n\n\n@cocotb.test()\nasync def t(dut):\n    n_wraps = 0\n    \u03bc = 1\n"
        check("witness: n_wraps and a Greek letter are allowed", witness.own_rules(fine) == [], f"{witness.own_rules(fine)}")
        low = "\uff3f"                          # FULLWIDTH LOW LINE: NFKC reads it as "_" (valid after a name's start)
        alias = f"import random as _{low}builtins{low}{low}\n\n\ndef where():\n    return _os.getcwd()\n"
        bd = t / "builtins_import"
        bd.mkdir()
        (bd / "m.py").write_text(alias + "\n\nREACHED = where()\n")
        p = subprocess.run([sys.executable, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import m; "
                            "print(type(m.REACHED).__name__, bool(m.REACHED))", str(bd)],
                           capture_output=True, text=True, timeout=120)
        check("python: after `import random as _\uff3fbuiltins\uff3f\uff3f`, a function reaches os.getcwd() through "
              "random's _os", p.stdout.strip() == "str True", f"rc {p.returncode} {p.stdout[-200:]} {p.stderr[-300:]}")
        src = "import cocotb\n" + alias + "\n\n@cocotb.test()\nasync def t(dut):\n    assert where()\n"
        r = witness.check(g, g, src, "gen_timer")
        check("witness: `import random as _\uff3fbuiltins\uff3f\uff3f` is refused by the compatibility-character "
              "rule alone, before any simulator runs (check_source alone allows it)",
              r.get("ok") is False and reasons(r.get("refused", [])) == [COMPAT] and "icarus" not in r
              and witness.check_source(src) == [], f"{r}")
        hid = "#+AAo-REACHED = 1+AAo-"       # utf-7: a comment, then "REACHED = 1" on its own line; UTF-8: one comment
        cd = t / "coding_import"
        cd.mkdir()
        (cd / "m.py").write_text("# coding: utf-7\n" + hid + "\n")
        p = subprocess.run([sys.executable, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import m; "
                            "print(m.REACHED)", str(cd)], capture_output=True, text=True, timeout=120)
        check("python: importing a file whose line 1 declares utf-7 runs a statement that UTF-8 reads as a comment",
              p.stdout.strip() == "1", f"rc {p.returncode} {p.stdout[-200:]} {p.stderr[-300:]}")
        body = "import cocotb\n" + hid + "\n\n\n@cocotb.test()\nasync def t(dut):\n    assert REACHED == 1\n"
        for name, src in (("on line 1", "# coding: utf-7\n" + body),
                          ("on line 2, after a comment", "# a witness\n# coding: utf-7\n" + body),
                          ("in vim style", "# vim: set fileencoding=utf-7 :\n" + body),
                          ("after a \\r line end", "# a witness\r# coding: utf-7\r" + body)):
            r = witness.check(g, g, src, "gen_timer")
            check(f"witness: a utf-7 coding declaration {name} is refused before any simulator runs (check_source "
                  "alone allows it)",
                  r.get("ok") is False and reasons(r.get("refused", [])) == [CODING] and "icarus" not in r
                  and witness.check_source(src) == [], f"{r}")
        # Two openings only the scan of the first two lines catches: tokenize.detect_encoding splits at \n alone and
        # skips line 1 as blank, but Python's import also ends a line at \r and reads the declaration as line 2.
        for k, (name, opening) in enumerate((("a lone \\r", "\r# coding: utf-7\n"),
                                             ("a form feed and a \\r", "\x0c\r# coding: utf-7\n"))):
            sd = t / f"coding_scan_{k}"
            sd.mkdir()
            (sd / "m.py").write_bytes((opening + hid + "\n").encode())
            p = subprocess.run([sys.executable, "-I", "-B", "-c",
                                "import sys; sys.path.insert(0, sys.argv[1]); import m; print(m.REACHED)", str(sd)],
                               capture_output=True, text=True, timeout=120)
            src = opening + body
            enc = tokenize.detect_encoding(io.BytesIO(src.encode()).readline)[0]
            r = witness.check(g, g, src, "gen_timer")
            check(f"witness: a utf-7 coding declaration after {name} that opens line 1 is refused before any "
                  "simulator runs (Python's import runs the hidden statement; tokenize.detect_encoding says utf-8, so "
                  "only the scan of the first two lines catches it; check_source alone allows it)",
                  p.stdout.strip() == "1" and enc == "utf-8" and r.get("ok") is False
                  and reasons(r.get("refused", [])) == [CODING] and "icarus" not in r
                  and witness.check_source(src) == [],
                  f"import rc {p.returncode} {p.stdout[-100:]!r} {p.stderr[-200:]!r}; detect_encoding {enc}; {r}")
        ud = t / "coding_utf8_suffix"
        ud.mkdir()
        (ud / "m.py").write_bytes("# coding: utf-8-foo\nX = '\u00e9'\n".encode())
        p = subprocess.run([sys.executable, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import m; "
                            "print(len(m.X))", str(ud)], capture_output=True, text=True, timeout=120)
        check("python: a file whose line 1 declares utf-8-foo is read as UTF-8 (\u00e9 is one character)",
              p.stdout.strip() == "1", f"rc {p.returncode} {p.stdout[-200:]} {p.stderr[-300:]}")
        for decl in ("# -*- coding: utf-8 -*-", "# coding: UTF8", "# vim: set fileencoding=utf_8 :",
                     "# coding: utf-8-foo"):
            check(f"witness: the coding declaration {decl!r} (UTF-8) is allowed",
                  witness.own_rules(decl + "\n" + fine) == [], f"{witness.own_rules(decl + chr(10) + fine)}")
        check("witness: a coding declaration for latin-1 is refused too (any encoding but UTF-8)",
              reasons(witness.own_rules("# coding: latin-1\n" + fine)) == [CODING])
        try:
            r = witness.check(g, g, "import cocotb\nX = '\ud800'\n", "gen_timer")
        except Exception as e:
            r = {"raised": f"{type(e).__name__}: {e}"}
        check("witness: text that is not valid UTF-8 (a lone surrogate) is refused, not a crash",
              r.get("ok") is False and reasons(r.get("refused", [])) == [NOT_UTF8] and "icarus" not in r, f"{r}")
        p = subprocess.run([sys.executable, "-B", "-c",
                            "import json, sys\nsys.path.insert(0, 'experiments/hard_ab')\nimport certify\n"
                            "b = json.load(open('results/t/bugs.json'))[0]\nprint(certify.build_prompt(b))"],
                           cwd=repo, capture_output=True, text=True, timeout=300)
        api = [l for l in p.stdout.splitlines() if l.strip().startswith("functools:")]
        check("certifier prompt: functools lists no wraps, and the banned list names wraps, compatibility "
              "characters and a coding declaration for any encoding but UTF-8",
              p.returncode == 0 and len(api) == 1 and "wraps" not in api[0] and "the name wraps anywhere" in p.stdout
              and "compatibility characters" in p.stdout and "declaration for any encoding but UTF-8" in p.stdout,
              f"rc {p.returncode} {api} {p.stderr[-300:]}")
        check("witness: the auditor's m0098 witness breaks none of hard_ab's own rules and names no wraps",
              witness.own_rules(witness_text) == [] and "wraps" not in witness_text)
        files = sorted(f for f in G1.rglob("*_witness.py") if "tests" not in f.relative_to(G1).parts)
        bad = [str(f.relative_to(G1)) for f in files
               if witness.own_rules(f.read_text()) or "wraps" in f.read_text()]
        folders = {}
        for f in files:
            folders[str(f.parent.relative_to(G1))] = folders.get(str(f.parent.relative_to(G1)), 0) + 1
        check(f"witness: none of the {len(files)} witnesses saved under results/hard_ab/gate1 (not tests/) breaks "
              "hard_ab's own rules or names wraps",
              len(files) > 0 and not bad, f"{folders}, refused {bad}")
    finally:
        if holder:
            subprocess.run(["docker", "kill", holder], capture_output=True, text=True, timeout=120)
        subprocess.run(["chflags", "-R", "nouchg", str(s)], capture_output=True)
        shutil.rmtree(s, ignore_errors=True)
    print("\nALL OK" if not fails else f"\nFAILED: {fails}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
