#!/usr/bin/env python3
"""Offline self-test of the pilot environment (no model, no API calls). Run inside rtl-env-eda:

    docker run --rm -v "$(pwd)":/work -w /work rtl-env-eda python3 suites/timing/pilot/selftest.py <task dir>

Plays a fixed sequence of tool calls (run_flow, read_file, search, check_behavior, a no-op replace, a bad
call, submit) and prints each observation's first lines and the time it took, then the episode's final design
length. A pilot runs only after this passes on its tasks.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from timing_env import TimingEnv  # noqa: E402


def main():
    env = TimingEnv(sys.argv[1], max_steps=10)
    obs = env.reset()
    print("INTRO", len(obs), "chars:", obs.splitlines()[0])
    f = env.file
    seq = [("run_flow", {}), ("read_file", {"path": f, "start": 1, "end": 30}), ("search", {"text": "always @(posedge"}),
           ("check_behavior", {}), ("replace", {"path": f, "old": "module", "new": "module"}),
           ("read_file", {"path": "../../etc/passwd"}), ("nonsense", {}), ("submit", {})]
    for tool, args in seq:
        t0 = time.time()
        o, r, done = env.step(tool, args)
        print(f"--- {tool} ({time.time() - t0:.1f} s, done={done}):")
        print("\n".join(o.splitlines()[:8]))
    print("FINAL design lines:", len((env.final or "").splitlines()), "done:", env.done)
    env.close()


if __name__ == "__main__":
    main()
