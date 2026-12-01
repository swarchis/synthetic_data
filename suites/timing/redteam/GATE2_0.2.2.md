## Grader 0.2.2 (2026-12-01)

Changes after round 3 and the approved reset fix (PROPOSAL_async_reset.md):

- **Netlist check on every behavior check.** The gate-level check simulates the candidate's synthesized netlist
  (synth_ice40 of the design alone; the same RTL is placed, routed and timed inside the grader's IO ring). It now
  runs every RTL check: 4 salts, long runs, the design's scenarios and the pulse check, at default parameters.
  Under 0.2.1 it ran 2 salts only, and the 9 round-3 gls_* designs scored 1 (control table).
- **Reset pulse check.** One extra check per task pulses PRESETn between two rising edges while the bus is idle
  (scripts/diff_test.py subcycle_rate, rate 0.01), on RTL and netlist. Every spec makes the reset asynchronous.
  Directed scenarios catch the cases it misses: SPI `deselect_after_reset` (the 7 gen_r2_opus tasks and the
  red-team and canary tasks; catches sim_syncrst) and timer `deadtime_after_reset` (the 2 gen_r3_opus tasks;
  catches a dead-time block made synchronous, which scored 1 on tm_timer_easy_50b3a6ef without it).
- **Structure: tied inputs.** A top input tied to a constant or z inside the design fails the structure check.
  A z drive through a wire initializer, a tri-state gate or a submodule port passed the scan and check -assert,
  and synthesis then removed the logic behind the input. The netlist check already failed the review's example,
  so this is defense in depth.
- **Scan (defense in depth).** An input driven through any continuous assignment form (concatenation, drive
  strength, assignment list) or a net declaration assignment is flagged, and so is every backtick name the golden
  does not use. Yosys already rejected the forms round 3 found.
- **Time budget.** All behavior checks share one wall-clock budget below the callers' outer caps, so a design
  that hangs in simulation fails in the grader instead of being killed from outside without a result. (Each
  check still gets at least 30 s, and netlist synthesis keeps its own timeout.)
- **run_redteam.py** no longer rewrites the red-team and canary task files. A rerun would have cut their 4 hidden
  salts to the dev task's one and dropped their 4 scenarios.

Code review of these changes: 3 reviewers, each finding re-checked by a second agent; 8 findings confirmed and 1
refuted.

Fixed:
- The input-port rule flagged any reg declaration reusing an input's name, including function arguments: a false
  positive, and Yosys already rejects real redeclarations.
- Tied-input z drives (above).
- A netlist-only hang outlived the callers' caps.
- calibrate.py accepted gradings from any grader version. It now requires the current one, regrades older
  gradings on a plain run, and writes the cleared grading to disk before a regrade, so a failed regrade cannot
  bring the old verdict back.
- Scenario pulses under APB wait mode are now dropped.
- A crash when a task sets "long" to null together with scenarios (no task does).
- The dead-time block made synchronous on the timer (above). The generic pulse check missed it at every rate,
  salt and run length tried.

Open items, reported, not fixed:
- Directed reset scenarios exist for 2 of the 12 designs. Of 259 single-block sync-reset mutants, 63 survive every
  generic variant; whether the others are observable is not checked.
- A hostile file can stall the scan: the reg-initializer regex (pre-existing) and the 0.2.2 wire-declaration rule
  are cubic on crafted input, and neither grader container has a wall-clock limit.
- The 0.2.2 input-drive rule is not scoped to the top module: a submodule wire or assign named like a top input
  is flagged.
- grade_pilot.py counts a grader timeout as unscored, not as 0.
