# hard_ab step 5: changes to the designs

Written only by `experiments/hard_ab/step5_fixdiff.py`, one section per fix round, appended in order. Each section
gives the design, its arm, the defects the fixer grouped (one per distinct root cause), and the sha256 of each changed
file before and after. The diffs are in `results/hard_ab/step5/<seed>/fix<k>.diff`.

## gen_r8_opus (arm A), fix round 1

- Written 2026-12-05T03:04:17-08:00; diffs in `results/hard_ab/step5/gen_r8_opus/fix1.diff`.
- Files: `spec.md` 4975b2a6e005 -> 67af05e3d13c; `gen_spi_tgt.v` 69317b7c63df -> 1c0e2a099f36
- Defects: 2.

  - **D1** (spec.md; covers review_c_1): Transactions rule 1 (EN = 0): replaced 'WCNT, TXARM and the FIFOs keep their values (APB writes, CMD and reads still work), no flag is set' with text saying WCNT and TXARM keep their values, the FIFOs still change through APB (TXDATA pushes, RXDATA read pops, FIFOCTL flushes), no transaction flag (CSSTART, CSEND, CSABT, CSTO, TXUNF, RXOVF) is set, but a TXDATA write that finds the TX FIFO level at 4 still sets ISTAT.TXOVF. Why: The spec could be read two ways, and the readings differ at PRDATA and IRQ. The RTL sets TXOVF with no EN gate (line 764, tx_ovf = wr_txdata & tx_full) and pushes, pops and flushes the FIFOs while EN = 0. That is normal product behavior, so the spec now states what the RTL does, with one reading. RTL unchanged for this defect.
  - **D2** (gen_spi_tgt.v; covers structural_1): Removed the redundant arm_l register (its declaration, reset assignment and load at CS assertion, original lines 232, 305 and 338), and changed drv (original line 275) to 'wire drv = cnt_edge & ~samp_pos & doe;'. Why: arm_l was a second copy of the per-transaction armed state already held in doe. The two are equal whenever act = 1, which is the only time arm_l is read, so mutants that touch only arm_l's idle value could never be detected. Verified: diffcheck.py on the fixed RTL vs the input golden RTL with the input diff.json gave status pass, 8 of 8 runs. Spec and diff.json need no change for this defect.

## gen_r8_fable (arm A), fix round 1

- Written 2026-12-05T03:06:43-08:00; diffs in `results/hard_ab/step5/gen_r8_fable/fix1.diff`.
- Files: `gen_spi_tgt.v` d9ed67e886a5 -> 1d40c234d51b
- Defects: 1.

  - **D1** (gen_spi_tgt.v; covers c07 (survivors s03, s11)): Deleted the dead lint tie-off at RTL lines 845-846 (`wire unused_addr;` and `assign unused_addr = &{1'b0, PADDR[31:12], PADDR[1:0]};`). The comment at line 844 stays. Why: Both reachability verifiers found that unused_addr has no reader: no register, memory, instance or port uses it, and its value was always 0 anyway. No input can reach it, so mutants of it cannot be killed. The spec is already correct (it says PADDR[1:0] and PADDR[31:12] are ignored), so the fix is to remove the dead logic, not to change the spec. Checks: iverilog -g2012 -Wall compiled the fixed RTL with no warnings. diffcheck.py, fixed RTL against the input golden with the input diff.json: status pass on all 8 runs. spec.md and diff.json needed no change and are byte-identical to the inputs.

## gen_r9_fable (arm B), fix round 1

- Written 2026-12-05T03:15:59-08:00; diffs in `results/hard_ab/step5/gen_r9_fable/fix1.diff`.
- Files: `spec.md` 6dc29f72bcd8 -> f8980b17e18b; `diff.json` a09fd86bf5c1 -> 041e365d6e2a
- Defects: 2.

  - **D1** (spec.md; covers review_a_1, review_b_1, review_c_1): Spec now says a transaction start beats an IDLECFG write on the same edge: Restart gets 'unless a transaction start happens on that edge', the IDLECFG register-map text gets 'except on an edge with a transaction start, where the timeout stops instead', and the timeout Same-edge winners table gets a new row: 'Transaction start and IDLECFG write, with or without expiry | The interval is stopped as in Stop: STAT.TORUN becomes 0, nothing begins again and IFLG.TOUT is not set. The write still updates TOCNT and TOPRE.' Why: With STAT.TORUN = 1, the Restart and Stop rules both applied to an edge that has a transaction start and an IDLECFG write, and they gave opposite results. Nothing in the spec said which one wins. The RTL lets stop win (gen_spi_tmo: 'if (stop)' is checked before 'else if (reload)', and tick is gated by ~stop). The IDLECFG fields are still written. All three findings report this same root cause and verified it in simulation. The spec now states the RTL behavior, so there is one reading. The RTL is unchanged because stop-wins is reasonable product behavior.
  - **D2** (diff.json; covers structural_1): reset.cycles changed from 2 to 4 and reset.random_rate from 0.0004 to 0. Why: The sck_i clock generator starts at 1 in cycle 0 for 4 cycles. With a 2-cycle reset, edge R sees a transition away from the reset record (sck_i = 0), and that level lasts only 2 edges, which spec.md calls illegal (at least 4 edges). Unaligned mid-run resets made 1- to 3-edge levels too. With 4 reset cycles, sck_i is back at 0 by edge R. With no mid-run resets, no short level is left. The random_rate draw still runs, so the rest of the stimulus stream is unchanged. Checked with /Users/Shared/rtl-env-gen/hard_ab_step5/gen_r9_fable/r1/work/fix1/check/cand_detect.v: golden plus a pin-legality monitor for sck_i and cs_n_i that sets PRDATA bit 31 after any level shorter than 4 edges, counting edge R against the reset record, and clears on reset. diffcheck with the old diff.json: fail on all 8 runs (first at run 7 cycle 5, PRDATA 0x80000008 vs 0x8). With the new diff.json: pass on all 8 runs, so no illegal pin level is left on either pin. Golden against golden with the new diff.json: pass. The cost is losing mid-run reset coverage, because the drivers cannot keep the pins legal around an unaligned reset.

## gen_r10_opus (arm A), fix round 1

- Written 2026-12-05T03:30:14-08:00; diffs in `results/hard_ab/step5/gen_r10_opus/fix1.diff`.
- Files: `gen_lin.v` 2d8c1215ca65 -> 1606c7776f0f
- Defects: 1.

  - **D1** (gen_lin.v; covers review_a_1, review_a_2, review_b_1, review_b_2, review_c_1, review_c_2, structural_1, structural_2): Removed the leftover DEBUG PROBE: deleted dbg_ps, its always block, dbg_x and dbg_on (old lines 666-669), made lin_tx_o `assign lin_tx_o = tx_o;` (old line 762) and IRQ `IRQ <= |mis;` (old line 865). Why: All eight findings have one root cause: temporary debug logic that forces 1'bx onto lin_tx_o and then IRQ for one cycle after RX is left with FRAME.PID = 0x50. A real product never drives X on its outputs, and the spec is already right (lin_tx_o = 1 when released with no wake pulse, IRQ = OR(MIS)), so the RTL is fixed and the spec is not. Checks: the fixed RTL compiles cleanly with iverilog -Wall. diffcheck.py, fixed against original with the unchanged diff.json, gave status pass on diff_run_0 and diff_run_1. A testbench at /Users/Shared/rtl-env-gen/hard_ab_step5/gen_r10_opus/r1/work/fix1/check/tb.v used PID 0x50 and one data byte, then exited by CMD.ABORT or by response timeout. The original RTL showed lin_tx_o=x and then IRQ=x, and the fixed RTL showed no non-0/1 values. spec.md and diff.json needed no change and are byte-identical to the inputs.

## gen_r9_fable (arm B), fix round 2

- Written 2026-12-05T03:53:33-08:00; diffs in `results/hard_ab/step5/gen_r9_fable/fix2.diff`.
- Files: `spec.md` f8980b17e18b -> 1bc691fbc26d; `diff.json` 041e365d6e2a -> 46198482e7a1
- Defects: 1.

  - **D1** (diff.json, spec.md; covers recheck_1): diff.json: reset.random_rate goes back from 0 to 0.0004, and reset.cycles stays 4. spec.md, "Legal input timing": one new bullet makes the two kinds of short level that mid-run resets produce legal. (1) PRESETn may fall at any time after the first reset, even partway through a level. (2) A level shorter than 4 edges is legal if CTRL.EN = 0 before the event edges of both transitions that bound it. Both are still events, and each changes only STAT.SEL or STAT.SCKS. This covers a transition at R against the reset record that happens before CTRL.EN is written to 1. Why: The diff.json change to random_rate 0 removed legal mid-run resets, which the fix rules do not allow. The resets it removed also included illegal stimulus. Restoring the rate brings back both: a level cut short by PRESETn falling, and a short level after a transition at R against the reset record. The spec now defines both, and the definition matches what the RTL does. In the RTL, start_ev = cs_fall & en & ~dis_now (line 383) and busy is set only by start_ev, so EN = 0 implies BUSY = 0. Every SCK and CS effect is gated by en or busy (lines 383-391). sel_lvl and sck_lvl are plain pipelines (lines 155-156), and no other logic uses the event pulses. With that, all stimulus is legal and no legal stimulus is removed. I did not change the RTL. Checks I ran: (a) check/replay.py repeats diff_test.run_one with the same rng and draw order. On the new diff.json it found the same 75 mid-run resets the verifiers counted. Of the 46 levels shorter than 4 edges, 34 are cut by a reset, 12 end with EN = 0 before both event edges, and 0 break the new rule. (b) check/tb_short.v has sck_i high for 1 edge and cs_n_i low for 2 edges starting at R after a 2-cycle mid-run reset. On the golden RTL, SCKS goes 1 on R+2 and 0 on R+3, SEL goes 1 on R+2 and 0 on R+4, and BUSY, miso_oe and IRQ stay 0, as the new text says. (c) diffcheck.py golden against golden with the new diff.json: status pass on all 8 runs.

## gen_r11_fable (arm B), fix round 1

- Written 2026-12-05T04:08:13-08:00; diffs in `results/hard_ab/step5/gen_r11_fable/fix1.diff`.
- Files: `spec.md` 4a524d329f3b -> 42889bbfc517
- Defects: 1.

  - **D1** (spec.md; covers review_c_1): Rewrote the summary sentence on spec.md line 129 (Input path). It now says that FLVL stops changing when the line level (lin_rx_i AND lin_tx_o) stops changing. With lin_rx_i held recessive, a frame in BRK/SYN0/SYN1/PID ends by the header timeout, one in RXR ends by the response timeout, and one in TXW/TXR ends when its response ends under "End of a field (tick 10)", with no timeout and with FLVL following lin_tx_o. IDLE and SLEEP still wait without limit. Why: The old sentence predicted that FLVL stays constant while lin_rx_i is constant and that every frame on a recessive line ends by a timeout. Both verifiers confirmed in simulation that the RTL does otherwise. RTL line 1140 feeds lin_rx_i & txo into the filter, so FLVL toggles while a response is transmitted. A published frame has no timeout and ends by TXDONE (or by a bit-error stop). The new text agrees with the detailed rules and the RTL and has one reading. I referred to the end-of-field rule instead of promising TXDONE because, with large FLEN and a short bit time, a read-back bit error might stop the response instead. The RTL behavior is plausible for a real product, so I left the RTL unchanged. diff.json has no illegal stimulus here, so it is unchanged too.

## gen_r13_opus (arm B), fix round 1

- Written 2026-12-05T04:19:05-08:00; diffs in `results/hard_ab/step5/gen_r13_opus/fix1.diff`.
- Files: `diff.json` 91460cb3f1da -> 56d30b780806
- Defects: 1.

  - **D1** (diff.json; covers structural_1): Replaced the freeze_i 'steady' rule (p_change 0.004) and the 2500-cycle steady phase 0 with const-only stimulus. rules.freeze_i is now {kind const, value 0}, and phase 0 is split into const phases 0 for 600, 1 for 300, 0 for 900, 1 for 150, 0 for 400, 1 for 150 (sum 2500). The const 0 for 1500 and const 1 for 700 phases are unchanged, so the schedule period stays 4700 cycles. Why: spec.md says: "`freeze_i` must stay at each level for at least 2 PCLK cycles, so that at least 2 consecutive edges sample each level. Faster input is illegal." The steady rule in drivers.py InputGen.update has no minimum hold time. In run 4 it drove freeze_i to 0 for cycle 6302 only. Phase boundaries could also cut a level to 1 cycle. Now every level lasts a whole const phase of at least 150 cycles, including across phase boundaries and schedule repeats, so even a random reset of 1 or 2 cycles cannot leave a level with fewer than 2 sampling edges. Spec and RTL are unchanged because the spec rule is correct and the RTL is fine. Verified in /Users/Shared/rtl-env-gen/hard_ab_step5/gen_r13_opus/r1/work/fix1/check with the docker command from common.md, running python3 /scripts/diffcheck.py <cand> /w/golden.v /w/cfg against the new diff.json. Golden against golden passed all 8 runs. cand_filter.v, the verifiers' candidate that changes line 70 to `stage2 <= (stage1 == d) ? stage1 : stage2;` and differs only on 1-cycle levels, failed run 4 before and now passes all 8 runs. Freeze coverage is kept: cand_1stage.v (line 70 `stage2 <= d;`, a 1-stage synchronizer) fails all 8 runs, for example at run 7 cycle 2351 PRDATA = 0x1e4 against expected 0x164.

## gen_r12_opus (arm A), fix round 1

- Written 2026-12-05T04:19:56-08:00; diffs in `results/hard_ab/step5/gen_r12_opus/fix1.diff`.
- Files: `gen_wdt.v` 04bb696b18f8 -> 5fb17508f89c
- Defects: 1.

  - **D1** (gen_wdt.v; covers c07 (survivors s05, s06, s07)): Removed the dead lint-sink wire `wire unused_bus = &{1'b0, PADDR[31:12], PADDR[1:0], PWDATA[31:16]};` (original RTL line 473), its comment line above it and the blank line after it. Why: Both reachability verifiers found c07 unreachable: unused_bus appears only at its own declaration and has no loads (yosys opt_clean removes it), so no mutation of it can change a register, memory or output. The spec already says these bus bits are ignored, so the fix is to delete the dead logic, not change the spec. After the edit, iverilog -Wall compiles cleanly and diffcheck.py of the fixed RTL against the original golden passes all 8 runs. spec.md and diff.json are unchanged.

## gen_r15_opus (arm B), fix round 1

- Written 2026-12-05T04:25:44-08:00; diffs in `results/hard_ab/step5/gen_r15_opus/fix1.diff`.
- Files: `spec.md` d44d57e0a1a5 -> b4435cf0a26f
- Defects: 1.

  - **D1** (spec.md; covers structural_1): spec.md, Capture input path, Input timing (line 187): replaced "Each high level and each low level must last at least 2 PCLK cycles, that is, be present at 2 or more consecutive edges; shorter levels are illegal." with "cap_i[n] is asynchronous to PCLK, and the block samples it only at edges. There is no minimum level length: a level present at only one edge is sampled like any other level and passes through the synchronizer and filter by their rules below." Why: diff.json drives cap_i with the drivers.py 'toggle' kind, which has no minimum hold and makes about 215 one-edge levels over the 8 runs, which the old spec called illegal. diff.json cannot be made legal on its own: no existing drivers.py kind gives all 4 cap_i bits independent levels held for at least 2 cycles ('clock' toggles bit 0 only; 'steady', 'values' and 'random' can change on consecutive cycles), drivers.py is outside the files I may change, and setting cap_i to 'const' would remove all capture coverage. The golden RTL is a plain product behavior: gen_timer_sync2 (gen_timer.v lines 54-62) registers every sampled level, so a one-edge level reaches the synchronized input for one cycle and the existing Synchronizer and Filter rules (S+1 timing, run count rules 1-4) already define what follows. So the spec now states what the RTL does, the current stimulus becomes legal, and the RTL and diff.json are left byte-identical to the inputs.

## gen_r14_opus (arm A), fix round 1

- Written 2026-12-05T04:26:12-08:00; diffs in `results/hard_ab/step5/gen_r14_opus/fix1.diff`.
- Files: `gen_timer.v` b822a0cfd151 -> 34b5482b71e3
- Defects: 1.

  - **D1** (gen_timer.v; covers c05 (survivor s02)): Deleted RTL line 609, `wire unused_paddr_bits = |{PADDR[31:12], PADDR[1:0]};`. It is a lint-sink wire with no fanout. The comment on line 608 stays, so the RTL still documents that these bits are not decoded. Why: Both reachability verifiers judged cluster c05 unreachable. Yosys fanout queries show that nothing reads the wire: it feeds no register, memory or port. So mutants of it are equivalent and can never be caught. The spec is already correct ("PADDR[31:12] and PADDR[1:0] are ignored"), so removing the dead logic is the right fix, not a spec change. Check: the edited RTL compiles under iverilog -g2012, and diffcheck.py of the edited RTL against the input golden, using the unchanged diff.json, returned status pass on all 8 runs. spec.md and diff.json are unchanged.

## gen_r14_fable (arm A), fix round 1

- Written 2026-12-05T04:37:45-08:00; diffs in `results/hard_ab/step5/gen_r14_fable/fix1.diff`.
- Files: `gen_timer.v` 801319f8fd55 -> 32629335cd1d
- Defects: 1.

  - **D1** (gen_timer.v; covers c05 (survivors s03, s06)): Deleted the dead lint-silencing net at input gen_timer.v lines 878-880: the comment, `wire unused_addr = &{1'b0, PADDR[31:8], PADDR[1:0]};`, and the blank line after it. Why: Both reachability verifiers judged c05 unreachable. unused_addr has no loads: it is not a port and nothing else reads it. It is also constant 0 because of the 1'b0 operand. So any mutant of it is an equivalent mutant. The spec already says PADDR[31:8] and PADDR[1:0] are ignored, so it needs no change. Removing the net does not change any port. The fixed RTL compiles under iverilog -g2012 -Wall. diffcheck.py against the golden RTL with the unchanged diff.json returned status pass (10/10 runs). spec.md and diff.json are byte-identical to the inputs.

## gen_r15_fable (arm B), fix round 1

- Written 2026-12-05T04:41:02-08:00; diffs in `results/hard_ab/step5/gen_r15_fable/fix1.diff`.
- Files: `spec.md` c9e3e4c7427c -> 59f7da9f8ae0
- Defects: 1.

  - **D1** (spec.md; covers structural_1): spec.md line 199 (Legal input timing): added an exception at resets. Edges before a reset and edges after it are not consecutive. The level cap_i[n] has at the last edge before PRESETn falls, and the level it has at edge 1 after PRESETn rises, may each be held for fewer than 2 edges. Every rule in the section applies to such input unchanged, with a worked example: cap_i[n] = 1 just before edge 1 and 0 just before edge 2 gives SYN[n] = 0 after edge 1, 1 after edge 2 and 0 after edge 3. Why: diff.json's random mid-run resets (random_rate 0.001, 1 or 2 cycles), together with the cap_i phase schedule that keeps running through them, produce cap_i levels that only 1 post-reset edge samples. The old spec called that input illegal, so a candidate could fail the diff check on input no legal test can drive. The RTL handles such input deterministically. The synchronizer (gen_timer.v lines 86-94), the filter (lines 169-183) and PREV (lines 546-557) are all per-edge registers, so the existing spec rules already give one result for it. Allowing the input in the spec keeps the diff check's mid-run reset coverage, which setting random_rate to 0 would lose. It also settles the question both verifiers raised about whether edges on both sides of a reset count as consecutive. RTL and diff.json are unchanged. I checked the example in simulation: docker run ... rtl-env sh -c "iverilog -g2012 -o sim/sim.vvp sim/tb.v gen_timer.v && vvp sim/sim.vvp" printed SYN=0000 after edge 1, 0001 after edge 2 and 0000 after edges 3 and 4.

## gen_r11_fable (arm B), fix round 2

- Written 2026-12-05T04:57:47-08:00; diffs in `results/hard_ab/step5/gen_r11_fable/fix2.diff`.
- Files: `spec.md` 42889bbfc517 -> 757f6414c9f1
- Defects: 1.

  - **D1** (spec.md; covers recheck_1): In "Input path" (spec line 129), the summary for a line held recessive now applies only after two things finish. First, any line change still inside the filter reaches FLVL. Second, any byte field already in reception (RXBUSY = 1) completes or is abandoned under "Byte field reception". Until then, those events act under their own rules and can end or advance the frame first, for example IFLAG.PARERR or a match in STATE PID, or IFLAG.RXDONE on the checksum field in STATE RXR. The timeout clauses now say "a frame still in progress". Why: Both verifiers confirmed this in simulation. The old unconditional sentence predicted HDRTO in PID and NORSP/RSPTO in RXR. The golden RTL instead finishes the field already in reception (lines 567-583 and 690-701, where e_hdrto is masked by ~pid_done and e_rto by ~rx_last) and ends the frame with PARERR or RXDONE. The detailed rules already describe that behavior. The RTL behavior is correct for a real product, so the fix is spec-only and the summary now agrees with the detailed rules. gen_lin.v and diff.json are byte-identical to the inputs.
