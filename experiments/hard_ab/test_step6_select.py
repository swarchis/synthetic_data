#!/usr/bin/env python3
"""Tests of step6_select.py's decisions on made-up audit and certificate results: no audit.py, no certify.py, no
Docker, no request. Each test builds a results/hard_ab/step6 tree in a temp folder and checks next_step(), the walk
and write_selected().

    python3 experiments/hard_ab/test_step6_select.py
"""

import json
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import step6_select as S                          # noqa: E402

SEED = "s1"
Q = {"easy": 2, "medium": 2, "hard": 2}
MODEL = S.MODEL
REAL_RUN, REAL_CONTAINERS = S.run, S.certify_containers


def w(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj) if not isinstance(obj, str) else obj)


def setup(root, queue, equivalent=()):
    """A design folder with queue.json, screen.json and one source per candidate."""
    S.REPO, S.STEP6 = root, root / "step6"         # rel() needs paths inside REPO
    S.bugs.QUOTA = dict(Q)
    S.STOP_CERTS.clear()
    S.SIGNALS.clear()
    S.run, S.certify_containers = REAL_RUN, REAL_CONTAINERS
    d = S.STEP6 / SEED
    q = {t: [{"idx": i, "op": "drop_term", "line": i, "before": "a", "after": "b", "kill_runs": kr}
             for i, kr in queue.get(t, [])] for t in ("easy", "medium", "hard")}
    w(d / "queue.json", {"seed": SEED, "runs": 200, "queue": q})
    w(d / "screen.json", {"results": [{"idx": i, "kill_runs": 0, "verdict": "equivalent"} for i in equivalent]})
    for t in q:
        for c in q[t]:
            w(d / "sources" / f"m{c['idx']:04d}.v", f"module m{c['idx']}; endmodule\n")
    return d


def audit_run(d, name, tier, outcomes, only=None, complete=True, stopped=None, attempts=None):
    """outcomes: {idx: True (kept) | False (dropped) | None (pending) | "received"}; attempts: {idx: tries}
    (default 0 if pending, else 1)."""
    ad = d / name
    cands = {}
    for i, k in outcomes.items():
        n = (attempts or {}).get(i)
        if k is None or k == "received":
            cands[str(i)] = {"attempts": n or (1 if k else 0), "status": "pending" if k is None else "received",
                             "outcome": None}
        else:
            cands[str(i)] = {"attempts": n or 1, "status": "done",
                             "outcome": {"verdict": "keep" if k else "equivalent", "kept": k,
                                         "problems": [] if k else ["auditor: equivalent"], "call": "001"}}
            if k:
                w(ad / "records" / f"m{i:04d}.json", {"verdict": "keep", "effect": f"effect {i}",
                                                      "spec_quote": ["q"], "input_limits": [], "reason": ""})
                w(ad / "records" / f"m{i:04d}_witness.py", "# witness\n")
    w(ad / "state.json", {"settings": {"tier": tier, "only": only}, "candidates": cands})
    w(ad / "summary.json", {"selection_complete": complete, "stopped": stopped, "done": 0, "kept": [], "calls": 1,
                            "plan_minutes": 1})
    return ad


def cert_round(root, k, items, results, cost=0.01, report=True):
    """items: [(tier, idx)]; results: {idx: [ok of attempt 1, ok of attempt 2 or None]}."""
    rd = S.STEP6 / "certify" / f"{SEED}_r{k}"
    bl = [{"key": f"{SEED}/m{i:04d}", "design": f"designs_dec04/{SEED}", "bugs": f"x/{SEED}", "idx": i, "tier": t,
           "op": "drop_term", "effect": "e"} for t, i in items]
    w(rd / "config.json", {"bugs": bl, "budget": 7.28})
    rows, ledger = [], []
    for t, i in items:
        for a, ok in enumerate(results.get(i, []), 1):
            if ok is None:
                continue
            u = f"{MODEL}|{SEED}/m{i:04d}|a{a}"
            rows.append({"unit": u, "key": f"{SEED}/m{i:04d}", "ok": ok})
            ledger.append({"event": "sent", "unit": u, "req": f"{u}#1", "worst": 0.05})
            ledger.append({"event": "done", "unit": u, "req": f"{u}#1", "cost": cost, "status": "answered"})
    w(rd / "checks" / "checks.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
    w(rd / "ledger.jsonl", "".join(json.dumps(r) + "\n" for r in ledger))
    if report:
        w(rd / "report.json", {})
    return rd


def design(root):
    d = S.Design(SEED)
    d.design = f"designs_dec04/{SEED}"
    return d


def t_fresh(root):
    setup(root, {"easy": [(1, 50), (2, 60)], "medium": [(3, 5)], "hard": [(4, 0)]})
    step = design(root).next_step()
    assert step[:2] == ("audit", "easy") and step[2].name == "audit_easy" and step[3] is None, step


def t_tiers_in_order(root):
    d = setup(root, {"easy": [(1, 50), (2, 60)], "medium": [(3, 5)], "hard": [(4, 0)]})
    audit_run(d, "audit_easy", "easy", {1: True, 2: True})
    step = design(root).next_step()
    assert step[:2] == ("audit", "medium"), step
    audit_run(d, "audit_medium", "medium", {3: True}, stopped="usage limit")
    step = design(root).next_step()
    assert step[:2] == ("resume_audit", "medium"), step


def t_first_certificates(root):
    d = setup(root, {"easy": [(1, 50), (2, 60), (9, 70)], "medium": [(3, 5), (5, 6), (6, 7), (7, 8)],
                     "hard": [(10, 0), (11, 1), (12, 0)]})
    audit_run(d, "audit_easy", "easy", {1: True, 2: False, 9: True})
    audit_run(d, "audit_medium", "medium", {3: True, 5: False, 6: True, 7: True})
    audit_run(d, "audit_hard", "hard", {10: True, 11: True, 12: None})
    step = design(root).next_step()
    assert step == ("certify", [("medium", 3), ("medium", 6), ("hard", 10), ("hard", 11)]), step


def t_refill_after_failed_certificate(root):
    d = setup(root, {"easy": [(1, 50), (2, 60)], "medium": [(3, 5), (6, 7), (7, 8), (8, 9), (13, 3), (14, 4),
                                                            (15, 5)],
                     "hard": [(10, 0), (11, 1)]})
    audit_run(d, "audit_easy", "easy", {1: True, 2: True})
    audit_run(d, "audit_medium", "medium", {3: True, 6: True, 7: None, 8: None, 13: None, 14: None, 15: None})
    audit_run(d, "audit_hard", "hard", {10: True, 11: True})
    cert_round(root, 1, [("medium", 3), ("medium", 6), ("hard", 10), ("hard", 11)],
               {3: [True], 6: [False, False], 10: [False, True], 11: [True]})
    step = design(root).next_step()
    assert step[:2] == ("audit", "medium") and step[2].name == "audit_medium_refill1" and step[3] == "7,8,13,14", step
    # the refill keeps 8 only: it needs a certificate next
    audit_run(d, "audit_medium_refill1", "medium", {7: False, 8: True, 13: False, 14: False}, only="7,8,13,14")
    step = design(root).next_step()
    assert step == ("certify", [("medium", 8)]), step
    cert_round(root, 2, [("medium", 8)], {8: [True]})
    step = design(root).next_step()
    assert step == ("done", None), step


def t_kept_later_candidate_used_before_new_audit(root):
    d = setup(root, {"easy": [(1, 50), (2, 60)], "medium": [(3, 5), (6, 7), (7, 8), (8, 9)], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True, 2: True})
    audit_run(d, "audit_medium", "medium", {3: True, 6: True, 7: True, 8: None})   # 7: audited by a running call
    audit_run(d, "audit_hard", "hard", {})
    cert_round(root, 1, [("medium", 3), ("medium", 6)], {3: [False, False], 6: [True]})
    step = design(root).next_step()
    assert step == ("certify", [("medium", 7)]), step


def t_short_tier(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [], "hard": [(10, 0), (11, 1), (12, 0), (13, 0)]},
              equivalent=(13,))
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {})
    audit_run(d, "audit_hard", "hard", {10: True, 11: True, 12: False})
    cert_round(root, 1, [("hard", 10), ("hard", 11)], {10: [True], 11: [False, False]})
    dz = design(root)
    assert dz.order["hard"] == [10, 11, 12], dz.order
    assert dz.next_step() == ("done", None)
    dz.write_selected()
    sel = json.loads((d / "selected.json").read_text())
    assert sel["counts"] == {"easy": 1, "medium": 0, "hard": 1}, sel["counts"]
    h = sel["selected"]["hard"][0]
    assert h["idx"] == 10 and h["certificate"]["attempt"] == 1 and h["record"]["effect"] == "effect 10", h
    assert sel["selected"]["easy"][0]["certificate"] is None
    drops = {x["idx"]: x["why"] for x in json.loads((d / "drops.json").read_text())}
    assert drops[11] == "certificate failed both attempts", drops
    assert drops[12].startswith("audit:"), drops
    assert drops[13] == "screen: equivalent at the ports", drops


def t_incomplete_certificate_stops(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [(3, 5)], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {3: True})
    audit_run(d, "audit_hard", "hard", {})
    cert_round(root, 1, [("medium", 3)], {3: [False, None]})         # attempt 2 never answered
    try:
        design(root).next_step()
    except S.Stop as e:
        assert "not answered and checked" in str(e), e
    else:
        raise AssertionError("no Stop")


def t_unfinished_round_resumed_first(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [(3, 5)], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {3: True})
    audit_run(d, "audit_hard", "hard", {})
    rd = cert_round(root, 1, [("medium", 3)], {3: [False]}, report=False)
    step = design(root).next_step()
    assert step == ("resume_cert", rd), step


def t_unfinished_refill_resumed_with_its_list(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [(3, 5), (4, 5), (5, 5)], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {3: True, 4: None, 5: None})
    audit_run(d, "audit_hard", "hard", {})
    audit_run(d, "audit_medium_refill1", "medium", {4: True, 5: None}, only="4,5", complete=False)
    step = design(root).next_step()
    assert step[:2] == ("resume_audit", "medium") and step[3] == "4,5", step


def t_duplicate_audit_stops(root):
    d = setup(root, {"easy": [(1, 50), (2, 50)], "medium": [], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True, 2: False})
    audit_run(d, "audit_easy_refill1", "easy", {2: True}, only="2")
    try:
        design(root).audits("easy")
    except S.Stop as e:
        assert "both" in str(e), e
    else:
        raise AssertionError("no Stop")


def t_spend(root):
    setup(root, {"easy": [], "medium": [], "hard": []})
    r1 = cert_round(root, 1, [("medium", 3)], {3: [True]}, cost=0.02)
    r2 = cert_round(root, 2, [("medium", 4)], {4: [False, False]}, cost=0.03)
    assert abs(S.spent_all() - 0.08) < 1e-9, S.spent_all()
    assert abs(S.spent_except(r1) - 0.06) < 1e-9 and abs(S.spent_except(r2) - 0.02) < 1e-9


def t_only_run_finished(root):
    d = setup(root, {"easy": [(1, 50), (2, 50)], "medium": [], "hard": []})
    ad = audit_run(d, "audit_easy_refill1", "easy", {1: True, 2: None}, only="1,2", complete=False)
    assert not S.Design.audit_finished(ad)
    ad = audit_run(d, "audit_easy_refill2", "easy", {1: True, 2: False}, only="1,2", complete=True)
    assert S.Design.audit_finished(ad)


class FakeCertify:
    """Stands in for run(): certify.py init, ask (in Docker), check (in Docker) and report on a round dir, writing
    the rows the real ones write. answer(key, attempt, n) -> request n answered?; ok(key, attempt) -> witness
    passes?"""

    def __init__(self, answer=lambda k, a, n: True, ok=lambda k, a: True, on_ask=None):
        self.answer, self.ok, self.on_ask, self.calls = answer, ok, on_ask, []

    def __call__(self, cmd, logfile, kind="local"):
        with S.CHILD_LOCK:
            if kind != "local" and S.stopping():
                raise S.Stop("stopped by a signal")
        j = cmd.index("experiments/hard_ab/certify.py")
        sub, rd = cmd[j + 1], S.REPO / cmd[j + 2]
        self.calls.append(sub)
        if sub == "init":
            bl = json.loads((S.REPO / cmd[cmd.index("--bugs") + 1]).read_text())
            w(rd / "config.json", {"bugs": bl, "budget": float(cmd[cmd.index("--budget") + 1]),
                                   "models": {MODEL: {"price_in": 0.2, "price_out": 1.0}}})
        elif sub == "ask":
            att = int(cmd[cmd.index("--attempt") + 1])
            cfg = json.loads((rd / "config.json").read_text())
            for b in cfg["bugs"]:
                if S.certify.unit_id(MODEL, b["key"], att) in [u for u, _, _ in
                                                               S.certify.todo_units(cfg, rd, att)]:
                    u = S.certify.unit_id(MODEL, b["key"], att)
                    led = S.certify.Ledger(rd)
                    req = led.next_req(u)
                    good = self.answer(b["key"], att, int(req.rsplit("#", 1)[1]))
                    led.append({"event": "sent", "unit": u, "req": req, "worst": 0.03})
                    led.append({"event": "done", "unit": u, "req": req, "cost": 0.01 if good else 0.03,
                                "status": "answered" if good else "error"})
            if self.on_ask:
                self.on_ask()
        elif sub == "check":
            cfg = json.loads((rd / "config.json").read_text())
            _, done, _ = S.certify.Ledger(rd).state()
            have = S.certify.checks_by_unit(rd)
            rows = []
            for b in cfg["bugs"]:
                for att in range(1, S.certify.MAX_ATTEMPTS + 1):
                    u = S.certify.unit_id(MODEL, b["key"], att)
                    if u not in have and any(r["status"] == "answered" for r in done.get(u, [])):
                        rows.append({"unit": u, "key": b["key"], "ok": self.ok(b["key"], att)})
            p = rd / "checks" / "checks.jsonl"
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a") as f:
                f.write("".join(json.dumps(r) + "\n" for r in rows))
        elif sub == "report":
            w(rd / "report.json", {})
        return 0


def fake(root, **kw):
    f = FakeCertify(**kw)
    S.run, S.certify_containers = f, (lambda: [])
    return f


def two_medium(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [(3, 5), (4, 6)], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {3: True, 4: True})
    audit_run(d, "audit_hard", "hard", {})
    return d


def log_text():
    p = S.STEP6 / "select.log"
    return p.read_text() if p.exists() else ""


def t_tries_add_up_across_runs(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [(3, 5), (6, 7), (7, 8), (8, 9)], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {3: True, 6: None, 7: None, 8: None}, attempts={6: 2, 7: 1})
    audit_run(d, "audit_hard", "hard", {})
    audit_run(d, "audit_medium_refill1", "medium", {6: True, 7: True, 8: True}, only="6,7,8",
              attempts={6: 2, 7: 2, 8: 3})
    a = design(root).audits("medium")
    assert a[6][1]["kept"] is False and "within 3 tries across audit runs (2 in earlier runs, then 2 in" \
        in a[6][1]["problems"][0], a[6]
    assert a[7][1]["kept"] is True, a[7]          # 1 + 2 = 3 tries: allowed
    assert a[8][1]["kept"] is True, a[8]          # no earlier tries: audit.py's own count stands
    cert_round(root, 1, [("medium", 3), ("medium", 7)], {3: [False, False], 7: [True]})
    dz = design(root)
    assert dz.next_step() == ("certify", [("medium", 8)]), dz.next_step()
    cert_round(root, 2, [("medium", 8)], {8: [True]})
    assert dz.next_step() == ("done", None)
    dz.write_selected()
    sel = json.loads((d / "selected.json").read_text())
    assert [x["idx"] for x in sel["selected"]["medium"]] == [7, 8], sel["selected"]["medium"]
    drops = {x["idx"]: x["why"] for x in json.loads((d / "drops.json").read_text())}
    assert drops[6].startswith("audit: no valid audit within 3 tries across audit runs"), drops


def t_received_candidate_stops_refill(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [(3, 5), (5, 6), (6, 7)], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {3: True, 5: "received", 6: None})
    audit_run(d, "audit_hard", "hard", {})
    cert_round(root, 1, [("medium", 3)], {3: [True]})
    try:
        design(root).next_step()
    except S.Stop as e:
        assert "m0005" in str(e) and "received" in str(e), e
    else:
        raise AssertionError("no Stop")


def t_refill_list_from_its_file(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [(3, 5), (7, 5), (8, 5)], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {3: True, 7: None, 8: None})
    audit_run(d, "audit_hard", "hard", {})
    (d / "audit_medium_refill1").mkdir()            # audit.py died before it wrote state.json
    (d / "audit_medium_refill1.only").write_text("7,8\n")
    step = design(root).next_step()
    assert step[:2] == ("resume_audit", "medium") and step[2].name == "audit_medium_refill1" and step[3] == "7,8", step
    audit_run(d, "audit_medium_refill1", "medium", {7: None, 8: None}, only="7", complete=False)
    try:
        design(root).next_step()
    except S.Stop as e:
        assert "differs" in str(e), e
    else:
        raise AssertionError("no Stop")


def t_new_refill_writes_its_list(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [(3, 5), (6, 7), (7, 8)], "hard": []})
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {3: True, 6: None, 7: None}, attempts={6: 1})
    audit_run(d, "audit_hard", "hard", {})
    cert_round(root, 1, [("medium", 3)], {3: [True]})
    seen = []
    dz = design(root)
    dz.run_audit = lambda ad, tier, only: (seen.append((ad.name, only)), S.SIGNALS.append(15))
    assert dz.process() is False
    assert seen == [("audit_medium_refill1", "6,7")], seen
    assert (d / "audit_medium_refill1.only").read_text().strip() == "6,7"
    assert "m0006 had 1 failed audit tries before (1 in audit_medium)" in log_text(), log_text()


def t_outage_stops_all_certificate_work(root):
    two_medium(root)
    f = fake(root, answer=lambda k, a, n: False)
    assert design(root).process() is False
    assert S.STOP_CERTS.is_set()
    assert f.calls == ["init", "ask"], f.calls        # stopped before the second ask
    assert "an attempt 1 ask got 2 failed requests and no answer" in log_text(), log_text()
    rd = S.STEP6 / "certify" / f"{SEED}_r1"
    _, _, sent = S.certify.Ledger(rd).state()
    assert max(sent.values()) == 1, sent              # each failed unit keeps its second request
    assert not (rd / "report.json").exists()          # a rerun finishes the round (resume_cert)
    assert design(root).next_step() == ("resume_cert", rd)
    # another design that needs certificates does not open a round
    S.run = FakeCertify()
    try:
        design(root).cert_round([("medium", 3)])
    except S.Stop as e:
        assert "certificate work was stopped" in str(e), e
    else:
        raise AssertionError("no Stop")


def t_retry_ask_with_only_errors_stops(root):
    two_medium(root)
    f = fake(root, answer=lambda k, a, n: k.endswith("m0003"))
    assert design(root).process() is False
    assert S.STOP_CERTS.is_set() and f.calls == ["init", "ask", "ask"], f.calls
    assert "an attempt 1 ask got 1 failed requests and no answer" in log_text(), log_text()


def t_unanswered_after_mixed_asks_stops_after_the_check(root):
    d = setup(root, {"easy": [(1, 50)], "medium": [(3, 5), (4, 6), (5, 7)], "hard": []})
    S.bugs.QUOTA["medium"] = 3
    audit_run(d, "audit_easy", "easy", {1: True})
    audit_run(d, "audit_medium", "medium", {3: True, 4: True, 5: True})
    audit_run(d, "audit_hard", "hard", {})
    f = fake(root, answer=lambda k, a, n: k.endswith("m0003") or (k.endswith("m0004") and n == 2))
    assert design(root).process() is False
    assert S.STOP_CERTS.is_set() and f.calls == ["init", "ask", "ask", "check"], f.calls
    assert "1 bug(s) due at attempt 1 have no answer after its two asks" in log_text(), log_text()
    rd = S.STEP6 / "certify" / f"{SEED}_r1"
    assert set(S.certify.checks_by_unit(rd)) == {S.certify.unit_id(MODEL, f"{SEED}/m{i:04d}", 1) for i in (3, 4)}


def t_full_round_and_second_attempt(root):
    d = two_medium(root)
    f = fake(root, ok=lambda k, a: not (k.endswith("m0004") and a == 1))
    assert design(root).process() is True, log_text()
    assert f.calls == ["init", "ask", "ask", "check", "ask", "ask", "check", "report"], f.calls
    sel = json.loads((d / "selected.json").read_text())
    assert [(x["idx"], x["certificate"]["attempt"]) for x in sel["selected"]["medium"]] == [(3, 1), (4, 2)], sel
    assert not S.STOP_CERTS.is_set()


def t_round_without_config_is_initialised_again(root):
    d = two_medium(root)
    rd = S.STEP6 / "certify" / f"{SEED}_r1"
    rd.mkdir(parents=True)
    bl = [{"key": f"{SEED}/m{i:04d}", "design": f"designs_dec04/{SEED}", "bugs": f"step6/{SEED}", "idx": i,
           "tier": "medium", "op": "drop_term", "effect": "e"} for i in (3, 4)]
    w(S.STEP6 / "certify" / f"{SEED}_r1.bugs.json", json.dumps(bl))
    assert design(root).next_step() == ("resume_cert", rd)
    f = fake(root)
    assert design(root).process() is True, log_text()
    assert f.calls[0] == "init" and f.calls.count("init") == 1, f.calls
    assert not (S.STEP6 / "certify" / f"{SEED}_r2").exists()
    assert json.loads((d / "selected.json").read_text())["counts"]["medium"] == 2


def t_signal_during_ask_stops_before_the_next(root):
    two_medium(root)
    f = fake(root, on_ask=lambda: S.SIGNALS.append(15))
    assert design(root).process() is False
    assert f.calls == ["init", "ask"], f.calls
    assert "stopped by a signal" in log_text(), log_text()


def t_signal_before_start(root):
    two_medium(root)
    f = fake(root)
    S.SIGNALS.append(2)
    assert design(root).process() is False and f.calls == [], f.calls


def t_run_refuses_children_after_signal(root):
    setup(root, {"easy": [], "medium": [], "hard": []})
    lf = root / "x.log"
    assert S.run(["true"], lf, "audit") == 0 and not S.CHILDREN
    S.SIGNALS.append(15)
    try:
        S.run(["true"], lf, "docker")
    except S.Stop:
        pass
    else:
        raise AssertionError("no Stop")
    assert S.run(["true"], lf, "local") == 0


def t_forward_signals(root):
    import subprocess
    import time
    setup(root, {"easy": [], "medium": [], "hard": []})
    S.certify_containers = lambda: []
    code = ("import signal, sys, time\n"
            "def h(s, f): open(sys.argv[1], 'a').write(signal.Signals(s).name + '\\n')\n"
            "signal.signal(signal.SIGINT, h); signal.signal(signal.SIGTERM, h)\n"
            "open(sys.argv[1] + '.up', 'w').close()\n"
            "time.sleep(30)\n")
    kids = {}
    for kind in ("audit", "docker", "local"):
        out = root / f"{kind}.sig"
        kids[kind] = subprocess.Popen([sys.executable, "-c", code, str(out)], start_new_session=True)
        S.CHILDREN[kids[kind].pid] = (kids[kind], kind)
    try:
        for kind in kids:
            t0 = time.time()
            while not (root / f"{kind}.sig.up").exists() and time.time() - t0 < 10:
                time.sleep(0.05)
        def got():
            return {k: (root / f"{k}.sig").read_text().split() if (root / f"{k}.sig").exists() else [] for k in kids}

        def until(cond):
            t0 = time.time()
            while not cond(got()) and time.time() - t0 < 10:
                time.sleep(0.05)

        S.forward(1)            # wait for it to land: a second SIGTERM sent before then merges into the first
        until(lambda g: len(g["audit"]) >= 1 and len(g["docker"]) >= 1)
        S.forward(2)
        until(lambda g: len(g["audit"]) >= 2)
        time.sleep(0.3)
        got = got()
        assert got == {"audit": ["SIGTERM", "SIGTERM"], "docker": ["SIGINT"], "local": []}, got
    finally:
        for k in kids.values():
            k.kill()
            k.wait()
        S.CHILDREN.clear()


def t_killrates_pattern(root):
    import re
    rx = re.compile(S.KILLRATES_PROC)
    yes = ["/Library/Frameworks/Python.framework/Versions/3.12/Resources/Python.app/Contents/MacOS/Python "
           "experiments/hard_ab/step6_killrates.py",
           "python3 -u experiments/hard_ab/step6_killrates.py", "/usr/bin/python3 /x/experiments/hard_ab/step6_killrates.py"]
    no = ["caffeinate -i -s python3 experiments/hard_ab/step6_killrates.py",
          "zsh -c python3 experiments/hard_ab/step6_killrates.py; python3 experiments/hard_ab/step6_select.py --yes",
          "python3 experiments/hard_ab/step6_current_killrates.py chain", "vim experiments/hard_ab/step6_killrates.py",
          "python3 experiments/hard_ab/step6_killrates.pyc"]
    assert all(rx.search(c) for c in yes), [c for c in yes if not rx.search(c)]
    assert not any(rx.search(c) for c in no), [c for c in no if rx.search(c)]


def t_audit_lock_wait(root):
    import fcntl
    import threading
    d = setup(root, {"easy": [], "medium": [], "hard": []})
    ad = d / "audit_easy"
    ad.mkdir(parents=True)
    held = open(ad / ".lock", "a+")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    S.LOCK_POLL = 0.2
    threading.Timer(0.6, lambda: (fcntl.flock(held, fcntl.LOCK_UN), held.close())).start()
    t0 = __import__("time").time()
    design(root).wait_audit_lock(ad)
    assert __import__("time").time() - t0 >= 0.5
    assert "holds audit_easy/.lock" in log_text() and "is free again" in log_text(), log_text()


def main():
    tests = [(n, f) for n, f in globals().items() if n.startswith("t_") and callable(f)]
    failed = 0
    for name, f in tests:
        with tempfile.TemporaryDirectory() as td:
            try:
                f(Path(td))
                print(f"PASS {name}")
            except Exception:
                failed += 1
                print(f"FAIL {name}")
                traceback.print_exc()
    print(f"{len(tests) - failed} of {len(tests)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
