# gen_timer: 32-bit timer with four capture/compare channels, APB interface

A general-purpose 32-bit timer. A 16-bit prescaler divides PCLK into count ticks, and on each count tick the counter steps in one of four counting modes: up, down, or up and down in a triangle with one of two choices of update events. The prescaler value, the reload value and the four compare values each have a stored copy that software writes and an active copy that the hardware uses; the active copies take the stored values at update events (a counter wrap or turnaround, or a software request), and the reload and compare values can instead be written straight through. Each of the four channels either compares the counter with its active compare value to drive a pin `pwm_o[n]` (eight output actions, including two PWM shapes and direction-qualified matches), or captures the counter value on a filtered transition of its input pin `cap_i[n]`. Flags record update events, compare matches, captures and lost captures; enabled flags drive a registered interrupt line. Software controls the block through an APB slave port.

The file `gen_r15_opus.v` contains `gen_timer` (top: APB decode, read mux, interrupt), `gen_timer_tbase` (prescaler, counter, update events), `gen_timer_chan` (one channel, instantiated four times), `gen_timer_infilt` (capture input filter) and `gen_timer_sync2` (two-stage synchronizer). Tests use only the top-level ports.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, asynchronous (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Bits [11:2] select a register; bits [31:12] and [1:0] are ignored. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB interface"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Capture inputs, asynchronous to PCLK. Bit n belongs to channel n (see "Capture input path"). |
| pwm_o | out | 4 | Channel outputs. Bit n belongs to channel n (see "Compare"). |
| IRQ | out | 1 | Interrupt request, active high (see "Interrupt"). |

## Timing conventions

- **Edges.** "Edge" means a rising edge of PCLK. Every register changes only on edges, except that PRESETn = 0 forces reset values at once. A value *before* an edge is the value held in the clock cycle that ends at that edge; a value *after* an edge is the value held in the cycle that starts at it. Edge E+k is the k-th edge after edge E.
- **Decision rule.** Unless a rule names a value *after* the edge, every decision the block makes on an edge uses register and field values from before that edge, so a written field takes part in decisions from the edge after its write edge.

## APB interface

- **Access phase.** A cycle with PSEL = 1 and PENABLE = 1 is an access phase. PREADY is always 1, so each access phase lasts one cycle, and its effects happen on the edge that ends it: the *access edge* (for a write, the *write edge*). No other cycle has any effect. There is no error response.
- **Writes.** On the access edge of a transfer with PWRITE = 1, the register selected by PADDR[11:2] takes PWDATA as its row in the register table states. Writes to TSR, to unmapped offsets and to reserved bits change nothing.
- **Reads.** PRDATA is combinational. In every cycle, whatever PSEL, PENABLE and PWRITE are, it shows the register selected by PADDR[11:2] as it is after the most recent edge. A value that changes on edge E is returned by a read transfer whose access edge is E+1 or later; a read transfer whose access edge is E returns the old value. SWEV, reserved bits and unmapped offsets read 0.
- **Read side effects.** A read transfer (PWRITE = 0) has an effect on its access edge only where the register table lists one.

## Register map

Offsets are byte offsets. Channel n (n = 0 to 3) has CHnCFG at 0x20 + 4n and CHnVAL at 0x30 + 4n. Every offset from 0x000 to 0xFFF not listed is unmapped. "Immediate" means the field takes the written value on the write edge.

| Offset | Register | Field | Bits | Access | Reset value and what it selects | Write timing | Read value and side effects |
|---|---|---|---|---|---|---|---|
| 0x00 | TCR | RUN | 0 | RW | 0: no count ticks; the prescaler counter holds | Immediate, except that a one-shot stop on the write edge wins (see "Update events"). | 1: count ticks happen (see "Prescaler"). Reads return the current value, including a clear by a one-shot stop. |
| | | ONESHOT | 1 | RW | 0: counter update events do not stop counting | Immediate. | 1: one-shot mode (see "Update events"). |
| | | UFSRC | 2 | RW | 0: every update event sets UPDF | Immediate. | 1: only counter update events set UPDF. |
| | | RLBUF | 3 | RW | 0: a RELOAD write also sets the active reload value | Immediate; applies to RELOAD writes on later edges. | 1: a RELOAD write leaves the active reload value to the next update event. |
| | | CMODE | 5:4 | RW | 00: UP | Immediate. | Counting mode: 00 UP, 01 DOWN, 10 TRI-V, 11 TRI-PV (see "Counter"). |
| | | — | 31:6 | RO | 0 | Ignored. | 0. |
| 0x04 | IEN | UPDIE | 0 | RW | 0: UPDF does not drive IRQ | Immediate. | 1: UPDF drives IRQ (see "Interrupt"). |
| | | CHIE | 4:1 | RW | 0: no CHFn drives IRQ | Immediate. | Bit 1+n = 1: CHFn drives IRQ. |
| | | — | 31:5 | RO | 0 | Ignored. | 0. |
| 0x08 | TFR | UPDF | 0 | W1C | 0: no update event recorded | Writing 1 clears the bit on the write edge unless it sets on that edge; writing 0 has no effect. | Update flag (see "Update events"). |
| | | CHF | 4:1 | W1C | 0: no channel event recorded | As UPDF. | Bit 1+n: channel flag CHFn (see "Channel flags"). |
| | | CHOVF | 8:5 | W1C | 0: no overcapture recorded | As UPDF. | Bit 5+n: overcapture flag CHOVFn (see "Channel flags"). |
| | | — | 31:9 | RO | 0 | Ignored. | 0. |
| 0x0C | SWEV | UPDREQ | 0 | WO | 0 | Writing 1 makes a software update event on the write edge, whatever RUN is (see "Update events"); writing 0 does nothing. | Reads 0. |
| | | CHREQ | 4:1 | WO | 0 | Writing 1 to bit 1+n makes a channel event request on channel n on the write edge (see "Compare" and "Capture"); writing 0 does nothing. | Reads 0. |
| | | — | 31:5 | WO | 0 | Ignored. | Reads 0. |
| 0x10 | TSR | DIR | 0 | RO | 0: up | Writes ignored. | Counting direction: 0 up, 1 down (see "Counter"). |
| | | INLVL | 4:1 | RO | 0 | Writes ignored. | Bit 1+n: filtered level of cap_i[n] (see "Capture input path"). |
| | | — | 31:5 | RO | 0 | Writes ignored. | 0. |
| 0x14 | COUNT | COUNT | 31:0 | RW | 0 | The counter takes the written value on the write edge, whatever RUN is; a count tick on the write edge is lost (see "Counter"). | The counter. |
| 0x18 | PRESC | PRESC | 15:0 | RW | 0: one count tick per cycle once active | Stored on the write edge. The active prescaler value (reset 0, not readable) takes the stored value at the next update event. | The stored value. |
| | | — | 31:16 | RO | 0 | Ignored. | 0. |
| 0x1C | RELOAD | RELOAD | 31:0 | RW | 0xFFFFFFFF | Stored on the write edge. With RLBUF = 0 the active reload value (reset 0xFFFFFFFF, not readable) also takes the written value on the write edge; with RLBUF = 1 it takes the stored value at the next update event. | The stored value. |
| 0x20+4n | CHnCFG | EN | 0 | RW | 0: pwm_o[n] is 0; filtered transitions do not capture | Immediate. | Compare mode: 1 drives pwm_o[n] from the reference level. Capture mode: 1 lets filtered transitions capture. |
| | | CAP | 1 | RW | 0: compare mode | Immediate. | 0: compare mode (see "Compare"); 1: capture mode (see "Capture"). |
| | | BUF | 2 | RW | 0: a CHnVAL write also sets the active compare value | Immediate; applies to CHnVAL writes on later edges. | 1: a CHnVAL write leaves the active compare value to the next update event. |
| | | INV | 3 | RW | 0: pwm_o[n] follows the reference level | Immediate. | 1: pwm_o[n] is the inverted reference level. |
| | | ACT | 6:4 | RW | 000: KEEP | Immediate. | Output action (table in "Compare"). |
| | | UPM | 7 | RW | 1: up matches are qualified | Immediate. | See "Compare". |
| | | DNM | 8 | RW | 1: down matches are qualified | Immediate. | See "Compare". |
| | | RISE | 9 | RW | 1: rising filtered transitions capture | Immediate. | See "Capture". |
| | | FALL | 10 | RW | 0: falling filtered transitions do not capture | Immediate. | See "Capture". |
| | | — | 11 | RO | 0 | Ignored. | 0. |
| | | FILT | 15:12 | RW | 0: filter length 1 | Immediate. A write whose FILT differs from the current FILT restarts the filter on its write edge (see "Capture input path"). | Filter length code (table in "Capture input path"). |
| | | — | 31:16 | RO | 0 | Ignored. | 0. |
| 0x30+4n | CHnVAL | CHnVAL | 31:0 | RW | 0 | With CAP = 0: stored on the write edge; with BUF = 0 the active compare value (reset 0, not readable) also takes the written value on the write edge, with BUF = 1 it takes the stored value at the next update event. With CAP = 1 the write is rejected and changes nothing. | The stored value: the last value written with CAP = 0 or the last captured value (see "Capture"). With CAP = 1, a read transfer clears CHFn on its access edge, unless CHFn sets on that edge; this acknowledges the captured value. |

No register access has any effect other than those listed in the register table.

## Reset

While PRESETn = 0, every register holds the reset value in the register table, and so do these values that are not readable: the prescaler counter (0), the active prescaler value (0), the active reload value (0xFFFFFFFF), the active compare values (0), the reference levels (0), both synchronizer stages of each channel (0) and the filter run counts (0). During reset pwm_o = 0, IRQ = 0, PREADY = 1, and PRDATA shows the reset value of the addressed register.

Let R be the first edge after PRESETn rises; the earliest write takes effect on R. TSR.INLVLn can first become 1 on edge R+2. Apart from TSR.INLVLn, no readable bit and no output other than PRDATA changes before the write edge of the first write; from then on each changes only as the rules below give.

## Prescaler

The prescaler counter (16 bits) and the active prescaler value produce count ticks. On each edge, the first matching rule applies:

1. A software update event happens on this edge: the prescaler counter becomes 0.
2. RUN = 1 and the prescaler counter equals the active prescaler value: the prescaler counter becomes 0.
3. RUN = 1: the prescaler counter increments by 1.
4. Otherwise it holds.

Every edge with RUN = 1 on which the prescaler counter equals the active prescaler value is a *count tick*, including an edge to which rule 1 applies. COUNT writes do not change the prescaler counter.

Worked example (division ratio): with the active prescaler value 4, the prescaler counter at 0 and RUN = 0, RUN is written to 1 on edge E. Edges E+1 to E+4 increment the prescaler counter to 4, edge E+5 is a count tick, and further count ticks fall on E+10, E+15 and so on: one count tick every PRESC + 1 = 5 PCLK cycles. With the active value 0 every edge with RUN = 1 is a count tick; with 0xFFFF every 65536th edge is.

## Counter

COUNT is the 32-bit counter. Its *active reload value* is the copy of RELOAD that the counting rules use. All comparisons in this section are unsigned.

**Lost ticks and steps.** A count tick is *lost* if, on its edge, the active reload value is 0, or COUNT is written, or a software update event happens. A lost tick does not step the counter, does not change DIR, and causes no compare match and no counter update event. Every count tick that is not lost is a *step*: COUNT takes the step value below. COUNT changes only by steps, COUNT writes and software update events.

| On one edge | COUNT after the edge |
|---|---|
| Step only | The step value. |
| Count tick and COUNT write | The written value (the tick is lost). |
| Count tick and software update event | The software update value (the tick is lost; see "Update events"). |
| Count tick with active reload value 0 | Unchanged (the tick is lost). |

| CMODE | Mode | Step value |
|---|---|---|
| 00 | UP | If COUNT ≥ the active reload value: 0, and the step is an *overflow*. Otherwise COUNT + 1. |
| 01 | DOWN | If COUNT = 0: the stored RELOAD value, and the step is an *underflow*. Otherwise COUNT − 1. |
| 10 | TRI-V | Triangle step. |
| 11 | TRI-PV | Triangle step. |

**Triangle step.** With DIR = 0, the step value is COUNT + 1 (0xFFFFFFFF steps to 0); if the step value is ≥ the active reload value, the step is a *peak* and DIR becomes 1 on that edge. With DIR = 1, the step value is 0 if COUNT ≤ 1, and that step is a *valley*: DIR becomes 0 on that edge; otherwise the step value is COUNT − 1.

**Counter update events.** An overflow, an underflow, a valley, and a peak in TRI-PV are *counter update events*. A peak in TRI-V is not.

**Direction.** TSR.DIR reads 0 while CMODE = UP and 1 while CMODE = DOWN. In TRI-V and TRI-PV, DIR changes only at peaks (to 1), at valleys (to 0) and at software update events (to 0). When CMODE changes from UP or DOWN to TRI-V or TRI-PV, DIR keeps the value it read under the old mode.

| On one edge | DIR after the edge |
|---|---|
| TCR write setting CMODE to UP | 0, whatever the step on that edge is. |
| TCR write setting CMODE to DOWN | 1, whatever the step on that edge is. |
| TCR write changing CMODE from UP to a TRI mode | 0. |
| TCR write changing CMODE from DOWN to a TRI mode | 1. |
| TCR write changing CMODE between TRI-V and TRI-PV, or rewriting a TRI mode, with a peak | 1. |
| TCR write changing CMODE between TRI-V and TRI-PV, or rewriting a TRI mode, with a valley | 0. |
| Software update event in a TRI mode | 0. |

## Update events

An *update event* happens on every edge with a counter update event, and on the write edge of a SWEV write with UPDREQ = 1 (a *software update event*). On each update event edge:

- the active prescaler value takes PRESC as it was before the edge;
- the active reload value takes RELOAD as it was before the edge, unless RELOAD is written on that edge with RLBUF = 0, in which case it takes the written value;
- each channel's active compare value takes CHnVAL as it was before the edge, unless CHnVAL is written on that edge with CAP = 0 and BUF = 0, in which case it takes the written value.

A software update event also sets COUNT on its edge: to 0 when CMODE is UP, TRI-V or TRI-PV, and to RELOAD as it was before the edge when CMODE is DOWN.

**UPDF.** With UFSRC = 0, UPDF sets on every update event edge; with UFSRC = 1, it sets only on counter update event edges. A TFR write with bit 0 = 1 clears it on its write edge.

| On one edge | UPDF after the edge |
|---|---|
| UPDF sets and TFR write with bit 0 = 1 | 1 |
| TFR write with bit 0 = 1, UPDF does not set | 0 |
| Neither | Unchanged |

**One-shot stop.** On a counter update event edge with ONESHOT = 1, RUN becomes 0 (a *one-shot stop*).

| On one edge | RUN after the edge |
|---|---|
| One-shot stop and TCR write (bit 0 = 0 or 1) | 0; the other TCR fields take the written values. |
| One-shot stop, no TCR write | 0 |
| TCR write, no one-shot stop | The written bit 0. |

## Compare

Channel n is in compare mode while CAP = 0. Each channel has an *active compare value* (32 bits), the copy of CHnVAL that the compare rules use.

**Compare match.** On an edge on which the counter steps, a channel with CAP = 0 has a *compare match* if COUNT after the edge equals the channel's active compare value after the edge. The match is an *up match* if DIR before the edge is 0 and a *down match* if DIR before the edge is 1. It is *qualified* if it is an up match with UPM = 1 or a down match with DNM = 1. A qualified match sets CHFn (see "Channel flags").

**Reference level.** Each channel has a reference level. On every edge with CAP = 0 it is updated according to ACT; on every edge with CAP = 1 it holds.

| ACT | Name | Reference level after the edge |
|---|---|---|
| 000 | KEEP | Unchanged. |
| 001 | SET | 1 on a qualified match; otherwise unchanged. |
| 010 | CLEAR | 0 on a qualified match; otherwise unchanged. |
| 011 | FLIP | Inverted on a qualified match; otherwise unchanged. |
| 100 | LOW | 0. |
| 101 | HIGH | 1. |
| 110 | LEAD | 1 if COUNT after the edge is less than the active compare value after the edge; otherwise 0. |
| 111 | TRAIL | 0 if COUNT after the edge is less than the active compare value after the edge; otherwise 1. |

**Output.** pwm_o[n] is the reference level XOR INV while EN = 1 and CAP = 0, and 0 otherwise. It is combinational from the current reference level, INV, EN and CAP.

**Channel event request with CAP = 0.** It sets CHFn on its write edge and changes nothing else.

## Capture input path

Each cap_i[n] has its own synchronizer and filter. They run in both modes and whatever EN is.

**Input timing.** cap_i[n] is asynchronous to PCLK, and the block samples it only at edges. There is no minimum level length: a level present at only one edge is sampled like any other level and passes through the synchronizer and filter by their rules below. The block acts on both the rising and the falling edges of cap_i[n]: the filter follows the level, and RISE and FALL select which filtered transitions capture. There is no timeout: when cap_i[n] stops toggling, the filter keeps following its rules on the constant level.

**Synchronizer.** Two flip-flop stages. If cap_i[n] has a new level at edge S, the first edge at which it is sampled, the *synchronized input* has that level after edge S+1.

**Filter.** FILT selects the filter length L:

| FILT | L | FILT | L |
|---|---|---|---|
| 0 | 1 | 8 | 12 |
| 1 | 2 | 9 | 16 |
| 2 | 3 | 10 | 20 |
| 3 | 4 | 11 | 24 |
| 4 | 5 | 12 | 32 |
| 5 | 6 | 13 | 40 |
| 6 | 8 | 14 | 48 |
| 7 | 10 | 15 | 64 |

The filter keeps a *run count* and the *filtered level* (TSR.INLVLn). On each edge, using values before the edge, the first matching rule applies:

1. A CHnCFG write on this edge carries a FILT value different from the current FILT: the run count becomes 0 and the filtered level does not change.
2. The synchronized input equals the filtered level: the run count becomes 0.
3. The run count equals L − 1: the filtered level takes the synchronized input and the run count becomes 0. The edge has a *filtered transition*: rising if the new filtered level is 1, falling if it is 0.
4. Otherwise the run count increments by 1.

## Capture

Channel n is in capture mode while CAP = 1.

**Capture.** A *capture* happens on an edge with CAP = 1 that has either a filtered transition selected by the edge select (rising with RISE = 1, or falling with FALL = 1) while EN = 1, or a channel event request on channel n (EN, RISE and FALL do not matter for a request). A selected filtered transition and a request on the same edge make one capture. On a capture edge:

- CHnVAL takes COUNT as it was before the edge;
- CHFn sets;
- CHOVFn sets if CHFn was 1 before the edge and the edge is neither the write edge of a TFR write with bit 1+n = 1 nor the access edge of a CHnVAL read transfer (an *overcapture*).

## Channel flags

CHFn sets on a capture, on a qualified compare match, and on a channel event request with CAP = 0. It clears on the write edge of a TFR write with bit 1+n = 1, and by a CHnVAL read as the register table states. CHOVFn sets on an overcapture and clears on the write edge of a TFR write with bit 5+n = 1. For both flags, setting wins over clearing on the same edge. Writes that change CAP, EN, ACT, UPM, DNM, RISE, FALL or FILT do not change either flag.

| On one edge | CHFn after the edge | CHOVFn after the edge |
|---|---|---|
| Capture, CHFn = 0 before the edge | 1 | Unchanged |
| Capture, CHFn = 1 before the edge, no TFR write and no CHnVAL read | 1 | 1 |
| Capture, CHFn = 1 before the edge, TFR write with bit 1+n = 1 and bit 5+n = 0 | 1 | Unchanged |
| Capture, CHFn = 1 before the edge, TFR write with bit 1+n = 1 and bit 5+n = 1 | 1 | 0 |
| Capture, CHFn = 1 before the edge, CHnVAL read | 1 | Unchanged |
| Overcapture and TFR write with bit 1+n = 0 and bit 5+n = 1 | 1 | 1 |
| Qualified match or request with CAP = 0, and TFR write with bit 1+n = 1 | 1 | Unchanged, or 0 if bit 5+n = 1 |
| TFR write with bit 1+n = 1, CHFn does not set | 0 | Unchanged, or 0 if bit 5+n = 1 |
| CHnVAL read with CAP = 1, CHFn does not set | 0 | Unchanged |
| TFR write with bit 5+n = 1, no overcapture | Per the rows above | 0 |

## Interrupt

IRQ is a register. On every edge it takes (UPDF AND UPDIE) OR (CHFn AND CHIEn, for any n from 0 to 3), using values before the edge. CHOVFn does not drive IRQ. While an enable bit is 0, its flag still sets and clears by its own rules and has no effect on IRQ. On the write edge of an IEN write that sets the enable bit of a flag that is 1, that flag does not yet affect IRQ; it makes IRQ 1 on the next edge if the flag and its enable bit are still 1 before that edge.
