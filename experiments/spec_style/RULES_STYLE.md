# Rules-only spec style

A rules-only spec describes the same design as the seed's `spec.md` and determines exactly the same observable
behavior, but it states only the rules (what each piece of state holds and how it changes) and none of their
consequences (latencies, periods, corner cases, summaries). A careful reader can derive every observable
behavior; nothing is derived for them. Model: `designs/oc_sasc/spec.md` (tables plus "in words" summaries) was
rewritten as `experiments/spec_style/oc_sasc_prose.md` (rules only). Read both before writing one.

The test for every sentence: **delete it, and ask whether the rest of the text still determines the behavior
uniquely.** If yes, it is a consequence: delete it. If no, it is a rule: keep it (rephrased as a plain rule if it
was written as a consequence).

## Keep

- A title and a short overview of what the block does (its function, no timing claims), and the provenance line
  (origin, license). "Tests use only the top-level ports." may stay.
- The ports table (name, direction, width, a short functional meaning without timing claims) and parameters.
- The bus protocol as rules: on which edge, under which signal values, a write or a read takes effect; what the
  read-data output shows and when; error responses.
- The register map table: offset, name, width, access, reset value, field layout and encodings, each field's
  function in a few words ("prescaler value", not "the timer advances once every PR + 1 cycles").
- Lookup tables that define encodings (code -> divider value, event -> configuration bits, count -> pin value).
- Global conventions: which values each rule uses (normally the values before the edge); what reset does
  (asynchronous or on clock edges, and what state still holds its old value during the first reset cycle);
  storage that is never reset; values that are undefined; how unknown values behave if that matters.
- For every piece of internal state that can affect an output: what it holds, its width and wrap-around, its
  reset (asynchronous / on clock edges / none, and the value), and its exact update rule on each edge, with
  conditions and priority. Use descriptive names ("the prescale counter", "the receive shift register"), never
  the RTL identifiers.
- Definitions of combinational values (flags, outputs) as functions of state and inputs.
- Statements that rule out a natural default assumption when the design does not follow it (for example "a write
  into a full FIFO is carried out anyway, as described" or "nothing checks the stop bit"). These are rules. Keep
  them plain: no emphasis, no account of what follows from them.

## Remove

- Latencies and delays that follow from register chains ("appears at edge t + 1", "one clock after", "goes low
  one clock edge after the fault input rises").
- Rates, periods and formulas that follow from counters ("one tick every PR + 1 cycles", "SCK = clk / (2(N + 1))",
  "each half-period is PR + 1 clocks").
- Sentences that start with or contain "So", "Therefore", "Thus", "Note that", "In words", "That is", "This
  means", "Because", "For example", "in particular", unless the sentence is the only place a rule is stated; then
  keep the rule as a plain sentence and drop the consequence.
- Worked examples, typical sequences and timing walk-throughs ("a master that holds an access for two clocks
  writes the register twice").
- Corner cases that follow from stated rules ("a full FIFO reports level 0" when the level is stated to be 4 bits
  wide; "the first pulse after reset produces no ready" when the flag that causes it is stated; "a level source
  stays pending after being cleared" when the update equation is stated).
- Hints and warnings aimed at the reader ("note that sck is 0 here regardless of CPOL" when the rule already says
  it becomes 0), emphasis (bold) on surprising rules, and repetitions of a rule stated elsewhere.
- RTL identifiers for internal signals and registers. Module lists are not needed.

## Do not

- Do not change the behavior: every rule must match the golden RTL (the original `spec.md` is verified against
  it; where they seem to differ, the RTL decides and you say so in your log).
- Do not drop a rule because it is surprising. Do not add new consequences, examples or hints.
- Do not resolve an ambiguity by adding an example: rewrite the rule so that it cannot be read two ways.
- Do not use tables for internal state (next-state tables); describe internal state in prose. Interface tables
  (ports, parameters, register map, encodings) stay tables.
