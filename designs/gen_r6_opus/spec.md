# gen_rtc: real-time clock with smooth digital calibration, APB interface

A real-time clock that runs on a single clock. An internal tick divider stands in for the 32.768 kHz oscillator of a microcontroller RTC: it produces a one-cycle tick every TDIV + 1 PCLK cycles. Ticks pass through a smooth-calibration stage, which can remove ticks and insert extra pulses over a 4,096-tick window, into an asynchronous prescaler. The prescaler's output clocks a down-counting subsecond counter (the synchronous prescaler), and each reload of that counter advances a BCD calendar by one second: 24-hour time, day of month, month, year 00 to 99 with leap years, and weekday.

Software reads the calendar through shadow registers (with read locks and a synchronized flag) or directly (bypass mode), and sets it in an initialization mode. It can shift the clock by a fraction of a second or one second and move it by one hour. The block also has one alarm with per-field masks and a subsecond mask, a 16-bit auto-reload wakeup timer, two-key write protection and an APB3 slave port.

The file `gen_r6_opus.v` contains `gen_rtc` (top level) and the modules `gen_rtc_keyguard`, `gen_rtc_timebase`, `gen_rtc_calendar`, `gen_rtc_shadow`, `gen_rtc_alarm` and `gen_rtc_wakeup`. Tests use only the top-level ports.

## Ports (gen_rtc)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes only on the rising edge of PCLK. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. PADDR[15:2] selects the register; PADDR[31:16] and PADDR[1:0] are ignored. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. There are no wait states, also not for reads in bypass mode. |
| IRQ | out | 1 | Interrupt request (see "Outputs and interrupts"). |
| apre_o | out | 1 | 1 for one cycle after each apre edge (asynchronous prescaler output). |
| spre_o | out | 1 | 1 for one cycle after each spre edge (synchronous prescaler output). |
| alarm_o | out | 1 | 1 for one cycle after each edge on which an alarm match sets ALF. |
| wkup_o | out | 1 | Equal to the wakeup flag WKF. |

During reset, IRQ, apre_o, spre_o, alarm_o and wkup_o are 0 and PREADY is 1. PRDATA follows the read rule below at all times, also during reset, with every register at its reset value.

## Conventions

- An **edge** is a rising edge of PCLK. A **cycle** is the time between two edges. The value of a register **in a cycle** is the value it took on the edge that starts the cycle. A register that **changes on edge E** has its new value in the cycle that starts at E.
- Unless a rule says otherwise, every condition in a rule of the form "on an edge, if ..." uses the values in the cycle that this edge ends.
- A **tick cycle** is a cycle in which TCNT = TDIV (see "Tick divider and prescalers"). A **tick edge** is the edge that ends a tick cycle.
- A **counting tick** is a tick cycle in which INITF = 0 and RDLY = 0.
- **apre edges** and **spre edges** are defined in "Tick divider and prescalers".
- "The n-th tick edge after edge E" counts only tick edges later than E. E itself is never counted, even when it is a tick edge. The same holds for "the n-th apre edge after E".
- Numbers written 0x... are hexadecimal. A BCD field holds two decimal digits, the tens digit in its upper bits.

## APB writes and reads

- **Write transfer:** a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1 (the access cycle). An accepted write takes effect on the edge that ends the access cycle, called the **write edge**. Every condition that decides whether a write is accepted (WPS, INITF, CALPF, SHPF, ALE, ALWF, WKE, WKWF) uses its value in the access cycle.
- **Read transfer:** a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 0. Read side effects (the shadow locks) take effect on the edge that ends that cycle.
- **PRDATA:** in every cycle with PSEL = 1 and PWRITE = 0 (the setup and the access cycle of a read), PRDATA shows the register selected by PADDR[15:2] as it is in that cycle. In every other cycle PRDATA = 0. Bits that the register tables below do not list read 0. GUARD, NUDGE and every offset from 0x44 up to 0xFFFC read 0.
- A cycle with PSEL = 0 has no effect, whatever the other bus inputs carry. A setup cycle (PSEL = 1, PENABLE = 0) has no effect.
- Writes to read-only registers (SUBSEC, WKCNT, TBASE, LIVE, TRIMACT) and to unmapped offsets are ignored. There is no error response.
- A **refused** (ignored) write changes nothing: no field, flag or counter. The only partial refusals are in MODE: a refused wakeup enable (see "Wakeup timer") and refused hour commands (see "Shift and hour adjustment") leave the rest of the MODE write in effect.
- Ten registers are **protected** (see "Write protection"): a write to them is refused unless WPS = 2 in its access cycle.

## Register map

| Offset | Name | Width | Access | Reset value | Meaning |
|---|---|---|---|---|---|
| 0x00 | MODE | 14 | RW | 0x0000_0000 | Initialization request, shadow bypass, alarm and wakeup enables, interrupt enables, hour commands. Protected. |
| 0x04 | FLAGS | 14 | R / W1C | 0x0000_0030 | Status flags. Writing 1 clears SYNCF, ALF or WKF. Not protected. |
| 0x08 | GUARD | 8 | W | (reads 0) | Write-protection key register. Not protected. |
| 0x0C | DIVIDE | 31 | RW | 0x001F_0701 | Tick divider TDIV, asynchronous prescaler ADIV, synchronous prescaler SDIV. Protected; written only in initialization mode. |
| 0x10 | TIME | 23 | RW | 0x0000_0000 | Time of day, BCD (shadow or live). Protected; written only in initialization mode. |
| 0x14 | DATE | 27 | RW | 0x0601_0100 | Weekday, day, month, year, BCD (shadow or live). Protected; written only in initialization mode. |
| 0x18 | SUBSEC | 16 | R | 0x0000_001F | Subsecond counter (shadow or live). |
| 0x1C | TRIM | 25 | RW | 0x0000_0000 | Calibration setting as last written. Protected. |
| 0x20 | NUDGE | 31 | W | (reads 0) | Shift command. Protected. |
| 0x24 | ALMT | 27 | RW | 0x0000_0000 | Alarm hours, minutes, seconds and their masks. Protected. |
| 0x28 | ALMD | 14 | RW | 0x0000_0000 | Alarm day or weekday and its mask. Protected. |
| 0x2C | ALMS | 20 | RW | 0x0000_0000 | Alarm subseconds and subsecond mask. Protected. |
| 0x30 | WKCFG | 32 | RW | 0xFFFF_0000 | Wakeup reload value and clock select. Protected. |
| 0x34 | WKCNT | 17 | R | 0x0000_FFFF | Wakeup counter. |
| 0x38 | TBASE | 31 | R | 0x0000_0000 | Tick divider count, asynchronous prescaler count, calibration window counter, restart delay. |
| 0x3C | LIVE | 29 | R | 0x00A0_001F | Live subsecond counter and internal sequencing counts. |
| 0x40 | TRIMACT | 25 | R | 0x0000_0000 | Calibration setting currently in use. |

### Register fields

**MODE (0x00)**

| Bits | Name | Meaning |
|---|---|---|
| 0 | INIT | Initialization mode request. |
| 1 | BYPASS | 1 = SUBSEC, TIME and DATE reads return the live counters. |
| 4 | ALE | Alarm enable. |
| 5 | ALIE | Alarm interrupt enable. |
| 8 | WKE | Wakeup timer enable (special write rule, see "Wakeup timer"). |
| 9 | WKIE | Wakeup interrupt enable. |
| 12 | HADD | Write 1: add one hour (command, reads 0). |
| 13 | HSUB | Write 1: subtract one hour (command, reads 0). |

An accepted MODE write stores PWDATA bits 0, 1, 4, 5 and 9 directly. Bit 8 and bits 12 and 13 follow the rules in their sections.

**FLAGS (0x04)**: all bits read-only, except that writing 1 to bit 1, 6 or 7 clears that flag (see each section; writing 0 has no effect). Writes to the other bits are ignored.

| Bits | Name | Reset | Meaning |
|---|---|---|---|
| 0 | INITF | 0 | Initialization mode is active. |
| 1 | SYNCF | 0 | Shadow registers synchronized. W1C. |
| 2 | SHPF | 0 | Shift pending. |
| 3 | CALPF | 0 | Calibration setting pending. |
| 4 | ALWF | 1 | Alarm registers may be written. |
| 5 | WKWF | 1 | Wakeup configuration may be written. |
| 6 | ALF | 0 | Alarm flag. W1C. |
| 7 | WKF | 0 | Wakeup flag. W1C. |
| 8 | HADDP | 0 | Add-one-hour command pending. |
| 9 | HSUBP | 0 | Subtract-one-hour command pending. |
| 11:10 | WPS | 0 | Write-protection state: 0 locked, 1 first key received, 2 unlocked. |
| 12 | TLOCK | 0 | Time shadow locked. |
| 13 | DLOCK | 0 | Date shadow locked. |

**GUARD (0x08)**: [7:0] key value. PWDATA[31:8] are ignored.

**DIVIDE (0x0C)**

| Bits | Name | Reset | Meaning |
|---|---|---|---|
| 7:0 | TDIV | 1 | Tick divider: one tick every TDIV + 1 cycles. |
| 14:8 | ADIV | 7 | Asynchronous prescaler: one apre edge every ADIV + 1 calibrated pulses. |
| 30:16 | SDIV | 31 | Synchronous prescaler reload value. |

**TIME (0x10)**: [5:0] HOUR (HT = [5:4] tens, HU = [3:0] units), [14:8] MIN (MT = [14:12], MU = [11:8]), [22:16] SEC (ST = [22:20], SU = [19:16]).

**DATE (0x14)**: [7:0] YEAR (YT = [7:4], YU = [3:0]), [12:8] MONTH (NT = [12], NU = [11:8]), [21:16] DAY (DT = [21:20], DU = [19:16]), [26:24] WDAY.

**SUBSEC (0x18)**: [15:0] subsecond counter.

**TRIM (0x1C) and TRIMACT (0x40)**: [0] PLUS (insert enable), [5:4] WIN (window select), [24:16] MCNT (mask count).

**NUDGE (0x20)**: [0] ADDSEC (add one second), [30:16] FRAC (fraction to add to the subsecond counter).

**ALMT (0x24)**: [5:0] AHOUR, [14:8] AMIN, [22:16] ASEC (same BCD layout as TIME), [24] HMSK, [25] MMSK, [26] SMSK.

**ALMD (0x28)**: [5:0] ADAY (same layout as DATE DAY), [10:8] AWDAY, [12] DSEL (0 = compare day of month, 1 = compare weekday), [13] DMSK.

**ALMS (0x2C)**: [14:0] ASUB, [19:16] SSM (subsecond mask).

**WKCFG (0x30)**: [6:4] WKSEL (clock select), [31:16] WKRL (reload value). Reset: WKSEL = 0, WKRL = 0xFFFF.

**WKCNT (0x34)**: [16:0] the wakeup counter.

**TBASE (0x38)**: [7:0] TCNT, [14:8] ACNT, [27:16] WCNT, [30:28] RDLY.

**LIVE (0x3C)**

| Bits | Name | Reset | Meaning |
|---|---|---|---|
| 15:0 | SS | 0x001F | Live subsecond counter (whatever BYPASS is). |
| 17:16 | CPCNT | 0 | apre edges counted for a pending calibration setting. |
| 18 | SHPH | 0 | Shadow copy phase. |
| 19 | SHC | 0 | Shift tick count. |
| 21:20 | ALC | 2 | Alarm write-allowed tick count. |
| 23:22 | WKC | 2 | Wakeup write-allowed tick count. |
| 27:24 | WDIV | 0 | Wakeup clock divider. |
| 28 | ISC | 0 | Initialization request tick count. |

## Tick divider and prescalers

**Tick divider.** TCNT (TBASE[7:0]) resets to 0. On every edge, TCNT becomes 0 if the cycle that the edge ends is a tick cycle, or if the edge is the write edge of an accepted DIVIDE write. Otherwise TCNT increments by 1. A tick cycle is a cycle in which TCNT = TDIV. The tick divider runs in every mode, including initialization mode.

**Calibrated pulses.** The calibration stage (see "Smooth calibration") gives each counting tick 0, 1 or 2 pulses for the asynchronous prescaler. A tick cycle that is not a counting tick gives no pulses.

**Asynchronous prescaler.** ACNT (TBASE[14:8]) resets to 0. On the edge that ends a counting tick:

- 0 pulses: ACNT does not change.
- 1 pulse: if ACNT ≥ ADIV, ACNT becomes 0 and the edge is an **apre edge**. Otherwise ACNT increments by 1.
- 2 pulses (possible only when ADIV ≥ 3): the two pulses are counted one after the other on the same edge. If ACNT ≥ ADIV, ACNT becomes 1 and the edge is an apre edge. If ACNT = ADIV − 1, ACNT becomes 0 and the edge is an apre edge. Otherwise ACNT increases by 2 and the edge is not an apre edge.

ACNT also becomes 0 on the edge that leaves initialization mode. It does not change on any other edge.

**Subsecond counter.** SS is a 16-bit down counter (LIVE[15:0], reset 0x001F). On an apre edge, if SS = 0, SS becomes SDIV (bit 15 = 0) and the edge is an **spre edge**; otherwise SS decrements by 1. On the edge on which a shift is applied, FRAC is added after this step (see "Shift and hour adjustment"). SS becomes SDIV on the edge that leaves initialization mode. It does not change on any other edge. When a shift has made SS greater than SDIV, SS counts down from that value by the same rule. While SS ≤ SDIV, the fraction of the current second that has elapsed is (SDIV − SS) / (SDIV + 1).

**Seconds.** Every spre edge advances the calendar by one second (see "Calendar").

**Configuration.** DIVIDE is protected and accepts writes only in a cycle with INITF = 1; any other DIVIDE write is ignored. On the write edge, TDIV, ADIV and SDIV take the written values and TCNT becomes 0 (rule above). From the next cycle on, the new values are used everywhere. The reset values give 2 × 8 × 32 = 512 PCLK cycles per second.

**Pins.** apre_o is 1 in the cycle after each apre edge and 0 otherwise. spre_o is 1 in the cycle after each spre edge and 0 otherwise.

## Smooth calibration

**Settings.** A calibration setting has three fields. PLUS is the insert enable. WIN selects the window: 0 = 4,096 ticks, 1 = 2,048 ticks, 2 or 3 = 1,024 ticks. MCNT is the 9-bit mask count. TRIM holds the setting as last accepted from a write. The **active setting** is the one the hardware uses, readable in TRIMACT. Both reset to all 0.

**Stored value.** On every accepted TRIM write, MCNT bit 0 is stored as 0 if the written WIN is not 0, and MCNT bit 1 is stored as 0 if the written WIN is 2 or 3. All other bits are stored as written, and PLUS is stored as written whatever ADIV is. The active setting always receives this stored value.

**Window counter.** WCNT (TBASE[27:16]) resets to 0. On every tick edge, in every mode and whether or not the tick is a counting tick, WCNT becomes 0 if WCNT ≥ L and otherwise increments by 1. L is 4095, 2047 or 1023 when the active WIN is 0, 1, or 2 or 3. TRIM writes and initialization mode do not change WCNT.

**Mask points.** For k = 0 to 8, a tick cycle is a mask point of MCNT bit k when bits [11−k:0] of WCNT equal 2^(11−k): bit 11−k of WCNT is 1 and every lower bit is 0.

| MCNT bit | Condition on WCNT in the tick cycle | Points per 4,096 values of WCNT |
|---|---|---|
| 0 | WCNT = 0x800 | 1 |
| 1 | WCNT[10:0] = 0x400 | 2 |
| 2 | WCNT[9:0] = 0x200 | 4 |
| 3 | WCNT[8:0] = 0x100 | 8 |
| 4 | WCNT[7:0] = 0x80 | 16 |
| 5 | WCNT[6:0] = 0x40 | 32 |
| 6 | WCNT[5:0] = 0x20 | 64 |
| 7 | WCNT[4:0] = 0x10 | 128 |
| 8 | WCNT[3:0] = 0x8 | 256 |

A tick cycle is **masked** when it is a mask point of an MCNT bit that is 1 in the active setting.

**Insert points.** A tick cycle is an **insert point** when the active PLUS = 1, ADIV ≥ 3 and WCNT[2:0] = 0. While ADIV ≤ 2 there are no insert points.

**Pulses.** A counting tick gives the asynchronous prescaler:

| Masked | Insert point | Pulses |
|---|---|---|
| no | no | 1 |
| yes | no | 0 |
| no | yes | 2 |
| yes | yes | 1 |

Both classifications use WCNT and the active setting in the tick cycle, before WCNT advances on that tick's edge.

**Writing TRIM.** TRIM is protected. A TRIM write:

- with INITF = 1 is accepted. On the write edge, TRIM and the active setting both take the stored value, CALPF becomes 0 and CPCNT becomes 0. A setting that was pending is dropped.
- with INITF = 0 and CALPF = 1 is ignored.
- with INITF = 0 and CALPF = 0 is accepted. On the write edge, TRIM takes the stored value, CALPF (FLAGS[3]) becomes 1 and CPCNT (LIVE[17:16]) becomes 0. The active setting does not change on that edge.

**Applying a pending setting.** On each apre edge in whose cycle CALPF = 1: if CPCNT = 2, the active setting takes the value of TRIM, CALPF becomes 0 and CPCNT becomes 0; otherwise CPCNT increments by 1. CALPF and CPCNT do not change on edges that are not apre edges, except through TRIM writes. The tick cycle that ends on the applying apre edge is classified with the old active setting, and the following tick cycles use the new one.

## Calendar

**Fields.** All calendar fields are BCD (see "Register fields" for positions):

| Field | Range | Notes |
|---|---|---|
| SEC, MIN | 00 to 59 | 3-bit tens, 4-bit units. |
| HOUR | 00 to 23 | 2-bit tens, 4-bit units. 24-hour format only. |
| DAY | 01 to 31 | 2-bit tens, 4-bit units. |
| MONTH | 01 to 12 | 1-bit tens, 4-bit units. |
| YEAR | 00 to 99 | Years 2000 to 2099. |
| WDAY | 1 to 7 | Weekday, a plain 3-bit number. |

Reset value: 00:00:00, WDAY 6, DAY 01, MONTH 01, YEAR 00.

**One second step** changes the live calendar as follows (all arithmetic is BCD):

- SEC: if SEC = 59, it becomes 00 and a minute step follows; otherwise SEC + 1.
- Minute step: if MIN = 59, it becomes 00 and an hour step follows; otherwise MIN + 1.
- Hour step: if HOUR = 23, it becomes 00 and a day step follows; otherwise HOUR + 1.
- Day step: WDAY becomes 1 if it is 7, otherwise WDAY + 1. Then, if DAY is greater than or equal to the last day of MONTH, DAY becomes 01 and a month step follows; otherwise DAY + 1.
- Month step: if MONTH = 12, it becomes 01 and a year step follows; otherwise MONTH + 1.
- Year step: if YEAR = 99, it becomes 00; otherwise YEAR + 1.

**Last day of a month:** 31 for months 01, 03, 05, 07, 08, 10 and 12; 30 for 04, 06, 09 and 11. For 02 it is 29 if YEAR is a leap year and 28 otherwise. YEAR is a leap year when its value is divisible by 4 (00, 04, ..., 96).

**When the live calendar changes:**

1. On every spre edge: one second step.
2. On the edge on which a shift with ADDSEC = 1 is applied: one more second step, after the step of rule 1 if that edge is also an spre edge.
3. On an spre edge with an hour command pending: the hour command, after the steps of rules 1 and 2 (see "Shift and hour adjustment").
4. Accepted TIME and DATE writes.

Nothing else changes the live calendar.

**Writing TIME and DATE.** Both are protected and accept writes only in a cycle with INITF = 1, and only when every field of the written value is valid. Otherwise the whole write is ignored and no field changes. Bits outside the fields are ignored.

- A TIME value is valid when ST ≤ 5, SU ≤ 9, MT ≤ 5, MU ≤ 9, HU ≤ 9, and either HT ≤ 1 or HT = 2 with HU ≤ 3.
- A DATE value is valid when YT ≤ 9 and YU ≤ 9; the month is valid (NT = 0 with 1 ≤ NU ≤ 9, or NT = 1 with NU ≤ 2); the day is valid (DU ≤ 9, and DT = 0 with DU ≥ 1, or DT = 1, or DT = 2, or DT = 3 with DU ≤ 1); and WDAY ≠ 0.
- The day is checked against 01 to 31 only, not against the month or year. WDAY is not checked against the date.

On the write edge of an accepted write, the live fields take the written values. The shadow registers change only by shadow copies.

## Initialization mode

INIT (MODE[0]) requests initialization mode, and INITF (FLAGS[0]) shows that it is active. **Initialization mode** means INITF = 1.

**Entering.** ISC (LIVE[28]) resets to 0. On an edge after which INIT = 0 (because INIT was already 0, or because an accepted MODE write clears it on that edge), INITF and ISC become 0. Otherwise, on a tick edge in whose cycle INIT = 1 and INITF = 0: if ISC = 0, ISC becomes 1; if ISC = 1, INITF becomes 1 and ISC becomes 0. So INITF sets on the 2nd tick edge after the edge on which INIT became 1, unless a MODE write has cleared INIT by then; a write that clears INIT on that tick edge itself also prevents it. Writing INIT = 1 while INIT is already 1 changes nothing.

**While INITF = 1:**

- No tick cycle is a counting tick. ACNT, SS and the live calendar hold, there are no apre or spre edges, and CALPF and CPCNT hold. TCNT, WCNT, SHPH, RDLY and the wakeup timer keep running by their own rules.
- DIVIDE, TIME and DATE accept writes (they accept them only in this mode). The alarm registers accept writes whatever ALE and ALWF are. A TRIM write applies at once.
- NUDGE writes and hour commands are refused.
- No shadow copies are made, SYNCF is 0 and ALWF is 0 (see their sections).

**On the edge on which INITF becomes 1**, a pending hour command is discarded, including one written on that edge.

**Leaving.** Initialization mode is left by an accepted MODE write with INIT = 0 in a cycle with INITF = 1. On its write edge: INITF becomes 0, ACNT becomes 0, SS becomes SDIV and RDLY becomes 4. When INIT is cleared while INITF = 0, none of these happen: INITF stays 0 and counting is not interrupted. This also applies to a write that clears INIT on the edge on which INITF would have set.

**Restart delay.** RDLY (TBASE[30:28]) resets to 0. It becomes 4 on the edge that leaves initialization mode. Otherwise it decrements by 1 on every tick edge in whose cycle RDLY ≠ 0, in every mode (also while initialization mode is requested or active again). A tick cycle with RDLY ≠ 0 is not a counting tick.

**Reset** is not initialization mode: after reset, INITF = 0 and RDLY = 0, so every tick cycle is a counting tick.

MODE is protected, so INIT can be neither set nor cleared while WPS ≠ 2.

## Shadow registers and reading the calendar

**Shadows.** There are three shadow registers: subseconds (16 bits), time (HOUR, MIN, SEC) and date (WDAY, DAY, MONTH, YEAR). Their reset values equal the live reset values (0x001F, 00:00:00, and WDAY 6, 01, 01, 00).

**Reads.** A read of SUBSEC, TIME or DATE in a cycle with BYPASS = 0 returns the shadow. With BYPASS = 1 it returns the live value (SS, or the live calendar) in that cycle. LIVE[15:0] always returns the live SS.

**Copy phase.** SHPH (LIVE[18]) resets to 0 and toggles on every tick edge, in every mode.

**Copy edges.** A copy edge is a tick edge in whose cycle SHPH = 1, INITF = 0, SHPF = 0 and BYPASS = 0. On a copy edge:

- the subsecond shadow takes the value SS has in the cycle that the edge ends;
- the time shadow takes the live time of that cycle, unless the time is locked for this edge;
- the date shadow takes the live date of that cycle, unless the date is locked for this edge.

Changes that the same edge makes to SS or to the live calendar reach the shadows only at a later copy edge.

**Locks.** TLOCK (FLAGS[12]) and DLOCK (FLAGS[13]) reset to 0.

- A read transfer of SUBSEC in a cycle with BYPASS = 0 sets TLOCK and DLOCK on its edge.
- A read transfer of TIME in a cycle with BYPASS = 0 sets DLOCK on its edge.
- A read transfer of DATE in a cycle with BYPASS = 0 clears TLOCK and DLOCK on its edge.
- Read transfers in a cycle with BYPASS = 1 do not change TLOCK or DLOCK. Nothing else changes them: initialization mode, bypass mode and shifts leave them as they are.

The time is **locked** for a copy edge when TLOCK = 1 in the cycle that the edge ends, or when that cycle is a read transfer of SUBSEC with BYPASS = 0. The date is locked for a copy edge when DLOCK = 1 in that cycle, or when that cycle is a read transfer of SUBSEC or TIME with BYPASS = 0. The subsecond shadow is never locked.

**SYNCF** (FLAGS[1]) resets to 0 and changes on every edge by the first rule that applies:

1. If INITF, SHPF or BYPASS is 1 after the edge, SYNCF becomes 0. So SYNCF is 0 in every cycle in which one of them is 1.
2. On a copy edge for which neither the time nor the date is locked, SYNCF becomes 1.
3. On the write edge of a FLAGS write with PWDATA[1] = 1, SYNCF becomes 0.
4. Otherwise SYNCF keeps its value.

## Write protection

**Keys.** GUARD (0x08) compares PWDATA[7:0] of every write with the first key **0x96** and the second key **0x2B**. PWDATA[31:8] are ignored. GUARD reads 0, and writes to it are never refused.

**State.** WPS (FLAGS[11:10]) resets to 0. Every GUARD write changes it on its write edge:

| WPS before | Write of 0x96 | Write of 0x2B | Write of any other value |
|---|---|---|---|
| 0 (locked) | 1 | 0 | 0 |
| 1 (first key received) | 1 | 2 | 0 |
| 2 (unlocked) | 2 | 2 | 0 |

WPS never takes the value 3. Only GUARD writes and reset change WPS; initialization mode does not.

**Protected registers.** MODE, DIVIDE, TIME, DATE, TRIM, NUDGE, ALMT, ALMD, ALMS and WKCFG refuse every write in an access cycle with WPS ≠ 2. FLAGS (including its write-1-to-clear bits) and GUARD are not protected. Reads are never affected by WPS.

## Alarm

**Fields.** ALMT holds AHOUR, AMIN and ASEC with the masks HMSK, MMSK and SMSK. ALMD holds ADAY, AWDAY, DSEL and DMSK. ALMS holds ASUB (15 bits) and SSM (4 bits). A mask bit of 1 means "don't care" for that field. The alarm registers store any written value; values that are not valid BCD are stored as written. ALE (MODE[4]) enables the alarm and ALIE (MODE[5]) its interrupt.

**Writing.** ALMT, ALMD and ALMS are protected. Each accepts a write only in a cycle in which ALE = 0 and ALWF = 1, or INITF = 1. Any other write to them is ignored. Each write replaces every field of its register. ALE itself is written through MODE at any time.

**ALWF** (FLAGS[4]) is 1 exactly when ALC (LIVE[21:20]) = 2. ALC resets to 2. On an edge after which ALE = 1 or INITF = 1, ALC becomes 0. Otherwise, on a tick edge in whose cycle ALE = 0, INITF = 0 and ALC < 2, ALC increments by 1.

**Check edges.** Every apre edge, and every edge on which a shift is applied, is a check edge. The cycle after a check edge is its **compare cycle**.

**Match.** A compare cycle has a match when ALE = 1 in it and every one of these conditions holds for the values in that cycle (live SS, the live calendar and the alarm registers):

- seconds: SMSK = 1, or SEC = ASEC;
- minutes: MMSK = 1, or MIN = AMIN;
- hours: HMSK = 1, or HOUR = AHOUR;
- day: DMSK = 1, or DSEL = 0 and DAY = ADAY, or DSEL = 1 and WDAY = AWDAY;
- subseconds, by SSM:
  - SSM = 0: the check edge was an spre edge or an edge that applied a shift with ADDSEC = 1;
  - SSM = n, 1 ≤ n ≤ 14: SS[n−1:0] = ASUB[n−1:0];
  - SSM = 15: SS[14:0] = ASUB[14:0].

  SS[15] is never compared. The comparison uses the bits of SS as they are, also when SS is greater than SDIV.

**Flag and pin.** On the edge that ends a compare cycle with a match, ALF (FLAGS[6]) becomes 1, and alarm_o is 1 in the cycle after that edge. This happens on every match, also when ALF is already 1. alarm_o is 0 in every other cycle. ALF becomes 0 on the write edge of a FLAGS write with PWDATA[6] = 1, unless a match sets it on the same edge. Clearing ALE does not change ALF.

## Wakeup timer

**Fields.** WKCFG holds WKRL (16-bit reload value) and WKSEL (3-bit clock select). WKE (MODE[8]) enables the timer and WKIE (MODE[9]) its interrupt. WKCNT (0x34) is the 17-bit counter, WDIV (LIVE[27:24]) a 4-bit tick divider, WKC (LIVE[23:22]) the write-allowed tick count, WKWF (FLAGS[5]) the write-allowed flag and WKF (FLAGS[7]) the wakeup flag.

**Reload value.** R = WKRL when WKSEL is 0 to 5, and R = WKRL + 65,536 when WKSEL is 6 or 7.

**Wakeup clock edges:**

| WKSEL | A wakeup clock edge is |
|---|---|
| 0 | a tick edge in whose cycle WDIV[0] = 1 |
| 1 | a tick edge in whose cycle WDIV[1:0] = 3 |
| 2 | a tick edge in whose cycle WDIV[2:0] = 7 |
| 3 | a tick edge in whose cycle WDIV = 15 |
| 4 to 7 | an spre edge |

**Enable.** In an accepted MODE write, PWDATA[8] = 0 makes WKE 0. PWDATA[8] = 1 makes WKE 1 if WKE = 1 or WKWF = 1 in the access cycle; otherwise WKE stays 0 and the rest of the MODE write still takes effect. An **enable edge** is an edge on which WKE changes from 0 to 1. On it, WKCNT becomes R (from WKRL and WKSEL in the access cycle) and WDIV becomes 0. A **disable edge** is an edge on which WKE changes from 1 to 0.

**Counting.** On every edge in whose cycle WKE = 1:

- if it is a tick edge, WDIV increments by 1 (wrapping from 15 to 0);
- if it is a wakeup clock edge: when WKCNT = 0, WKCNT becomes R and WKF becomes 1; otherwise WKCNT decrements by 1.

WKCNT and WDIV do not change on other edges, except the enable edge. The timer does not depend on INITF or RDLY, but there are no spre edges while counting is stopped. WKRL = 0 is allowed with every WKSEL.

**WKF** (reset 0) becomes 0 on the write edge of a FLAGS write with PWDATA[7] = 1, unless the counting rule sets it on the same edge.

**Writing WKCFG.** WKCFG is protected and accepts a write only in a cycle with WKE = 0 and WKWF = 1. Any other WKCFG write is ignored. A WKCFG write does not change WKCNT.

**WKWF** resets to 1 and WKC resets to 2.

- On every tick edge in whose cycle WKE = 1, WKWF becomes 0.
- On every disable edge, WKC becomes 0.
- On every tick edge in whose cycle WKE = 0 and WKC < 2, WKC increments by 1, and WKWF becomes 1 if WKC was 1.

## Shift and hour adjustment

### Shift

**Writing.** NUDGE is protected and write-only (reads 0). A NUDGE write is accepted only in a cycle with INITF = 0 and SHPF = 0; any other NUDGE write is ignored. On the write edge, SHPF (FLAGS[2]) becomes 1, SHC (LIVE[19]) becomes 0, and the written FRAC and ADDSEC are kept for this shift.

**Due tick.** On every tick edge after the write edge in whose cycle SHPF = 1: if SHC = 0, SHC becomes 1. If SHC = 1, the shift is due on this edge: SHPF becomes 0 and SHC becomes 0. If the tick cycle is a counting tick, the shift is applied on this edge; otherwise it is discarded and changes nothing else.

**Applying.** On the edge on which a shift is applied:

- SS takes the value it gets on this edge from the subsecond rule (or keeps its value if the edge is not an apre edge), plus FRAC. Only the low 16 bits of the sum are kept.
- If ADDSEC = 1, the calendar makes one extra second step (see "Calendar", rule 2).
- The edge is a check edge for the alarm.

While SHPF = 1, SYNCF is 0 and no shadow copies are made (see "Shadow registers").

### Hour adjustment

**Commands.** HADD (MODE[12]) and HSUB (MODE[13]) always read 0. When an accepted MODE write has INITF = 0 in its access cycle:

- with HADD = 1 and HSUB = 0, the pending command becomes "add" on the write edge (HADDP = 1, HSUBP = 0), replacing any pending command;
- with HSUB = 1 and HADD = 0, it becomes "subtract" (HADDP = 0, HSUBP = 1), replacing any pending command;
- with both bits 0 or both bits 1, the pending command does not change.

With INITF = 1, HADD and HSUB are ignored and the rest of the MODE write takes effect.

**Applying.** On every spre edge with a command pending in its cycle, the command is applied after the second steps of that edge:

- add: if HOUR = 23, HOUR becomes 00 and a day step follows (as in "Calendar"); otherwise HOUR + 1;
- subtract: if HOUR = 00, nothing changes; otherwise HOUR − 1.

The HOUR tested is the value after the second steps of that edge. Minutes, seconds and SS are not changed by a command. On that edge HADDP and HSUBP become 0, unless a command written on the same edge becomes the new pending command.

**Discarding.** On the edge on which INITF becomes 1, HADDP and HSUBP become 0 (see "Initialization mode"). A command pending before that edge is still applied if that edge is an spre edge.

A pending shift and a pending hour command are independent of each other.

## Outputs and interrupts

- **IRQ** = (ALF AND ALIE) OR (WKF AND WKIE), a combinational function of these four register bits.
- **wkup_o** = WKF.
- **alarm_o**: see "Alarm".
- **apre_o**, **spre_o**: see "Tick divider and prescalers".

## Events on the same edge

These rules are stated in their sections and collected here:

- ALF or WKF set by its own rule on the edge of a FLAGS write that clears it becomes 1. The same holds for SYNCF, except that SYNCF rule 1 comes before both.
- SYNCF is forced to 0 on an edge after which INITF, SHPF or BYPASS is 1, even when the same edge is a copy edge.
- A locking read and a copy edge on the same edge: the locked fields are not copied. A DATE read and a copy edge on the same edge: fields locked in that cycle are not copied, and the locks clear on that edge.
- An apre edge that is also the write edge of an accepted TRIM write is not counted for that write.
- A TRIM write with INITF = 0 on the edge on which a pending setting is applied is ignored, because CALPF = 1 in its access cycle.
- On an edge that applies a shift and is also an apre edge, the apre step of SS comes first, then FRAC is added. If it is also an spre edge, the spre second step comes first, then the ADDSEC step, then a pending hour command.
- A MODE write that clears INIT on the edge on which INITF would set wins: INITF stays 0.
- The tick edge on which INITF sets ends a cycle with INITF = 0, so it ends a counting tick when RDLY = 0 in that cycle. The edge that leaves initialization mode ends a cycle with INITF = 1, so it never ends a counting tick.
- An hour command written on an spre edge does not apply on that edge. A command already pending applies on that edge.
- A disable edge of the wakeup timer still counts a wakeup clock edge, because WKE = 1 in its cycle.
- A DIVIDE write on a tick edge: that tick happens (the cycle had TCNT = TDIV), and TCNT becomes 0.
