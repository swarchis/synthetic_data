# ef_i2s: rules-only spec, draft log

Input: `designs/ef_i2s/spec.md` (S-lines below). Output: `designs/ef_i2s/spec_rules.md`. Golden RTL:
`designs/ef_i2s/EF_I2S_APB.v` (V-lines below). Style: `experiments/spec_style/RULES_STYLE.md`.

## Summary

- 38 statements of spec.md removed (section 1): 17 consequences (latencies, periods, corner cases, worked
  examples), 19 repetitions (mostly of the "values before the edge" convention and of rules stated elsewhere),
  1 explanation, 1 module list.
- spec.md and the RTL disagree in two places that a test writer can reach; the RTL decides, and spec_rules.md
  states the RTL rule (section 4): a flush does not stop an accepted write from storing its data, and SAMPLE_SIZE
  = 0 with SIGN_EXTEND = 1 gives all ones (not 0) when sample bit 31 is 1. One more removed consequence ("the first
  such pulse after reset produces no rdy") is false under one of its two readings. Four rules that spec.md left
  implicit are now stated.
- Checks: every rule read against the RTL line by line (section 3); two directed testbenches (four scenarios)
  for section 4; a cycle model written from spec_rules.md matched the RTL on the hidden checker's exact stimulus
  (4 runs x 60,000 cycles, 1,199,922 values, 0 mismatches) and on three fresh seeds (0 mismatches). The model is
  mine, not an independent reader's.

## 1. Statements removed

Each item: the spec.md statement, then the rules in spec_rules.md it follows from (or why it goes).

1. S5 "The file contains: `EF_I2S_APB` (...), `EF_I2S` (...), `i2s_rx` (...), and utility modules ..."
   Module list; RULES_STYLE says module lists are not needed.
2. S16 PRDATA row "(combinational, ...)". Repetition: Conventions (every value without a reset value, except
   the FIFO entries, is combinational) and the APB rule "in every cycle ... PRDATA shows".
3. S19 sck row "(a register)". Repetition: Serial clock section ("the `sck` register (reset 0)").
4. S20 ws row "(a register)". Repetition: same section ("the `ws` register (reset 1)").
5. S34 RXDATA row "reading it requests a FIFO read". Repetition of the APB rule (every read cycle at 0x0000 is a
   FIFO read request).
6. S39 CFG row "(0 to 63)" for SAMPLE_SIZE. Follows from the field being bits 9:4.
7. S39 CFG row "The reset value means: right channel only, SAMPLE_SIZE 32, everything else 0." Follows from the
   reset value 0x201, the CFG field table and the CHANNELS table.
8. S46 IC row "(reads as 0xDEADBEEF)". Repetition: the APB rule names IC's offset as reading 0xDEADBEEF.
9. S47 GCLK row "In this build the clock gate is a plain wire, so". Explanation of why the rule holds.
10. S47 GCLK row ": the logic is always clocked". Restates "has no effect"; kept rule: "it has no effect other
    than being read back".
11. S51 "the value on `sdi` before rising edge t is seen as `sd` after edge t+1." Latency; follows from the two
    synchronizer registers (first takes `sdi`, second takes the first, on every edge).
12. S58 "So each half-period of `sck` is PR + 1 clocks." Period; follows from the prescale counter rule (takes PR
    at 0, else decreases by 1) and the `sck` rule (toggles when the counter is 0), with PR and EN steady.
13. S59 "(a falling `sck` toggle)". Follows from the `sck` rule: with `sck` = 1 and the counter at 0, `sck`
    toggles to 0 on that edge.
14. S60 "So `ws` changes together with a falling `sck` toggle once every 32 `sck` periods, and each `ws`
    half-period is 32 `sck` periods." Period; follows from the `ws` rule, the 5-bit bit counter (wraps 31 to 0)
    and the `sck` rule.
15. S62 "All conditions use the register values before the edge." Kept once, as the global convention
    (Conventions).
16. S66 "(all right-hand values from before the edge)". Repetition of the convention.
17. S68 "(both combinational)" for sck_rise / sck_fall. Repetition of the convention (no reset value, so
    combinational).
18. S70 "(so `ws_dly` is `ws` delayed by two falling `sck` steps)". Follows from the delay-stage rule.
19. S75 "So the first such pulse after reset produces no `rdy`." Follows from the ready rule (it uses the started
    flag before the edge) and the started-flag rule. Also ambiguous; one reading is false (section 4, item 3).
20. S77 "it only sees `sck` and `ws` change while EN = 1." Follows from the clock generator rule (on an edge
    with EN = 0 none of its registers changes).
21. S81 "`rdy` = 1 marks a new `sample` (from the edge before)." Follows from the sample register rule and the
    ready rule (both act on the capture flag on the same edge).
22. S83 "using `ws` in that cycle". Repetition of the convention (the channel is combinational).
23. S84 "SAMPLE_SIZE = 0 gives `value` = `sign` = 0". Worked consequence of the value formula and the shift
    rules; also wrong when SIGN_EXTEND = 1 and sample bit 31 = 1 (section 4, item 2).
24. S84 "and SAMPLE_SIZE above 32 gives a `sample` part of 0 and a `sign` part of 0." Worked consequence of the
    formula, the unsigned shift amount and "a shift by 32 or more places gives 0".
25. S94 "So an accepted write together with a read on an **empty** FIFO advances both pointers and leaves the
    FIFO empty (the written word is lost);" Follows from the "accepted write and read request" case (flags keep
    their values) and the read request not being blocked when empty.
26. S94 "a write together with a read on a **full** FIFO is a read only (the write is dropped)." Follows from
    the definition of an accepted write (full flag 0) and the "read request only" case.
27. S94 "A write is accepted only when the FIFO is not full." Repetition of the definition of an accepted write.
28. S94 "so a **full FIFO reports level 0**." Follows from the 4-bit level, modulo-16 arithmetic and the
    "accepted write only" case.
29. S92 "(even if the FIFO was empty)". Repetition: S94 "(the read is not blocked when empty)" says the same and
    is kept once, as "the read request is not blocked when the FIFO is empty".
30. S102 "If `sum_ctr` (before the edge)". Repetition of the convention.
31. S104 "(unsigned, combinational)" for avg_flag: "combinational" is a repetition of the convention ("unsigned"
    kept).
32. S110 "If `zc_ctr` (before the edge)". Repetition of the convention.
33. S110 "using `prev_sign` from before the edge". Repetition of the convention.
34. S112 "(unsigned, combinational)" for zcr_flag: "combinational" is a repetition ("unsigned" kept).
35. S127 "(the condition's value before the edge)". Repetition of the convention.
36. S127 "A bit whose condition is still true sets again on the next edge after IC returns to 0." Follows from
    the RIS rule (IC bit 1 clears, else condition 1 sets) and the IC rule (becomes 0 on every edge without a
    write to IC).
37. S127 "(combinational)" for IRQ. Repetition of the convention.
38. S42 RX_FLUSH row "it returns to 0 on the next edge" and S127 "then returns to 0" as latencies: replaced by the
    update rule of RX_FLUSH and IC (section 2, item 9); listed here because the one-cycle duration is a
    consequence of that rule.

## 2. Rules rephrased or restructured

1. S11 PCLK "Everything happens on its rising edge." Now "Every state change except the reset happens on its
   rising edge" (the reset is asynchronous).
2. S12 PRESETn "every register that has a reset value clears immediately when PRESETn falls." Moved to a Reset
   section: "as soon as PRESETn falls, every register takes its reset value, and it keeps that value while PRESETn
   stays 0. The FIFO entries have no reset." "Clears" was imprecise (ws, previous-ws, CFG and the empty flag
   reset to 1 or nonzero); "keeps that value while PRESETn stays 0" is stated (V: every `if(!rst_n)` branch comes
   first, so it repeats on every edge during reset).
3. New convention sentence: "Everything described below with a reset value is a register. Every other value,
   except the FIFO entries, is combinational." Replaces the scattered "(combinational)" notes (section 1).
4. S18 IRQ "OR of the masked interrupt status bits" moved to the Interrupts section ("IRQ is 1 when any bit of
   MIS is 1"); the port row says "Interrupt request".
5. S25 write rule: "on the rising edge of a cycle with ..." became "on the edge at the end of a cycle with ...";
   "Writes to read-only or unmapped addresses do nothing" became "A write to a read-only register or to an offset
   that is not in the register table changes nothing".
6. S27 "PRDATA is combinational and depends only on PADDR[15:0], in every cycle" became "In every cycle, whatever
   PSEL, PENABLE and PWRITE are, PRDATA shows the contents of the register at offset PADDR[15:0]" (so "only" cannot
   be read as "not on the register values").
7. S28 "every read cycle at address 0x0000 is a FIFO read request at the end of that cycle" became "Every read
   cycle with PADDR[15:0] = 0x0000 is a FIFO read request" (when the FIFO acts is stated in the FIFO section).
8. S38, S39 CTRL and CFG fields: moved from the Meaning cell into field tables; "(run the clock generator)" and
   "(store samples)" became "Clock generator enable" and "FIFO write enable"; CHANNELS encoding became its own
   table; new short labels "Framing: 1 left-justified, 0 I2S", "Sample size in bits", "... window select" (spec.md
   gave the names only; see section 5).
9. S42 RX_FLUSH "Writing bit 0 = 1 sets this register for one cycle; it returns to 0 on the next edge" and S127
   "IC holds the written value for one cycle, then returns to 0" became one update rule: "RX_FLUSH and IC ... on
   an edge with a write to them take the written bits, and on every other edge become 0". Added the general rule
   "A writable register keeps its value except on an edge with a write to it" (V527-584, 591-593).
10. S42 "While it is 1, the FIFO empties at the next edge" and S94 "A flush (RX_FLUSH = 1) resets pointers, level
    and flags to empty on the next edge, overriding any read or write in that cycle" became the FIFO rule "If
    RX_FLUSH is 1: both pointers and the level become 0, the empty flag becomes 1 and the full flag 0", plus the
    storage rule (section 4, item 1).
11. S47 GCLK: "stored and read back but has no effect" became "it has no effect other than being read back".
12. S51 synchronizer: "two flip-flops (both reset to 0) clocked by PCLK. Call the second flip-flop's output `sd`"
    became "two registers in series, both reset to 0: on every edge the first takes `sdi` and the second takes the
    first. The second one's value is called the synchronized data".
13. S55 "Three registers, updated only while EN = 1 (with EN = 0 they all hold)": spec.md lists four (prescaler,
    sck, bit_ctr, ws). Now "The clock generator has an 8-bit prescale counter (reset 0), the `sck` register
    (reset 0), a 5-bit bit counter (reset 0) and the `ws` register (reset 1). On an edge where EN is 0, none of
    them changes."
14. S66 receiver register list with RTL names: every register is now described in prose with a descriptive name
    and its reset value: previous-sck (`last_sck`), previous-ws (`last_ws`), ws-change flag, delay stage
    (`ws_dly0`), delayed ws (`ws_dly`), previous-delayed-ws (`last_ws_dly`), delayed-ws-change flag, shift register
    (`sr`), sample register (`sample`), started flag (`first`), ready flag (`rdy`).
15. S68 `sck_rise` / `sck_fall` became "sck-rise cycle" / "sck-fall cycle". The RTL has two identical registers
    for this (`last_sck`, `last_nsck`, V192, V194, same input and reset); spec.md and spec_rules.md describe one.
16. S69, S71 restructured: the two pulse registers per signal (`ws_ppulse` / `ws_npulse`, `ws_dly_ppulse` /
    `ws_dly_npulse`) are used only through their OR (V207-208), both reset to 0, and their next values are
    `ws & ~last_ws` and `~ws & last_ws`, whose OR is `ws XOR last_ws`. Each pair became one flag: "becomes 1 on
    an edge where `ws` differs from previous-ws, and 0 on every other edge" (same for the delayed ws). Exactly
    equivalent.
17. S70 "If `sck_fall`: `ws_dly0` becomes `ws` and `ws_dly` becomes `ws_dly0`" became "change only on an edge that
    ends an sck-fall cycle: then the delay stage takes `ws` and the delayed ws takes the delay stage".
18. S72 "`sr` becomes `{sr[30:0], sd}`" became "shifts up by one place (its bit 31 is dropped) and its bit 0 takes
    the synchronized data".
19. S73, S75: the choice "LEFT_JUSTIFIED ? `ws_pulse` : `ws_dly_pulse`", used by both the sample and the ready
    rule, is defined once as the capture flag.
20. S74 "`first` becomes 1 if `ws_pulse` OR `ws_dly_pulse` (and then stays 1)": "(and then stays 1)" was the
    only statement of the hold; now "and otherwise keeps its value". "whatever LEFT_JUSTIFIED is" added to the same
    sentence to keep spec.md's rule that either change flag sets it (S74 lists both).
21. S77 "The receiver runs whether or not EN = 1" became "The receiver's registers follow the rules below on
    every edge, whatever EN is."
22. S81-S83 "In that cycle: `current_channel` is `10` (left) if ..., and `01` (right) otherwise ... A sample is
    selected when `current_channel` AND CHANNELS is nonzero" became "A sample cycle is a cycle in which the ready
    flag is 1. In a sample cycle, the sample's channel is left if LEFT_JUSTIFIED equals NOT `ws`, and right
    otherwise, and the sample is selected if CHANNELS selects its channel" (with the CHANNELS table).
23. S84 "Both shifts are on 32-bit values with the shift amount taken as an unsigned 32-bit number, so a shift by
    32 or more gives 0" became three plain rules: logical shifts of 32-bit values; the right-shift amount
    32 - SAMPLE_SIZE is unsigned 32-bit (modulo 2^32); a shift by 32 or more places gives 0. The formula is kept
    exactly; `{32{S[31]}}` is explained as 32 copies of bit 31.
24. S85 "If FIFO_EN = 1 and the sample is selected, `value` is written to the FIFO at the end of the cycle"
    became "the FIFO has a write request with the processed value as its data" (whether it is stored is decided by
    the FIFO's accepted-write rule).
25. S100 "(whether or not FIFO_EN = 1)" (average detector only) became one sentence for both detectors: "The
    detectors below do not depend on FIFO_EN." (V345, V353, V370, V376, V384: no FIFO_EN term).
26. S100, S108 "On every edge where rdy = 1 and the sample is selected" became "Both [All three] change only on
    an edge that ends a sample cycle with a selected sample" ("only" states the hold that spec.md left implicit).
27. S89-S94 FIFO: restated as storage rule + flag/pointer cases, with these rules made explicit (spec.md left
    them implicit): pointers are 4 bits and reset (and flush) to 0 (V26, V29, V55-56, V63-64); pointer and level
    arithmetic is modulo 16 (V81-82, V95, V104); a write-only edge clears the empty flag (V103); a read-only edge on
    a non-empty FIFO clears the full flag (V94); "read request only with the empty flag 1, or neither: nothing
    changes" (V83-87, V92); entries are not reset and change only on an accepted write (V43-46). The pointer reset
    value matters: entries keep their contents through a reset, so RXDATA after a reset shows entry 0's old value
    (simulated, section 4, item 4).
28. S96 `level_above` named "level-above flag"; S104 `abs`, `avg_flag` named "magnitude", "average flag"; S112
    `zcr_flag`, `vad_flag` named "zero-crossing flag", "voice flag"; S100-S110 `sum_ctr`, `sum`, `zc_ctr`,
    `prev_sign`, `zcr` named "sample counter", "sum", "sample counter" (its own), "previous-sign bit", "crossing
    count"; `value` named "processed value".
29. S110 "`zcr` becomes `zcr` + (...)" now says "modulo 2^32" (32-bit register, V364, V388), and S109
    "`zc_ctr` increments" now says "wrapping from 63 to 0" (6 bits, V365, V371), as S101 already did for the
    average counter.
30. S127 "clears on the edge after a write of 1 to that IC bit" became "becomes 0 if the same bit of IC is 1";
    "while IC's bit is 1, clearing wins over setting" and "Otherwise RIS bits stay 1" became the ordered rule
    "becomes 0 if the same bit of IC is 1; otherwise it becomes 1 if its condition is 1; otherwise it keeps its
    value" ("stay 1" described only bits that are 1).
31. S27, S46 "Any address not listed below (including IC) reads 0xDEADBEEF" became "At the offset of IC and at
    every offset that is not in the register table, PRDATA is 0xDEADBEEF".

## 3. Rules checked against the RTL

Every rule of spec_rules.md, with the RTL lines it was read against. All agree.

| spec_rules.md rule | RTL lines |
|---|---|
| All state on the PCLK rising edge; the clock gate is a wire (no CLKG_* macro is defined anywhere), so GCLK has no effect | V43, V52, V123-150 (V148 used), V478-490 |
| Reset asynchronous, active low; every register has one and holds it while PRESETn = 0 | V491; V52-60, V191-195, V197-201, V210-212, V217-219, V228-230, V234-236, V299-301, V309-311, V316-318, V323-325, V341-343, V350-352, V366-368, V373-375, V381-383, V527-528, V533-534, V539-540, V548-549, V559-560, V568-569, V575-576, V582-583, V591-592, V594-595, V607-608, V640-643 |
| FIFO entries have no reset | V43-46 |
| APB write: PSEL & PENABLE & PWRITE, offset PADDR[15:0], low bits as wide as the register | V493-494, V529, V535, V541, V550, V561, V570-571, V577-578, V584, V593, V596 |
| Writes to R registers / unlisted offsets change nothing | V525-597 (no write logic for 0x0000, 0xFE00, 0xFF04, 0xFF08) |
| Read cycle; read cycle at offset 0 is the FIFO read request | V495, V702, V411 |
| PRDATA: combinational mux on PADDR[15:0] only, zero-extended; IC and unlisted offsets read 0xDEADBEEF | V683-697 (no IC entry), V701 |
| PREADY = 1 | V699 |
| Register widths, resets, field positions | V525-526 (PR 8, 0), V531-534, V537-540, V543-549 (CTRL 4, 0; fields V544-547), V552-560 (CFG 12, 0x201; fields V553-558), V563-564, V566-569, V573-576, V478, V581-583, V586-595 |
| MIS = RIS AND IM | V590 |
| Writable registers hold except on a write; RX_FLUSH and IC become 0 on every edge without a write to them | V527-584, V591-593; V579, V597 |
| Synchronizer: two registers, reset 0, feeding the receiver | V638-647, V680, V398 |
| Prescale counter, sck, bit counter, ws: EN gating, conditions, widths, resets | V284-287, V291-292, V299-306, V309-313, V316-320, V323-328 |
| Previous-sck, sck-rise / sck-fall cycles | V192, V194 |
| Previous-ws and ws-change flag (reset 1 and 0) | V191, V207 |
| Delay stage and delayed ws, only at an sck-fall cycle | V197-205 |
| Previous-delayed-ws and delayed-ws-change flag | V195, V208 |
| Receiver registers do not depend on EN | V175-242 (no EN input), V395-404 |
| Capture flag by LEFT_JUSTIFIED; sample register | V221-224, V401 |
| Shift register | V210-215 |
| Started flag (either change flag, whatever LEFT_JUSTIFIED is) | V227-232 |
| Ready flag | V234-240 |
| Channel: left if LEFT_JUSTIFIED == NOT ws (uses `ws` of that cycle) | V330 (`==` operands sized to 1 bit, result 2'b10 or 2'b01) |
| Selected: CHANNELS bit for the channel | V331, V345, V353, V370, V376, V384, V553 |
| Processed value formula, 32-bit logical shifts, unsigned shift amount | V332-333 (`32-sample_size` is 32-bit unsigned; shifts by 32 or more give 0) |
| FIFO write request = ready & selected & FIFO_EN, data = processed value | V331, V412-413 |
| FIFO widths (16 x 32, 4-bit pointers and level) | V22-37, V406 (DW = 32, AW = 4) |
| Accepted write = request & full flag 0; storage on accepted write, independent of flush and read | V43-46, V49 |
| Flush: pointers 0, level 0, empty 1, full 0, overriding the cases | V61-68 |
| The four FIFO cases, chosen by the accepted write and the raw read request | V80-114 |
| RXDATA = entry at the read pointer | V48, V701 |
| Level-above flag | V335 |
| Average detector counter, zero test, sum, AVG_EN gating | V338-357 |
| Magnitude = bitwise inversion when bit 31 is 1 | V340 |
| Average flag (26- or 27-bit field vs 32-bit AVGT, unsigned) | V359-360 |
| Zero-crossing counter, previous-sign bit, crossing count, ZCR_EN gating | V363-388 |
| Zero-crossing flag, voice flag | V390-393 |
| RIS bit update order (IC clear first, then set, else hold); conditions | V599-634 |
| IRQ = OR of MIS | V636 |

Simulation evidence (scratch files in
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_ef_i2s/`):

- `model_rules.py`, a cycle model written from spec_rules.md, checked with
  `experiments/spec_style/model_check.py ef_i2s` (the hidden checker's drivers, phases, resets and random seeds):
  240,000 cycles, 4/4 runs, 1,199,922 values compared, 0 mismatches, no model-unknown values. Fresh seeds
  (`--salt s1`, `s2`, `s3`): 1,199,868, 1,199,840 and 1,199,863 values, 0 mismatches each. The model was written
  by the same agent that read the RTL, so it checks that the text's rules are right, not that an independent
  reader finds them (README "Limits").
- `tb_disagree.v` and `tb_first_rdy.v`: directed simulations of section 4.

## 4. Where spec.md and the RTL disagree (the RTL decides)

1. **Flush and an accepted write in the same cycle.** S94: "A flush (RX_FLUSH = 1) resets pointers, level and
   flags to empty on the next edge, overriding any read or write in that cycle", and S90 lists "store" as part of
   the write. RTL: the entry write (V43-46) depends only on `w_en = wr & ~full_reg` (V49), not on the flush, so the
   accepted write still stores its data into the entry at the write pointer; only the pointers, level and flags
   are overridden (V61-68). Visible: after the flush the read pointer is 0, so if the write pointer was 0, RXDATA
   shows the new data at once. Simulated (`tb_disagree.v`, part B): entry 0 held 0xef0c6ca7, the flush coincided
   with a write of 0x7da9686b at write pointer 0; afterwards the FIFO was empty with both pointers 0 and RXDATA
   read 0x7da9686b. spec_rules.md: "the entry at the write pointer takes the write data, whatever RX_FLUSH and the
   read request are." The existing spec-check model (scripts/spec_checks/test_ef_i2s_spec.py, line 112) already
   stores before checking the flush, so it encodes the RTL behavior that the spec.md text contradicts.
2. **SAMPLE_SIZE = 0 with SIGN_EXTEND = 1.** S84: "SAMPLE_SIZE = 0 gives `value` = `sign` = 0". RTL: with
   SAMPLE_SIZE = 0, `sample_sign` = `{32{sample[31]}} << 0` (V332), so `value` = `sign` = 0xFFFFFFFF when
   SIGN_EXTEND = 1 and sample bit 31 = 1 (0 otherwise). The formula in S84 is right; only the consequence is
   wrong. Simulated (`tb_disagree.v`, part A): CFG = 0x007 (both channels, SIGN_EXTEND 1, SAMPLE_SIZE 0), `sdi` = 1
   (so sample bit 31 is 1): the 8 entries read back were all 0xFFFFFFFF; with CFG = 0x003 (SIGN_EXTEND 0) the 4
   entries read back were all 0x00000000. spec_rules.md keeps only the formula and the shift rules.
3. **"So the first such pulse after reset produces no `rdy`" (S75).** True if "such pulse" means a change pulse
   of either kind (the started flag is still 0 then), or with LEFT_JUSTIFIED = 1. False if it means the first pulse
   of the kind that drives `rdy` with LEFT_JUSTIFIED = 0: the ws-change pulse comes first and sets the started
   flag, so the first delayed-ws-change pulse does produce a ready. Simulated (`tb_first_rdy.v`): with
   LEFT_JUSTIFIED = 0, ws-change pulse at cycle 2 (started 0), first delayed-ws-change pulse at cycle 69 (started
   1), ready at cycle 70. Removed as a consequence; the rules (V227-240) decide.
4. **Implicit in spec.md, explicit now (no contradiction):** the FIFO pointers' width (4 bits) and reset / flush
   value (0); the empty flag cleared by a write-only edge (V103) and the full flag cleared by a read-only edge
   (V94); entries not reset, so after a reset RXDATA shows entry 0's old contents (simulated, `tb_disagree.v`,
   part C: RXDATA = 0xeaa62516 = old entry 0 in the reset cycle and after it, read pointer 0); "Three registers"
   (S55) where four are listed.

Reach under the hidden checker's stimulus, measured with two copies of the spec_rules model changed to follow
spec.md's wording (`variant_flush_blocks_store.py`: no store on a flush edge; `variant_size0_is_zero.py`: value 0
when SAMPLE_SIZE = 0):

| Variant | default seeds (the reward check) | `--salt s1` | `--salt s2` | `--salt s3` |
|---|---|---|---|---|
| flush blocks the store (item 1) | 0 mismatches | 43 (PRDATA) | 917 (PRDATA) | 0 |
| SAMPLE_SIZE = 0 gives 0 (item 2) | 0 | 0 | 0 | 0 |

The item 1 mismatches are RXDATA reads (PADDR = 0; first at s1 run 2 cycle 37,579 and s2 run 0 cycle 13,964)
where the RTL shows the word stored in a flush cycle. So item 1 is within reach of the checker's kind of stimulus
(not of its default seeds); item 2 needs a random CFG value and was not reached. A test writer can reach both
with a few register writes, so a suite that trusts spec.md's wording there can fail on the golden design.

## 5. Open questions

1. Kept as plain rules because they rule out a natural default (RULES_STYLE "Keep", last item), although a strict
   deletion test could drop some: "whatever EN is" (receiver), "whatever LEFT_JUSTIFIED is" (started flag), "The
   detectors below do not depend on FIFO_EN", "the read request is not blocked when the FIFO is empty", "(not its
   negation)" (magnitude), "it has no effect other than being read back" (GCLK), "whatever PSEL, PENABLE and
   PWRITE are" (PRDATA), and the new "whatever RX_FLUSH and the read request are" (storage; needed because spec.md
   said the opposite). Should any go?
2. "A shift by 32 or more places gives 0" is kept as the definition of the shift (a reader porting the formula to
   Python or C needs it); it was phrased in spec.md as a consequence of the unsigned shift amount.
3. The short field labels added to the CFG table ("Framing: 1 left-justified, 0 I2S", "Sample size in bits",
   "window select") carry no timing claims, but spec.md gave only the names. Keep or reduce to bare names?
4. Merging each pair of pulse registers into one change flag (section 2, item 16) is exactly equivalent for the
   golden design. A mutant that breaks one polarity only is still caught by tests of the merged rule, but the
   merged text no longer hints that the two polarities are separate registers. Acceptable?
5. spec.md items 1 and 2 of section 4 should probably be fixed in spec.md itself (the table arm uses it). Not
   done here: this task writes only spec_rules.md and this log.
6. As with oc_sasc, spec_rules.md should get independent-reader models (fresh agents that see only the text) before
   any paid run; the model here is not independent.

## Review

Second agent, 2026-11-07. Read RULES_STYLE.md, oc_sasc_prose.md, spec_rules.md, spec.md, the RTL, diff.json, the
APB driver (scripts/drivers.py) and this log; checked every rule against the RTL, listed the state that reaches an
output under the checker's stimulus, and looked for ambiguous sentences and leftover consequences. Scratch files:
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_ef_i2s/review/`.

### Changes to spec_rules.md

1. Conventions: "in each cycle it is computed from that cycle's register values and inputs" became "... register
   values, FIFO entries and inputs". The old sentence left out the FIFO entries: RXDATA, and so PRDATA at offset
   0x0000, is the entry at the read pointer (V48, V684, V701), and the entries are neither registers (no reset
   value) nor inputs. `tb_review.v` parts A and C show RXDATA following an entry's contents.
2. Serial clock and word select: "the prescale counter takes the value of PR if it is 0" became "... if the
   prescale counter is 0". "it" could be read as PR. The RTL tests the counter (V302-306, `prescaler == 8'b0`).
   The readings differ observably: a copy of the drafter's model with "it" = PR (`variant_it_is_pr.py`) gives
   233,994 mismatches on the checker's default stimulus (sck 103,007, ws 88,410, PRDATA 28,291, IRQ 14,286).
3. APB: "A write to a read-only register or to an offset that is not in the register table changes nothing" became
   "... is ignored". Read literally, "changes nothing" can be taken to mean that RIS (which changes by its own
   rule), RX_FLUSH and IC keep their values on such an edge. That reading is unlikely but observable: in the RTL
   these offsets have no write logic (V525-597) and RIS, RX_FLUSH and IC follow their own rules on that edge (V579,
   V597, V607-634); a copy of the model with the literal reading (`variant_ignored_write_freezes.py`) gives 83
   mismatches (PRDATA 25, IRQ 58).
4. FIFO: deleted "The entries are not reset, and"; the sentence is now "An entry that has never been written holds
   an undefined value." It repeated the Reset section ("The FIFO entries have no reset."), and RULES_STYLE removes
   repetitions. No behavior change.

No other sentence changed. No change adds a consequence, and none changes what the text determines (the drafter's
model already followed the intended readings of 1 to 3).

### Checks that found nothing to change

- Correctness: every rule re-read against the RTL lines of section 3 (reset kind and values, widths, wrap-around,
  conditions, priorities, which values each rule uses); all agree. Points checked closely: the RIS priority
  (V611-632); the FIFO cases, flush and storage (V43-114); the shifts (V332-333, `32-sample_size` is a 32-bit
  unsigned shift amount); the channel test (V330, both `==` operands 1 bit); the unsigned compares (V335, V359,
  V390); the merged change flags (V191, V195, V207-208).
- Completeness. The stimulus (diff.json, ApbDriver): APB transfers with misaligned, near-miss (one decoded bit
  flipped), random and aliased addresses; 15% random write data, so any CTRL, CFG or PR value can occur; junk on
  PENABLE, PWRITE and PADDR while PSEL is 0; sdi random, constant or toggling; random 1- or 2-cycle resets in
  mid-traffic, each followed by the init writes. What reaches an output (PRDATA, PREADY, IRQ, sck, ws), and the
  section that fixes it: PR, AVGT, ZCRT, CTRL, CFG, RX_THRESHOLD, RX_FLUSH, IM, IC, GCLK (Registers, APB); RIS, MIS,
  IRQ (Interrupts); the two synchronizer registers (Input synchronizer); prescale counter, sck, bit counter, ws
  (Serial clock); previous-sck (both RTL copies), previous-ws, the ws pulse pair (the ws-change flag), delay stage,
  delayed ws, previous-delayed-ws, its pulse pair (the delayed-ws-change flag), shift register, sample register,
  started flag, ready flag (Receiver); channel, selection, processed value, write request (Sample processing);
  entries, pointers, level, flags, accepted write, read request, level-above flag (FIFO); both detectors'
  counters, sum, previous-sign bit, crossing count and flags; the PRDATA mux and PREADY (APB, Ports). Nothing that
  reaches an output is missing.
- First reset cycle: every RTL register has an asynchronous reset (section 3 list), so only the FIFO entries keep
  old values; no entry is written during reset, because the ready flag and FIFO_EN are held at 0 (follows from the
  stated rules). `tb_review.v` part C: RXDATA showed entry 0's word in the first reset cycle and after it.
- Undefined storage: only never-written entries, and they reach only PRDATA through RXDATA (V48, V701), so no other
  value can become unknown. Part A: RXDATA was X before the first FIFO write.
- Simultaneous events: a flush with an accepted write stores the word (part A: RX_FLUSH 1, write request accepted
  at write pointer 0; afterwards RX_LEVEL 0 and RXDATA the word); a flush with a read, a write and a read on an
  empty or a full FIFO, IC with a set condition, a CFG or CTRL write on the edge that ends a sample cycle (the
  sample uses the old value, by the Conventions): all stated.
- Unusual values: SAMPLE_SIZE 0 with SIGN_EXTEND 1 and sample bit 31 = 1 gives 0xFFFFFFFF, and 0 with SIGN_EXTEND 0
  (part B; matches the formula). PR 0, CFG 0, SAMPLE_SIZE 63, AVGT and ZCRT all ones, RX_THRESHOLD 15, IM and IC
  63, CTRL 0 and 15 are values the checker writes; the model run below has 0 mismatches on that stimulus.
- Style: no "so", "note that", "that is", examples, latencies, periods, derived formulas or corner cases; no em
  dashes; no RTL identifiers for internal state (`sck`, `ws`, `sdi` are port names); no next-state tables (the FIFO
  cases are prose, the Interrupts table maps RIS bits to their sources). The bold labels in Receiver are paragraph
  headings, as in oc_sasc_prose.md.

### Simulation

- The drafter's model (`model_rules.py`, copied unchanged as `base_model.py`) with `model_check.py ef_i2s` on the
  checker's default stimulus: 240,000 cycles, 1,199,922 values, 0 mismatches. This reproduces section 3 and still
  holds after changes 1 to 4.
- `tb_review.v` (Icarus; results read at the ports, internal signals used only to time the flush write): parts A,
  B and C above, 0 errors (`tb_review.out`).
- Copies of the model that follow a natural default which a kept plain statement rules out (default stimulus,
  mismatches): receiver frozen while EN = 0, 2,712 ("whatever EN is"); started flag set only by the capture flag,
  6,885 ("whatever LEFT_JUSTIFIED is"); detectors gated by FIFO_EN, 7,271 ("do not depend on FIFO_EN"); read
  request blocked on an empty FIFO in the write-and-read case, 63 ("not blocked when the FIFO is empty"); magnitude
  as two's-complement negation, 58 ("not its negation"). With the drafter's flush variant (0 on the default seeds,
  43 and 917 on salts s1 and s2), each statement tested excludes a reading that the checker tells apart. The
  PRDATA "whatever PSEL, PENABLE and PWRITE are" and GCLK statements were not tested this way.

### Unresolved (judgment calls, not changed)

- Open question 1: keep all the plain statements listed there. They are RULES_STYLE "rule out a natural default"
  rules, and every default tested above is observable.
- Open question 2: keep "a shift by 32 or more places gives 0"; it defines the operator for a reader porting the
  formula.
- Open question 3: the CFG labels are few-word function descriptions, which RULES_STYLE allows. "Framing: 1
  left-justified, 0 I2S" could invite textbook I2S timing, but the Receiver rules fix the behavior. Left as is.
- Open question 4: the merged change flags are exactly equivalent to the RTL's pulse pairs. Left as is.
- The PRESETn port row repeats "asynchronous" from the Reset section; left as the port's meaning in the interface
  table.
- spec.md still contains the two statements section 4 found wrong (S84 SAMPLE_SIZE = 0, S94 flush overriding the
  store); spec.md is outside this task.
- Section 4 item 3 (first ready in I2S mode) is about spec.md's wording and was not re-simulated here.
- No independent-reader model was made (this reviewer saw the RTL); open question 6 still applies before any paid
  run.
