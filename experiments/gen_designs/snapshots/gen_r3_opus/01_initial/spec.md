# gen_timer: 32-bit general-purpose timer with four capture/compare channels, APB interface

A general-purpose timer of the kind found in microcontrollers. A 32-bit counter, clocked through a 16-bit prescaler, counts up, down, or up and down (center-aligned) between 0 and an auto-reload value. Each of the four channels works either as an output compare / PWM generator driving `pwm_o[n]`, or as an input capture unit that copies the counter into a register on selected edges of a synchronized, digitally filtered `cap_i` pin, with an optional capture prescaler. The prescaler value is always buffered, and the auto-reload and compare values can be: a buffered value that software writes is copied into the active register at the next update event, which the counter generates when it overflows or underflows and software can also force. In one-pulse mode the counter stops itself at its next overflow or underflow. Status flags (write 1 to clear) with overcapture detection and per-source interrupt enables drive one interrupt output. Software controls the block through an APB3 slave port.

The file `gen_r3_opus.v` contains these modules: `gen_timer` (top: APB decoding, register read-back, update flag, interrupt enable register, interrupt output), `gtm_timebase` (CTRL register, prescaler, counter, direction, update event, filter sample divider), `gtm_infilt` (one per `cap_i` pin: synchronizer, digital filter, edge detector) and `gtm_channel` (one per channel: mode register, compare/capture register and its active copy, output reference, capture prescaler, channel flags). Tests use only the top-level ports.

## Conventions

- An **edge** is a rising edge of PCLK. A **cycle** is the time between two consecutive edges. The cycle *ends at* the later edge; the cycle after an edge *begins at* that edge.
- Every register changes only on edges (or asynchronously at reset). Unless a rule says otherwise, the value a register takes on an edge is computed from the values that registers and inputs have in the cycle that ends at that edge, called the values **before the edge**. A value written on an edge (by APB or by hardware) is first seen by any rule in the cycle after that edge.
- "A write to X" is an APB write transfer to register X. It takes effect on the edge that ends its access cycle (see "APB writes and reads"); "the cycle of the write" is that access cycle. A **UG write** is a write to EGR with PWDATA[0] = 1.
- Channels are numbered n = 0 to 3 and pins p = 0 to 3. All comparisons of counter and register values are unsigned.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. All logic changes on its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: while PRESETn = 0, every register holds its reset value. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | APB address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | APB write data. |
| PRDATA | out | 32 | APB read data, combinational (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Capture input pins; bit p is pin p. Asynchronous to PCLK. |
| pwm_o | out | 4 | Channel outputs; bit n belongs to channel n (see "Output compare and PWM"). |
| IRQ | out | 1 | Interrupt request, active high, a register (see "Interrupt"). |

## APB writes and reads

- An **access cycle** is a cycle with PSEL = 1 and PENABLE = 1. PREADY is always 1, so every transfer completes in its access cycle; there are no wait states and no error response.
- **Writes:** in an access cycle with PWRITE = 1, the register selected by PADDR[11:2] takes the low bits of PWDATA (as wide as the register) on the edge that ends the cycle. Reserved bits ignore the written data. Writes to unmapped offsets do nothing. Register-specific write behavior (write-1-to-clear SR, write-only EGR, the DIR bit of CTRL, CCRn in capture mode) is given in the register's section.
- **Reads:** PRDATA is combinational. In every cycle, not only in read transfers, it shows the current value of the register selected by PADDR[11:2], zero-extended to 32 bits, with reserved bits as 0. EGR and unmapped offsets read as 0.
- **Read side effect:** a read transfer (access cycle with PWRITE = 0) of CCRn while CCS = 1 in CCMRn clears CC*n*IF (see "Status flags"). No other read has a side effect, and a cycle with PSEL = 1, PENABLE = 0 never has one.
- **Address decode:** PADDR[31:12] and PADDR[1:0] are ignored. So the register block repeats every 0x1000 bytes, and an address that is not a multiple of 4 selects the word that contains it. Offsets 0x040 to 0xFFC are unmapped.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 10 | RW | 0x000 | Control: counter enable, update control, one-pulse, direction, counting mode, preload enable, filter sample rate. |
| 0x04 | IER | 5 | RW | 0x00 | Interrupt enables. |
| 0x08 | SR | 13 | R, W1C | 0x0000 | Status flags. Writing 1 to a flag clears it; writing 0 has no effect. |
| 0x0C | EGR | 5 | W | (none) | Event generation. Write-only, no storage: each 1 bit written starts an event on the write's edge. Reads return 0. |
| 0x10, 0x14, 0x18, 0x1C | CCMR0 to CCMR3 | 14 | RW | 0x0000 | Mode of channel 0 to 3 (CCMRn at 0x10 + 4n). |
| 0x20 | CCER | 16 | RW | 0x0000 | Channel enable and polarity / edge select, 4 bits per channel. |
| 0x24 | CNT | 32 | RW | 0x00000000 | The counter. Reads return the current count; a write loads it. |
| 0x28 | PSC | 16 | RW | 0x0000 | Prescaler preload value. |
| 0x2C | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload preload value. |
| 0x30, 0x34, 0x38, 0x3C | CCR0 to CCR3 | 32 | RW / R | 0x00000000 | Channel n compare value (output mode, RW) or last captured counter value (capture mode, read-only). CCRn is at 0x30 + 4n. |

All registers reset to 0 except ARR (0xFFFFFFFF). Bits not listed below are reserved.

**CTRL (0x00)**

| Bits | Name | Meaning |
|---|---|---|
| 0 | CEN | Counter enable. Also cleared by hardware in one-pulse mode. |
| 1 | UDIS | Update disable: 1 = no update events. |
| 2 | URS | Update request source: 1 = an update event caused by UG does not set UIF. |
| 3 | OPM | One-pulse mode. |
| 4 | DIR | Count direction: 0 = up, 1 = down. Written only under the conditions in "Direction". |
| 6:5 | CMS | Counting mode: 00 = edge-aligned; 01, 10, 11 = center-aligned modes 1, 2, 3. |
| 7 | ARPE | Auto-reload preload enable. |
| 9:8 | CKD | Capture filter sample rate: filters sample every 1, 2, 4 or 8 cycles for CKD = 0, 1, 2, 3. |

**IER (0x04):** bit 0 UIE (update interrupt enable); bit n + 1 CC*n*IE (channel n interrupt enable): bit 1 = CC0IE, bit 2 = CC1IE, bit 3 = CC2IE, bit 4 = CC3IE.

**SR (0x08):** bit 0 UIF (update flag); bit n + 1 CC*n*IF (channel n flag: bits 1 to 4); bits 8:5 reserved; bit n + 9 CC*n*OF (channel n overcapture flag: bits 9 to 12).

**EGR (0x0C):** bit 0 UG (generate an update); bit n + 1 CC*n*G (generate a channel n event: bits 1 to 4).

**CCMRn (0x10 + 4n)**

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCS | Channel mode: 0 = output compare, 1 = input capture. |
| 1 | ICSEL | Capture source pin: 0 = pin n, 1 = pin n XOR 1. |
| 2 | (reserved) | |
| 3 | OCPE | Compare value preload enable. |
| 6:4 | OCM | Output compare mode (see "Output compare and PWM"). |
| 7 | (reserved) | |
| 11:8 | ICF | Filter length of **pin n** (see "Capture input pins"). |
| 13:12 | ICPSC | Capture prescaler setting: event counter threshold 0, 1, 3 or 7 for ICPSC = 0, 1, 2, 3 (see "Input capture"). |

All CCMRn fields are stored and read back in both channel modes.

**CCER (0x20):** for each channel n, bit 4n is CC*n*E (enable), bit 4n + 1 is CC*n*P (output polarity in output mode, edge select in capture mode), bit 4n + 2 is CC*n*NP (edge select in capture mode; no effect in output mode), and bit 4n + 3 is reserved (reads 0).

## Prescaler and counter ticks

The prescaler has a 16-bit **prescaler counter** (reset 0) and a 16-bit **active prescaler value** (reset 0); neither is readable. The PSC register is only the preload of the active prescaler value, which changes only at update events (see "Update event").

- A **tick** happens in each cycle in which CEN = 1 and the prescaler counter equals the active prescaler value.
- On each edge, the prescaler counter becomes 0 if the cycle contains a UG write. Otherwise, while CEN = 1, it becomes 0 if the cycle has a tick and increments by 1 if it does not. While CEN = 0 it holds its value.

## Counter

CNT is the 32-bit counter (reset 0). **AR**, the auto-reload value in use, is the ARR register while ARPE = 0, and the active auto-reload value while ARPE = 1 (see "Preload registers").

A **step** happens on an edge when all of these hold in the cycle that ends at it: the cycle has a tick; AR ≠ 0; the cycle contains no write to CNT; the cycle contains no UG write. CNT changes by counting only at steps. The mode is CMS before the edge; the conditions use CNT, DIR and AR before the edge.

**Edge-aligned mode (CMS = 00):**

| DIR | Condition | CNT after the step | Event |
|---|---|---|---|
| 0 (up) | CNT ≥ AR | 0 | overflow |
| 0 (up) | CNT < AR | CNT + 1 | none |
| 1 (down) | CNT = 0 | the reload value (below) | underflow |
| 1 (down) | CNT ≠ 0 | CNT − 1 | none |

The **reload value** of an edge-aligned underflow is the ARR register if ARPE = 0, or if ARPE = 1 and the underflow is an update event (UDIS = 0). If ARPE = 1 and UDIS = 1 it is the active auto-reload value. (Both values are taken before the edge.) In edge-aligned mode, steps never change DIR.

**Center-aligned modes (CMS = 01, 10 or 11):**

| DIR | Condition | CNT after the step | DIR after the step | Event |
|---|---|---|---|---|
| 0 (up) | CNT ≥ AR | CNT − 1 | 1 | overflow |
| 0 (up) | CNT = AR − 1 | CNT + 1 | 1 | overflow |
| 0 (up) | CNT < AR − 1 | CNT + 1 | 0 | none |
| 1 (down) | CNT = 0 | 1 | 0 | underflow |
| 1 (down) | CNT = 1 | 0 | 0 | underflow |
| 1 (down) | CNT > 1 | CNT − 1 | 1 | none |

The three center-aligned modes count identically; they differ only in which compare matches set the channel flags (see "Output compare and PWM").

**AR = 0:** while AR = 0 there are no steps. Ticks still happen and still restart the prescaler counter, but CNT does not count, and there is no overflow, underflow or compare match.

**Writing CNT:** a write to CNT loads PWDATA into CNT on its edge. A tick in the cycle of the write causes no step (no count, overflow, underflow, direction change or one-pulse stop), but the prescaler counter still becomes 0 as for any tick.

## Direction

DIR is CTRL bit 4 (reset 0); reading CTRL returns its current value.

- A write to CTRL with PWDATA[6:5] = 00 sets DIR to PWDATA[4].
- A write to CTRL with PWDATA[6:5] ≠ 00 does not write DIR; PWDATA[4] is ignored.
- In center-aligned mode (CMS ≠ 00 before the edge), overflow steps set DIR to 1 and underflow steps set it to 0 (see the table in "Counter"), and a UG write sets it to 0.
- In edge-aligned mode, only CTRL writes change DIR.
- If a CTRL write sets DIR on the same edge as a hardware change of DIR, the write wins.

## Update event

An **update event** happens on an edge when UDIS = 0 and either that edge is a step with an overflow or underflow, or the cycle contains a UG write. While UDIS = 1 there are no update events.

On an update event, using values before the edge:
- the active prescaler value takes the PSC register's value;
- the active auto-reload value takes the ARR register's value;
- each channel's active compare value takes its CCRn register's value;
- UIF becomes 1, except when the update event is caused by a UG write while URS = 1.

A **UG write** also does the following on its edge, whatever UDIS and CEN are:
- the prescaler counter becomes 0;
- CNT becomes 0 in edge-aligned mode with DIR = 0 and in center-aligned mode, and becomes the ARR register's value in edge-aligned mode with DIR = 1;
- in center-aligned mode, DIR becomes 0;
- a tick in that cycle causes no step.

## Preload registers

- **PSC** is always preloaded. A write to PSC changes only the PSC register; the prescaler uses the active prescaler value, which takes PSC only at update events.
- **ARR:** the active auto-reload value (32 bits, reset 0xFFFFFFFF, not readable) takes the ARR register's value (before the edge) on every edge where ARPE = 0, and on every update event. AR, the value the counter uses, is ARR while ARPE = 0 and the active auto-reload value while ARPE = 1. Reading ARR returns the ARR register.
- **CCRn:** each channel has an active compare value (32 bits, reset 0, not readable). It takes CCRn's value (before the edge) on every edge where OCPE = 0 in CCMRn, and on every update event. This happens in both channel modes. The channel's compare value in use, **CV*n***, is CCRn while OCPE = 0 and the active compare value while OCPE = 1. Reading CCRn returns the CCRn register.

## One-pulse mode

While OPM = 1, an edge that is a step with an overflow or underflow also clears CEN, whatever UDIS is. If CTRL is written on that same edge, the write wins: CEN takes PWDATA[0].

## Output compare and PWM

Channel n is in output mode while CCS = 0 in CCMRn. In output mode a write to CCRn loads PWDATA into CCRn on its edge.

**Compare match.** Channel n has a compare match in a cycle when all of these hold in that cycle:
1. the edge that began the cycle was a step;
2. CCS = 0;
3. CNT = CV*n*.

A compare match takes effect on the edge that ends its cycle. On that edge CC*n*IF becomes 1 if CMS = 00, if CMS = 11, if CMS = 01 and DIR = 1, or if CMS = 10 and DIR = 0 (CMS and DIR as in the match cycle). The output reference actions below happen for every compare match, whatever CMS is.

**Output reference.** Each channel has an output reference OCREF*n* (reset 0). On every edge, if CCS = 1, OCREF*n* becomes 0. Otherwise it is updated according to OCM (all values before the edge):

| OCM | Mode | OCREF*n* on each edge |
|---|---|---|
| 000 | Frozen | Holds. |
| 001 | Active on match | Becomes 1 if the cycle has a compare match; otherwise holds. |
| 010 | Inactive on match | Becomes 0 if the cycle has a compare match; otherwise holds. |
| 011 | Toggle on match | Inverts if the cycle has a compare match; otherwise holds. |
| 100 | Force inactive | Becomes 0. |
| 101 | Force active | Becomes 1. |
| 110 | PWM mode 1 | Becomes L. |
| 111 | PWM mode 2 | Becomes NOT L. |

The **PWM level** L is computed in the cycle before the edge: while DIR = 0, L = 1 if CNT < CV*n*, else 0; while DIR = 1, L = 1 if CNT ≤ CV*n*, else 0. This rule uses DIR in every counting mode and is applied on every edge, whether or not the counter is enabled.

**Output pin.** `pwm_o[n]` = OCREF*n* XOR CC*n*P while CCS = 0 and CC*n*E = 1, and 0 otherwise. It is combinational from these register bits, so it changes right after the edge on which any of them changes.

**Software event.** A write to EGR with CC*n*G = 1 while CCS = 0 sets CC*n*IF on its edge. It does not change OCREF*n*.

## Capture input pins

Each pin `cap_i[p]` has its own input path. Its filter length is the ICF field of **CCMRp** (the mode register with the same number as the pin), whatever mode channel p is in. The sample rate is set by CKD in CTRL and is common to all pins.

1. **Synchronizer.** Two flip-flops (reset 0) in series: the first takes `cap_i[p]` on every edge, the second takes the first on every edge. The second flip-flop's value is the synchronized input S*p*.
2. **Sample edges.** A 3-bit sample counter D (reset 0, not readable) increments on every edge, 7 wrapping to 0, whatever else happens. An edge is a **sample edge** when the low CKD bits of D, before the edge, are all 1: with CKD = 0 every edge; with CKD = 1 the edges where D[0] = 1; with CKD = 2 the edges where D[1:0] = 11; with CKD = 3 the edges where D = 7.
3. **Filter.** Each pin has a filtered level F*p* (reset 0) and a 4-bit count C*p* (reset 0). On each sample edge: if S*p* = F*p*, C*p* becomes 0; otherwise, if C*p* ≥ ICF, F*p* becomes S*p* and C*p* becomes 0; otherwise C*p* increments by 1. On edges that are not sample edges, F*p* and C*p* hold.
4. **Edge detector.** A register (reset 0) takes F*p* on every edge. Pin p has a **rising edge** in each cycle in which F*p* = 1 and that register is 0, and a **falling edge** in each cycle in which F*p* = 0 and that register is 1.

## Input capture

Channel n is in capture mode while CCS = 1 in CCMRn.

**Source and edge select.** The source pin of channel n is pin n while ICSEL = 0, and pin n XOR 1 while ICSEL = 1 (channel 0 uses pin 1, channel 1 pin 0, channel 2 pin 3, channel 3 pin 2). The edge kind is set by CCER: CC*n*NP = 1 selects both rising and falling edges; CC*n*NP = 0 with CC*n*P = 0 selects rising edges; CC*n*NP = 0 with CC*n*P = 1 selects falling edges.

**Input event.** Channel n has an input event in each cycle in which CCS = 1, CC*n*E = 1 and its source pin has an edge of the selected kind.

**Capture prescaler.** Each channel has a 3-bit event counter E*n* (reset 0, not readable). Its threshold T*n* is 0, 1, 3 or 7 for ICPSC = 0, 1, 2 or 3 (ICPSC as it is in the cycle). On each edge:
- if CCS = 0 or CC*n*E = 0, E*n* becomes 0;
- otherwise, if the cycle has an input event: if E*n* = T*n*, a capture happens on this edge and E*n* becomes 0; else E*n* increments by 1 (7 wraps to 0) and there is no capture;
- otherwise E*n* holds.

Changing ICPSC does not reset E*n*.

**Software capture.** A write to EGR with CC*n*G = 1 while CCS = 1 causes a capture on its edge, whatever CC*n*E and E*n* are; it does not change E*n*. A software capture and an input-event capture on the same edge count as one capture.

**Capture.** On an edge with a capture on channel n:
- CCRn takes the value CNT has before the edge;
- CC*n*IF becomes 1;
- CC*n*OF becomes 1 if CC*n*IF is 1 before the edge (even if the same edge clears CC*n*IF).

**CCRn in capture mode** is read-only: writes to it are ignored. A read transfer of CCRn while CCS = 1 clears CC*n*IF (see "Status flags").

## Status flags

SR holds UIF, CC0IF to CC3IF and CC0OF to CC3OF (all reset 0). Each flag stays 1 until it is cleared.

| Flag | Sets on an edge with | Cleared by |
|---|---|---|
| UIF | an update event, except one caused by a UG write while URS = 1 | SR write with PWDATA[0] = 1 |
| CC*n*IF | a capture on channel n; a compare match on channel n allowed by CMS (see "Output compare and PWM"); an EGR write with CC*n*G = 1 while CCS = 0 | SR write with PWDATA[n + 1] = 1; a read transfer of CCRn while CCS = 1 |
| CC*n*OF | a capture on channel n while CC*n*IF is 1 before the edge | SR write with PWDATA[n + 9] = 1 |

A clear takes effect on the edge of the SR write or of the CCRn read. If a flag's set condition and a clear of that flag happen on the same edge, the flag is 1 after the edge. Writing 0 to a flag, or anything to a reserved bit, has no effect. Overcapture flags are set only by captures, never by compare matches.

## Interrupt

IRQ is a register (reset 0). On every edge it takes (UIF AND UIE) OR (CC0IF AND CC0IE) OR (CC1IF AND CC1IE) OR (CC2IF AND CC2IE) OR (CC3IF AND CC3IE), using the flags and IER as they are before the edge. The overcapture flags do not affect IRQ.

## Reset

While PRESETn = 0: every register field has the reset value in the register map; the prescaler counter, the active prescaler value, the active compare values, OCREF0 to OCREF3, the synchronizer flip-flops, the filtered levels, the filter counts, the edge-detector registers, the sample counter D and the event counters are 0; the active auto-reload value is 0xFFFFFFFF; IRQ is 0. A reset is not a step, so the first cycle after reset has no compare match. Outputs during and right after reset: PREADY = 1, IRQ = 0, `pwm_o` = 0, and PRDATA shows the register selected by PADDR (its reset value).
