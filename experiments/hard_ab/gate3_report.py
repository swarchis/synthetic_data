#!/usr/bin/env python3
"""hard_ab GATE 3 report (build prompt step 6): per design, candidates, screened as equivalent, audited, certificates
tried and passed, bugs kept per tier (out of 13/13/14), and spend so far; plus both sets by tier. Every number comes
from step 6's files; nothing here changes them.

    python3 experiments/hard_ab/gate3_report.py
Writes results/hard_ab/gate3/GATE3.md and gate3.json. A design that has not finished a step shows "-" there.
"""

import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import bugs                                       # noqa: E402  QUOTA, TIERS
import certify                                    # noqa: E402  Ledger
import step6_select as S                          # noqa: E402  Design.audits: tries counted across audit runs
from step6_killrates import ORDER                 # noqa: E402

STEP6 = REPO / "results" / "hard_ab" / "step6"
OUT = REPO / "results" / "hard_ab" / "gate3"
DRYRUN = REPO / "results" / "hard_ab" / "gate1" / "certify_dryrun"
ALLOCATION = 7.28                                 # DEVIATIONS entry 9: all certificates, steps 6 and 7
CAP = 30.0


def read(p):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else None


def design_row(seed, arm, product):
    d = STEP6 / seed
    row = {"seed": seed, "arm": arm, "product": product}
    c = read(d / "candidates.json")
    if c is None:
        return row
    st = Counter(r["status"] for r in c["candidates"])
    row.update(candidates=len(c["candidates"]), minutes=c["minutes"], coverage=c["coverage"],
               statuses=dict(st), retried=sum(bool(r.get("retried_timeout")) for r in c["candidates"]))
    q = read(d / "queue.json")
    if q:
        row.update(queue=q["counts"], dropped_before_tiering=q["dropped_before_tiering"],
                   hard_kr0=sum(x["kill_runs"] == 0 for x in q["queue"]["hard"]))
    s = read(d / "screen.json")
    if s:
        v = Counter(r["verdict"] for r in s["results"])
        row.update(screened=len(s["results"]), equivalent=v.get("equivalent", 0),
                   screen_errors=sum(any(rd.get("status") == "error" for rd in r["rounds"]) for r in s["results"]))
    audited, kept = Counter(), Counter()
    if q and s:
        try:                                      # the outcomes step6_select.py's walk uses
            dz = S.Design(seed)
            for t in bugs.TIERS:
                for _, (_, o) in dz.audits(t).items():
                    audited[t] += 1
                    kept[t] += bool((o or {}).get("kept"))
        except S.Stop as e:
            row["audit_problem"] = str(e)
    if audited:
        row.update(audited=dict(audited), audit_kept=dict(kept))
    tried, passed, spent = Counter(), Counter(), 0.0
    for rd in sorted((STEP6 / "certify").glob(f"{seed}_r*")):
        if rd.is_dir() and (rd / "config.json").exists():
            spent += certify.Ledger(rd).state()[0]
            checks = certify.checks_by_unit(rd)
            for b in read(rd / "config.json")["bugs"]:
                tried[b["tier"]] += 1
                passed[b["tier"]] += any((checks.get(certify.unit_id(m, b["key"], k)) or {}).get("ok")
                                         for m in read(rd / "config.json")["models"]
                                         for k in range(1, certify.MAX_ATTEMPTS + 1))
    if tried:
        row.update(cert_tried=dict(tried), cert_passed=dict(passed), cert_spent=round(spent, 4))
    sel = read(d / "selected.json")
    if sel:
        row["kept"] = sel["counts"]
    kr = read(STEP6 / "current_kr" / seed / "killrates.json")
    if kr:
        row["current_tiers"] = {str(k): v for k, v in kr["tiers"].items()}
    for name, marks in (("select.log", (f" {seed}: STOPPED: ", f" {seed}: ERROR ")),
                        ("finish.log", (f" {seed}: build FAILED", f" {seed}: check FAILED", f" {seed}: freeze FAILED"))):
        lf = STEP6 / name
        hits = [ln for ln in lf.read_text().splitlines() if any(m in ln for m in marks)] if lf.exists() else []
        if hits:
            row.setdefault("problems", []).append(f"{name}: {hits[-1]}")
    return row


def cell(r, key, t=None):
    v = r.get(key)
    if v is None:
        return "-"
    return str(v.get(t, 0)) if t is not None else str(v)


def main():
    order = json.loads((REPO / "experiments/hard_ab/step5_order.json").read_text())["order"]
    info = {o["seed"]: (o["arm"], o["product"]) for o in order}
    rows = [design_row(s, *info[s]) for s in ORDER]
    dry = certify.Ledger(DRYRUN).state()[0]
    step6 = sum(r.get("cert_spent", 0.0) for r in rows)
    L = ["# hard_ab GATE 3: bug sets (step 6)", "",
         "From `experiments/hard_ab/gate3_report.py` over `results/hard_ab/step6/`. Tiers by kill_runs of 200 runs: "
         "easy 21 or more, medium 2 to 20, hard 0 or 1. Quotas 13 easy, 13 medium, 14 hard; a short tier is not "
         "filled from another.", "",
         "## Per design", "",
         "| Design | Arm | Product | Candidates | Queue easy/med/hard | Hard kill_runs 0 | Screened | Equivalent "
         "| Audited (kept) easy/med/hard | Certificates passed/tried med/hard | Kept easy/med/hard |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        q = "/".join(cell(r, "queue", t) for t in bugs.TIERS)
        au = "/".join(f"{cell(r, 'audited', t)} ({cell(r, 'audit_kept', t)})" for t in bugs.TIERS) \
            if r.get("audited") else "-"
        ce = "/".join(f"{cell(r, 'cert_passed', t)}/{cell(r, 'cert_tried', t)}" for t in ("medium", "hard")) \
            if r.get("cert_tried") else "-"
        k = "/".join(cell(r, "kept", t) for t in bugs.TIERS) if r.get("kept") else "-"
        L.append(f"| {r['seed']} | {r['arm']} | {r['product']} | {cell(r, 'candidates')} | {q} | "
                 f"{cell(r, 'hard_kr0')} | {cell(r, 'screened')} | {cell(r, 'equivalent')} | {au} | {ce} | {k} |")
    L += ["", "## By arm", "",
          "| Arm | Designs done | Candidates | Queue easy/med/hard | Kept easy/med/hard | Designs with a full "
          "tiered set (40) |", "|---|---|---|---|---|---|"]
    for arm in ("A", "B"):
        rs = [r for r in rows if r["arm"] == arm]
        done = [r for r in rs if r.get("kept")]
        qs = Counter()
        for r in rs:
            qs.update(r.get("queue") or {})
        ks = Counter()
        for r in done:
            ks.update(r["kept"])
        L.append(f"| {arm} | {len(done)} of {len(rs)} | {sum(r.get('candidates', 0) for r in rs)} | "
                 + "/".join(str(qs.get(t, 0)) for t in bugs.TIERS) + " | "
                 + "/".join(str(ks.get(t, 0)) for t in bugs.TIERS) + f" | "
                 f"{sum(sum(r['kept'].values()) == 40 for r in done)} |")
    L += ["", "## Current set by tier (same kill-rate procedure)", "",
          "| Design | Arm | easy | medium | hard | not measured |", "|---|---|---|---|---|---|"]
    for r in rows:
        ct = r.get("current_tiers")
        L.append(f"| {r['seed']} | {r['arm']} | " + (" | ".join(str(ct.get(t, 0)) for t in (*bugs.TIERS, "null"))
                                                    if ct else "- | - | - | -") + " |")
    probs = [r for r in rows if r.get("problems") or r.get("audit_problem")]
    if probs:
        L += ["", "## Designs that stopped (last line logged)", ""]
        for r in probs:
            for x in ([f"audits: {r['audit_problem']}"] if r.get("audit_problem") else []) + r.get("problems", []):
                L.append(f"- {r['seed']}: {x}")
    L += ["", "## Spend so far (guard dollars, 2x list)", "",
          f"- Certifier dry run (GATE 1): ${dry:.4f}.",
          f"- Step 6 certificates: ${step6:.4f} of the ${ALLOCATION} certificate allocation (shared with step 7's "
          f"cross-family survivor certificates; DEVIATIONS entry 9).",
          f"- Total: ${dry + step6:.4f} of the ${CAP:.0f} cap. Step 7's Terra suites and step 8 have $21.38 set aside.",
          ""]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "GATE3.md").write_text("\n".join(L) + "\n")
    (OUT / "gate3.json").write_text(json.dumps({"rows": rows, "spend": {"dryrun": dry, "step6": step6}},
                                               indent=1) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
