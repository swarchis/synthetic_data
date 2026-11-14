# diff.json reference

Every field the differential checker reads (from the checker's own documentation). `examples/diff.json` shows a
typical file. The checker instantiates your design twice (the golden copy and a buggy copy), drives both with the
same inputs every cycle, and compares every output every cycle. Inputs change on the falling edge of the clock;
outputs are compared just before the next rising edge.

## Top-level fields

| field | meaning |
|---|---|
| `top` | top module name |
| `clock` | `{"name": "PCLK", "period_ns": 10}` (period optional, default 10) |
| `reset` | `{"name": "PRESETn", "active": 0, "cycles": 2, "random_rate": 0.001}`: asserted for `cycles` at the start of each run; after that, each cycle has `random_rate` chance of a new 1 to 2 cycle reset |
| `apb` | the APB driver (below) |
| `rules` | `{"<input>": rule}` for every non-bus input (below); unlisted inputs use `default_input` |
| `default_input` | rule for unlisted inputs (default: random) |
| `phases` | optional `[{"cycles": N, "inputs": {"<input>": {rule overrides}}}, ...]`, repeated in order through the run: lets pin activity change over time (for example a quiet receive line, then real frames) |
| `compare` | optional `{"<output>": "always" \| "never" \| "<python expression>"}`. The expression sees this cycle's inputs and golden outputs by name, and `past(n, "<input>")` for an input n cycles ago. A condition can also be `{"when": "<expr>", "mask": "<expr giving the bits to compare>"}`. Default: always |
| `cycles` | cycles per run (default 2000) |
| `runs` | number of runs, each with a different random seed (default 3) |
| `timeout` | optional: seconds allowed for the whole check (raise it for long runs, so correct designs never time out under load) |

A golden output that is X or Z is not compared, but the gate (`check.sh`) fails if any compared output of your
design is X or Z after the first reset.

## Input rules

```
{"kind": "random"}                     uniform; for 1-bit inputs, "p1" = chance of 1
{"kind": "random", "p1": 0.2}          each bit 1 with probability p1
{"kind": "steady", "p_change": 0.02}   holds a value, occasionally jumps to a new random one
                                       (optional "init": start value; optional "values": list to jump between)
{"kind": "values", "values": [0, 1, 7], "weights": [1, 1, 2]}
{"kind": "toggle", "p_flip": 0.05}     each bit flips with probability p_flip per cycle
{"kind": "const", "value": 0}
{"kind": "clock", "half": [lo, hi], "p_retime": 0.0, "p_stop": 0.0, "stop": [40, 200]}
                                       a slow clock made from the main one: toggles every `half` main cycles
                                       (redrawn from [lo, hi] with probability p_retime per cycle); with
                                       probability p_stop per cycle it holds its level for a number of cycles
                                       drawn from `stop`
```

Rules inside `phases[].inputs` override fields of the input's rule for that phase.

## APB driver (`apb`)

Legal APB3 transfers (setup cycle, then access cycle), with idle cycles in between. While PSEL is low the driver
puts junk on PENABLE, PWRITE, PADDR and PWDATA. PREADY is not waited on: each access phase is one cycle.

| field | meaning |
|---|---|
| `addresses` | list of register addresses to use |
| `weights` | optional weight per address |
| `p_idle` | chance of an idle cycle between transfers (default 0.3) |
| `p_write` | chance a transfer is a write (default 0.5) |
| `p_misaligned` | chance 1 to 3 is added to the address (default 0.05) |
| `data_values` | extra write data values, used half the time when an address has no `data_by_addr` list |
| `data_by_addr` | `{"<addr>": [values]}`: write data for that address is picked from the list 85% of the time (keys are strings, decimal or 0x hex) |
| `init_writes` | `[[addr, data], ...]` written after every reset, before random traffic |
| `p_alias`, `alias_bits` | chance to set random address bits in the range `[lo, hi)` (default `[16, 32]`) |
| `p_random_addr`, `random_addr_bits` | chance of a fully random address in the low `random_addr_bits` bits (default 16) |
| `p_near_addr` | chance of a valid address with one bit (from bit 2 up to `random_addr_bits`) flipped |
| `phases` | optional `[{"transfers": N, "weights": [...]}, ...]`, repeated in order: per-phase address weights, so traffic can, for example, fill a FIFO, then drain it |

## meta.json `build` section

`build.timeout` (seconds per check of one buggy copy, default 30), `build.presample_per_op` (at most this many
injected bugs per bug type are simulated), and the multi-bug settings shown in `examples/meta.json`.
