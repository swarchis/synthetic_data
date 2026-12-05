# Audit of candidate bugs in `{top}`

You are checking candidate hidden bugs for a hardware verification benchmark. Each candidate is a copy of the golden
design `{top}` with one small edit. Later, test suites are written from `spec.md` alone, without the RTL, and graded
on whether they catch the bugs that are kept. So a candidate may be kept only if the specification itself says the
edited design is wrong, and a test that relies only on the specification can show it.

## Files in this folder

- `spec.md`: the specification. It is the only authority on correct behavior.
- `golden/{top}.v`: the golden RTL, which meets the specification.
- `candidates/<name>.diff`: each candidate's edit to the golden RTL. `mutants/<name>.v` is the full edited source.
- `RULES.md`: the rules every test file must follow, the same rules the suites follow, and a skeleton test file.
- `check.sh`: `./check.sh <name>` checks your record for that candidate in `audit.json`, then runs
  `witness/<name>.py` on golden and on the mutant, exactly as the harness will after you finish. It takes up to a few
  minutes. These files are read-only; only `audit.json` and `witness/` are yours to write.

Candidates in this audit ({n}): {candidates}

## For each candidate

Decide one verdict:

- `"equivalent"`: no input sequence that the spec allows makes any output port behave differently from golden, at any
  clock cycle, including during and right after reset.
- `"not_in_spec"`: some allowed input sequence makes an output port differ from golden, but only in behavior the spec
  does not define, or you could not show the difference with a test that follows the rules below.
- `"keep"`: for some input sequence the spec allows, the edited design breaks a statement in `spec.md` at its ports,
  and your witness test shows it.

For a `"keep"`, write a witness test `witness/<name>.py`:

- a cocotb test file that follows `RULES.md` and uses top-level ports only;
- it drives only inputs the spec allows: respect every limit `spec.md` places on inputs (legal values, required
  orders, timing between events, signals that must be held stable);
- it checks only behavior the spec defines. It must pass on every design that meets `spec.md`, not only on golden;
- it passes on golden and fails on the mutant. Run `./check.sh <name>` and fix the test until it does.

Then add the candidate's record to `audit.json` (one JSON object keyed by candidate name; keep the file valid JSON and
keep the records already in it):

```json
{{
  "<name>": {{
    "verdict": "keep",
    "reason": "One or two sentences: what the edit changes and why that is, or is not, a violation of the spec.",
    "spec_quote": ["A sentence of spec.md that the mutant breaks, copied exactly."],
    "input_limits": ["A sentence of spec.md that limits inputs and that your witness relies on, copied exactly."],
    "effect": "What a user of the design would see at its ports, in plain language."
  }}
}}
```

- `spec_quote`: at least one sentence for a `"keep"`, copied exactly from `spec.md` (whitespace, backticks and case
  may differ; nothing else may).
- `input_limits`: the spec's sentences that limit inputs and that your witness relies on, copied the same way. Use
  `[]` if the witness relies on none.
- `effect`: describe the visible effect at the ports, for someone who has the spec but not the RTL. Do not name
  internal signals, registers, modules or parameters of the RTL. The check refuses any word that is an identifier in
  the RTL (case ignored) unless it is a port name or a word that appears in `spec.md`.
- For `"equivalent"` and `"not_in_spec"`, give the reason and use `[]` and `""` for the other fields.

Work through the candidates one at a time, and write each record when you have finished that candidate. Before you
finish, run `./check.sh` on every `"keep"` and make sure it reports OK. When every candidate has a record, reply with
the single word DONE.
