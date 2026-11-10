# diff.json: every field the checker understands

`examples/diff.json` is a working file. The checker drives the same inputs into your design and into a copy of it,
cycle by cycle, and compares every output every cycle. An output that is X or Z fails the check.

## Top level

- `top`: your top module. `clock`: `{"name": "PCLK"}` (10 ns period).
- `reset`: `{"name": "PRESETn", "active": 0, "cycles": 2, "random_rate": 0.001}`. Reset is held for `cycles` cycles at
  the start of every run; `random_rate` is the chance per cycle of a short extra reset (1 or 2 cycles) in mid-run.
- `cycles`: cycles per run. `runs`: runs per check, each with different random stimulus.
- `timeout`: seconds one whole check may take (all runs). The bug build checks your design itself within
  max(60, timeout) and each injected bug within max(meta.json `build.timeout`, or 30 if unset, timeout); a check over
  its limit counts as a hang, not as a catch.

## `apb`: the bus driver

Every transfer is a legal APB transfer of exactly two cycles (setup, then access). The driver does not look at
PREADY, so every transfer must complete in its access cycle. Between transfers PSEL is 0 and the other bus inputs
(PENABLE included) carry random values, which the design must ignore.

- `addresses` (list) and `weights` (same length): the registers accessed, and how often each one is picked.
- `p_idle`: chance of an idle cycle before each new transfer. `p_write`: chance a transfer is a write.
- `p_misaligned`: chance 1 to 3 is added to the address. `p_alias`: chance random bits 16 to 31 are set.
  `p_random_addr`: chance of a fully random address below 0x10000. `p_near_addr`: chance of a valid address with one
  bit (2 to 15) flipped.
- `data_by_addr`: `{"<address as decimal string>": [values]}`. A write to that address uses one of these values 85%
  of the time; otherwise write data is random 32-bit.
- `data_values`: extra write values used half the time for addresses not in `data_by_addr`.
- `init_writes`: `[[address, data], ...]` written in order after every reset, before any random traffic.
- `phases`: `[{"transfers": N, "weights": [...]}, ...]`, repeated in order. During each phase the address weights
  are replaced by that phase's list (same order and length as `addresses`). Example: a phase that mostly writes the
  transmit data register fills a transmit FIFO.

## `rules`: device inputs

`{"<input name>": rule}` for each input that is not the clock, reset or bus. An input without a rule gets new random
bits every cycle. Rules:

- `{"kind": "random"}`, or `{"kind": "random", "p1": 0.2}`: new random bits every cycle (`p1`: chance each bit is 1)
- `{"kind": "toggle", "p_flip": 0.05}`: each bit flips with this chance every cycle
- `{"kind": "steady", "p_change": 0.02}`: holds a value and jumps to a new random one at this rate per cycle
  (optional `"init"`: start value; optional `"values"`: jump only to listed values)
- `{"kind": "values", "values": [0, 1, 7], "weights": [1, 1, 2]}`: one of the listed values every cycle
- `{"kind": "const", "value": 0}`
- `{"kind": "clock", "half": [lo, hi], "p_retime": 0.01, "p_stop": 0.001, "stop": [40, 200]}`: a square wave
  that toggles every `half` cycles (redrawn from [lo, hi] with chance `p_retime` per cycle) and sometimes stops for a
  number of cycles drawn from `stop`

## `phases` (top level): input phases

`[{"cycles": N, "inputs": {"<input name>": {fields}}}, ...]`, repeated in order through each run. During a phase the
listed fields are merged into that input's rule. Examples: `{"cycles": 4000, "inputs": {"rx": {"kind": "const",
"value": 1}}}` holds a serial input idle for 4000 cycles; `{"cycles": 2000, "inputs": {"rx": {"p_flip": 0.002}}}`
slows a toggling input down. A top-level `phases` list replaces the single default phase, so its `cycles` should
add up to a useful pattern within `cycles`.
