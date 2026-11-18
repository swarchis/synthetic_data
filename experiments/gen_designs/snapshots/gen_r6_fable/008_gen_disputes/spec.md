# gen_rtc: real-time clock with smooth digital calibration, APB interface

A calendar real-time clock for a microcontroller, on a single clock. An internal tick divider stands in for the 32.768 kHz oscillator: it produces the RTC *tick*, and every RTC delay is counted in ticks. Ticks pass through a smooth-calibration stage (which removes or adds pulses over a window of up to 4,096 ticks), an asynchronous prescaler and a down-counting subsecond counter that produces the one-second event for a BCD calendar (24-hour time, date, weekday, leap years for years 00 to 99). The block also has shadow copies of the calendar with read locks and a bypass mode, an initialization mode for setting the clock, a two-key write protection, one alarm with field masks and a subsecond compare, a 16-bit auto-reload wakeup timer, a subsecond shift, and add-one-hour / subtract-one-hour commands. Software controls it through an APB3 slave port.

The file contains these modules: `gen_rtc` (top: APB registers, read data, interrupt), `rtc_timebase` (tick divider, initialization mode), `rtc_smoothcal` (calibration), `rtc_prescaler` (prescalers, subsecond counter, shift), `rtc_calendar` (time and date, hour commands), `rtc_shadow` (shadow registers, read locks), `rtc_alarm`, `rtc_wakeup`, `rtc_keylock` (write protection), and the combinational calendar helpers `rtc_sec_step`, `rtc_hour_adj`, `rtc_date_inc`, `rtc_bcd60_inc`, `rtc_hour_inc`, `rtc_hour_dec`. Tests use only the top-level ports.

## Conventions used in this document

- An **edge** is a rising edge of PCLK with PRESETn = 1. Every register, flag and counter changes only on edges (or goes to its reset value while PRESETn = 0). A **cycle** is the clock period between two consecutive edges.
- Every rule is evaluated at an edge with the values that all registers, flags, counters and output pins hold **just before that edge**, and with the APB inputs sampled at that edge. The new values are visible after the edge. Where two rules would change the same bit on the same edge, the text says which one wins.
- A **write edge** is an edge with PSEL = 1, PENABLE = 1 and PWRITE = 1. A **read edge** is an edge with PSEL = 1, PENABLE = 1 and PWRITE = 0. Both are "at" the register selected by PADDR at that edge. A write is **accepted** when it meets the conditions listed for its register in "Write conditions"; a write that is not accepted changes nothing at all.
- The named events **tick**, **apre event**, **spre event** and **copy event** are edges, defined below.
- "N-th tick after edge E" counts ticks at edges later than E; a tick at E itself is not counted. The same holds for every "N-th event after" in this document.
- All multi-bit fields are unsigned. "mod" results are stated where a counter wraps.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: while it is 0 every register holds its reset value and every output shows its reset value. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. There are no wait states, in any mode. |
| IRQ | out | 1 | Interrupt (see "Outputs and interrupts"). Reset 0. |
| apre_o | out | 1 | 1 for the one cycle that follows each apre event. Reset 0. |
| spre_o | out | 1 | 1 for the one cycle that follows each spre event. Reset 0. |
| alarm_o | out | 1 | 1 for the one cycle that follows each alarm match (see "Alarm"). Reset 0. |
| wkup_o | out | 1 | Level: always equal to the wakeup flag WKF. Reset 0. |

There are no other inputs.

## APB writes and reads

- **Address decoding.** PADDR[11:2] selects the register; PADDR[1:0] and PADDR[31:12] are ignored. Offsets 0x00 to 0x3C are mapped (16 registers). Every other value of PADDR[11:2] is unmapped: it reads 0x00000000, ignores writes and has no side effects.
- **Writes** happen on a write edge, with PADDR and PWDATA as sampled at that edge. Each register takes only the bits listed for it; other PWDATA bits are ignored. There is no error response.
- **Reads.** PRDATA is combinational. It depends only on PADDR[11:2] and on the current register contents, in every cycle, whatever PSEL, PENABLE and PWRITE are. So the value a read transfer returns is the value the register holds before the read edge. Bits not listed for a register read 0.
- **Read side effects** happen only on a read edge, and only at SUBSEC, TIME and DATE (see "Shadow registers and reading the calendar"). Looking at PRDATA without a read edge has no side effect.
- Cycles with PSEL = 0, and setup cycles (PSEL = 1, PENABLE = 0), have no effect.

## Register map

| Offset | Name | Bits | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | [9:0] | RW, protected | 0x00000000 | Control and commands (bit table below). |
| 0x04 | STAT | [13:0] | R, bits [2:0] write-1-to-clear | 0x00000000 | Status flags (bit table below). |
| 0x08 | KEY | [15:0] | W | reads 0x00000000 | Write-protection key (see "Write protection"). Always reads 0. |
| 0x0C | TICKDIV | [7:0] | RW, protected, initialization mode only | 0x00000003 | Tick divider: one tick every TICKDIV + 1 PCLK cycles. |
| 0x10 | PRESC | [22:0] | RW, protected, initialization mode only | 0x00000F07 | [6:0] AP, asynchronous prescaler value (reset 7). [22:8] SP, synchronous prescaler value (reset 15). Bit 7 reads 0. Both fields are written by one write. |
| 0x14 | TIME | [19:0] | W: protected, initialization mode only, loads the live time counter. R: time shadow, or live time counter in bypass; read side effect | 0x00000000 | BCD time. [6:0] SEC = {ST[2:0], SU[3:0]}, [13:7] MIN = {MIT[2:0], MIU[3:0]}, [19:14] HR = {HT[1:0], HU[3:0]} (tens digit, then units digit). |
| 0x18 | DATE | [21:0] | W: protected, initialization mode only, loads the live date counter. R: date shadow, or live date counter in bypass; read side effect | 0x00300041 | BCD date. [5:0] DAY = {DT[1:0], DU[3:0]}, [10:6] MON = {MOT, MOU[3:0]}, [18:11] YEAR = {YT[3:0], YU[3:0]}, [21:19] WD weekday 1 to 7. Reset: weekday 6, 01 January, year 00. |
| 0x1C | SUBSEC | [15:0] | R; read side effect | 0x0000000F | Subsecond value (shadow copy, or live counter in bypass). |
| 0x20 | TRIM | [11:0] | RW, protected | 0x00000000 | Calibration setting as last written: [1:0] WSEL, [2] PLUS, [11:3] MSK. |
| 0x24 | TRIMS | [27:0] | R | 0x00000000 | [11:0] ACT, the calibration setting in use (same layout as TRIM). [27:16] CALCNT, the calibration window counter. Bits [15:12] read 0. |
| 0x28 | ALMT | [30:0] | RW, protected, conditional | 0x00000000 | Alarm time, day and masks (see "Alarm"). |
| 0x2C | ALMS | [19:0] | RW, protected, conditional | 0x00000000 | [14:0] ASS, alarm subsecond value. [19:16] SSM, subsecond mask. Bit 15 reads 0. |
| 0x30 | WKUP | [18:0] | RW, protected, conditional | 0x00000000 | [15:0] RL, wakeup reload value. [18:16] WKSEL, wakeup clock select. |
| 0x34 | WKCNT | [23:0] | R | 0x00000000 | [16:0] WKC, the wakeup down counter. [23:20] WKD, the wakeup tick divider. Bits [19:17] read 0. |
| 0x38 | ADJ | [15:0] | RW, protected, conditional | 0x00000000 | Subsecond shift: [0] ADDS, [15:1] FRAC. Reads the last accepted write. |
| 0x3C | LIVE | [31:0] | R | 0x0007000F | Live counters: [15:0] SS subsecond counter, [22:16] APC asynchronous prescaler counter, [23] CPH shadow copy phase, [31:24] TDC tick divider counter. |

Writes to SUBSEC, TRIMS, WKCNT and LIVE do nothing.

**CTRL bits** (all reset 0):

| Bit | Name | Meaning |
|---|---|---|
| 0 | INIT | Initialization mode request. |
| 1 | BYP | Shadow bypass: calendar reads return the live counters. |
| 2 | ALME | Alarm enable. |
| 3 | WKEN | Wakeup timer enable. An accepted CTRL write stores PWDATA[3] AND (WKEN OR WKWF): a 1 is stored only if WKEN is already 1 or WKWF is 1; a 0 is always stored. The other bits of the same write are not affected by this. |
| 4 | ALMIE | Alarm interrupt enable. |
| 5 | WKIE | Wakeup interrupt enable. |
| 7:6 | | Read 0, ignore writes. |
| 8 | HINC | Command, reads 0: writing 1 requests add-one-hour (see "Shift and hour adjustment"). |
| 9 | HDEC | Command, reads 0: writing 1 requests subtract-one-hour. |

**STAT bits** (all reset 0). A write edge at STAT clears each of bits 2, 1 and 0 for which the PWDATA bit is 1, subject to the priorities given in the sections of those flags. All other bits ignore writes. STAT is not write-protected.

| Bit | Name | Meaning |
|---|---|---|
| 0 | ALMF | Alarm flag (write 1 to clear). |
| 1 | WKF | Wakeup flag (write 1 to clear). |
| 2 | SYNCF | Shadow registers synchronized (write 1 to clear). |
| 3 | INITF | Initialization mode entered. |
| 4 | TRIMPF | Calibration update pending. |
| 5 | ADJPF | Shift pending. |
| 6 | HINCP | Add-one-hour pending. |
| 7 | HDECP | Subtract-one-hour pending. |
| 8 | ALMWF | Alarm registers write-allowed. |
| 9 | WKWF | Wakeup register write-allowed. |
| 10 | TLK | Time shadow locked. |
| 11 | DLK | Date shadow locked. |
| 12 | UNLK | Write protection open. |
| 13 | KARM | First key accepted (protection still on). |

**Write conditions.** "Unlocked" means UNLK = 1. A write is accepted when:

| Register | Accepted when |
|---|---|
| KEY, STAT | always |
| CTRL, TRIM | unlocked |
| TICKDIV, PRESC, TIME, DATE | unlocked and INITF = 1 |
| ALMT, ALMS | unlocked and (INITF = 1, or ALME = 0 and ALMWF = 1) |
| WKUP | unlocked and WKEN = 0 and WKWF = 1 |
| ADJ | unlocked and INITF = 0 and ADJPF = 0 |

Inside an accepted CTRL write, WKEN follows its own rule above, and HINC and HDEC are ignored when INITF = 1.

## Tick divider and prescalers

**Tick divider.** TDC (LIVE[31:24]) is an 8-bit counter, 0 after reset. An edge is a **tick** when TDC = TICKDIV. At every edge TDC becomes 0 if the edge is a tick or a *divider restart*, and TDC + 1 otherwise. There are two divider restarts:

1. the edge of an accepted TICKDIV write (TICKDIV takes PWDATA[7:0] on the same edge);
2. the edge of an accepted CTRL write with PWDATA[0] = 0 while INIT = 1 and INITF = 1.

Whether a restart edge is itself a tick is decided like for any other edge, by TDC and TICKDIV before the edge. The divider runs in every mode, including initialization mode.

**Pulses.** On a tick with INITF = 0 the calibration stage delivers zero, one or two *pulses* to the asynchronous prescaler (see "Smooth calibration"). On a tick with INITF = 1, and on edges that are not ticks, no pulse is delivered.

**Asynchronous prescaler.** APC (LIVE[22:16]) is a 7-bit down counter, 7 after reset. A pulse that finds APC = 0 is an *asynchronous prescaler output* and makes APC = AP. A pulse that finds APC not 0 makes APC = APC - 1. When a tick delivers two pulses, both are taken on that one edge, one after the other: the second pulse finds the value the first one left. An edge with an asynchronous prescaler output is an **apre event**; `apre_o` is 1 for the cycle after it.

**Subsecond counter.** SS (LIVE[15:0]) is a 16-bit down counter, 0x000F after reset. At an apre event: if SS = 0 (all 16 bits), SS becomes SP (zero-extended) and the edge is also a **spre event**, the synchronous prescaler output, which advances the calendar by one second; otherwise SS becomes SS - 1. A pending shift is added on top of this result (see "Shift and hour adjustment"). `spre_o` is 1 for the cycle after a spre event. SS changes at no other time, except when INITF clears (see "Initialization mode"). While SS is not above SP, the elapsed fraction of the current second is (SP - SS) / (SP + 1).

**Writing TICKDIV and PRESC.** An accepted PRESC write stores AP and SP on the write edge and does not change APC or SS; they are loaded from PRESC when INITF clears. An accepted TICKDIV write is a divider restart. Neither write changes any other counter.

After reset TDC = 0, APC = 7, SS = 15, INITF = 0, and the clock is counting.

## Smooth calibration

The calibration setting has three fields: WSEL (window select), PLUS (pulse insertion) and MSK (9-bit mask count). There are two copies of it. **TRIM** holds the value software last wrote. **ACT** (TRIMS[11:0]) is the setting in use: every rule in this section uses ACT, as it is before the edge. Both read back exactly what was written, including a PLUS bit or MSK bits that currently have no effect.

**Window counter.** CALCNT (TRIMS[27:16]) is a 12-bit counter, 0 after reset. On every tick, in every mode, CALCNT becomes (CALCNT + 1) mod L, where L is the window length selected by ACT.WSEL: 4,096 for WSEL = 0, 2,048 for WSEL = 1, 1,024 for WSEL = 2 or 3. It holds between ticks. Nothing but reset sets CALCNT to a chosen value: no write restarts it.

**Mask points.** A tick is *masked* when, for some k from 0 to 8, MSK[k] = 1 and CALCNT[11-k:0] = 2^(11-k) (the low 12 - k bits of CALCNT are a 1 followed by zeros; for k = 0 this is CALCNT = 0x800, for k = 8 it is CALCNT[3:0] = 0x8). For WSEL = 1, MSK[0] is treated as 0. For WSEL = 2 or 3, MSK[1] and MSK[0] are treated as 0. The positions of the other MSK bits are the same for every WSEL.

**Insert points.** A tick is an *insert point* when PLUS = 1, AP is 3 or more (PRESC.AP before the edge), and CALCNT[2:0] = 0.

**Pulses delivered** on a tick with INITF = 0:

| Masked | Insert point | Pulses |
|---|---|---|
| no | no | 1 |
| yes | no | 0 |
| no | yes | 2 |
| yes | yes | 1 |

**Writing TRIM.** On the edge of an accepted TRIM write, TRIM takes PWDATA[11:0]. What happens to ACT depends on INITF and TRIMPF before that edge:

- INITF = 0 and TRIMPF = 0: TRIMPF sets on the write edge. On the edge of the 3rd apre event after the write edge, ACT takes the value of TRIM and TRIMPF clears.
- INITF = 0 and TRIMPF = 1: the write only replaces the value in TRIM. The count of apre events started by the write that set TRIMPF goes on unchanged. If this write edge is itself the edge of that 3rd apre event, ACT takes the value being written.
- On every edge with INITF = 1, ACT takes the value TRIM has after that edge (so a TRIM write on such an edge reaches ACT on the same edge) and TRIMPF becomes 0.

## Calendar

The live calendar is a 20-bit time counter and a 22-bit date counter with the layouts of the TIME and DATE registers. It changes only by the steps below (at spre events, by the ADDS bit of a shift and by hour commands) and by accepted TIME and DATE writes. Every comparison in a step uses whole fields and exact equality, on the values before the step; there is no range check anywhere.

**One-second step.**

- SEC: if SEC = 0x59, SEC becomes 0x00 and MIN steps. Otherwise, if SU = 9, SU becomes 0 and ST becomes ST + 1 mod 8. Otherwise SU becomes SU + 1 mod 16.
- MIN (only when it steps): if MIN = 0x59, MIN becomes 0x00 and the hour takes a one-hour-up step. Otherwise, if MIU = 9, MIU becomes 0 and MIT becomes MIT + 1 mod 8. Otherwise MIU becomes MIU + 1 mod 16.

**One-hour-up step.** If HR = 0x23, HR becomes 0x00 and the date takes a one-day step. Otherwise, if HU = 9, HU becomes 0 and HT becomes HT + 1 mod 4. Otherwise HU becomes HU + 1 mod 16.

**One-hour-down step.** If HR = 0x00, nothing changes. Otherwise, if HU = 0, HU becomes 9 and HT becomes HT - 1 mod 4. Otherwise HU becomes HU - 1.

**One-day step.**

- WD: 7 becomes 1; any other value becomes WD + 1 mod 8.
- DAY: if DAY equals the last day of the month, DAY becomes 0x01 and MON steps. Otherwise, if DU = 9, DU becomes 0 and DT becomes DT + 1 mod 4. Otherwise DU becomes DU + 1 mod 16.
- The last day of the month is 0x30 when MON is 0x04, 0x06, 0x09 or 0x11; when MON is 0x02 it is 0x29 in a leap year and 0x28 otherwise; for every other MON value, valid or not, it is 0x31.
- A year is a leap year when YU[0] = 0 and YU[1] = YT[0]. For valid BCD years this is "divisible by 4".
- MON (only when it steps): if MON = 0x12, MON becomes 0x01 and YEAR steps. Otherwise, if MOU = 9, MOU becomes 0 and MOT is inverted. Otherwise MOU becomes MOU + 1 mod 16.
- YEAR (only when it steps): if YEAR = 0x99, YEAR becomes 0x00. Otherwise, if YU = 9, YU becomes 0 and YT becomes YT + 1 mod 16. Otherwise YU becomes YU + 1 mod 16.

**Writing TIME and DATE.** An accepted TIME write loads PWDATA[19:0] into the live time counter on the write edge; an accepted DATE write loads PWDATA[21:0] into the live date counter. Any value is stored as written, valid BCD or not, and counting continues from it by the rules above. The writes do not change the shadow registers. What a read of TIME or DATE returns is described in "Shadow registers and reading the calendar".

## Initialization mode

**Entering and leaving.** INIT (CTRL bit 0) is the request; INITF (STAT bit 3) says the block is in initialization mode. While INIT differs from INITF, ticks are counted:

- with INIT = 1 and INITF = 0, INITF becomes 1 on the 2nd counted tick;
- with INIT = 0 and INITF = 1, INITF becomes 0 on the 4th counted tick.

The count is not readable. It starts again from zero after every edge at which INIT = INITF, and after every edge at which INITF changes. A tick is counted when INIT differs from INITF before that edge.

The accepted CTRL write that changes INIT from 1 to 0 while INITF = 1 is a divider restart (see "Tick divider and prescalers"). No other CTRL write is.

**While INITF = 1.** Each line applies at every edge that has INITF = 1 before it:

- No pulse is delivered, so APC, SS and the calendar do not count. They hold their values (TIME and DATE writes still load the calendar).
- There are no copy events, and CPH becomes 0.
- SYNCF becomes 0.
- ALMWF becomes 0.
- A pending shift and pending hour commands are dropped: ADJPF, HINCP and HDECP become 0. Nothing is applied.
- ACT follows TRIM and TRIMPF becomes 0 (see "Smooth calibration").
- Writes to TICKDIV, PRESC, TIME and DATE are accepted (if unlocked), and so are writes to ALMT and ALMS. ADJ writes and the HINC and HDEC bits are ignored.

**When INITF clears.** On the edge at which INITF becomes 0, APC takes AP and SS takes SP (zero-extended), using PRESC as it is before that edge: a PRESC write accepted on that same edge is stored in PRESC but is not the value loaded. No pulse is delivered on that edge; the calendar keeps the value it holds.

**Not affected by initialization mode:** the tick divider (apart from the restarts listed), CALCNT, the wakeup timer and WKWF, the write-protection state, TLK and DLK, ALMF and WKF, the CTRL bits, and the sampling of the alarm comparator.

## Shadow registers and reading the calendar

There are three shadow registers: subseconds (16 bits, reset 0x000F), time (20 bits, reset 0) and date (22 bits, reset 0x300041). They change only at copy events.

**Copy events.** CPH (LIVE[23]) is the copy phase, 0 after reset. At an edge with INITF = 1, CPH becomes 0. At any other edge that is a tick, CPH inverts. A tick with INITF = 0 and CPH = 1 is a **copy event**. At a copy event, using the live counters as they are before the edge:

- the subsecond shadow takes SS;
- the time shadow takes the live time, unless it is held at this edge;
- the date shadow takes the live date, unless it is held at this edge.

**Read locks.** TLK and DLK (STAT bits 10 and 11) change only on read edges (and reset):

| Read edge at | TLK | DLK |
|---|---|---|
| SUBSEC | becomes 1 | becomes 1 |
| TIME | unchanged | becomes 1 |
| DATE | becomes 0 | becomes 0 |

This is the same in every mode (BYP = 0 or 1, INITF = 0 or 1). At an edge, the time shadow is *held* if TLK = 1 or the edge is a read edge at SUBSEC. The date shadow is *held* if DLK = 1 or the edge is a read edge at SUBSEC or TIME. A read edge at DATE releases nothing at that same edge: its copy, if any, is still decided by TLK and DLK as they are before the edge.

**SYNCF** (STAT bit 2). At every edge, the first rule that applies:

1. if INITF = 1, BYP = 1 or ADJPF = 1: SYNCF becomes 0;
2. otherwise, at a copy event: SYNCF becomes 1 (whether or not a shadow is held);
3. otherwise, at a write edge at STAT with PWDATA[2] = 1: SYNCF becomes 0;
4. otherwise it holds.

**What reads return.** With BYP = 0, TIME, DATE and SUBSEC return the time, date and subsecond shadow registers. With BYP = 1 they return the live time counter, the live date counter and SS. BYP selects combinationally, with no wait state. Copy events and read locks work the same way for both values of BYP.

## Write protection

The protection has three states, shown by STAT bits UNLK and KARM:

| State | UNLK | KARM |
|---|---|---|
| LOCKED (after reset) | 0 | 0 |
| ARMED | 0 | 1 |
| OPEN | 1 | 0 |

The keys are KEY1 = 0x3C96 and KEY2 = 0xB14D. Only PWDATA[15:0] is compared; PWDATA[31:16] is ignored. Every write edge at KEY moves the state:

| State before | KEY1 written | KEY2 written | any other value written |
|---|---|---|---|
| LOCKED | ARMED | LOCKED | LOCKED |
| ARMED | ARMED | OPEN | LOCKED |
| OPEN | OPEN | OPEN | LOCKED |

Only reset and writes to KEY change the state; initialization mode does not. The protected registers are CTRL, TICKDIV, PRESC, TIME, DATE, TRIM, ALMT, ALMS, WKUP and ADJ: a write to any of them with UNLK = 0 before the write edge is ignored completely (no bit is stored, no command is taken, no flag changes). KEY and STAT are never protected. Reads are never protected.

## Alarm

**Registers.** ALMT:

| Bits | Name | Meaning |
|---|---|---|
| 6:0 | ASEC | Compared with SEC. |
| 13:7 | AMIN | Compared with MIN. |
| 19:14 | AHR | Compared with HR. |
| 25:20 | ADAY | Day field. |
| 26 | WDS | 0: all 6 bits of ADAY are compared with DAY. 1: ADAY[2:0] is compared with WD, and ADAY[5:3] is ignored. |
| 27 | XS | 1: seconds are not compared. |
| 28 | XM | 1: minutes are not compared. |
| 29 | XH | 1: hours are not compared. |
| 30 | XD | 1: the day field is not compared. |

ALMS holds ASS (15 bits) and SSM (4 bits). An accepted ALMT write stores PWDATA[30:0]; an accepted ALMS write stores PWDATA[14:0] and PWDATA[19:16]. The values are stored as written.

**ALMWF** (STAT bit 8) is 0 after reset. At every edge with ALME = 1 or INITF = 1, ALMWF becomes 0. While ALME = 0, INITF = 0 and ALMWF = 0, ticks are counted, and ALMWF becomes 1 on the 2nd counted tick. The count starts again from zero after every edge with ALME = 1 or INITF = 1; after reset it starts from zero and runs at once. A tick is counted when ALME = 0 and INITF = 0 before that edge.

**Comparator.** A **sample edge** is an edge with ALME = 1 and, in the cycle before it, `apre_o` = 1 if SSM is not 0, or `spre_o` = 1 if SSM = 0. At a sample edge the alarm *matches* when all five conditions hold, using the live time counter, live date counter and SS (never the shadow registers), and ALMT and ALMS, as they are before the edge:

- XS = 1, or SEC = ASEC;
- XM = 1, or MIN = AMIN;
- XH = 1, or HR = AHR;
- XD = 1, or (WDS = 0 and DAY = ADAY), or (WDS = 1 and WD = ADAY[2:0]);
- the subsecond compare under SSM: for SSM = 0 no bit is compared; for SSM = n from 1 to 14, SS[n-1:0] = ASS[n-1:0]; for SSM = 15, SS[14:0] = ASS[14:0]. SS[15] is never compared.

Every compare is plain equality on the bits named, whatever the values are: there is no special case for SS above SP or for fields that are not valid BCD.

**ALMF and `alarm_o`.** At every sample edge with a match, ALMF becomes 1 and `alarm_o` is 1 for the cycle after that edge; this happens at each such edge, whether or not ALMF is already 1. `alarm_o` is 0 in every other cycle. A write edge at STAT with PWDATA[0] = 1 clears ALMF; if a match falls on the same edge, ALMF is 1 after it (the set wins). Nothing else changes ALMF.

## Wakeup timer

**Register.** WKUP holds RL (16 bits) and WKSEL (3 bits). An accepted write stores PWDATA[18:0].

| WKSEL | Wakeup clock event | Load value |
|---|---|---|
| 0 | a tick at which WKD[0] = 1 | RL |
| 1 | a tick at which WKD[1:0] = 3 | RL |
| 2 | a tick at which WKD[2:0] = 7 | RL |
| 3 | a tick at which WKD[3:0] = 15 | RL |
| 4 or 6 | an edge with `spre_o` = 1 in the cycle before it | RL |
| 5 or 7 | an edge with `spre_o` = 1 in the cycle before it | RL + 65,536 |

**Counters.** WKD (WKCNT[23:20]) is a 4-bit tick divider and WKC (WKCNT[16:0]) a 17-bit down counter, both 0 after reset.

- At every edge with WKEN = 0: WKD becomes 0 and WKC becomes the load value (from WKUP as it is before the edge).
- At every edge with WKEN = 1: if the edge is a tick, WKD becomes WKD + 1 mod 16 (for every WKSEL). If the edge is a wakeup clock event: when WKC = 0 the timer *expires* and WKC becomes the load value; otherwise WKC becomes WKC - 1.

RL = 0 is allowed with every WKSEL. The timer does not depend on INITF.

**WKF** (STAT bit 1) becomes 1 at every expiry. A write edge at STAT with PWDATA[1] = 1 clears it; if an expiry falls on the same edge, WKF is 1 after it (the set wins). Nothing else changes WKF. `wkup_o` equals WKF.

**WKWF** (STAT bit 9) is 0 after reset and moves toward NOT WKEN. While WKWF equals WKEN, ticks are counted, and on the 2nd counted tick WKWF becomes NOT WKEN (WKEN as it is before that edge). The count starts again from zero after every edge at which WKWF differs from WKEN, and after every edge at which WKWF changes; after reset it starts from zero and runs at once. A tick is counted when WKWF equals WKEN before that edge.

**Enabling.** WKEN is written by an accepted CTRL write as PWDATA[3] AND (WKEN OR WKWF), with WKEN and WKWF as they are before the write edge.

## Shift and hour adjustment

**Shift.** ADJ holds ADDS (bit 0) and FRAC (bits [15:1], 15 bits). On the edge of an accepted ADJ write, ADJ takes PWDATA[15:0] and ADJPF (STAT bit 5) becomes 1. A write that is not accepted changes neither.

The shift is applied on the edge of the 1st apre event after the write edge. On that edge:

- SS becomes (R + FRAC) mod 65,536, where R is the value the subsecond counter rule gives at this apre event (SP if SS = 0 before the edge, otherwise SS - 1);
- if ADDS = 1, the calendar takes one extra one-second step. If the edge is also a spre event, the step of the spre event is taken first and the extra step second. The extra step is not a spre event: it gives no `spre_o` pulse and takes no hour command;
- ADJPF becomes 0.

ADJ keeps its value after the shift is applied. A pending shift is dropped, without being applied, at any edge with INITF = 1.

**Hour commands.** On the edge of an accepted CTRL write with INITF = 0, HINCP (STAT bit 6) becomes 1 if PWDATA[8] = 1, and HDECP (STAT bit 7) becomes 1 if PWDATA[9] = 1. A flag that is already 1 stays 1; one write may set both.

At every spre event, after the one-second steps of that edge (the step of the spre event, then the extra step of a shift applied on the same edge), with HINCP and HDECP as they are before the edge:

- HINCP = 1 and HDECP = 0: the calendar takes a one-hour-up step;
- HINCP = 0 and HDECP = 1: the calendar takes a one-hour-down step;
- both 1: the hour is not changed.

Both flags then become 0, except a flag whose command bit is written by an accepted CTRL write on that same edge: that flag is 1 after the edge and its command waits for the next spre event. Pending commands are dropped, without being applied, at any edge with INITF = 1.

## Outputs and interrupts

- `apre_o`, `spre_o` and `alarm_o` are registers: each is 1 for exactly the cycle after its event edge (apre event, spre event, sample edge with a match) and 0 otherwise. Events on consecutive edges keep the pin at 1 for consecutive cycles.
- `wkup_o` = WKF.
- IRQ = (ALMF AND ALMIE) OR (WKF AND WKIE), combinational from those four bits.
- PREADY = 1.
- After reset IRQ, `apre_o`, `spre_o`, `alarm_o` and `wkup_o` are 0, and PRDATA shows the reset value of the register selected by PADDR.
