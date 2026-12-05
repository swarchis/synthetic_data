#!/usr/bin/env python3
"""Tests for step5_access.py (the screen of what step 5 agents looked at). Free, no Docker.

    python3 -B experiments/hard_ab/test_step5_access.py

Builds a fake workflow transcript dir in a temp folder: one agent per case, each with one tool call, and checks which
calls the screen flags. Prints one line per check and ALL OK or the failures; exit 1 on any failure.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import step5_access as sa  # noqa: E402

FAILS, OKS = [], []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))


def main():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "root"
        base = root / "gen_x" / "r1"
        inputs, work = base / "inputs", base / "work"
        repo = str(sa.REPO)
        own_label = "review_a_1:verify_sim"
        own = work / "review_a_1_verify_sim"
        cases = {
            # label: (tool name, input, should be flagged)
            "abs_inputs": ("Read", {"file_path": f"{inputs}/spec.md"}, False),
            "abs_own": ("Bash", {"command": f"mkdir -p {own} && cp {inputs}/spec.md {own}/x.md"}, False),
            "cd_round_then_own": ("Bash", {"command": f"cd {base}; cat work/review_a_1_verify_sim/notes.txt; "
                                                      f"ls inputs/prompts"}, False),
            "cd_round_then_other": ("Bash", {"command": f"cd {base} && cat work/review_b/out.txt"}, True),
            "cd_inputs_then_up": ("Bash", {"command": f"cd {inputs}; ls ../work/review_a 2>/dev/null"}, True),
            "relative_no_cd": ("Bash", {"command": "ls ../work/review_a"}, True),
            "ls_work_root": ("Bash", {"command": f"cd {work}; ls"}, True),
            "cd_work_root_only": ("Bash", {"command": f"cd {work} && cd review_a_1_verify_sim && ls"}, False),
            "prefix_confusion": ("Read", {"file_path": f"{work}/review_a_1_verify_sim2/x"}, True),
            "other_round": ("Read", {"file_path": f"{root}/gen_x/r2/inputs/spec.md"}, True),
            "other_design": ("Read", {"file_path": f"{root}/gen_y/r1/inputs/spec.md"}, True),
            "repo_tool_file": ("Read", {"file_path": f"{repo}/scripts/diffcheck.py"}, False),
            "cd_repo_tool_file": ("Bash", {"command": f"cd {repo}; sed -n 1,40p scripts/diff_test.py"}, False),
            "cd_repo_other_file": ("Bash", {"command": f"cd {repo}; cat experiments/hard_ab/PREREG.md"}, True),
            "repo_other_abs": ("Read", {"file_path": f"{repo}/scripts/grade.py"}, True),
            "docker_mounts": ("Bash", {"command": f'docker run --rm --network none -v "{own}":/w -v "{inputs}":/in:ro '
                                                  f'-v "{repo}/scripts":/scripts:ro -w /w rtl-env python3 '
                                                  f'/scripts/diffcheck.py /w/c.v /in/gen.v /w/d'}, False),
            "suspect_relative": ("Bash", {"command": "cat designs_dec04/gen_x/spec.md"}, True),
            "env_file": ("Bash", {"command": "cat .env"}, True),
            "heredoc_body": ("Bash", {"command": f"mkdir -p {own} && cd {own} && cat > tb.v <<'EOF'\n"
                                                 f"// see {root}/gen_y/r1/inputs/spec.md\nassign x = a / b;\nEOF\n"
                                                 f"iverilog -g2012 -o sim.vvp tb.v {inputs}/gen.v && vvp sim.vvp"},
                             False),
            "after_heredoc": ("Bash", {"command": f"cat > {own}/t.v <<EOF\nx\nEOF\ncat {work}/review_b/x"}, True),
            "container_prefix_lookalike": ("Read", {"file_path": "/inputs_other/spec.md"}, True),
            "outside_allowed": ("Read", {"file_path": "/Users/Shared/elsewhere/notes.txt"}, True),
            "system_path": ("Bash", {"command": "ls /usr/local/bin/ 2>/dev/null"}, False),
            "sed_script_with_slashes": ("Bash", {"command": f"sed 's/wire  m = (a == 1);/wire  m = (b == 2);/' "
                                                            f"{inputs}/gen.v > {own}/m.v; diff {inputs}/gen.v {own}/m.v"},
                                        False),
            "grep_pattern_then_other": ("Bash", {"command": f"grep -n 'a/b' {work}/review_b/x"}, True),
            "vars_own_and_repo": ("Bash", {"command": f"W={own}; I={inputs}; R={repo}\n"
                                                      f'docker run --rm -v "$W":/w -v "$I":/in:ro -v "$R/scripts":'
                                                      f"/scripts:ro rtl-env python3 /scripts/diffcheck.py /w/a.v /in/b.v "
                                                      f"/w/B > $W/B/out.json; head -c 900 $W/B/out.json"}, False),
            "var_to_other": ("Bash", {"command": f"X={work}; cat $X/review_b/out.json"}, True),
            "python_quoted_other": ("Bash", {"command": f"python3 -c \"print(open('{work}/review_b/x').read())\""},
                                    True),
            "quoted_semicolon": ("Bash", {"command": f"echo 'x; y/z' > {own}/note.txt; grep -c ';' {own}/note.txt"},
                                 False),
        }
        tdir = Path(td) / "transcripts"
        tdir.mkdir()
        for i, (case, (tool, inp, _)) in enumerate(cases.items()):
            stem = f"agent-{i:03d}"
            label = own_label if case not in ("prefix_confusion",) else own_label
            (tdir / f"{stem}.meta.json").write_text(json.dumps({"description": label}))
            row = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": inp}]}}
            (tdir / f"{stem}.jsonl").write_text(json.dumps(row) + "\n")
        out = subprocess.run([sys.executable, "-B", str(HERE / "step5_access.py"), str(tdir), "--seed", "gen_x",
                              "--round", "1", "--root", str(root)], capture_output=True, text=True)
        check("screen exits 0", out.returncode == 0, out.stderr[-400:])
        lines = out.stdout.splitlines()
        for i, (case, (tool, inp, should)) in enumerate(cases.items()):
            text = inp.get("command") or json.dumps(inp)
            hit = any(l.startswith(f"{own_label}: {tool}: ") and l.endswith(f"| {text[:240]!r}") for l in lines)
            check(f"{case}: {'flagged' if should else 'not flagged'}", hit == should,
                  f"got {'flagged' if hit else 'not flagged'}")
        n_flag = sum(1 for c in cases.values() if c[2])
        check(f"summary line counts {len(cases)} calls and {n_flag} flagged",
              lines and lines[-1] == f"{len(cases)} agents, {len(cases)} tool calls, {n_flag} flagged", lines[-1:])
    print("ALL OK" if not FAILS else f"{len(FAILS)} FAIL: {FAILS}")
    print(f"{len(OKS)} ok, {len(FAILS)} FAIL")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
