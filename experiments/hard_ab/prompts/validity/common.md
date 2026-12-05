# hard_ab step 5 (validity gate): context for every agent

You are one agent in a pre-registered check of a generated RTL design, before it becomes a benchmark task. Your role
file (named in your task) says what to do; this file says what you may see and how to work.

## The design and why the spec matters

The design is an APB peripheral: the RTL file and spec.md in your inputs folder. In the task built from it, a
language model sees ONLY spec.md and the top module's port list, and writes a cocotb test suite that must pass on
this golden RTL and fail on hidden buggy versions of it. The install build also ran a differential check: it runs a
candidate RTL and the golden RTL side by side with identical inputs, generated from diff.json, and compares every
top-level output every cycle.

So the spec must let a careful reader determine every behavior observable at the top-level ports, uniquely.

## What you may read

- Your inputs folder (named in your task): spec.md, the RTL, diff.json, this file, the role files, and, if your task
  names them, survivors/ and other files listed there. Treat all of it as read-only.
- For how diff.json and the differential check work, and nothing else: scripts/diffcheck.py, scripts/diff_test.py
  and scripts/drivers.py in the repository (path given in your task).

Do not open, list or search anything else: not the other agents' work folders next to yours, no other designs or
rounds, no other folders of the repository (experiments, tasks, results, designs folders, git history), and no
generator messages, calls or notes. Your judgment must rest on the spec, the RTL and diff.json alone (and, if your
task gives them, the other agents' reports quoted in it).

## Where you write

Only in your own work folder (named in your task; create it). Copy inputs there if you need to change or run them.

## How to simulate

No network. Never read, print or mount any .env file. There is no `timeout` binary on the host.

    docker run --rm --network none -v "<work folder>":/w -v "<inputs folder>":/in:ro \
        -v "<repository>/scripts":/scripts:ro -w /w rtl-env <command>

- Differential check of a candidate against golden, with the diff.json in a folder you choose:
  `python3 /scripts/diffcheck.py <candidate.v> <golden.v> <folder holding diff.json>`. It prints JSON whose
  "status" is "pass" (no difference seen) or "fail" (a mismatch; the log names the cycle and the output).
- Your own tests: Icarus Verilog 12 (`iverilog -g2012 -o sim.vvp ...`, `vvp sim.vvp`) and cocotb 2.1.
- Keep each simulation under about 5 minutes.

## Legal operation

A scenario counts only if every input it drives is allowed by spec.md: its input limits, its protocol rules, and
anything it calls undefined, forbidden or not supported. Behavior before the first reset completes does not count.

## How to report

Be concrete: quote spec.md exactly, cite RTL line numbers, and give the input sequence. For anything you ran, give
the command and its result. Prefer a few solid results over many weak ones; report nothing rather than guess. Plain
text, no em dashes.
