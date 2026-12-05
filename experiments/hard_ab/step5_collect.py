#!/usr/bin/env python3
"""hard_ab step 5: turn one design's validity-gate workflow journal into a results file, and summarize it.

    python3 -B experiments/hard_ab/step5_collect.py <workflow transcript dir> --seed <seed> --arm <A|B> \
        --round <n> --out results/hard_ab/step5/<seed>/round<n>.json

The journal (journal.jsonl in the transcript dir) records each agent's label when it starts and its structured
result when it ends; agent-<id>.meta.json gives each agent's model. Labels follow step5_design.workflow.js:
review_<area>, structural, <source>_<k>:verify_reader, <source>_<k>:verify_sim, <cluster>:directed,
<cluster>:search, <cluster>:reach1, <cluster>:reach2. The rules applied here are PREREG's:
- a finding or structural issue is confirmed only if both verifiers returned and neither refuted it;
- a cluster is reachable if either refuter distinguished a survivor; otherwise it is unreachable only if both
  reachability verifiers said so; otherwise it is reachable but equivalent.
Agents that never returned are listed; their items count as not confirmed and are reported as incomplete.
"""

import argparse
import ast
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path


def parse(value):
    """The journal stores the structured result itself; older entries may hold it as text."""
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return ast.literal_eval(value)


def load(tdir):
    started, results = {}, {}
    for line in (Path(tdir) / "journal.jsonl").read_text().splitlines():
        j = json.loads(line)
        if j.get("type") == "started":
            started[j["key"]] = j
        elif j.get("type") == "result":
            results[j["key"]] = j
    agents = {}
    for key, s in started.items():
        meta = Path(tdir) / f"agent-{s['agentId']}.meta.json"
        m = json.loads(meta.read_text()) if meta.exists() else {}
        r = results.get(key)
        agents[s["label"]] = {"agent_id": s["agentId"], "phase": s.get("phase"), "model": m.get("model"),
                              "result": parse(r["result"]) if r and r.get("result") not in (None, "None") else None}
    return agents


def summarize(agents):
    findings, clusters = [], {}
    for label, a in sorted(agents.items()):
        if re.fullmatch(r"review_[abc]|structural|recheck", label) and a["result"] is not None:
            items = a["result"].get("findings", a["result"].get("issues", []))
            for k, item in enumerate(items, 1):
                fid = f"{label}_{k}"
                rd, sm = agents.get(f"{fid}:verify_reader"), agents.get(f"{fid}:verify_sim")
                v = [x["result"] if x else None for x in (rd, sm)]
                findings.append({"id": fid, "source": label, "item": item,
                                 "reader": v[0], "sim": v[1],
                                 "verified": rd is not None and sm is not None,
                                 "incomplete": rd is not None and sm is not None and None in v,
                                 "confirmed": None not in v and not v[0]["refuted"] and not v[1]["refuted"]})
        m = re.fullmatch(r"(c\d+):(directed|search|reach1|reach2)", label)
        if m:
            clusters.setdefault(m.group(1), {})[m.group(2)] = a["result"]
    cl = []
    for c, r in sorted(clusters.items()):
        refs = [r.get("directed"), r.get("search")]
        dist = any(x and x.get("distinguished") for x in refs)
        reach = [r.get("reach1"), r.get("reach2")]
        outcome = ("reachable (distinguished)" if dist else
                   "incomplete" if None in refs or (not dist and None in reach) else
                   "unreachable" if all(x["unreachable"] for x in reach) else "reachable but equivalent")
        cl.append({"cluster": c, "outcome": outcome, "directed": refs[0], "search": refs[1],
                   "reach1": reach[0], "reach2": reach[1]})
    missing = sorted(l for l, a in agents.items() if a["result"] is None)
    return findings, cl, missing


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcripts")
    ap.add_argument("--seed", required=True)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    agents = load(a.transcripts)
    findings, cl, missing = summarize(agents)
    rec = {"seed": a.seed, "arm": a.arm, "round": a.round, "transcripts": str(Path(a.transcripts).resolve()),
           "collected": datetime.now().astimezone().isoformat(timespec="seconds"),
           "models": sorted({x["model"] for x in agents.values() if x["model"]}),
           "agents": len(agents), "missing": missing, "findings": findings, "clusters": cl, "raw": agents}
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=1) + "\n")
    by = defaultdict(int)
    for c in cl:
        by[c["outcome"]] += 1
    conf = [f for f in findings if f["confirmed"]]
    unverified = [f["id"] for f in findings if not f["verified"]]
    print(f"{a.seed} (arm {a.arm}) round {a.round}: {len(agents)} agents ({len(missing)} without a result), "
          f"models {rec['models']}")
    print(f"  findings: {len(findings)} reported, {len(findings) - len(unverified)} verified, {len(conf)} confirmed"
          + (f"; not verified: {unverified}" if unverified else ""))
    for f in conf:
        it = f["item"]
        print(f"    confirmed {f['id']}: {it.get('kind', 'check ' + str(it.get('check')))}: "
              f"{(it.get('explanation') or '')[:160]}")
    print(f"  clusters: {len(cl)}: " + ", ".join(f"{k} {v}" for k, v in sorted(by.items())))
    if missing:
        print(f"  without a result: {missing}")


if __name__ == "__main__":
    main()
