# gen_r3_opus, Nov 15 harder version: changes

Base: `designs/gen_r3_opus` (Nov 14, 1350 lines). Same top module `gen_timer`, same port list.
All new behaviour sits behind three new registers at offsets that used to be unmapped:
XCR (0x50, extended control, reset 0), OCNT (0x54, read-only) and REP (0x58). With XCR = 0 and no
access to 0x50..0x58, the design is cycle-for-cycle the original (check b).

Categories: 1 = two events in one cycle with a defined winner, 2 = wrap / saturate edges,
3 = settings that only matter in combination, 4 = mode / config change mid-operation,
5 = unusual flag clear rules.

## New or tightened rules

| # | Rule | Spec section | RTL (gen_timer.v) | Cat. | Changes old behaviour? |
|---|---|---|---|---|---|
| 1 | **RETRIG**: in trigger mode (SMS = 110) with XCR.RETRIG = 1 every trigger event is also a reinitialization (CNT / prescaler / REP restart, update event, UIF unless URS), on top of setting CEN. With OPM this makes a retriggerable one-pulse. | Trigger input and slave modes; Update event and reinitialization; One-pulse mode | `gtm_slave` L202 (`trg_reset`) | 3 (OPM + slave trigger + URS + CCUS) | No (RETRIG resets to 0) |
| 2 | **Counted wraps** (XCR.OVFX / UNFX): an overflow (underflow) is not a counted wrap while OVFX (UNFX) = 1; only counted wraps move REP and can be last wraps (update event, one-pulse stop). CNT and center-aligned DIR still turn around. | Repetition counter; Counter; One-pulse mode | `gtm_timebase` L390 (`wrap`), L535 | 3 (center-aligned + RCR + OPM + encoder) | No |
| 3 | **SAT**: edge-aligned counting (including the encoder modes) clamps: up step with CNT >= AR gives AR, down step at 0 stays 0; both still overflow / underflow. Clamp uses AR before the edge even on the update event that reloads it (ARPE). No effect in center-aligned counting. | Counter | `gtm_timebase` L429, L431 | 2 | No |
| 4 | **PSCIM**: a PSC write while CEN = 0 (before the edge) also loads the active prescaler value and clears the prescaler counter; it wins over an update event on the same edge (which would copy the old PSC). While running, PSC stays buffered. | Prescaler and counter ticks; Update event; Preload registers | `gtm_timebase` L394, L518-525 | 4 + 1 | No |
| 5 | **REP register**: the repetition counter is readable and writable; a write wins over a reinitialization and over the reload / decrement of a wrap on the same edge, while the last-wrap decision uses REP before the edge. | Repetition counter; Update event and reinitialization | `gtm_timebase` L530-535; top read-back L1435 | 1 + 2 | No (offset 0x58 was unmapped, see below) |
| 6 | **OCNT**: per-channel 4-bit overcapture count, saturating at 15, cleared whenever CCnOF is cleared; an overcapture on the clearing edge leaves 1. | Input capture (overcapture count); Status flags | `gtm_channel` L918-925; top L1434 | 2 + 1 + 5 | No (offset 0x54 was unmapped) |
| 7 | **RCLR**: with XCR.RCLR = 1 a read transfer of SR clears every SR flag (and so the OCNT counts); PRDATA shows the flags before the clear; the general "set wins over clear" rule applies. | APB writes and reads (read side effects); Status flags | top L1121-1132 | 5 + 1 | No |
| 8 | **CFGLK**: while XCR.CFGLK = 1 and CEN = 1 before the edge, a CTRL write changes neither CMS nor DIR (other fields, including CEN, are written). Lock uses CEN before the edge, so the write that stops the counter is itself still locked. Hardware DIR changes are not blocked. | Direction (configuration lock); CTRL table | `gtm_timebase` L397, L460, L544 | 4 | No |

Deliberately changed old behaviour: offsets 0x050, 0x054 and 0x058 were unmapped (read 0, writes
ignored); they are now XCR, OCNT and REP. Nothing else changes. compat.json therefore (a) drops
address 0x50 from the APB address list (the original diff.json had it as an unmapped probe),
(b) sets `p_random_addr` and `p_near_addr` to 0 so no transfer can reach 0x50..0x5B, and (c) does not
compare PRDATA in cycles where PADDR[11:2] selects 0x50/0x54/0x58 (the driver puts such junk
addresses on an idle bus, and PRDATA follows PADDR in every cycle).

## Other files

- `spec.md`: original spec with the new registers and rules folded into the existing sections
  (general rules, no case lists). Unmapped range is now 0x05C-0xFFC.
- `diff.json`: addresses 0x50 (XCR), 0x54 (OCNT), 0x58 (REP), 0x5C (unmapped probe) added with
  data lists; a fifth APB phase weighted toward CTRL / PSC / ARR / RCR / SMCR / XCR / REP / EGR / CNT
  writes; more reset-mode / PSCIM values.
- `compat.json`: the original diff.json with the three changes above.
- `tests/`: `test_xcr.py` (18 cocotb tests, each docstring names its spec section) and a Makefile
  (`VERILOG_SOURCES` points at `../gen_timer.v`; `scripts/sim.py` overrides it).
- `meta.json`: description extended, created = 2026-11-15, build settings unchanged.

## Checks

All run on 2026-11-15 inside the `rtl-env` image with `--network none`, repo mounted read-only,
scratch at `/private/tmp/claude-501/-Users-mac/0152259f-9d6a-46bc-aa26-e624822b59a9/scratchpad`
(`$S` below).

a. Gate. Sandbox `$S/sbx` = {gen_r3_opus.v (copy of gen_timer.v), spec.md, diff.json, meta.json}.
   `experiments/gen_designs/check_design.sh $S/sbx gen_r3_opus gen_timer "cap_i:in:4,pwm_o:out:4"`
   (pins from runner.py round 3; they match the header).
   **RESULT: PASS** (exit 0, 150 s): 1440 lines, 7 modules, ports ok; Icarus -g2005/-g2012 clean
   (no warnings); Verilator lint: no errors, no warnings; Yosys: no latches, 4841 cells; self-check
   6 runs x 8000 cycles ok; bug build 200 simulated, 186 caught, 3 survived (sync1 reset L79 x2,
   clrl reset L251; both unobservable reset values), 2 hangs, 9 no-compile; pool 80 single + 30
   multi = 110 bug tasks.

b. Regression vs the original golden under compat.json:
   `docker run --rm --network none -v <repo>:/repo:ro -v $S:/s rtl-env bash -c "cd /repo && python3 scripts/diffcheck.py designs_nov15/gen_r3_opus/gen_timer.v designs/gen_r3_opus/gen_timer.v /s/compat"`
   (`/s/compat/diff.json` = compat.json): **pass**, 6/6 runs x 8000 cycles. Also run with
   `runs` = 24 (`/s/compat24`): **pass**, 24/24.

c. Directed tests: `python3 scripts/sim.py designs_nov15/gen_r3_opus/gen_timer.v designs_nov15/gen_r3_opus/tests`
   in the container: **pass**, 18/18. Sanity: against the original RTL 16/18 fail (the two that pass
   check behaviour that is the same in both: SAT ignored in center mode, PSC buffered with PSCIM = 0).
   Each of 6 hand mutants of the new same-cycle rules (PSC load vs update priority, REP write vs
   reinit priority, OCNT clear-and-set, lock using the written CEN, SAT clamp to the new AR, last
   wrap judged on the written REP) fails exactly the test aimed at it.

d. Self-review: spec.md reread against the RTL rule by rule (register map, XCR fields, read side
   effects, prescaler, counter tables, direction / lock, counted wraps and REP, reinitialization
   list, update event, one-pulse priority, overcapture count, flag clears, reset list). Fixes made
   during the review: none needed in the RTL; spec wording for the lock made explicit that the CEN
   stored by the locked write itself does not matter and that hardware DIR changes still happen.

## Notes / things I was unsure about

- The random stimulus rarely lines up a PSC write (with PSCIM = 1, CEN = 0) with a pin-driven
  reinitialization in the same cycle, so a mutant that swaps the PSCIM-vs-update priority survives
  diff.json (it is caught by the directed test `test_psc_immediate_wins_over_update`). Hidden bugs
  that need that exact alignment are therefore unlikely to be in the kept bug pool.
- OVFX / UNFX apply in every counting mode (not only center-aligned). In edge-aligned up-counting
  OVFX = 1 means no wrap-driven update events at all; that is intended and stated as a general rule.
- RCLR clears all 13 SR flags including the overcapture flags and hence OCNT; a CCRn read keeps its
  own (CCnIF-only) side effect, independent of RCLR.
- REP's new readability makes the formerly hidden repetition counter observable; nothing about its
  old update rules changed.
