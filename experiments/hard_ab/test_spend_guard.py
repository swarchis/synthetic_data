#!/usr/bin/env python3
"""Spend-guard checks for certify.py against a fake OpenAI server (hard_ab GATE 1, check (c)). No real requests.

    docker run --rm --network none --label hard_ab_test=spend -v "$(pwd)/scripts":/work/scripts:ro \
        -v "$(pwd)/experiments/hard_ab":/work/experiments/hard_ab:ro \
        -v "$(pwd)/designs_nov15/gen_r3_opus":/work/designs_nov15/gen_r3_opus:ro -w /work rtl-env \
        python3 -B experiments/hard_ab/test_spend_guard.py

(The whole repo mounted at /work:ro works too, but then .env is in the container.) The server is
scripts/check_agent_spend.py's fake, billing the same way (its own tally is the ground truth), plus OpenAI's
background mode: POST /responses answers "queued" and the result comes from GET /responses/<id>, so certify.py's
polling runs. It records each request body and each cancel (POST /responses/<id>/cancel), and can fail chosen polls.
Its "greedy" mode bills every request at the guard's own worst case or near it.
Checks: the server's bill never exceeds the budget; certify.py's ledger equals the server's bill (failed requests
are charged their worst case, so the ledger may only be higher); a resume never sends a finished request again; a
request that was sent and never created counts its worst case and is retried at most once; a request OpenAI created
before a crash is polled to its end on resume, with no second request, and if it ends in an error it is booked at its
worst case and retried once in the same ask; a poll that gets HTTP 503 is retried and
billed once; a give-up cancels the response and records its id; a unit that failed twice is not asked again;
attempt 2 goes only to bugs whose attempt-1 check failed, never to unchecked ones; failures stop the ask after 3 in a
row; without --yes nothing is sent and config.json is unchanged; NaN or infinite budgets and prices are refused; a
second process cannot use a locked run dir; outside Docker (simulated here: certify.DOCKERENV points nowhere) ask --yes
sends and polls nothing, even with a key set, since Docker Desktop does not share the lock with the host
(test_certify_check.py runs the real host case); units go bug by bug, then model; the report's groups; the request
body equals llm.ask_openai's; check refuses outside isolation (test_certify_check.py runs the check container itself).
"""

import fcntl
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(HERE))
import check_agent_spend as cas          # noqa: E402
import llm                               # noqa: E402
import run_testgen                       # noqa: E402
import certify as C                      # noqa: E402

CERTIFY = HERE / "certify.py"
BUGS = [{"key": f"gen_r3_opus/m{i:04d}", "design": "designs_nov15/gen_r3_opus", "bugs": "experiments/nov15/bugs/gen_r3_opus",
         "idx": i, "tier": "hard", "op": "x", "effect": f"Test effect text {i}."} for i in (98, 240, 144, 103)]
MODELS = ["openai:fake-a:1.0:6.0", "openai:fake-b:1.0:6.0"]      # the fake bills at cas.PRICE_IN, cas.PRICE_OUT
NAMES = [m.rsplit(":", 2)[0] for m in MODELS]
OUTSIDE_DOCKER = """import sys
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
import certify
certify.DOCKERENV = Path("/nonexistent/.dockerenv")     # as on the host, where /.dockerenv does not exist
certify.main()
"""


class Fake(cas.Fake):
    def __init__(self):
        super().__init__()
        self.stored, self.polls, self.cancels, self.poll_errors, self.bodies = {}, 0, [], [], []

    def respond(self, body):
        with self.lock:
            self.bodies.append(body)
        code, out = super().respond(body)               # bills exactly as check_agent_spend's fake does
        if code != 200:
            return code, out
        out["output"] = [{"type": "message", "content": [{"type": "output_text",
                                                          "text": "```python\nimport cocotb\n```"}]}]
        if body.get("background"):
            with self.lock:
                self.stored[out["id"]] = out
            return 200, {"id": out["id"], "status": "queued"}
        return code, out


FAKE = Fake()


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, out):
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        parts = self.path.rstrip("/").split("/")
        if parts[-1] == "cancel":
            with FAKE.lock:
                FAKE.cancels.append(parts[-2])
                if parts[-2] in FAKE.stored:
                    FAKE.stored[parts[-2]] = {**FAKE.stored[parts[-2]], "status": "cancelled"}
            return self.reply(200, {"id": parts[-2], "status": "cancelled"})
        self.reply(*FAKE.respond(body))

    def do_GET(self):
        rid = self.path.rstrip("/").split("/")[-1]
        with FAKE.lock:
            FAKE.polls += 1
            err = FAKE.poll_errors.pop(0) if FAKE.poll_errors else None
            out = FAKE.stored.get(rid)
        if err:
            return self.reply(err, {"error": f"injected HTTP {err}"})
        self.reply(200, out) if out else self.reply(404, {"error": "unknown id"})

    def log_message(self, *a):
        pass


def certify(*args, port, key=True, outside_docker=False):
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env.update(OPENAI_BASE_URL=f"http://127.0.0.1:{port}/v1", PYTHONDONTWRITEBYTECODE="1")
    if key:
        env["OPENAI_API_KEY"] = "fake"
    cmd = ["-c", OUTSIDE_DOCKER, str(HERE)] if outside_docker else [str(CERTIFY)]
    p = subprocess.run([sys.executable, "-B", *cmd, *map(str, args)], capture_output=True, text=True,
                       env=env, cwd=REPO, timeout=1800)
    return p.stdout + p.stderr


def ledger(d):
    rows = [json.loads(l) for l in (d / "ledger.jsonl").read_text().splitlines()] if (d / "ledger.jsonl").exists() else []
    return rows


def ledger_spent(d):
    return C.Ledger(d).state()[0]


def unit(name, bug, attempt=1):
    return f"{name}|{bug['key']}|a{attempt}"


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    random.seed(0)
    fails = []
    tmp = Path(tempfile.mkdtemp())
    (tmp / "bugs.json").write_text(json.dumps(BUGS))

    def check(name, cond, detail=""):
        print(f"{'ok  ' if cond else 'FAIL'} {name} {detail}", flush=True)
        if not cond:
            fails.append(name)

    def init(name, budget, max_output=2000, jobs=4, bugs=None, models=None):
        d = tmp / name
        (tmp / f"{name}_bugs.json").write_text(json.dumps(bugs or BUGS))
        out = certify("init", d, "--bugs", tmp / f"{name}_bugs.json",
                      *sum((["--model", m] for m in models or MODELS), []),
                      "--budget", budget, "--max-output", max_output, "--jobs", jobs, port=port)
        assert (d / "config.json").exists(), out
        return d

    def reset(mode):
        FAKE.billed, FAKE.requests, FAKE.mode, FAKE.polls = 0.0, 0, mode, 0
        FAKE.cancels, FAKE.poll_errors, FAKE.bodies = [], [], []

    def normal():
        # 1. normal billing, ample budget: every request answered once, ledger == bill, polling exercised
        reset("agent")
        d = init("normal", 5)
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        rows = ledger(d)
        answered = [r for r in rows if r["event"] == "done" and r["status"] == "answered"]
        check("normal: 8 requests, 8 answered", FAKE.requests == 8 and len(answered) == 8,
              f"{FAKE.requests} requests, {len(answered)} answered")
        check("normal: ledger == server bill", abs(ledger_spent(d) - FAKE.billed) < 1e-9,
              f"{ledger_spent(d):.6f} vs {FAKE.billed:.6f}")
        check("normal: background polling used", FAKE.polls >= 8, f"{FAKE.polls} polls")
        check("normal: code extracted", all(r.get("code") for r in answered))
        created = {r["req"]: (i, r["rid"]) for i, r in enumerate(rows) if r["event"] == "created"}
        check("normal: each response id is in a created row before its done row, and in the done row",
              all(r["req"] in created and created[r["req"]][0] < rows.index(r) and r.get("rid") == created[r["req"]][1]
                  for r in answered), f"{len(created)} created rows")
        prompt = C.build_prompt(BUGS[0])
        sent_body = [b for b in FAKE.bodies if b.get("model") == "fake-a" and b.get("input") == prompt]
        seen = {}

        def capture(url, body, headers, timeout):
            seen.update(body=body)
            raise RuntimeError("captured, not sent")

        orig, llm.post = llm.post, capture
        try:
            llm.ask_openai("fake-a", run_testgen.SYSTEM, prompt, 2000, "medium")
        except llm.RequestFailed:
            pass
        finally:
            llm.post = orig
        check("normal: request body == llm.ask_openai's", len(sent_body) == 1 and sent_body[0] == seen.get("body"),
              f"{sorted(sent_body[0]) if sent_body else None} vs {sorted(seen.get('body') or {})}")
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        check("normal: resume sends nothing new", FAKE.requests == 8, f"{FAKE.requests} requests")

    def tight():
        # 2. greedy billing, tight budget: stops early and never over; resume with the same budget sends nothing;
        #    a raised budget finishes the rest without re-sending a finished request
        reset("greedy")
        d = init("tight", 0.1)
        worst = json.loads(certify("ask", d, "--attempt", 1, port=port).split("worst case")[1].split("$")[1].split()[0])
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        check("tight: stopped early", "STOPPED" in out and FAKE.requests < 8, f"{FAKE.requests} requests")
        check("tight: server bill <= budget", FAKE.billed <= 0.1 + 1e-9, f"${FAKE.billed:.4f} (8 requests worst ${worst})")
        check("tight: ledger == server bill", abs(ledger_spent(d) - FAKE.billed) < 1e-9,
              f"{ledger_spent(d):.6f} vs {FAKE.billed:.6f}")
        n1 = FAKE.requests
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        check("tight resume, same budget: nothing sent, bill <= budget", FAKE.requests == n1
              and FAKE.billed <= 0.1 + 1e-9, f"{FAKE.requests} requests, ${FAKE.billed:.4f}")
        out = certify("ask", d, "--attempt", 1, "--yes", "--budget", 5, port=port)
        done = [r for r in ledger(d) if r["event"] == "done" and r["status"] == "answered"]
        check("tight resume, raised budget: all 8 answered, none twice",
              FAKE.requests == 8 and len(done) == 8 and len({r["unit"] for r in done}) == 8,
              f"{FAKE.requests} requests, {len(done)} answered")
        check("tight: total ledger == server bill", abs(ledger_spent(d) - FAKE.billed) < 1e-9)
        check("greedy: each request billed at most its reserved worst case",
              all(r["cost"] <= next(s["worst"] for s in ledger(d) if s["event"] == "sent" and s["req"] == r["req"]) + 1e-12
                  for r in done))

    def errors():
        # 3. server errors: stops after 3 in a row, at most one wave, failed requests charged their worst case
        reset("error")
        d = init("errors", 5)
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        rows = ledger(d)
        errs = [r for r in rows if r["event"] == "done" and r["status"] == "error"]
        check("errors: ask stops", "errors in a row" in out, out[-300:])
        check("errors: few requests", FAKE.requests <= 4 + 3, f"{FAKE.requests} requests")
        check("errors: failed requests charged their worst case", errs and ledger_spent(d) >= FAKE.billed and all(
            r["cost"] > 0 and r["cost"] == next(s["worst"] for s in rows if s["event"] == "sent" and s["req"] == r["req"])
            for r in errs))
        reset("agent")
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        per_unit = {}
        for r in ledger(d):
            if r["event"] == "sent":
                per_unit[r["unit"]] = per_unit.get(r["unit"], 0) + 1
        check("errors: at most 2 requests per bug and attempt", max(per_unit.values()) <= 2, f"{per_unit}")

    def twice():
        # 3b. a unit whose two requests both failed is never asked a third time, even once the server works
        reset("error")
        d = init("twice", 5, bugs=BUGS[:1], models=MODELS[:1])
        for _ in range(3):
            certify("ask", d, "--attempt", 1, "--yes", port=port)
        n_err = FAKE.requests
        reset("agent")
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        sent = sum(r["event"] == "sent" for r in ledger(d))
        check("twice: a unit that failed twice is not asked a third time", n_err == 2 and FAKE.requests == 0
              and sent == 2, f"{n_err} failed requests, then {FAKE.requests}; {sent} sent rows")

    def crash_sent():
        # 4. a request sent and never created (a crash): worst case counted, retried at most once
        reset("agent")
        d = init("crash", 5)
        u = unit(NAMES[0], BUGS[0])
        (d / "ledger.jsonl").write_text(json.dumps({"event": "sent", "unit": u, "req": f"{u}#1", "worst": 0.5}) + "\n")
        check("crash: open request counted at its worst case", abs(ledger_spent(d) - 0.5) < 1e-12)
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        sent_u = sum(r["event"] == "sent" and r["unit"] == u for r in ledger(d))
        check("crash: retried once, not more", sent_u == 2 and FAKE.requests == 8, f"{sent_u} sent, {FAKE.requests} requests")

    def crash_created():
        # 4b. a crash after OpenAI created the response (ledger: sent and created; the fake still has it): the resume
        #     polls that response to its end, sends no second request for the unit, and bills it once
        reset("agent")
        d = init("created", 5)
        u = unit(NAMES[0], BUGS[0])
        prompt = C.build_prompt(BUGS[0])
        _, first = FAKE.respond({"model": "fake-a", "instructions": run_testgen.SYSTEM, "input": prompt,
                                 "max_output_tokens": 2000, "reasoning": {"effort": "medium"}, "background": True})
        rid = first["id"]
        (d / "ledger.jsonl").write_text(json.dumps({"event": "sent", "unit": u, "req": f"{u}#1", "worst": 0.5}) + "\n"
                                        + json.dumps({"event": "created", "unit": u, "req": f"{u}#1", "rid": rid}) + "\n")
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        rows = ledger(d)
        done_u = [r for r in rows if r["event"] == "done" and r["unit"] == u]
        posts_u = sum(b.get("model") == "fake-a" and b.get("input") == prompt for b in FAKE.bodies)
        sent_u = sum(r["event"] == "sent" and r["unit"] == u for r in rows)
        check("created: resumed by polling its id, no second request",
              FAKE.requests == 8 and posts_u == 1 and sent_u == 1 and len(done_u) == 1
              and done_u[0]["status"] == "answered" and done_u[0].get("rid") == rid,
              f"{FAKE.requests} requests, {posts_u} for the unit, done {[(r['status'], r.get('rid')) for r in done_u]}")
        check("created: one bill, ledger == server bill", abs(ledger_spent(d) - FAKE.billed) < 1e-9,
              f"{ledger_spent(d):.6f} vs {FAKE.billed:.6f}")
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        check("created: the next resume sends nothing", FAKE.requests == 8, f"{FAKE.requests} requests")

    def created_error():
        # 4c. as 4b, but the collected response ends in an error (its poll gets HTTP 400): the resume cancels it, books
        #     it as an error at its worst case with its id, and retries the unit once in the same ask (#2)
        reset("agent")
        d = init("created_error", 5, bugs=BUGS[:1], models=MODELS[:1], jobs=1)
        u = unit(NAMES[0], BUGS[0])
        prompt = C.build_prompt(BUGS[0])
        _, first = FAKE.respond({"model": "fake-a", "instructions": run_testgen.SYSTEM, "input": prompt,
                                 "max_output_tokens": 2000, "reasoning": {"effort": "medium"}, "background": True})
        rid = first["id"]
        (d / "ledger.jsonl").write_text(json.dumps({"event": "sent", "unit": u, "req": f"{u}#1", "worst": 0.5}) + "\n"
                                        + json.dumps({"event": "created", "unit": u, "req": f"{u}#1", "rid": rid}) + "\n")
        FAKE.poll_errors = [400]
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        rows = ledger(d)
        sent = [r["req"] for r in rows if r["event"] == "sent"]
        done = {r["req"]: r for r in rows if r["event"] == "done"}
        d1, d2 = done.get(f"{u}#1", {}), done.get(f"{u}#2", {})
        check("created, then an error: cancelled, booked at its worst case with its id, retried once in the same ask",
              not FAKE.poll_errors and FAKE.cancels == [rid] and sent == [f"{u}#1", f"{u}#2"]
              and d1.get("status") == "error" and d1.get("cost") == 0.5 and d1.get("rid") == rid
              and d2.get("status") == "answered" and FAKE.requests == 2,
              f"{FAKE.requests} requests, sent {sent}, cancels {FAKE.cancels}, "
              f"done {[(k, r['status'], r.get('cost'), r.get('rid')) for k, r in done.items()]}")
        check("created, then an error: the ledger is at least the server bill (the error at its worst case)",
              ledger_spent(d) >= FAKE.billed - 1e-9, f"{ledger_spent(d):.6f} vs {FAKE.billed:.6f}")
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        check("created, then an error: the next resume sends nothing", FAKE.requests == 2, f"{FAKE.requests} requests")

    def poll_503():
        # 5. one poll gets HTTP 503: retried after a backoff, every request answered and billed once
        reset("agent")
        d = init("poll503", 5)
        FAKE.poll_errors = [503]
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        answered = [r for r in ledger(d) if r["event"] == "done" and r["status"] == "answered"]
        check("503: the poll error is retried, 8 requests, 8 answered", not FAKE.poll_errors and FAKE.requests == 8
              and len(answered) == 8, f"{FAKE.requests} requests, {len(answered)} answered")
        check("503: ledger == server bill, nothing cancelled", abs(ledger_spent(d) - FAKE.billed) < 1e-9
              and not FAKE.cancels, f"{ledger_spent(d):.6f} vs {FAKE.billed:.6f}, cancels {FAKE.cancels}")
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        check("503: the resume sends nothing", FAKE.requests == 8, f"{FAKE.requests} requests")

    def give_up():
        # 6. a poll gets a non-transient error (HTTP 400): the response is cancelled and the done row keeps its id
        reset("agent")
        d = init("giveup", 5, bugs=BUGS[:1], models=MODELS[:1], jobs=1)
        FAKE.poll_errors = [400]
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        rows = ledger(d)
        sent = [r for r in rows if r["event"] == "sent"]
        rid = next((r["rid"] for r in rows if r["event"] == "created"), None)
        done = [r for r in rows if r["event"] == "done"]
        check("give-up: the response is cancelled", rid is not None and FAKE.cancels == [rid],
              f"cancels {FAKE.cancels}, created {rid}")
        check("give-up: done row is an error with the rid, charged its worst case",
              len(done) == 1 and done[0]["status"] == "error" and done[0].get("rid") == rid
              and len(sent) == 1 and done[0]["cost"] == sent[0]["worst"],
              f"{[(r['status'], r.get('rid'), r['cost']) for r in done]}")

    def attempt2():
        # 7. attempt 2 only for bugs whose attempt-1 check failed (old and new checks files), never for a unit whose
        #    attempt-1 answer was not checked; no attempt 3
        reset("agent")
        d = tmp / "normal"
        old = [{"unit": unit(NAMES[0], BUGS[0]), "ok": False}]
        new = [{"unit": unit(NAMES[0], BUGS[1]), "ok": True}, {"unit": unit(NAMES[1], BUGS[0]), "ok": False}]
        (d / "checks.jsonl").write_text("".join(json.dumps(c) + "\n" for c in old))
        (d / "checks").mkdir(exist_ok=True)
        (d / "checks" / "checks.jsonl").write_text("".join(json.dumps(c) + "\n" for c in new))
        out = certify("ask", d, "--attempt", 2, "--yes", port=port)
        a2 = {r["unit"] for r in ledger(d) if r["event"] == "sent" and r["unit"].endswith("|a2")}
        want = {c["unit"][:-1] + "2" for c in old + new if not c["ok"]}
        unchecked = {unit(n, b, 2) for n in NAMES for b in BUGS} - {c["unit"][:-1] + "2" for c in old + new}
        check("attempt 2: never for an unchecked attempt-1 answer", not (a2 & unchecked), f"{sorted(a2 & unchecked)}")
        check("attempt 2: exactly the failed attempt-1 checks (both checks files)", a2 == want, f"{sorted(a2)}")
        out = certify("ask", d, "--attempt", 3, "--yes", port=port)
        check("attempt 3 refused", "--attempt must be 1 to 2" in out and FAKE.requests == len(want))

    def preview():
        # 8. no --yes: nothing sent; --budget without --yes (or without a key) leaves config.json unchanged
        reset("agent")
        d = init("dry", 5)
        before = (d / "config.json").read_bytes()
        out = certify("ask", d, "--attempt", 1, port=port)
        check("dry run: nothing sent", FAKE.requests == 0 and "Estimate only" in out and not (d / "ledger.jsonl").exists(),
              out[-200:])
        out = certify("ask", d, "--attempt", 1, "--budget", 10, port=port)
        check("--budget without --yes: shown in the estimate, config.json unchanged, nothing sent",
              "budget         $10.00" in out and (d / "config.json").read_bytes() == before and FAKE.requests == 0,
              out[-120:])
        out = certify("ask", d, "--attempt", 1, "--budget", 10, "--yes", port=port, key=False)
        check("--budget --yes without a key: config.json unchanged, nothing sent", "OPENAI_API_KEY is not set" in out
              and (d / "config.json").read_bytes() == before and FAKE.requests == 0, out[-120:])

    def bad_numbers():
        # 9. NaN or infinite budgets and prices (and a max_output of 0) are refused; nothing is written or sent
        reset("agent")
        for name, model, budget, max_output in (("nan_budget", MODELS[0], "nan", 2000), ("inf_budget", MODELS[0], "inf", 2000),
                                                ("nan_price", "openai:fake-a:nan:6.0", 5, 2000),
                                                ("inf_price", "openai:fake-a:1.0:inf", 5, 2000),
                                                ("zero_output", MODELS[0], 5, 0)):
            d = tmp / name
            out = certify("init", d, "--bugs", tmp / "bugs.json", "--model", model, "--budget", budget,
                          "--max-output", max_output, port=port)
            check(f"{name}: init refused", not (d / "config.json").exists() and "must be positive" in out, out[-150:])
        d = init("nan_ask", 5)
        before = (d / "config.json").read_bytes()
        for budget in ("nan", "inf", "-1"):
            out = certify("ask", d, "--attempt", 1, "--budget", budget, "--yes", port=port)
            check(f"ask --budget {budget}: refused, nothing sent, config.json unchanged", "must be positive" in out
                  and FAKE.requests == 0 and (d / "config.json").read_bytes() == before
                  and not (d / "ledger.jsonl").exists(), out[-150:])

    def lock():
        # 10. while another process holds <run_dir>/.lock, an ask exits without sending; afterwards it runs
        reset("agent")
        d = init("lock", 5)
        fd = os.open(d / ".lock", os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        finally:
            os.close(fd)
        check("lock: a second ask exits without sending", "in use" in out and FAKE.requests == 0
              and not (d / "ledger.jsonl").exists(), out[-200:])
        out = certify("ask", d, "--attempt", 1, port=port)
        check("lock: released when the holder ends", "Estimate only" in out, out[-120:])

    def outside():
        # 10b. outside Docker, ask --yes sends nothing and polls nothing, even with a key set and an open request to
        #      collect: Docker Desktop does not share the run dir lock between the host and its containers, so a host
        #      ask could run beside a container ask. The estimate still works there, and in Docker the same ask runs.
        reset("agent")
        d = init("outside", 5)
        u, prompt = unit(NAMES[0], BUGS[0]), C.build_prompt(BUGS[0])
        _, first = FAKE.respond({"model": "fake-a", "instructions": run_testgen.SYSTEM, "input": prompt,
                                 "max_output_tokens": 2000, "reasoning": {"effort": "medium"}, "background": True})
        (d / "ledger.jsonl").write_text(json.dumps({"event": "sent", "unit": u, "req": f"{u}#1", "worst": 0.5}) + "\n"
                                        + json.dumps({"event": "created", "unit": u, "req": f"{u}#1",
                                                      "rid": first["id"]}) + "\n")
        before = {f: (d / f).read_bytes() for f in ("config.json", "ledger.jsonl")}
        out = certify("ask", d, "--attempt", 1, port=port, outside_docker=True)
        check("outside Docker: the estimate works, nothing sent", "Estimate only" in out and FAKE.requests == 1,
              out[-120:])
        for extra in ((), ("--budget", 10)):
            out = certify("ask", d, "--attempt", 1, "--yes", *extra, port=port, outside_docker=True)
            check(f"outside Docker: ask --yes{' --budget 10' if extra else ''} refused with a key set; nothing sent, "
                  "polled or written", "only inside Docker" in out and "Nothing was sent" in out and FAKE.requests == 1
                  and FAKE.polls == 0 and {f: (d / f).read_bytes() for f in before} == before, out[-200:])
        out = certify("ask", d, "--attempt", 1, "--yes", port=port)
        done = [r for r in ledger(d) if r["event"] == "done"]
        check("outside Docker, then in Docker: the open request is collected and the other 7 sent, ledger == bill",
              FAKE.requests == 8 and len(done) == 8 and all(r["status"] == "answered" for r in done)
              and abs(ledger_spent(d) - FAKE.billed) < 1e-9, f"{FAKE.requests} requests, {len(done)} done")

    def order():
        # 11. bug by bug, then model: every model's S6-kept units before any S6-dropped unit
        sent = [r["unit"] for r in ledger(tmp / "normal") if r["event"] == "sent" and r["unit"].endswith("|a1")]
        want = [unit(n, b) for b in BUGS for n in NAMES]
        check("order: requests sent bug by bug, then model", sent == want, f"{sent[:3]}")
        bugs = [dict(BUGS[0], s6_kept_op=True), dict(BUGS[1], s6_kept_op=True), dict(BUGS[2], s6_kept_op=False)]
        d = init("order", 5, bugs=bugs)
        todo = C.todo_units(json.loads((d / "config.json").read_text()), d, 1)
        kept = [b["s6_kept_op"] for _, _, b in todo]
        check("order: both models' S6-kept units before any S6-dropped unit", len(todo) == 6
              and kept == [True] * 4 + [False] * 2, f"{[(u.split('|')[0], b['key']) for u, _, b in todo]}")

    def report():
        # 12. report.json: the kept fields, s6_kept_op per bug, and certified/bugs per group
        bugs = [dict(BUGS[0], tier="hard", s6_kept_op=True), dict(BUGS[1], tier="hard", s6_kept_op=False),
                dict(BUGS[2], tier="medium", s6_kept_op=True), dict(BUGS[3], tier="medium", s6_kept_op=False),
                dict(BUGS[0], key="gen_r3_opus/m0089", idx=89, tier="medium", s6_kept_op=True)]
        d = init("report", 5, bugs=bugs)
        a, b = NAMES
        rows = [(a, 0, 1, True), (a, 1, 1, True), (a, 2, 1, False), (a, 2, 2, True), (a, 3, 1, False),
                (b, 0, 1, False), (b, 0, 2, False)]
        (d / "checks").mkdir()
        (d / "checks" / "checks.jsonl").write_text("".join(json.dumps({"unit": unit(n, bugs[i], k), "ok": ok}) + "\n"
                                                           for n, i, k, ok in rows))
        out = certify("report", d, port=port)
        rep = json.loads((d / "report.json").read_text())
        counts = {"all": 5, "s6_kept": 3, "s6_dropped": 2, "hard": 2, "medium": 3, "s6_kept_hard": 1, "s6_kept_medium": 2}
        want_a = {g: {"bugs": n, "certified": k} for (g, n), k in zip(counts.items(), (3, 2, 1, 2, 1, 1, 1))}
        want_b = {g: {"bugs": n, "certified": 0} for g, n in counts.items()}
        got = {m: rep["models"][m].get("groups") for m in NAMES}
        check("report: groups counted right", got == {a: want_a, b: want_b}, f"{got}")
        check("report: s6_kept_op per bug", all(rep["models"][m]["bugs"][x["key"]].get("s6_kept_op") == x["s6_kept_op"]
                                                for m in NAMES for x in bugs))
        keep = {"requests", "errors", "cost", "bugs", "certified", "output_tokens_mean", "hit_token_limit"}
        check("report: budget, spent and the per-model fields kept", {"budget", "spent"} <= set(rep)
              and all(keep <= set(rep["models"][m]) for m in NAMES) and rep["models"][a]["certified"] == 3)

    def check_refused():
        # 13. check runs model-written tests, so it refuses with a key in the environment, and here (the run dir is
        #     writable, or .env is visible when the whole repo is mounted); nothing is checked
        d = tmp / "created"
        for key in (True, False):
            out = certify("check", d, port=port, key=key)
            check(f"check refused ({'key set' if key else 'no key'})", "refusing to run model-written tests" in out
                  and ("API key" in out or not key) and not (d / "checks").exists()
                  and not (d / "checks.jsonl").exists(), out.split(". Run it")[0][-150:])

    def poll_limits():
        # 14. in-process, without sleeping: a connection reset is retried; MAX_POLL_ERRORS 503s in a row, or the
        #     deadline, give up, cancel the response and keep its id
        gets, cancels, clock = [], [], [0.0]

        def answer(status):
            return io.BytesIO(json.dumps({"id": "resp_x", "status": status}).encode())

        def post(url, body, headers, timeout):
            cancels.append(url)
            return {}

        def run(urlopen, time_fn=None):
            gets.clear()
            cancels.clear()
            saved = C.urllib.request.urlopen, C.post, C.time.sleep, C.time.time
            C.urllib.request.urlopen, C.post, C.time.sleep = urlopen, post, lambda s: None
            C.time.time = time_fn or saved[3]
            try:
                return C.wait_for("resp_x", {}, {"id": "resp_x", "status": "queued"}), None
            except C.Failed as e:
                return None, e
            finally:
                C.urllib.request.urlopen, C.post, C.time.sleep, C.time.time = saved

        def reset_once(req, timeout):
            gets.append(1)
            if len(gets) == 1:
                raise ConnectionResetError("reset by peer")
            return answer("completed")

        r, e = run(reset_once)
        check("poll: a connection reset is retried", r and r["status"] == "completed" and e is None and not cancels
              and len(gets) == 2, f"{len(gets)} polls, {e}")

        def busy(req, timeout):
            gets.append(1)
            raise urllib.error.HTTPError(req.full_url, 503, "busy", {}, io.BytesIO(b"{}"))

        r, e = run(busy)
        want = [f"{C.OPENAI_URL}/responses/resp_x/cancel"]
        check("poll: too many 503s in a row give up, cancel, keep the id", r is None and e is not None
              and e.rid == "resp_x" and len(gets) == C.MAX_POLL_ERRORS + 1 and cancels == want,
              f"{len(gets)} polls, cancels {cancels}, {e}")

        def running(req, timeout):
            gets.append(1)
            clock[0] += C.DEADLINE_S / 3
            return answer("in_progress")

        r, e = run(running, lambda: clock[0])
        check("poll: the deadline gives up, cancels, keeps the id", r is None and e is not None and e.rid == "resp_x"
              and cancels == want and "no result" in str(e), f"{len(gets)} polls, cancels {cancels}, {e}")

    def unique_ids():
        reqs = [(d.name, r["req"]) for d in tmp.iterdir() if d.is_dir() for r in ledger(d) if r["event"] == "sent"]
        check("request ids are unique in every ledger", len(reqs) == len(set(reqs)) and reqs, f"{len(reqs)} sent rows")

    try:
        for section in (normal, tight, errors, twice, crash_sent, crash_created, created_error, poll_503, give_up,
                        attempt2, preview, bad_numbers, lock, outside, order, report, check_refused, poll_limits,
                        unique_ids):
            try:
                section()
            except Exception as e:
                check(f"{section.__name__}: ran to the end", False, f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        srv.shutdown()
    print("\nALL OK" if not fails else f"\nFAILED: {fails}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
