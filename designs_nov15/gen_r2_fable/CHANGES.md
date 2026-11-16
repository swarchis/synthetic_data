# gen_r2_fable, Nov 15 harder version: changes

Base: `designs/gen_r2_fable/` (Nov 14 version, 1597 lines). New RTL: 1705 lines. Same chip, same top module
`gen_spiflash`, same port list. All new behaviour sits behind two new registers, **XCTRL (0x54)** and
**XSTAT (0x58)**, which were unmapped offsets before. Every XCTRL field resets to 0, which gives the old
behaviour.

Categories: 1 = same-cycle events with a defined winner, 2 = wrap / saturate edges, 3 = settings that only
matter together, 4 = configuration changes mid-operation, 5 = flags with unusual clear rules.

## New or changed rules

| # | Rule | Spec section | RTL location (gen_spiflash.v) | Cat. | Changes old behaviour? |
|---|---|---|---|---|---|
| 1 | **Command chaining** (XCTRL.CHAIN): a CMD write on the edge where the current operation *completes* (sets RIS.DONE) is accepted; the completion still sets DONE and STAGE takes the new op's first stage. Any other way of ending (timeout, WELERR, FAIL, abort, EN = 0) is not a completion, so the write there is rejected. | Operations / Starting | `cmd_free` L1271; `spiflash_seq` stage priority L461 (accept now ahead of the frame-end branches) | 1 | No (CHAIN = 0: identical; reordering the stage `if` chain is equivalent while BUSY = 0) |
| 2 | **Soft abort** (XCTRL.SOFTABT): a pending abort is carried out immediately only on a tick with `cs_n_o` = 1; inside a frame it waits for the frame end, which then ends normally on the pins but ends the operation (RIS.ABT, no DONE/TMO/WELERR/stage advance). Pending-flag clear rule changed accordingly. SOFTABT changes mid-pending take effect at the next tick. | Abort | `abort_w`, `soft_end`, `fdone` L413-417; pending flag L498; `ev_abt` | 1, 4 | No |
| 3 | **Frame-locked divider** (XCTRL.DIVLOCK): while `cs_n_o` = 0 the divider reloads from the frame divider (DIV as it was before the frame-start edge); DIV writes during a frame take effect after it. | Ticks | `fdiv` L1338, tick `div` mux L1351 | 4, 3 | No |
| 4 | **Clear-on-read ERRSTAT** (XCTRL.ERRCOR): a read transfer at ERRSTAT clears all six flags; same-edge events win. | Errors; APB writes and reads | `err_clr` L1582 | 5, 1 | No |
| 5 | **RX overwrite-oldest** (XCTRL.RXOVW): a receive byte completing into a full RX FIFO is stored and the oldest entry is discarded by an overwrite pop (at most one pop per edge, so a same-edge RXDATA read and the overwrite pop are the same pop). RXOVF still set. | FIFOs; Errors | `spiflash_fifo` `do_push`/`do_pop` L133-134, `.ovw` L1390/L1416 | 1, 2 | No |
| 6 | **Address wrap boundary** (XCTRL.AWRAP): auto-increment advances only the counted part (8/12/16/32 bits); higher bits never change by an increment; ADDR write on the same edge still wins. | Operations / Address auto-increment | `amask`, `addr_inc` L1305-1326 | 2, 3 | No (AWRAP = 00 is the old 32-bit increment) |
| 7 | **Sticky address-wrap flag** XSTAT.AWRAPF: set when an increment edge finds the counted part all ones, even if a same-edge ADDR write wins; W1C; set beats clear. | Operations / Address-wrap flag; Conventions | `ev_awrap` L1318, `awrapf` L1645 | 5, 1, 2 | New flag only |
| 8 | **Status byte limit** (XCTRL.PMAX): evaluation rule 2 (timeout) also fires when PMAX != 0 and POLLSTAT.COUNT >= PMAX (COUNT before the edge, saturating at 15); ready is still tested first. Applies to the ready wait and to polling. | Status reads / Evaluation | `poll_expired` L437 | 3, 2 | No |
| 9 | **Lost-byte counter** XSTAT.DROPCNT: +1 per TXOVF event and +1 per RXOVF event on an edge (so +2 when both happen on one edge), saturating at 255; a write with PWDATA[8] = 1 restarts from 0 and same-edge events still count. | Errors / Lost-byte counter | `ndrop`, `drop_b`, `dropcnt` L1630-1646 | 2, 1 | New counter only |
| 10 | General rule stated once for all sticky flags (ERRSTAT, RIS event bits, AWRAPF): a set and a software clear on one edge leave the flag 1. | Conventions | (existing ERRSTAT/RIS logic, new AWRAPF) | 5, 1 | No (was already the ERRSTAT/RIS behaviour) |

## Deliberately changed old behaviour

- Offsets **0x54 and 0x58 are now registers** (XCTRL, XSTAT). In the original they were unmapped: writes did nothing
  and reads returned 0. A write to 0x54 now changes behaviour; XSTAT.DROPCNT counts lost bytes from reset, so 0x58
  can read non-zero even when no new feature is enabled. Unmapped space is now 0x5C to 0xFC.
- Nothing else. The original `diff.json` wrote random data to 0x54 (as an unmapped-address probe), so
  `compat.json` replaces that address with 0x5C (still unmapped in both versions), sets `p_random_addr` and
  `p_near_addr` to 0 (they can reach 0x54), and compares PRDATA except while PADDR[7:2] selects XSTAT
  (`"compare": {"PRDATA": "((PADDR >> 2) & 63) != 22"}`: idle-cycle PADDR is random and DROPCNT counts
  in the new design). All other outputs (and PRDATA at every other offset, including 0x54) are compared every cycle.

## diff.json

Original stimulus plus: address 88 (XSTAT); data_by_addr for 84 (XCTRL combinations), 88 (W1C / restart values),
16 (ADDR values at 8/12/16/32-bit boundaries); more CLKDIV values with DIV 0/1 and RXDLY 1-3 (RX overflow
through sample-delay overlap), more LEN values >= 9, AINC-heavy CTRL values, more WMARK values with RXWM 7/15;
init write XCTRL = 0x21 (CHAIN + AWRAP 01) after each reset; three extra phases (wrap-heavy: ADDR/CMD/TXDATA/XSTAT;
TX flood: TXDATA weight 70, no XSTAT restart, to reach DROPCNT saturation and TXOVF+RXOVF on one edge;
CMD-heavy: chained-acceptance chances). Hand mutants of the new logic checked against it (see below).

## Checks

All run on 2026-11-15 in the `rtl-env` image with `--network none`. Scratch dirs under `/private/tmp/claude-501/`.

a. **Gate**: files copied to `/private/tmp/claude-501/sbx_final/` (gen_r2_fable.v, spec.md, diff.json, meta.json);
   `experiments/gen_designs/check_design.sh /private/tmp/claude-501/sbx_final gen_r2_fable gen_spiflash
   "sck_o:out:1,cs_n_o:out:1,mosi_o:out:1,miso_i:in:1"` (pins from runner.py round 2, matches the header).
   Result: **PASS** (188 caught bugs, 110 bug tasks, 276 s); 1705 lines, 8 modules; Icarus -g2005/-g2012 clean;
   Verilator: 0 errors, 1 warning (UNUSEDSIGNAL PADDR[31:8,1:0], by design: only PADDR[7:2] is decoded); Yosys: no
   latches, 3115 cells; self-check 8 x 20000 cycles in 33 s. (spec.md was edited by one clarifying phrase after the
   gate copy; the gate does not read spec.md content.)
   Baseline (original design, same command): PASS, 184 caught, 110 bug tasks; one Verilator warning
   (UNUSEDSIGNAL PADDR[31:8,1:0], same as the original).

b. **Regression** (new golden as candidate, original `designs/gen_r2_fable/gen_spiflash.v` as golden, compat.json as
   diff.json): `docker run --rm --network none -v <repo>:/repo:ro -v <scratch>/compat:/cfg rtl-env python3
   /repo/scripts/diffcheck.py /repo/designs_nov15/gen_r2_fable/gen_spiflash.v /repo/designs/gen_r2_fable/gen_spiflash.v /cfg`
   Result: **pass**, 8/8 runs x 20000 cycles. (A first attempt with the unchanged original stimulus failed on the
   random writes to 0x54 described above; that is the deliberate change.)

c. **Directed tests** (`tests/test_new_rules.py`, `tests/Makefile`, cocotb 2.1 + Icarus 12): 8 tests, one or more
   per rule, each docstring names its spec section. Result on the new golden: **8/8 PASS**. Sanity: on the original
   RTL all 8 FAIL.
   Run: copy `tests/` to a scratch dir, then in the container `make VERILOG_SOURCES=/repo/designs_nov15/gen_r2_fable/gen_spiflash.v`.

d. **Self-review** of spec.md against the RTL, rule by rule (registers, reset values, read masks, priorities, all
   new rules, and every old section that a new rule touches: Starting, Frame end, Failed-frame flag, Evaluation,
   Write-enable check, Abort, Disabling, Errors, Interrupts, Ticks, FIFOs). Fixed during review: a misplaced
   sentence in Conventions; CMDREJ now refers to the general rejection rule; RIS.TMO names both causes; RXOVF names
   overwrite mode; Width note lists XCTRL/XSTAT reserved bits.

   Hand mutants of the new logic (16) run against diff.json with `scripts/diffcheck.py`: 12 caught.
   Survivors: `fdiv` updated only on tick edges while `cs_n_o` = 1 (equivalent: the frame-start edge is a tick
   edge); AWRAPF not set when a same-edge ADDR write wins; AWRAPF W1C beating a same-edge set (both need an APB
   write on the exact increment edge); CHAIN disabled (chained acceptance happened only ~2 times in 8 runs).
   These are corner cases that random traffic rarely hits; the directed tests cover all of them.

## Open points / things I was unsure about

- Chained acceptance is rare in random traffic (operations often end by timeout, abort, stalls without limit or
  EN = 0), so bug-build mutants in that path may be dropped as "not caught". Not a correctness issue.
- Soft abort with an unlimited stall (CSTIME.STALLMAX = 0) never ends the frame: the abort stays pending until the
  stall resumes, SOFTABT is cleared (the next tick then aborts immediately) or EN = 0. This follows from the rules
  and is not stated as a special case.
- The frame divider is not readable; its reset value (0x01) can never be observed because it is reloaded on every
  edge with `cs_n_o` = 1 and is used only while `cs_n_o` = 0. The spec gives it anyway.
- XSTAT.DROPCNT counts from reset regardless of XCTRL, which is why compat.json must exclude PRDATA at 0x58.
