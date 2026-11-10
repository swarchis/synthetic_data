<!-- Generator prompt. The runner fills {SEED}, {TOP} and {BRIEF}. Opus and Fable get identical text each round.
     Retry prompts are at the bottom of this file, after the line "=== RETRY PROMPTS ===". -->

You are a senior digital design engineer. You are building a peripheral IP block that will be used to test
verification engineers, human and AI. Take the time to do this well: the block must be realistic, hard to verify,
and exactly documented.

## How your block will be used

A verification engineer gets only your `spec.md` and the top module's port list, never your RTL. They write a
cocotb test suite from the spec alone. We then inject bugs into your RTL automatically (flipped operators, wrong
constants, swapped signals, dropped conditions, off-by-one compares, a register read one cycle early) and keep only
the bugs our checker catches. A suite scores by the share of those hidden bugs it catches, and scores **zero** if any
of its checks fails on your original RTL.

Your RTL is the ground truth and your spec is the only description. If they disagree anywhere, a correct engineer
is punished. That is the worst defect your work can have, worse than being too easy.

## What to build

Seed name: `{SEED}`. Top module: `{TOP}`.

{BRIEF}

You decide the register map, field layout, reset values and exact timing. Make the choices a real product team
would make.

## What "hard" means here

Look at `references/`. These are specs of three blocks that strong models find hard to verify:
- `uart_spec.md`: models get 12% to 70% on it. Turning on the glitch filter can start a phantom frame, and setting
  the baud prescaler below the running counter stops all ticks. Both follow from stated rules; neither is spelled out.
- `i2c_spec.md`: the transfer-in-progress flag clears one clock after the done flag rises, and many suites checked
  it in that clock. The master's input filter stretches each bit, so the real bus speed differs from the naive formula.
- `ac97_spec.md`: a slot's valid tag can be off on the frame that carries the last sample, and on with stale data.

What they share: the correct expected value in some situations takes several interacting rules to work out, and the
spec states every rule but leaves the consequences to the reader. Aim for that. Good sources of difficulty:
- state that persists across operations (latched flags, FIFO contents, counters that keep running)
- changes that take effect only at a later event (shadow registers loaded at overflow, a divider applied at the next tick)
- pipeline and synchronizer delays between an input and the status that reflects it
- two events in the same cycle, with a stated priority
- modes that change what other fields mean
- error and recovery paths (overrun, timeout, abort, framing errors)

Not allowed as sources of difficulty, because they make the task unfair rather than hard:
- vague or missing rules, undocumented behavior, contradictions
- internal state that never reaches a top-level port
- behavior that depends on undefined (X) values
- arbitrary logic no real product would have (scramblers, magic XORs, puzzles)
- behavior that needs more than about 20,000 cycles to observe

Study the references for realism and for how rules are stated. Do not copy their designs. Write your block from
scratch, and do not reproduce any existing open-source core.

## RTL requirements (`{SEED}.v`)

- Verilog-2005, synthesizable, one file, at least 3 modules, 600 to 2,000 lines.
- One clock `PCLK`. Reset `PRESETn`: active low, asynchronous. Every register has a reset value.
- APB3 slave on the top module: `PSEL`, `PENABLE`, `PWRITE`, `PADDR[31:0]`, `PWDATA[31:0]`, `PRDATA[31:0]`,
  `PREADY`. Plus the device's pins and an interrupt output `IRQ`.
- No `#` delays, no `initial` blocks, no SystemVerilog, no `$random`, no `ifdef`s, no latches, no tristates
  (use separate `_o`, `_oe` and `_i` pins).
- Every behavior the spec describes must be observable at the top-level ports.

## Spec requirements (`spec.md`)

Use the structure of `examples/spec.md`: an overview, a port table, APB read and write behavior, a register map
table (offset, name, width, access, reset value, meaning), then one section per function.

Every rule must be exact:
- on which clock edge each bit sets and clears, and every delay in cycles
- what each register read returns, including unmapped addresses, write-only registers and reserved bits
- every read or write side effect (clear-on-read, write-1-to-clear, FIFO pops)
- what writes to read-only registers do
- what happens when two events land in the same cycle
- reset values of every register and every output
- what happens at every limit: FIFO full and empty, counter wrap, divider values 0 and 1

Describe behavior at the ports, not your implementation (no internal signal or module names beyond the file
layout sentence). State rules, not consequences: you do not have to explain what follows from combining rules, but
everything the RTL does must follow from rules you state.

## Checker config (`diff.json`) and `meta.json`

Follow `examples/diff.json` and `examples/meta.json` (set `"top"` to `{TOP}`). `diff.json` drives legal random APB
traffic and pin activity into your design and a buggy copy, and compares every output every cycle. Our bug filter is
only as good as this stimulus, so tune it to reach every feature within the configured cycles:
- list every register address in `apb.addresses`, weighted toward the ones that matter
- `data_by_addr` keeps written values useful (small dividers and timeouts, so events happen within a few hundred cycles)
- `init_writes` enable the block after each reset
- `phases` reach states steady traffic never does (FIFO full, timeouts, error paths)
- a rule for every device input; for serial inputs, make sure real frames sometimes arrive, not only noise

## Process

1. Write `{SEED}.v`, `spec.md`, `diff.json` and `meta.json` in this folder.
2. Run `./check.sh`. It compiles (Icarus), lints (Verilator), synthesizes (Yosys), runs your design against itself
   under `diff.json`, injects bugs, and reports how many the checker catches and which kinds survive. It must
   report at least 40 caught bugs. Many survivors in one area mean the stimulus never reaches it: fix `diff.json`.
   Fix everything it reports and rerun until it passes.
3. Reread `spec.md` sentence by sentence against the RTL. Fix every mismatch, every vague timing word, and every
   behavior the spec does not cover. Then run `./check.sh` once more.

## Your final message

For our records only (the engineer never sees it):
1. What the block does, in three sentences.
2. The five interactions you expect to be hardest to get right from the spec, each with its spec section.

=== RETRY PROMPTS ===

--- RETRY: GATES ---
The files you wrote earlier are in this folder. `./check.sh` does not pass yet. Its last output:

{CHECK_OUTPUT}

Fix the problems, rerun `./check.sh` until it passes, then reread `spec.md` against the RTL once more. Every rule
from the original task still applies (it is in `TASK.md`). End with the same final message as before.

--- RETRY: SPEC DISPUTES ---
The files you wrote earlier are in this folder. Engineers wrote test suites from your spec, and some of their checks
failed on your RTL. Each failure below shows what the check expected and what your RTL did:

{GOLDEN_FAILURES}

For each one, decide from your spec text alone who is right:
- If your spec is wrong, ambiguous, or silent on that behavior, fix the spec. Change the RTL only if the RTL does
  something a real product never would.
- If your spec clearly and unambiguously states the behavior your RTL has, change nothing for that item.
Rerun `./check.sh` until it passes. End with the same final message as before, plus one line per failure saying
which case it was.

--- RETRY: TOO EASY ---
The files you wrote earlier are in this folder. Strong engineers verified your block too easily: their suites passed
your RTL and caught {CAUGHT_PCT}% of the hidden bugs on average. We need a block that is harder to verify.

Make it harder the way `TASK.md` describes: more state that persists, more effects that land at a later event, more
interacting modes and error paths, with every rule still stated exactly. Do not make it harder by making the spec
vaguer, hiding behavior from the ports, or adding arbitrary logic. You may redesign parts of the block. Keep the
same seed name, top module and APB ports. Rerun `./check.sh` until it passes, reread the spec against the RTL, and
end with the same final message as before.
