# Spec-style experiment

Question: does the way a spec is written change how hard the test-writing task is? On oc_sasc, with a spec
that gives every rule as a register table (designs/oc_sasc/spec.md), Terra scored 91% and Luna 61%. Here the
same rules are rewritten as datasheet prose (`oc_sasc_prose.md`): no register tables, no internal signal
names, and no summaries that spell out consequences (latencies, corner cases); every behavior must still
follow from the stated rules.

The models are then asked again with only the spec text changed:

    python3 scripts/run_testgen.py ask ... --mode suite --seeds oc_sasc --spec-file experiments/spec_style/oc_sasc_prose.md

Grading is unchanged: the same golden design and the same 40 hidden buggy versions (chosen deterministically
per seed), so the scores are directly comparable with the table-spec runs.

## Checking that the prose spec is complete and unambiguous

Independent readers (fresh agents that see only the prose spec, not the RTL or the table spec) each write a
cycle model, which `check_model_sasc.py` compares with the golden RTL on every cycle, using exactly the
stimulus of scripts/spec_checks/test_oc_sasc_spec.py. Every mismatch is then traced to either a reader's
mistake (the spec states the behavior) or a spec defect (fixed in the spec, and the check is redone).

### Model interface

A model file defines `class Model` with:

- `areset(self)`: called at the start of every cycle in which `rst` = 0, before outputs are compared: apply
  asynchronous resets here.
- `edge(self, rst, inputs)`: called at each rising clock edge. `rst` is the reset input during the cycle that
  the edge ends (0 = reset), `inputs` a dict of the other inputs during that cycle: `div0`, `div1`, `loop`,
  `rxd_i`, `cts_i`, `din_i`, `we_i`, `re_i`. Update all state as the design does on that edge.
- `outputs(self)`: a dict with `txd_o`, `rts_o`, `full_o`, `empty_o`, `dout_o` for the current cycle, as ints, or
  `None` where the value is unknown (unknown values are not compared).

Each cycle the harness applies new inputs after the falling edge, calls `areset()` if `rst` = 0, compares
`outputs()` with the RTL, then calls `edge()` at the rising edge. Reset is held for the first 8 cycles and
comparisons start at cycle 17.

    docker run --rm --network none -e MODEL_FILE=/work/experiments/spec_style/models/<file>.py \
        -v "$(pwd)":/work -w /work/experiments/spec_style rtl-env make -f Makefile.check_sasc

## Validation results (2026-11-07)

Five fresh agents each wrote a model from one spec alone (3 from the prose spec, 2 from the table spec as a
control); none saw the RTL or the other spec. Every model matched the RTL on the first run: 998,557 values
each, 0 mismatches (models in models/). So both specs determine the observable behavior for a careful
reader, at least under this stimulus. The checkers still listed latent gaps that this stimulus never reaches,
and all were fixed before the model runs:

- prose spec: the bit counters' width and wrap (4 bits, 15 -> 0), `txd_o` being set to 1 by reset, the
  "was busy at the previous bit tick" flag being a reset-cleared register, the convention that every rule
  uses pre-edge values, the first reset cycle (edge-reset registers still hold old values), and one
  ambiguous sentence about the bit tick. These are stated rules now; no consequences were added.
- table spec (designs/oc_sasc/spec.md, already used for the first oc_sasc runs): two "in words" sentences
  were only true from reset (`div0` = 0 keeps `ps_clr` high; `div1` = 0 stops the ticks), and one sentence
  said no-reset registers see reset values during reset (not in the first reset cycle). Fixed and checked
  with the verified model; the register tables themselves were right. The first table-spec runs used the
  old wording; the failures examined there (Terra's one, two of Luna's three) did not involve these
  sentences; Luna's third failure was not examined (results/testgen_failure_audit.md).

## Result (2026-11-07)

Same chip, same 40 hidden buggy versions (identical mutants.json), 13 suites per model per arm:

| Spec shown | Terra strict | Terra partial | Terra suites passing golden | Luna strict | Luna partial | Luna suites passing golden |
|---|---|---|---|---|---|---|
| register tables + "in words" summaries (designs/oc_sasc/spec.md) | 91.0% | 91.0% | 12/13 | 60.6% | 76.5% | 9/13 |
| prose, same rules, no summaries (oc_sasc_prose.md) | 75.0% | 87.7% | 10/13 | 0.0% | 26.5% | 0/13 |

Runs: results/testgen_openai-gpt-6.1-terra_20261107-0604 / -0815 and results/testgen_openai-gpt-6-luna_20261107-0604 /
-0815. Luna's drop is far beyond chance (permutation p = 0.0004 on strict scores; 95% bootstrap interval for the
drop 39 to 81 points). Terra's 16-point drop was not significant with 13 suites per arm (p = 0.15), so a second
Terra batch of 13 per arm was run (results/testgen_openai-gpt-6.1-terra_20261107-0907 table, with the corrected
table wording: 84.4%; -0906 prose: 73.7%). **Pooled, 26 suites per arm: Terra 87.7% (table) vs 74.3% (prose), a
13-point drop that is still not significant (permutation p = 0.14; 95% interval -6 to +32 points; 23 vs 20 suites
pass golden).** The 5 failing suites of the second batch were audited the same way (results/_audit_sasc_batch2/):
all model or coding errors, 0 spec defects.

**Every failure on golden in the prose arm was audited** (results/_audit_sasc_prose/; Terra's 3 suites patched and
rerun to the end, Luna's first failures; each audit challenged by an adversarial verifier): all are model errors,
0 spec defects, no disagreements. What went wrong:

- Luna (6 of its 11 failing suites): kept `div1` = 0 (the skeleton's idle default) or chose it as "fastest". In
  the prose, the rules imply that `div1` = 0 held from reset gives no ticks at all; the table spec said so in a
  summary sentence. 4 more used textbook baud formulas (e.g. 4(div0+1)(div1+1)) and 1 miscounted FIFO entries.
- Terra: a bit-period formula that is wrong for `div0` = 1 (the stage-2 flag stays high two cycles and its clear
  wins over a stage-1 pulse), and assuming the FIFO "wrapped" flag resets asynchronously like the pointers
  (the prose says only the pointers do).

**Reading:** stating consequences ("div1 = 0 stops the ticks"; "there is no simple formula") makes the task much
easier for the weaker model (Luna collapses from 61% to 0% without them); for Terra the drop is moderate and not yet
statistically established. Stating only the rules leaves the model to derive the consequences, and that is where
models fail (Terra's prose-arm failures are the same two derivations, every time: the bit period for div0 = 1 and the
FIFO flag that resets on a clock edge, not asynchronously). This matches UART and I2C, the two designs that are hard for Terra, whose quirks follow from stated
rules but are not spelled out.

**Confound (conservative):** the starting skeleton was fixed between the two arms (the table arm's skeleton
treated SASC's active-low `rst` as active-high and idled `rxd_i` at 0; the prose arm's was correct). The prose
arm had the better skeleton and still scored lower, so this does not explain the drop.
