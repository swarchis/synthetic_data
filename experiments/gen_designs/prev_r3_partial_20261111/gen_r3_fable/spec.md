# gen_timer: 32-bit general-purpose timer with four capture/compare channels, APB interface

A microcontroller-style general-purpose timer. A 16-bit prescaler divides the clock into ticks for a 32-bit counter that counts up, down, or up and down (center-aligned) between 0 and an auto-reload value. Each of the four channels is either a compare/PWM output (`pwm_o[n]`) or an input capture (`cap_i[n]`, through a synchronizer, a sample-count filter, an edge selector and an edge prescaler). The prescaler, auto-reload and compare values have preload registers whose shadow copies are loaded at the update event (counter overflow or underflow, a software request, or a trigger from a capture input). There is a one-pulse mode, a set of sticky write-1-to-clear flags with overcapture detection, per-flag interrupt enables and one interrupt output. Software controls the block through an APB3 slave port.

The file contains these modules: `gen_timer` (top: APB decode, read multiplexer, interrupt), `gt_timebase` (control register, prescaler, counter, update event), `gt_channel` (one capture/compare channel, four instances) and `gt_cap_filter` (capture input synchronizer and filter). Tests use only the top-level ports.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. All registers are clocked by its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, a register (see "Flags and interrupt"). Reset value 0. |
| cap_i | in | 4 | Capture inputs. Bit n belongs to channel n. |
| pwm_o | out | 4 | Compare/PWM outputs. Bit n belongs to channel n. 0 after reset. |

There are four channels, numbered n = 0 to 3. Every per-channel rule below applies to each channel separately.

## Timing conventions

- An **edge** is a rising edge of PCLK with PRESETn = 1. A **cycle** is the clock period that ends at an edge.
- Registers change only at edges (and at reset). Every condition in a rule that starts "on an edge ..." is evaluated with the values that the registers and the input ports have just before that edge, that is, during the cycle that the edge ends. The new register values are visible after the edge.
- So when a rule copies register A into register B on an edge and A itself is changed on the same edge (for example by a bus write), B receives the old value of A.
- When several rules change the same register on the same edge, the priority stated for that register decides.
- `pwm_o` and `PRDATA` are combinational functions of registers (`PRDATA` also of `PADDR`). `IRQ` is a register.

## APB writes and reads

- **Address decoding.** The register is selected by PADDR[11:2]. PADDR[31:12] and PADDR[1:0] are ignored, so each register also answers at every address that differs only in those bits.
- **Writes.** A write transfer takes effect on an edge with PSEL = 1, PENABLE = 1 and PWRITE = 1. The selected register takes the low bits of PWDATA (as wide as the register); bits marked reserved are not stored. Writes to unmapped addresses and to read-only registers do nothing. There is no error response and no wait state.
- **Reads.** PRDATA is combinational and depends only on PADDR[11:2] and the current register values, in every cycle (whatever PSEL, PENABLE and PWRITE are, and whether or not a transfer is in progress). It shows the selected register zero-extended to 32 bits; reserved bits read 0. EGR (write-only) and every unmapped address read `0x00000000`.
- **Read side effect.** A read transfer is an edge with PSEL = 1, PENABLE = 1 and PWRITE = 0. Only one register has a read side effect: a read transfer at CCRn while channel n is in capture mode clears flag CCIFn on that edge (see "Flags and interrupt"). PRDATA during that cycle shows CCRn as it is before the edge.
- A cycle with PSEL = 0 or PENABLE = 0 is not a transfer: it causes no write and no read side effect, whatever the other bus inputs are.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 12 | RW | 0x000 | Control (see "Control register"). Bits 0 (EN) and 5 (DIR) are also changed by hardware. |
| 0x04 | PSC | 16 | RW | 0x0000 | Prescaler preload value. Used only through its shadow (see "Update event and shadow registers"). |
| 0x08 | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload register. |
| 0x0C | CNT | 32 | RW | 0x00000000 | The counter. Reads return its current value; a write loads it (see "Prescaler and counter"). |
| 0x10 | EGR | 5 | W | reads 0 | Event generation: bit 0 UG, bits 4:1 CCG0 to CCG3 (see "Software events"). Nothing is stored. |
| 0x14 | SR | 12 | R, write 1 to clear | 0x000 | Flags: bit 0 UIF, bits 4:1 CCIF0 to CCIF3, bits 11:8 CCOF0 to CCOF3. Bits 7:5 are reserved. |
| 0x18 | IER | 12 | RW | 0x000 | Interrupt enables, same bit positions as SR. Bits 7:5 are reserved. |
| 0x1C | MIS | 12 | R | 0x000 | SR AND IER. |
| 0x20, 0x24, 0x28, 0x2C | CHCFG0 to CHCFG3 | 16 | RW | 0x0000 | Channel configuration (see "Channel configuration"). Bit 7 is reserved. |
| 0x30, 0x34, 0x38, 0x3C | CCR0 to CCR3 | 32 | RW in compare mode, R in capture mode | 0x00000000 | Capture/compare register of channel n. |
| 0x40 | CHSTAT | 8 | R | 0x00 | Bits 3:0: filtered capture input level of channels 3 to 0 (bit n = channel n). Bits 7:4: output reference of channels 3 to 0 (bit 4+n = channel n). |

Every other word offset (0x44 to 0xFFC) is unmapped.

Besides these, the block has registers that software cannot read: the shadow registers (prescaler shadow, ARR shadow, one CCR shadow per channel), the prescaler counter, and per-channel state described in the channel sections. Each is defined below with its reset value.

## Control register (CTRL)

| Bits | Name | Meaning |
|---|---|---|
| 0 | EN | Counter enable. |
| 1 | OPM | One-pulse mode: EN is cleared by an update event. |
| 2 | ARPE | Auto-reload preload enable: selects the active auto-reload value (below). |
| 3 | UDIS | Update disable: while 1, no update event occurs. |
| 4 | URS | Update request source: while 1, a re-initialization does not set UIF. |
| 5 | DIR | Count direction: 0 = up, 1 = down. Software can write it in every mode; in center-aligned mode the counter also changes it. |
| 7:6 | CMS | 00 = edge-aligned mode. 01, 10, 11 = center-aligned mode; the three codes differ only in when compare flags are set (see "Compare mode"). |
| 8 | TRST | A trigger event re-initializes the counter. |
| 9 | TSTA | A trigger event sets EN. |
| 11:10 | TSEL | Number of the channel whose pin capture events are the trigger events. |

A write to CTRL stores all 12 bits, with two exceptions decided on each edge by these priorities:

- **EN**: (1) if a trigger event occurs and TSTA = 1, EN becomes 1; (2) otherwise, if an update event occurs and OPM = 1, EN becomes 0; (3) otherwise, if CTRL is written, EN takes PWDATA[0]; (4) otherwise it holds.
- **DIR**: (1) if a turn-around occurs (see "Prescaler and counter"), DIR is inverted; (2) otherwise, if CTRL is written, DIR takes PWDATA[5]; (3) otherwise it holds.

TSTA, OPM and the other fields used in these conditions are the values before the edge, as everywhere.

## Prescaler and counter

Definitions, valid in every cycle:

- The **active auto-reload value** is ARR when ARPE = 0, and the ARR shadow when ARPE = 1.
- **Counting is enabled** when EN = 1 and the active auto-reload value is not 0.
- A **re-initialization** occurs on an edge on which EGR is written with UG = 1, or on which a trigger event occurs while TRST = 1.

**Prescaler counter** (16 bits, reset 0). On each edge:

1. on a re-initialization it becomes 0;
2. otherwise, if counting is enabled: if it equals the prescaler shadow it becomes 0, else it increments by 1;
3. otherwise it holds.

A **tick** is an edge on which counting is enabled and the prescaler counter equals the prescaler shadow. So after a tick that leaves the prescaler shadow at P, the next tick is the (P + 1)-th following edge with counting enabled (every such edge for P = 0, every second one for P = 1), unless a re-initialization comes first.

**Counter CNT.** On each edge, the first matching rule applies:

1. **Re-initialization:** CNT becomes 0 if DIR = 0. If DIR = 1, CNT becomes ARR (the register) when UDIS = 0, and the active auto-reload value when UDIS = 1.
2. **Write to CNT:** CNT takes PWDATA.
3. **Tick:** the counter takes a *counting step*:
   - DIR = 0 (up): if CNT equals the active auto-reload value, this is an **overflow**: CNT becomes 0 in edge-aligned mode, or CNT − 1 in center-aligned mode. Otherwise CNT increments by 1 (0xFFFFFFFF wraps to 0).
   - DIR = 1 (down): if CNT equals 0, this is an **underflow**: in edge-aligned mode CNT becomes ARR (the register) when UDIS = 0 and the active auto-reload value when UDIS = 1; in center-aligned mode CNT becomes 1. Otherwise CNT decrements by 1.
4. Otherwise CNT holds.

Overflow and underflow happen only when the counting step is actually taken (rule 3). On a tick that coincides with a re-initialization or with a write to CNT, the counter does not step and there is no overflow or underflow; the prescaler counter still follows its own rules on that edge.

Both comparisons are for equality only. A counter that is above the active auto-reload value while counting up keeps counting up, through 0xFFFFFFFF and 0, until it equals the active auto-reload value.

In center-aligned mode (CMS ≠ 00) an overflow or an underflow is a **turn-around**: DIR is inverted on that edge (see the DIR priority in "Control register"). In edge-aligned mode the counter never changes DIR.

Example of the conventions: with the prescaler shadow 0, the prescaler counter 0, CNT = 0, ARR = 3, ARPE = 0, DIR = 0 and CMS = 00, a write of EN = 1 on edge W (and no other bus activity) gives CNT = 0 after W, 1 after W+1, 2 after W+2, 3 after W+3 and 0 after W+4 (the overflow is on edge W+4).

## Update event and shadow registers

An **update event** occurs on an edge on which UDIS = 0 and one of these happens: an overflow, an underflow, or a re-initialization. While UDIS = 1 there is no update event: the counter and the prescaler counter still do everything described above (overflow, underflow, turn-around, re-initialization), but none of the effects in this section happens.

On an update event:

- the prescaler shadow takes PSC, the ARR shadow takes ARR, and the CCR shadow of each of the four channels takes that channel's CCR (whatever ARPE, the channel's mode and its PE bit are);
- UIF is set if the event comes from an overflow or underflow; if it comes from a re-initialization, UIF is set only if URS = 0;
- if OPM = 1, EN is cleared (priority in "Control register").

The shadow registers change only on update events (and at reset). Reset values: prescaler shadow 0, ARR shadow 0xFFFFFFFF, CCR shadows 0. The prescaler has no bypass: the prescaler counter is always compared with the shadow, never with PSC directly.

## Software events (EGR)

A write to EGR acts on that edge and stores nothing:

- bit 0 (UG) = 1: a re-initialization (see "Prescaler and counter"; with UDIS = 0 it is also an update event);
- bit 1 + n (CCGn) = 1: a software capture/compare event on channel n. In capture mode this is a capture event (see "Capture mode"). In compare mode it sets CCIFn and has no other effect.

Bits written as 0 do nothing, and bits 31:5 are ignored. Several bits can be set in one write; each acts independently.

## Trigger

A **trigger event** occurs on an edge on which the channel selected by TSEL has a *pin capture event* (see "Capture mode"; software capture events are not trigger events). On that edge:

- if TRST = 1, a re-initialization occurs, with exactly the effects of writing UG = 1;
- if TSTA = 1, EN becomes 1.

The capture itself takes place on the same edge and stores the value CNT had before the edge.

## Channel configuration (CHCFGn)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCE | Channel enable: enables the output in compare mode and pin captures in capture mode. |
| 1 | CAP | Mode: 0 = compare, 1 = capture. |
| 2 | POL | Output polarity (compare mode). |
| 3 | PE | Compare preload enable: selects the active compare value. |
| 6:4 | OCM | Output mode (compare mode). |
| 7 | | Reserved: not stored, reads 0. |
| 8 | RISE | Rising edges of the filtered input are selected for capture. |
| 9 | FALL | Falling edges of the filtered input are selected for capture. |
| 11:10 | ICPSC | Capture prescaler: a pin capture on every 2^ICPSC-th selected edge (1, 2, 4 or 8). |
| 15:12 | FLT | Input filter length. |

All fields can be written at any time. As for every register, the rules evaluated on the write edge itself still use the old field values; the new values are used from the following cycle on (`pwm_o`, being combinational, shows the effect of new CCE, CAP and POL values right after the write edge).

## Compare mode (CAP = 0)

In compare mode CCRn is an ordinary read/write register.

- The **active compare value** of channel n is CCRn when PE = 0, and the channel's CCR shadow when PE = 1.
- **Equality.** In every cycle, E is 1 when CNT equals the active compare value, else 0. A register P (reset value **1**) takes the value of E on every edge. E and P are maintained in both modes.
- A **match event** is an edge on which E = 1 and P = 0. Apart from the reset value of P, this is the edge that ends the first cycle in which CNT equals the active compare value, whatever made them equal (counting, a write to CNT or CCRn, a shadow load, a change of PE).

**Output reference** REF (one register per channel, reset 0; readable in CHSTAT). On each edge while CAP = 0:

| OCM | REF becomes |
|---|---|
| 000 | unchanged (frozen) |
| 001 | 1 on a match event, otherwise unchanged |
| 010 | 0 on a match event, otherwise unchanged |
| 011 | inverted on a match event, otherwise unchanged |
| 100 | 0 |
| 101 | 1 |
| 110 | 1 if CNT is less than the active compare value (unsigned), else 0 (PWM mode 1) |
| 111 | 0 if CNT is less than the active compare value (unsigned), else 1 (PWM mode 2) |

While CAP = 1, REF holds its value.

**Output pin.** `pwm_o[n]` = REF XOR POL when CCE = 1 and CAP = 0; otherwise `pwm_o[n]` = 0.

**Compare flag.** On a match event in compare mode, CCIFn is set if the direction qualifier allows it:

| CMS | CCIFn is set by a match event |
|---|---|
| 00 | always |
| 01 | only if DIR = 1 on that edge |
| 10 | only if DIR = 0 on that edge |
| 11 | always |

The qualifier affects only the flag. REF follows the table above on every match event, and neither the flag nor REF depends on CCE or EN.

## Capture mode (CAP = 1)

In capture mode writes to CCRn are ignored, match events have no effect, and CCRn is loaded by capture events.

**Input path.** It runs on every edge, in both modes and whatever CCE is.

- *Synchronizer:* two registers (reset 0): S1 takes `cap_i[n]`, S2 takes S1.
- *Filter:* the filtered level F (reset 0; readable in CHSTAT) and a 4-bit run counter R (reset 0). On each edge: if S2 equals F, R becomes 0. Otherwise, if R equals FLT, F takes S2 and R becomes 0. Otherwise R increments by 1 (15 wraps to 0).
- *Edge detector:* a register FP (reset 0) takes F on every edge. A cycle with F = 1 and FP = 0 has a **rising edge**; a cycle with F = 0 and FP = 1 has a **falling edge**. A **selected edge** is a rising edge while RISE = 1, or a falling edge while FALL = 1.

**Capture prescaler.** A 3-bit counter K (reset 0). On each edge:

1. if CAP = 0 or CCE = 0, K becomes 0;
2. otherwise, if the cycle has a selected edge: if K equals 2^ICPSC − 1 (0, 1, 3 or 7), K becomes 0 and the edge is a **pin capture event**; else K increments by 1 (7 wraps to 0);
3. otherwise K holds.

So a pin capture event needs CAP = 1, CCE = 1, a selected edge and K equal to its limit, all in the same cycle.

**Capture event.** A capture event occurs on an edge on which CAP = 1 and either a pin capture event occurs or EGR is written with CCGn = 1. A software capture event does not depend on CCE, on the edge selection or on K, and does not change K. On a capture event:

- CCRn takes the value CNT has before the edge;
- CCIFn is set, and CCOFn may be set (see "Flags and interrupt").

Example of the conventions: let FLT = 0 and let `cap_i[n]` have been 0 long enough that S1 = S2 = F = FP = 0 and R = 0. The input goes to 1 so that edge t is the first edge that samples it as 1. Then S1 = 1 after t, S2 = 1 after t+1, F = 1 after t+2, and the cycle after t+2 has a rising edge. If in that cycle CAP = 1, CCE = 1, RISE = 1 and K is at its limit, edge t+3 is a pin capture event: CCRn takes the value CNT had in the cycle before t+3, and CCIFn reads 1 after t+3.

## Flags and interrupt

SR holds nine sticky flags, all reset 0. For each flag, on each edge: if its set condition holds it becomes 1; otherwise, if its clear condition holds it becomes 0; otherwise it holds. **Setting wins over clearing.**

| SR bit | Flag | Set condition | Clear condition |
|---|---|---|---|
| 0 | UIF | An update event from an overflow or underflow; an update event from a re-initialization while URS = 0. | SR written with bit 0 = 1. |
| 1 + n | CCIFn | Capture mode: a capture event. Compare mode: a match event that passes the direction qualifier, or EGR written with CCGn = 1. | SR written with bit 1 + n = 1; or a read transfer at CCRn while CAP = 1. |
| 8 + n | CCOFn | A capture event on an edge on which CCIFn is 1 and no clear condition of CCIFn holds. | SR written with bit 8 + n = 1. |

Writing 0 to an SR bit does nothing. Bits 7:5 and 31:12 of SR read 0 and ignore writes.

IER has one enable bit per flag, at the flag's bit position (bits 0, 4:1 and 11:8); its other bits are not stored and read 0. MIS reads SR AND IER.

`IRQ` is a register (reset 0). On every edge it takes the OR of all bits of (SR AND IER), using the values before the edge.

## Channel status (CHSTAT)

Read-only. Bit n (n = 0 to 3) is the filtered level F of channel n; bit 4 + n is the output reference REF of channel n (before polarity and enable). Writes do nothing.

## Reset

While PRESETn = 0, and until the first edge after it rises, every register holds its reset value: all registers in the register map as listed there, the shadow registers as listed in "Update event and shadow registers", the prescaler counter 0, and per channel S1 = S2 = F = FP = 0, R = 0, K = 0, P = 1, REF = 0. `IRQ` = 0 and `pwm_o` = 0.
