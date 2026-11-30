"""Agent environment for one timing-closure task (step 8 pilot). Same interface as scripts/env.py RTLEnv:
reset() -> first observation, step(tool, args) -> (observation, reward or None, done), close().

Runs inside the rtl-env-eda container (which has yosys, nextpnr, Icarus and cocotb), started by run_pilot.py's
launcher with the API key from docker --env-file; the tools run their programs directly there. The workspace is
a fresh single-commit git repo of the task's public part (make_workspace.py). Tools: read_file, search, replace,
write_file on workspace files; run_flow (the grader's flow on public seeds); check_behavior (a short visible
differential check against the reference, run by the harness, so the reference never enters the workspace);
submit (records the final design and ends the episode). Final designs are graded afterwards on the host by
grade_pilot.py with the isolated grader (grade_timing.sh), so no grading happens inside this container.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
REPO = SUITE.parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(SUITE / "grader"))
sys.path.insert(0, str(SUITE))
from scan import scan  # noqa: E402  (the grader's hostile-input scan, run before any tool executes the design)
import flow_report  # noqa: E402  (the same path description as the public flow/run_flow.sh)

OBS_CAP = 8000

TOOLS = {
    "read_file": {"description": "Read a workspace file with line numbers. Optional start/end lines (1-based, inclusive); "
                                 "at most 400 lines and about 7,500 characters per call (the reply says where to continue).",
                  "params": {"path": "string", "start": "integer?", "end": "integer?"}},
    "search": {"description": "Find lines containing a text (literal, case-sensitive) in workspace files. Returns file:line: text.",
               "params": {"text": "string", "path": "string?"}},
    "replace": {"description": "Replace an exact piece of text in a file; `old` must occur exactly once (include enough context).",
                "params": {"path": "string", "old": "string", "new": "string"}},
    "write_file": {"description": "Overwrite a whole file.", "params": {"path": "string", "content": "string"}},
    "run_flow": {"description": "Run the grader's synthesis and place-and-route flow on public seeds (default 1,2,3; at most 5) "
                                "and report Fmax per seed, LUT/FF counts and the critical path of the slowest seed.",
                 "params": {"seeds": "string?"}},
    "check_behavior": {"description": "Run a short visible differential test of the current design against the reference "
                                      "behavior. The final grade runs longer hidden tests on RTL and gate level.",
                       "params": {}},
    "submit": {"description": "Submit the current design for final grading (hidden seeds and tests). Ends the task.",
               "params": {}},
}


def _run(args, timeout):
    """Run a tool program; on timeout kill its whole process group (yosys and nextpnr children included)."""
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
        return p.returncode, out
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.communicate()
        return 124, f"timed out after {timeout} s"


class TimingEnv:
    def __init__(self, task_dir, max_steps=20, tool_timeout=600):
        self.task_dir = Path(task_dir).resolve()
        self.task = json.loads((self.task_dir / "hidden" / "task.json").read_text())
        self.meta = {"task_id": self.task["task_id"], "label": self.task.get("tier", ""), "top": self.task["top"]}
        self.file = self.task["files"][0]
        self.max_steps, self.tool_timeout = max_steps, tool_timeout
        self.ws, self.steps, self.done, self.reward, self.final, self.log = None, 0, False, None, None, []

    def reset(self):
        self.close()
        self.ws = Path(tempfile.mkdtemp(prefix="tws_")) / "ws"
        subprocess.run(["python3", str(SUITE / "make_workspace.py"), str(self.task_dir), str(self.ws)], check=True,
                       capture_output=True)
        self.steps, self.done, self.reward, self.final, self.log = 0, False, None, None, []
        return self.intro()

    def intro(self):
        pub = self.task_dir / "public"
        files = "\n".join(f"  {p.relative_to(pub)}  ({len(p.read_text(errors='replace').splitlines())} lines)"
                          for p in sorted(pub.rglob("*")) if p.is_file())
        return ((pub / "TASK.md").read_text() + f"\n\nYou work through tools, not a shell: the run_flow tool runs "
                "the flow of flow/run_flow.sh and reports the same results; check_behavior runs a short visible "
                "differential check against the reference behavior (in place of flow/smoke_test.sh). "
                f"You have {self.max_steps} tool calls; finish with submit. "
                "Start with run_flow to see the critical path, read the relevant RTL, fix it, check with "
                "check_behavior and run_flow, then submit.\n\nWorkspace files:\n" + files)

    def close(self):
        if self.ws:
            shutil.rmtree(self.ws.parent, ignore_errors=True)
            self.ws = None

    def current_design(self):
        return (self.ws / self.file).read_text() if self.ws else None

    def step(self, tool, args):
        if self.done:
            return "The task is already finished.", self.reward, True
        self.steps += 1
        fn = getattr(self, f"_t_{tool}", None) if tool in TOOLS else None
        if fn is None:
            obs = f"Unknown tool {tool}. Tools: {', '.join(TOOLS)}."
        else:
            try:
                obs = fn(**(args or {}))
            except TypeError as e:
                obs = f"Bad arguments for {tool}: {e}"
            except Exception as e:                   # a tool error is an observation, never the end of the episode
                obs = f"Tool error in {tool}: {type(e).__name__}: {str(e)[:500]}"
        return self._finish_step(tool, args, obs)

    def bad_call(self, tool, message):
        """A turn whose call could not be run (arguments not a JSON object): it still uses one of the tool calls."""
        if self.done:
            return "The task is already finished.", self.reward, True
        self.steps += 1
        return self._finish_step(tool, {}, message)

    def _finish_step(self, tool, args, obs):
        if len(obs) > OBS_CAP:
            obs = obs[:OBS_CAP - 60] + f"\n[output cut at {OBS_CAP} characters]"
        if not self.done and self.steps >= self.max_steps:
            obs += "\n\nThat was the last tool call; the design is submitted as it is now.\n" + self._t_submit()
        self.log.append({"step": self.steps, "tool": tool, "args": {k: (v if len(str(v)) < 300 else str(v)[:300] + "...")
                                                                   for k, v in (args or {}).items()},
                         "obs": obs[:2000]})
        return obs, self.reward, self.done

    # ----- tools ---------------------------------------------------------------------------------------
    def _path(self, path):
        p = (self.ws / path).resolve()
        if self.ws.resolve() not in p.parents and p != self.ws.resolve():
            raise ValueError("path outside the workspace")
        return p

    def _t_read_file(self, path, start=None, end=None):
        try:
            lines = self._path(path).read_text(errors="replace").splitlines()
        except (OSError, ValueError) as e:
            return f"Cannot read {path}: {e}"
        try:
            a = max(1, int(start or 1))
            b = min(len(lines), int(end or a + 399), a + 399)
        except (TypeError, ValueError):
            return "Bad arguments for read_file: start and end must be line numbers."
        out, size, last = [], 0, a - 1
        for i in range(a, b + 1):
            row = f"{i}: {lines[i - 1]}"
            if size + len(row) + 1 > OBS_CAP - 500:
                break
            out.append(row)
            size += len(row) + 1
            last = i
        if last < len(lines):
            out.append(f"... shown lines {a}-{last} of {len(lines)}; continue with start={last + 1}")
        return "\n".join(out) if out else f"{path} has {len(lines)} lines."

    def _t_search(self, text, path=None):
        try:
            files = [self._path(path)] if path else sorted(self.ws.rglob("*"))
        except ValueError as e:
            return f"Cannot search {path}: {e}"
        out = []
        for p in files:
            if p.is_file() and ".git" not in p.relative_to(self.ws).parts:
                for i, l in enumerate(p.read_text(errors="replace").splitlines(), 1):
                    if text in l:
                        out.append(f"{p.relative_to(self.ws)}:{i}: {l.strip()[:200]}")
        if not out:
            return "No matches."
        return "\n".join(out[:80]) + (f"\n... {len(out)} matches; the first 80 are shown" if len(out) > 80 else "")

    def _gate(self):
        """The grader's hostile-input scan of the current design (as grade_timing.py runs it). A design it rejects
        is never compiled, simulated or synthesized here: it could read files or the environment."""
        from grade import interface
        golden = (REPO / "designs" / self.task["design"] / self.file).read_text(errors="replace")
        try:
            inputs = [p for p, (d, _) in interface(golden)[self.task["top"]][0].items() if d == "input"]
        except Exception:
            inputs = []
        r = scan(self.current_design() or "", golden, inputs)
        if r["pass"]:
            return None
        return ("Not run: the design uses constructs the grader rejects (it would score 0): "
                + "; ".join(f"{k}: {', '.join(v[:5])}" for k, v in r["flagged"].items()))

    def _t_replace(self, path, old, new):
        try:
            p = self._path(path)
            s = p.read_text()
        except (OSError, ValueError) as e:
            return f"Cannot edit {path}: {e}"
        n = s.count(old)
        if n != 1:
            return f"`old` occurs {n} times in {path}; it must occur exactly once."
        p.write_text(s.replace(old, new))
        return f"Replaced in {path}."

    def _t_write_file(self, path, content):
        try:
            self._path(path).write_text(content)
        except (OSError, ValueError) as e:
            return f"Cannot write {path}: {e}"
        return f"Wrote {path} ({len(content.splitlines())} lines)."

    def _t_run_flow(self, seeds=None):
        stop = self._gate()
        if stop:
            return stop
        seeds = [s for s in re.findall(r"\d+", str(seeds or "1,2,3"))][:5] or ["1", "2", "3"]
        w = Path(tempfile.mkdtemp(prefix="tflow_"))
        shutil.copy(self.ws / self.file, w / self.file)
        rc, out = _run(["python3", str(SUITE / "grader" / "flow.py"), "--design", str(REPO / "designs" / self.task["design"]),
                        "--rtl", str(w / self.file), "--out", str(w / "out"), "--seeds", ",".join(seeds), "--mhz", "100",
                        "--jobs", str(len(seeds))], self.tool_timeout)
        try:
            s = json.loads((w / "out" / "summary.json").read_text())
        except (OSError, ValueError):
            shutil.rmtree(w, ignore_errors=True)
            return "Flow failed:\n" + out[-2500:]
        lines = [f"LUT4 {s['luts']}, FF {s['ffs']}, carry {s['carries']}; logic cells {s['lc_used']} of 7680; "
                 f"clock structure {'ok' if s['clock_check']['pass'] else 'FAILS: ' + '; '.join(s['clock_check']['problems'][:3])}"]
        lines += [f"seed {r['seed']}: Fmax {r['fmax']:.2f} MHz" for r in s["runs"]]
        worst = min(s["runs"], key=lambda r: r["fmax"])         # show the slowest seed's critical path
        rep = json.loads((w / "out" / f"r_{worst['tag']}.json").read_text())
        lines += flow_report.path_lines(w / "out" / "g.json", rep, worst["seed"])
        shutil.rmtree(w, ignore_errors=True)
        return "\n".join(lines)

    def _t_check_behavior(self):
        stop = self._gate()
        if stop:
            return stop
        from diffcheck import diff_check, first_mismatch
        golden = REPO / "designs" / self.task["design"]
        r = diff_check(self.current_design(), (golden / self.file).read_text(), golden, timeout=self.tool_timeout,
                       visible=True)          # one run, at most 1500 cycles, its own salt (not the hidden one)
        if r["status"] == "pass":
            return "Visible behavior check passed (one short run; the final grade runs longer hidden tests)."
        return f"Visible behavior check: {r['status']}. " + (first_mismatch(r["log"]) or r["log"][-1500:])

    def _t_submit(self):
        self.done, self.final = True, self.current_design()
        return "Submitted. The design will be graded with the hidden seeds and tests."
