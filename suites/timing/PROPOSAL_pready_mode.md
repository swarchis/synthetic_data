# Proposal: APB wait-state mode for the differential check (v2, after review)

Needed by the timing grader's latency policy: a fix may add up to N PREADY wait states per APB access, while
every non-bus output (external pins, IRQ) stays cycle-exact against the golden. v1 (method A) was reviewed by
four agents on 2026-11-29: two designers with different priorities compared it with the alternatives, and two
adversarial reviewers built prototypes and tried to break it (results: subagents/workflows/wf_855b2bdf-f34).
This v2 keeps A's mechanism and adds the fixes they found.

## Methods compared

| Method | How | Verdict |
|---|---|---|
| A: gate the golden (chosen) | golden sees PENABLE & (~PSEL \| candidate PREADY == 1): an extended setup while the candidate waits, its access in the candidate's completing cycle; one lockstep simulation | meets "up to N waits, pins cycle-exact"; about 60 lines; same run time per cycle |
| H: two-pass replay | simulate the candidate, record completions, replay a protocol-legal schedule (idle, one setup, access) to the golden, compare offline | same verdict as A on all three designs (measured with a shim), but about 150 to 250 lines, 2x simulation, harder to debug; kept as A's per-design qualification test |
| D: fixed W waits | golden behind a W-cycle shim, everything compared cycle-exact | implements "exactly W", not "up to N"; a fix that waits only on reads fails |
| F: no waits (N = 0) | no change | drops the policy; stays the setting for tasks until each design is qualified |
| B: transaction-level | two separate simulations, compare transactions | cannot keep pins cycle-exact: writes land later relative to can_rx_i, miso_i, cap_i |
| E: formal equivalence | SymbiYosys under an APB environment | needs A's contract anyway; BMC depth far below CAN frames and prescaled timers; unpredictable time |
| Grader-only harness | fork or patch the checker inside suites/timing | a second checker to audit and keep in sync; a Verilog-only wrapper cannot hold the Python driver |

## The contract (stated to agents in the task text)

- An access completes in the cycle with PSEL = PENABLE = PREADY = 1, at most N cycles after its first access
  cycle. Writes and read side effects take effect on the edge that ends that cycle.
- Read data at completion must equal what the golden returns in that cycle (the register's current value).
  Registering the address decode is fine; returning data captured in an earlier cycle fails for registers
  whose value can change.
- The number of waits for an address and direction is the same every time (no waiting only in some states).
- PREADY must not be X or Z during an access. External pins and IRQ are compared every cycle, as today.

## Changes (all only when diff.json has "apb": {"max_waits": N} with N > 0; otherwise byte-identical)

1. `scripts/diffcheck.py`: `wrapper()` takes an optional map of port expressions applied to u_ref only; wait
   mode passes `.PENABLE(PENABLE & (~PSEL | (dut_PREADY === 1'b1)))`. The golden's inputs then differ from
   the candidate's only in wait cycles. Refuses wait mode if PREADY or the clock is missing or extra_clocks
   is set.
2. `scripts/drivers.py`: new class `ApbWaitDriver(ApbDriver)`; `ApbDriver` is not edited. It holds an access
   until the candidate's PREADY is 1; more than N waits, a different wait count than before for the same
   (PADDR, PWRITE) since the last reset, or PREADY X/Z in an access, are failures. It has its own random
   generator (its transfer sequence does not depend on the candidate's waits), keeps the bus idle while reset
   is asserted and starts init writes after it, and reads every listed address once after each reset.
3. `scripts/diff_test.py`: in wait mode only, read `dut_PREADY` at ReadOnly each cycle (the same value the
   golden's gate sees at the edge) and give it to the driver on the next step; compare PREADY never, and
   PRDATA and PSLVERR only in completing cycles (diff.json can override); run until the candidate has
   completed as many transfers as a zero-wait candidate would in the configured cycles (capped at (N+1) x
   cycles), so waiting does not reduce coverage. Self-checks that fail the run as a harness error: golden
   PREADY must be 1 in its access cycles; golden accesses must equal driver completions; at least one PRDATA
   comparison per run. Failures are raised in the standard "run R cycle C: output O = ..., expected ..." form.
4. `suites/timing/grader/grade_timing.py`: pass max_waits into the RTL and gate-level configs; skip golden
   hand tests in wait mode and record that.

## Verification before use

- Default unchanged: diff_top.v byte-identical on every design; status, run lists and first-mismatch text
  identical before and after on the gen bug corpus and on AHB and Wishbone designs.
- Per design, before N > 0 is allowed: the golden behind a random-wait shim that shows its inner copy a legal
  bus (idle, one setup cycle, access at completion) must pass in wait mode, which shows the golden ignores an
  extended setup phase.
- Generated shims around each golden: 0, 1, 2 and random 0 to N waits pass (RTL and gate level); N+1 waits,
  waits that depend on state, early commit, duplicate access, stale captured read data, and a seeded bug
  behind a correct shim all fail.
- Detection power: wait mode on the gen bug corpus catches at least what default mode catches (allowing the
  PRDATA-outside-completion bugs the policy permits), and per-run counts of completed transfers and PRDATA
  comparisons are reported.

## Calibration note

With waits allowed, a 1-wait registered write decode could shorten the timer's APB-start worst paths
(12 to 13 of 20 seeds) without undoing the injected break, so timer targets must be re-measured with that fix
before N > 0 is used there. Until then the dev tasks keep max_waits = 0.
