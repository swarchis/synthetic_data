# hard_ab GATE 1: bug-set tooling checks

- (a) **PASS**: 30 of 30 candidates have the same operator, status, kill_runs and killing runs as nov15; 30 of 30 the same tier. Salt `nov15-killrate`, 200 runs x 1500 cycles, time limit 75 s, 2 jobs: 4.0 min (16 s mean, 33 s max per candidate), 0 timeout retries.
- (b) **PASS**: the current-set freeze picks 40 bug tasks for gen_r7_opus; identical to run3's final Terra mutants.json (40), order included.
- (c) **PASS**: 21 checks ok, 0 failed (`results/hard_ab/gate1/check_c/test_spend_guard.log`). Tight budget $0.10 with greedy billing: `$0.0736 (8 requests worst $0.3)`.
- (d) soundness: the screen on nov15's 8 kept kill_runs 0 hard bugs: 0 equivalent, 8 unproven (8.3 min). Must be 0 equivalent: **PASS**.
- (d) screen: 75 kill_runs 0 hard candidates screened in 18.5 min (-seq 5, 41 s mean, 430 s max each): **65 proven equivalent** (blocking_assign 49, priority_swap 8, reset_missing 6, width_trunc 2), 10 to the audit (ports unproven 10).
  - Against nov15's audit: of the 65 screened out, nov15 dropped 65 and kept 0 (must be 0). nov15 dropped 67 of the 76 hard candidates; the screen proves 65 of those.
- (d) audit: 11 audited in 3 calls (0 failed), 7.2 plan minutes, **0.65 min per candidate**. Verdicts: keep 9, equivalent 2.
  - **Kept 9** (nov15 kept 9): both kept 9, new [], nov15's not kept [].
  - Without blocking_assign and reset_missing (what S6 keeps of these operators): kept 4, nov15 4.
- Verilator: **not usable** in rtl-env (cocotb requires Verilator 5.036 or later, but using 5.020.  Stop.). PREREG item 3: every blocking_assign candidate is dropped from the tiered sets.
