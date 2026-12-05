# gen_timer: 32-bit general-purpose timer with four capture/compare channels, APB interface

A general-purpose timer. A 16-bit prescaler divides PCLK into count ticks, and a 32-bit counter counts them up, down, or up and down (triangle). The prescale value, the period and the compare values are buffered: software writes a buffer register, and the value in use is replaced at an update event. Update events come from counter wraps (through an 8-bit repeat counter), from software, and from a trigger. The counter runs continuously or stops after a wrap (one-shot), and a capture input can start or restart it. Each of the four channels is either a compare channel that drives `pwm_o[n]`, or a capture channel that copies the counter on transitions of a synchronized and filtered `cap_i` input. Eleven sticky status flags feed one interrupt output. Software controls the block through an APB slave port.

The file `gen_r15_fable.v` contains these modules: `gen_timer` (top: APB registers, trigger selection, time-base flags, interrupt), `gt_prescaler`, `gt_counter`, `gt_insync` (pin synchronizers and sample divider), `gt_filter`, `gt_channel` and `gt_flag`. Tests use only the top-level ports.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, asynchronous. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, active high (see "Status flags and interrupt"). |
| cap_i | in | 4 | Capture inputs. Bit n belongs to channel n. |
| pwm_o | out | 4 | Compare outputs. Bit n belongs to channel n. |

The block never uses `pwm_o` or `IRQ` as an input.

## Conventions

- An **edge** is a rising edge of PCLK at which PRESETn is high. Registers change only on edges and on reset.
- Every rule gives the value a register has **after** an edge as a function of values **before** that edge: the values that the registers, `cap_i` and the APB inputs have just before the edge. A value named in a rule is the value before the edge unless the rule says "after that edge".
- "Exactly N PCLK cycles after edge E" means the N-th edge after E, with PRESETn high throughout.
- In a table headed "first matching row", the rows are tried from top to bottom and the first row whose condition holds gives the value.
- When several events occur on the same edge, each of them has all of its effects, except that a register with a "first matching row" table takes the single value that table gives.
- **Immediate** write timing means: the field takes the written value on the edge on which the write completes, whatever the counter, the filters and the channels are doing on that edge. Reads return the current value of the field at all times.
- Read timing: the value a register or status bit has after edge E is returned by a read whose access phase completes exactly 1 PCLK cycle after E. That edge is the first on which a read returns the new value.

## Reset

While PRESETn is low every register holds its reset value; it takes that value asynchronously when PRESETn falls. During reset `pwm_o` = 0, `IRQ` = 0, `PREADY` = 1, every status bit is 0, and `PRDATA` follows its rule with the reset values of the register map. The registers that are not in the register map reset as follows: PRESCa = 0, PERIODa = 0xFFFFFFFF, CMPa[n] = 0, both synchronizer stages = 0, D = 0, M[n] = 0, PREV[n] = 0, K[n] = 0, and no count tick is remembered.

Edge 1 is the first edge after PRESETn rises. No register, status bit or output changes before edge 1. On edge 1 and on every later edge each of them follows its rules, starting from the reset values.

## APB writes and reads

- A **write** to a register **completes** on an edge with PSEL = 1, PENABLE = 1 and PWRITE = 1 at which PADDR[11:2] selects that register. The write data is PWDATA at that edge.
- A **read** of a register **completes** on an edge with PSEL = 1, PENABLE = 1 and PWRITE = 0 at which PADDR[11:2] selects that register.
- `PRDATA` is combinational. While PSEL = 1 and PWRITE = 0 it is the read value of the register selected by PADDR[11:2]; PENABLE does not matter. Otherwise it is 0.
- PADDR[31:12] and PADDR[1:0] are ignored.
- An offset that is not in the register map reads 0 and ignores writes. Reserved bits read 0 and ignore writes. Read-only fields ignore writes. A write-only field reads 0.
- An ignored write changes no register, no status bit and no output.
- `PREADY` is 1 at all times. There is no error response.
- No register access has any effect other than those listed in the register table.

## Register map

Offsets are PADDR[11:0] with PADDR[1:0] = 0. n is the channel number, 0 to 3.

| Offset | Register | Field | Bits | Access | Reset | Write timing | Meaning, behavior at the reset value, side effects |
|---|---|---|---|---|---|---|---|
| 0x000 | CTRL | RUN | 0 | RW | 0 | Immediate | Counter enable (see "Prescaler and count ticks"). Reset value 0: no count ticks, PSCNT does not count. Hardware also changes this bit (see "One-shot operation and triggers"). |
| | | CMODE | 2:1 | RW | 0 | Immediate | Count mode: 0 = up, 1 = down, 2 = triangle, 3 = up (behaves as 0, reads back 3). Reset value 0: up. |
| | | ONESHOT | 3 | RW | 0 | Immediate | 1 = one-shot stops are enabled. Reset value 0: wraps do not clear RUN. |
| | | PBUF | 4 | RW | 0 | Immediate | Period buffering. Reset value 0: PERIODa takes PERIOD on every edge. |
| | | TGSTART | 5 | RW | 0 | Immediate | 1 = a trigger input event is a trigger start. Reset value 0: no trigger starts. |
| | | TGRESTART | 6 | RW | 0 | Immediate | 1 = a trigger input event is a trigger restart. Reset value 0: no trigger restarts. |
| | | TGSRC | 8:7 | RW | 0 | Immediate | Number of the channel whose input events are the trigger input events. Reset value 0: channel 0. |
| | | - | 31:9 | - | 0 | - | Reserved. |
| 0x004 | PRESC | DIV | 15:0 | RW | 0 | Immediate; used only as the source of PRESCa, which takes it at an update event | Prescale buffer. Reads return the buffer, not PRESCa. Reset value 0: an update event loads PRESCa with 0. |
| | | - | 31:16 | - | 0 | - | Reserved. |
| 0x008 | PSCNT | CNT | 15:0 | RW | 0 | Immediate | The prescale counter. A write sets the phase of the following count ticks. |
| | | - | 31:16 | - | 0 | - | Reserved. |
| 0x00C | PERIOD | VAL | 31:0 | RW | 0xFFFFFFFF | Immediate; used only as the source of PERIODa (see "Update events and buffered registers") | Period buffer. Reads return the buffer, not PERIODa. Reset value 0xFFFFFFFF: PERIODa is loaded with 0xFFFFFFFF. |
| 0x010 | COUNT | VAL | 31:0 | RW | 0 | Immediate | The counter. |
| 0x014 | REPEAT | REP | 7:0 | RW | 0 | Immediate; used only as the source of RCNT, which takes it at an update event | Repeat buffer. Reset value 0: an update event loads RCNT with 0. |
| | | - | 31:8 | - | 0 | - | Reserved. |
| 0x018 | EVGEN | SWUPD | 0 | WO | 0 | Acts on the edge on which the write completes | A write with this bit = 1 is a forced update on that edge (software re-initializes the time base and loads the buffered values). A write with this bit = 0 does nothing. Reads 0. |
| | | - | 31:1 | - | 0 | - | Reserved. |
| 0x01C | STATUS | CHF[n] | 3:0 | W1C | 0 | Acts on the edge on which the write completes | Channel flag of channel n (bit n). Writing 1 is a clear condition (software acknowledges the event); writing 0 does nothing. |
| | | OVC[n] | 7:4 | W1C | 0 | Acts on the edge on which the write completes | Overcapture flag of channel n (bit 4 + n). Writing 1 is a clear condition; writing 0 does nothing. |
| | | UPF | 8 | W1C | 0 | Acts on the edge on which the write completes | Update flag. Writing 1 is a clear condition; writing 0 does nothing. |
| | | WRF | 9 | W1C | 0 | Acts on the edge on which the write completes | Wrap flag. Writing 1 is a clear condition; writing 0 does nothing. |
| | | TRF | 10 | W1C | 0 | Acts on the edge on which the write completes | Trigger flag. Writing 1 is a clear condition; writing 0 does nothing. |
| | | - | 31:11 | - | 0 | - | Reserved. |
| 0x020 | IRQEN | IE | 10:0 | RW | 0 | Immediate | Interrupt enables, one per STATUS bit, same bit positions. Reset value 0: no STATUS bit drives `IRQ`. |
| | | - | 31:11 | - | 0 | - | Reserved. |
| 0x024 | IRQPEND | PEND | 10:0 | RO | 0 | - | STATUS AND IRQEN, bit by bit. |
| | | - | 31:11 | - | 0 | - | Reserved. |
| 0x028 | STATE | DIR | 0 | RO | 0 | - | Count direction: 0 = up, 1 = down. |
| | | - | 3:1 | - | 0 | - | Reserved. |
| | | FLT[n] | 7:4 | RO | 0 | - | Filtered input level of channel n (bit 4 + n). |
| | | LVL[n] | 11:8 | RO | 0 | - | Channel level of channel n (bit 8 + n). |
| | | SYN[n] | 15:12 | RO | 0 | - | Synchronized level of `cap_i[n]` (bit 12 + n). |
| | | RCNT | 23:16 | RO | 0 | - | Repeat counter. |
| | | - | 31:24 | - | 0 | - | Reserved. |
| 0x040 + 0x10·n | CHCFGn | CAPT | 0 | RW | 0 | Immediate | Channel mode: 0 = compare, 1 = capture. Reset value 0: compare. |
| | | OMODE | 3:1 | RW | 0 | Immediate | Output mode (table in "Channels in compare mode"). Reset value 0: HOLD. |
| | | CBUF | 4 | RW | 0 | Immediate | Compare buffering. Reset value 0: CMPa[n] takes CHVALn on every edge. |
| | | POL | 5 | RW | 0 | Immediate | Output polarity. Reset value 0: not inverted. |
| | | OE | 6 | RW | 0 | Immediate | Output enable. Reset value 0: `pwm_o[n]` = 0. |
| | | MSEL | 8:7 | RW | 0 | Immediate | Match direction select (table in "Channels in compare mode"). Reset value 0: every compare match is a qualified match. |
| | | EDGE | 10:9 | RW | 0 | Immediate | Input transition select: 0 = rising, 1 = falling, 2 = both, 3 = none. Reset value 0: rising. |
| | | ISRC | 11 | RW | 0 | Immediate | Filter input select: 0 = SYN[n], 1 = SYN[n XOR 1] (channels 0 and 1 are a pair, channels 2 and 3 are a pair). Reset value 0: SYN[n]. |
| | | FILT | 15:12 | RW | 0 | Immediate | Input filter setting (table in "Capture inputs"). Reset value 0: T = 1, N = 1. |
| | | CDIV | 17:16 | RW | 0 | Immediate | Capture divider: sets the event count limit 2^CDIV − 1, which is 0, 1, 3 or 7 (see "Channels in capture mode"). Reset value 0: every input event is a capture while CAPT = 1. |
| | | - | 31:18 | - | 0 | - | Reserved. |
| 0x044 + 0x10·n | CHVALn | VAL | 31:0 | RW | 0 | Immediate while CAPT = 0; ignored while CAPT = 1 | Compare mode: the compare buffer (reads return the buffer, not CMPa[n]). Capture mode: the captured counter value. Read side effect: a read that completes while CAPT = 1 is a clear condition of CHF[n] on that edge (software acknowledges the capture by reading the value). A read that completes while CAPT = 0 has no side effect. |

## Prescaler and count ticks

PRESCa is the active prescale value, a 16-bit register that cannot be read.

- A **count tick** occurs on every edge with RUN = 1 and PSCNT = PRESCa.
- PSCNT after an edge (first matching row):

| Condition | PSCNT after the edge |
|---|---|
| A write to PSCNT completes on the edge | PWDATA[15:0] |
| A forced update occurs on the edge | 0 |
| RUN = 0 | unchanged |
| A count tick occurs on the edge | 0 |
| otherwise | PSCNT + 1 modulo 65536 (0xFFFF is followed by 0x0000) |

- PRESCa after an edge is PRESC if an update event occurs on the edge, and is unchanged otherwise.

These rules are the same for every value of PRESCa and PSCNT from 0 to 0xFFFF.

## Counter and direction

PERIODa is the active period, a 32-bit register that cannot be read. Comparisons of COUNT are unsigned.

- The counter is **at its limit** when DIR = 0 and COUNT ≥ PERIODa, or when DIR = 1 and COUNT = 0.
- A **wrap** occurs on every edge with a count tick while the counter is at its limit.
- COUNT after an edge (first matching row):

| Condition | COUNT after the edge |
|---|---|
| A write to COUNT completes on the edge | PWDATA |
| A forced update occurs on the edge, CMODE = 1 | PERIODa after that edge |
| A forced update occurs on the edge, CMODE ≠ 1 | 0 |
| A count tick occurs on the edge, counter not at its limit, DIR = 0 | COUNT + 1 |
| A count tick occurs on the edge, counter not at its limit, DIR = 1 | COUNT − 1 |
| A wrap occurs on the edge, CMODE = 2 | unchanged |
| A wrap occurs on the edge, CMODE ≠ 2, DIR = 0 | 0 |
| A wrap occurs on the edge, CMODE ≠ 2, DIR = 1 | PERIODa after that edge |
| otherwise | unchanged |

- "CMODE after that edge" is PWDATA[2:1] if a write to CTRL completes on the edge, and CMODE otherwise. DIR after an edge (first matching row):

| Condition | DIR after the edge |
|---|---|
| CMODE after that edge is 1 | 1 |
| CMODE after that edge is 0 or 3 | 0 |
| CMODE ≠ 2 | unchanged |
| A forced update occurs on the edge | 0 |
| A wrap occurs on the edge | inverted |
| otherwise | unchanged |

These rules are the same for every value of PERIODa and COUNT from 0 to 0xFFFFFFFF.

**Period arithmetic.** While RUN = 1, PRESCa and PERIODa do not change, no write to CTRL, PSCNT, COUNT or REPEAT completes, and no forced update or one-shot stop occurs:

- consecutive count ticks are exactly PRESCa + 1 PCLK cycles apart;
- a wrap that occurs with COUNT ≤ PERIODa is followed by the next wrap exactly PERIODa + 1 count ticks later, in every count mode;
- an update event is followed by the next update event on the (REP + 1)-th wrap after it.

Worked example: PRESCa = 2, PERIODa = 4, REP = 1, CMODE = 2. Count ticks are 3 PCLK cycles apart, wraps are 5 count ticks apart (15 PCLK cycles), and update events are 2 wraps apart (30 PCLK cycles).

## Update events and buffered registers

- A **forced update** occurs on an edge on which a write to EVGEN with PWDATA[0] = 1 completes, and on an edge on which a trigger restart occurs.
- An **update event** occurs on an edge with a forced update, and on an edge with a wrap while RCNT = 0. An edge has at most one update event.
- RCNT after an edge (first matching row):

| Condition | RCNT after the edge |
|---|---|
| An update event occurs on the edge | REP |
| A wrap occurs on the edge | RCNT − 1 |
| otherwise | unchanged |

- PERIODa after an edge is PERIOD if PBUF = 0 or an update event occurs on the edge, and is unchanged otherwise.

These rules are the same for every value of REP and RCNT from 0 to 255.

## One-shot operation and triggers

- The **trigger input event** is the input event of channel TGSRC (see "Capture inputs"). It does not depend on that channel's CAPT or CDIV.
- A **trigger start** occurs on an edge with a trigger input event while TGSTART = 1. A **trigger restart** occurs on an edge with a trigger input event while TGRESTART = 1. A **trigger event** is a trigger start or a trigger restart.
- A **one-shot stop** occurs on an edge with a wrap while RCNT = 0 and ONESHOT = 1.
- RUN after an edge (first matching row):

| Condition | RUN after the edge |
|---|---|
| A write to CTRL completes on the edge | PWDATA[0] |
| A trigger start occurs on the edge | 1 |
| A one-shot stop occurs on the edge | 0 |
| otherwise | unchanged |

## Capture inputs

**Sampling.** Each `cap_i[n]` is sampled on every edge by a two-stage synchronizer: on every edge the first stage takes `cap_i[n]` and SYN[n] (the second stage) takes the first stage. The level `cap_i[n]` has before an edge S is the value of SYN[n] after the edge exactly 1 PCLK cycle after S.

**Legal input timing.** Each `cap_i[n]` must hold every high level and every low level over at least 2 consecutive edges (minimum high time 2 PCLK cycles, minimum low time 2 PCLK cycles). Faster input is illegal, with one exception at resets: edges before a reset and edges after it are not consecutive, and the level `cap_i[n]` has at the last edge before PRESETn falls, and the level it has at edge 1 after PRESETn rises, may each be held for fewer than 2 edges. Every rule in this section applies to such input unchanged; for example, if `cap_i[n]` is 1 just before edge 1 and 0 just before edge 2, SYN[n] is 0 after edge 1, 1 after edge 2 and 0 after edge 3. The block acts on rising and on falling transitions, as EDGE selects. When an input stops toggling, FLT[n] follows the filter rule below and then keeps its value; there is no timeout.

**Sample divider.** D is a 3-bit counter that takes D + 1 modulo 8 on every edge. For a sample period T of 1, 2, 4 or 8, an edge is a **sample edge** when D modulo T = T − 1.

**Filter.** The filter input of channel n is X[n] = SYN[n] when ISRC = 0 and SYN[n XOR 1] when ISRC = 1. FILT selects the sample period T and the sample count N:

| FILT | T | N |
|---|---|---|
| 0 | 1 | 1 |
| 1 | 1 | 2 |
| 2 | 1 | 3 |
| 3 | 1 | 4 |
| 4 | 1 | 6 |
| 5 | 1 | 8 |
| 6 | 2 | 2 |
| 7 | 2 | 3 |
| 8 | 2 | 4 |
| 9 | 2 | 6 |
| 10 | 4 | 2 |
| 11 | 4 | 3 |
| 12 | 4 | 5 |
| 13 | 8 | 2 |
| 14 | 8 | 4 |
| 15 | 8 | 8 |

M[n] is the mismatch count of channel n, a 3-bit register that cannot be read. On an edge that is not a sample edge for T, FLT[n] and M[n] are unchanged. On a sample edge for T (first matching row):

| Condition | FLT[n] after the edge | M[n] after the edge |
|---|---|---|
| X[n] = FLT[n] | unchanged | 0 |
| M[n] ≥ N − 1 | X[n] | 0 |
| otherwise | unchanged | M[n] + 1 |

**Input event.** PREV[n] is a register that takes FLT[n] on every edge. A rising transition is seen on an edge with FLT[n] = 1 and PREV[n] = 0, and a falling transition is seen on an edge with FLT[n] = 0 and PREV[n] = 1; that edge is exactly 1 PCLK cycle after the edge on which FLT[n] changed. Channel n has an **input event** on an edge on which a transition selected by EDGE is seen: the rising transition for EDGE = 0, the falling transition for EDGE = 1, either transition for EDGE = 2, no transition for EDGE = 3. Input events occur in both channel modes.

## Channel value and active compare value

CMPa[n] is the active compare value of channel n, a 32-bit register that cannot be read. The two rules below apply in both channel modes.

- CHVALn after an edge (first matching row):

| Condition | CHVALn after the edge |
|---|---|
| A capture of channel n occurs on the edge | COUNT |
| A write to CHVALn completes on the edge and CAPT = 0 | PWDATA |
| otherwise | unchanged |

- CMPa[n] after an edge is CHVALn if CBUF = 0 or an update event occurs on the edge, and is unchanged otherwise.

## Channels in compare mode

- Channel n has a **compare match** on an edge E when CAPT = 0, COUNT = CMPa[n], and a count tick occurred on the edge exactly 1 PCLK cycle before E.
- A **qualified match** is a compare match that MSEL accepts:

| MSEL | Compare matches accepted |
|---|---|
| 0 | all |
| 1 | those with DIR = 0 |
| 2 | those with DIR = 1 |
| 3 | all (same as 0) |

- LVL[n] after an edge is 0 if CAPT = 1. If CAPT = 0, OMODE gives it:

| OMODE | Name | LVL[n] after the edge |
|---|---|---|
| 0 | HOLD | unchanged |
| 1 | SET | 1 if a qualified match occurs on the edge, otherwise unchanged |
| 2 | CLEAR | 0 if a qualified match occurs on the edge, otherwise unchanged |
| 3 | TOGGLE | inverted if a qualified match occurs on the edge, otherwise unchanged |
| 4 | LOW | 0 |
| 5 | HIGH | 1 |
| 6 | PWM | 1 if COUNT < CMPa[n], otherwise 0 |
| 7 | PULSE | 1 if a qualified match occurs on the edge, otherwise 0 |

- `pwm_o[n]` = OE AND (LVL[n] XOR POL). It is combinational from these three register bits.

## Channels in capture mode

K[n] is the event count of channel n, a 3-bit register that cannot be read.

- A **capture** of channel n occurs on an edge with CAPT = 1, an input event of channel n, and K[n] ≥ 2^CDIV − 1.
- K[n] after an edge (first matching row):

| Condition | K[n] after the edge |
|---|---|
| CAPT = 0 | 0 |
| No input event of channel n occurs on the edge | unchanged |
| K[n] ≥ 2^CDIV − 1 | 0 |
| otherwise | K[n] + 1 |

## Status flags and interrupt

Each STATUS bit is a register that becomes 1 on an edge with its set condition, becomes 0 on an edge with a clear condition and no set condition, and is unchanged otherwise.

| Bit | Set condition | Clear conditions |
|---|---|---|
| CHF[n] | A capture of channel n, or a qualified match of channel n | A write to STATUS with PWDATA[n] = 1 completes; a read of CHVALn completes while CAPT = 1 |
| OVC[n] | A capture of channel n while CHF[n] = 1 and no clear condition of CHF[n] holds on the same edge | A write to STATUS with PWDATA[4 + n] = 1 completes |
| UPF | An update event | A write to STATUS with PWDATA[8] = 1 completes |
| WRF | A wrap | A write to STATUS with PWDATA[9] = 1 completes |
| TRF | A trigger event | A write to STATUS with PWDATA[10] = 1 completes |

Same-edge collisions:

| Bit | Events on the same edge | Value after the edge |
|---|---|---|
| any STATUS bit | its set condition and a clear condition | 1 |
| CHF[n] | a capture of channel n and a completing read of CHVALn | 1; the read returns CHVALn from before the edge |
| CHF[n], OVC[n] | a capture of channel n while CHF[n] = 1, and a clear condition of CHF[n] | CHF[n] = 1; OVC[n] has no set condition |
| CHF[n] | its set condition and a completing write to CHCFGn that changes CAPT, OMODE, MSEL, EDGE or CDIV | 1 |
| UPF | a forced update and a wrap while RCNT = 0 | 1 |
| UPF, WRF | its set condition and a completing write to CTRL that clears RUN or changes CMODE | 1 |
| TRF | a trigger event and a completing write to CTRL that clears TGSTART and TGRESTART | 1 |

**Interrupt.** `IRQ` is a register. After every edge it is 1 if (STATUS AND IRQEN) is not 0, and 0 otherwise. A STATUS bit whose IE bit is 0 is set and cleared by the rules above and has no effect on `IRQ`. When a write sets the IE bit of a STATUS bit that is 1, `IRQ` is 1 after the edge exactly 1 PCLK cycle after the edge on which the write completes.
