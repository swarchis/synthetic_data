# apb_intc: rules-only spec, draft log

Written: `designs/apb_intc/spec_rules.md`, from `designs/apb_intc/spec.md`, checked against the golden RTL
`designs/apb_intc/apb_intc.v` (all RTL line numbers below refer to it) and the hidden checker's stimulus
`designs/apb_intc/diff.json`. "L<n>" is a line of spec.md.

## 1. Statements of spec.md removed (31)

Each entry: the removed text, then the rules of spec_rules.md it follows from.

1. L5 "The design is one file with these modules: ... Their behavior together is specified below": module list
   (RULES_STYLE: module lists are not needed). "Tests use only the top-level ports" is kept.
2. L11 "their IDs are 1 to NUM_SRC": follows from "Sources are numbered 0 to NUM_SRC-1; source i has ID i + 1".
3. L12 "Priorities range from 0 to 2^PRIO_BITS - 1.": follows from PRIO_BITS being the width of each priority and
   "Priorities and THRESHOLD are unsigned".
4. L23 PENABLE "(second cycle of a transfer)": repeats the transfer definition in "APB transfers".
5. L28 PREADY "every transfer completes without wait states": follows from PREADY "Always 1".
6. L30 irq_src "may be asynchronous to PCLK": not a rule of the design but a note on how the environment may drive
   the lines, and a timing claim inside a port meaning. The design's use of `irq_src` is fully given by "Request
   lines" (the first request register takes `irq_src` at every rising edge).
7. L32 irq_id "(1 to NUM_SRC)" and "0 when irq is 0": repeat "`irq_id` is the best source's ID when `irq` is 1,
   and 0 otherwise" together with "source i has ID i + 1".
8. L38 "Because PREADY is always 1, every access cycle completes the transfer.": follows from PREADY "Always 1".
9. L46 "PRIO words beyond the last one that exists for this NUM_SRC are unmapped.": follows from the PRIO_k row
   ("Words exist for k = 0 to ceil(NUM_SRC/8) - 1") and the error condition "PADDR is not the offset of a register
   in the register map".
10. L49 "a write changes nothing, a read returns PRDATA = 0 and has no side effect": follows from "An access cycle
    with an error is neither a read nor a write", "in every other cycle PRDATA is 0", and every state change being
    tied to a write, a claim (a read of CLAIM) or the request lines.
11. L49 "(in particular, an erroring transfer never claims)": follows from "A read of CLAIM in a cycle in which
    `irq` is 1 is a claim" and "An access cycle with an error is neither a read nor a write".
12. L53 "Reset values are 0 unless stated.": repeats the reset rule ("every stored value of the design ... becomes
    0"); no other reset value is stated anywhere.
13. L57 CTRL "When 0, irq is 0 and CLAIM reads return 0.": follows from "`irq` is 1 when GEN is 1, ...; otherwise
    `irq` is 0", the CLAIM read field (`irq_id`) and "`irq_id` is ... 0 otherwise".
14. L60 PENDING "writing 0 leaves it": follows from the pending rule: only bits written with 1 meet the clear
    condition, and a flag that meets neither condition keeps its value.
15. L61 FORCE "(not an error)": follows from the error rule, now an exhaustive list ("exactly when"); a read of
    FORCE meets none of its conditions.
16. L62 THRESHOLD "only interrupts with priority strictly greater than this are reported": repeats the `irq` rule
    ("the best source's priority is greater than THRESHOLD"), stated in spec.md L94 as well.
17. L64 INSERVICE "sources claimed and not yet completed": a summary of the in-service rule (set by a claim,
    cleared by a complete). The cell now says "in-service flags".
18. L67 PRIO_k "The other bits of each 4-bit field read as 0.": follows from "Bits not listed read as 0 and ignore
    writes".
19. L67 PRIO_k "fields for sources >= NUM_SRC read as 0 and ignore writes": follows from the PRIO_k row listing
    fields only for 8k + j < NUM_SRC, and "Bits not listed read as 0 and ignore writes".
20. L71 "So a change on irq_src sampled at rising edge t is seen by the pending logic at rising edge t+2.": a
    latency; follows from "Request lines" (the first register takes `irq_src`, the second takes the first) and the
    pending rule, which uses the second register.
21. L86 "The TRIGGER value used is the one before any write in the same cycle.": follows from the global convention
    after the ports table ("Every rule below about a rising edge uses the values in the cycle that the edge ends
    ..."), which generalizes it (see 2.4).
22. L86 "Set wins over clear:": repeats the order in the pending rule ("becomes 1 if the source's set condition
    holds; otherwise it becomes 0 if its clear condition holds").
23. L86 "a level source whose line is still high stays pending after being cleared or claimed.": follows from the
    pending rule (TRIGGER bit 0 with request 1 is a set condition, and set comes before clear). RULES_STYLE gives
    this sentence as an example of a consequence to remove.
24. L92 "A source with priority 0 is never selected.": follows from the `irq` rule. The best source is reported only
    when its priority is greater than THRESHOLD, THRESHOLD is unsigned (so at least 0), and `irq_id` is 0 when `irq`
    is 0; and whenever some eligible source has a priority above 0, the best source has one too. No output depends
    on it: in the hidden checker's stimulus, 2,127 cycles had eligible sources of priority 0 only (the model built
    from spec_rules.md then takes a priority-0 best source), with 0 mismatches.
25. L97 "irq and irq_id depend only on state (registers, pending, in-service), not on the current APB inputs.":
    follows from the definitions of eligibility, best source, `irq` and `irq_id`, which use only stored values.
26. L101 "(0 if irq is 0)" after "returns irq_id": repeats "`irq_id` is ... 0 otherwise".
27. L101 "If irq is 0, the read has no side effect.": follows from "A read of CLAIM in a cycle in which `irq` is 1
    is a claim"; no other rule acts on a read.
28. L102 "Any other value is ignored (not an error).": follows from the in-service rule (a flag is cleared only when
    PWDATA equals that source's ID, and no source has ID 0 or an ID above NUM_SRC) and the exhaustive error rule.
29. L104 "While a source is in service it is not eligible, but it can still become pending.": follows from the
    eligibility rule (in-service flag 0) and the pending rule ("Pending flags are set regardless of ... in-service
    state").
30. L104 "After it is completed, it is eligible again if it is pending.": follows from the eligibility rule.
31. L108 "(GEN = 0, all priorities 0)": repeats "every stored value ... becomes 0".

## 2. Rules rephrased or restructured

1. Overview kept. Added the provenance line "The design is original, written in-house." from meta.json ("source":
   "original, written in-house"); spec.md had none, RULES_STYLE keeps one. "tests only use the top-level ports"
   became "Tests use only the top-level ports."
2. Parameters: the ID mapping "source i has ID i + 1" is stated once, in the NUM_SRC row (spec.md had the range there
   and the mapping in L95 "best source number + 1"); later rules say "ID". PRIO_BITS "Bits of priority per source"
   became "Width of each source's priority".
3. Ports: bold removed from PRESETn and "(see "Reset")" added; PENABLE parenthetical removed (1.4); PREADY "Always
   1."; PSLVERR "Error response." (the Errors section is merged into "APB transfers"); `irq_src` gains "bit i is the
   line of source i" (spec.md L53 said "Bit i refers to source i" under the register map only); `irq_id` "ID of the
   interrupt that `irq` reports".
4. Global convention added after the ports table: every rule about a rising edge uses the values before the edge,
   even when the same edge updates them. It generalizes L86 (TRIGGER) and also covers the other same-edge cases
   (a claim uses `irq_id` from before the edge; the pending rule uses the old pending flag).
5. Reset (moved before the bus section). L108 "every register, pending flag, in-service bit, and synchronizer
   flip-flop becomes 0" became "every stored value of the design (GEN, ENABLE, TRIGGER, THRESHOLD, the priorities,
   the pending flags, the in-service flags and the three request registers of each source) becomes 0, and no other
   rule applies on that edge". "APB inputs are ignored during reset" became "no other rule applies on that edge"
   plus "PRESETn does not act on PRDATA, PSLVERR, `irq` or `irq_id` directly: their definitions apply in every
   cycle" (the RTL; see 4.2). Stated as plain rules (RULES_STYLE global conventions): "Reset is synchronous." (spec.md
   said it only in the ports table); "Every other rule about rising edges describes edges with PRESETn = 1." (spec.md
   said "(outside reset)" only for the pending flags); "In the first cycle of a reset, every stored value still holds
   its value from before the reset."; "At power-up, every stored value is undefined." (new: the RTL registers have no
   initial value; the hidden checker compares only after the first reset edge).
6. APB transfers. The numbered setup/access list became one sentence, followed by "A cycle is an access cycle
   exactly when PSEL = 1 and PENABLE = 1", which makes the definition independent of the previous cycle (RTL line
   20 has no setup check; spec.md's "Access: PSEL = 1, PENABLE = 1" meant the same). "PADDR, PWRITE, and PWDATA are
   only looked at during the access cycle" became "PADDR, PWRITE and PWDATA below mean their values in the access
   cycle". The Errors section is merged in: "PSLVERR is 1 if any of these is true" became "An access cycle has an
   error exactly when at least one of these holds" plus "PSLVERR is 1 in an access cycle with an error and 0 in every
   other cycle" (spec.md L40 said 0 in any write; see 4.1). "A transfer with an error has no effect at all" became
   reads and writes defined as access cycles without an error, and "An access cycle with an error is neither a read
   nor a write". The L40 PRDATA rule became "In a read, PRDATA is the register's read value (see the register map),
   formed from the values of that cycle; in every other cycle PRDATA is 0" ("combinationally" became "formed from
   the values of that cycle"). "A write, and any side effect of a read, takes effect on the rising edge that ends
   the access cycle." is kept verbatim.
7. Register map. Cells shortened to field functions (CTRL, THRESHOLD, INSERVICE). PENDING: "Writing 1 to a bit
   clears it" moved into the clear condition of the pending rule. FORCE: "Writing 1 to bit i makes source i pending
   (a software interrupt)" became the cell "software set of pending flags", with the effect in the set condition of
   the pending rule; "Reads return 0" kept. CLAIM: the read field "bits [IDW-1:0]: `irq_id`" (from L101 "returns
   irq_id") and the write field "bits [31:0]: ID to complete" are now listed, so the general "bits not listed ...
   ignore writes" cannot be read as truncating the complete value to IDW bits. STATUS: "current irq / irq_id" lost
   "current" (the PRDATA rule says the read value is formed from the values of that cycle). PRIO_k: "source 8k+j
   uses bits [4j+PRIO_BITS-1 : 4j]" became "for each j from 0 to 7 with 8k + j < NUM_SRC: bits [4j+PRIO_BITS-1 : 4j]
   are the priority of source 8k+j". New prose rule for the RW configuration storage, which spec.md left to the RW
   access type: "A write of CTRL, ENABLE, TRIGGER, THRESHOLD or a PRIO word sets the fields of that register to the
   corresponding bits of PWDATA; otherwise they keep their values."
8. Input synchronization became "Request lines". "Each irq_src bit passes through two flip-flops before use" and
   "s_prev means the synchronized value one cycle earlier (also reset to 0)" became three request registers per
   source with their shift rule; `s` became "request" and `s_prev` "previous request". Reset values moved to the
   Reset section.
9. Pending flags. The equation `pending_next = (pending AND NOT clear) OR set` became words with the priority made
   explicit ("becomes 1 if ...; otherwise it becomes 0 if ...; otherwise it keeps its value"). The conditions are
   per source i and written in terms of reads, writes and claims ("this cycle completes a FORCE write with that bit
   set" became "the cycle is a write of FORCE and bit i of PWDATA is 1"; likewise for PENDING and CLAIM). "(outside
   reset)" moved to the Reset section. "Pending flags are set regardless of ENABLE, priority, GEN, or in-service
   state." is kept verbatim as a rule that rules out a natural default (RULES_STYLE keep list; see 5.1).
10. Selecting the interrupt. "it is pending, enabled (ENABLE bit 1), and not in service (INSERVICE bit 0)" became
    "its pending flag is 1, its ENABLE bit is 1 and its in-service flag is 0". "On a tie, the lowest-numbered source
    wins." became "when several eligible sources share the highest priority, it is the lowest-numbered of them". The
    `irq` / `irq_id` formulas became words; "In every cycle" states that both are combinational. Added "Priorities
    and THRESHOLD are unsigned." (spec.md implied it with the removed range sentence 1.3; the RTL compares unsigned
    vectors, lines 101 and 263).
11. Claim and complete. L101 "Claim (read CLAIM): returns irq_id ... If irq is 1, the read also, at the end of the
    access cycle, sets that source's INSERVICE bit and clears its pending flag." became the definition "A read of
    CLAIM in a cycle in which `irq` is 1 is a claim of the source whose ID is `irq_id`", the in-service rule (the
    flag becomes 1 on a claim), the clear condition of the pending rule, and the CLAIM read field in the register
    map. L102 "if PWDATA is between 1 and NUM_SRC, the INSERVICE bit of source PWDATA-1 is cleared" became "becomes
    0 if the cycle is a write of CLAIM whose PWDATA, taken as a 32-bit unsigned number, equals the source's ID" (the
    same set of values; "taken as a 32-bit unsigned number" pins that all 32 bits count, RTL line 218). The in-service
    flags are now state with an update rule, in prose.

## 3. Rules checked against the RTL

"read": checked line by line in the RTL. "model": a cycle model written from spec_rules.md alone matched the RTL on
every compared output (see "Verification"). "directed": a directed cocotb test on the RTL.

| spec_rules.md rule | RTL lines | Checked |
|---|---|---|
| NUM_SRC default 8, PRIO_BITS default 3 | 233-234 | read |
| IDW = clog2(NUM_SRC + 1) is the width of `irq_id` | 248, 250 | read |
| Source i has ID i + 1 | 267, 174, 210, 218-219 | read, model |
| PREADY always 1 | 26 | read, model |
| Every edge rule uses pre-edge values | 42-50, 70-78, 200-228 (nonblocking updates); 67-68, 170-175 (inputs from current values) | read, model, directed (TRIGGER write) |
| Synchronous, active-low reset; every stored value becomes 0 | 252; 43-45, 71-73, 201-207 | read, model, directed |
| No other rule on a reset edge | 46-49, 74-77, 208-227 (else branches) | read, directed (CTRL write on a reset edge ignored) |
| First reset cycle holds the old values | same lines (reset acts on the edge) | directed (ENABLE reads 0xA5 and `irq` = 1 in reset cycle 1) |
| PRESETn does not gate PRDATA, PSLVERR, `irq`, `irq_id` | 20-28 (no reset input), 263-267 | read, directed |
| Stored values undefined at power-up | no initial values: 38, 40, 63, 65, 120, 125-130 | directed (`irq`, `irq_id` are X before the first reset edge) |
| Access cycle exactly when PSEL = 1 and PENABLE = 1 | 20, 22-23 | read, model (530 cycles with PENABLE = 1, PSEL = 0), directed (no setup cycle; back-to-back access cycles) |
| PADDR, PWRITE, PWDATA of the access cycle | 22-25 | read, model |
| Error conditions | 168; 145, 151, 154-166 | read, model |
| Reads and writes only without an error | 170, 171, 28 | read, model |
| A write takes effect on the edge that ends the access cycle | 200, 209-226, 76 | read, model |
| PRDATA: read value in a read, else 0 | 28, 177-198 | read, model |
| PSLVERR: error in any access cycle, read or write | 27 | read, model (350 erroring write cycles), directed |
| CTRL bit 0 GEN | 180, 213 | read, model |
| ENABLE | 181, 214 | read, model |
| TRIGGER, 1 = rising-edge | 182, 215, 68 | read, model |
| PENDING read, W1C | 183, 173 | read, model |
| FORCE write sets; reads return 0 | 175; 178 (0x10 has no read case and is not a PRIO address) | read, model |
| THRESHOLD bits [PRIO_BITS-1:0] | 184, 216 | read, model |
| CLAIM read = `irq_id` | 185 | read, model |
| INSERVICE read-only | 186, 160-162 | read, model |
| STATUS bit 0 `irq`, bits [15:8] `irq_id` | 187-190 | read, model |
| ID constant | 146, 191 | read, directed (0x1C0D0308 at the defaults). The RTL ORs the terms; with PRIO_BITS <= 4 and NUM_SRC <= 32 they share no bits, so OR equals the sum written in the spec |
| PRIO_k layout; words for k < ceil(NUM_SRC/8); fields only for 8k + j < NUM_SRC | 145, 151-152, 192-196, 220-224 | read, model at 8 parameter settings |
| Bits not listed read 0 and ignore writes | 178, 180-196, 213-224 | read, model |
| RW configuration storage | 211-224 | read, model |
| Three request registers per source | 47-48, 75, 275-282 | read, model |
| Pending set conditions | 67-68, 175 | read, model |
| Pending clear conditions | 173-174 | read, model |
| Set before clear | 76 | read, model (64 W1C writes and 6 claims on a level source with request 1), directed |
| Pending flags set regardless of ENABLE, priority, GEN, in-service | 68 | read, model |
| Eligible | 264 | read, model |
| Best source: highest priority, lowest number on ties | 96-106 (strict >, ascending k) | read, model (145 cycles reporting a tie) |
| Priorities and THRESHOLD unsigned | 87, 90, 129-130, 258, 263 (no signed declarations) | read |
| `irq` | 263, 266 | read, model |
| `irq_id` | 267 | read, model |
| Claim | 171, 174, 209-210 | read, model (23 claims), directed (two back-to-back claims) |
| Complete: all 32 bits of PWDATA equal the ID | 217-219 | read, model (159 out-of-range completes, 53 of them with the low 4 bits in 1 to 8), directed (0x101, 0xFFFFFFF2 and 0x10 change nothing) |

## 4. Where spec.md and the RTL disagree (the RTL decides)

1. PSLVERR on writes. spec.md L40: "In every other cycle (idle, setup, or any write), PRDATA is 0 and PSLVERR is 0."
   The RTL, line 27 `assign PSLVERR = access && err;`, sets PSLVERR = 1 in the access cycle of a write with an error
   (misaligned, unmapped, or to INSERVICE, STATUS or ID); line 168 includes `wr_en && read_only`. spec.md's own Errors
   section (L44-47, "The transfer is a write to a read-only register") agrees with the RTL, so spec.md contradicts
   itself here. The hidden checker exercises it: in its stimulus (2 runs of 3000 cycles) there are 350 erroring write
   access cycles, 186 of them to read-only registers. spec_rules.md follows the RTL: "PSLVERR is 1 in an access cycle
   with an error and 0 in every other cycle." Proven in simulation (model check, 0 mismatches; directed write to
   INSERVICE).
2. APB outputs during reset. spec.md L108: "APB inputs are ignored during reset." The RTL ignores them only for
   state: every register's reset branch replaces its update (lines 43-45, 71-73, 201-207). PRDATA and PSLVERR come
   from logic without a reset (lines 20, 27-28) and from the current state (lines 177-198, 263-267), so an access
   cycle with PRESETn = 0 still shows the register's value on PRDATA and the error on PSLVERR. Directed simulation:
   a read of ENABLE in the first reset cycle returned 0xA5 (the value from before the reset) with `irq` = 1, a read of
   ID in the second reset cycle returned 0x1C0D0308, and a write to INSERVICE and a misaligned read during reset gave
   PSLVERR = 1; a write of CTRL on a reset edge did not take effect. The hidden checker cannot reach this: its APB
   driver is reset in every reset cycle (scripts/diff_test.py lines 127-130; scripts/drivers.py lines 138-156), so
   no access cycle ever has PRESETn = 0. spec_rules.md states the RTL behavior.

No other disagreement was found; every other rule of spec.md matches the RTL (section 3).

## 5. Open questions

1. Rule-out sentences. "Pending flags are set regardless of ENABLE, priority, GEN, or in-service state." is kept as a
   rule that rules out a natural default (an enable-gated pending flag), as RULES_STYLE keeps "a write into a full
   FIFO is carried out anyway", although the exhaustive set conditions already determine it. The two "(not an error)"
   notes (FORCE reads, out-of-range completes) were removed because the error rule is now an exhaustive "exactly
   when" list. If reviewers count "not an error" as a natural-default rule-out too, they can return as plain
   sentences; no behavior changes either way.
2. Two rules go beyond the hidden checker's stimulus and were sharpened to match the RTL: "A cycle is an access cycle
   exactly when PSEL = 1 and PENABLE = 1" (no setup check) and "PRESETn does not act on PRDATA, PSLVERR, `irq` or
   `irq_id` directly". Both are true RTL rules; keep them, or drop the second as untested by the checker?
3. "At power-up, every stored value is undefined." is new (spec.md is silent). The hidden checker compares only after
   the first reset edge. Keep?
4. Provenance: spec.md had no provenance line; I used meta.json's "original, written in-house" and left out its
   license field ("owned by rtl-env founders"). Confirm the wording.
5. Removal 1.24 ("A source with priority 0 is never selected") is behavior-neutral but changes which source a
   literal reader calls "best" in cycles where `irq` is 0 anyway. Confirm it should stay out.
6. Reset values live only in the Reset section (all stored values become 0), not in a register-map column; spec.md
   had no column either.
7. The model used for verification was written by me, the author of the spec, not by an independent reader. The
   independent-reader check of the spec-validation method is still to do.

## Verification

Scratch files (not in the repository):
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_apb_intc/`
(`model_rules.py`, `model_cov.py`, `check_params.py`, `directed/test_directed.py`).

- Cycle model written from spec_rules.md alone (`model_rules.py`, MODEL_INTERFACE.md), compared with the RTL by
  `experiments/spec_style/model_check.py` on the hidden checker's stimulus at the defaults: 6,000 cycles, 29,990
  values, 0 mismatches. Fresh stimulus (salts s1, s2, s3; 6 runs of 8,000 cycles each): 239,970 values each, 0
  mismatches.
- Same harness at other parameters (`check_params.py`; 4 runs of 6,000 cycles, 119,980 values each): NUM_SRC/PRIO_BITS
  = 4/2, 8/3, 16/3, 12/4, 2/1, 32/4, 7/2, all 0 mismatches. With PRIO_2 to PRIO_5 and 0xFC added to the address mix:
  32/4, 20/2, 12/4, all 0 mismatches.
- What the hidden stimulus reaches (counts from `model_cov.py`, 2 runs of 3,000 cycles): `irq` = 1 in 471 cycles; 23
  claims (6 on a level source with request 1); 196 CLAIM reads with `irq` = 0; completes: 6 that cleared a flag, 57 in
  range on a flag already 0, 159 out of range; 362 edge-triggered sets; 206 erroring reads; 350 erroring writes (186
  to read-only registers); 530 cycles with PENABLE = 1 and PSEL = 0; 145 cycles reporting a priority tie; 77 TRIGGER
  writes that change the mode of a source whose request is 1; 64 W1C writes on a level source with request 1; 2,127
  cycles whose eligible sources all had priority 0. Not reached: an access cycle during reset, and `irq` = 1 in the
  first cycle of a reset (both covered by the directed tests).
- Directed cocotb tests on the RTL (`directed/test_directed.py`), 3 of 3 pass: access cycles during reset (4.2);
  power-up `irq` = X; access cycles without a setup cycle and back to back (two claims in a row); completes with
  0x101, 0xFFFFFFF2 and 0x10 change nothing, a complete with 1 clears source 0; PENABLE = 1 with PSEL = 0 writes
  nothing; a TRIGGER write uses the old mode on its own edge; W1C on a level source with request 1 leaves it pending.

## Review

Second agent, 2026-11-07. Read RULES_STYLE.md, oc_sasc_prose.md, spec_rules.md, spec.md, the RTL, diff.json,
configs.json, scripts/diffcheck.py, scripts/diff_test.py and scripts/drivers.py; checked every rule of spec_rules.md
against the RTL line by line; simulated. "SR<n>" is a line of spec_rules.md; RTL line numbers as above. Scratch files:
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_apb_intc/review/`.

### R1. Changes made to spec_rules.md (1)

1. Overview, SR5: "reading CLAIM takes ownership of the best interrupt" became "reading CLAIM takes ownership of the
   interrupt that `irq` reports". "Best source" is a defined term (SR113), and after removal 1.24 a best source also
   exists in cycles with `irq` = 0 (GEN = 0, best priority not above THRESHOLD, or priority 0). In those cycles the old
   sentence, read literally, makes a CLAIM read take the best source. That contradicts the claim rule (SR121) and the
   RTL: a claim needs `irq` = 1 (line 171), and only a claim sets an in-service flag or clears a pending flag on a read
   (lines 173-174, 209-210). The hidden checker reaches it: on its exact stimulus (R2) there are 114 / 169 / 176 / 134
   CLAIM reads with `irq` = 0 while a best source exists (n4p2 / n8p3 / n16p3 / n12p4), and a model that claims the
   best source on those reads (otherwise the drafter's model) mismatches the RTL 234 / 583 / 835 / 680 times (PRDATA,
   `irq`, `irq_id`). Directed on the RTL (`directed/test_review.py`): source 0 pending, enabled, priority 5; a CLAIM
   read with GEN = 0, and again with GEN = 1 and THRESHOLD = 5, returns 0 and leaves INSERVICE = 0 and PENDING = 1;
   with THRESHOLD = 4 the read returns 1, then INSERVICE = 1 and PENDING = 0. The new wording adds no rule: it is the
   phrase of the `irq_id` port row (SR34) and matches SR121.

Nothing else was changed. Every other rule matches the RTL (section 3, rechecked line by line), and I found no other
sentence that two careful readers could implement differently, no derivable consequence, no RTL identifier and no
next-state table.

### R2. The hidden checker's exact stimulus

The runs in "Verification" used model_check.py, which does not reproduce the hidden checker's stimulus for this seed.
scripts/diffcheck.py runs every config of designs/apb_intc/configs.json (n4p2, n8p3, n16p3, n12p4), and
scripts/diff_test.py line 82 seeds the random generator with the config's parameters; experiments/spec_style/
model_test.py line 98 always seeds it with `{}`, which the hidden checker uses only for seeds without configs.json.
Same drivers and probabilities, different cycles. I reran with a copy of model_test.py whose only change is that seed
(`model_test_exact.py`, one run per config by `run_exact.py`):

- The drafter's model (`../model_rules.py`, written from spec_rules.md): 0 mismatches at all four configs (29,990
  values each). Fresh stimulus with the same seeding (salts r1, r2, r3; 4 runs of 8,000 cycles per config): 159,980
  values per config and salt, 0 mismatches. Change R1.1 touches no rule this model uses.
- 4.1 confirmed: a model with spec.md L40's reading (PSLVERR = 0 in every write cycle) mismatches on PSLVERR 389 / 386
  / 331 / 361 times, once per erroring write access cycle (207 / 206 / 194 / 212 of them to INSERVICE, STATUS or ID).
  The log's 350 / 186 are counts of the `{}`-seeded stimulus.
- 4.2 confirmed unreachable: no access cycle has PRESETn = 0 at any config.
- Correction to "Verification" ("Not reached: ... `irq` = 1 in the first cycle of a reset"): it is reached. In
  compared cycles, `irq` = 1 in the first cycle of a reset 4 times at n16p3 and 2 times at n12p4, and a model that
  forces `irq` and `irq_id` to 0 while PRESETn = 0 mismatches there (12 values). So SR44 and SR45 are checked by the
  hidden checker for `irq` and `irq_id`; only the PRDATA and PSLVERR part of SR45 is unreachable.
- Other corners in the stimulus (n4p2 / n8p3 / n16p3 / n12p4): random resets after the start 16 / 9 / 10 / 9, each
  beginning with nonzero stored state; PSEL = 0 with PENABLE = 1 in 543 / 485 / 528 / 500 cycles; reported priority
  ties 79 / 113 / 130 / 135; cycles whose eligible sources all have priority 0: 2,290 / 2,069 / 2,193 / 1,438;
  THRESHOLD all ones in 1,043 / 826 / 495 / 700 cycles; accesses to 0x44 with an error 69 / 89 / 0 / 0, without one
  0 / 0 / 90 / 94; `irq_id` above 8 in 0 / 0 / 252 / 166 cycles; claims 15 / 20 / 26 / 20; completes that clear a flag
  5 / 12 / 9 / 8, in range on a flag already 0: 44 / 58 / 65 / 69, out of range 215 / 166 / 150 / 160.
- The drafter's three directed tests, rerun: 3 of 3 pass.

### R3. Completeness: RTL state and logic that reach an output

- `meta`, `q` (lines 38-50) and `src_prev` (65, 75): the three request registers (SR90-92); "request" is the second,
  "previous request" the third.
- `pending` (63, 76): SR96-108.
- `gen`, `enable`, `trigger`, `threshold`, `prio_flat` (125-130, 213-216, 220-224): register map (SR72-82), SR84-86.
- `in_service` (128, 209-210, 217-219): SR121-125.
- All ten are reset synchronously to 0 (lines 43-45, 71-73, 201-207) and have no initial value: SR41-46. No storage
  is left without a reset.
- `access`, `wr_en`, `rd_en` (20-23): SR50-61. `err` with `mapped`, `read_only`, `is_prio` (145, 151, 154-168):
  SR54-57 and the PRIO_k row. PREADY, PSLVERR, PRDATA (26-28): ports table and SR63-64. `rdata` (177-198): register
  map read values. `do_write`, `claim`, `clear_mask`, `force_mask` (170-175): reads, writes, claims, set and clear
  conditions. `rise`, `set` (67-68): SR99-102. Priority select (96-106), `eligible` (264), `irq` (263, 266), `irq_id`
  (267): SR112-117.
- Task checklist: the first reset cycle (SR44-45); unusual values (THRESHOLD all ones, priority 0, PWDATA 0 or all
  ones to CLAIM, FORCE all ones) follow from SR99-106, SR113-117 and SR123-125; simultaneous events: set before clear
  (SR96), a TRIGGER write on the edge it takes effect (SR36-37), a write on a reset edge (SR43); a claim and a write
  never share a cycle (one access cycle, one PWRITE). Each of the 31 removals in section 1 follows from the rules it
  cites or changes no output; I agree with all of them.

### R4. Open questions of section 5

1. No change: the error rule is exhaustive ("exactly when"), so FORCE reads and out-of-range completes are not errors
   without the notes; FORCE keeps "Reads return 0."
2. Keep both. SR51 is RTL line 20; SR45 is checked by the hidden checker for `irq` and `irq_id` (R2).
3. Keep: the RTL registers have no initial value (directed: `irq`, `irq_id` are X before the first reset edge), and
   RULES_STYLE keeps undefined values.
4. Leaving the license out matches oc_sasc_prose.md, which states none. Left to the owner.
5. Keep it out. After R1.1, "best" appears only in SR113-117, where `irq` = 1 needs the best priority to be above
   THRESHOLD, so a priority-0 best source never reaches an output.
6. No change.
7. Still open: no independent reader (spec only, no RTL) has written a model; every model so far, mine included,
   comes from an agent that read the RTL.

### R5. Judgment calls left unchanged

- SR55 "PADDR is not a multiple of 4" is implied by SR56 if "offset" means the exact register address, but it is what
  rules out a byte-lane reading (0x41 as a byte of PRIO_0), and RTL line 168 has it as its own term. Kept.
- SR41 "Reset is synchronous." repeats the port table; SR50 "A transfer is a setup cycle ..." describes the master's
  protocol; "and any side effect of a read" (SR60) repeats SR96-106 and SR123-125. None states a consequence a reader
  would otherwise have to derive. Kept.
- SR108 "Pending flags are set regardless of ..." follows from the exhaustive set conditions but rules out an
  enable-gated pending flag, a natural default (RULES_STYLE keep list). Kept.

### R6. Not fixed (outside this task's files)

experiments/spec_style/model_check.py says its stimulus is the hidden checker's "exactly ... (at default
parameters)". For a seed with configs.json (apb_intc) the hidden checker never uses that stimulus (R2). Exact
reproduction needs the config's parameters in the seed and one run per config, as `run_exact.py` does.
