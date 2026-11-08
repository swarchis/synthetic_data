# oc_spi: rules-only spec, draft log

Spec written: `designs/oc_spi/spec_rules.md`, from `designs/oc_spi/spec.md`, checked against
`designs/oc_spi/simple_spi_top.v`. "spec.md Lnn" is a line of spec.md, "rules Lnn" a line of spec_rules.md,
"RTL nnn" a line of simple_spi_top.v.

## Summary

- Rewrote spec.md as rules only: 25 statements removed (consequences, worked examples, hints, repetitions,
  module list), the "SPE = 0" section dissolved into the update rule of each piece of state it affects, a
  Conventions section added (values before the edge, unknown power-up values), every RTL identifier replaced by
  a descriptive name (shift register, bit counter, pop flag, push flag, divider counter, step enable, transfer
  counter, guard bit, write and read pointers, count done, overrun).
- Made one implicit rule explicit: the asynchronously reset registers (SPCR, SPER, ack_o, FIFO pointers) hold
  their reset values for the whole reset, so writes during reset have no effect. The hidden bus driver drives an
  SPCR write of 0x50 in every reset cycle, so this matters (79 mismatches for a model that applies the write).
- Checked every rule against the RTL line by line (section 3), then in simulation: a cycle model written from
  spec_rules.md matches the golden RTL on the hidden checker's stimulus with 0 mismatches (599,868 values), and
  on two fresh stimuli. Variant models that each break one rule show which rules the hidden stimulus exercises;
  the two it does not exercise (guard-bit reset kind, a push stored in the first reset cycle) were checked with a
  directed test.
- No disagreement between spec.md and the RTL was found (section 4).
- Scratch files (model, variants, directed test, outputs):
  `/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_oc_spi/`.

## 1. Statements removed

Each item: the removed text, then the stated rules of spec_rules.md it follows from (or why it is not needed).

1. spec.md L3, "(software drives selects elsewhere)": a usage hint about the system around the core, not a rule
   of the design. The overview keeps "there is no slave-select output".
2. spec.md L5, "The file contains two modules: `simple_spi_top` (top) and `fifo4` (the 4-entry FIFO, used
   twice).": module list; RULES_STYLE says module lists are not needed. The FIFO rules are complete in "FIFOs".
3. spec.md L25, "the rest of the logic is cleared through SPE = 0 (SPCR reset value has SPE = 0), as described
   below, starting at the first rising edge.": follows from Reset (SPCR is held at its reset value from the
   moment rst_i is 0; registers without a reset follow their rules during reset), the register map (SPCR reset
   0x10, SPE is bit 6), Conventions (values before the edge) and the SPE = 0 cases of the rules for the FIFO
   pointers and guard bits, the transfer engine, the transfer counter, SPIF and WCOL.
4. spec.md L30, "So it rises one clock after an access starts, stays high one clock, and alternates 1, 0, 1,
   ... if the access is held.": follows from the ack_o rule (rules L52) and its reset (rules L40-42).
5. spec.md L35, "So a master that holds an access for two clocks (until the acknowledge) writes a control
   register twice with the same value, pushes or pops a FIFO once, and sees the read data in the cycle where
   ack_o = 1.": worked example; follows from the ack_o rule, the register-write rule (every access edge with
   we_i = 1, whether ack_o is 0 or 1), the SPDR push/pop rule (only with ack_o = 1) and the dat_o rule
   (rules L52-62).
6. spec.md L46, "always 1" in "MSTR (always 1: every write ORs in 0x10)": follows from the SPCR reset value
   0x10 and the write rule SPCR = dat_i OR 0x10 (register map, rules L57-58).
7. spec.md L48, "(interrupt after ICNT + 1 transfers)": follows from the transfer counter rule, count done, the
   SPIF rule and the inta_o rule (rules L147-160). The field is now labeled "transfer count setting".
8. spec.md L48, "are stored and read back" in "Bits 5:2 are stored and read back but have no effect.": follows
   from the register map (write: SPER = dat_i; read value: SPER). "No effect" stays as "no function" (item 2.9).
9. spec.md L50, "A register write to address 1 with dat_i bit 7 = 1 clears SPIF, and with dat_i bit 6 = 1
   clears WCOL (rules below).": repetition of the SPIF and WCOL rules (SPIF clear, WCOL clear, rules L154-158).
10. spec.md L54, "(the stored bytes stay, and a write on that same edge still stores its byte at entry `wp`,
    using the pointer value before the edge, as described under "FIFOs")": repetition of the storage rule
    (rules L95-97: stored at every push, including edges with SPE = 0; storage changes in no other way) and of
    Conventions (values before the edge).
11. spec.md L54, "Note that sck_o = 0 here regardless of CPOL.": a hint that repeats the SPE = 0 rule
    (sck_o becomes 0, rules L130).
12. spec.md L60, "(the oldest entry)" in "writing a full FIFO overwrites entry `wp` (the oldest entry)": follows
    from the full definition (pointers equal) and the output definition (entry at the read pointer), rules
    L106-107.
13. spec.md L60, "So bytes written to SPDR while SPE = 0 are kept in the storage (the FIFO still reads as
    empty)": follows from the storage rule (stored at edges with SPE = 0), the pointer and guard-bit rules (0
    when SPE = 0) and the empty definition, rules L95-107.
14. spec.md L60, "and the transfer engine loads `treg` from entry `rp` in IDLE whether or not the FIFO is
    empty.": repetition of the IDLE rule (rules L133-134, which keeps "whether or not the write FIFO is
    empty") and of the output definition (rules L107).
15. spec.md L62, "On an edge with a write and a read together, both pointers increment.": follows from the
    write-pointer and read-pointer rules, which are independent (rules L98-101).
16. spec.md L75, "During a transfer `clkcnt` therefore counts N, N-1, ..., 0, reloads, and `ena` is 1 once
    every N + 1 clocks; each SCK half-period is N + 1 clocks, so SCK = clk / (2 (N + 1)).": follows from the
    divider counter rule, the step enable definition and the PHASE2 and PHASE1 rules (rules L117-143).
17. spec.md L79, "the one-clock pulses" (`wfre`, `rfwe`): follows from "both flags become 0 unless a rule below
    sets one of them to 1" and the rules that set them, each only on a state change (IDLE to PHASE2, PHASE1 to
    IDLE), rules L131-141.
18. spec.md L83, "(the 8th bit)": follows from the IDLE rule (bit counter 7), the PHASE1 decrement and the
    condition "the bit counter was 0 before the edge" (rules L133-141).
19. spec.md L85, "(the received byte)": follows from the PHASE1 shift rule and the read FIFO's push data (the
    shift register value), rules L89 and L139.
20. spec.md L85, "(overwriting if full, as above)": repetition of the storage rule (rules L95-96).
21. spec.md L85, "So a byte is sent MSB first: bit 7 of the byte is on MOSI from the IDLE edge that loads it,
    and each PHASE1 step samples MISO and shifts the next bit out.": follows from mosi_o = bit 7 of the shift
    register, the IDLE load and the PHASE1 shift (rules L126, L133, L139).
22. spec.md L89, "So SPIF requests come after every (ICNT + 1) completed transfers.": follows from the transfer
    counter rule, count done and the SPIF rule (rules L147-158).
23. spec.md L90, "Clearing wins over setting.": follows from the SPIF formula, (count done OR SPIF) AND NOT
    SPIF clear (rules L157).
24. spec.md L91, "The push still happens.": repetition of the storage and write-pointer rules (a push into a
    full FIFO is carried out, rules L95-99).
25. spec.md L31, "(table below; address 2 gives the read FIFO's oldest entry)": repetition of the register
    map's read column (SPDR: the read FIFO's output).

## 2. Rules rephrased or restructured

1. Values before the edge: spec.md stated it locally (L54 "the SPCR value before that edge", L60 "the value
   before the edge", L63 "before the edge", L92 "using the values before the edge"). Now one convention for
   every rule (rules L28-32), plus the statement that defined (combinational) values are computed from each
   cycle's values.
2. Unknown values: spec.md L25 "Nothing else has a reset ... `dat_o` and the FIFO storage are never cleared."
   Now: "At power-up, all registers and FIFO storage entries hold unknown values." (rules L34), "Nothing else
   has a reset, the FIFO storage included" (rules L45), "The storage changes in no other way" (rules L97), and
   the dat_o rule (loaded at every edge).
3. Asynchronous reset: spec.md L25 "rst_i = 0 resets these immediately (asynchronously): SPCR to 0x10, SPER to
   0x00, ack_o to 0, and both FIFOs' read and write pointers to 0." Now (rules L40-42): they hold their reset
   values from the moment rst_i becomes 0 and keep them as long as rst_i is 0; their update rules apply only at
   edges at which rst_i is 1. spec.md left the hold to the word "asynchronously"; see section 4, item 1.
4. Guard-bit reset: spec.md L25 "reset synchronously: it clears on a rising edge where rst_i = 0". Now "reset on
   clock edges", with the first-cycle rule stated: "During the first cycle of a reset they still hold their
   previous values." (rules L43-44); the reset itself is the first case of the guard-bit rule (rules L102).
5. Behavior during reset: added "During reset, every other register keeps following its own rules, using the
   values that the other registers hold." (rules L45-46), the RULES_STYLE global convention. spec.md implied it.
6. Ports table: "(a register, see "Wishbone")" for dat_o and ack_o, "(a register)" for inta_o and sck_o, and
   "always bit 7 of the shift register `treg`" for mosi_o moved into the rules ("dat_o is a register", "ack_o
   is a register", "inta_o is a register", "the sck_o register", "mosi_o is bit 7 of the shift register, at all
   times"). clk_i "Everything below happens on its rising edge." became "Registers change on its rising edge,
   apart from the asynchronous resets".
7. Wishbone (spec.md L29-33): the access definition, the ack_o rule and the dat_o rule are kept (dat_o keeps
   "whatever cyc_i, stb_i and we_i are"). The register-write rule is kept without bold, with "Apart from reset,
   SPCR and SPER change in no other way." The FIFO-access rule became two named events, "SPDR push" and "SPDR
   pop" (rules L61-62), used by the FIFO section, plus "Accesses with adr_i = 2 do nothing else."; "(it advances
   the read pointer)" is now the read-pointer rule.
8. Register map (spec.md L39-44): "read FIFO oldest entry" became "the read FIFO's output"; "clears flags
   (below)" became "SPSR write: may clear SPIF and WCOL"; "push into the write FIFO" became "SPDR push, at edges
   with ack_o = 1 only". A Reset column was added; the reset values come from spec.md L46 and L48, and SPSR and
   SPDR are marked "(not stored)".
9. Field lists (spec.md L46-50): CPOL "(clock idle level)" became "(clock polarity)", because "idle level" is a
   consequence and does not hold with SPE = 0 (sck_o is 0 then). DWOM "(stored, no effect)", MSTR and SPER bits
   5:2 became "no function". ICNT became "transfer count setting". SPIF and WCOL got short names ("interrupt
   flag", "write collision flag"). "bits 5:4 always 0" became "bits 5:4 0".
10. The "SPE = 0" section (spec.md L54) is dissolved: each part is now the first case of the update rule of the
    state it affects: FIFO pointers and guard bits (rules L98-104), state, bit counter, shift register, sck_o
    and both flags (rules L130), transfer counter (rules L147), SPIF and WCOL (rules L157-158). The divider
    counter's dependence on SPE was already in its own rule and stays there.
11. FIFOs (spec.md L58-65): `wp`, `rp`, `gb` became write pointer, read pointer, guard bit. "both wrap 3 to 0"
    became "A pointer that advances goes up by one, and from 3 it wraps to 0." "The oldest entry (the output) is
    always entry `rp`, whatever empty says." became "Its output is the entry that its read pointer selects, at
    all times." The bold "Writes are never refused" and "Reads are never refused" became plain clauses
    ("including a push into a full FIFO", "including a pop from an empty FIFO"). "The store itself does not
    depend on SPE or on clearing" became "This happens at every edge with a push, including a push into a full
    FIFO and edges with SPE = 0 or rst_i = 0. The storage changes in no other way." The words "or rst_i = 0" are
    new: the read FIFO's push flag has no reset and can be 1 in the first reset cycle, and the RTL then stores
    the shift register in entry 0 (RTL 116-117, write pointer already 0). spec.md implies this through "the
    store itself does not depend on SPE or on clearing" plus the asynchronous pointer reset, but does not name
    reset; checked by a directed test (section 3). The guard-bit priority list is kept as "the first of these
    that applies", with "(synchronous reset or SPE = 0)" written as "rst_i = 0 or SPE = 0". The hookup sentence
    (spec.md L65) moved to the top of the section and now says what is pushed (dat_i; the shift register's
    value) and which events push and pop (SPDR push and pop; the pop and push flags).
12. Serial clock divider (spec.md L69-75): "ESPR = {SPRE, SPR}" is spelled out as bits 3:2 = SPRE and bits 1:0 =
    SPR. `clkcnt` became the divider counter, `ena` the step enable. "(no reset)" is covered by the Reset
    section. The rule itself is unchanged, including "for ESPR 12 to 15 ... keeps its value".
13. Transfer engine (spec.md L79-85): the RTL names became state, bit counter, shift register, pop flag and push
    flag. "IDLE ... `treg` = the write FIFO's oldest entry" became "the shift register becomes the write FIFO's
    output (whether or not the write FIFO is empty)". "If the write FIFO is empty, the state stays IDLE." is now
    explicit. "(Without ena, nothing changes.)" became "If the step enable is 0, the state, the bit counter, the
    shift register and sck_o keep their values.", because the flags still become 0 at such an edge. "bcnt
    decrements" became "decreases by one (from 0 it wraps to 7)"; the wrap is new and is not observable, since
    IDLE sets the counter to 7 and SPE = 0 sets it to 0 before it is used again. "If `bcnt` was 0" became "if
    the bit counter was 0 before the edge". "`wfre` = 1 pops the write FIFO on the next edge; `rfwe` = 1 pushes
    the current `treg` ... on the next edge" (latency wording) became the FIFO hookup: popped at each edge at
    which the pop flag is 1, pushed with the shift register's value at each edge at which the push flag is 1.
14. Transfer counter, SPIF, WCOL, interrupt (spec.md L89-92): `tcnt` became the transfer counter, with an
    explicit "otherwise it keeps its value". `tirq` became count done, `wfov` overrun, clear7 and clear6 became
    SPIF clear and WCOL clear; "SPSR write" is defined in the Wishbone section. The SPIF and WCOL formulas are
    unchanged. inta_o "a register (no reset) ... (using the values before the edge)" became "inta_o is a
    register. At each edge it becomes SPIF AND SPIE."; its reset kind is in the Reset section.
15. Overview and provenance: kept except the hint in item 1.1. The module list is gone (item 1.2).

## 3. Rules checked against the RTL

Each rule of spec_rules.md, compared line by line with simple_spi_top.v.

| Rule (rules lines) | RTL lines | Result |
|---|---|---|
| Ports, directions, widths (L12-24) | 205-220 | match |
| Registers change on the rising edge of clk_i, except asynchronous resets (L14) | 93, 103, 116, 124, 249, 269, 281, 306, 313, 329, 361, 384, 443 | match |
| Values before the edge; defined values computed per cycle (L28-32) | every register update is a non-blocking assignment in an edge-triggered block; defined values are continuous assigns: 100-101, 110, 113, 120-121, 245-246, 265-266, 278, 288-300, 303, 319-325, 381, 438, 452 | match |
| Unknown at power-up (L34) | no `initial` block or initializer in the file | match |
| SPCR 0x10, SPER 0x00 reset asynchronously and held while rst_i = 0; writes only at edges with rst_i = 1 (L40-42) | 249-255 (reset branch first, `else if (wb_wr)`) | match |
| ack_o reset asynchronously to 0 and held (L40-42) | 281-285 | match |
| FIFO pointers reset asynchronously to 0 and held (L40-42) | 93-94, 103-104; fifo `rst` = rst_i at 337, 348 | match |
| Guard bits reset on clock edges; previous value in the first reset cycle (L43-44, L102) | 124-125 (sensitivity `posedge clk` only) | match |
| Nothing else has a reset (L45) | 116-117, 269, 306, 313, 329, 361, 384, 443 (no rst_i term) | match |
| Access = cyc_i AND stb_i (L50) | 245 | match |
| ack_o becomes access AND NOT ack_o (L52) | 285 | match |
| dat_o loads the selected read value at every edge, whatever cyc_i, stb_i, we_i (L54-55) | 269-275 | match |
| Register writes at every access edge with we_i = 1, whatever ack_o: SPCR = dat_i OR 0x10, SPER = dat_i, SPSR write (L57-59) | 246, 255-262, 303 | match |
| SPDR push / pop only at access edges with ack_o = 1; adr_i = 2 does nothing else (L61-62) | 265, 278; used only at 266, 342, 351; adr 2 absent from 255-262 and 303 | match |
| Read values (L66-71) | 270-275 | match |
| SPCR fields; DWOM and MSTR have no function (L73-75) | 288-294; `dwom` (290) and `mstr` (291) are never read | match |
| SPER fields; bits 5:2 have no function (L77-78) | 297-298 (only bits 7:6 and 1:0 are read) | match |
| SPSR layout (L80-81) | 319-325 | match |
| FIFO hookup: data, push, pop, clear (L87-90) | 334-356: read FIFO din `treg`, we `rfwe`, re `rfre`; write FIFO din `dat_i`, we `wfwe`, re `wfre`; clr `~spe` for both | match |
| Four 8-bit entries; 2-bit pointers wrapping 3 to 0 (L92-93) | 63, 79-81, 100, 110, 334 (`#(8)`) | match |
| Storage written at every push, whatever SPE, rst_i, full; no other change (L95-97) | 116-117 | match |
| Write pointer rule (L98-99) | 93-98 | match |
| Read pointer rule (L100-101) | 103-108 | match |
| Guard bit priority (L102-104) | 124-131 | match |
| Empty, full, output (L106-107) | 113, 120-121 | match |
| ESPR bit order (L111) | 294, 298, 300 | match |
| N table (L113-115) | 366-377 | match |
| Divider counter: decrement if SPE = 1, not 0 and not IDLE; else N; ESPR 12-15 keeps (L117-119) | 360-378; IDLE is encoding 2'b00 (387, 400); no case item for 12-15, so no assignment in simulation (the `full_case` pragma at 365 is a comment to the simulator) | match |
| Step enable (L121) | 381 | match |
| Transfer engine parts and widths (L125-126) | 217, 228, 232, 240-241 | match |
| mosi_o = bit 7 of the shift register (L126) | 438 | match |
| SPE = 0 case (L130) | 385-393 | match |
| Flags 0 unless set (L131) | 396-397 | match |
| IDLE, including CPHA = 1 inverting the pre-edge sck_o (L133-136) | 400-411 (409 is a later non-blocking assignment, so it overrides 404) | match |
| PHASE2 (L137-138) | 413-417 | match |
| PHASE1, including the wrap from 0 to 7 (L139-143) | 419-432 (3-bit `bcnt - 3'h1`; `~|bcnt` tests the pre-edge value) | match |
| Transfer counter (L147-148) | 442-450 | match |
| Count done (L152) | 452 | match |
| Overrun (L153) | 265-266 | match |
| SPIF clear, WCOL clear (L154-155) | 303, 310, 317 | match |
| SPIF and WCOL (L157-158) | 305-317 | match |
| inta_o (L160) | 329-330 | match |

RTL items deliberately not in the spec (no observable effect): the fourth state encoding 2'b10 (RTL 434), which
returns to IDLE but is never entered (state is assigned only at 387, 408, 416, 425, 429, 434, and every reset
makes SPE = 0, which sets IDLE); the unused register `rreg` (RTL 228).

Simulation checks (Docker image rtl-env, Icarus 12, cocotb 2.1; scratch files listed in the Summary):

- A cycle model written from spec_rules.md (`model_rules.py`), run with `experiments/spec_style/model_check.py`
  on the hidden checker's stimulus (designs/oc_spi/diff.json, 4 runs of 30,000 cycles): 599,868 output values
  compared, 0 mismatches. The model reported one value as unknown (inta_o in the first compared cycle, where
  the RTL gives unknown SPIF AND SPIE = 0, so 0). Two fresh stimuli (`--salt r1`, `--salt r2`): 599,791 and
  599,747 values, 0 mismatches.
- The same model with one rule broken, on the hidden stimulus: SPCR/SPER writes taking effect during reset, 79
  mismatches; a push not stored when SPE = 0, 92; a CPHA = 1 start giving NOT CPOL instead of NOT sck_o, 333;
  register writes only at edges with ack_o = 1, 42,999; dat_o loaded only at access edges, 83,303. Guard bits
  reset asynchronously: 0 mismatches. A push not stored at edges with rst_i = 0: 0 mismatches. So the hidden
  stimulus does not exercise those two rules. For the guard bits this fits the driver: in every reset cycle it
  drives its SPCR init write (adr_i = 0, scripts/drivers.py `reset()` then `_new_transfer()`), so dat_o never
  loads SPSR at a reset edge. For the store, either no reset fell on a push-flag cycle in these runs or the
  stored byte was never read out; I did not check which.
- Directed test for those two rules (`directed_reset.py`): (A) with the read FIFO full, one reset cycle with
  adr_i = 1 loads SPSR bits 1:0 = 0b10 into dat_o (full, not empty), so the guard bit still holds 1 in the first
  reset cycle; (B) a reset in the cycle in which the push flag is 1 (write pointer 2 before the reset) stores
  the shift register (0xdc) in entry 0, and SPDR shows 0xdc after the core is enabled again. The base model
  matches the RTL on this test (1,399 values, 0 mismatches); the two broken variants each mismatch there.
- Limit: the model was written by the spec's author, who had read the RTL. It shows that the rules, as I read
  them, match the RTL; it does not show that a fresh reader reads them the same way.

## 4. Where spec.md and the RTL disagree (the RTL decides)

No statement of spec.md contradicts the RTL. Places where spec.md was implicit or loose:

1. spec.md L25 says SPCR, SPER, ack_o and the FIFO pointers are reset "immediately (asynchronously)", but not
   that they also ignore writes and their other updates while rst_i = 0. In the RTL the reset branch is taken
   at every rising edge while rst_i = 0 (RTL 249-255, 281-285, 93-98, 103-108). The hidden driver restarts its
   init writes in every reset cycle (SPCR = 0x50, then SPER = 0x00), so a reader who applies the write during
   reset predicts SPE = 1 and dat_o = 0x50 too early: 79 mismatches on the hidden stimulus. spec_rules.md
   states the hold (rules L40-42).
2. spec.md L25, "the rest of the logic is cleared through SPE = 0": loose. The divider counter is loaded with
   N, not cleared (N is 0 for the reset ESPR, RTL 365-366, so it is 0 after a reset edge); inta_o does not
   depend on SPE (RTL 329-330; it becomes SPIF AND SPIE, 0 because SPIE = 0); dat_o is not cleared, as spec.md
   says in the next sentence. Removed as a consequence (item 1.3); no behavior differs.
3. spec.md L33 "removes the oldest entry of the read FIFO" and L60 "(the oldest entry)": "oldest" is loose (a pop
   of an empty FIFO removes nothing, and after an overrun the entries are not in FIFO order); the
   parenthetical "(it advances the read pointer)" and the pointer rules match the RTL (103-108).
4. spec.md L82, "(Without ena, nothing changes.)": the pop and push flags still become 0 at such an edge (RTL
   396-397); spec.md L79 says so, so spec.md is consistent overall. spec_rules.md lists what holds.
5. spec.md L83, "`bcnt` decrements": the RTL wraps from 0 to 7 (RTL 422, 3 bits); not observable (item 2.13).
6. spec.md L46, "CPOL (clock idle level)": with SPE = 0, sck_o is 0 whatever CPOL is (RTL 392), and a CPHA = 1
   start inverts the pre-edge sck_o (RTL 409); spec.md's rules say both, only the field label is loose.
7. RTL details in neither spec, with no observable effect: `clkcnt - 11'h1` (RTL 363) uses an 11-bit constant,
   but the expression is 12 bits wide, so it is an ordinary decrement; the `full_case parallel_case` pragmas
   (RTL 270, 365, 399) do not change simulation (a synthesized netlist could treat ESPR 12 to 15 as don't-care;
   the golden is the simulated RTL).

## 5. Open questions

1. The overview keeps spec.md's function list, including "an interrupt after a programmable number of
   transfers" and "all four SPI clock modes". These describe function without numbers or timing, as
   RULES_STYLE allows; a stricter reviewer may read "after a programmable number of transfers" as a hint at
   what the transfer counter does.
2. Rule-outs of natural defaults kept as plain rules (RULES_STYLE "Keep"): "whatever cyc_i, stb_i and we_i are"
   (dat_o), "whether ack_o is 0 or 1" (register writes), "including a push into a full FIFO and edges with SPE =
   0 or rst_i = 0", "including a pop from an empty FIFO", "(whether or not the write FIFO is empty)", "at all
   times" (FIFO output, mosi_o) and "Accesses with adr_i = 2 do nothing else". A stricter cut could drop "at all
   times".
3. "(no function)" for DWOM, MSTR and SPER bits 5:2 is kept as a field description; strictly, it follows from
   no rule reading those bits.
4. SPIF and WCOL got short functional names ("interrupt flag", "write collision flag") that spec.md did not
   give. Keep or drop?
5. The spec states that power-up values are unknown but not how unknowns combine (the RTL gives inta_o = 0 after
   the first reset edge from unknown SPIF AND SPIE = 0). Under the hidden stimulus this concerns one value, which
   is 0 in the RTL; a reader who predicts 0 is right, one who predicts unknown is not compared there.
6. Neither spec gives a minimum power-up reset length. The hidden checker holds reset for 2 cycles; one reset
   edge already defines every register except the FIFO storage and, depending on adr_i, dat_o.
7. The guard-bit reset kind and the storing of a push in the first reset cycle are not exercised by the hidden
   stimulus (section 3). They are kept exact, as the task requires, and were checked by the directed test.
8. Not done in this step: the independent-reader validation of experiments/spec_style/README.md (fresh agents
   writing cycle models from spec_rules.md alone, compared with the RTL by model_check.py).

## Review

A second agent reviewed spec_rules.md adversarially against spec.md, simple_spi_top.v and diff.json. It also
used scripts/drivers.py and scripts/diff_test.py to see how the hidden checker drives the design. "review/"
below is
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_oc_spi/review/`.

### Changes to spec_rules.md

Both edits keep the line count (160), so the line references in sections 1 to 5 still hold.

1. Rules L62, "Accesses with adr_i = 2 do nothing else." became "An access with adr_i = 2 in which ack_o = 0
   neither pushes nor pops a FIFO." (ambiguity). Read literally, the old sentence contradicts two stated rules:
   ack_o rises for every access, adr_i = 2 included (rules L52, RTL 281-285), and an SPDR push into a full
   write FIFO sets WCOL (rules L153, L158, RTL 265-266, 317). A model that takes it literally (no ack_o for
   adr_i = 2 accesses) gets 173,543 mismatches on the hidden stimulus and 76,476 on the stress stimulus below.
   The new sentence keeps the rule-out the old one was there for: register writes act at both edges of a held
   access (RTL 255-262), but the edge of an SPDR access with ack_o = 0 does nothing (RTL 265, 278). That an
   access with adr_i = 2 makes no register write already follows from the address list of the register-write
   rule (RTL 257-261, 303).
2. Register map, SPDR "Write" cell: "SPDR push, at edges with ack_o = 1 only" became "SPDR push" (repetition
   with emphasis). The ack_o condition is the definition of an SPDR push (rules L61-62, RTL 265). RULES_STYLE
   removes emphasis on surprising rules and repetitions of a rule stated elsewhere.

### Correctness and completeness: no other change needed

- I re-read every rule against the RTL and agree with every row of the table in section 3.
- Every register and piece of logic that can reach an output under the hidden stimulus, with the section that
  determines it: SPCR, SPER and ack_o (asynchronous reset, held during reset: Reset, Wishbone bus); dat_o (no
  reset, loaded at every edge: Wishbone bus, register map); both FIFOs' storage (no reset), pointers
  (asynchronous), guard bits (clock edges), output and flags (FIFOs, Reset); the divider counter and step enable
  (Serial clock divider); state, bit counter, shift register, sck_o, pop and push flags, mosi_o (Transfer
  engine); transfer counter, SPIF, WCOL, inta_o and the four defined events (last section). The bus decode
  signals (RTL 245-246, 265-266, 278, 303) are the defined access, register write, SPSR write, SPDR push and pop,
  and overrun. Not needed: the unused register rreg and the unreachable state encoding 2'b10 (section 3).
- Reset corners: the first cycle of a reset is fully stated: the pointers are 0 at once, while the guard bits and
  every register without a reset keep their old values. The hidden driver drives its SPCR init write in every
  reset cycle (scripts/drivers.py, WishboneDriver.reset() then _new_transfer()), so on the hidden stimulus
  dat_o never loads SPSR or SPDR at a reset edge.
- Nothing that spec.md states was dropped without being derivable (checked sentence by sentence against
  section 1).

### Simulation (Docker image rtl-env; files in review/)

1. `rev_model.py`: my own cycle model, written from spec_rules.md. It combines unknown values as ordinary logic
   does (0 AND unknown = 0). Hidden stimulus: 599,869 values, 0 mismatches, 0 unknown. The inta_o value that the
   drafter's model left unknown resolves to 0, as in the RTL. Salts rv1 and rv2: 599,907 and 599,902 values, 0
   mismatches. I also ran a copy of the harness that counts cycles where the RTL output is X while the model
   gives a value. A test that asserts such a value would fail on golden. There were none.
2. `stress_test.py`: a broader stimulus than the hidden driver's. It has any address and any write during
   reset, transfers held 1 to 5 cycles, resets of 1 to 3 cycles at start rates 0.001 to 0.05, fill and drain
   phases that overrun the write FIFO and pop the read FIFO when empty, SPE off and on, ESPR 12 to 15 and ICNT 0
   to 3. Six seeds, 2,398,818 values: 0 mismatches, and no RTL X where the model gives a value.
3. Variants of `rev_model.py` that each change one rule. Mismatches on the hidden stimulus / on stress:
   literal "do nothing else", 173,543 / 76,476; IDLE loads the shift register only when the write FIFO is not
   empty, 8,189; a pop from an empty FIFO does not advance, 34,479; a push into a full FIFO is refused, 33,066;
   ESPR 12 to 15 reloads 0 instead of keeping its value, 2,804; guard bits reset asynchronously, 0 / 21; a push
   at an edge with rst_i = 0 is not stored, 0 / 1,507; the guard bit checks pop-clear before push-set, 0 / 0. So
   four rule-outs carry weight on the hidden stimulus and must stay: "(whether or not the write FIFO is
   empty)", "including a pop from an empty FIFO", "including a push into a full FIFO" and "keeps its value".
4. `directed_gb.py`: the guard-bit priority shows only in one sequence. A push and a pop meet while the write
   pointer is one behind the read pointer. A reset then makes the pointers equal before the guard bit is
   updated, and SPSR is read at that reset edge. The test runs both orders in lockstep with the RTL and
   triggers that reset when they diverge. Results: 6 events, and the RTL followed the spec's order each time
   (dat_o 0xC9 or 0xCA, against 0xC5 or 0xC6 for the other order). The spec model matched every output
   (198,675 values, 0 mismatches).
5. Section 3 left a point open: either no reset fell on a push-flag cycle in the hidden runs, or the stored
   byte was never read out. It is the first. An event log from `rev_model.py` shows no reset edge with the push
   flag at 1 in the 4 x 30,000 hidden cycles.

### Judgment calls left as they are

1. The overview's "an interrupt after a programmable number of transfers" and "all four SPI clock modes"
   describe function without numbers. The accepted oc_sasc_prose.md overview says more ("four per bit"). Kept.
2. The SPSR "Write" cell, "SPSR write: may clear SPIF and WCOL", gives the function in a few words and points
   to the flag rules. Kept.
3. Reset bullet 1 states the hold twice ("they keep them as long as rst_i is 0", "Their update rules below apply
   only at edges at which rst_i is 1"). It is the same rule in two forms, not a consequence. Kept, because the
   hidden stimulus punishes this rule hardest (79 mismatches, section 3).
4. PHASE2 with the step enable at 1 does not say that the bit counter and the shift register keep their values.
   No rule changes them, and I found no reading under which they would change. A global sentence, "a register
   that no rule changes at an edge keeps its value", would close this. Not added.
5. Also kept: "at all times", "(no function)", and the short names "interrupt flag" and "write collision flag".
   In this design WCOL is set by a write-FIFO overrun, not by an HC11-style write during a transfer, and the
   overrun rule says so. Also kept: the name ESPR. It is spec.md's name for {SPRE, SPR} and also the RTL wire
   name, but it names a value of programmer-visible fields, not internal state.
6. Still not done: the independent-reader validation of README.md. My model was written by a reader who had
   read the RTL.
