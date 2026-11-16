# gen_timer: 32-bit general-purpose timer with slave mode controller, four capture/compare channels, complementary outputs with dead time and break input, APB interface

A general-purpose timer of the kind found in microcontrollers. A 32-bit counter, clocked through a 16-bit prescaler, counts up, down, or up and down (center-aligned) between 0 and an auto-reload value. A slave mode controller can take the prescaler's input from a trigger pin (gated or external clock mode) or from a quadrature encoder on pins 0 and 1, and can restart the counter or start it on a trigger edge. A repetition counter makes the counted overflows and underflows cause an update event only once every (RCR + 1) of them, with RCR itself preloaded. The prescaler value is always buffered, and the auto-reload and compare values can be: a buffered value that software writes is copied into the active register at the next update event; software can also force an update. In one-pulse mode the counter stops itself at the overflow or underflow that completes the repetition count. Each of the four channels works either as an output compare / PWM generator (with an optional clear of its output reference from the trigger input), or as an input capture unit that copies the counter into a register on selected edges of a synchronized, digitally filtered `cap_i` pin, with an optional capture prescaler and an optional counter restart on each capture. The output enables and output modes can be preloaded and applied together at a commutation (COM) event. The channels drive `pwm_o` through an output stage that can pair two channels into a complementary output with dead time. A break (from a selectable, filtered input pin, or from software) clears the main output enable, which switches every pin to its off-state level; software, or with automatic output enable the next update event, sets it again, and an optional break latch blocks this until the break flag is cleared. Status flags (write 1 to clear, or optionally cleared by reading SR) with overcapture, encoder transition-error, commutation and break flags, and per-source interrupt enables, drive one interrupt output; a saturating counter per channel counts overcaptures. An extended control register adds a retriggerable trigger mode, a choice of which wraps the repetition counter counts, saturating (clamped) edge-aligned counting, an immediate prescaler load while the counter is stopped, and a lock of the counting mode and direction while the counter runs; the repetition counter itself is readable and writable. Software controls the block through an APB3 slave port.

The file `gen_r3_opus.v` contains these modules: `gen_timer` (top: APB decoding, register read-back, CCER, IER, the UIF, TIF and TERR flags, flag clears, interrupt output), `gtm_timebase` (CTRL, CNT, PSC, ARR, RCR, XCR and REP registers, prescaler, counter, direction, repetition counter, update event, sample counter), `gtm_slave` (SMCR register, trigger input, slave modes, encoder interface, output reference clear latch), `gtm_brk` (BDTR and CTRL2 registers, break, main output enable, COM event, the COMIF and BIF flags), `gtm_infilt` (one per `cap_i` pin: synchronizer, digital filter, edge detector), `gtm_channel` (one per channel: mode register, compare/capture register and its active copy, active output mode, output reference, capture prescaler, channel flags, overcapture count) and `gtm_outstage` (one per channel pair: active output enables, dead-time unit, pin values). Tests use only the top-level ports.

## Conventions

- An **edge** is a rising edge of PCLK. A **cycle** is the time between two consecutive edges. The cycle *ends at* the later edge; the cycle after an edge *begins at* that edge.
- Every register changes only on edges (or asynchronously at reset). Unless a rule says otherwise, the value a register takes on an edge is computed from the values that registers and inputs have in the cycle that ends at that edge, called the values **before the edge**. A value written on an edge (by APB or by hardware) is first seen by any rule in the cycle after that edge.
- A quantity said to hold "in a cycle" (for example TRL, a pin edge, a tick, a break) is computed from the register and input values of that cycle; an effect it has "on its edge" happens on the edge that ends that cycle.
- "A write to X" is an APB write transfer to register X. It takes effect on the edge that ends its access cycle (see "APB writes and reads"); "the cycle of the write" is that access cycle. A **UG write** is a write to EGR with PWDATA[0] = 1; a **TG write** is a write to EGR with PWDATA[5] = 1; a **COMG write** is a write to EGR with PWDATA[6] = 1; a **BG write** is a write to EGR with PWDATA[7] = 1. One EGR write can be several of these.
- Channels are numbered n = 0 to 3, pins p = 0 to 3, and pairs k = 0 and 1. All comparisons of counter and register values are unsigned.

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
| cap_i | in | 4 | Capture / trigger / encoder / break input pins; bit p is pin p. Asynchronous to PCLK. |
| pwm_o | out | 4 | Output pins; bit n is pin n (see "Output stage"). |
| IRQ | out | 1 | Interrupt request, active high, a register (see "Interrupt"). |

## APB writes and reads

- An **access cycle** is a cycle with PSEL = 1 and PENABLE = 1. PREADY is always 1, so every transfer completes in its access cycle; there are no wait states and no error response.
- **Writes:** in an access cycle with PWRITE = 1, the register selected by PADDR[11:2] takes the low bits of PWDATA (as wide as the register) on the edge that ends the cycle. Reserved bits ignore the written data. Writes to unmapped offsets do nothing. Register-specific write behavior (write-1-to-clear SR, write-only EGR, the CEN, DIR and CMS fields of CTRL, the MOE bit of BDTR, CCRn in capture mode, read-only OCNT) is given in the register's section.
- **Reads:** PRDATA is combinational. In every cycle, not only in read transfers, it shows the current value of the register selected by PADDR[11:2], zero-extended to 32 bits, with reserved bits as 0. EGR and unmapped offsets read as 0.
- **Read side effects:** a read transfer (access cycle with PWRITE = 0) of CCRn while CCS = 1 in CCMRn clears CC*n*IF; a read transfer of SR while RCLR = 1 in XCR clears every SR flag (see "Status flags"). Both conditions use the register values in the access cycle, and the clear takes effect on the edge that ends it; PRDATA in that access cycle shows the values before the clear. No other read has a side effect, and a cycle with PSEL = 1, PENABLE = 0 never has one.
- **Address decode:** PADDR[31:12] and PADDR[1:0] are ignored. So the register block repeats every 0x1000 bytes, and an address that is not a multiple of 4 selects the word that contains it. Offsets 0x05C to 0xFFC are unmapped.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 10 | RW | 0x000 | Control: counter enable, update control, one-pulse, direction, counting mode, preload enable, sample rate. |
| 0x04 | IER | 9 | RW | 0x000 | Interrupt enables. |
| 0x08 | SR | 13 | R, W1C | 0x0000 | Status flags. Writing 1 to a flag clears it; writing 0 has no effect. |
| 0x0C | EGR | 8 | W | (none) | Event generation. Write-only, no storage: each 1 bit written starts an event on the write's edge. Reads return 0. |
| 0x10, 0x14, 0x18, 0x1C | CCMR0 to CCMR3 | 14 | RW | 0x0000 | Mode of channel 0 to 3 (CCMRn at 0x10 + 4n). |
| 0x20 | CCER | 16 | RW | 0x0000 | Per channel: enable, polarity / edge select, 4 bits per channel. |
| 0x24 | CNT | 32 | RW | 0x00000000 | The counter. Reads return the current count; a write loads it. |
| 0x28 | PSC | 16 | RW | 0x0000 | Prescaler preload value. |
| 0x2C | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload preload value. |
| 0x30, 0x34, 0x38, 0x3C | CCR0 to CCR3 | 32 | RW / R | 0x00000000 | Channel n compare value (output mode, RW) or last captured counter value (capture mode, read-only). CCRn is at 0x30 + 4n. |
| 0x40 | RCR | 8 | RW | 0x00 | Repetition counter preload value (see "Repetition counter"). |
| 0x44 | SMCR | 6 | RW | 0x00 | Slave mode control: slave mode, trigger source, trigger polarity. |
| 0x48 | BDTR | 20 | RW | 0x00000 | Break and dead time: dead-time length, break enable / polarity / source, automatic and main output enable, break latch, off-state levels. |
| 0x4C | CTRL2 | 4 | RW | 0x0 | Output control: preload of output control, COM source, complementary pair modes. |
| 0x50 | XCR | 7 | RW | 0x00 | Extended control: retrigger, wrap counting, saturating counting, immediate prescaler load, clear-on-read, configuration lock. |
| 0x54 | OCNT | 16 | R | 0x0000 | Overcapture counts, 4 bits per channel. Writes are ignored. |
| 0x58 | REP | 8 | RW | 0x00 | The repetition counter. Reads return its current value; a write loads it (see "Repetition counter"). |

All registers reset to 0 except ARR (0xFFFFFFFF). Bits not listed below are reserved.

**CTRL (0x00)**

| Bits | Name | Meaning |
|---|---|---|
| 0 | CEN | Counter enable. Also set by hardware in trigger mode and cleared by hardware in one-pulse mode (see "One-pulse mode"). |
| 1 | UDIS | Update disable: 1 = no update events. |
| 2 | URS | Update request source: 1 = an update event caused by a reinitialization does not set UIF. |
| 3 | OPM | One-pulse mode. |
| 4 | DIR | Count direction: 0 = up, 1 = down. Written only under the conditions in "Direction". |
| 6:5 | CMS | Counting mode: 00 = edge-aligned; 01, 10, 11 = center-aligned modes 1, 2, 3. A CTRL write does not change CMS while CFGLK = 1 and CEN = 1 (see "Direction"). |
| 7 | ARPE | Auto-reload preload enable. |
| 9:8 | CKD | Sample rate: sample edges (used by the capture filters and the dead-time units) every 1, 2, 4 or 8 cycles for CKD = 0, 1, 2, 3 (see "Capture input pins"). |

**IER (0x04):** bit 0 UIE (update interrupt enable); bit n + 1 CC*n*IE (channel n interrupt enable): bit 1 = CC0IE, bit 2 = CC1IE, bit 3 = CC2IE, bit 4 = CC3IE; bit 5 TIE (trigger interrupt enable); bit 6 TERRIE (transition error interrupt enable); bit 7 COMIE (COM interrupt enable); bit 8 BIE (break interrupt enable).

**SR (0x08):** bit 0 UIF (update flag); bit n + 1 CC*n*IF (channel n flag: bits 1 to 4); bit 5 TIF (trigger flag); bit 6 TERR (encoder transition error flag); bit 7 COMIF (COM flag); bit 8 BIF (break flag); bit n + 9 CC*n*OF (channel n overcapture flag: bits 9 to 12).

**EGR (0x0C):** bit 0 UG (generate an update); bit n + 1 CC*n*G (generate a channel n event: bits 1 to 4); bit 5 TG (generate a trigger); bit 6 COMG (generate a COM event); bit 7 BG (generate a break).

**CCMRn (0x10 + 4n)**

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCS | Channel mode: 0 = output compare, 1 = input capture. |
| 1 | ICSEL | Capture source pin: 0 = pin n, 1 = pin n XOR 1. |
| 2 | CRST | Counter reset on capture (see "Input capture"). |
| 3 | OCPE | Compare value preload enable. |
| 6:4 | OCM | Output compare mode, as written (the mode used is the output mode in use, see "Output control preload and COM event"). |
| 7 | OCCE | Output reference clear enable (see "Output compare and PWM"). |
| 11:8 | ICF | Filter length of **pin n** (see "Capture input pins"). |
| 13:12 | ICPSC | Capture prescaler setting: event counter threshold 0, 1, 3 or 7 for ICPSC = 0, 1, 2, 3 (see "Input capture"). |

All CCMRn fields are stored and read back in both channel modes.

**CCER (0x20):** for each channel n, bit 4n is CC*n*E, bit 4n + 1 is CC*n*P, bit 4n + 2 is CC*n*NP, and bit 4n + 3 is reserved (reads 0).
- CC*n*E: as an output enable it reaches the output stage through the output control preload (see "Output control preload and COM event" and "Output stage"); in capture mode it enables input events directly (see "Input capture").
- CC*n*P: the polarity of pin n in the output stage, and the edge select of channel n in capture mode. CC0P and CC1P are also the encoder input polarities (see "Encoder modes").
- CC*n*NP: edge select in capture mode; no other effect.

**RCR (0x40):** bits 7:0 RCR.

**SMCR (0x44)**

| Bits | Name | Meaning |
|---|---|---|
| 2:0 | SMS | Slave mode: 000 = disabled; 001, 010, 011 = encoder modes 1, 2, 3; 100 = reset; 101 = gated; 110 = trigger; 111 = external clock (see "Trigger input and slave modes"). |
| 4:3 | TS | Trigger source: pin TS (0 to 3). |
| 5 | TP | Trigger polarity: 0 = the trigger level is the pin's filtered level, 1 = its inverse. |

**BDTR (0x48)**

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | DTG | Dead-time length, in sample edges (see "Output stage"). |
| 8 | BKE | Break enable. |
| 9 | BKP | Break polarity: 0 = the break level is the pin's filtered level, 1 = its inverse. |
| 11:10 | BKSEL | Break source: pin BKSEL (0 to 3). |
| 12 | AOE | Automatic output enable: an update event sets MOE (see "Break and main output enable"). |
| 13 | MOE | Main output enable. Cleared by hardware on a break, set by hardware through AOE; a write takes effect only as given in "Break and main output enable". |
| 14 | OSSI | Off-state selection: while MOE = 0, enabled pins show their OIS level (1) or 0 (0). |
| 15 | BKM | Break latch: 1 = MOE cannot become 1 while BIF = 1 (see "Break and main output enable"). |
| 19:16 | OIS0 to OIS3 | Bit 16 + n is OIS*n*, the level of pin n while MOE = 0 and OSSI = 1. |

**XCR (0x50)**

| Bits | Name | Meaning |
|---|---|---|
| 0 | RETRIG | Retrigger: in trigger mode (SMS = 110) every trigger event is also a reinitialization (see "Update event and reinitialization"). |
| 1 | OVFX | 1 = overflows are not counted wraps (see "Repetition counter"). |
| 2 | UNFX | 1 = underflows are not counted wraps. |
| 3 | SAT | Saturating edge-aligned counting (see "Counter"). |
| 4 | PSCIM | Immediate prescaler load while the counter is stopped (see "Prescaler and counter ticks"). |
| 5 | RCLR | 1 = a read transfer of SR clears every SR flag (see "Status flags"). |
| 6 | CFGLK | Configuration lock: 1 = while CEN = 1, CTRL writes change neither CMS nor DIR (see "Direction"). |

**OCNT (0x54):** bits 4n + 3 : 4n are OCNT*n*, the overcapture count of channel n (see "Input capture").

**REP (0x58):** bits 7:0 are the repetition counter REP (see "Repetition counter").

**CTRL2 (0x4C)**

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCPC | Output control preload: 1 = output enables and output modes take effect only at a COM event. |
| 1 | CCUS | COM source: 0 = COMG writes only; 1 = COMG writes and trigger events. |
| 2 | PAIR0 | Complementary mode for pair 0 (pins 0 and 1). |
| 3 | PAIR1 | Complementary mode for pair 1 (pins 2 and 3). |

## Capture input pins

Each pin `cap_i[p]` has its own input path. Its filter length is the ICF field of **CCMRp** (the mode register with the same number as the pin), whatever mode channel p is in. The sample rate is set by CKD in CTRL and is common to all pins. The filtered levels and pin edges defined here are used by the input capture channels, by the trigger input, by the encoder modes and by the break input.

1. **Synchronizer.** Two flip-flops (reset 0) in series: the first takes `cap_i[p]` on every edge, the second takes the first on every edge. The second flip-flop's value is the synchronized input S*p*.
2. **Sample edges.** A 3-bit sample counter D (reset 0, not readable) increments on every edge, 7 wrapping to 0, whatever else happens. An edge is a **sample edge** when the low CKD bits of D, before the edge, are all 1: with CKD = 0 every edge; with CKD = 1 the edges where D[0] = 1; with CKD = 2 the edges where D[1:0] = 11; with CKD = 3 the edges where D = 7. Sample edges are also used by the dead-time units (see "Output stage").
3. **Filter.** Each pin has a filtered level F*p* (reset 0) and a 4-bit count C*p* (reset 0). On each sample edge: if S*p* = F*p*, C*p* becomes 0; otherwise, if C*p* ≥ ICF, F*p* becomes S*p* and C*p* becomes 0; otherwise C*p* increments by 1. On edges that are not sample edges, F*p* and C*p* hold.
4. **Edge detector.** A register (reset 0) takes F*p* on every edge. Pin p has a **rising edge** in each cycle in which F*p* = 1 and that register is 0, and a **falling edge** in each cycle in which F*p* = 0 and that register is 1. A **pin-p edge** is a rising or a falling edge of pin p.

## Trigger input and slave modes

**Trigger level.** In every cycle, the trigger level is TRL = F*k* XOR TP, where k = TS (F*k*, TS and TP as they are in that cycle). TRL is computed in every slave mode, including SMS = 000.

**Trigger edges.** A register TRD (reset 0, not readable) takes TRL on every edge. A cycle has a **trigger rising edge** when TRL = 1 and TRD = 0 in it, and a **trigger falling edge** when TRL = 0 and TRD = 1 in it.

**Trigger event.** A cycle has a **trigger event** when it has a trigger rising edge or contains a TG write (both together are one trigger event). Trigger events exist in every slave mode.

**Slave modes.** SMS (as it is in the cycle) selects which cycles have a **clock pulse**, the prescaler's input (see "Prescaler and counter ticks"), and what a trigger event does on its edge:

| SMS | Mode | Cycles with a clock pulse | Effect of a trigger event |
|---|---|---|---|
| 000 | Disabled | every cycle | none |
| 001, 010, 011 | Encoder modes 1, 2, 3 | cycles with a count pulse (see "Encoder modes") | none |
| 100 | Reset | every cycle | a reinitialization (see "Update event and reinitialization") |
| 101 | Gated | cycles with TRL = 1 | none |
| 110 | Trigger | every cycle | CEN becomes 1 (priority in "One-pulse mode"); while RETRIG = 1, also a reinitialization |
| 111 | External clock | cycles with a trigger event | none besides its clock pulse |

SMS and RETRIG in this table are the values in the cycle of the trigger event. In every slave mode, a trigger event is also a COM event while CCUS = 1 (see "Output control preload and COM event"). The trigger flag TIF is set as given in "Status flags".

## Encoder modes

The encoder modes are SMS = 001, 010 and 011. The encoder inputs are A = F0 XOR CC0P and B = F1 XOR CC1P (CCER bits 1 and 5), whatever modes channels 0 and 1 are in. In an encoder mode, in each cycle:

- **Transition error:** if the cycle has both a pin-0 edge and a pin-1 edge, it has no count pulse, and TERR becomes 1 on its edge. This holds in all three encoder modes.
- Otherwise, with SMS = 001 or 011, a cycle with a pin-0 edge has a **count pulse** whose direction is up if A ≠ B in that cycle and down if A = B.
- Otherwise, with SMS = 010 or 011, a cycle with a pin-1 edge has a count pulse whose direction is up if A = B in that cycle and down if A ≠ B.
- Any other cycle has no count pulse.

On the edge that ends a cycle with a count pulse, DIR becomes the count pulse's direction (0 = up, 1 = down), whatever CEN is and whether or not the cycle has a tick or a step. Outside the encoder modes there are no count pulses and no transition errors.

## Prescaler and counter ticks

The prescaler has a 16-bit **prescaler counter** (reset 0) and a 16-bit **active prescaler value** (reset 0); neither is readable. The PSC register is the preload of the active prescaler value, which changes only at update events (see "Update event and reinitialization") and at immediate prescaler loads (below).

- A **tick** happens in each cycle in which CEN = 1, the cycle has a clock pulse (see "Trigger input and slave modes"), and the prescaler counter equals the active prescaler value.
- On each edge, the prescaler counter becomes 0 if the cycle has a reinitialization or an immediate prescaler load (below). Otherwise, if CEN = 1 and the cycle has a clock pulse, it becomes 0 if the cycle has a tick and increments by 1 if it does not. Otherwise it holds.
- **Immediate prescaler load:** a cycle has one when it contains a write to PSC while PSCIM = 1 and CEN = 0 (PSCIM and CEN as they are in that cycle, before the edge). On its edge, besides the PSC register taking PWDATA[15:0], the active prescaler value also takes PWDATA[15:0] and the prescaler counter becomes 0. If the same edge is an update event, the immediate load wins: the active prescaler value becomes PWDATA[15:0], not the PSC register's previous value. A PSC write while CEN = 1 or PSCIM = 0 changes only the PSC register.

## Counter

CNT is the 32-bit counter (reset 0). **AR**, the auto-reload value in use, is the ARR register while ARPE = 0, and the active auto-reload value while ARPE = 1 (see "Preload registers").

**Counting mode.** **Center-aligned counting** is in effect while CMS ≠ 00 and SMS is not an encoder mode. Otherwise (CMS = 00, or SMS is an encoder mode) **edge-aligned counting** is in effect.

A **step** happens on an edge when all of these hold in the cycle that ends at it: the cycle has a tick; AR ≠ 0; the cycle contains no write to CNT; the cycle has no reinitialization. CNT changes by counting only at steps. The **step direction** d is DIR, except in the encoder modes, where it is the direction of the cycle's count pulse (in an encoder mode, every cycle with a tick has a count pulse). The counting mode, d, CNT, AR and SAT are the values before the edge. Overflows and underflows are defined by the tables below; which of them are **counted wraps** is given in "Repetition counter".

**Edge-aligned counting:**

| d | Condition | CNT after the step | Event |
|---|---|---|---|
| 0 (up) | CNT ≥ AR | 0 if SAT = 0; AR if SAT = 1 | overflow |
| 0 (up) | CNT < AR | CNT + 1 | none |
| 1 (down) | CNT = 0 | the reload value (below) if SAT = 0; 0 if SAT = 1 | underflow |
| 1 (down) | CNT ≠ 0 | CNT − 1 | none |

With SAT = 1 the counter clamps instead of wrapping, but an up step with CNT ≥ AR is still an overflow and a down step with CNT = 0 is still an underflow, with all their effects. SAT has no effect on center-aligned counting. The AR an overflow clamps to is the value before the edge, even when the same edge loads a new active auto-reload value.

The **reload value** of an edge-aligned underflow with SAT = 0 is the ARR register if ARPE = 0, or if ARPE = 1 and the underflow is an update event. If ARPE = 1 and the underflow is not an update event, it is the active auto-reload value. (Both values are taken before the edge.)

**Center-aligned counting:**

| d (= DIR) | Condition | CNT after the step | DIR after the step | Event |
|---|---|---|---|---|
| 0 (up) | CNT ≥ AR | CNT − 1 | 1 | overflow |
| 0 (up) | CNT = AR − 1 | CNT + 1 | 1 | overflow |
| 0 (up) | CNT < AR − 1 | CNT + 1 | 0 | none |
| 1 (down) | CNT = 0 | 1 | 0 | underflow |
| 1 (down) | CNT = 1 | 0 | 0 | underflow |
| 1 (down) | CNT > 1 | CNT − 1 | 1 | none |

The three center-aligned modes count identically; they differ only in which compare matches set the channel flags (see "Output compare and PWM").

**AR = 0:** an edge with AR = 0 before it is never a step. Ticks still happen and still restart the prescaler counter, but on such an edge CNT does not count, there is no overflow, underflow or counted wrap, and the cycle that begins at that edge has no compare match.

**Writing CNT:** a write to CNT loads PWDATA into CNT on its edge. This wins over every other change of CNT on that edge, including a reinitialization (whose other effects still happen). A tick in the cycle of the write causes no step (so no count, overflow, underflow, counted wrap or one-pulse stop, and no center-aligned direction change), but the prescaler counter still becomes 0 as for any tick. A count pulse in that cycle still sets DIR (see "Encoder modes").

## Direction

DIR is CTRL bit 4 (reset 0); reading CTRL returns its current value. SMS, CEN, CFGLK and the counting mode in these rules are the values before the edge.

**Configuration lock.** A CTRL write is **locked** when CFGLK = 1 and CEN = 1 before its edge (the CEN value the same write stores does not matter). A locked CTRL write does not change CMS or DIR; PWDATA[6:5] and PWDATA[4] are ignored, and all other CTRL fields (including CEN) are written as usual. A CTRL write that is not locked writes CMS from PWDATA[6:5]. Only CTRL writes are affected: hardware changes of DIR and CEN happen as usual.

- A write to CTRL that is not locked, with PWDATA[6:5] = 00, sets DIR to PWDATA[4], except while SMS is an encoder mode.
- A write to CTRL with PWDATA[6:5] ≠ 00, a locked write, or any write to CTRL while SMS is an encoder mode, does not write DIR; PWDATA[4] is ignored.
- In center-aligned counting, overflow steps set DIR to 1 and underflow steps set it to 0 (see the table in "Counter"), and a reinitialization sets it to 0.
- In the encoder modes, every count pulse sets DIR to its direction (see "Encoder modes").
- In edge-aligned counting outside the encoder modes, only CTRL writes change DIR.
- If a CTRL write sets DIR on the same edge as a hardware change of DIR, the write wins. A CTRL write that does not write DIR (by the rules above) never blocks a hardware change.

## Repetition counter

**Counted wraps.** An edge is a **counted wrap** when it is a step with an overflow while OVFX = 0, or a step with an underflow while UNFX = 0 (OVFX and UNFX as before the edge). This applies in every counting mode: in center-aligned counting overflows and underflows can both be counted wraps; with OVFX = UNFX = 1 there are no counted wraps at all. An overflow or underflow that is not a counted wrap still has all its other effects (the new CNT value and, in center-aligned counting, the DIR change).

The repetition counter REP (8 bits, reset 0) counts counted wraps; it is read and written through the REP register (0x58). The RCR register is its preload. A counted wrap is a **last wrap** when REP = 0 before its edge. On each edge:

- if the cycle contains a write to REP, REP takes PWDATA[7:0];
- otherwise, if the cycle has a reinitialization, REP becomes RCR;
- otherwise, if the edge is a last wrap, REP becomes RCR;
- otherwise, if the edge is a counted wrap, REP decrements by 1;
- otherwise REP holds.

RCR is the value before the edge. A REP write does not change whether the same edge is a last wrap (that is decided by REP before the edge), nor any other effect of the reinitialization or wrap. REP counts whatever UDIS is.

## Update event and reinitialization

A **reinitialization** happens in each cycle that contains a UG write, in each cycle with a trigger event while SMS = 100 (reset mode), in each cycle with a trigger event while SMS = 110 and RETRIG = 1, and in each cycle whose edge has a capture on a channel with CRST = 1 (see "Input capture"). Several of these in one cycle are one reinitialization. On the edge that ends that cycle, whatever UDIS and CEN are:
- the prescaler counter becomes 0;
- CNT becomes the ARR register's value (before the edge) if edge-aligned counting is in effect and DIR = 1, and 0 otherwise (a CNT write in the same cycle wins, see "Counter");
- in center-aligned counting, DIR becomes 0 (a CTRL write that sets DIR wins);
- REP becomes RCR (a REP write in the same cycle wins, see "Repetition counter");
- a tick in that cycle causes no step.

An **update event** happens on an edge when UDIS = 0 and either the edge is a last wrap or the cycle has a reinitialization. While UDIS = 1 there are no update events.

On an update event, using values before the edge:
- the active prescaler value takes the PSC register's value (an immediate prescaler load on the same edge wins, see "Prescaler and counter ticks");
- the active auto-reload value takes the ARR register's value;
- each channel's active compare value takes its CCRn register's value;
- UIF becomes 1, except when the update event is caused by a reinitialization while URS = 1;
- the output reference clear latch is released as described in "Output compare and PWM";
- if AOE = 1, MOE becomes 1, unless the cycle has a MOE lock or a higher-priority rule in "Break and main output enable" applies.

## Preload registers

- **PSC** is preloaded. A write to PSC changes only the PSC register, except for an immediate prescaler load (PSCIM = 1 and CEN = 0, see "Prescaler and counter ticks"); the prescaler uses the active prescaler value, which otherwise takes PSC only at update events.
- **ARR:** the active auto-reload value (32 bits, reset 0xFFFFFFFF, not readable) takes the ARR register's value (before the edge) on every edge where ARPE = 0, and on every update event. AR, the value the counter uses, is ARR while ARPE = 0 and the active auto-reload value while ARPE = 1. Reading ARR returns the ARR register.
- **CCRn:** each channel has an active compare value (32 bits, reset 0, not readable). It takes CCRn's value (before the edge) on every edge where OCPE = 0 in CCMRn, and on every update event. This happens in both channel modes. The channel's compare value in use, **CV*n***, is CCRn while OCPE = 0 and the active compare value while OCPE = 1. Reading CCRn returns the CCRn register.
- **RCR** is always preloaded: see "Repetition counter". REP itself can be written directly through the REP register.
- **OCM and CC*n*E** (as output enable) are preloaded while CCPC = 1: see "Output control preload and COM event".

## One-pulse mode

While OPM = 1, a last wrap clears CEN, whatever UDIS is. (Only counted wraps can be last wraps, see "Repetition counter".)

CEN on each edge, in this priority: if CTRL is written, CEN takes PWDATA[0]; otherwise, if SMS = 110 and the cycle has a trigger event, CEN becomes 1 (whatever RETRIG is); otherwise, if OPM = 1 and the edge is a last wrap, CEN becomes 0; otherwise CEN holds.

## Output compare and PWM

Channel n is in output mode while CCS = 0 in CCMRn. In output mode a write to CCRn loads PWDATA into CCRn on its edge.

**Compare match.** Channel n has a compare match in a cycle when all of these hold in that cycle:
1. the edge that began the cycle was a step;
2. CCS = 0;
3. CNT = CV*n*.

No other condition applies. In particular, compare matches and the CC*n*IF sets they cause do not depend on CC*n*E, CC*n*P, OCM, the output mode in use, OCCE, CLRL, CEN, CTRL2, BDTR or MOE: a channel in output mode compares while its pin is disabled, in frozen mode, and in the cycle after a step on whose edge CEN became 0 (one-pulse mode).

A compare match takes effect on the edge that ends its cycle. On that edge CC*n*IF becomes 1 if CMS = 00, if CMS = 11, if CMS = 01 and DIR = 1, or if CMS = 10 and DIR = 0 (CMS and DIR as in the match cycle). This rule uses the CMS field itself, in every slave mode. The output reference actions below happen for every compare match, whatever CMS is.

**Output reference clear latch.** A latch CLRL (reset 0, not readable), common to all channels, works in every slave mode. On each edge: CLRL becomes 1 if TRL = 1 before the edge; otherwise CLRL becomes 0 if the edge is an update event; otherwise it holds.

**Output reference.** Each channel has an output reference OCREF*n* (reset 0). On every edge, using values before the edge: if CCS = 1, OCREF*n* becomes 0; otherwise, if OCCE = 1 and CLRL = 1, OCREF*n* becomes 0; otherwise it is updated according to the channel's **output mode in use** M (see "Output control preload and COM event"):

| M | Mode | OCREF*n* on each edge |
|---|---|---|
| 000 | Frozen | Holds. |
| 001 | Active on match | Becomes 1 if the cycle has a compare match; otherwise holds. |
| 010 | Inactive on match | Becomes 0 if the cycle has a compare match; otherwise holds. |
| 011 | Toggle on match | Inverts if the cycle has a compare match; otherwise holds. |
| 100 | Force inactive | Becomes 0. |
| 101 | Force active | Becomes 1. |
| 110 | PWM mode 1 | Becomes L. |
| 111 | PWM mode 2 | Becomes NOT L. |

The **PWM level** L is computed in the cycle before the edge: while DIR = 0, L = 1 if CNT < CV*n*, else 0; while DIR = 1, L = 1 if CNT ≤ CV*n*, else 0. This rule uses DIR in every counting and slave mode and is applied on every edge, whether or not the counter is enabled.

OCREF*n* reaches `pwm_o` only through the output stage (see "Output stage").

**Software event.** A write to EGR with CC*n*G = 1 while CCS = 0 sets CC*n*IF on its edge, whatever CC*n*E and OCM are. It does not change OCREF*n*.

## Output control preload and COM event

**Active copies.** Each channel n has an **active output mode** (3 bits, reset 000) and an **active output enable** (1 bit, reset 0); neither is readable. On every edge where CCPC = 0 before the edge, and on the edge of every COM event, the active output mode takes the OCM field of CCMRn and the active output enable takes CC*n*E, both as they are before the edge. On all other edges they hold.

**Values in use.** While CCPC = 1, channel n's **output mode in use** is its active output mode and its **output enable in use** OE*n* is its active output enable. While CCPC = 0, they are the OCM field of CCMRn and CC*n*E themselves. The OCREF rule (see "Output compare and PWM") uses the output mode in use, and the output stage uses OE*n*. Input events use CC*n*E itself, whatever CCPC is (see "Input capture"). Reads of CCMRn and CCER return the registers as written.

**COM event.** A cycle has a **COM event** if it contains a COMG write, or if CCUS = 1 and the cycle has a trigger event (see "Trigger input and slave modes"). A COMG write and a trigger event in the same cycle are one COM event. On the edge that ends it, COMIF becomes 1 (whatever CCPC is), and the active copies load as given above.

## Output stage

The four pins form two pairs: pair 0 is pins 0 and 1, pair 1 is pins 2 and 3. Channel 2k is the **lead channel** of pair k, and PAIRk (CTRL2 bit 2 + k) selects **complementary mode** for the pair.

**Dead-time unit.** Each pair k has a dead-time unit with a **delayed reference** Q*k* (1 bit, reset 0) and a **dead-time count** DT*k* (8 bits, reset 0); neither is readable. The unit runs on every edge, whatever PAIRk, MOE and the channel modes are. On each edge, using values before the edge:
- if OCREF of the lead channel (OCREF*2k*) differs from Q*k*, then Q*k* takes OCREF*2k* and DT*k* takes DTG;
- otherwise, if DT*k* ≠ 0 and the edge is a sample edge (see "Capture input pins"), DT*k* decrements by 1;
- otherwise Q*k* and DT*k* hold.

The **main level** of pair k is 1 while Q*k* = 1 and DT*k* = 0, and 0 otherwise. Its **complementary level** is 1 while Q*k* = 0 and DT*k* = 0, and 0 otherwise.

**Pin level and pin enable.** For pair k:

| | PAIRk = 0 | PAIRk = 1 |
|---|---|---|
| Level of pin 2k | OCREF*2k* | main level of pair k |
| Level of pin 2k + 1 | OCREF*(2k+1)* | complementary level of pair k |
| Pin 2k is enabled while | CCS = 0 in CCMR*2k* and OE*2k* = 1 | CCS = 0 in CCMR*2k* and OE*2k* = 1 |
| Pin 2k + 1 is enabled while | CCS = 0 in CCMR*(2k+1)* and OE*(2k+1)* = 1 | CCS = 0 in CCMR*2k* and OE*(2k+1)* = 1 |

OE*n* is channel n's output enable in use (see "Output control preload and COM event"). In complementary mode, CC*(2k+1)*E (through OE*(2k+1)*) and CC*(2k+1)*P act on pin 2k + 1 whatever mode channel 2k + 1 is in; channel 2k + 1 keeps following all its own rules (its OCREF, compare matches, flags and captures), but its OCREF does not reach a pin.

**Pin value.** For each pin n:
- while MOE = 1: `pwm_o[n]` = (level of pin n) XOR CC*n*P if pin n is enabled, and 0 if it is not;
- while MOE = 0: `pwm_o[n]` = OIS*n* if OSSI = 1 and pin n is enabled, and 0 otherwise.

`pwm_o` is combinational from register bits only (OCREF, Q, DT, CCMR, CCER, the active output enables, CTRL2 and BDTR fields), so it changes right after the edge on which any of them changes.

## Break and main output enable

**Break level.** In every cycle, the break level is BRL = F*k* XOR BKP, where k = BKSEL (F*k*, BKSEL and BKP as they are in that cycle; F*k* is the filtered level of pin k, see "Capture input pins"). BRL is computed whatever BKE is.

**Break.** A cycle has a **break** if BKE = 1 and BRL = 1 in it, or if it contains a BG write (whatever BKE is). The break is a level: every cycle in which the condition holds has a break.

**Break latch.** A cycle has a **MOE lock** when BKM = 1 and BIF = 1 in it (BKM and BIF as they are in that cycle, that is, before the edge that ends it).

**MOE.** MOE is BDTR bit 13 (reset 0); reading BDTR returns its current value. On each edge, in this priority:
1. if the cycle has a break, MOE becomes 0;
2. otherwise, if BDTR is written: MOE takes PWDATA[13] if the cycle has no MOE lock, and becomes 0 if it has one;
3. otherwise, if AOE = 1 (before the edge), the edge is an update event and the cycle has no MOE lock, MOE becomes 1;
4. otherwise MOE holds.

BIF becomes 1 on the edge of every cycle with a break (see "Status flags"). A break has no other effect: the counter, the channels, OCREF, the dead-time units and the flags keep following their rules, and a BDTR write in a cycle with a break still writes every BDTR field except MOE. How MOE acts on the pins is given in "Output stage".

## Input capture

Channel n is in capture mode while CCS = 1 in CCMRn.

**Source and edge select.** The source pin of channel n is pin n while ICSEL = 0, and pin n XOR 1 while ICSEL = 1 (channel 0 uses pin 1, channel 1 pin 0, channel 2 pin 3, channel 3 pin 2). The edge kind is set by CCER: CC*n*NP = 1 selects both rising and falling edges; CC*n*NP = 0 with CC*n*P = 0 selects rising edges; CC*n*NP = 0 with CC*n*P = 1 selects falling edges.

**Input event.** Channel n has an input event in each cycle in which CCS = 1, CC*n*E = 1 and its source pin has an edge of the selected kind. (This uses the CCER register bit CC*n*E itself, not the output enable in use.)

**Capture prescaler.** Each channel has a 3-bit event counter E*n* (reset 0, not readable). Its threshold T*n* is 0, 1, 3 or 7 for ICPSC = 0, 1, 2 or 3 (ICPSC as it is in the cycle). On each edge:
- if CCS = 0 or CC*n*E = 0, E*n* becomes 0;
- otherwise, if the cycle has an input event: if E*n* = T*n*, a capture happens on this edge and E*n* becomes 0; else E*n* increments by 1 (7 wraps to 0) and there is no capture;
- otherwise E*n* holds.

Changing ICPSC does not reset E*n*.

**Software capture.** A write to EGR with CC*n*G = 1 while CCS = 1 causes a capture on its edge, whatever CC*n*E and E*n* are; it does not change E*n*. A software capture and an input-event capture on the same edge count as one capture.

**Capture.** On an edge with a capture on channel n:
- CCRn takes the value CNT has before the edge;
- CC*n*IF becomes 1;
- CC*n*OF becomes 1 if CC*n*IF is 1 before the edge (even if the same edge clears CC*n*IF). Such a capture is an **overcapture** on channel n.

**Overcapture count.** OCNT*n* (4 bits, reset 0, read in OCNT) counts overcaptures on channel n. On each edge: if the edge has a clear of CC*n*OF (an SR write with PWDATA[n + 9] = 1, or an SR read while RCLR = 1, see "Status flags"), OCNT*n* becomes 1 if the edge also has an overcapture on channel n, and 0 otherwise; otherwise, if the edge has an overcapture on channel n, OCNT*n* increments by 1, except that it stays 15 once it is 15; otherwise it holds.

**Counter reset on capture.** While CRST = 1 in CCMRn (as in the cycle), the cycle that ends at an edge with a capture on channel n (an input-event capture or a software capture) has a reinitialization, with all its effects on that same edge (see "Update event and reinitialization"). The capture itself is unchanged: CCRn takes the value CNT has before the edge. CRST has no effect while CCS = 0.

**CCRn in capture mode** is read-only: writes to it are ignored. A read transfer of CCRn while CCS = 1 clears CC*n*IF (see "Status flags").

## Status flags

SR holds UIF, CC0IF to CC3IF, TIF, TERR, COMIF, BIF and CC0OF to CC3OF (all reset 0). Each flag stays 1 until it is cleared. SMS in this table is the value before the edge.

| Flag | Sets on an edge with | Cleared by (besides an SR read while RCLR = 1) |
|---|---|---|
| UIF | an update event, except one caused by a reinitialization while URS = 1 | SR write with PWDATA[0] = 1 |
| CC*n*IF | a capture on channel n; a compare match on channel n allowed by CMS (see "Output compare and PWM"); an EGR write with CC*n*G = 1 while CCS = 0 | SR write with PWDATA[n + 1] = 1; a read transfer of CCRn while CCS = 1 |
| TIF | a TG write (in every slave mode); a trigger rising edge while SMS = 100, 110 or 111; a trigger rising or falling edge while SMS = 101. Trigger edges do not set TIF while SMS = 000, 001, 010 or 011. | SR write with PWDATA[5] = 1 |
| TERR | a transition error (see "Encoder modes") | SR write with PWDATA[6] = 1 |
| COMIF | a COM event (see "Output control preload and COM event") | SR write with PWDATA[7] = 1 |
| BIF | a break (see "Break and main output enable") | SR write with PWDATA[8] = 1 |
| CC*n*OF | an overcapture on channel n (a capture while CC*n*IF is 1 before the edge) | SR write with PWDATA[n + 9] = 1 |

**Clear on read.** While RCLR = 1 (in the access cycle), a read transfer of SR is a clear of every SR flag, exactly as an SR write with PWDATA[12:0] all 1 would be (so it also clears the overcapture counts, see "Input capture"). While RCLR = 0, reading SR has no side effect.

A clear takes effect on the edge of the SR write, of the SR read or of the CCRn read. If a flag's set condition and a clear of that flag happen on the same edge, the flag is 1 after the edge. Writing 0 to a flag, or anything to a reserved bit, has no effect. Overcapture flags are set only by captures, never by compare matches.

## Interrupt

IRQ is a register (reset 0). On every edge it takes (UIF AND UIE) OR (CC0IF AND CC0IE) OR (CC1IF AND CC1IE) OR (CC2IF AND CC2IE) OR (CC3IF AND CC3IE) OR (TIF AND TIE) OR (TERR AND TERRIE) OR (COMIF AND COMIE) OR (BIF AND BIE), using the flags and IER as they are before the edge. The overcapture flags do not affect IRQ.

## Reset

While PRESETn = 0: every register field has the reset value in the register map (so MOE = 0); the prescaler counter, the active prescaler value, the active compare values, the repetition counter REP, OCREF0 to OCREF3, the overcapture counts, the active output modes and active output enables, the delayed references Q0 and Q1, the dead-time counts DT0 and DT1, the synchronizer flip-flops, the filtered levels, the filter counts, the edge-detector registers, the sample counter D, the trigger edge register TRD, the clear latch CLRL and the event counters are 0; the active auto-reload value is 0xFFFFFFFF; IRQ is 0. A reset is not a step, so the first cycle after reset has no compare match. Outputs during and right after reset: PREADY = 1, IRQ = 0, `pwm_o` = 0, and PRDATA shows the register selected by PADDR (its reset value).
