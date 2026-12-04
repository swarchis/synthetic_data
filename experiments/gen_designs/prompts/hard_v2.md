<!-- Generator prompt v2 (hard designs). The runner fills {SEED}, {TOP} and {BRIEF}. Opus and Fable get identical text each round.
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

Some hidden bugs sit in behaviors that random traffic seldom reaches. We keep such a bug only if an independent
engineer, reading your spec alone, can write a test that reaches the behavior and predicts the correct result.

Your RTL is the ground truth and your spec is the only description. If they disagree anywhere, a correct engineer
is punished. That is the worst defect your work can have, worse than being too easy.

## What to build

Seed name: `{SEED}`. Top module: `{TOP}`.

{BRIEF}

You decide the register map, field layout, reset values and exact timing. Make the choices a real product team
would make. Use your own names for registers, fields and modes. If the brief names a protocol, follow it exactly
and restate every protocol rule you rely on in the spec in your own words (the engineer has no other document). Any
place where your block deviates from that protocol must be stated as your own rule, and a changed item must not
carry the protocol's name for it. Do not name any existing chip or IP product, and do not claim compatibility with
one.

## What "hard" means here

Look at `references/`. These are specs of three blocks that strong models find hard to verify:
- `uart_spec.md`: turning on the glitch filter can start a phantom frame, and setting the baud prescaler below the
  running counter stops all ticks. Both follow from stated rules; neither is spelled out.
- `i2c_spec.md`: the transfer-in-progress flag clears one clock after the done flag rises, and many suites checked
  it in that clock. The master's input filter stretches each bit, so the real bus speed differs from the naive formula.
- `ac97_spec.md`: a slot's valid tag can be off on the frame that carries the last sample, and on with stale data.

What they share: the correct expected value in some situations takes several interacting rules to work out, and the
spec states every rule but leaves the consequences to the reader. Aim for that, concentrated at a few places, not
spread as small traps everywhere.

**Mechanisms.** The brief names 2 or 3 of these mechanisms and lists interaction points between them:
- (A) an external clock the block samples with PCLK
- (B) an input judged against the block's own timebase through a synchronizer and a filter
- (C) reconfiguration while an operation runs
- (D) a second agent sharing a bus or pin
- (E) a multi-step protocol with abort and error recovery
- (F) a FIFO or counter where push and pop, or load and count, can land on the same edge
- (G) a shadow register that loads at a later event

Combine the mechanisms the brief names. Your rules must fix the outcome at every interaction point the brief lists
and at any you add. Where the outcome does not already follow from rules you state, add a rule in the section of the
field or event that owns it. Where it does follow, do not restate it.

**Rare behaviors.** Build at least 6 behaviors that legal random traffic seldom reaches, but that a test written from
the spec can reach on purpose within 2,000 PCLK cycles of reset at some legal setting. Use these kinds:
- two events on the same PCLK rising edge, with a stated winner
- a configuration write that completes while an operation runs
- one value of a field that has at least 8 legal encodings, all listed in a table
- a FIFO push and pop on the same edge while it is full or empty
- a counter or prescaler at its limit, reached through a preload register or a small legal divider
- a second error while a first is still flagged
- an abort at a stated step of a multi-step sequence

**Traces.** Every event that lasts fewer than 2 PCLK cycles must leave a trace that a later APB read can see: a
status bit that stays set until a stated access clears it, a capture register, or an event counter.

**Latency chains.** Give at least 2 outputs or status bits a timing that is the sum of 3 or more separately stated
delays (synchronizer stages, filter length, prescaler period, state-machine steps). State each delay once, in exact
PCLK cycles, in the section that owns it.

**Familiar computations.** When the block computes something an engineer may know (CRC, parity, divisor formulas,
BCD, Gray code, checksums), pick a realistic variant rather than the most common textbook form unless a protocol the
brief names fixes it. Define it completely (polynomial, bit order, initial value, final inversion, exact formula),
and give exactly one worked example of that computation.

**Negative behavior.** State what each interrupt source does while masked and on the edge it is unmasked. State what
a rejected write, an ignored write, and a pop from an empty FIFO change and leave unchanged.

Not allowed as sources of difficulty, because they make the task unfair or noisy rather than hard:
- vague or missing rules, undocumented behavior, contradictions, a rule that can be read two ways
- internal state that never reaches a top-level port
- behavior that depends on undefined (X) values or on simulator event order
- arbitrary logic no real product would have (scramblers, magic XORs, puzzles), redundant second implementations,
  self-checking logic, or outputs forced to X on internal disagreement
- behavior that needs more than about 20,000 cycles to observe, and long waits used as difficulty
- traps that bite only at a legal setting no real user would choose (see the RTL requirements)
- read or write side effects that a real product would not have, added to catch engineers who sweep the registers

Study the references for realism and for how rules are stated. Do not copy their designs. Write your block from
scratch, and do not reproduce any existing open-source core.

## RTL requirements (`{SEED}.v`)

- Verilog-2005, synthesizable, one file, at least 3 modules, 800 to 2,000 lines.
- One clock `PCLK`. Reset `PRESETn`: active low, asynchronous. Every register has a reset value.
- APB3 slave on the top module: `PSEL`, `PENABLE`, `PWRITE`, `PADDR[31:0]`, `PWDATA[31:0]`, `PRDATA[31:0]`,
  `PREADY`. Tie `PREADY` to 1. Plus the device's pins and an interrupt output `IRQ`.
- No `#` delays, no `initial` blocks, no SystemVerilog, no `$random`, no `ifdef`s, no latches, no tristates
  (use separate `_o`, `_oe` and `_i` pins).
- Use nonblocking assignments for every clocked register, and make no behavior depend on simulator event order.
- Every state-holding register implements behavior the spec describes. No second or reference implementation, no
  self-check or comparison logic, and no output that is X or Z at any time after `PRESETn` is first asserted.
- Treat every external clock or shared line as an input sampled on PCLK rising edges. In the spec, state:
  - the number of synchronizer stages;
  - which input edge the block acts on;
  - the minimum legal high and low times in PCLK cycles (at least 2 each);
  - the exact number of PCLK cycles from the sampling edge to every status bit and output the input affects;
  - what the block does when the input stops toggling, including any timeout and its length.

  State that faster input is illegal.
- If the block drives a line it also samples, no decision may be based on its own drive still travelling through its
  input path. A real product never reports an error, an absent device or a received bit because of its own output.
  Choose a rule (for example: the sample waits until the block's own change reaches the filtered level), state it
  with its exact edge, and do not spell out its consequences.
- Every behavior in the spec must be observable at the ports within 20,000 PCLK cycles of reset at some legal
  setting. If a counter, timeout or protocol sequence takes longer at its reset setting, provide a legal setting or a
  preload register that brings it under 2,000 cycles.
- Give every legal setting the behavior a real product would have. If a legal extreme (a divider of 0, a zero-length
  filter, the fastest mode at the smallest divider) would make the block unusable, shrink the legal range and state
  what a write of an out-of-range value does.

## Spec requirements (`spec.md`)

Use the structure of `examples/spec.md`: an overview, a port table, APB read and write behavior, a register map,
then one section per function.

Register map columns: offset, register, field, bits, access (RW, RO, W1C, RC, WO), reset value, write timing
(immediate, at a named later event, or ignored while a named operation runs), and read and write side effects. Put
each field's reset value and the behavior that value selects in that field's row.

Every rule must be exact:
- Define cycle 0 of every delay as a named PCLK rising edge. For register writes, that is the edge on which the APB
  access phase completes.
- For every status bit, state the first edge on which an APB read returns the new value.
- Use only exact timing words ("on the same rising edge", "exactly N PCLK cycles after", "on the first rising edge
  after"). Never use "within", "about", "up to", "shortly" or "eventually".
- For every bit that more than one source can set or clear, give a table of same-edge collisions (hardware set,
  software write-1-to-clear, clear on read, mode change, feature disable) with the winner of each.
- For every writable field, state what a write does while the function it controls is running, and what reads
  return meanwhile.
- Define every combination of mode and configuration fields. Give its exact behavior, or call it illegal and state
  exactly what the block does when software selects it.
- State what each register read returns, including unmapped addresses, write-only registers and reserved bits, and
  what writes to read-only registers do.
- State what happens at every limit: FIFO full and empty, counter wrap, divider and length fields at 0, 1 and their
  maximum.
- State the value of every output and status bit during reset, and the exact edge on which each can first change
  after `PRESETn` rises.
- List every side effect of every access in the field's row, each with a product reason (a FIFO pop, an acknowledged
  event, a recorded underflow). Then state once: "No register access has any effect other than those listed in the
  register table."

Describe behavior at the ports, not your implementation (no internal signal or module names beyond the file layout
sentence). State each rule once, in the section of the field or event that causes it. Define each term once and
reuse it unchanged. Do not restate rules elsewhere. Add no summaries, no consequences, no "note that" paragraphs, and
no examples of combined behavior. The only worked example allowed is the one for a familiar computation. Everything
the RTL does must follow from rules you state.

## Checker config (`diff.json`) and `meta.json`

Follow `examples/diff.json` and `examples/meta.json` (set `"top"` to `{TOP}`). `diff_format.md` lists every field and
input kind. `diff.json` drives legal random APB traffic and pin activity into your design and a buggy copy, and
compares every output every cycle.
- Drive only stimulus the spec calls legal.
- List every register address in `apb.addresses`, weighted toward the ones that matter.
- `data_by_addr` keeps written values useful: small dividers and timeouts, so events happen within a few hundred
  cycles.
- `init_writes` enable the block after each reset.
- Give every device input a rule. For serial inputs, make sure real frames sometimes arrive, not only noise.
- Reach every register, mode and error path with random traffic and `phases`. Add no phase whose purpose is to
  force the rare behaviors you built; we measure how often random traffic reaches them.

## Process

1. Write `{SEED}.v`, `spec.md`, `diff.json` and `meta.json` in this folder.
2. Run `./check.sh`. It compiles (Icarus), lints (Verilator), synthesizes (Yosys), runs your design against itself
   under `diff.json`, injects bugs, and reports how many the checker catches and which kinds survive.
   - It must report at least 40 caught bugs.
   - Surviving bugs that sit only in the rare behaviors you built are expected.
   - Any other cluster of survivors means logic the stimulus cannot reach or the ports cannot show. Fix the stimulus
     or remove the logic.
   Fix everything it reports and rerun until it passes.
3. Reread `spec.md` sentence by sentence against the RTL. Fix every mismatch, every vague timing word, every delay
   without a named cycle 0, and every behavior the spec does not cover. Then run `./check.sh` once more.

## Your final message

For our records only (the engineer never sees it):
1. What the block does, in three sentences.
2. Each mechanism and interaction point, with the spec section that fixes its outcome.
3. For each rare behavior, a witness recipe: the register writes and input activity from reset that reach it, the
   PCLK edge on which it happens, and the read that shows its trace.
4. The five interactions you expect to be hardest to get right from the spec, each with its spec section.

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
When you fix the spec, add or sharpen a rule in the section that owns the behavior. Do not add a consequence, a note
or an example of combined behavior. Rerun `./check.sh` until it passes. End with the same final message as before,
plus one line per failure saying which case it was.

--- RETRY: TOO EASY ---
The files you wrote earlier are in this folder. Strong engineers verified your block too easily: their suites passed
your RTL and caught {CAUGHT_PCT}% of the hidden bugs on average. We need a block that is harder to verify.

Make it harder the way `TASK.md` describes: more state that persists, more effects that land at a later event, more
interacting modes and error paths, with every rule still stated exactly. Do not make it harder by making the spec
vaguer, hiding behavior from the ports, or adding arbitrary logic. You may redesign parts of the block. Keep the
same seed name, top module and APB ports. Rerun `./check.sh` until it passes, reread the spec against the RTL, and
end with the same final message as before.
