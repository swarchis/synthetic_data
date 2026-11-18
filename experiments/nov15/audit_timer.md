# Audit: model-written suites failing on golden, gen_r3_opus (nov15)

Design `designs_nov15/gen_r3_opus/gen_timer.v` (golden), spec `designs_nov15/gen_r3_opus/spec.md`.
Tracebacks from `experiments/nov15/audit_golden.py`. Cycle traces came from copies of the suites with an added
per-edge monitor (scratchpad `timer_audit/f6`, `timer_audit/f6c`). Nothing in the repo was changed except this file.

Runs:
- T = `results/nov15/gen_r3_opus/terra/testgen_openai-gpt-6.1-terra_20261116-0637`
- F = `results/nov15/gen_r3_opus/fable/testgen_claude-code-claude-fable-5-2_20261116-0233`

## Summary table

| Run | Suite | Test | Root cause | Governing spec quote | Classification | Proposed fix |
|---|---|---|---|---|---|---|
| T | #0 | outputs_com_break | Test expects CCnP to be frozen by CCPC=1 like CCnE/OCM. After CTRL2.CCPC=1 it writes CCER=0. Golden keeps the active enables (pins still enabled, OCREF still force-active) but uses the new CCnP=0, so pwm=0xF and not 0x5. | "**OCM and CC*n*E** (as output enable) are preloaded while CCPC = 1"; "Active copies ... the active output mode takes the OCM field of CCMRn and the active output enable takes CC*n*E"; Pin value: "`pwm_o[n]` = (level of pin n) XOR CC*n*P if pin n is enabled"; "`pwm_o` is combinational from register bits only (OCREF, Q, DT, CCMR, CCER, the active output enables, ...)" | MODEL ERROR (different root cause from #2) | none |
| T | #2 | output_control_break_and_deadtime | (already classified) BKM=1 and MOE=1 in one BDTR write while BIF=1; test expects MOE=0 | "A cycle has a MOE lock when BKM = 1 and BIF = 1 in it (BKM and BIF as they are in that cycle, that is, before the edge that ends it)." | MODEL ERROR | none |
| T | #4 | outputs_commutation_and_break | **Same root cause as #2.** BDTR was 0xF6000 (BKM=0), BIF=1. The test writes 0xFE000 (BKM=1, MOE=1) and expects MOE=0. BKM before the edge is 0, so there is no lock and MOE=1. | same as #2; MOE rule 2: "if BDTR is written: MOE takes PWDATA[13] if the cycle has no MOE lock" | MODEL ERROR | none |
| T | #5 | software_events_capture_and_interrupt | Bit-arithmetic slip. The test clears CC2OF with `SR <- 1<<11`, then correctly expects OCNT2 = 0, but next expects SR & 0x1A16 == 0x1A16, which needs bit 11 (CC2OF) set and does not include bit 10 (CC1OF). Golden SR = 0x1616 (CC0OF, CC1OF, CC3OF set; CC2OF clear). The test contradicts itself. | SR: "bit n + 9 CC*n*OF (channel n overcapture flag: bits 9 to 12)"; CC*n*OF "Cleared by ... SR write with PWDATA[n + 9] = 1" | MODEL ERROR | none |
| F | #6 | test_reg_rw | The test's write mask for CCMRn is 0x3FFE, so it assumes the CCS bit (bit 0) cannot be written. Random CCMR3 value 0xd0055979 has bit 0 = 1 (the CCMR0-2 values had bit 0 = 0). Golden reads back 0x1979, the test expects 0x1978. | CCMRn: "14 | RW"; "0 | CCS | Channel mode"; "All CCMRn fields are stored and read back in both channel modes."; Writes: "the register selected by PADDR[11:2] takes the low bits of PWDATA (as wide as the register)" | MODEL ERROR | none |
| F | #6 | test_ctrl_fields | The test's own counter stopped itself. CTRL=0x11 (CEN=1, DIR=1 down, CNT=2), then CTRL=0x6B (OPM=1). CNT counts 2→1→0 and then underflows: a counted wrap with REP=0, so a last wrap, and with OPM=1 it clears CEN (UDIS=1 does not stop this). The next CTRL=0x60 write therefore sees CEN=0, is **not** locked, and writes CMS=11. Golden 0x70; the test expected 0x10 ("locked write clearing CEN"). Golden's lock logic (`lk = cfglk & cen`, CEN before the edge) matches the spec. | "While OPM = 1, a last wrap clears CEN, whatever UDIS is."; "A counted wrap is a **last wrap** when REP = 0 before its edge."; Lock: "A CTRL write is **locked** when CFGLK = 1 and CEN = 1 before its edge" | MODEL ERROR | none |
| F | #6 | test_slave_reset | Testbench bug, not about the spec. `setup()` calls `cocotb.start_soon(Clock(dut.PCLK,...).start())` every time it runs, and this test calls it 3 times. The clock drivers pile up (the trace shows PCLK edges at 640.001, 640.005, 645.003 ns ...), so the test's falling-edge tick counting no longer matches the DUT's edges. With the clock started only once (otherwise the same code) the test **passes** on golden. | n/a (harness) | MODEL ERROR (testbench) | none |
| F | #6 | test_capture_source | Stale flag. For n=0, ICSEL=0, the p=0 pulse captures and sets CC0IF. The test never clears SR, then expects SR=0 (and CCR0=0) on the p=1 pulse. Golden keeps CC0IF=1. This happens in the first loop iteration (one clock), and the test still fails with the clock fix. | Status flags: "Each flag stays 1 until it is cleared."; Capture: "CCRn takes the value CNT has before the edge" (CCRn holds it until the next capture) | MODEL ERROR | none |
| F | #6 | test_overcapture | Bit-arithmetic slip. After captures on channels 2 (x3), 3 (x2) and 1 (x4) it expects SR=0x1A1C. The correct value is CC1IF..CC3IF (0x1C) + CC1OF/CC2OF/CC3OF (bits 10/11/12 = 0x1C00) = 0x1C1C, which is what golden gives. CC0OF (bit 9) had already been cleared by the RCLR read. Its own OCNT expectation 0x1230 agrees with golden. The next expectation (0x121C) has the same slip. | SR: "bit n + 9 CC*n*OF (channel n overcapture flag: bits 9 to 12)" | MODEL ERROR | none |

Result: 8 failing tests (plus #2, classified earlier). All are MODEL ERROR. No SPEC GAP and no GOLDEN BUG.

## Shared root causes

1. **MOE lock evaluated with BKM after the write** (T#2, T#4). The spec makes it explicit that BKM and BIF are taken "as they are in that cycle, that is, before the edge that ends it". This is unambiguous. #0 is *not* this cause: its break-latch section passes, and it fails later on CCnP.
2. **CCnP treated as preloaded by CCPC** (T#0). The spec lists exactly what is preloaded (OCM and CCnE) and names CCER, not an active copy, as a direct input of `pwm_o`.
3. **SR overcapture bit-position slips** (T#5, F#6 test_overcapture). Both confuse CC1OF (bit 10) and CC2OF (bit 11), or CC0OF (bit 9). In both suites the OCNT expectations are right and only the SR constant is wrong, which shows the error is in the test's arithmetic, not in how it read the spec.
4. **Test-sequencing errors in Fable #6** that have nothing to do with the new rules: a stale CC0IF (test_capture_source), the test's own one-pulse stop (test_ctrl_fields), a CCS write mask (test_reg_rw), and duplicate Clock drivers (test_slave_reset).

## Evidence notes

- T#0, line 488: CCER before CCPC=1 was 0x3131. CTRL2=1 is written while CCPC=0 before the edge, so the active copies load OE=1111 and OCM=101. After that CCER=0 and OCM=100 are written but held back. Pins stay enabled with OCREF=1, and CCnP (CCER, not preloaded) is now 0, so pwm=1111. The test's 0x5 needs the old CC1P/CC3P=1 to still apply.
- T#4, line 476-477: the previous BDTR write was 0xF4000|0x2000 = 0xF6000 (bit 15 = 0), so BKM before the edge is 0.
- F#6 test_ctrl_fields monitor (c=55..58): `cnt=2 cen=1 dir=1` → write 0x6B (opm=1) → `cnt=0` → `cnt=0xFFFFFFFF cen=0`. Then the 0x60 write gives `cms=11`.
- F#6 test_slave_reset: re-run with `Clock` started once per test → PASS on golden.
- F#6 test_capture_source: still fails with the single-clock fix, at the same assertion (stale CC0IF).

## Bias check

Every MODEL ERROR verdict above rests on a spec sentence that fixes golden's behavior with no second reading (the explicit "before the edge" for BKM, the explicit preload list, the explicit SR bit numbering, "Each flag stays 1 until it is cleared", "whatever UDIS is", "All CCMRn fields are stored and read back"), or on a harness defect that goes away without any spec change. I found no ambiguity a careful reader could have taken the test's way, so I propose no spec edits.
