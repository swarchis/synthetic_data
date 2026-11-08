# ef_tmr32: rules-only spec, draft log

Source spec: `designs/ef_tmr32/spec.md` (cited as "spec.md Lnn"). New spec: `designs/ef_tmr32/spec_rules.md` (cited
as "rules Lnn"). Golden RTL: `designs/ef_tmr32/EF_TMR32_APB.v` (cited as "RTL Lnn"). Stimulus: `designs/ef_tmr32/diff.json`
with `scripts/drivers.py` and `scripts/diff_test.py`.

## What this step did

1. Read `experiments/spec_style/RULES_STYLE.md`, the oc_sasc worked example (`designs/oc_sasc/spec.md`,
   `experiments/spec_style/oc_sasc_prose.md`), spec.md, the RTL, diff.json and the stimulus code (`scripts/drivers.py`,
   `scripts/diff_test.py`, `scripts/diffcheck.py`, `scripts/sim.py`) to see what the hidden checker drives and how the
   design is compiled (no `CLKG_*` macro is defined, so the clock gate is a wire).
2. Wrote `designs/ef_tmr32/spec_rules.md`. 23 statements of spec.md removed (section 1); the remaining rules rephrased
   or restructured (section 2). One RTL rule that spec.md does not state (the one-shot "restart" of the running flag,
   RTL L177-178) was added, because the RTL decides (section 4, D1).
3. Checked every rule against the RTL line by line (section 3.1).
4. Simulation self-check (section 3.2). Scratch files only, under
   `/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_ef_tmr32/`.
   I wrote a cycle model from spec_rules.md alone (`model_rules.py`) and compared it with the RTL on every output in every
   cycle: on the hidden checker's exact stimulus, on 24 more salted runs, on a stress variant of the stimulus, and in 8
   directed corner tests. 0 mismatches. 26 deliberately broken copies of the model (one rule changed each) show which
   rules the hidden stimulus can tell apart. Each claim in section 4 is backed by one of these runs.

No file other than the two named outputs was written in the repository (the repository was mounted read-only in Docker
for all runs after the first, and `PYTHONDONTWRITEBYTECODE=1` was set for all of them).

## 1. Statements of spec.md removed (23)

| # | spec.md | Removed text | Kind | Follows from (rules lines) |
|---|---|---|---|---|
| 1 | L5 | "The file contains these modules: `EF_TMR32_APB` (top: APB registers and interrupts), `EF_TMR32` (timer and PWM core), `ef_util_ped` (rising-edge detector), and `ef_util_gating_cell` (clock gate)." | module list with RTL identifiers (RULES_STYLE: not needed) | not a rule; the ports table is the interface (rules L15-26) |
| 2 | L13 | "`EF_TMR32` also has `PWM_FAULT_CLR_C0 = 16'hA539` and `PWM_FAULT_CLR_C1 = 16'hA953`, the two keys used to clear a fault (see "Fault handling")." | RTL identifiers of an internal module's parameters (not settable from the top: RTL L573-575 passes only PRW), plus a summary | the key values are in the fault-latch and armed-bit rules (rules L150-151) |
| 3 | L26 | IRQ row: "Interrupt: OR of the masked interrupt status bits." | repetition of spec.md L120 "IRQ = OR of MIS" | rules L159 (row now says "Interrupt request (see "Interrupts")") |
| 4 | L28 | "It reaches the PWM outputs only through the fault latch (see "Fault handling")," | consequence, and inexact (section 4, D4) | rules L143-144 (pwm0/pwm1 have no pwm_fault term), L119 (pwm_fault acts on the PWM states), L150 |
| 5 | L28 | "so they go low one clock edge after `pwm_fault` rises, never combinationally." | latency | rules L150 (latch becomes 1 at an edge where pwm_fault = 1), L143-144, L28 (values before the edge) |
| 6 | L33 | "(not only during a read transfer)" | repetition | rules L40 ("does not depend on PSEL, PENABLE or PWRITE", "In every cycle") |
| 7 | L40 | RELOAD meaning: "Terminal count when counting up; start value when counting down." | summary of the TMR rules | rules L84, L86, L89, L90 (now "Reload value.") |
| 8 | L41 | PR meaning: "the timer advances once every PR + 1 clock cycles." | rate | rules L65 (prescale counter), L67 (tick), L85 (TMR moves only on ticks) (now "Prescaler value.") |
| 9 | L48 | PWMDT meaning: "in timer ticks" (from "Dead time, in timer ticks.") | unit claim that follows from a rule | rules L132 (the dead-time counter moves only at edges that end a tick) |
| 10 | L51 | MIS meaning: ": RIS AND IM" | repetition of spec.md L120 | rules L159 |
| 11 | L53 | IC meaning: "(not readable: reads return 0xDEADBEEF)" | consequence | rules L40 (PRDATA shows only R and RW registers, else 0xDEADBEEF), L60 (IC access is W) |
| 12 | L54 | GCLK: "In this build the clock gate is a plain wire (no gating macro is defined), so" | implementation explanation (a "so" clause) | the rule is kept: rules L61 ("It is stored and read back and has no other effect.") |
| 13 | L60 | "With TE = 1 there is one tick every PR + 1 cycles." | rate (true only with PR unchanged) | rules L65, L67 |
| 14 | L60 | "Note that with TE = 0 and PR = 0, every cycle is a tick." | consequence, and inexact (section 4, D6) | rules L65 (TE = 0: the counter takes PR), L67 |
| 15 | L84 | "(Up-counting one-shot mode does not stop the timer; it holds at RELOAD per rule 5.)" | consequence | rules L105 (stop needs DIR = 01 or 11), L90 (DIR = 10, P = 0: TMR holds at RELOAD) |
| 16 | L104 | "(none, or several values coincide)" | consequence | the event conditions (rules L123-128): each requires TMR to differ from the other three values |
| 17 | L106 | "(shared by both channels, driven by PWM0's state)" | summary | rules L138 (with DTE = 1 both output-stage bits use the PWM0 state and the delayed PWM0 state) |
| 18 | L109 | "(complementary outputs with a gap)" | consequence | rules L138 |
| 19 | L112 | "(not the `pwm_fault` input itself)" | hint aimed at the reader | rules L143-144 name the fault latch, which rules L150 defines |
| 20 | L116 | "To clear it, write PWMFC = 0xA539, then PWMFC = 0xA953:" | typical sequence | rules L150-151 (armed bit and latch rules), L38 (PWMFC is a stored register) |
| 21 | L116 | "While the latch is set, both PWM outputs are 0." | consequence | rules L143-144 ("AND NOT fault latch") |
| 22 | L120 | "and clears on the edge after a write of 1 to that IC bit" | latency | rules L38 (IC takes PWDATA[2:0] at the write edge), L155, L157 (RIS bit 0 when the IC bit is 1), L28 |
| 23 | L120 | "IC holds the written value for one cycle" (from "IC holds the written value for one cycle, then returns to 0") | consequence | rules L155 ("at every rising edge that does not write it, it becomes 0"), L38 |

Emphasis (bold) was also removed everywhere: "**asynchronous**" (L20), "**1**" (L60), "**tick**" (L60), "**start**" (L64),
"**running**" (L67), "**Direction**" (L82), "**One-shot stop:**" (L84), "**Dead time**" (L106), "**Output stage**" (L108).
The bold labels "**TMR.**", "**Count direction.**", "**Running flag.**" in the new spec (rules L81, L93, L101) only name
the three rule lists.

## 2. Rules rephrased or restructured

1. Reset (spec.md L20 -> rules L18, L32). "every register with a reset clears immediately when PRESETn falls" became "takes
   its reset value as soon as PRESETn falls", because two pieces of state reset to nonzero values (prescale counter 1, count
   direction up). Added: state with a reset keeps its reset value while PRESETn is 0 and follows its update rule only at
   edges that end a cycle with PRESETn = 1 (RTL: the `if (!rst_n)` branch of every block).
2. The TE edge detector (spec.md L64, L69 -> rules L34, L75, L77). "A rising edge of TE (TE was 0 in the previous cycle and
   is 1 now)" became a piece of state, the TE copy (1 bit, no reset, takes TE at every rising edge, during reset too), and
   "a start cycle is a cycle in which TE = 1 and the TE copy is 0". Added: its value before the first rising edge is
   undefined (RTL L36-38 has no reset).
3. Global convention (new, rules L28): state changes only on rising edges of PCLK except for reset, and every edge rule uses
   the values before the edge. spec.md had this only for the PWM events ("evaluated on the current TMR and direction",
   L93), which is now covered by the convention.
4. PADDR (spec.md L22 -> rules L20): "upper bits are ignored" became "bits [31:16] are ignored".
5. APB writes (spec.md L32 -> rules L38): "The register selected by PADDR[15:0]" became "The register whose offset equals
   PADDR[15:0]", "as wide as the register" became "as many as the register's width", "read-only registers" became
   "a register whose access is R", "unmapped addresses" became "an address that equals no offset in the register map".
   "There is no error response." is kept (RULES_STYLE lists error responses under Keep).
6. APB reads (spec.md L33 -> rules L40): "depends only on PADDR[15:0], in every cycle" became "does not depend on PSEL,
   PENABLE or PWRITE. In every cycle ..."; "any address not listed as readable" became "every other value of
   PADDR[15:0]", with readable defined as access R or RW.
7. Register map (spec.md L37-56 -> rules L44-61): a Reset column replaces "All registers reset to 0." (spec.md L56); MIS
   has "combinational". Meanings shortened (items 7-12 of section 1). "Current timer value" became "Timer value (see
   "Timer")". Cross-references added for PWM0CFG, PWM1CFG, PWMDT, PWMFC, MIS, RIS and IC. PWMFC links to "Fault latch".
8. Prescaler (spec.md L60 -> rules L65, L67): RTL name `pr` replaced by "the prescale counter". Its width, PRW bits, is
   added (spec.md does not give it; RTL L136). "whether or not TE = 1", which spec.md gives only for the direction (L82),
   moves to the tick definition ("whatever the value of TE"), where it covers every rule that acts on ticks (direction,
   running flag, PWM states, dead-time counter, delayed PWM0 state). spec.md states all of those rules without a TE
   condition too.
9. TMR (spec.md L65, L73, L75-80 -> rules L79-91): the start bullet, the sentence "TMR changes only while TE = 1, only
   on ticks, and only while the timer is running (it holds otherwise)" and rules 1-6 became one priority list: TE = 0
   holds; start cycle loads; no tick or running flag 0 holds; then spec.md's rules 1-6 in their order. The start's
   priority over the "only on ticks / only while running" condition is now explicit (section 4, D2). Added: TMR
   increases and decreases modulo 2^32 (spec.md does not say; RTL L196, L198, L204, L209). The hidden stimulus wraps
   TMR from 0 to 0xFFFFFFFF 7 times in its 6 runs.
10. Count direction (spec.md L66, L82 -> rules L73, L93-99): the start bullet and the direction paragraph became one
    priority list with the start first (section 4, D3). "RELOAD - 1" is now computed modulo 2^32 (rules L79; RTL
    L164). The reset value moved into the state list (rules L73).
11. Running flag (spec.md L67, L84 -> rules L74, L101-107): the start bullet ("the timer becomes running") and the
    one-shot stop became one priority list. "DIR[0] = 1 (down or up/down)" became "DIR = 01 or 11". Added rule 4 from the
    RTL (L177-178; section 4, D1).
12. Flags (spec.md L88-89 -> rules L111-115): rephrased as "1 when ..., and 0 otherwise". "(timeout)" dropped.
13. PWM states (spec.md L93, L104 -> rules L119, L130). "the action selected by exactly one of these events" became "the
    action of the event in the table below whose condition holds, or holds if no event's condition holds". Added: "At
    every other rising edge it holds", and which register and bits give each action code. In the event table,
    "direction" became "count direction". Action codes: "set low/high" became "set to 0/1".
14. Dead time (spec.md L106 -> rules L132, L134): the counter's width, 8 bits, is added (RTL L306; spec.md does not
    give it). "At every other rising edge it holds" is now explicit for both pieces of state. "a delayed copy of PWM0's
    state" became "the delayed PWM0 state".
15. Output stage and outputs (spec.md L108-112 -> rules L136-144): "registered every cycle" became "At every rising
    edge". out0/out1/state0/state1/delayed/fault_latch became output-stage bit 0/1, PWM0/PWM1 state, delayed PWM0 state,
    fault latch.
16. Fault latch (spec.md L116 -> rules L148-151): "sets whenever pwm_fault = 1" and "clears on an edge where it is armed
    and PWMFC = 0xA953 (and pwm_fault = 0)" became a priority rule (1 if pwm_fault = 1, otherwise 0 if armed and
    PWMFC = 0xA953, otherwise holds). The armed bit got the same form. The key values stay. The parameter names were
    dropped (section 1, #2).
17. Interrupts (spec.md L120 -> rules L155-159): "(IC holds the written value for one cycle, then returns to 0; while IC's
    bit is 1, clearing wins over setting)" became the IC rule (written like the other registers, becomes 0 at every edge
    that does not write it) plus the RIS priority rule. "MIS = RIS AND IM" lives here only. "IRQ = OR of MIS" became "IRQ
    is 1 when any bit of MIS is 1, and 0 otherwise".
18. Section titles: "APB writes and reads" became "APB access"; "Starting the timer" and "Counting" merged into "Timer";
    "Match flags" became "Flags"; "Fault handling" became "Fault latch"; "Prescaler and ticks" kept.

## 3. Rules checked against the RTL

### 3.1 Line by line

| rules | Rule | RTL lines | Result |
|---|---|---|---|
| L17 | PCLK clocks everything | L425-433 (gating cell instance), L46-73 (no `CLKG_SKY130_HD`/`CLKG_GENERIC` defined: `scripts/diffcheck.py` and `scripts/sim.py` pass only `-P` parameter overrides, so L71 `assign clk_o = clk`), L576 | match |
| L18, L32 | asynchronous reset, held while PRESETn = 0 | L434; `if(!rst_n)` / `if (~PRESETn)` in L152-153, L169-170, L212-213, L226-227, L285-286, L294-295, L307-308, L316-317, L324-325, L329-330, L336-337, L343-344, L467-468, L473-474, L479-480, L485-486, L497-498, L503-504, L509-510, L515-516, L521-522, L527-528, L532-533, L541-542, L544-545, L554-555 | match |
| L20 | only PADDR[15:0] decoded | L469, L475, L481, L487, L499, L505, L511, L517, L523, L529, L534, L543, L546, L604-618 (`PADDR[16-1:0]`) | match |
| L23 | PREADY = 1 | L621 | match |
| L28 | rising-edge updates, values before the edge | every sequential block uses `posedge` and nonblocking `<=` | match |
| L34, L75 | TE copy: no reset, takes TE every edge | L36-38, L145-149 | match |
| L38 | write on PSEL & PENABLE & PWRITE, low bits of PWDATA, R/unmapped no effect, no error response | L436-437; per-register widths L469 (32), L475 (PRW), L481, L487, L499 (7), L505 (3), L511 (12), L517 (16), L523 (8), L529 (16), L534 (1), L543 (3), L546 (3); TMR, MIS, RIS have no bus write path (L462-463, L540, L554-569); no PSLVERR port (L386-403) | match |
| L40 | PRDATA combinational, R/RW only, zero-extended, else 0xDEADBEEF | L603-619 (no PSEL/PENABLE/PWRITE term; IC is not in the mux) | match |
| L46-61 | offsets, widths, access, reset values, CTRL and CFG fields, PWM1CFG 16 stored / [11:0] used, GCLK no effect | L405-419, L531; L465, L471, L477, L483, L489, L501, L507, L513, L519, L525, L536-538, L421; CTRL bits L490-496; CFG L502, L132-133; PWM1CFG L513-514 into the 12-bit `pwm1_cfg` (L450); GCLK L421, L424, L532-534, L618 and item L17; MIS L540 | match |
| L65 | prescale counter: PRW bits, reset 1, TE = 0 takes PR, TE = 1 takes PR at 0 else decreases | L136, L151-159 | match |
| L67 | tick = counter is 0 | L151 | match |
| L73, L74 | count direction reset up, running flag reset 0 | L161, L227; L141, L170 | match |
| L77 | start cycle = TE AND NOT TE copy | L39, L140, L145-149 | match |
| L79 | modulo 2^32 for TMR and RELOAD - 1 | L135, L164 (32-bit operands), L182, L196, L198, L204, L209 | match |
| L83-91 | TMR priority list | L215 (TE), L216-220 (start), L222 + L186-187 (tick, running), L188-189, L190-193, L194-199, L200-204, L205-209, L185 (default hold for 00) | match |
| L95-99 | count direction priority list | L229-233, L234, L235-240, L243-244, L241-242 and L245-246 | match |
| L103-107 | running flag priority list | L172-173, L174, L175-176, L177-178, implicit hold | match |
| L113-115 | MX, MY, TO | L162-163, L166-167, L355-357 | match |
| L119-130 | PWM states, event table, action codes | L249-256, L261-283, L285-301; cfg wiring L508, L514 | match |
| L132 | dead-time counter | L306-314 | match |
| L134 | delayed PWM0 state | L305, L316-321 | match |
| L136-139 | output stage | L323-332 | match |
| L143-144 | pwm0, pwm1 | L353-354 (`^` binds tighter than `&&`) | match |
| L148-151 | fault latch, armed bit, keys 0xA539 / 0xA953 | L98-99, L335-349 | match |
| L155 | IC | L537, L544-547 | match |
| L157 | RIS: TO / MX / MY, clear beats set | L538, L549-551, L553-569 | match |
| L159 | MIS, IRQ | L540, L571 | match |

### 3.2 Simulation self-check

The model (`model_rules.py` in the scratch folder) was written from spec_rules.md alone and implements its text literally.
It was compared with the RTL on every output (PRDATA, PREADY, IRQ, pwm0, pwm1) in every cycle after the first reset.
I am the author of both the spec and the model, so this checks that the rules as written match the RTL; it is not an
independent-reader test.

| Run | Stimulus | Values compared | Mismatches |
|---|---|---|---|
| hidden | `experiments/spec_style/model_check.py ef_tmr32`, 6 runs x 6000 cycles, the hidden checker's own seeds | 179,970 | 0 |
| salted | same, `--runs 24 --salt rules1` (144,000 cycles) | 719,880 | 0 |
| stress | scratch `stress/diff_stress.json`: RELOAD/CMPX/CMPY in {0, 1, 2, 3, 5, 0xFFFFFFFF, ...}, every CTRL and CFG value, PWMDT {0, 1, 2, 4}, pwm_fault p = 0.01, reset rate 0.002; 12 runs x 8000 | 479,940 | 0 |
| directed | 8 cocotb tests (`directed/test_directed.py`), every output every cycle | all cycles | 0 |

Directed tests (all pass on the RTL with the spec model):

- `restart_one_shot_up`: one-shot down run stops at TMR = 0; CFG = up one-shot; RELOAD = 1. RTL TMR: 0, 0, 1, 1, ...
  (the stopped timer runs again: rules L106, RTL L177-178).
- `reload_minus_1_wraps`: TMR 0 -> 0xFFFFFFFF in up/down going down; then DIR = 00 (direction up), RELOAD = 0, DIR = 11:
  RTL TMR 0xFFFFFFFF, 0x0, 0xFFFFFFFF, 0xFFFFFFFE (turned down at TMR = RELOAD - 1 = 0xFFFFFFFF; rules L79, L97).
- `start_beats_updown_turn_b2b`: a start cycle that is a tick with DIR = 11, direction up, TMR = 1 = RELOAD - 1. RTL TMR
  from the start cycle: 1, then 0, 1, 2 (the start keeps the direction up; rules L95).
- `start_on_non_tick_not_running`: start with prescale counter 5 and running flag 0, DIR = 01, RELOAD = 7. RTL TMR 0 -> 7
  (rules L84).
- `fault_reaches_output_through_state`: PWM0 state 1, TMR frozen with TE = 0. A fault on a non-tick cycle, then a latch
  clear: pwm0 is 1 again. A fault on a tick, then a clear: pwm0 is 0 (rules L119).
- `deadtime_counts_with_te0`: TE = 0, PR = 0, TMR frozen at CMPX, PWM0 state inverting each tick, DTE = 1, PWMDT = 2: the
  dead-time counter and the delayed PWM0 state keep working with TE = 0 (rules L132, L134).
- `start_beats_updown_turn` and `misc_rules`: TS with DIR = 00, fault latch clear without and with arming, aliased IC
  write, misaligned write and reads, IC read, PWM1CFG upper bits, GCLK = 0.

Broken copies of the model (one rule changed each), run on the hidden stimulus (6 runs) and on the 8 directed tests:

| Broken rule | Hidden mismatches | Directed tests failing |
|---|---|---|
| E0 needs direction up | 548 | 0 |
| armed bit cleared by any value other than 0xA539 | 648 | 0 |
| full 32-bit address decode | 8018 | 1 |
| delayed PWM0 state ignores the dead-time counter | 29 | 1 |
| tick rule beats the start for the direction | 17 | 2 |
| pwm_fault also gates pwm0/pwm1 combinationally | 34 | 2 |
| GCLK = 0 stops the core | 3416 | 8 |
| IC readable | 1568 | 1 |
| output stage combinational | 1412 | 3 |
| PWM1CFG only 12 bits | 1258 | 1 |
| PWM states need TE = 1 | 128 | 2 |
| RIS set beats IC clear | 14 | 1 |
| running flag rules also with P = 1 | 1896 | 1 |
| start acts only on ticks | 1918 | 2 |
| one-shot stop only for DIR = 01 | 552 | 0 |
| TMR moves on ticks with TE = 0 | 596 | 4 |
| TMR saturates instead of wrapping | 839 | 1 |
| TS with DIR = 00 sets TMR to 0 | 619 | 0 |
| no restart rule (spec.md as written) | 0 | 1 (PRDATA 0 where the RTL gives 1) |
| RELOAD - 1 not wrapped | 0 | 1 |
| direction updates need TE = 1 | 0 | 1 |
| latch clear beats a new fault | 0 | 2 |
| dead-time counter and delayed state need TE = 1 | 0 | 1 |
| prescale counter reset value 0 | 0 | 0 |
| TE copy reset to 0 | 0 | 0 |
| one-shot stop needs TE = 1 | 0 | 0 |

The last three rules are kept because the RTL has them; I found no input sequence on which they change an output (section
5, Q3).

### 3.3 Stimulus coverage (what diff.json can drive, and the rule that decides it)

- Misaligned (+1 to +3, p 0.02), random 16-bit (p 0.04), near-miss (one of bits 2-15 flipped, p 0.15) and unmapped
  (0x0030) addresses, also in idle cycles: rules L38 (no offset equals -> no effect), L40 (0xDEADBEEF). 1056 unmapped
  writes in the 6 hidden runs.
- Aliases (random bits 16-31, p 0.08): rules L20, L38, L40. 335 aliased writes to mapped offsets.
- Idle cycles with PSEL = 0 and random PENABLE, PWRITE, PADDR, PWDATA: rules L38 (no write), L40 (PRDATA follows PADDR).
- Random resets (rate 0.001, 1 or 2 cycles, init writes re-issued after each): rules L32, L34.
- pwm_fault random (p 0.005): rules L119, L143-144, L150. 22 latch clears via the keys.
- GCLK written 0 (38 times) and 1: rules L61.
- CTRL and CFG values (all DIR codes, TS, periodic and one-shot), random 32-bit data on 15% of writes: rules L38 (low
  bits), L81-107. 85 starts (12 on a tick of a running timer), 12 one-shot stops, 23 up/down turns, 7 wraps 0 ->
  0xFFFFFFFF and 1 wrap 0xFFFFFFFF -> 0, all six PWM events on both channels.
- Never reached in the 6 hidden runs (nor in the 24 salted runs): the one-shot restart of a stopped timer, a start cycle
  that coincides with an up/down turn, an up/down turn with RELOAD = 0.

## 4. Places where spec.md and the RTL seem to disagree (the RTL decides)

- D1. The one-shot "restart" rule is missing from spec.md. RTL L174-178: with P = 0, on a tick, if the stop condition
  does not hold and DIR = 10, TMR = RELOAD - 1 and the direction is up, the running flag becomes 1, also when it was 0.
  spec.md L67 and L84 only say that a start sets "running" and the one-shot stop clears it. A reader of spec.md would
  keep a stopped timer stopped until the next start. Proof: directed test `restart_one_shot_up` (RTL TMR goes 0 -> 1
  after RELOAD = 1 is written while the timer is stopped); the model without this rule mismatches PRDATA there (6
  cycles). Under the hidden stimulus it never sets a stopped timer running (0 times in 30 runs of 6000 cycles), so
  spec.md and the RTL give the same compared outputs there. In the stress stimulus it did so once with TE = 1. spec_rules.md states it (rules L106).
- D2. spec.md L73, "TMR changes only while TE = 1, only on ticks, and only while the timer is running (it holds
  otherwise)", contradicts the start rule (spec.md L65), which changes TMR on any start cycle. RTL L215-220: the start
  loads TMR whatever the tick and the running flag are. Proof: `start_on_non_tick_not_running` (TMR 0 -> 7 with
  prescale counter 5 and running flag 0); the broken copy "start acts only on ticks" mismatches 1918 values on the
  hidden stimulus. spec_rules.md orders the TMR rules explicitly (rules L83-85).
- D3. spec.md gives the start's effect on the direction (L66) and the tick update (L82) without saying which wins on a
  start cycle that is also a tick. They conflict when DIR = 11, the direction is up and TMR = RELOAD - 1. RTL L229-234:
  the start wins. Proof: `start_beats_updown_turn_b2b` (TMR 0, 1, 2 after the start, so the direction stayed up). The
  broken copy "tick rule beats the start" mismatches 17 values on the hidden stimulus. By that copy's code, and because
  the counter for the turn conflict stayed 0 there, they can only come from start ticks with DIR = 11, the direction
  down and TMR != 1, where spec.md's two statements do not conflict. spec_rules.md puts the start first (rules L95).
- D4. spec.md L28 says pwm_fault "reaches the PWM outputs only through the fault latch". RTL L288-290 and L297-299: on a
  tick with the channel enabled, pwm_fault = 1 also sets the PWM state to 0, which reaches the outputs through the output
  stage after the latch is cleared. spec.md's own PWM rule (L93) says so. Proof: `fault_reaches_output_through_state`
  (pwm0 is 1 after clearing a fault that came on a non-tick cycle, 0 after one that came on a tick). The sentence is
  removed (section 1, #4).
- D5. spec.md L20 says every register with a reset "clears" when PRESETn falls, but the prescale counter resets to 1 (RTL
  L153) and the direction to up (RTL L227). spec.md L60 and L82 give those values, so this is wording only.
  spec_rules.md says "takes its reset value" (rules L32).
- D6. spec.md L60, "with TE = 0 and PR = 0, every cycle is a tick", is not exact by RTL L153 and L159. The first cycle
  after reset is not a tick (counter 1). Neither is the cycle after PR is written to 0, because the counter takes the old
  PR at that edge. I derived this from those lines and did not simulate it separately. The sentence is removed (section
  1, #14).

## 5. Open questions

- Q1. D1: spec_rules.md now has a rule (the one-shot restart) that spec.md, the verified reference, lacks. Should spec.md
  get it too? I did not edit spec.md (out of scope).
- Q2. spec.md's "whether or not TE = 1" (L82, direction only) moved to the tick definition ("whatever the value of TE",
  rules L67), so it now covers every rule that acts on ticks. I read it as a rule that rules out a natural default
  assumption (RULES_STYLE "Keep"), not as a hint. Without it, the rules still name every condition. The hidden stimulus
  catches "PWM states need TE = 1" (128 mismatches) but not "direction updates need TE = 1" or "dead-time counter needs
  TE = 1" (directed tests catch both).
- Q3. Three stated rules changed no output on any stimulus I ran: the prescale counter's reset value 1 (spec.md L60, in
  bold), the TE copy having no reset (spec.md L69), and the one-shot stop while TE = 0 (there is no TE condition in the
  running-flag rule). My reasoning, not proven:
  - the running flag only matters while TE = 1, and every TE 0 -> 1 change is a start cycle, which sets it;
  - a tick right after reset changes nothing, because every register is at its reset value and TE = 0;
  - the TE copy is 0 after any reset edge either way.

  All three are kept because the RTL has them and spec.md states the first two.
- Q4. Added "Its value before the first rising edge is undefined" for the TE copy (rules L34). spec.md does not say it.
  It cannot affect an output, because TE = 0 during the initial reset.
- Q5. The labels "TS restart" (CTRL) and "00 hold" (DIR) are kept from spec.md's encodings. They name fields, but
  could be read as summaries of the TMR rules.
- Q6. The self-check model is mine. An independent-reader check (fresh agents that see only spec_rules.md, as done for
  oc_sasc) has not been done for this spec.

## Review

Second agent: adversarial review of `designs/ef_tmr32/spec_rules.md` against the RTL, diff.json, spec.md and
RULES_STYLE.md. Scratch files are under
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_ef_tmr32/review/`
(repository mounted read-only in Docker; the draft as it was before the review is saved there as
`spec_rules_before_review.md`). "rules Lnn" below means spec_rules.md after this review (no line numbers shifted).

### R.1 What was checked

- Correctness: every rule against the RTL. No wrong rule found. Reset kind: every register and piece of state except
  the TE copy is reset asynchronously (`posedge ... or negedge` with the reset branch first: RTL 152-153, 169-170,
  212-213, 226-227, 285-286, 294-295, 307-308, 316-317, 324-325, 329-330, 336-337, 343-344, 467-555); reset values 0,
  except the prescale counter 1 (153) and the count direction up (227); the TE copy has no reset (36-38); no `initial`
  block and no declaration initializer in the file. Widths and write slices (469-546). Wrap-around: TMR and
  RELOAD - 1 in 32 bits (164, 196, 198, 204, 209); the prescale and dead-time counters decrease only from nonzero
  values (155-157, 311-314). Priorities: TMR (215-223 with 184-210), count direction (229-246), running flag
  (172-178), PWM state: fault before event (288-292, 297-301), fault latch: set before clear (346-349), armed bit
  (339-342), RIS: clear before set (558-567), IC self-clear (544-547). Event decode (262-283), output stage
  (324-332), outputs (353-354, `^` binds tighter than `&&`), flags (162-167, 355-357), PRDATA mux (603-619: only
  PADDR[15:0], zero extension, IC not in the mux, 0xDEADBEEF default), PREADY (621), clock gate a wire (46-73; no
  `CLKG_*` macro is passed by `scripts/sim.py` or `scripts/diffcheck.py`).
- Completeness: state and logic that can reach an output under the hidden stimulus, and the rule that decides it:
  RELOAD, PR, CMPX, CMPY, CTRL, CFG, PWM0CFG, PWM1CFG, PWMDT, PWMFC, IM, GCLK (rules L38, L44-61), IC (L155), RIS
  (L157), MIS and IRQ (L159), TMR (L81-91), the prescale counter and ticks (L65-67), the count direction, running
  flag and TE copy (L73-107), MX, MY, TO (L111-115), the PWM states (L119-130), the dead-time counter and delayed PWM0
  state (L132-134), the output stage (L136-139), pwm0 and pwm1 (L141-144), the fault latch and armed bit
  (L148-151), PRDATA (L40), PREADY (L23). Not connected to any output: `apb_re`, the `PED`/`NED` macros. Cases the
  hidden stimulus produces (counts from `replay_bus.py` over the 6 hidden runs): setup and idle cycles with junk
  PENABLE, PWRITE, PADDR and PWDATA; misaligned, near-miss, random 16-bit and aliased addresses (269 aliased writes
  to W/RW offsets, 66 to R offsets, 85 to no offset); writes to R offsets (857) and to values that are no offset
  (971); reads of IC; 41 random resets of 1 or 2 cycles (asynchronous reset in the first reset cycle; the TE copy
  keeps its value until the edge, then takes TE = 0); the init writes after every reset; 164 CTRL writes with
  TS = 1; pwm_fault pulses; GCLK 0 and 1; all DIR codes, periodic and one-shot; events on one edge (a start on a tick,
  a fault and a latch clear, an IC clear and a flag, a bus write and a rule that reads the same register: values
  before the edge). Unusual values: RELOAD = 0 (RELOAD - 1 = 0xFFFFFFFF), PR = 0, PWMDT = 0, CMPX = CMPY, random
  32-bit data on 15% of writes.
- Ambiguity and style: the deletion test, and a second-reader reading of every sentence. Findings in R.2 and R.5.

### R.2 Changes to spec_rules.md

| # | Kind | Before | After | Evidence |
|---|---|---|---|---|
| R1 | ambiguous | L38 "A write to a register whose access is R, or to an address that equals no offset in the register map, has no effect." | "A write to a register whose access is R, or with a value of PADDR[15:0] that equals no offset in the register map, has no effect." | "address" can be read as the whole 32-bit PADDR. Then an aliased write such as PADDR = 0x0001_0004 is "an address that equals no offset" and has no effect, which contradicts the sentence before it. The RTL decodes only PADDR[15:0] for writes (469-546). The hidden stimulus makes 269 aliased writes to W/RW offsets. `model_review.py` with VARIANT=alias_write_noeffect (only that change) has 6,513 mismatches on the hidden stimulus. The new wording uses the terms of the PRDATA sentence (L40). |
| R2 | missing rule | L38: no update rule for the bus registers at edges without a write | appended "RELOAD, PR, CMPX, CMPY, CTRL, CFG, PWM0CFG, PWM1CFG, PWMDT, PWMFC, IM and GCLK keep their values at every rising edge that does not write them." | The spec stated what these registers do at a write edge only; IC is the one register with a stated return to 0 (L155), and nothing said the others hold. The natural misreading is TS ("restart", CTRL bit 1) as a self-clearing command bit. RTL: each of the 12 registers has only a reset branch and a write branch (467-534, 541-543). The hidden stimulus writes CTRL with TS = 1 164 times. VARIANT=ts_selfclear (TS returns to 0 at every edge that does not write CTRL): 4,343 mismatches. |
| R3 | missing rule (undefined storage) | L32 ended "...rising edges that end a cycle in which PRESETn is 1."; L34 "Its value before the first rising edge is undefined." | L32: appended "Its value at power-up is undefined."; L34: "Its value at power-up is undefined." | No initial value anywhere in the RTL. `probe/test_probe.py::probe_powerup` (PRESETn = 1 from t = 0, never reset; output in `probe/probe_output.txt`): PRDATA is X in every bit of every R/RW register, IRQ, pwm0 and pwm1 are X, PREADY is 1, IC and 0x0030 read 0xDEADBEEF; a write of 0x1234 to RELOAD before any reset is carried out and reads back 0x1234, so "at power-up" is right and "until the first reset" would be wrong; the first reset cycle shows the reset values at once. The TE copy is still X after 13 cycles without reset (CTRL never reset or written) and 0 after the first edge in reset, so the old wording, which implied a defined value after the first rising edge, was not exact. Not reachable by the hidden comparison (it starts after the first reset edge); it matters for a suite that reads the design before resetting it. |
| R4 | ambiguous | L65 "if TE = 1 it takes the value of PR when it is 0" | "if TE = 1 it takes the value of PR when the prescale counter is 0" | "it" can be read as PR. The RTL tests the counter (151, 155-157). VARIANT=prc_pronoun (TE = 1: takes PR when PR is 0, otherwise decreases by 1 modulo 2^16): 12,168 mismatches. |
| R5 | ambiguous | L132 "it takes the value of PWMDT if it is 0" | "it takes the value of PWMDT if the dead-time counter is 0" | "it" can be read as PWMDT. The RTL tests the counter (310-314). VARIANT=dtc_pronoun: 367 mismatches. |
| R6 | repetition removed | L20 "Address. Only bits [15:0] are decoded; bits [31:16] are ignored." | "Address. Only bits [15:0] are decoded." | The removed clause restates the first one (RULES_STYLE: remove repetitions); after R1 every rule names PADDR[15:0] (L38, L40). Behavior unchanged. Same change as R2 of the ef_gpio8 review. |

No consequence, example or hint was added.

### R.3 Simulation evidence

| Check | Stimulus | Result |
|---|---|---|
| `model_review.py`: the reviewer's model of the reviewed text, written separately from the drafter's | hidden settings (6 runs x 6000 cycles) | 179,970 values, 0 mismatches |
| same | `--runs 24 --salt review1` | 719,880 values, 0 mismatches |
| same | drafter's `stress/diff_stress.json`, salt review1 (12 runs x 8000) | 479,940 values, 0 mismatches |
| same, in the drafter's 8 directed tests (`directed/`, coverage asserts replaced by a shim in `model_review_cov.py`) | `test_directed.py` | 8 of 8 pass, no mismatch |
| VARIANT=alias_write_noeffect (R1 misreading) | hidden settings | 6,513 mismatches (PRDATA 1,871, IRQ 2,387, pwm0 1,199, pwm1 1,056) |
| VARIANT=ts_selfclear (R2) | hidden settings | 4,343 mismatches |
| VARIANT=prc_pronoun (R4) | hidden settings | 12,168 mismatches |
| VARIANT=dtc_pronoun (R5) | hidden settings | 367 mismatches |
| `probe/test_probe.py` | PRESETn = 1 from t = 0, then one reset cycle | see R3 |
| `replay_bus.py` (bus and reset stimulus only, no simulator; it reproduces the drafter's counts of 335 aliased writes to offsets and 1,056 writes to no offset) | hidden seeds | write accesses outside reset: RW offsets 3,254 + 253 aliased, W (IC) 272 + 16, R 857 + 66, no offset 971 + 85; CTRL with TS = 1: 164; random resets: 41 |

### R.4 Drafter's findings after review

- D1 to D5: agree. spec_rules.md matches the RTL in each case (D1 rules L106, D2 L83-85, D3 L95, D4 L119, D5 L32);
  the reviewer's model implements each and passes the drafter's directed tests for them.
- D6: agree with the derivation from RTL 153 and 159 (not simulated by the reviewer either). The sentence is not in
  spec_rules.md.
- Q2 and Q5: agree with keeping the phrases (U2, U4).
- Q3: agree that the three rules change no output, by this argument: every rising edge in reset sets the TE copy to
  TE = 0 (CTRL is reset asynchronously), so it is 0 after any reset; TE can only go from 0 to 1 through a start cycle,
  which sets the running flag, so the flag's value while TE = 0 is never used; the first cycle after a reset sees only
  reset values (TE, P0E, P1E, P and DIR all 0), so a tick there would change no state.
- Q4: superseded by R3.
- Q6: still open (U7).

### R.5 Unresolved (judgment calls, not changed)

- U1. "(either count direction)" (L123, L126) follows from the condition column, which has no direction term. Kept as
  a rule-out of the reading that the zero and reload events depend on the direction, as spec.md has it. The
  drafter's broken copy "E0 needs direction up" differs from the RTL in 548 values on the hidden stimulus, so the
  phrase does help a reader avoid an observable mistake.
- U2. "whatever the value of TE" (L67): kept as a rule-out (drafter's Q2).
- U3. "and does not depend on PSEL, PENABLE or PWRITE" (L40) restates "In every cycle" in the next sentence. Kept, as
  in the reviewed ef_gpio8 spec ("whatever the values of PSEL, PENABLE and PWRITE").
- U4. The labels "00 hold" and "1 TS restart" (L51-52) name encodings. "hold" is not exact for DIR = 00: a start
  cycle still sets TMR to 0 (L84) and ticks set the count direction up (L99). The numbered rules decide; changing an
  encoding label was not judged a minimal fix.
- U5. "PRESETn does not affect it" (L34), "There is no error response." (L38), "IC is written like the other
  registers" (L155), PWM1CFG "All 16 bits are stored and read back; only bits [11:0] are used." (L54) and GCLK "It
  is stored and read back and has no other effect." (L61) each restate a rule or rule out a default (unused bits read
  as 0, a working clock gate). Kept under the RULES_STYLE keep list (reset conventions, error responses, field
  layout, rule-outs).
- U6. How an undefined value acts in the rules (power-up, before any reset or write) is not stated, as in spec.md.
  Not reachable by the hidden comparison; a suite has to reset first.
- U7. Drafter's Q1 (give spec.md the restart rule) and Q6 (independent-reader check) remain open. The reviewer's
  model is not an independent-reader test either: the reviewer had read the RTL.
