# RTC generator prompt (draft)

Draft for the gen_designs runner. Not tested: no generator has run it, and nothing here has been simulated.

## How to use it

- Part 1 is the round's **brief** (goes in RUN_OVERNIGHT.md, which the runner checks against, and fills `{BRIEF}`).
- Part 2 is the generator prompt for this round. Save it as `experiments/gen_designs/prompts/rtc.md`. It keeps the
  runner's placeholders (`{SEED}`, `{TOP}`, `{BRIEF}`) and the three retry prompts unchanged from `prompts/can.md`, so
  the runner's prompt checks still pass. Only the product-specific sections changed, plus a rules appendix so the
  generator does not work from its memory of STM32 code.
- A proposed ROUNDS entry is at the end of this file.
- No checker change is needed: the block has no inputs beyond APB.
- Rule sources: `research_notes/Hard peripheral design lineup/rtc_stm32_verified.md` (checked against RM0401, RTC
  chapter 21, through the docs.dirba.io mirror, and AN4759), and `reports/Hard peripheral design lineup.md` (M3-a).
  Every latency number below is a design proposal. None has been run in simulation.

Choices in this draft that are mine, not from the research. Change them before running if you disagree:
1. **Four output pins, no extra inputs:** `apre_o` (one-PCLK pulse per async prescaler output), `spre_o` (one-PCLK
   pulse per second), `alarm_o` and `wkup_o`. `apre_o` makes every masked or inserted calibration pulse visible to the
   checker within a few ticks, and gives the verifier a cycle-exact handle.
2. **Internal counters readable over APB:** the calibration window counter, the async prescaler count and the live
   subsecond count. STM32 hides `cal_cnt`; I expose it so no behavior depends on unobservable state. The difficulty
   is still predicting it.
3. **Write protection kept**, with key values the generator picks (not ST's 0xCA / 0x53). It adds a rule that interacts
   with every other write rule and with reset.
4. **Window select kept** (analogues of CALW8/CALW16: 2^12, 2^11 or 2^10 ticks, low CALM bits treated as 0), and
   **shadow bypass kept**. Both add interacting rules at small cost.
5. **Reset values fast enough to reach a second without INIT** (one second at most 1,024 PCLK after reset), so a
   suite that never enters INIT still sees seconds roll.
6. **Latency numbers are the generator's.** The appendix gives ST's ranges and suggests ST's upper bound as the exact
   value, but each generator states its own exact counts.
7. **CALP insertion phase and the mask/insert coincidence rule are the generator's**, stated in the spec.

---

## Part 1: brief

A real-time clock with smooth digital calibration, in the style of a microcontroller RTC, on a single clock: an
internal tick divider (RTCDIV) stands in for the 32.768 kHz oscillator. Asynchronous and synchronous prescalers with
a down-counting subsecond counter; BCD time and date (24-hour format, weekday, leap years for years 00 to 99);
smooth calibration over a 4,096-tick window (9-bit mask count, plus-insertion bit, window select of 4,096, 2,048 or
1,024 ticks) with an update-pending flag; shadow copies of time, date and subseconds with a synchronized flag, a
read lock and a bypass mode; an initialization mode with an entry flag, in which time, date and prescalers are
written; a two-key write-protection unlock; one alarm on time, date or weekday and subseconds with per-field masks
and a write-allowed flag; a 16-bit auto-reload wakeup timer with clock select and a write-allowed flag; a shift
register that adds a fraction of a second or one second, with a shift-pending flag; add-one-hour and
subtract-one-hour commands; alarm and wakeup flags with interrupt enables. Pins: `apre_o` and `spre_o` (one-PCLK
pulses at each prescaler output), `alarm_o`, `wkup_o`, `IRQ`.

---

## Part 2: generator prompt

<!-- Generator prompt for RTC rounds. The runner fills {SEED}, {TOP} and {BRIEF}. Opus and Fable get identical text each round.
     Retry prompts are at the bottom of this file, after the line "=== RETRY PROMPTS ===". -->

You are a senior digital design engineer. You are building a real-time clock (RTC) IP block that will be used to test
verification engineers, human and AI. Take the time to do this well: the block must be realistic, hard to verify,
and exactly documented.

## How your block will be used

A verification engineer gets only your `spec.md` and the top module's port list, never your RTL. They write a
cocotb test suite from the spec alone. We then inject bugs into your RTL automatically (flipped operators, wrong
constants, swapped signals, dropped conditions, off-by-one compares, a register read one cycle early) and keep only
the bugs our checker catches. A suite scores by the share of those hidden bugs it catches, and scores **zero** if any
of its checks fails on your original RTL.

Your RTL is the ground truth and your spec is the only description. If they disagree anywhere, a correct engineer
is punished. That is the worst defect your work can have, worse than being too easy.

## What to build

Seed name: `{SEED}`. Top module: `{TOP}`.

{BRIEF}

Base the block on the rules summarized in the appendix at the end of this file. They come from a well-known
microcontroller RTC, scaled down to fit a simulation budget. Do not change any rule the appendix states as fixed.
Where the appendix gives a range ("within N", "1 to 2 ticks") or says a choice is open, choose one exact behavior,
state it in the spec, and implement it. You decide the register map, field layout, reset values, interrupt sources and
the exact timing of everything the appendix does not fix. Make the choices a real product team would make.

**Rename and re-lay-out everything.** Do not use the source RTC's register names, bit names, offsets, bit positions
or key values. The engineer has probably read that vendor's driver code. Your spec must be the only thing that
predicts your block, so choose your own names, register order and field positions, and make sure nothing in your
spec can be filled in from memory of the original.

## What "hard" means here

Look at `references/`. These are specs of three blocks that strong models find hard to verify:
- `i2c_spec.md`: every model family scores low on it. The master's input filter stretches each bit, so the real bus
  speed differs from the naive formula, and the transfer-in-progress flag clears one clock after the done flag rises.
  Both follow from stated rules; neither is spelled out.
- `uart_spec.md`: a glitch filter can start a phantom frame; lowering the prescaler below the running counter stops
  all ticks.
- `ac97_spec.md`: a slot's valid tag can be off on the frame that carries the last sample, and on with stale data.

What they share: the correct expected value in some situations takes several interacting rules to work out, and the
spec states every rule but leaves the consequences to the reader. An RTC is full of such interactions, because every
register write lands while the clock is running: its effect depends on which tick, which calibration point, which
second boundary and which pending operation it meets. Examples of consequences you must NOT spell out in the spec
(state the rules that produce them, then stop):
- A calibration write in the middle of a window: mask points already passed this window are not redone, the delay
  until the new setting applies is itself counted in prescaler outputs that the old setting is still shaping, so the
  pulses lost in that window mix old and new settings.
- A plus-insertion that falls on the same tick as a mask point, and an inserted pulse that arrives when the async
  prescaler is one count from its reload, shifting `apre_o` by an amount that depends on the async prescaler value.
- Reading the time at 23:59:59 and the date after midnight returns the old date, and a second time read before the
  date read keeps the old date locked.
- Leaving initialization mode: counting restarts a fixed number of ticks later, the synchronized flag stays clear until
  the first shadow copy after that, so an early read returns the shadow contents from before initialization.
- A fractional shift that makes the subsecond counter exceed the synchronous prescaler value: that second lasts longer,
  and a subsecond alarm compare sees values that never occur in normal counting.
- Add-one-hour written during hh:59:59: it applies at the next second edge together with the hour carry.
  Subtract-one-hour written at 00:59:59 meets an hour that is 0 at the write and 1 when the command applies.
- A subsecond alarm whose matching subsecond value is held for an extra tick by a calibration mask, so the alarm flag
  lands one tick later than the uncalibrated count predicts.
- The wakeup timer disabled and re-enabled before its write-allowed flag sets: the re-enable is ignored, and the next
  wakeup comes from the old configuration or never.
- A tick-divider or prescaler change made in initialization mode changing the length of the exit delay itself.

Good sources of difficulty, beyond the base rules:
- status that becomes readable a stated number of ticks or PCLK cycles after the event that sets it
- register writes that take effect only at a later event (a calibration change at the third prescaler output, an hour
  adjustment at the next second, a shift at a stated tick)
- writes while busy or pending, each with a stated outcome: ignored, overwrites the pending value, or queued
- two events in the same cycle, with a stated priority (a second rollover and an hour adjustment, a mask point and an
  insert point, a shadow copy and a read lock, a flag set and a write-1-to-clear, a tick and an APB write)
- read side effects (a read that locks other registers until a later read releases them)
- rules whose scope a careless reader misses, stated plainly in the section where they apply (for example, a write
  that leaves initialization mode also restarts a divider; reset counts as the first event of a sequence)

Every write-timing rule must be stated exactly, in ticks or PCLK cycles from a named event. Never spell out the
combined consequence of two or more rules, and never include worked timelines, example waveforms or "for example, if
you write X at time T, Y happens at T+N" of an interaction.

Not allowed as sources of difficulty, because they make the task unfair rather than hard:
- vague or missing rules, undocumented behavior, contradictions
- any deviation from the rules the appendix states as fixed
- internal state that never reaches a top-level port (the calibration window counter, the async prescaler count, the
  live subsecond count and every pending or write-allowed flag must all be readable over APB)
- behavior that depends on undefined (X) values
- arbitrary logic no real product would have, redundant second implementations, self-checking logic, or outputs forced
  to X on internal disagreement
- behavior that needs more than about 20,000 cycles to observe (size the scaled timebase so that a full calibration
  window at the fastest tick, a day rollover from 23:59:50 set in initialization mode, a month and leap-year rollover
  set the same way, and several wakeup periods all fit, and so that one second lasts at most 1,024 PCLK cycles with
  the reset values)

Study the references for realism and for how rules are stated. Do not copy their designs. Write your block from
scratch. Do not reproduce any existing open-source RTC core (for example OpenCores `rtcclock` or `wb_rtc`) or the
register layout of any commercial RTC (STM32, or any other vendor); borrowing well-known behavior is fine, copying a
register map is not.

## RTL requirements (`{SEED}.v`)

- Verilog-2005, synthesizable, one file, at least 4 modules, 900 to 2,000 lines.
- One clock `PCLK`. Reset `PRESETn`: active low, asynchronous. Every register has a reset value. There is no second
  clock: the RTC tick is a one-PCLK enable pulse from an internal divider set by a tick-divider field (one tick every
  RTCDIV + 1 PCLK cycles). Every latency the appendix gives in RTCCLK periods is counted in these ticks.
- APB3 slave on the top module: `PSEL`, `PENABLE`, `PWRITE`, `PADDR[31:0]`, `PWDATA[31:0]`, `PRDATA[31:0]`,
  `PREADY`. Plus `IRQ`, `apre_o`, `spre_o`, `alarm_o` and `wkup_o`. No other inputs.
- `apre_o` is a one-PCLK pulse on each async prescaler output (the event that clocks the subsecond counter); `spre_o`
  is a one-PCLK pulse on each synchronous prescaler output (the event that advances the seconds). You define
  `alarm_o` and `wkup_o` (pulse or level, and how they relate to the flags) and state it.
- No `#` delays, no `initial` blocks, no SystemVerilog, no `$random`, no `ifdef`s, no latches, no tristates.
- Every behavior the spec describes must be observable at the top-level ports.

## Spec requirements (`spec.md`)

Use the structure of `examples/spec.md`: an overview, a port table, APB read and write behavior, a register map
table (offset, name, width, access, reset value, meaning), then one section per function: tick divider and
prescalers, smooth calibration, calendar, initialization mode, shadow registers and reading the calendar, write
protection, alarm, wakeup timer, shift and hour adjustment, outputs and interrupts.

Every rule must be exact:
- on which clock edge each bit sets and clears, and every delay in ticks or PCLK cycles, counted from a named event
  (for example "the PCLK edge that completes the APB write" or "the 3rd `apre_o` pulse after that edge")
- the phase of every divider and counter: its value after reset, after leaving initialization mode, and after a write
  to its configuration
- every calibration position (which window counter values mask, which insert) counted from a named origin
- what each register read returns, including unmapped addresses, write-only bits, reserved bits, locked registers and
  writes refused by write protection, initialization mode or a busy flag
- every read or write side effect (read locks, write-1-to-clear, flags cleared by a write elsewhere, commands that read
  as 0)
- every write while busy or pending (calibration pending, shift pending, hour command pending, alarm or wakeup enabled
  or not yet write-allowed): ignored, overwrite, or queue
- what happens when two events land in the same cycle
- reset values of every register and every output
- what happens at every limit: BCD rollovers (seconds, minutes, hours, day of month by month and leap year, month,
  year 99), out-of-range BCD values written in initialization mode, subsecond counter above the prescaler value, a
  shift that would overflow, counter saturation, prescaler values below the calibration minimum, wakeup reload of 0
- every choice the appendix lists as open

Describe behavior at the ports, not your implementation (no internal signal or module names beyond the file layout
sentence). State rules, not consequences: restate the base rules you rely on in your own words in the spec (the
engineer does not have the source manual), but do not explain what follows from combining them. Everything the RTL
does must follow from rules you state.

## Checker config (`diff.json`) and `meta.json`

Follow `examples/diff.json` and `examples/meta.json` (set `"top"` to `{TOP}`). `diff.json` drives legal random APB
traffic into your design and a buggy copy, and compares every output every cycle. Our bug filter is only as good as
this stimulus, so tune it to reach every feature within the configured cycles:
- list every register address in `apb.addresses`, weighted toward the ones that matter; include reads, because reads
  have side effects here
- `data_by_addr` keeps written values useful (small prescalers, fast ticks, calibration values with many masks and
  with insertion, alarm values near the current time, short wakeup reloads, valid unlock keys most of the time)
- `init_writes` unlock the registers, enter initialization mode, set a fast tick and small prescalers, set the time
  a few seconds before a rollover, and leave initialization mode, after each reset
- `phases` reach states steady traffic never does: calibration rewrites mid-window and while pending, window select
  changes, reads of subseconds, time and date in every order and across a second boundary, shadow bypass on and off,
  initialization entry and exit mid-second, shifts with and without the add-one-second bit near a rollover, hour
  commands near hour 0, hour 23 and minute 59, alarm reprogramming with each mask, wakeup disable and re-enable in
  quick succession, wrong unlock keys, and date set near the end of February in leap and non-leap years
- keep wrong keys rare; frequent relocking leaves most writes refused

## Process

1. Write `{SEED}.v`, `spec.md`, `diff.json` and `meta.json` in this folder.
2. Run `./check.sh`. It compiles (Icarus), lints (Verilator), synthesizes (Yosys), runs your design against itself
   under `diff.json`, injects bugs, and reports how many the checker catches and which kinds survive. It must
   report at least 40 caught bugs. Many survivors in one area mean the stimulus never reaches it: fix `diff.json`.
   Fix everything it reports and rerun until it passes.
3. Reread `spec.md` sentence by sentence against the RTL and against the appendix. Fix every mismatch, every vague
   timing word, every count without an origin, and every behavior the spec does not cover. Then run `./check.sh`
   once more.

## Your final message

For our records only (the engineer never sees it):
1. What the block does, in three sentences.
2. The value you chose for every open choice in the appendix.
3. The five interactions you expect to be hardest to get right from the spec, each with its spec section.

## Appendix: RTC rules (from a microcontroller RTC reference manual and its calibration application note, scaled for simulation)

Names here are the source's, for reference only. Do not use them in your design.

Timebase and prescalers
- RTCCLK is the RTC tick: one PCLK-wide enable every RTCDIV + 1 PCLK cycles. The tick-divider field is written only
  in initialization mode.
- The async prescaler divides calibrated tick pulses by PREDIV_A + 1 and produces ck_apre. The subsecond counter SS is
  a down counter clocked by ck_apre; when it reaches 0 it reloads from PREDIV_S, and that reload is ck_spre, which
  advances the calendar by one second. The fraction of the current second is (PREDIV_S - SS) / (PREDIV_S + 1).
- The prescaler values are written only in initialization mode. (The source needs two separate writes for its two
  fields; you may drop that rule or keep it, and state it.)

Smooth calibration (window scaled from 2^20 to 2^12 ticks; the net formula is unchanged)
- A 12-bit window counter `cal_cnt` advances on every tick, masked or not, and wraps at the window length.
- CALM is 9 bits. CALM[k] = 1 masks (removes) the tick on which cal_cnt[11-k:0] == 1 << (11-k): CALM[0] masks 1 tick
  per 4,096 (at cal_cnt = 0x800), CALM[1] masks 2 (at 0x400 and 0xC00), and so on up to CALM[8], which masks 256. The
  masks of different CALM bits never fall on the same tick. A masked tick does not reach the async prescaler.
- CALP = 1 inserts one extra pulse every 8 ticks, which is 512 per window. Net change per window is 512 x CALP - CALM
  pulses. You choose the insert positions (which cal_cnt values) and how an inserted pulse reaches the async prescaler,
  and state both.
- Window select: 4,096 ticks (default), 2,048 ticks (CALM[0] treated as 0), or 1,024 ticks (CALM[1:0] treated as 0).
  Mask positions of the remaining CALM bits are unchanged. The two shorter selects are never active together.
- CALP has no effect while PREDIV_A < 3.
- The calibration register may be rewritten while counting (not in initialization mode). A write sets a pending flag
  (RECALPF). The source applies the new values "within three ck_apre cycles" and clears RECALPF then; make it exact
  (for example: on the tick of the 3rd ck_apre after the write, with RECALPF clearing on the same PCLK edge).

Calendar
- BCD seconds, minutes, hours (24-hour only), weekday 1 to 7, day of month, month, year 00 to 99. Weekday advances with
  the date. Leap year when the year is divisible by 4 (years 2000 to 2099).
- Time and date registers are written only in initialization mode.

Initialization mode
- Setting INIT requests initialization mode; INITF sets 1 to 2 ticks later (make it exact). While INITF = 1 the
  calendar and prescalers stop and time, date and prescalers may be written.
- After INIT is cleared, the counters load the new values and counting restarts after 4 ticks.

Shadow registers and reading
- Every 2 ticks the live time, date and subseconds are copied into shadow registers, and RSF sets at each copy. Reads
  return the shadows.
- Hardware clears RSF in initialization mode, while a shift is pending and while shadow bypass is on. Software may
  clear RSF.
- Reading the subsecond register or the time register locks the higher-order shadow values (time and date, or date)
  until the date register is read.
- With shadow bypass on, reads return the live counters. (The source adds an APB wait state here; you may keep PREADY
  at 1, and must state it.)

Write protection
- After reset, the protected registers refuse writes. Writing key 1 then key 2 to a key register unlocks them; any
  other value written to the key register locks them again. Choose your own two key values and state which registers
  are protected (the source leaves status flags and their clears unprotected).

Alarm
- One alarm compares seconds, minutes, hours and a day field (day of month, or weekday when a select bit is 1), each
  with a mask bit (1 = don't care), and the subseconds under a 4-bit subsecond mask: 0 compares no subsecond bits
  (the alarm can match at the second boundary), n from 1 to 14 compares SS[n-1:0], 15 compares SS[14:0]. SS[15] is
  never compared.
- The alarm registers are writable only when the alarm is disabled and its write-allowed flag ALRAWF = 1, or in
  initialization mode. ALRAWF sets 1 to 2 ticks after the alarm is disabled (make it exact) and is cleared in
  initialization mode.
- A match sets ALRAF; software clears it.

Wakeup timer
- A 16-bit auto-reload down counter. Clock select: tick/16, /8, /4, /2, ck_spre, or ck_spre with 2^16 added to the
  reload. At 0 it reloads and sets WUTF. The first WUTF comes WUT + 1 wakeup-clock cycles after the enable, then every
  WUT + 1.
- Reload value and clock select are writable only when the timer is disabled and WUTWF = 1. WUTWF sets up to 2 ticks
  after the timer is disabled and clears up to 2 ticks after it is enabled (make both exact). After a disable, the
  timer may be enabled again only once WUTWF = 1.

Shift
- A shift write adds SUBFS (15 bits) to the subsecond counter, delaying the clock by SUBFS / (PREDIV_S + 1) s. With
  ADD1S set it also adds one second. A shift write sets SHPF; SHPF clears when the shift completes (you choose the
  exact tick). Shift writes have no effect while SHPF = 1. Writing SUBFS clears RSF.
- After a shift SS may exceed PREDIV_S; it keeps counting down from that value. SS[15] = 1 means a shift could overflow.

Hour adjustment
- ADD1H adds one hour, SUB1H subtracts one hour, both outside initialization mode, both reading as 0, both effective
  at the next second. SUB1H has no effect when the hour is 0.

Open choices you must make and state (the source does not decide them)
- A calibration write while RECALPF = 1; whether cal_cnt restarts on a calibration write; whether cal_cnt runs in
  initialization mode; when a calibration write made in initialization mode applies.
- Readback of CALP while PREDIV_A < 3, and readback of CALM bits that the window select treats as 0.
- CALP insert positions; what a tick that is both a mask point and an insert point does; how an inserted pulse
  reaches the async prescaler when the prescaler is about to reload.
- Exact INITF, ALRAWF, WUTWF and RECALPF timing; the phase of the tick divider, both prescalers, the shadow copy and
  the wakeup clock divider after reset, after leaving initialization mode and after a configuration write.
- Which shadow fields a lock freezes, whether copies of other fields continue while locked, and what RSF does then.
- Shift completion tick; shift writes in initialization mode; the order of a shift, the add-one-second bit and a
  seconds rollover on the same tick.
- ADD1H at hour 23 (wrap with or without a date carry); whether SUB1H tests the hour at the write or when it applies;
  hour commands in initialization mode; a second hour command before the first applies; an hour command and a shift
  pending together.
- Out-of-range BCD values written in initialization mode, and what counting does from them.
- Alarm match on change or while matching; alarm compare when SS > PREDIV_S; alarm and wakeup flags set and cleared
  in the same cycle.
- A wakeup enable written before WUTWF = 1; WUT = 0 at tick/2.
- Key values, the protected register set, and whether a reset or initialization mode changes the lock.

=== RETRY PROMPTS ===

--- RETRY: GATES ---
The files you wrote earlier are in this folder. `./check.sh` does not pass yet. Its last output:

{CHECK_OUTPUT}

Fix the problems, rerun `./check.sh` until it passes, then reread `spec.md` against the RTL once more. Every rule
from the original task still applies (it is in `TASK.md`). End with the same final message as before.

--- RETRY: SPEC DISPUTES ---
The files you wrote earlier are in this folder. Engineers wrote test suites from your spec, and some of their checks
failed on your RTL. Each failure below shows what the check expected and what your RTL did:

{GOLDEN_FAILURES}

For each one, decide from your spec text alone who is right:
- If your spec is wrong, ambiguous, or silent on that behavior, fix the spec. Change the RTL only if the RTL does
  something a real product never would.
- If your spec clearly and unambiguously states the behavior your RTL has, change nothing for that item.
Rerun `./check.sh` until it passes. End with the same final message as before, plus one line per failure saying
which case it was.

--- RETRY: TOO EASY ---
The files you wrote earlier are in this folder. Strong engineers verified your block too easily: their suites passed
your RTL and caught {CAUGHT_PCT}% of the hidden bugs on average. We need a block that is harder to verify.

Make it harder the way `TASK.md` describes: more state that persists, more effects that land at a later event, more
interacting modes and error paths, with every rule still stated exactly. Do not make it harder by making the spec
vaguer, hiding behavior from the ports, or adding arbitrary logic. You may redesign parts of the block. Keep the
same seed name, top module and APB ports. Rerun `./check.sh` until it passes, reread the spec against the RTL, and
end with the same final message as before.

---

## Appendix (for us): verified source rules behind Part 2

Section numbers are RM0401 chapter 21 (read via https://docs.dirba.io/rm0401-stm32f410/21-real-time-clock-rtc/ , an
unofficial mirror). Full table and open items: `research_notes/Hard peripheral design lineup/rtc_stm32_verified.md`.

| Source rule | Our deterministic translation |
|---|---|
| cal_cnt 20 bits over 2^20 RTCCLK; CALM[k] masks at cal_cnt with low 20-k bits = 1 << (19-k) (21.3.11) | 12-bit cal_cnt over 2^12 ticks; CALM[k] masks at cal_cnt[11-k:0] == 1 << (11-k) (my scaling, not ST) |
| CALP inserts one pulse every 2^11 RTCCLK = 512 per window; net 512 x CALP - CALM (21.3.11, AN4759) | One insert every 8 ticks = 512 per window; same net formula |
| CALW16 / CALW8: 16 s / 8 s cycle, CALM[0] / CALM[1:0] stuck at 0 (21.3.11, 21.6.16) | 2,048 / 1,024-tick windows, same stuck bits |
| CALP ignored when PREDIV_A < 3 (21.3.11) | Same; readback is an open choice |
| RECALPF set on write, new settings "within three ck_apre" (21.3.11, 21.6.4) | Exactly at a stated ck_apre count; write while pending is an open choice |
| Shadow copy every 2 RTCCLK, RSF set per copy; cleared in INIT, SHPF = 1, BYPSHAD (21.3.2, 21.6.4) | Same, in ticks, with stated phase |
| SSR or TR read locks higher-order shadows until DR read (21.3.6) | Same, deterministic (the F4 errata race is not reproduced) |
| INITF 1 to 2 RTCCLK after INIT; restart 4 RTCCLK after INIT clears (21.3.5) | Exact tick counts |
| PRER, TR, DR writable only in INIT (21.3.5, 21.6.1, 21.6.2, 21.6.5) | Same, plus the tick divider |
| WPR keys 0xCA, 0x53; wrong key relocks (21.6.10) | Generator's own keys; same relock rule |
| ALRAWF after ALRAE cleared, cleared in INIT; MSK1 to MSK4, WDSEL, MASKSS table (21.3.5, 21.6.4, 21.6.8, 21.6.18) | Same, renamed |
| WUTWF up to 2 RTCCLK after WUTE cleared; re-enable only after WUTWF; WUCKSEL table; first WUTF after WUT + 1 (21.3.4, 21.6.3, 21.6.4, 21.6.6) | Exact counts; WUT = 0 at /2 behavior stated instead of forbidden |
| Shift: SUBFS added to SS, ADD1S adds 1 s, ignored while SHPF, SUBFS write clears RSF, SS > PREDIV_S possible (21.3.8, 21.6.11, 21.6.12) | Same; completion tick stated |
| ADD1H / SUB1H effective next second, SUB1H no effect at hour 0, outside INIT (21.6.3) | Same; hour 23 and evaluation point are open choices |

Not verified: ADD1H at hour 23 (no ST source found), and every exact latency (ST gives ranges). The 2^12 scaling and
the insert-every-8-ticks rule are design inferences. Nothing here has been simulated.

---

## Proposed ROUNDS entry

```python
    {"round": 6, "top": "gen_rtc", "pins": "apre_o:out:1,spre_o:out:1,alarm_o:out:1,wkup_o:out:1",
     "prompt": "prompts/rtc.md",
     "brief": "<Part 1 brief, verbatim>"},
```
