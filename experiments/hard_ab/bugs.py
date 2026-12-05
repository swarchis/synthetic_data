"""hard_ab bug-set library (PREREG.md, "Bug sets"). The command line is tier_bugs.py.

Candidates are scripts/inject_subtle.py's single-edit mutants. With S6 off they are exactly mutate_subtle()'s, in
the same order (tested against it). With S6 on, the reset_missing operator is replaced by reset_wrong: in every
reset branch reset_missing would edit (an `if (<reset>) begin ... end` with at least 2 statements, at least one of
which reset_missing can delete), each
nonblocking assignment whose right side holds only number literals, parameter or localparam names declared in the
module, operators, parentheses and braces gets one mutant, right side E -> (E) ^ 1 (the lowest bit of the reset
value flips). Assignments that do not qualify are logged as skips with the reason.

Tiers, the queue order (seeded shuffle, then round robin by operator) and the kill-rate settings follow nov15's
build_bugs.py and select_bugs.py, so that S6 off with nov15's salt and nov15_limit reproduces nov15 (check (a)).
The kill-rate time limit is PREREG item 4's formula (killrate_limit). nov15_limit keeps nov15's own limit, 3x the
diff.json timeout, for that check.
"""

import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from inject import KEYWORDS, _build_mutants, is_signal_name, module_spans   # noqa: E402
from inject_subtle import RESET_NAME, Scan, mutate_subtle                    # noqa: E402

OPS_NOV15 = ("drop_term", "priority_swap", "off_by_one", "stage_swap", "width_trunc", "reset_missing",
             "blocking_assign")
OPS_S6 = tuple("reset_wrong" if op == "reset_missing" else op for op in OPS_NOV15)
QUOTA = {"easy": 13, "medium": 13, "hard": 14}
TIERS = tuple(QUOTA)
# Operators allowed in a constant reset value. No brackets (bit selects), no system functions, no strings.
CONST_OPS = {"+", "-", "*", "/", "%", "<<", ">>", "<<<", ">>>", "&", "|", "^", "~", "~&", "~|", "~^", "^~",
             "(", ")", "{", "}", ",", "?", ":", "==", "!=", "<", ">", "<=", ">=", "&&", "||", "!", "**"}
TYPE_WORDS = {"integer", "signed", "unsigned", "real", "logic", "bit", "int", "reg", "wire", "time"}


def param_names(toks):
    """Names declared by `parameter` or `localparam` in these tokens (one module), including lists
    (`localparam A = 1, B = 2;`) and header parameters (`#(parameter W = 8, D = 4)`)."""
    names = set()
    for i, t in enumerate(toks):
        if t.text not in ("parameter", "localparam"):
            continue
        depth = 0
        for j in range(i + 1, len(toks)):
            x = toks[j].text
            if x in ("parameter", "localparam") or (x == ";" and depth == 0):
                break
            if x in "([{":
                depth += 1
            elif x in ")]}":
                depth -= 1
                if depth < 0:          # the `)` that closes a #( ... ) header list
                    break
            elif (depth == 0 and toks[j].kind == "ident" and x not in KEYWORDS and x not in TYPE_WORDS
                  and j + 1 < len(toks) and toks[j + 1].text == "="):
                names.add(x)
    return names


class TieredScan(Scan):
    def __init__(self, src):
        super().__init__(src)
        self.params = param_names(self.toks)
        self.skips = []

    def _reset_statements(self):
        """(branch start token, statement '<='/'=' token) for every statement of every reset branch that
        Scan.reset_missing considers: same branch test, same statement list."""
        toks, d = self.toks, self.d
        for i, t in enumerate(toks):
            if t.text != "if" or toks[i + 1].text != "(":
                continue
            cond = toks[i + 2:d.pairs[i + 1]]
            if not any(is_signal_name(c) and RESET_NAME.search(c.text) for c in cond):
                continue
            b = d.pairs[i + 1] + 1
            if toks[b].text != "begin":
                continue
            e = self.block_end(b)
            stmts = [k for k in range(b + 1, e) if toks[k].text in ("<=", "=")
                     and (s := d.lvalue_start(k)) is not None and toks[s - 1].text in (";", "begin")]
            if len(stmts) < 2:
                continue
            # only branches reset_missing would edit: at least one statement it can delete (whole lines, mutable)
            if not any(self._deletable(k) for k in stmts):
                continue
            for k in stmts:
                yield b, k

    def _deletable(self, k):
        """Scan.reset_missing's per-statement test: the statement fills whole lines and its tokens are mutable."""
        toks, d = self.toks, self.d
        s, end = d.lvalue_start(k), d._statement_end(k)
        ls = self.src.rfind("\n", 0, toks[s].start) + 1
        le = self.src.find("\n", toks[end].end)
        le = len(self.src) if le == -1 else le + 1
        return (self.src[ls:toks[s].start].strip() == "" and self.src[toks[end].end:le].strip() == ""
                and self.ok(s, end))

    def reset_wrong(self):
        toks, d = self.toks, self.d
        for _, k in self._reset_statements():
            s, end = d.lvalue_start(k), d._statement_end(k)
            lhs = self.src[toks[s].start:toks[k].start].strip()
            line = self.src.count("\n", 0, toks[k].start) + 1          # line within this module's text
            last = end - 1 if toks[end].text == ";" else end
            rhs = toks[k + 1:last + 1]
            why = None
            if toks[k].text != "<=":
                why = "blocking assignment"
            elif not rhs:
                why = "empty right side"
            else:
                bad = [x.text for x in rhs if not (x.kind == "number" or (x.kind == "op" and x.text in CONST_OPS)
                                                   or (x.kind == "ident" and x.text in self.params))]
                if bad:
                    why = f"not a constant: {', '.join(sorted(set(bad))[:4])}"
            if why is None and not self.ok(k + 1, last):
                why = "tokens not mutable"
            if why:
                self.skips.append({"line": line, "lhs": lhs, "rhs": self.d.text(k + 1, last) if rhs else "",
                                   "reason": why})
                continue
            a, b = toks[k + 1].start, toks[last].end
            self.edits.append(("reset_wrong", a, b, f"({self.src[a:b]}) ^ 1"))


def mutate_tiered(src, s6):
    """(mutants, skips): mutate_subtle's mutants (S6 off), or with reset_wrong in place of reset_missing (S6 on).
    Skips are reset_wrong's logged non-constant or blocking reset assignments (absolute line numbers)."""
    ops = OPS_S6 if s6 else OPS_NOV15
    edits, skips = [], []
    for st, en in module_spans(src) or [(0, len(src))]:
        scan = TieredScan(src[st:en])
        for op in ops:
            getattr(scan, op)()
        edits += [(op, a + st, b + st, new) for op, a, b, new in scan.edits]
        base = src.count("\n", 0, st)
        skips += [{**x, "line": x["line"] + base} for x in scan.skips]
    return _build_mutants(src, edits)[0], skips


def candidates(golden, s6):
    """Deduplicated by source text, never the golden itself (nov15 build_bugs.py)."""
    muts, skips = mutate_tiered(golden, s6)
    seen, out = set(), []
    for m in muts:
        if m["source"] in seen or m["source"] == golden:
            continue
        seen.add(m["source"])
        out.append(m)
    return out, skips


def killrate_cfg(diff, runs, cycles, salt, phase_offset, nov15_limit=False):
    """The differential-check settings for kill rates, as nov15 build_bugs.py builds them. cfg["timeout"] is the
    time limit from killrate_limit: PREREG item 4's, or nov15's with nov15_limit=True."""
    cfg = dict(diff)
    cfg.update(runs=runs, cycles=cycles, salt=salt, phases=cfg.get("phases"))
    if phase_offset:
        cfg["phase_offset"] = True
    cfg["timeout"] = killrate_limit(diff, runs, cycles, nov15_limit)[0]
    return cfg


def killrate_limit(diff, runs, cycles, nov15_limit=False):
    """(time limit in seconds, the rule that gave it, with its numbers) for kill-rate runs under this diff.json.

    PREREG item 4: the diff.json timeout T (30 s if none), scaled by the ratio of run lengths, times 3, so
    int(T x (runs x cycles) / (runs_d x cycles_d) x 3). runs_d and cycles_d are the diff.json's own runs and cycles
    (diff_test.py's defaults 3 and 2000 if it has none), read before they are overwritten.
    nov15_limit=True gives nov15's limit instead, to reproduce nov15 (check (a)). nov15's build_bugs.py computes the
    ratio after overwriting runs and cycles, so the ratio is 1 and the limit is 3 x T. Its expression is kept as is."""
    t = diff.get("timeout", 30)
    if nov15_limit:
        limit = max(t, int(t * runs * cycles / max(runs * cycles, 1) * 3))
        return limit, f"nov15: max(T, int(T x 3)) = max({t}, int({t} x 3)) = {limit} s (run-length ratio 1)"
    runs_d, cycles_d = diff.get("runs", 3), diff.get("cycles", 2000)
    limit = int(t * (runs * cycles) / (runs_d * cycles_d) * 3)
    return limit, (f"PREREG item 4: int(T x (runs x cycles) / (runs_d x cycles_d) x 3) = "
                   f"int({t} x ({runs} x {cycles}) / ({runs_d} x {cycles_d}) x 3) = {limit} s")


def phase_starts(cfg, params="{}"):
    """Each run's start point in the phase schedule, as diff_test.py computes it (0 without phase_offset)."""
    phases = cfg.get("phases") or [{"cycles": cfg.get("cycles", 2000)}]
    total = sum(p["cycles"] for p in phases)
    salt = f"-{cfg['salt']}" if cfg.get("salt") else ""
    if not cfg.get("phase_offset"):
        return total, [0] * cfg.get("runs", 3)
    return total, [random.Random(f"{cfg['top']}-{params}-{r}{salt}-phase").randrange(total)
                   for r in range(cfg.get("runs", 3))]


def coverage(cfg):
    """Share of the phase schedule that at least one run visits (runs of cfg['cycles'] cycles, wrapping)."""
    total, starts = phase_starts(cfg)
    n = cfg["cycles"]
    if n >= total:
        return 1.0
    seen = [False] * total
    for s in starts:
        for c in range(n):
            seen[(s + c) % total] = True
    return sum(seen) / total


def tier(kill_runs, runs):
    """nov15 select_bugs.tier: easy above 10% of runs, medium 1% to 10%, hard below 1%."""
    if kill_runs * 100 > 10 * runs:
        return "easy"
    if kill_runs * 100 >= runs:
        return "medium"
    return "hard"


def interleave(cands, rng):
    """nov15 select_bugs.interleave: seeded shuffle, then round robin by operator in first-seen order."""
    rng.shuffle(cands)
    by_op, order = defaultdict(list), []
    for c in cands:
        if c["op"] not in by_op:
            order.append(c["op"])
        by_op[c["op"]].append(c)
    out = []
    while any(by_op.values()):
        for op in order:
            if by_op[op]:
                out.append(by_op[op].pop(0))
    return out


def build_queue(rows, seed, runs, drop_ops=()):
    """{tier: candidates in audit order}, plus counts dropped before tiering. The whole tier is shuffled with
    random.Random("hard_ab-<seed>-<tier>") before any screen, so a screen result never changes the order."""
    by_tier, dropped = defaultdict(list), defaultdict(int)
    for c in rows:
        if c["op"] in drop_ops:
            dropped[f"op {c['op']}"] += 1
        elif c["status"] not in ("pass", "fail") or c["kill_runs"] is None:
            dropped[c["status"]] += 1
        else:
            by_tier[tier(c["kill_runs"], runs)].append(c)
    keep = ("idx", "op", "line", "kill_runs", "before", "after")
    queue = {t: [{k: c[k] for k in keep} for c in interleave(list(by_tier[t]), random.Random(f"hard_ab-{seed}-{t}"))]
             for t in TIERS}
    return queue, dict(dropped)


def same_as_mutate_subtle(src):
    """True if S6-off candidates equal inject_subtle.mutate_subtle's, in order (a self-test)."""
    a, _ = mutate_tiered(src, s6=False)
    b, _ = mutate_subtle(src)
    return [(m["op"], m["source"]) for m in a] == [(m["op"], m["source"]) for m in b]


def read_json(p):
    return json.loads(Path(p).read_text())


def norm_quote(s):
    """nov15 select_bugs: whitespace, backticks and case ignored."""
    return " ".join(s.replace("`", "").split()).lower()


IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
