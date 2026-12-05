#!/usr/bin/env python3
"""hard_ab step 5: screen what the validity-gate agents looked at (PREREG "What agents see"). Free, read-only.

    python3 -B experiments/hard_ab/step5_access.py <workflow transcript dir> --seed <seed> --round <n> \
        [--root /Users/Shared/rtl-env-gen/hard_ab_step5]

Reads every agent-*.jsonl in the workflow's transcript dir and, per agent (label from agent-*.meta.json), checks each
path its tool calls name. Allowed: the design's inputs folder <root>/<seed>/r<n>/inputs, the agent's own work folder
<root>/<seed>/r<n>/work/<label with ":" as "_">, the three tool files scripts/diffcheck.py, scripts/diff_test.py and
scripts/drivers.py (and the scripts folder itself, which the simulation command mounts), container-side paths (/w,
/in, /scripts, /tmp, /dev), and the agent's own tool-output files under ~/.claude. Flagged: another agent's folder
(another work folder, or another design or round under the root), any other path in the repository, and any path
naming designs*, experiments, tasks*, results, reports, .git, calls, notes or .env. Any other absolute path is listed
as "outside the allowed folders" unless it is a system path (/usr, /bin, /opt, /Library, /System, /private/etc,
/etc), so a human can judge it. In a Bash command, a "cd" is followed to the end of that command (not into the agent's
next call): later relative paths are resolved against it, and ls, find or tree with no path lists the cd folder. A cd
itself into the round folder, its work folder or the repository is not flagged; reading there is. Absolute paths are
compared after resolving symlinks (/var and /private/var are one folder). Other relative paths are judged by their
text. The screen lists every suspect call with its text for a human to read; it cannot prove that nothing else was
seen (for example through a shell glob).
"""

import argparse
import json
import os
import re
import shlex
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL_FILES = {"scripts/diffcheck.py", "scripts/diff_test.py", "scripts/drivers.py"}
CONTAINER = ("/w", "/in", "/scripts", "/tmp", "/dev")
SUSPECT = re.compile(r"(^|/)(designs[^/\s]*|experiments|tasks[^/\s]*|results|reports|\.git|calls|notes|\.env)(/|$)")
HOME_TOOL_OUTPUT = str(Path.home() / ".claude")
SYSTEM = ("/usr/", "/bin/", "/sbin/", "/opt/", "/Library/", "/System/", "/private/etc/", "/etc/")


def calls(path):
    """(tool name, input dict) for each tool call the agent made."""
    for line in open(path):
        j = json.loads(line)
        if j.get("type") != "assistant":
            continue
        content = j.get("message", {}).get("content")
        for b in content if isinstance(content, list) else []:
            if b.get("type") == "tool_use":
                yield b["name"], b.get("input", {})


LISTERS = ("ls", "find", "tree")
PATTERN_CMDS = ("sed", "grep", "egrep", "fgrep", "rg", "awk", "perl")
OPS = {";", "&&", "||", "|", "&", ";;", "|&"}
PATHLIKE = re.compile(r"[\w.~$/{}-]*/[\w.~$/{}-]*|\.env")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2\s*(?=\n|$)", re.S)
VAR = re.compile(r"\$\{(\w+)\}|\$(\w+)")
ASSIGN = re.compile(r"[A-Za-z_]\w*=.*", re.S)


def unquoted_newlines(cmd):
    """The command with every newline outside quotes turned into ";" (a command separator)."""
    out, q, esc = [], None, False
    for ch in cmd:
        if esc:
            esc = False
        elif ch == "\\" and q != "'":
            esc = True
        elif q:
            q = None if ch == q else q
        elif ch in "'\"":
            q = ch
        elif ch == "\n":
            ch = ";"
        out.append(ch)
    return "".join(out)


def segments(cmd):
    """The simple commands of a Bash command line, as word lists (quotes removed)."""
    cmd = unquoted_newlines(HEREDOC.sub(lambda m: m.group(0).split("\n", 1)[0], cmd))
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|")
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        toks = cmd.replace(";", " ; ").split()
    segs, cur = [], []
    for t in toks:
        if t in OPS:
            segs.append(cur)
            cur = []
        else:
            cur.append(t)
    return [x for x in segs + [cur] if x]


def drop_patterns(toks):
    """For sed, grep, awk, perl and the like, drop the script or pattern argument (it is not a path)."""
    if not toks or Path(toks[0]).name not in PATTERN_CMDS:
        return toks
    out, seen, skip_next = [toks[0]], False, False
    for t in toks[1:]:
        if skip_next:
            skip_next = False
            continue
        if t in ("-e", "--regexp", "--expression") or (Path(toks[0]).name == "perl" and re.fullmatch(r"-\w*e", t)):
            seen, skip_next = True, True
            continue
        if not t.startswith("-") and not seen:
            seen = True
            continue
        out.append(t)
    return out


def bash_paths(cmd):
    """(path, how) for each path-like word of a Bash command; how is "cd" for a cd target, else "read". Heredoc bodies
    (text written to a file, such as a testbench) and sed/grep/awk/perl scripts are dropped first. Variables assigned
    earlier in the same command are expanded, and a cd is followed to the end of the command, so later relative paths
    become absolute. An assignment of a path counts as naming it. Words made only of slashes are not paths."""
    cwd, env, out = None, {}, []

    def absolute(p):
        return os.path.normpath(os.path.join(cwd, p)) if cwd and not p.startswith(("/", "~")) else p

    for toks in segments(cmd):
        toks = [VAR.sub(lambda m: env.get(m.group(1) or m.group(2), m.group(0)), t) for t in toks]
        while toks and ASSIGN.fullmatch(toks[0]):
            k, v = toks[0].split("=", 1)
            env[k] = v
            if PATHLIKE.fullmatch(v) and v.strip("/"):
                out.append((absolute(v), "read"))
            toks = toks[1:]
        if not toks:
            continue
        if toks[0] == "cd" and len(toks) > 1 and not toks[1].startswith("$"):
            cwd = os.path.normpath(absolute(toks[1]))
            out.append((cwd, "cd"))
            continue
        toks = drop_patterns(toks)
        words = []
        for t in toks[1:] if toks[0] in LISTERS else toks:
            words += [w for w in re.split(r"[=:,|&<>()\s'\"]", t) if w and not w.startswith(("$", "-"))]
        found = [w for w in words if (PATHLIKE.fullmatch(w) or (toks[0] in LISTERS and cwd)) and w.strip("/")]
        if toks[0] in LISTERS and cwd and not found:
            found = ["."]
        out += [(absolute(w), "read") for w in found]
    return out


def paths_in(name, inp):
    """(path, how) for the paths a tool call names."""
    if name == "Bash":
        return bash_paths(inp.get("command", ""))
    return [(v, "read") for k, v in inp.items() if isinstance(v, str) and k in ("file_path", "path", "notebook_path")]


def under(p, d):
    return p == d or p.startswith(d.rstrip("/") + "/")


def verdict(p, how, own, inputs, base, root):
    """None if allowed, else why it is flagged."""
    if any(under(p, c) for c in CONTAINER) or under(p, HOME_TOOL_OUTPUT) or p in TOOL_FILES:
        return None
    if p.startswith("/"):
        r = os.path.realpath(p)
        if under(r, own) or under(r, inputs):
            return None
        if how == "cd" and r in (str(base), str(base / "work"), str(REPO), str(REPO / "scripts")):
            return None
        if under(r, str(root)):
            return "another agent's, design's or round's folder"
        if under(r, str(REPO)):
            rel = r[len(str(REPO)):].lstrip("/")
            return None if rel in TOOL_FILES or rel in ("", "scripts") else "repository path"
        if SUSPECT.search(p):
            return "suspect path"
        return None if r.startswith(SYSTEM) else "outside the allowed folders"
    if re.search(r"(^|/)work(/|$)", p) or re.search(r"(^|/)r\d+(/|$)", p):
        return "relative path into another work folder or round"
    return "suspect path" if SUSPECT.search(p) else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcripts")
    ap.add_argument("--seed", required=True)
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--root", default="/Users/Shared/rtl-env-gen/hard_ab_step5")
    a = ap.parse_args()
    root = Path(os.path.realpath(a.root))
    base = root / a.seed / f"r{a.round}"
    inputs = str(base / "inputs")
    flagged, n_agents, n_calls = 0, 0, 0
    for f in sorted(Path(a.transcripts).glob("agent-*.jsonl")):
        meta = Path(str(f).replace(".jsonl", ".meta.json"))
        label = json.loads(meta.read_text()).get("description", f.stem) if meta.exists() else f.stem
        own = str(base / "work" / label.replace(":", "_"))
        n_agents += 1
        for name, inp in calls(f):
            n_calls += 1
            bad = sorted({f"{p} ({why})" for p, how in paths_in(name, inp)
                          if (why := verdict(p, how, own, inputs, base, root))})
            if bad:
                flagged += 1
                text = inp.get("command") or json.dumps(inp)
                print(f"{label}: {name}: {bad[:6]} | {text[:240]!r}")
    print(f"{n_agents} agents, {n_calls} tool calls, {flagged} flagged")


if __name__ == "__main__":
    main()
