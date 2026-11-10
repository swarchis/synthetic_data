# gen_timer: general-purpose 32-bit timer with capture/compare channels, APB interface

A general-purpose timer in the style of a microcontroller timer. A 32-bit counter, clocked through a 16-bit prescaler, counts up, down, or up and down (center-aligned) over a programmable period. Four channels each work either as a **compare** channel (a flag on a counter match, and an output pin that is set, cleared, toggled, forced or pulse-width modulated) or as a **capture** channel (the counter value is stored when an edge arrives on an input pin, after a synchronizer, a programmable digital filter, an input select, an edge select and an edge prescaler). The prescaler, the period and the compare values have preload registers that take effect at the **update event**, which comes from the counter reaching the end of its period (every time, or every few times, set by a repetition counter), from a software request, or from a trigger. The trigger is a pin capture of channel 0; it can start the counter and restart it. One-pulse mode stops the counter at the update event. Nine sticky flags (update, four channel flags, four overcapture flags) with interrupt enables drive one interrupt output. Software controls the block through an APB3 slave port.

The file contains these modules: `gen_timer` (top: APB decode, read multiplexer, filter sample divider), `gen_timer_base` (control register, prescaler, counter, repetition counter, update event), `gen_timer_chan` (one capture/compare channel, used four times), `gen_timer_capin` (capture input path), `gen_timer_filter` (digital filter), `gen_timer_sync` (two-flop synchronizer) and `gen_timer_flags` (flags and interrupt). Tests use only the top-level ports. The design is original work.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. All state changes on its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous** (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data, combinational (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Capture input pins. Bit n belongs to channel n. |
| pwm_o | out | 4 | Compare output pins. Bit n belongs to channel n. Each bit is a register. |
| IRQ | out | 1 | Interrupt request, active high. A register. |

## Conventions

- An **edge** is a rising edge of PCLK at which PRESETn = 1. State changes only on edges, or by reset.
- Every rule is evaluated with the values that the state, the bus signals and the pins have **just before the edge**, and all changes of one edge happen together. So state that changes on an edge (by a bus write or by hardware) is seen with its old value by every other rule on that same edge. "X takes Y" means that X has the value Y after the edge, with Y worked out from the values before the edge.
- Where an item of state has a numbered list of rules, the first rule whose condition holds is applied and the others are skipped. If no rule applies, the item keeps its value.
- All arithmetic and comparisons are unsigned. Additions and subtractions wrap modulo the width of the item (for the 32-bit counter: 0xFFFFFFFF + 1 = 0 and 0 − 1 = 0xFFFFFFFF).
- n is a channel number, 0 to 3. For a field of CCMRn such as CCS, "CCS[n]" is that field of channel n.
- A **write to R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 1 and PADDR selecting register R. A **read of R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 0 and PADDR selecting R. Every such edge counts, also when PSEL and PENABLE stay 1 for several cycles.
- Example of these conventions: the first transfer after reset is a write to CTRL with PWDATA = 0x001, on edge E. CEN reads 1 from just after E. Edge E + 1 is the first count tick (just before it CEN = 1 and PCNT = PSC_A), so CNT reads 0 between E and E + 1, and 1 just after E + 1.

## APB writes and reads

- **Selection.** The register is selected by PADDR[11:2]: it is the register at offset 4 × PADDR[11:2] in the register map. PADDR[1:0] and PADDR[31:12] are ignored for writes, reads and read side effects. Offsets 0x028, 0x02C and 0x050 to 0xFFC are unmapped.
- **Writes.** On a write, the selected register takes the bits of PWDATA that it implements; the other bits of PWDATA are ignored. Writes to STAT and EVT do not store the data: see "Flags and interrupt" and "EVT". Writes to MIS, PINS and unmapped offsets do nothing. A write to CCRn does nothing while CCS[n] = 1. There is no error response. PREADY is 1 in every cycle, so every transfer completes in its first access cycle.
- **Reads.** PRDATA is combinational and depends only on PADDR[11:2] and on the selected register, in every cycle (not only during a read transfer, and whatever PSEL, PENABLE and PWRITE are). It shows the present value of the selected register, with every bit that the register does not implement as 0. EVT and unmapped offsets return 0x00000000.
- **Read side effect.** There is exactly one: a read of CCRn while CCS[n] = 1 clears the channel flag CCF[n] (see "Flags and interrupt"). No other read changes anything.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 12 | RW | 0x000 | Control (see "CTRL"). CEN and DIR are also changed by hardware. |
| 0x04 | STAT | 9 | R, write 1 to clear | 0x000 | Flags (see "Flags and interrupt"). |
| 0x08 | IEN | 9 | RW | 0x000 | Interrupt enables, same bit positions as STAT. |
| 0x0C | MIS | 9 | R | 0x000 | STAT AND IEN, bit by bit. |
| 0x10 | EVT | 9 | W | reads 0 | Software events (see "EVT"). |
| 0x14 | CNT | 32 | RW | 0x00000000 | The counter. |
| 0x18 | PSC | 16 | RW | 0x0000 | Prescaler preload register. |
| 0x1C | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload (period) preload register. |
| 0x20 | RCR | 8 | RW | 0x00 | Repetition value (see "Repetition counter"). |
| 0x24 | PINS | 4 | R | 0x0 | Bit n = FLT[n], the filtered level of `cap_i[n]` (see "Capture input path"). |
| 0x30, 0x34, 0x38, 0x3C | CCMR0 to CCMR3 | 16 | RW | 0x0000 | Channel n mode (see "CCMRn"). |
| 0x40, 0x44, 0x48, 0x4C | CCR0 to CCR3 | 32 | RW (R only while CCS[n] = 1) | 0x00000000 | Channel n compare preload value, or captured value. |

A read returns the register itself: PSC, ARR, RCR and CCRn return the value last stored in that register (by a write, or for CCRn by a capture), not the working values described under "Working state".

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CEN | Counter enable. Also set and cleared by hardware (see "Counter enable"). |
| 1 | OPM | One-pulse mode. |
| 2 | DIR | Counting direction: 0 = up, 1 = down. Also changed by hardware while CMS = 1 (see "Counter"). A read returns the present direction. |
| 3 | CMS | Center-aligned mode: 0 = the counter keeps one direction, 1 = it turns around at each end. |
| 4 | ARPE | Auto-reload preload enable. |
| 5 | UDIS | Update disable. |
| 6 | URS | Update request source. |
| 7 | (reserved) | Reads 0, writes ignored. |
| 9:8 | FDIV | Filter sample divider (see "Capture input path"). |
| 10 | TSTART | Trigger start: a trigger sets CEN. |
| 11 | TRST | Trigger restart: a trigger is a restart. |
| 31:12 | (reserved) | Read 0, writes ignored. |

A write to CTRL stores PWDATA bits 11:8 and 6:0 into these fields, CEN and DIR included.

### EVT (0x10, write only)

A write to EVT stores nothing. Each 1 in PWDATA bits 3:0 and 8 requests an event on that edge; 0 bits, and bits 7:4 and 31:9, do nothing.

| Bits | Name | Event |
|---|---|---|
| 3:0 | CCG | Bit n = 1: software capture/compare event on channel n (see "Capture events" and "Flags and interrupt"). |
| 8 | UG | 1: **software update** (see "Time base"). |

### CCMRn (0x30 + 4n)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCE | Channel enable: enables the pin output in compare mode and the pin captures in capture mode. |
| 1 | CCS | Channel mode: 0 = compare, 1 = capture. |
| 2 | POL | Output polarity: 1 = the pin is the inverted output reference. |
| 3 | CCPE | Compare preload enable. |
| 6:4 | OCM | Output mode (see "Output reference"). |
| 7 | ICX | Capture input select: 0 = the channel's own filtered input, 1 = the filtered input of the paired channel (see "Capture input path"). |
| 9:8 | EDGE | Capture edge select: bit 8 = 1 selects rising edges, bit 9 = 1 selects falling edges. |
| 11:10 | ICPSC | Capture prescaler (see "Capture events"). |
| 15:12 | ICF | Filter length (see "Capture input path"). |
| 31:16 | (reserved) | Read 0, writes ignored. |

All 16 bits are stored and read back in both channel modes.

## Working state

The rules use the following state in addition to the registers of the map. It is not readable, except FLT (in PINS).

| Name | Width | Reset | Meaning |
|---|---|---|---|
| PSC_A | 16 | 0 | Active prescaler value. |
| PCNT | 16 | 0 | Prescaler counter. |
| ARR_A | 32 | 0xFFFFFFFF | Active auto-reload value. |
| RCNT | 8 | 0 | Repetition counter. |
| CCR_A[n] | 32 | 0 | Active compare value of channel n. |
| REF[n] | 1 | 0 | Output reference of channel n. |
| SYN[n] | 1 | 0 | Synchronized `cap_i[n]`. |
| FLT[n] | 1 | 0 | Filtered `cap_i[n]`. |
| FCNT[n] | 4 | 0 | Filter counter of channel n. |
| PREV[n] | 1 | 0 | Previous value of the selected capture input of channel n. |
| EVC[n] | 3 | 0 | Capture edge counter of channel n. |
| FDC | 3 | 0 | Filter sample divider counter. |

## Time base

### Events

On every edge:

- A **count tick** occurs if CEN = 1 and PCNT = PSC_A.
- An **overflow** occurs if there is a count tick, DIR = 0 and CNT = ARR_A.
- An **underflow** occurs if there is a count tick, DIR = 1 and CNT = 0.
- A **period end** occurs if there is an overflow or an underflow, and RCNT = 0.
- A **software update** occurs on a write to EVT with PWDATA[8] = 1.
- A **trigger** occurs if there is a pin capture of channel 0 (see "Capture events").
- A **restart** occurs if there is a software update, or a trigger while TRST = 1.
- An **update event** occurs if there is a period end or a restart (or both), and UDIS = 0.

Overflow and underflow occur only as defined here: CNT is compared with ARR_A and with 0 for equality.

A restart or a write to CNT on the edge of a count tick does not cancel the count tick: the overflow, underflow, period end and compare matches of that count tick still occur. Only the next values of CNT, DIR, PCNT and RCNT are then decided by the numbered lists below.

### Prescaler

PCNT:

1. On a restart, PCNT takes 0.
2. Otherwise, if CEN = 1: PCNT takes 0 if PCNT = PSC_A, else PCNT + 1.

While CEN = 0 and there is no restart, PCNT keeps its value.

PSC_A takes PSC on every update event, and changes at no other time. A write to PSC changes only PSC.

### Auto-reload

ARR_A:

1. On a write to ARR while ARPE = 0, ARR_A takes PWDATA.
2. Otherwise, on an update event while ARPE = 1, ARR_A takes ARR.

Every write to ARR stores PWDATA in ARR, whatever ARPE is.

**RLD**, the reload value used by the "Counter" rules, is ARR if the edge has an update event and ARPE = 1, and ARR_A otherwise.

### Repetition counter

RCNT:

1. On a restart, RCNT takes RCR.
2. Otherwise, on an overflow or an underflow: RCNT takes RCR if RCNT = 0, else RCNT − 1.

A write to RCR changes only RCR.

### Counter

CNT:

1. On a write to CNT, CNT takes PWDATA.
2. Otherwise, on a restart: CNT takes 0 if CMS = 1 or DIR = 0, and RLD if CMS = 0 and DIR = 1.
3. Otherwise, on a count tick, CNT takes the value given by this table:

| DIR | CNT | CNT takes, if CMS = 0 | CNT takes, if CMS = 1 |
|---|---|---|---|
| 0 | = ARR_A (overflow) | 0 | CNT − 1 |
| 0 | ≠ ARR_A | CNT + 1 | CNT + 1 |
| 1 | = 0 (underflow) | RLD | 1 |
| 1 | ≠ 0 | CNT − 1 | CNT − 1 |

DIR (CTRL bit 2):

1. On a write to CTRL, DIR takes PWDATA[2].
2. Otherwise, if CMS = 1 and there is a restart, DIR takes 0.
3. Otherwise, if CMS = 1 and there is an overflow or an underflow, DIR is inverted.

### Counter enable

CEN (CTRL bit 0):

1. On a write to CTRL, CEN takes PWDATA[0].
2. Otherwise, on a trigger while TSTART = 1, CEN takes 1.
3. Otherwise, on an update event while OPM = 1, CEN takes 0.

### Update event

An update event has these effects, all on its own edge:

- PSC_A takes PSC;
- ARR_A takes ARR if ARPE = 1 (subject to "Auto-reload");
- CCR_A[n] takes CCRn for each channel with CCS[n] = 0 and CCPE[n] = 1 (subject to "Compare value");
- CEN is cleared if OPM = 1 (subject to "Counter enable");
- UIF is set if the edge has a period end, or if URS = 0 (see "Flags and interrupt").

UDIS acts only through the definition of the update event: count ticks, overflow, underflow, period end, trigger and restart do not depend on UDIS.

## Compare channels (CCS[n] = 0)

### Compare value

CCRn (the register at 0x40 + 4n):

1. On a capture event of channel n (see "Capture events"), CCRn takes CNT.
2. Otherwise, on a write to CCRn while CCS[n] = 0, CCRn takes PWDATA.

CCR_A[n]:

1. On a write to CCRn while CCS[n] = 0 and CCPE[n] = 0, CCR_A[n] takes PWDATA.
2. Otherwise, on an update event while CCS[n] = 0 and CCPE[n] = 1, CCR_A[n] takes CCRn.

CCR_A[n] changes at no other time: not by a capture, and not when CCS[n] or CCPE[n] is written.

### Compare match

A **compare match** of channel n occurs on an edge that has a count tick, with CCS[n] = 0 and CNT = CCR_A[n]. It sets CCF[n] (see "Flags and interrupt") and acts on REF[n] as described below. It does not depend on CCE[n] or OCM[n].

### Output reference

On an edge with CCS[n] = 1, REF[n] keeps its value. On an edge with CCS[n] = 0, it is updated according to OCM[n]:

| OCM | Name | REF[n] |
|---|---|---|
| 0 | Frozen | keeps its value |
| 1 | Set on match | takes 1 on a compare match of channel n, else keeps its value |
| 2 | Clear on match | takes 0 on a compare match of channel n, else keeps its value |
| 3 | Toggle on match | is inverted on a compare match of channel n, else keeps its value |
| 4 | Force low | takes 0 |
| 5 | Force high | takes 1 |
| 6 | PWM mode 1 | takes P[n] |
| 7 | PWM mode 2 | takes NOT P[n] |

P[n] is 1 if (DIR = 0 and CNT < CCR_A[n]) or (DIR = 1 and CNT ≤ CCR_A[n]), and 0 otherwise. For OCM 4 to 7 this is done on every edge with CCS[n] = 0, with or without a count tick and whatever CEN is.

### Output pin

On every edge, `pwm_o[n]` takes (REF[n] XOR POL[n]) if CCE[n] = 1 and CCS[n] = 0, and takes 0 otherwise.

## Capture channels (CCS[n] = 1)

### Capture input path

This path works on every edge for every channel, whatever CCS[n], CCE[n] and CEN are.

- **Synchronizer.** Two registers in series, both reset to 0: on every edge the first takes `cap_i[n]` and the second, SYN[n], takes the first.
- **Sample divider.** FDC takes FDC + 1 on every edge; nothing else changes it. An edge is a **sample tick** if the low FDIV bits of FDC are all 0: every edge for FDIV = 0; FDC[0] = 0 for FDIV = 1; FDC[1:0] = 0 for FDIV = 2; FDC[2:0] = 0 for FDIV = 3. FDC and the sample tick are shared by the four channels.
- **Filter.** On a sample tick:
  1. if SYN[n] = FLT[n], FCNT[n] takes 0;
  2. otherwise, if FCNT[n] ≥ ICF[n], FLT[n] takes SYN[n] and FCNT[n] takes 0;
  3. otherwise FCNT[n] takes FCNT[n] + 1.

  On an edge that is not a sample tick, FLT[n] and FCNT[n] keep their values.
- **Input select.** The selected input X[n] is FLT[n] if ICX[n] = 0, and FLT[m] if ICX[n] = 1, where m is the paired channel: m = 1, 0, 3, 2 for n = 0, 1, 2, 3. X[n] is not a register: it is the present value of the selected FLT. FLT[m] is made from `cap_i[m]` with ICF[m].
- **Edge detector.** PREV[n] takes X[n] on every edge. An edge has a **selected input edge** of channel n if (X[n] = 1, PREV[n] = 0 and CCMRn bit 8 = 1) or (X[n] = 0, PREV[n] = 1 and CCMRn bit 9 = 1).

### Capture events

Channel n is **armed** when CCE[n] = 1 and CCS[n] = 1.

EVC[n]:

1. If channel n is not armed, EVC[n] takes 0.
2. Otherwise, on a selected input edge of channel n, EVC[n] takes EVC[n] + 1 (modulo 8).

A **pin capture** of channel n occurs on an edge where the channel is armed, there is a selected input edge of channel n, and the low ICPSC[n] bits of EVC[n] are all 1: always for ICPSC = 0; EVC[n] bit 0 = 1 for ICPSC = 1; EVC[n] bits 1:0 = 3 for ICPSC = 2; EVC[n] = 7 for ICPSC = 3.

A **software capture** of channel n occurs on a write to EVT with PWDATA[n] = 1 while CCS[n] = 1. It does not depend on CCE[n], on the input or on EVC[n], and it does not change EVC[n]. It is not a pin capture, so a software capture of channel 0 is not a trigger.

A **capture event** of channel n is a pin capture or a software capture of channel n; both on one edge are one capture event. On a capture event CCRn takes CNT, CCF[n] is set, and OVC[n] is set under the condition given in "Flags and interrupt".

While CCS[n] = 1 there are no compare matches of channel n, REF[n] and CCR_A[n] keep their values, and writes to CCRn do nothing.

## Flags and interrupt

STAT, IEN and MIS use the same bit positions:

| Bits | Name | Set by |
|---|---|---|
| 3:0 | CCF | Bit n: a compare match of channel n; a capture event of channel n; a write to EVT with PWDATA[n] = 1 (in either channel mode). |
| 7:4 | OVC | Bit 4 + n: an overcapture on channel n (below). |
| 8 | UIF | An update event on an edge that has a period end; any update event while URS = 0. |
| 31:9 | (reserved) | Read 0, writes ignored. |

- **Clearing.** A write to STAT clears each flag whose PWDATA bit is 1 and does not change the others. A read of CCRn while CCS[n] = 1 clears CCF[n], and only that flag.
- **Set wins.** A flag that is set and cleared on the same edge is 1 after the edge.
- **Overcapture.** OVC[n] is set on an edge that has a capture event of channel n, with CCF[n] = 1, and with no clear of CCF[n] on that edge (neither a write to STAT with PWDATA[n] = 1, nor a read of CCRn while CCS[n] = 1).
- A flag with no set and no clear on an edge keeps its value.

A write to EVT with PWDATA[n] = 1 while CCS[n] = 0 sets CCF[n], and that bit has no other effect: it is not a compare match, and it does not change REF[n], CCRn or CCR_A[n].

IEN is a plain 9-bit read/write register. MIS reads STAT AND IEN and is not a register of its own.

`IRQ` is a register: on every edge it takes 1 if (STAT AND IEN) is not zero, and 0 otherwise.

## Limit values

- **Prescaler 0.** While PSC_A = 0, PCNT is 0, so every edge with CEN = 1 is a count tick.
- **Counter wrap.** CNT + 1 and CNT − 1 wrap as stated under "Conventions". Such a wrap is not an overflow or an underflow unless the conditions under "Events" hold.
- **Filter length 0.** With ICF[n] = 0, rule 2 of the filter applies on every sample tick with SYN[n] ≠ FLT[n]. FCNT[n] never passes 15: at FCNT[n] = 15 rule 2 applies for every ICF[n].
- **Small counters.** FDC and EVC[n] wrap from 7 to 0. RCNT is decremented only when it is not 0.

## Reset

While PRESETn = 0, all state holds its reset value, taken as soon as PRESETn falls (no clock edge is needed), and rising edges of PCLK and bus transfers have no effect. Reset values: ARR and ARR_A are 0xFFFFFFFF; every other register of the map, every item under "Working state", both synchronizer registers of each channel, `pwm_o` and `IRQ` are 0. PREADY is 1 and PRDATA keeps showing the selected register (at its reset value) during reset. The first rising edge of PCLK after PRESETn has returned to 1 is a normal edge. PRESETn is expected to change away from rising edges of PCLK.
