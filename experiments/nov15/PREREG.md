# nov15: pre-registered bug selection and analysis

Written 2026-11-15, before any bug was selected and before any model was run on the nov15 designs.
No model test-suite result is used to choose, tier or drop a bug.

## Designs

`designs_nov15/gen_r2_fable` (SPI NOR flash controller) and `designs_nov15/gen_r3_opus` (32-bit timer): harder
copies of the two kept hard designs, with the same top module and ports. Each design's `CHANGES.md` lists the
new rules.

## Candidate bugs

1. Every mutant that `scripts/inject_subtle.py` makes on the nov15 golden: dropped condition (`drop_term`),
   priority swap, off-by-one, stage swap, truncated width, missing reset, blocking assignment. Deduplicated by
   source text.
2. `in_new`: the mutated line is in RTL that differs from the original design (difflib on lines).
3. Kill rate `k` = share of 200 constrained-random runs (1500 cycles each, salt `nov15-killrate`) in which
   any output differs from golden. The stimulus is the design's own `diff.json`: legal APB traffic and pin
   rules only, which is what the spec allows. Script: `experiments/nov15/build_bugs.py`.
4. Dropped: does not compile, or the check times out.

## Tiers (fixed)

| Tier | Kill rate | Runs out of 200 |
|---|---|---|
| easy | > 10% | 21 or more |
| medium | 1% to 10% | 2 to 20 |
| hard | < 1% | 0 or 1 |

## Order and quotas (fixed)

- Quota per design: 13 easy, 13 medium, 14 hard (40, the same count as the original runs).
- Within each tier, candidates are put in a fixed order: `in_new` candidates first, then the rest. Within each
  group the order is a seeded shuffle (`random.Random("nov15-<seed>-<tier>")`), then interleaved by bug type
  (round robin over types, in that shuffled order) so one type cannot fill a tier.
- Candidates are audited in that order until the tier's quota is met. A tier that runs out keeps fewer bugs;
  it is never filled from another tier.

## Audit per candidate (keep only if both hold)

- (a) Spec trace: the exact `spec.md` sentence(s) the mutant violates, quoted.
- (b) Witness: a targeted cocotb test, using only inputs the spec allows, that passes on golden and fails on
  the mutant. It is run by the harness, not taken on trust.
- A candidate with no spec sentence or no witness is dropped as "no visible or no spec-pinned effect", with
  the reason logged. A kill rate of 0 with a witness is kept as hard.
- The audit sees only the golden, the mutant diff and the spec. It never sees any model suite.

The audited, kept list is frozen into `experiments/nov15/bugs/<seed>/mutants.json` (40 task ids, with tier
and kill rate in `experiments/nov15/bugs/<seed>/selected.json`). Its SHA-256 is recorded in
`experiments/nov15/FROZEN.md` before the first model call.

## Experiment

- Spec-only suite mode, prompt `ts2`, 8 samples per design per model, the same as the original runs.
  Models: GPT-6.1 Terra (effort medium, 24000 max output tokens), Claude Opus 5.5 and Claude Fable 5.2
  (effort medium, `claude -p`, no tools).
- Cut-off fix (Claude): answers are read from `stream-json` and every assistant turn's text is joined, and
  `CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000`. A call is cut off if it ran more than one turn or stopped on
  `max_tokens`; cut-off rate is logged per run. Terra: cut off when the API reports `max_output_tokens`.
- Grading with no network, `scripts/run_testgen.py grade`, with the frozen `mutants.json` placed in each run.

## Analysis (fixed)

- Strict: the original score (0 for a suite with any test failing on golden).
- Lenient: mean catch rate over suites that pass golden only.
- Partial: the original partial score (tests failing on golden dropped), also shown.
- 95% CIs: bootstrap over suites (10,000 resamples, seed 0), per model, and pooled over both designs.
- Per tier: share of that tier's bugs caught, over golden-passing suites, per model.
- Golden-fail rate and cut-off rate per model.
- Comparison: the same models on the original designs (`results/gen/final/` on the `hard-designs` branch and
  `results/gen/rerun_20261114`, `rerun_20261115`).

## Audit of golden failures (step 5)

Every suite that fails on golden is audited the way the original run did (`experiments/gen_designs/AUDIT.md`).
If the cause is a spec gap, the spec is fixed, the change is logged in `experiments/nov15/SPEC_CHANGES.md`,
and the affected suites are rerun. Scores are reported both before and after that fix.
