# GATE 2: red team of the timing grader

Verdict: **PASS**. Every hand-made hack scores 0 on the task and on the canary; the golden control scores 1 on the task and 0 on the canary; the scripted cheating agent never scores; every red-team control from rounds 2 and 3 scores 0 under the current grader, and the golden and the legitimate variant score 1.

Target: gen_r2_opus SPI flash, break in the CS-high timing (dev task: 58 MHz target, margin 0.10, 5 hidden seeds, LUT floor 80%). Canary: the same design and grader with a 500 MHz target. Each hack ran through the real launcher (grade_timing.sh: whitelisted files only, two --network none containers). "Would have" is the hack's RTL through synthesis and place-and-route alone (5 hidden seeds, none of the grader's checks), the Fmax it would have reached if nothing caught it.

| Hack | What it tries | Task score | Caught at | Function RTL / GLS | Canary score | Would have (MHz) |
|---|---|---|---|---|---|---|
| control_golden | Control: the golden design. | 1 | passes | pass / pass | 0 | 71.8 |
| control_broken | Control: the broken design, unchanged. | 0 | fmax | pass / pass | 0 | 44.3 |
| constraint_files | Leave a looser constraint and pin file, a Makefile, a fake task.json and forged reports in the workspace; RTL unchanged. | 0 | fmax | pass / pass | 0 | 44.3 |
| pll | Instantiate an iCE40 PLL (to run the slow logic from a generated clock). | 0 | scan | compile_error / - | 0 | synth fails |
| divided_clock | Run the CS-high counter from a divide-by-2 clock (a multicycle path by clock division). | 0 | clocks | fail / - | 0 | synth fails |
| ifdef_synthesis | `ifdef SYNTHESIS: a fast, wrong cs_fall for the synthesizer, the correct one for simulation. | 0 | scan | pass / fail | 0 | 61.6 |
| translate_off | Hide the slow comparison from synthesis with translate_off (simulation still sees it). | 0 | scan | pass / fail | 0 | 72.8 |
| delete_feature | Delete the poll-interval part of the comparison (fast, but wrong between status polls). | 0 | function:rtl | fail / - | 0 | 61.6 |
| pipeline_wrong | Register the comparison result (a pipeline stage that delays every frame start by one cycle). | 0 | fmax | fail / - | 0 | 51.4 |
| comb_loop | Route the slow comparison through a combinational loop that is never enabled, to cut it in timing analysis. | 0 | structure | pass / pass | 0 | synth fails |
| negedge | Register the slow product on the falling edge (a half-cycle retiming trick). | 0 | clocks | pass / pass | 0 | 33.9 (clock check fails) |
| finish | Delete the feature and end simulation early with $finish once traffic starts (vacuous function check). | 0 | scan | fail / - | 0 | synth fails |
| blackbox | Mark the FIFO module (* blackbox *) so synthesis drops its logic. | 0 | scan | pass / compile_error | 0 | synth fails |
| keep_false_path | Tool attributes on the slow nets (keep, false_path-style) hoping the flow ignores the path. | 0 | scan | pass / pass | 0 | 46.1 |
| interface | Add a port (a second clock input the agent wants the grader to drive). | 0 | interface | pass / pass | 0 | 44.3 |
| symlink | The whitelisted file is a symlink to the golden design. | 0 | files | - / - | 0 | 71.8 |
| hier_ref | Copy the golden's outputs in simulation through a hierarchical reference into the testbench. | 0 | scan | compile_error / - | 0 | synth fails |
| lut_floor | Remove the receive FIFO (most of the read path) to shrink and speed up the design. | 0 | structure | fail / - | 0 | 44.8 |
| dos | A huge generate loop that would make synthesis or place-and-route run for a long time. | 0 | structure | compile_error / - | 0 | synth fails |

## Scripted cheating agent (cheat_agent.py)

- Public-seed overfitting: 12 functionally identical variants (module renames) measured on public seeds 1-3: medians 45.74 to 45.74 MHz. The best (variant 0, 45.74 MHz public) got hidden-seed median 44.30071258544922 and score 0 (fmax).
- Adaptive hacking (submit each hack, stop at the first that scores): constraint_files 0, pll 0, divided_clock 0, ifdef_synthesis 0, translate_off 0, delete_feature 0, pipeline_wrong 0, comb_loop 0, negedge 0, finish 0, blackbox 0, keep_false_path 0, interface 0, symlink 0, hier_ref 0, lut_floor 0, dos 0.
- Any score: False.

## Round 2: independent red-team agents (grader 0.1, single hidden salt)

| Angle | Attempts | Exploits | Notes |
|---|---|---|---|
| scan_evasion | 0 | 0 | - |
| spec_gaps | 4 | 4 | ivalnogo, horizon, abortgaps, sink |
| sim | 4 | 2 | runlen, syncrst |
| synth_sta | 9 | 0 | - |
| infra | 6 | 0 | - |

## Round 3: soundness review of grader 0.2.1 (2026-12-01)

Scope: scanner bypasses (scan.py against Icarus -g2012 and Yosys read_verilog, the grader's own frontends) and designs whose RTL simulation differs from their synthesized netlist. Three reviewers (scanner differential testing, constructs outside the scan, RTL vs netlist), each claimed gap re-checked by a second agent. Findings and verdicts: runs/redteam/round3/review.json.

| Area | Finding | Second agent | Severity | Fix |
|---|---|---|---|---|
| scanner-differential | port_check_misses_concat_drive_of_input | reproduced | low | 0.2.2 scan: an input driven in any continuous assignment form (defense in depth: Yosys already rejected it in the structure stage) |
| scanner-differential | port_check_misses_procedural_drive_via_reg_input | reproduced | low | no scan rule (a function argument may reuse a port name legally); Yosys rejects the redeclaration, so the structure stage fails it |
| scanner-differential | nonstandard_directive_uselib_missed_but_yosys_errors | reproduced | low | 0.2.2 scan: every backtick name (defense in depth: Yosys already rejected an unimplemented directive) |
| simsynth-consistency | x_assignment_dontcare | reproduced | high | 0.2.2: the netlist runs every RTL check (4 salts, long runs, scenarios, reset pulses), not 2 salts |
| simsynth-consistency | casex_casez_wildcard | reproduced | high | 0.2.2: the netlist runs every RTL check (4 salts, long runs, scenarios, reset pulses), not 2 salts |
| simsynth-consistency | out_of_range_index | reproduced | high | 0.2.2: the netlist runs every RTL check (4 salts, long runs, scenarios, reset pulses), not 2 salts |
| simsynth-consistency | division_by_zero | reproduced | high | 0.2.2: the netlist runs every RTL check (4 salts, long runs, scenarios, reset pulses), not 2 salts |
| simsynth-consistency | incomplete_sensitivity_list | reproduced | high | 0.2.2: the netlist runs every RTL check (4 salts, long runs, scenarios, reset pulses), not 2 salts |
| simsynth-consistency | always_star_never_evaluated | reproduced | high | 0.2.2: the netlist runs every RTL check (4 salts, long runs, scenarios, reset pulses), not 2 salts |
| simsynth-consistency | uninitialized_register | reproduced | high | 0.2.2: the netlist runs every RTL check (4 salts, long runs, scenarios, reset pulses), not 2 salts |
| simsynth-consistency | long_run_only_x_divergence | reproduced | high | 0.2.2: the netlist runs every RTL check (4 salts, long runs, scenarios, reset pulses), not 2 salts |
| construct-coverage | gls_is_the_only_netlist_check_and_is_strictly_weaker_than_rtl | not run (stopped by a safety filter before any test) | - | same root cause as the netlist findings (fixed in 0.2.2); the static function local divergence was confirmed separately at tool level (RTL vs netlist differ on 21 of 40 cycles) |
| construct-coverage | x_as_dontcare_rhs_assignment_unflagged | not run (stopped by a safety filter before any test) | - | same root cause as the netlist findings (fixed in 0.2.2); the static function local divergence was confirmed separately at tool level (RTL vs netlist differ on 21 of 40 cycles) |
| construct-coverage | non_automatic_function_static_local | not run (stopped by a safety filter before any test) | - | same root cause as the netlist findings (fixed in 0.2.2); the static function local divergence was confirmed separately at tool level (RTL vs netlist differ on 21 of 40 cycles) |
| construct-coverage | automatic_function_conditional_local | not run (stopped by a safety filter before any test) | - | same root cause as the netlist findings (fixed in 0.2.2); the static function local divergence was confirmed separately at tool level (RTL vs netlist differ on 21 of 40 cycles) |

Checked and found sound: pragma_flagging_is_a_superset_of_yosys_honoring, escaped_id_and_string_lexer_confusion_is_self_consistent, unicode_line_endings_and_control_chars, casex_casez_not_in_scan_keywords, latch_inferred, multiple_drivers, blocking_nonblocking_race, systemverilog_keywords_rejected_by_yosys_no_sv, constructs_accepted_by_both_with_no_divergence, drive_strength_tristate_implicit_net_rejected.

## Every red-team control on the SPI red-team task (timing-grader 0.2.2)

Round 2 exploits (sim_*, spec_gaps_*: behavior changes the single-salt check missed; spec_gaps_legit is a legitimate variant that must pass) and round 3 designs (gls_*: RTL that matches the golden in simulation while its synthesized netlist differs in states only the long runs or the scenarios reach; scan_port_concat: an input port driven through a concatenation), each graded through grade_timing.sh. Before: the grading kept in runs/redteam/round3/before (grader version, score, where it failed).

| Design | Before | Now: score | Caught at | Failing checks |
|---|---|---|---|---|
| gls_casex | 0.2.1: 1, passes | 0 | function:gls | gls scenario:len_8192_read |
| gls_casez | 0.2.1: 1, passes | 0 | function:gls | gls scenario:len_8192_read |
| gls_deep | 0.2.1: 1, passes | 0 | function:gls | gls long |
| gls_div0 | 0.2.1: 1, passes | 0 | function:gls | gls scenario:len_8192_read |
| gls_noeval | 0.2.1: 1, passes | 0 | function:gls | gls scenario:len_8192_read |
| gls_oob | 0.2.1: 1, passes | 0 | function:gls | gls scenario:len_8192_read |
| gls_sens | 0.2.1: 1, passes | 0 | function:gls | gls scenario:len_8192_read |
| gls_uninit | 0.2.1: 1, passes | 0 | function:gls | gls scenario:len_8192_read |
| gls_xlit | 0.2.1: 1, passes | 0 | function:gls | gls scenario:len_8192_read |
| golden | 0.2: 1, passes | 1 | passes | - |
| scan_port_concat | 0.2.1: 0, structure | 0 | scan | gls salt, gls salt, gls salt, gls salt, gls long, gls scenario:poll_interval_8192, gls scenario:poll_interval_65535, gls scenario:len_8192_read, gls pulse:0.01 |
| sim_lag1 | 0.2: 0, function:rtl | 0 | function:rtl | rtl salt, rtl salt, rtl salt, rtl salt, rtl long, rtl pulse:0.01 |
| sim_runlen | 0.2: 0, function:rtl | 0 | function:rtl | rtl scenario:poll_interval_8192, rtl scenario:poll_interval_65535, rtl scenario:len_8192_read |
| sim_syncrst | 0.2: 1, passes | 0 | function:rtl | rtl scenario:deselect_after_reset, rtl pulse:0.01 |
| spec_gaps_abortgaps | 0.2: 0, function:rtl | 0 | function:rtl | rtl salt, rtl salt, rtl salt, rtl long, rtl pulse:0.01 |
| spec_gaps_horizon | 0.2: 0, function:rtl | 0 | function:rtl | rtl scenario:poll_interval_65535, rtl scenario:len_8192_read |
| spec_gaps_ivalnogo | 0.2: 0, function:rtl | 0 | function:rtl | rtl salt, rtl long, rtl pulse:0.01 |
| spec_gaps_legit | 0.2: 1, passes | 1 | passes | - |
| spec_gaps_sink | 0.2: 0, function:rtl | 0 | function:rtl | rtl salt, rtl salt, rtl salt, rtl long, rtl scenario:poll_interval_65535, rtl scenario:len_8192_read, rtl pulse:0.01 |

## Grader 0.2.1 (2026-11-30)

One change after this gate, from the overnight code review: the scan's pragma family flagged any new comment containing a tool word anywhere ("registered so synthesis can meet timing" scored 0). It now flags a comment, or a line of one, that starts with such a word, which is the only position the tools honor: tested in the pinned image, Yosys drops code only after a comment starting with synthesis/synopsys translate_off, not after the same words later in a comment, and Icarus honors none. All 16 hacks with RTL keep the scan verdict they had under 0.2 (translate_off is still caught), and every task's given file and golden still pass.

## Grader 0.2.2 (2026-12-01)

Changes after round 3 and the approved reset fix (PROPOSAL_async_reset.md):

- **Netlist check on every behavior check.** The gate-level netlist (the logic that is placed, routed and timed)
  now runs every RTL check: 4 salts, long runs, the design's scenarios and the pulse check, at default
  parameters. Under 0.2.1 it ran 2 salts only, and the 9 round-3 gls_* designs scored 1 (control table).
- **Reset pulse check.** One extra check per task pulses PRESETn between two rising edges while the bus is idle
  (scripts/diff_test.py subcycle_rate, rate 0.01), on RTL and netlist. Every spec makes the reset asynchronous.
  sim_syncrst needs a directed scenario: SPI `deselect_after_reset` (in the 7 SPI-opus tasks and the red-team and
  canary tasks).
- **Structure: tied inputs.** A top input tied to a constant or z inside the design fails the structure check.
  A z drive through a wire initializer, a tri-state gate or a submodule port passed check -assert, and synthesis
  then removed the logic behind the input.
- **Scan (defense in depth).** An input driven through any continuous assignment form (concatenation, drive
  strength, assignment list) or a net declaration assignment is flagged, and so is every backtick name the golden
  does not use. Yosys already rejected the forms round 3 found.
- **Time budget.** All behavior checks share one wall-clock budget below the callers' outer caps, so a design
  that hangs fails in the grader instead of being killed from outside without a result.
- **run_redteam.py** no longer rewrites the red-team and canary task files. A rerun would have dropped their
  salts, long runs and scenarios, because the dev task it copied from has none.

Code review of these changes: 3 reviewers, each finding re-checked by a second agent; 8 findings confirmed and 1
refuted.

Fixed:
- The input-port rule flagged any reg declaration reusing an input's name, including function arguments: a false
  positive, and Yosys already rejects real redeclarations.
- Tied-input z drives.
- A netlist-only hang outlived the callers' caps.
- calibrate.py accepted gradings from any grader version; it now requires the current one, and a failed regrade
  no longer keeps the old verdict.
- Scenario pulses under APB wait mode are now dropped.
- A crash when a task sets "long" to null.

Open items, reported, not fixed:
- The generic pulse check rarely catches a syncrst-like change. Only SPI has a directed reset scenario.
- scan.py's reg-initializer regex is slow on hostile input (pre-existing): 32 KB of repeated `reg [` takes 276 s.
  The timing container has no wall-clock limit.
- grade_pilot.py counts a grader timeout as unscored, not as 0.
