# ef_gpio8: rules-only spec, draft log

Source spec: `designs/ef_gpio8/spec.md` (cited as "spec.md Lnn"). New spec: `designs/ef_gpio8/spec_rules.md` (cited
as "rules Lnn"). Golden RTL: `designs/ef_gpio8/EF_GPIO8_APB.v` (cited as "RTL Lnn"). Stimulus: `designs/ef_gpio8/diff.json`
with `scripts/drivers.py` and `scripts/diff_test.py`.

## What this step did

1. Read `experiments/spec_style/RULES_STYLE.md`, the oc_sasc worked example (`designs/oc_sasc/spec.md` and
   `experiments/spec_style/oc_sasc_prose.md`), spec.md, the RTL, diff.json, and the stimulus code (`scripts/drivers.py`,
   `scripts/diff_test.py`, `scripts/diffcheck.py`) to see what the hidden checker drives.
2. Wrote `designs/ef_gpio8/spec_rules.md`: same behavior as spec.md, rules only. 18 statements of spec.md removed
   (section 1), the remaining rules rephrased or restructured (section 2).
3. Checked every rule against the RTL line by line (section 3).
4. Simulation self-check (scratch files only, under
   `/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_ef_gpio8/`;
   repository mounted read-only in Docker): wrote a cycle model from spec_rules.md alone (`model_rules.py`, unknown
   values tracked as unknown) and ran it with `experiments/spec_style/model_check.py` on the hidden checker's stimulus.
   Results in section 3.2. 13 deliberately broken copies of the model (one rule changed each) were all caught.
5. Found a harness limitation of `model_check.py` that matters for ef_gpio8 (section 5, O1) and proved it with a probe.

No file other than the two named outputs was written in the repository.

## 1. Statements of spec.md removed (18)

Each entry: the removed text, why, and the stated rules (rules lines) it follows from.

| # | spec.md | Removed text | Kind | Follows from |
|---|---|---|---|---|
| 1 | L5 | "The file contains these modules: `EF_GPIO8_APB` (...), `EF_GPIO8` (...), `ef_util_sync` (...), `ef_util_ped` (...), `ef_util_ned` (...), and `ef_util_gating_cell` (clock gate)." | module list with RTL identifiers (RULES_STYLE: module lists are not needed) | not a rule; the ports table (rules L9-21) is the interface |
| 2 | L18 | IRQ row: "Interrupt: OR of the masked interrupt status bits." | repetition of spec.md L70 "IRQ = OR of the 32 MIS bits" | rules L74 (row now says "Interrupt request (see "Interrupts")") |
| 3 | L23 | "`io_out` and `io_oe` are driven combinationally from their registers." | repetition | rules L20-21 ("the current value of DATAO", "the current value of DIR") |
| 4 | L23 | "They do not depend on `io_in`" | consequence | rules L20-21 (io_out is DATAO, io_oe is DIR), L33 (DATAO and DIR change only when written), L27 (reset) |
| 5 | L23 | "the block never loops its outputs back to its inputs." | repetition of the first half of the same sentence, which is kept as a rule | rules L52 ("DIR and DATAO do not affect the input path.") |
| 6 | L28 | "including IC" (in "Any address not listed as readable below, including IC, returns `0xDEADBEEF`") | repetition | rules L35 (only R and RW offsets read a register) and L47 (IC access is W) |
| 7 | L35 | DATAO row: "drives `io_out`" | repetition | rules L20 |
| 8 | L36 | DIR row: "drives `io_oe`" | repetition | rules L21 |
| 9 | L40 | IC row: "(not readable: reads return 0xDEADBEEF)" | repetition | rules L35 and L47 |
| 10 | L41 | GCLK row: "In this build the clock gate is a plain wire (no gating macro is defined), so" | explanation of a rule (a "so" clause) | the rule itself is kept: rules L48 ("the clock is never gated: GCLK is only stored and read back") |
| 11 | L47 | "so a value present on `io_in[i]` at rising edge t appears at the synchronizer output on rising edge t+1 (that is, it is sampled at edge t and seen after edge t+1)." | latency | rules L52 (first flop takes io_in[i], second flop takes the first, on every rising edge) and L23 (rules use the values before the edge) |
| 12 | L53 | "So `pe[i]` (or `ne[i]`) is high for exactly one cycle after `s[i]` changes." | consequence | rules L54 (previous-value flop takes the synchronized input on every rising edge), L56-57 (flag definitions), L23 |
| 13 | L55 | "until the inputs have been clocked through them (two rising edges for `s`, three for the edge detectors)" | consequence (timing of definedness) | rules L29 (undefined at power-up; update on every rising edge, reset included) and L52, L54 (chain io_in -> first flop -> second flop -> previous-value flop) |
| 14 | L68 | "Because bits 0-15 are levels, once `s[i]` is defined one of bits i and 8+i sets on every rising edge." | consequence ("Because"), and not exact (section 4, D1) | rules L65-66 (complementary conditions), L72 (RIS rule), L27 (reset) |
| 15 | L70 | "and clears on the edge after a write of 1 to that IC bit" | latency | rules L70 (IC takes the written value at the write edge), L72 (a RIS bit becomes 0 when its IC bit is 1), L23 (IC value before the edge) |
| 16 | L70 | "A bit whose condition is still true sets again on the next edge after IC returns to 0." | consequence | rules L70, L72 |
| 17 | L70 | "RIS bits are sticky otherwise: they stay 1 after the condition goes away." | consequence (RULES_STYLE names this exact kind of corner case) | rules L72 ("otherwise it keeps its value") |
| 18 | L70 | "MIS = RIS AND IM;" | repetition | rules L45 (register map: "RIS AND IM, bit by bit") |

Also removed, not counted as statements: the bold emphasis on "asynchronous" (L12) and "no reset" (L55), the bold
"Writes:" / "Reads:" labels (L27-28), and the "(pin high, a level)", "(pin low, a level)" labels in the RIS table
(L63-64; "a level" only served statement 14). The names `s[i]`, `pe[i]`, `ne[i]` were replaced by descriptive names.

## 2. Rules rephrased or restructured

| # | spec.md | Now (rules) | Change |
|---|---|---|---|
| P1 | L3 "32 interrupt sources per block" | L3 "32 interrupt sources" | wording only |
| P2 | L5 provenance, "Tests use only the top-level ports." | L5 | kept; module list dropped (removed 1) |
| P3 | L12 "Reset, active low, **asynchronous**: every register with a reset clears immediately when PRESETn falls." | L12 (table: "Reset, active low (see "Reset")") and L27 | rule moved to a Reset section and made exact: the six registers are reset to 0 as soon as PRESETn goes to 0, stay 0 while it is 0, and follow their update rules only at rising edges ending a cycle with PRESETn = 1 (the active-low asynchronous reset as written in the RTL; spec.md left "held while low" implicit) |
| P4 | L14 "upper bits are ignored" | L14 "bits [31:16] are ignored" | exact bit range |
| P5 | L20-21 "always equal to the DATAO register" / "DIR register" | L20-21 "the current value of DATAO" / "DIR" | wording; "(1 = the pin drives io_out)" kept |
| P6 | (implicit) rising edge stated per rule (L27, L49, L70) | L23 first sentence | one global convention: every register and flop changes only on rising edges of PCLK, except when reset clears it |
| P7 | (implicit) pre-edge values (L47 "sampled at edge t and seen after edge t+1", L70 "while IC's bit is 1, clearing wins") | L23 second sentence | convention made explicit (RULES_STYLE "Global conventions"); wording taken from oc_sasc_prose.md |
| P8 | L23 "`io_in` is read the same way whatever DIR says" | L52 "DIR and DATAO do not affect the input path." | kept as a plain rule that rules out a natural assumption (a GPIO reading back its own output); DATAO named because spec.md's second half ("never loops its outputs back", outputs = DATAO and DIR) covered it |
| P9 | L27 "a write happens on the rising edge of a cycle with PSEL = 1, PENABLE = 1, PWRITE = 1" | L33 "at every rising edge that ends a cycle in which PSEL, PENABLE and PWRITE are all 1" | "every" makes clear that each such cycle is a write (no setup-phase tracking in the RTL); reset gating is in L27 |
| P10 | L27 "The register selected by PADDR[15:0] takes the low bits of PWDATA (as wide as the register)." | L33 "If PADDR[15:0] equals the offset of a register whose access is W or RW, that register takes the low bits of PWDATA, as many bits as its width." | exact 16-bit match made explicit (misaligned and near-miss addresses select nothing unless they equal an offset) |
| P11 | L27 "Writes to unmapped addresses and to read-only registers do nothing." | L33 "A write to any other address (the offset of a register whose access is R, or an address not in the register map) has no effect." | wording; kept as a rule (rules out write-1-to-clear on RIS) |
| P12 | L27 "There is no error response." | L33 | verbatim |
| P13 | (implicit in "RW") | L33 "DATAO, DIR, IM and GCLK keep their values at every rising edge that does not write them." | hold rule made explicit (RULES_STYLE: exact update rule on each edge) |
| P14 | L28 "PRDATA is combinational and depends only on PADDR[15:0], in every cycle (not only during a read transfer)." | L35 "PRDATA is combinational and is driven in every cycle, whatever the values of PSEL, PENABLE and PWRITE." | the parenthetical rewritten as a plain rule; "depends only on PADDR" was loose (PRDATA also depends on register values), now the selection by PADDR[15:0] is in the next sentence |
| P15 | L28 "It shows the selected register's value, zero-extended to 32 bits. Any address not listed as readable below ... returns `0xDEADBEEF`." | L35 | "readable" defined as access R or RW; otherwise kept |
| P16 | L34-41 register map | L39-48 | Reset column added (from spec.md L43 and L55): 0 for DATAO, DIR, IM, RIS, IC, GCLK; "no reset" for DATAI; "combinational" for MIS. DATAI meaning now carries the bit mapping (from spec.md L47 "DATAI shows `s`"). IC meaning: "Interrupt clear (see "Interrupts")". |
| P17 | L41 "GCLK is stored and read back but has no effect: the logic is always clocked." | L48 "Clock-gate enable, but the clock is never gated: GCLK is only stored and read back." | wording; kept as a rule that rules out the natural assumption (GCLK = 0 stops the clock) |
| P18 | L43 "All registers reset to 0." | L27 and the Reset column | restructured per register (see section 4, D2) |
| P19 | L47 "Each pin input passes through a two-flop synchronizer clocked by PCLK" | L52 "On every rising edge, the first flop takes io_in[i] and the second flop takes the first flop's value." | structure stated as an update rule |
| P20 | L47 "Call the synchronizer output `s[i]`. DATAI shows `s`." | L52 "The second flop's value is pin i's synchronized input." and L41 | descriptive name instead of `s[i]` |
| P21 | L49-51 "an edge detector keeps the previous value of `s[i]` (updated on every rising edge): `pe[i]` = `s[i]` AND NOT previous `s[i]`; `ne[i]` = NOT `s[i]` AND previous `s[i]`" | L54-57 | in words with descriptive names (previous-value flop, rising-edge flag, falling-edge flag). The RTL keeps two identical previous-value flops per pin (one in `ef_util_ped`, one in `ef_util_ned`); described as one, which is observably the same (same input, same clock, no reset) |
| P22 | L55 "The synchronizer and edge-detector flops have **no reset**. Their values are undefined ...; reset does not change them." | L29 "The flops of the input path ... have no reset: PRESETn does not affect them, and they update on every rising edge, during reset too. Their values at power-up are undefined." | moved to the Reset section (RULES_STYLE: storage that is never reset is a global convention); "reset does not change them" made explicit as "update ... during reset too" |
| P23 | L59-66 RIS table | L61-68 | conditions in words with the descriptive names; still an encoding table |
| P24 | L70 "IC holds the written value for one cycle, then returns to 0" | L70 "IC is written like the other registers (see "Bus access"); at every rising edge that does not write it, it becomes 0." | the only place spec.md stated the self-clearing; rephrased as the update rule, the "one cycle" duration dropped (consequence) |
| P25 | L70 "Each RIS bit sets on any rising edge where its condition is 1, and ... while IC's bit is 1, clearing wins over setting." | L72 "At each rising edge, each RIS bit becomes 0 if the same bit of IC is 1; otherwise it becomes 1 if its condition is 1; otherwise it keeps its value." | one update rule with explicit priority and the hold case |
| P26 | L70 "IRQ = OR of the 32 MIS bits." | L74 "IRQ is combinational: 1 when any bit of MIS is 1, and 0 otherwise." | wording |

## 3. Rules checked against the RTL

### 3.1 Line by line

| # | Rule (rules line) | RTL lines | Result |
|---|---|---|---|
| C1 | Ports: names, directions, widths (L9-21) | 234-249 | match; there is no PSLVERR port |
| C2 | Only PADDR[15:0] decoded, exact match (L14, L33, L35) | 322, 328, 333, 342, 345, 561-567 (every use is `PADDR[16-1:0] == offset`) | match |
| C3 | PREADY always 1 (L17) | 570 | match |
| C4 | io_out is DATAO, io_oe is DIR, combinational (L20-21) | 319, 325, 166-167, 556-557 | match |
| C5 | Everything changes on PCLK rising edges (L23) | APB registers: 320, 326, 331, 340, 343, 382 (`posedge PCLK`). Input path: 36, 49, 60 (`posedge clk`), with `clk` = `clk_g` (271, 518) = output of the gating cell (263-269), which is `assign clk_o = clk;` (90) because neither `CLKG_SKY130_HD` nor `CLKG_GENERIC` is defined (75, 87; the file defines neither, and `scripts/sim.py` passes only `-P` parameter overrides) | match |
| C6 | Rules use pre-edge values (L23) | all sequential assignments are nonblocking: 37, 50, 61, 321-322, 327-328, 332-333, 341-342, 344-346, 383-511. The input-path flops are clocked through the gating-cell wire; the simulation check (3.2) shows RIS samples their pre-edge values | match |
| C7 | Asynchronous reset to 0 of DATAO, DIR, IM, IC, RIS, GCLK; held while PRESETn = 0; normal updates only at edges ending a cycle with PRESETn = 1 (L27) | 320-321, 326-327, 331-332, 340-341, 343-344, 382-383 (`always @(posedge PCLK or negedge PRESETn) if (~PRESETn) ... <= 0; else ...`) | match |
| C8 | Input-path flops have no reset and keep updating during reset (L29) | 36-37, 49-50, 60-61 (no reset term). `rst_n` reaches EF_GPIO8 (116, 272, 519) but is never used there; the gating cell's `rst_n` (71) is unconnected and unused | match |
| C9 | Write at every edge ending a cycle with PSEL = PENABLE = PWRITE = 1 (L33) | 274-275 (`apb_valid = PSEL & PENABLE`, `apb_we = PWRITE & apb_valid`); no state tracks the setup phase | match |
| C10 | W/RW register takes the low bits of PWDATA, as many as its width (L33) | DATAO 322 (`PWDATA[7:0]`), DIR 328 (`[7:0]`), GCLK 333 (`[0:0]`), IM 342 (`[31:0]`), IC 345 (`[31:0]`) | match |
| C11 | Writes to R offsets or unmapped addresses have no effect (L33) | DATAI is a wire (315-316), MIS is a wire (339), RIS's block has no `apb_we` term (382-513); no other write decode exists | match |
| C12 | No error response (L33) | no PSLVERR (234-249) | match |
| C13 | DATAO, DIR, IM, GCLK hold when not written (L33) | 320-322, 326-328, 331-333, 340-342 (no final `else`) | match |
| C14 | PRDATA combinational in every cycle, independent of PSEL, PENABLE, PWRITE (L35) | 560-568 (continuous assign of PADDR[15:0] and register values only); `apb_re` (276) is never used | match |
| C15 | Readable offsets show the register zero-extended; every other address reads 0xDEADBEEF (L35) | 561-568; offsets 251-257, 330. The 8-bit (DATAI, DATAO, DIR) and 1-bit (GCLK) operands of the 32-bit conditional are unsigned, so zero-extended. 0xFF0C (IC) is not in the mux, so reads 0xDEADBEEF | match |
| C16 | Offsets and widths (L39-48) | offsets 251-257, 330; widths 315 (DATAI 8), 318 (DATAO 8), 324 (DIR 8), 259 (GCLK 1), 335-337 (IM, IC, RIS 32), 339 (MIS 32) | match |
| C17 | MIS = RIS AND IM, bit by bit (L45) | 339 | match |
| C18 | GCLK stored and read back only; clock never gated (L48) | store 331-333, read 567; its only other use is the gating cell's `clk_en` (262, 267), unused in the active branch (89-90) | match |
| C19 | Two-flop synchronizer per pin; first flop takes io_in[i], second takes the first; synchronized input = second (L52) | 28 (`NUM_STAGES = 2`, not overridden at 163), 34-39 (`sync <= {sync[0], in}`, `out = sync[1]`), 163 (one instance per bit of io_in) | match |
| C20 | DATAI bit i = pin i's synchronized input (L41) | 163, 165, 316, 561 | match |
| C21 | DIR and DATAO do not affect the input path (L52) | 163 (synchronizer input is `io_in` only); DATAO/DIR drive only `io_out`/`io_oe` (319, 325, 166-167) | match |
| C22 | Previous-value flop takes the synchronized input on every edge (L54) | 48-50 (in `ef_util_ped`) and 59-61 (in `ef_util_ned`), instances 187-203 with `in = sync_io_in[i]`: two identical copies per pin | match |
| C23 | Rising flag = synchronized AND NOT previous; falling flag = NOT synchronized AND previous (L56-57) | 51, 62 | match |
| C24 | RIS condition table (L63-68) | 169-176 (`pinN_hi = sync == 1`), 178-185 (`pinN_lo = sync == 0`), 187-203 (pe, ne), 348-379 (renaming), 385-512 (bit n uses P(n)HI for n = 0-7, P(n-8)LO for 8-15, P(n-16)PE for 16-23, P(n-24)NE for 24-31) | match |
| C25 | IC takes PWDATA on a write to it, else 0 (L70) | 343-346 | match |
| C26 | RIS: IC bit 1 gives 0, else condition 1 gives 1, else hold (L72) | 386-387, 390-391, ..., 510-511 (`if (IC_REG[n]) RIS_REG[n] <= 1'b0; else if (cond == 1'b1) RIS_REG[n] <= 1'b1;`, no `else`) | match |
| C27 | IRQ = OR of MIS (L74) | 515 | match |

Not used and not described: the `PED`/`NED` macros (24-25, never invoked), `apb_re` (276), `rst_n` (116, 272), the
`PRINT_LICENSE` and `USE_POWER_PINS` blocks.

### 3.2 Simulation self-check

Command (repository read-only, scratch directory mounted at /scratch):

    docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 -v "$(pwd)":/work:ro -v <scratch>:/scratch -w /work \
        rtl-env python3 experiments/spec_style/model_check.py ef_gpio8 /scratch/<model>.py [--runs 1] [--salt S]

| Model | Stimulus | Values compared | Mismatches | Model-unknown |
|---|---|---|---|---|
| `model_rules.py` (from spec_rules.md) | 6 fresh single-run simulations (`--runs 1`, salts a1, b2, c3, d4, e5, f6) | 179,854 | 0 | 6 to 32 PRDATA (+16 IRQ in one) per run |
| `model_rules.py` | default hidden-checker settings (6 runs x 6000 cycles, one simulation) | 179,948 | 57, all PRDATA: none in run 0, 12/7/7/16/15 in runs 1-5, all within cycles 7 to 83 of their run | 22 PRDATA |
| `model_rules_hidden_edge_zero.py` (same model, plus the harness edge of O1 at each run start, io_in = 0) | default settings | 179,948 | 0 | 22 PRDATA |
| same | salts s1, s2, s3 (6 runs each) | 539,884 | 0 | 4 to 17 PRDATA |
| `model_rules_hidden_edge_old.py` (harness edge with io_in = previous value) | default settings | 179,948 | 57 | 22 |

The 57 mismatches are the harness effect described in O1, not a spec defect: they vanish exactly when the model is
given the one rising edge that `model_test.py` produces, but never reports, at the start of each run after the first.
Model-unknown values come from the power-up rule (rules L29): the model does not know the input-path flops until
three of its edges have passed, so a few RIS bits stay unknown until they are set or cleared.

Each of these one-rule changes to the model was detected on the default stimulus (with the O1 edge):

| Changed rule | Mismatches |
|---|---|
| set wins over clear in RIS | 683 |
| IC written in a cycle clears RIS at the same edge | 195 |
| IC not self-clearing | 10,101 |
| RIS is write-1-to-clear | 4,483 |
| IC readable (returns IC instead of 0xDEADBEEF) | 3,059 |
| one-flop synchronizer | 2,554 |
| previous-value flop fed from the first synchronizer flop | 13,121 |
| RIS conditions use post-edge values | 1,147 |
| input-path flops cleared by reset | 356 |
| DIR = 1 loops DATAO back into the input path | 9,759 |
| GCLK = 0 stops the input path | 4,098 |
| PRDATA only during read transfers (0 otherwise) | 28,072 |
| PADDR[31:16] decoded | 5,018 |

So every rule kept to rule out a natural assumption (L33 write effects, L35 PRDATA in every cycle, L48 GCLK, L52
DIR/DATAO, L14 upper address bits, L29 no reset on the input path) is observable under the hidden checker's stimulus.

### 3.3 Stimulus coverage

What diff.json can drive, and the rule that decides it: idle cycles with PSEL = 0 and random PENABLE, PWRITE, PADDR,
PWDATA (L33 write condition; L35 PRDATA in every cycle); setup cycles (L33); misaligned offsets +1..3 and near-miss
addresses with one bit of [15:2] flipped (L33, L35 exact match); aliases in PADDR[31:16] (L14); random 16-bit
addresses and the unmapped 0x000C and 0xFF14 (L33, L35 0xDEADBEEF); writes to DATAI, MIS, RIS (L33); reads of IC
(L35); IC data lists (L70, L72); IM data lists (L44, L45, L74); GCLK writes of 0 and 1 (L48); random resets of 1 or 2
cycles at any time (L27, L29); io_in bit toggles (L52-57, L63-68); the init writes after every reset (ordinary writes).

## 4. Places where spec.md and the RTL seem to disagree

No rule of spec.md disagrees with the RTL. Three summary sentences are not exact; the RTL decides, and all three are
removed or rewritten in spec_rules.md:

- D1. spec.md L68: "once `s[i]` is defined one of bits i and 8+i sets on every rising edge". In the RTL a bit does
  not set at an edge where its IC bit is 1 (RTL 386-387 for bit 0, 418-419 for bit 8, and so on: clear wins), and no
  bit sets while PRESETn = 0 (RTL 382-383). Removed (statement 14).
- D2. spec.md L43: "All registers reset to 0." DATAI is the synchronizer output with no reset (RTL 34-37, 165, 316)
  and MIS is combinational (RTL 339); spec.md L55 already says the synchronizer has no reset, so the sentence means the
  stored APB registers. Replaced by the per-register Reset column and rules L27, L29.
- D3. spec.md L70: "IC holds the written value for one cycle, then returns to 0". RTL 343-346 load IC at every write
  edge, so if PSEL, PENABLE and PWRITE stayed 1 with PADDR = 0xFF0C for two cycles (not legal APB; the hidden driver
  never does it), IC would hold the second written value instead of returning to 0. Rewritten as the update rule
  (rules L70), which matches the RTL in every case.

## 5. Open questions

- O1 (harness, important before any independent-reader check of ef_gpio8). `experiments/spec_style/model_test.py`
  starts a new cocotb Clock at the start of every run. After the first run, PCLK is 0 at that point and the new clock
  starts high, so the RTL sees one rising edge before cycle 0 (inputs as the harness leaves them: io_in = 0, bus
  inputs 0, PRESETn unchanged) and the model never gets `edge()` for it. Designs whose state is all reset do not
  notice (the run starts with reset). ef_gpio8's input-path flops have no reset, so a correct model drifts by one
  edge and reports wrong RIS bits early in runs 1 to 5 (57 PRDATA mismatches with the default seeds, all within
  cycles 7 to 83 of their run, none in run 0). Proof: the same
  model with that edge added has 0 mismatches over 719,832 values (default seeds and three salts), and a probe test
  (scratch `probe/probe_test.py`) counted one PCLK rising edge before cycle 0 of its second test. The hidden checker
  itself is not affected (golden and candidate see the same edges). Options: run reader models with `--runs 1` and
  several `--salt` values (each a fresh simulation), or change `model_test.py` to report that edge to the model. I did
  not change any script.
- O2. Unknown values. Both specs say only that the input-path flops are undefined at power-up; neither says what an
  undefined condition does to a RIS bit, so a reader must treat that bit as unknown. In Icarus the RTL never sets a RIS
  bit from an X condition (an `if` on X takes the else branch, RTL 387 and the like; checked with scratch
  `probe_x/probe_x_test.py`: reset released before any clock edge, RIS read back 0, not X, after two edges with X
  conditions, and bit 24 stayed 0 while the falling flag was X). Under the hidden checker this is
  never reached: the clock starts at t = 0 with a rising edge (the probe saw one edge before cycle 0 of the first run)
  and io_in is 0 from t = 0, so all input-path flops are defined by cycle 2, before the first edge with PRESETn = 1 (end
  of cycle 2). I added no rule for it. Say so if the spec should state it.
- O3. Three kept phrases fail the deletion test of RULES_STYLE (the other rules already determine the behavior) but
  are kept under its "rules out a natural default assumption" clause: L52 "DIR and DATAO do not affect the input path"
  (the flop rule in the same paragraph already names io_in as the only input), L35 "whatever the values of PSEL,
  PENABLE and PWRITE" (implied by "in every cycle" and the read definition), and "the clock is never gated" in L48
  (implied by "GCLK is only stored and read back", which alone would sit oddly next to "Clock-gate enable"). Each
  behavior is observable under the hidden stimulus (3.2). A reviewer may decide differently on L52, the weakest of the
  three.
- O4. The self-check model was written by the spec's author from the spec, so it verifies the author's reading, not the
  clarity of the text for someone else (the limit stated in `scripts/spec_checks/README.md`). Independent readers are
  still needed, with O1 handled.
- O5. The RTL has two previous-value flops per pin (one per edge detector); the spec describes one. This is exact for
  the golden design. A hidden buggy version that breaks only one copy changes only the rising flag or only the falling
  flag, which the spec still lets a test detect.

## Review

Second agent: adversarial review of `designs/ef_gpio8/spec_rules.md` against the RTL, diff.json, spec.md and
RULES_STYLE.md. Scratch files are under
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_ef_gpio8/review/`
(repository mounted read-only in Docker). "rules Lnn" below means spec_rules.md after this review (line numbers did
not shift).

### R.1 What was checked

- Correctness: every rule against the RTL (the drafter's C1 to C27 redone). No wrong rule found. Reset kind and value
  of DATAO, DIR, IM, IC, RIS, GCLK (RTL 320-346, 382-383: `posedge PCLK or negedge PRESETn`, cleared to 0; no
  `initial` anywhere in the file); widths and write slices (322, 328, 333, 342, 345); IC self-clear (343-346); RIS
  priority clear, then set, then hold (386-511); condition mapping (169-203, 348-379, 385-512); MIS and IRQ (339,
  515); PRDATA mux with exact 16-bit match, zero extension of the 8-bit and 1-bit operands, 0xDEADBEEF default, IC
  not in the mux (560-568); input-path flops with no reset on an ungated clock (36-37, 49-50, 60-61, 90, 263-271).
- Completeness: state and logic that can reach an output: two synchronizer flops per pin (rules L52), two identical
  previous-value flops per pin (described as one, L54: same input, same clock, no reset), the rising and falling
  flags (L56-57), DATAO, DIR, GCLK, IM, IC, RIS (L27, L33, L70, L72), MIS (L45), IRQ (L74), the PRDATA mux (L35),
  PREADY (L17), io_out and io_oe (L20-21), the gating cell (L48). Not connected to any output: the `PED`/`NED` macros,
  `apb_re`, `rst_n` inside EF_GPIO8 and the gating cell. Every case the hidden stimulus produces is determined by the
  rules: setup cycles, idle cycles with junk PENABLE/PWRITE/PADDR, misaligned, near-miss, random and aliased
  addresses, writes to R offsets and to unmapped offsets, reads of IC, the IM and IC data lists (0 and all ones
  included), GCLK 0 and 1, resets of 1 or 2 cycles at any time (async clear in the first reset cycle, input path still
  running), the init writes, io_in toggles, a write to IC at the same edge as a set condition (IC value before the
  edge is used).
- Ambiguity and style: deletion test on every sentence. Findings in R.2 and R.5.

### R.2 Changes to spec_rules.md

| # | Kind | Before | After | Evidence |
|---|---|---|---|---|
| R1 | ambiguous | L33 "A write to any other address (the offset of a register whose access is R, or an address not in the register map) has no effect." | "A write with any other value of PADDR[15:0] (the offset of a register whose access is R, or a value that is not an offset in the register map) has no effect." | "address" can be read as the whole 32-bit PADDR. Then an aliased write such as PADDR = 0x0001_0004 is "an address not in the register map", and the sentence contradicts the one before it. The RTL decodes only PADDR[15:0] for writes (322, 328, 333, 342, 345). The hidden stimulus makes 159 aliased write accesses to W/RW offsets (default seeds, `replay_writes.py`). A model that gives those writes no effect (`variant_alias_write_no_effect.py`, the drafter's O1-edge model with only that change) has 4,115 mismatches on the default hidden stimulus. The new wording uses the same terms as the PRDATA sentence (L35). |
| R2 | repetition removed | L14 "Address. Only bits [15:0] are decoded; bits [31:16] are ignored." | "Address. Only bits [15:0] are decoded." | The removed clause restates the first one (RULES_STYLE: remove repetitions of a rule stated elsewhere). Behavior unchanged. |
| R3 | missing rule (undefined storage) | L27 ended "They follow their update rules only at rising edges that end a cycle in which PRESETn is 1." | appended "Their values at power-up are undefined." | The six registers have no initial value (declarations RTL 259, 318, 324, 335-337; no `initial` in the file). Probe `probe_powerup` (PRESETn = 1 from t = 0, never reset): DATAO, DIR, IM, GCLK, MIS, io_out, io_oe and IRQ read X, RIS reads X except bits 8-15 (their conditions were 1); a write of 0x5A to DATAO before any reset is carried out (DATAO and io_out read 0x5A), so "at power-up" is right and "until the first reset" would be wrong. The spec stated "undefined at power-up" only for the input-path flops (L29), which invites the reading that the reset registers start at a defined value. Not reachable under the hidden checker (it compares only after the first reset edge); it matters only for a suite that reads the design before resetting it. |

No consequence, example or hint was added.

### R.3 Simulation evidence

| Check | Stimulus | Result |
|---|---|---|
| drafter's `model_rules_hidden_edge_zero.py`, rerun | default hidden settings (6 runs x 6000 cycles) | 179,948 values, 0 mismatches, 22 PRDATA model-unknown |
| drafter's `model_rules.py`, rerun | `--runs 1 --salt rv2` | 29,991 values, 0 mismatches, 4 PRDATA model-unknown |
| drafter's `mut/upper_addr_bits_decoded.py`, rerun | default hidden settings | 5,018 mismatches (as in 3.2) |
| `variant_alias_write_no_effect.py` (R1 misreading) | default hidden settings | 4,115 mismatches |
| `probe_hidden_x.py`: the hidden checker's loop on the golden RTL, internal signals read | default seeds and salt rv1, 12 runs x 6000 cycles | every run has exactly 1 PCLK rising edge before cycle 0 (run 0 included: the clock start at t = 0); 0 edges with PRESETn = 1 at which any of the 32 RIS conditions or any IC bit is X/Z; 0 X/Z values among compared outputs; IC never nonzero at two consecutive edges with PRESETn = 1; 1 to 8 random resets per run |
| `probe_powerup` | PRESETn = 1 from t = 0, no reset | see R3 |
| `replay_writes.py` (bus and reset stimulus only, no simulator) | default seeds | write accesses outside reset: W/RW offset 2,883 (PADDR[31:16] = 0) + 159 (aliased); R offset 2,446 + 103; no offset 1,114 + 64 |

### R.4 Drafter's findings after review

- D1 to D3: agree. The RTL decides, and spec_rules.md matches it in each case.
- O1: confirmed by `probe_hidden_x.py`. It is a property of the harness (`model_test.py` starts a new clock per run,
  as `scripts/diff_test.py` does), not of the spec. Nothing changed for it; no script changed.
- O2: confirmed unreachable under the hidden stimulus (0 edges with PRESETn = 1 and an X/Z condition or IC bit in 12
  runs). No rule added (U1).
- O3: agree with keeping the three phrases. Each rules out a natural assumption and is observable (3.2).
- O5: agree.

### R.5 Unresolved (judgment calls, not changed)

- U1. What an undefined RIS condition does to a RIS bit (Icarus: it does not set the bit; drafter's `probe_x`). Not
  reachable under the hidden stimulus. Stating it would be a rule about simulator X handling that spec.md does not
  give either; a suite must not depend on it.
- U2. "There is no error response." (L33) follows from the ports table (no error port, PREADY always 1). Kept:
  RULES_STYLE lists error responses as part of the bus protocol.
- U3. "Only bits [15:0] are decoded." (L14) restates the decode used in L33 and L35. Kept as the port's short meaning,
  as the accepted oc_sasc_prose.md does in its ports table.
- U4. "PRESETn does not affect them, and they update on every rising edge, during reset too" (L29) partly restates
  "have no reset" and the "on every rising edge" of L52 and L54. Kept as the reset convention RULES_STYLE asks for
  (oc_sasc_prose.md has the same kind of sentence).
- U5. O1 still has to be handled (a harness change, or `--runs 1` with several salts) before independent readers'
  models of ef_gpio8 are checked.
