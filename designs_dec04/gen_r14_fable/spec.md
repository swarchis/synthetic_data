# gen_timer: general-purpose 32-bit timer with four capture/compare channels, APB interface

A microcontroller-style timer. A 16-bit prescaler divides the clock for a 32-bit counter that counts up, down, or up and down (center-aligned), with a repetition counter and a one-pulse mode. Four channels each work either as an input capture (pin `cap_i[n]`, through a synchronizer, a digital filter, an edge selector and a capture divider) or as an output compare / PWM (pin `pwm_o[n]`). The prescaler, auto-reload and compare values have preload registers that are transferred to the values in use at the update event. Nine sticky flags (update, four capture/compare, four overcapture) are cleared by writing 1 (a capture flag also by reading the captured value) and drive one interrupt output. Software controls the block through an APB3 slave port.

The file `gen_r14_fable.v` contains these modules: `gen_timer` (top: APB registers, flags, interrupt), `gt_timebase` (prescaler, counter, repetition counter, update event), `gt_channel` (one capture/compare channel, used four times), `gt_capfilt` (input synchronizer and filter) and `gt_flag` (one status flag). Tests use only the top-level ports.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Everything is clocked by its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value immediately when PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [7:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Capture inputs. Bit n belongs to channel n. They may change at any time and are sampled at every edge (see "Capture input path"). |
| pwm_o | out | 4 | Compare / PWM outputs. Bit n belongs to channel n. Reset value 0. |
| IRQ | out | 1 | Interrupt request, active high, registered (see "Flags and interrupt"). Reset value 0. |

## Conventions

- An **edge** is a rising edge of PCLK with PRESETn = 1. Registers change only at edges (or by reset). A **cycle** is the clock period that ends at an edge.
- Every condition in this document is evaluated with the values that registers and inputs have **before the edge** (during the cycle that the edge ends), and every value copied at an edge is the source's value before the edge, unless a rule says otherwise. A value that a register "takes" or "becomes" at an edge is visible from the cycle after that edge.
- n is a channel number, 0 to 3. The four channels are identical and independent of each other.
- "Reset value" is the value a register has while PRESETn = 0 and until a rule changes it.

## APB writes and reads

- **Address decoding.** The register is selected by PADDR[7:2]. PADDR[31:8] and PADDR[1:0] are ignored, so the register map repeats every 0x100 bytes and an unaligned address selects the word that contains it. This applies to writes, reads and the read side effect alike.
- **Writes.** A write happens at every edge that ends a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1 (a **write edge**), to the register selected in that cycle, with PWDATA of that cycle. Bits of PWDATA above the register's width, and bits in reserved positions, are ignored. Writes to unmapped addresses and to the read-only register PINS do nothing. At most one register is written per edge.
- **Reads.** PRDATA is combinational. In every cycle (not only during a transfer; PSEL, PENABLE and PWRITE do not affect it) it shows the current value of the register selected by PADDR[7:2], zero-extended to 32 bits. Reserved bits read 0. Unmapped addresses and the write-only register EGR read `0x00000000`.
- **Read side effect.** A **read transfer** is a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 0. The only read with a side effect is a read transfer of CCRn (see "Flags and interrupt"); it acts at the edge that ends that cycle. All other reads have no effect.
- A cycle with PSEL = 0, or with PSEL = 1 and PENABLE = 0, neither writes nor has a read side effect, whatever the other bus inputs are. PREADY is always 1: every transfer completes without wait states, and there is no error response.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 8 | RW | 0x00 | Control (see "CTRL"). |
| 0x04 | SR | 9 | R, write 1 to clear | 0x000 | Status flags (see "Flags and interrupt"). |
| 0x08 | IER | 9 | RW | 0x000 | Interrupt enables, one per SR bit, same positions. |
| 0x0C | EGR | 9 | W | reads 0 | Software events (see "Software events"). Nothing is stored. |
| 0x10 | CNT | 32 | RW | 0x00000000 | The counter. |
| 0x14 | PSC | 16 | RW | 0x0000 | Prescaler preload register. |
| 0x18 | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload preload register. |
| 0x1C | REP | 8 | RW | 0x00 | Repetition value. |
| 0x20 + 4n | CCFGn | 16 | RW | 0x0000 | Channel n configuration (see "CCFGn"). |
| 0x30 + 4n | CCRn | 32 | RW | 0x00000000 | Channel n capture / compare register (see "Capture events" and "Compare and PWM"). |
| 0x40 | PINS | 8 | R | 0x00 | Bits [3:0]: FIN3..FIN0, the filtered capture inputs (see "Capture input path"). Bits [7:4]: OCREF3..OCREF0, the output references (see "Compare and PWM"). Bit n and bit 4 + n belong to channel n. |

Offsets 0x44 to 0xFC are unmapped.

### CTRL

| Bits | Name | Meaning |
|---|---|---|
| 0 | EN | Counter enable. Also cleared by hardware in one-pulse mode. |
| 1 | DIR | Count direction: 0 = up, 1 = down. Changed by hardware in center-aligned mode. |
| 3:2 | CMS | 00 = edge-aligned mode (direction given by DIR). 01, 10, 11 = center-aligned mode; the three codes differ only in when compare matches set flags (see "Compare and PWM"). |
| 4 | OPM | One-pulse mode. |
| 5 | ARPE | Auto-reload preload enable. |
| 6 | UDIS | Update disable. |
| 7 | URS | Update request source. |

A write to CTRL stores bits 0 and 2 to 7. It stores bit 1 into DIR only if CMS = 00 before the edge; if CMS is not 00 before the edge the write leaves DIR to the counter (see "Counting"). The hardware clear of EN has priority over the written value (see "Update event").

### CCFGn

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCE | Channel enable: enables hardware captures (capture mode) or the output pin (compare mode). |
| 1 | CCP | Polarity: inverts the input (capture mode) or the output pin (compare mode). |
| 2 | CCS | Channel mode: 0 = compare / PWM, 1 = capture. |
| 3 | PE | Compare preload enable. |
| 6:4 | OCM | Output mode (see "Compare and PWM"). |
| 7 | BOTH | Capture on both edges. |
| 9:8 | ICPSC | Capture divider select. |
| 11:10 | (reserved) | Read 0, writes ignored. |
| 15:12 | ICF | Input filter length. |

All fields are stored in every mode and take effect from the cycle after the write edge.

## Prescaler and ticks

State (not readable): the **prescaler counter** (16 bits, reset 0) and the **active prescaler** (16 bits, reset 0).

- An edge is a **tick** when EN = 1 and the prescaler counter equals the active prescaler.
- At a tick the prescaler counter becomes 0. At an edge with EN = 1 that is not a tick it increments by 1. With EN = 0 it holds its value.
- A software update request also sets the prescaler counter to 0 (see "Software events").
- The active prescaler changes only at an update event, where it takes PSC. A write to PSC changes only PSC.

With an active prescaler of 0, every edge with EN = 1 is a tick.

## Counting

State (not readable): the **active auto-reload value** AARR (32 bits, reset 0xFFFFFFFF).

At a tick, CNT and DIR change as in this table. A tick marked **wrap** is an *overflow* (DIR = 0) or an *underflow* (DIR = 1).

| CMS | DIR | Condition | CNT becomes | DIR becomes | Wrap |
|---|---|---|---|---|---|
| 00 | 0 | CNT ≠ AARR | CNT + 1 (modulo 2^32) | unchanged | no |
| 00 | 0 | CNT = AARR | 0 | unchanged | overflow |
| 00 | 1 | CNT ≠ 0 | CNT − 1 | unchanged | no |
| 00 | 1 | CNT = 0 | the *reload value* | unchanged | underflow |
| not 00 | 0 | CNT ≠ AARR | CNT + 1 (modulo 2^32) | unchanged | no |
| not 00 | 0 | CNT = AARR | CNT − 1; but 0 if AARR = 0 | 1 | overflow |
| not 00 | 1 | CNT ≠ 0 | CNT − 1 | unchanged | no |
| not 00 | 1 | CNT = 0 | 1; but 0 if AARR = 0 | 0 | underflow |

- The comparisons are for equality only. Counting up from 0xFFFFFFFF gives 0, and that is not a wrap unless AARR = 0xFFFFFFFF.
- The **reload value** is ARR if the edge is an update event (see "Update event"), otherwise AARR (both as they are before the edge).
- At an edge that is not a tick, CNT and DIR do not change, except by the two writes below and by a software update request (see "Software events").
- **Write to CNT.** CNT takes the written value. If the write edge is also a tick, the write only replaces the value the tick would have given CNT: everything else the tick does (prescaler counter, wrap, DIR change, repetition counter, update event, compare matches) still happens, judged on CNT before the edge.
- **Write to DIR** (a CTRL write with CMS = 00 before the edge): DIR takes the written bit.
- **AARR.** At an update event AARR takes ARR. A write to ARR always changes ARR; if ARPE = 0 before the edge, AARR takes the written value at the same edge as well, and this has priority over an update event on that edge. With ARPE = 1 the write changes only ARR. Writing ARPE itself copies nothing.

## Repetition counter and update event

State (not readable): the **repetition counter** (8 bits, reset 0).

- At a wrap: if the repetition counter is 0 it takes REP; otherwise it decrements by 1.
- A software update request also loads the repetition counter with REP (see "Software events").
- A write to REP changes only REP.

### Update event

An edge is an **update event** when UDIS = 0 and at least one of these holds:

- (a) the edge is a wrap and the repetition counter is 0;
- (b) the edge is a software update request (a write to EGR with bit 8 = 1).

At an update event, all at that edge:

1. the active prescaler takes PSC;
2. AARR takes ARR (unless a write with ARPE = 0 has priority, see "Counting");
3. for every channel, in either channel mode, the active compare value takes CCRn (unless a write with PE = 0 has priority, see "Compare and PWM");
4. UIF sets if (a) holds, or if (b) holds and URS = 0;
5. if OPM = 1, EN becomes 0. This has priority over a CTRL write on the same edge.

With UDIS = 1 there is no update event: none of the five actions happens. Ticks, wraps, the DIR changes and the repetition counter are not affected by UDIS.

## Software events (EGR)

EGR is write-only. A write acts at its write edge according to the written bits; bits not listed are ignored.

| Bits | Name | Effect when written 1 |
|---|---|---|
| 3:0 | CCG3..CCG0 | Software event on channel n (bit n). Compare mode (CCS = 0): CCnIF sets, and nothing else happens (OCREFn is not affected). Capture mode (CCS = 1): a capture event (see "Capture events"). |
| 8 | UG | Software update request. |

A **software update request** does the following at its edge, whatever UDIS is:

- the prescaler counter becomes 0;
- the repetition counter takes REP;
- CNT becomes 0, except with CMS = 00 and DIR = 1, where CNT takes the reload value (see "Counting").

These three actions replace what a tick on the same edge would have done to the same three registers; everything else such a tick does (wrap, DIR change, update event (a), compare matches) still happens. A software update request does not change DIR. If UDIS = 0 the edge is also an update event (b).

## Capture input path

Each channel has this input path. It follows the rules below at every edge, in both channel modes and whatever CCE and EN are. State per channel: two synchronizer registers S1 and S2, the filtered input FINn (readable in PINS), a 4-bit **filter counter**, the edge-detector register EPREV and a 3-bit **divider counter**. All reset to 0.

- **Synchronizer.** At every edge S1 takes `cap_i[n]` and S2 takes S1.
- **Filter.** At every edge:
  - if S2 = FINn, the filter counter becomes 0;
  - otherwise, if the filter counter equals ICF, FINn takes S2 and the filter counter becomes 0;
  - otherwise the filter counter increments by 1 (modulo 16).
- **Edge detector.** EIN = FINn XOR CCP (combinational). At every edge EPREV takes EIN. An edge has an **active input edge** when
  - BOTH = 0: EIN = 1 and EPREV = 0;
  - BOTH = 1: EIN ≠ EPREV.
- **Capture divider.** At every edge: if CCE = 0 or CCS = 0 the divider counter becomes 0; otherwise it increments by 1 (modulo 8) if the edge has an active input edge, and holds if not.

### Capture events

An edge has a **hardware capture** on channel n when CCE = 1, CCS = 1, the edge has an active input edge, and the lowest ICPSC bits of the divider counter are all 1: no bits for ICPSC = 0, bit 0 for ICPSC = 1, bits [1:0] for ICPSC = 2, bits [2:0] for ICPSC = 3.

An edge has a **capture event** on channel n when it has a hardware capture, or when CCS = 1 and CCGn is written 1 (CCE is not needed for the software event, and the software event does not move the divider counter). At a capture event:

- CCRn takes CNT;
- CCnIF sets;
- CCnOF sets if CCnIF = 1 before the edge, even if that edge also clears CCnIF by a write or a read.

Captures do not depend on EN, ticks or the counting mode.

## Compare and PWM

State per channel: the **active compare value** (32 bits, reset 0, not readable) and the output reference OCREFn (reset 0, readable in PINS).

- **CCRn in compare mode (CCS = 0).** A write changes CCRn; if PE = 0 before the edge, the active compare value takes the written value at the same edge as well, and this has priority over an update event on that edge. With PE = 1 the write changes only CCRn. Writing PE itself copies nothing.
- **CCRn in capture mode (CCS = 1).** Writes to CCRn are ignored (neither CCRn nor the active compare value changes). CCRn changes only at capture events.
- In both modes a read returns CCRn, never the active compare value. CCRn is one register in both modes: changing CCS does not change CCRn or the active compare value.
- **Compare match.** An edge has a compare match on channel n when it is a tick, CCS = 0 and CNT equals the active compare value.
- **Flag.** A compare match sets CCnIF if CMS = 00, or CMS = 01 and DIR = 1, or CMS = 10 and DIR = 0, or CMS = 11.
- **OCREFn.** At every edge with CCS = 0, OCREFn is updated according to OCM; with CCS = 1 it holds.

| OCM | Name | OCREFn at each edge |
|---|---|---|
| 000 | Frozen | holds |
| 001 | Set on match | becomes 1 at a compare match, else holds |
| 010 | Clear on match | becomes 0 at a compare match, else holds |
| 011 | Toggle | inverts at a compare match, else holds |
| 100 | Force low | becomes 0 |
| 101 | Force high | becomes 1 |
| 110 | PWM 1 | becomes 1 if CNT < active compare value (unsigned), else 0 |
| 111 | PWM 2 | becomes 0 if CNT < active compare value (unsigned), else 1 |

The PWM modes and the force modes act at every edge: they do not need a tick, EN, or a compare match. Compare matches act on OCREFn in every counting direction, whatever CMS is.

- **Output pin.** `pwm_o[n]` = CCE AND (NOT CCS) AND (OCREFn XOR CCP), combinational from these registers.

## Flags and interrupt

SR and IER use the same bit positions:

| Bits | Name | Sets at |
|---|---|---|
| 3:0 | CC3IF..CC0IF | a compare match that passes the CMS rule, a capture event, or a software event CCGn (channel n = bit n) |
| 7:4 | CC3OF..CC0OF | a capture event while CCnIF = 1 (channel n = bit 4 + n) |
| 8 | UIF | an update event, as stated in "Update event" |
| 31:9 | (reserved) | Read 0. |

- Each flag is a register (reset 0). It becomes 1 at an edge where its set condition holds and stays 1 until cleared.
- **Clearing.** A flag becomes 0 at a write edge of SR whose PWDATA has 1 in the flag's position. In addition, CCnIF becomes 0 at the edge ending a read transfer of CCRn if CCS = 1 for that channel (in compare mode reading CCRn clears nothing). Writing 0 to a flag has no effect.
- **Set has priority over clear:** if a flag's set condition and a clear land on the same edge, the flag is 1 after that edge.
- IER is a plain 9-bit read/write register.
- **IRQ** is a register (reset 0). At every edge it takes the OR of all bits of (SR AND IER), using SR and IER as they are before the edge.

## Reset

While PRESETn = 0: every register in the register map has the reset value in the table; the prescaler counter, active prescaler, repetition counter and all active compare values are 0; AARR is 0xFFFFFFFF; all synchronizer, filter, edge-detector and divider state is 0; all OCREFn are 0; `pwm_o` = 0000 and IRQ = 0. PRDATA stays combinational and shows these values. Bus activity and `cap_i` have no effect during reset. The first edge after PRESETn rises behaves like any other edge.
