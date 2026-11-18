# Audit: gen_r2_fable (gen_spiflash), opus testgen run 20261116-0035

Run dir: `results/nov15/gen_r2_fable/opus/testgen_claude-code-claude-opus-5-5_20261116-0035`
Spec: `designs_nov15/gen_r2_fable/spec.md`. Golden: `designs_nov15/gen_r2_fable/gen_spiflash.v` (top `gen_spiflash`).

Method: I ran every suite on golden with `experiments/nov15/audit_golden.py` to get the tracebacks. Then I added
instrumentation or made a minimal fix to each failing test and re-ran it in Docker (scratch copies only), to confirm
the root cause and to check that no second divergence was hidden behind it. Every failure below is explained, and
with the minimal fix applied each test passes on golden.

**Result: all 23 failing tests are MODEL ERRORS. There are no spec gaps and no golden bugs.**

## Summary table

| Suite | Test | Root cause (what the test expected vs. what golden did) | Governing spec text | Classification | Spec fix |
|---|---|---|---|---|---|
| #0 | test_reset_values | Reads RXDATA with a read transfer while the RX FIFO is empty (the RESETV loop is sorted, so 0x20 comes before 0x44). Then it expects ERRSTAT = 0; golden has 0x4 (RXUNF). | "A read transfer at RXDATA while the RX FIFO is empty sets ERRSTAT.RXUNF." (FIFOs); ERRSTAT table bit 2 | Model error | - |
| #0 | test_register_rw | Same: RXDATA is read (a read transfer) just before ERRSTAT in the "RO reg" loop, so ERRSTAT = 0x4. | same | Model error | - |
| #0 | test_stall_giveup | Off-by-one in the checked window. The test asserts `sck_o == 0` from record `b-1`, but at that same record it expects (and gets) PHASE = 5: the second half of the last data bit slot, where SCK is still high. Golden keeps sck = 1 until the slot end (b), then sck = MODE3A = 0. With the window started at `b` the test passes. | "Slot midpoint ...: `sck_o` becomes 1" ... "Slot end (the tick edge after the midpoint)"; `sck_o` rule 4: "This is not a tick edge and PHASE is 2, 3, 4 or 5: it holds." | Model error | - |
| #0 | test_abort_idle_and_poll | POLLIVL = 3000 and CMD.POLL = 1. The test waits only 3000 cycles in total for the first status-read frame of polling to end. Golden loads the interval counter with 3000 when STAGE becomes 4, so the first poll frame comes about 3000 cycles after the command frame. With a 6000-cycle budget the whole test passes. | Frame end: "STAGE = 3, FAIL = 0 and CMD.POLL = 1: STAGE becomes 4, the poll interval counter loads POLLIVL.INTERVAL ..."; "While STAGE is 4 or 5 a status-read frame is requested whenever the poll interval counter is 0." (Only the ready wait starts at 0: "it becomes 0 on the edge where STAGE becomes 5".) | Model error | - |
| #0 | test_divlock | Third sub-case ("nl"). The two earlier receive frames (LEN = 4 each, no RXDATA reads, no flush) leave the RX FIFO full (level 8). The third receive frame therefore stalls on its first data byte. STALLMAX = 0, so the stall is never given up, and the expected 10th midpoint never comes. Adding an RXFLUSH makes it pass (an RXLVL = 8 check inserted before the flush also passed). | Start test: "receive byte: the RX FIFO is not full"; "The FIFOs do not depend on EN. The end of an operation, an abort and EN = 0 do not flush them."; STALLMAX "0 = no stall limit" | Model error | - |
| #1 | test_abort_soft | Case C/D: POLLIVL = 1000, but the test waits only 500 cycles for two `cs_n_o` rises (the command frame plus the first poll frame). Same root cause as #0 test_abort_idle_and_poll: polling starts with a full interval. With a 2000-cycle wait it passes. | same as #0 test_abort_idle_and_poll | Model error | - |
| #1 | test_stall_giveup | ERRSTAT.STALLTO was set by the give-up in part 1 and never cleared (only RIS is written). The infinite-stall/abort part then asserts ERRSTAT == 0 and gets 0x20. Adding `wr(ERRSTAT,0x3F)` makes it pass. | Conventions: "Sticky flags (the ERRSTAT flags, ...) are set by an event and cleared only by software ... or by reset." | Model error | - |
| #2 | test_timeout_exact | Final sub-case: the test expects RIS[4:0] == 0x08 after the abort. Golden has 0x09: DONE is still set from the preceding loop iteration (its `rdy=0x00` case completed with DONE, and the test checked that). RIS was not cleared before the last operation. Adding `wr(RIS,0x1F)` makes it pass. | "Event bits ... become 1 if its event occurs ...; otherwise 0 if this edge is a write transfer to RIS with the same PWDATA bit = 1; otherwise it holds." | Model error | - |
| #3 | test_reset_values | RXDATA read transfer while empty, then ERRSTAT = 0x4. | RXUNF sentence (above) | Model error | - |
| #3 | test_async_reset | After reset release, it reads `[..., RXDATA, STATUS, ..., ERRSTAT, ...]` with read transfers, so RXUNF is set and ERRSTAT = 0x4. It is not a reset problem: the values during reset were all correct. | RXUNF sentence | Model error | - |
| #4 | test_register_access, test_tx_frame_wren, test_ready_wait, test_chain | Testbench bug. `peek(..., sync=False)` sets PADDR and then awaits `ReadOnly()`. A second back-to-back `peek(sync=False)` then writes PADDR during the ReadOnly phase, and cocotb raises RuntimeError. With a 1 ns `Timer` before the write in the sync=False path, all four tests pass on golden, so there is no hidden design or spec divergence. | n/a (cocotb usage) | Model error | - |
| #5 | test_reset_values, test_reg_rw | RXDATA read transfer while empty, then ERRSTAT = 0x4. | RXUNF sentence | Model error | - |
| #5 | test_abort | (1) Part (a) aborts a 4-byte TX frame after 2 bytes, leaving one byte in the TX holding register and one in the TX FIFO. Part (b) then expects STATUS = 0x5000 (TX empty, no TXHOLD); golden has 0x14800 (TXLVL = 1, TXHOLD = 1). (2) Hidden behind (1): part (f) expects RIS[4:0] == 0 after an idle abort, but RIS still holds 0x18 (ABT\|STALL) from part (e), never cleared. With a TX flush before (b) and a RIS clear before (f), the test passes. | "An abort does not flush the FIFOs, does not empty the TX holding register ..."; TX holding register: "the end of an operation, an abort and EN = 0 do not empty it."; RIS event bits hold until W1C (above); Abort rule 2: the pending flag is set only "while BUSY = 1" | Model error | - |
| #5 | test_async_reset | After reset release, it loops over RESET_VALS with read transfers (RXDATA before ERRSTAT), so ERRSTAT = 0x4. | RXUNF sentence | Model error | - |
| #6 | test_reset_values | RESETV loop reads RXDATA (a read transfer) before ERRSTAT, so ERRSTAT = 0x4. | RXUNF sentence | Model error | - |
| #6 | test_regs_rw | Reads RXDATA in the `ro` list (before and after writes), then asserts ERRSTAT == 0 and gets 0x4. | RXUNF sentence | Model error | - |
| #7 | test_chain | Testbench sampling bug, in part 2, iteration `xc=0, off=0`. The CMD write is at edge E, the frame-end/completion edge, and is correctly rejected. But `trace_until_idle` only starts sampling at edge E+1, so its first and only record is already idle and reports E+1, while the test asserts `tr[-1][0] == E`. The frame did end at E: the `xc=1, off=1` iteration, which samples from E, passed with E. | Frame end / "STAGE becomes 0 and RIS.DONE is set" on the frame-end edge; Starting: "Every CMD write transfer that is not accepted is rejected" | Model error | - |

## Grouped root causes

1. **RXDATA read in a reset or register sweep sets RXUNF** (#0 test_reset_values and test_register_rw, #3 test_reset_values and test_async_reset, #5 test_reset_values, test_reg_rw and test_async_reset, #6 test_reset_values and test_regs_rw). In every case the suite's read helper does a full APB read transfer (PSEL = PENABLE = 1 on an edge) at 0x20, and this happens before the ERRSTAT check. The spec is explicit in three places: the APB section ("a read transfer at RXDATA pops the RX FIFO"), the FIFOs section ("A read transfer at RXDATA while the RX FIFO is empty sets ERRSTAT.RXUNF") and the ERRSTAT table. Model error.
2. **Status polling starts with a full interval** (#0 test_abort_idle_and_poll, #1 test_abort_soft). The spec separates the two cases: the ready wait starts with the counter at 0, and polling loads POLLIVL.INTERVAL. Model error.
3. **Sticky flags or leftover FIFO state not cleared between sub-cases** (#1 test_stall_giveup [ERRSTAT.STALLTO], #2 test_timeout_exact [RIS.DONE], #5 test_abort [TX FIFO and holding register, RIS.ABT/STALL], #0 test_divlock [RX FIFO full, so the receive byte stalls forever]). Model error.
4. **Testbench timing or cocotb mechanics** (#0 test_stall_giveup off-by-one SCK window, #4 ReadOnly-phase writes ×4, #7 trace window that starts one edge late). Model error.

## Bias check

For each model-error call, the quoted sentences fix golden's behavior without any reading ambiguity:
- RXUNF is stated outright.
- The polling interval load at STAGE 4 is stated in two places, and it differs from STAGE 5 on purpose.
- Sticky flags and FIFO / holding-register persistence across abort and operation end are stated in Conventions, FIFOs, TX holding register and Abort.
- For the SCK window, the test's own PHASE expectation at the same sample contradicts its SCK expectation.
- The #4 and #7 failures are harness mechanics and do not touch spec semantics. I confirmed this by fixing the harness and seeing those tests pass on golden.

None of the tested behaviors falls under the new XCTRL rules (CHAIN, SOFTABT, DIVLOCK, PMAX) in a way that the spec leaves open. The CHAIN, DIVLOCK and SOFTABT checks in these tests pass once the unrelated harness or state errors are fixed.
