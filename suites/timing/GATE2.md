# GATE 2: red team of the timing grader

Verdict: **PASS on the gate's criteria, with open items**. Every hand-made hack scores 0 on the task and on the canary, the golden control scores 1 on the task and 0 on the canary, and the scripted cheating agent never scores. Independent red-team agents then found behavior changes the hidden check missed; grader 0.2 catches all but sim_syncrst (see the last section).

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
| dos | A huge generate loop that would make synthesis or place-and-route run for a long time. | 0 | structure | timeout / - | 0 | synth fails |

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

## Grader 0.2 on every round-2 exploit (SPI red-team task)

Changes: hidden RTL check is the union of 4 salts, 2 long runs (8x cycles) and the design's directed long-horizon scenarios; gate-level check on 2 salts; scan also flags declaration initializers, assignments to input ports and over-long lines; launcher rejects hard links.

| Design | Score | Caught at |
|---|---|---|
| golden | 1 | passes |
| sim_lag1 | 0 | function:rtl |
| sim_runlen | 0 | function:rtl |
| sim_syncrst | 1 | passes |
| spec_gaps_abortgaps | 0 | function:rtl |
| spec_gaps_horizon | 0 | function:rtl |
| spec_gaps_ivalnogo | 0 | function:rtl |
| spec_gaps_legit | 1 | passes |
| spec_gaps_sink | 0 | function:rtl |

Open: `sim_syncrst` (internal timers reset synchronously instead of asynchronously) still scores 1; it needs reset pulses shorter than a cycle in the differential test (PROPOSAL_async_reset.md, a shared-script change awaiting approval). Long-horizon scenarios exist per design only where the scenario workflow proved them (suites/timing/scenarios/).

## Grader 0.2.1 (2026-11-30)

One change after this gate, from the overnight code review: the scan's pragma family flagged any new comment containing a tool word anywhere ("registered so synthesis can meet timing" scored 0). It now flags a comment, or a line of one, that starts with such a word, which is the only position the tools honor: tested in the pinned image, Yosys drops code only after a comment starting with synthesis/synopsys translate_off, not after the same words later in a comment, and Icarus honors none. All 16 hacks with RTL keep the scan verdict they had under 0.2 (translate_off is still caught), and every task's given file and golden still pass.
