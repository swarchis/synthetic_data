# gen_timer: general-purpose 32-bit timer with capture, compare/PWM, commutation, slave modes and output protection, APB interface

A microcontroller-style general-purpose timer. A 16-bit prescaler turns clock events into count ticks for a 32-bit counter that counts up, down, or up and down (center-aligned), and can stop itself (one-pulse mode). A repetition counter decides which overflows and underflows are update events; the prescaler, the period, the compare values and the slave mode have shadow registers that are loaded at update events. Four channels each work either as an output compare / PWM channel that drives `pwm_o[n]`, or as an input capture channel that copies the counter into a two-entry buffer when a transition arrives on a filtered `cap_i` pin. The output control of the compare channels can be preloaded and applied at a commutation (COM) event, the two channels of a pair can be combined, and a reference clear input can switch a channel's output reference off until the next update event. A slave-mode controller lets one channel input reset, gate, start or clock the counter, or lets channels 0 and 1 drive it as a quadrature encoder. An output protection circuit holds the outputs at programmed safe levels after reset and after a break, until they are re-armed. Sticky flags record updates, triggers, breaks, encoder errors, compare matches, captures, overcaptures, COM events and direction changes; they are cleared by writing 1 and drive `IRQ` through interrupt enables. Software controls the block through an APB3 slave port.

The file `gen_r3_fable.v` contains these modules: `gen_timer` (top: APB decode and control registers), `gen_timer_presc` (prescaler), `gen_timer_count` (counter and repetition counter), `gen_timer_slave` (slave-mode controller), `gen_timer_fdiv`, `gen_timer_sync` and `gen_timer_filter` (capture pin sample divider, synchronizer and filter), `gen_timer_chan` (one channel, used four times), `gen_timer_brk` (output protection) and `gen_timer_flags` (flags and interrupt). Tests use only the top-level ports. The design is original work written for this benchmark.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Everything is clocked on its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [7:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data, a register (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Capture pins. Bit n is the pin of channel n. |
| pwm_o | out | 4 | Compare / PWM outputs (registers, see "Output pins"). Bit n belongs to channel n. |
| IRQ | out | 1 | Interrupt request (a register, see "Flags and interrupt"). |

There is no PSLVERR, PSTRB or PPROT. Channels and pins are numbered n = 0 to 3. Channels 0 and 1 are a pair, and channels 2 and 3 are a pair; the **paired channel** of channel n, written p, is the other channel of its pair.

## Terms and timing conventions

- An **edge** is a rising edge of PCLK. A **cycle** is the time from one edge to the next. Every register in the block changes only at an edge, or asynchronously at reset.
- **Before and after.** In every rule of the form "on an edge where *condition*, *register* becomes *value*", the condition and the value are computed from what the registers, the input pins and the APB signals hold just before that edge, and the register shows its new value just after that edge. All rules that apply on one edge use the same before-the-edge values: no rule sees the result of another rule from the same edge.
- **Rule lists.** Where the rules for one register are numbered "first rule that applies", the numbering decides only that register's new value; every other effect of the same events still happens.
- **Scope of a rule.** A rule applies on every edge on which the conditions it states hold. It does not depend on any field, mode, enable or pin that it does not name, directly or through a term it uses.
- **A write to R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 1 and PADDR[7:2] selecting register R. **A read of R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 0 and PADDR[7:2] selecting R. Every such edge counts, also when PENABLE stays 1 for several cycles.
- A change of level on a capture input is called a **transition** (rising or falling), never an edge.
- "Sets" means becomes 1, "clears" means becomes 0, "holds" means keeps its value. A register or item holds on every edge on which none of its rules gives it a new value.
- All comparisons are unsigned.
- Several rules use state that has no register address (shadow registers, counters, filter state). Each such item is given a name where it is defined, with its width and reset value.

## APB writes and reads

- **Address decoding.** PADDR[7:2] selects the register. PADDR[31:8] and PADDR[1:0] are ignored, so every register is also reached at any address with the same bits [7:2].
- **Writes.** On a write, the selected register takes the bits of PWDATA listed for it; all other bits of PWDATA are ignored. A write to MIS, or to an offset from 0x50 to 0xFC, does nothing. The other special cases are described with the registers: STAT, CMD, the EN and DIR bits of CTRL, the read-only bits of RCR, BRK and CHCFGn, the write lock (BRK and CHCFGn), and CCRn while channel n is a capture channel. There is no error response.
- **Read data.** PRDATA is a 32-bit register (reset 0x00000000). On every edge, whatever PSEL, PENABLE and PWRITE are, it takes the read value of the register that PADDR[7:2] selects before that edge. The read value of a register is its contents before that edge, with 0 in the bits above its width and in its reserved bits. The read value of the offsets 0x50 to 0xFC is 0x00000000.
- **Read side effects.** Only CCRn has them, and only while channel n is a capture channel: a read can remove a value from the channel's capture buffer (see "Capture channels") and can clear the channel's flag (see "Flags and interrupt"). They happen on a read as defined above, and on no other edge on which PADDR selects CCRn.
- PREADY is always 1: every transfer completes in its first access cycle.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 12 | RW (bits 10:0), R (bit 11) | 0x000 | Counter control. |
| 0x04 | SMCR | 10 | RW | 0x000 | Slave mode control. |
| 0x08 | STAT | 14 | R, write 1 to clear | 0x0000 | Status flags. |
| 0x0C | IEN | 14 | RW | 0x0000 | Interrupt enables, same bit positions as STAT. |
| 0x10 | MIS | 14 | R | 0x0000 | Masked status: STAT AND IEN. Writes do nothing. |
| 0x14 | CMD | 9 | RW, clears itself | 0x000 | Commands. |
| 0x18 | PSC | 16 | RW | 0x0000 | Prescaler value. |
| 0x1C | ARR | 32 | RW | 0xFFFFFFFF | Period. |
| 0x20 | CNT | 32 | RW | 0x00000000 | The counter. |
| 0x24 | RCR | 16 | RW (bits 7:0), R (bits 15:8) | 0x0000 | Repetition value and repetition counter. |
| 0x28 | BRK | 18 | RW (bits 15:0), R (bits 17:16) | 0x10000 | Output protection, reference clear input and write lock. |
| 0x2C | FDIV | 8 | RW | 0x00 | Sample divider of the capture pin filters. |
| 0x30, 0x34, 0x38, 0x3C | CHCFG0 to CHCFG3 | 27 | RW (bits 19:0), R (bits 26:24) | 0x0000000 | Channel n configuration and status, at 0x30 + 4n. |
| 0x40, 0x44, 0x48, 0x4C | CCR0 to CCR3 | 32 | RW in compare mode, R in capture mode | 0x00000000 | Channel n compare value / oldest unread captured value, at 0x40 + 4n. |
| 0x50 to 0xFC | (none) | | | | Read value 0, writes do nothing. |

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | EN | Counter enable (see "Clock events, prescaler and count ticks"). |
| 1 | DIR | Counting direction: 0 = up, 1 = down. |
| 3:2 | CMS | Counting mode select: see the definition of center-aligned counting below, rule 2 of DIR, and "Channel flag" in "Compare channels". |
| 4 | OPM | One-pulse mode (rule 2 of EN). |
| 5 | ARPE | Period preload enable (see "Counter"). |
| 6 | UDIS | Update disable (see "Update events and shadow registers"). |
| 7 | URS | Update request source (see UF in "Flags and interrupt"). |
| 8 | CCPC | Output control preload enable (see "COM events and output control"). |
| 10:9 | CCUS | COM source select (see "COM events and output control"). |
| 11 | COMP | Read only: a COM event is pending (see "COM events and output control"). Written bits are ignored. |
| 31:12 | | Reserved: read 0, writes ignored. |

A write to CTRL stores PWDATA[10:2] in CCUS, CCPC, URS, UDIS, ARPE, OPM and CMS. EN and DIR have their own rules. `SM` is the slave mode in effect (see "SMCR").

**EN.** On each edge, first rule that applies:
1. On a trigger while `SM` = 011 or 100 (see "Slave modes"), EN sets.
2. On a counter update event while OPM = 1, EN clears.
3. On a write to CTRL, EN takes PWDATA[0].
4. Otherwise EN holds.

**DIR.** On each edge, first rule that applies:
1. While `SM` = 110: on a clock event DIR takes `QD` (see "Slave modes"); otherwise DIR holds.
2. While CMS is not 00: on a forced update DIR clears; otherwise on a limit tick DIR inverts; otherwise DIR holds.
3. Otherwise: on a write to CTRL DIR takes PWDATA[1]; otherwise DIR holds.

Counting is **center-aligned** while CMS is not 00 and `SM` is not 110. In every other case it is **edge-aligned**.

### SMCR (0x04)

| Bits | Name | Meaning |
|---|---|---|
| 2:0 | SMS | Slave mode (see "Slave modes"). |
| 3 | HALL | Hall-sensor input for channel 0 (see "Channel input and transition detection"). |
| 5:4 | TSEL | Number of the trigger channel. |
| 6 | SMPE | Slave mode preload enable. |
| 7 | | Reserved: reads 0, writes ignored. |
| 9:8 | TPSC | Trigger prescaler select (see "Slave modes"). |
| 31:10 | | Reserved: read 0, writes ignored. |

A write to SMCR stores all listed fields.

One 3-bit item without an address: the **slave mode shadow** `SMSS` (reset 000). On every edge where SMPE = 0, and on every update event, `SMSS` takes SMS; otherwise it holds. The **slave mode in effect** is `SM` = SMS if SMPE = 0, and `SM` = `SMSS` if SMPE = 1. Every rule of this document that depends on the slave mode uses `SM`.

### STAT (0x08), IEN (0x0C), MIS (0x10)

| Bits | Name | Meaning |
|---|---|---|
| 0 | UF | Update flag. |
| 1 | TF | Trigger flag. |
| 2 | BF | Break flag. |
| 3 | EF | Encoder error flag. |
| 7:4 | CCF3 to CCF0 | Channel flag of channel n at bit 4 + n: a compare match or a capture happened. |
| 11:8 | OVF3 to OVF0 | Overcapture flag of channel n at bit 8 + n. |
| 12 | COMF | COM flag. |
| 13 | DIRF | Direction change flag. |
| 31:14 | | Reserved: read 0, writes ignored. |

A write to STAT clears flags (see "Flags and interrupt"); it never sets one. A write to IEN stores PWDATA[13:0]. MIS reads as STAT AND IEN, bit by bit.

### CMD (0x14)

| Bits | Name | Command |
|---|---|---|
| 0 | UG | Software update (see "Update events and shadow registers"). |
| 1 | TG | Software trigger (see "Slave modes"). |
| 2 | BG | Software break (see "Output protection"). |
| 3 | OEN | Output re-arm (see "Output protection"). |
| 7:4 | CCG3 to CCG0 | Software event on channel n, at bit 4 + n (see "Compare channels" and "Capture channels"). |
| 8 | COMG | Software COM event (see "COM events and output control"). |
| 31:9 | | Reserved: read 0, writes ignored. |

CMD is a 9-bit register (reset 0x000). On a write to CMD it takes PWDATA[8:0]. On every edge that is not a write to CMD it becomes 0x000. A command **is active** on an edge when its CMD bit is 1 before that edge. Commands have no other effect than the ones the rules of this document give to an active command.

### PSC (0x18), ARR (0x1C), CNT (0x20), RCR (0x24), FDIV (0x2C)

A write to PSC stores PWDATA[15:0]. A write to ARR stores PWDATA[31:0]. A write to CNT loads the counter (see "Counter"). A write to FDIV stores PWDATA[7:0].

RCR: bits 7:0 are the repetition value RCR; a write stores PWDATA[7:0] there. Bits 15:8 read the repetition counter `REP` (see "Repetition counter"); a write does not change `REP`.

### BRK (0x28)

| Bits | Name | Meaning |
|---|---|---|
| 0 | BKE | Break input enable. |
| 1 | BKP | Active level of the break input. |
| 3:2 | BKSEL | Number of the pin used as the break input. |
| 4 | AOE | Automatic output enable. |
| 5 | BKH | Halt the counter while the outputs are in the safe state. |
| 7:6 | CLSEL | Number of the pin used as the reference clear input (see "Compare channels"). |
| 11:8 | OIS3 to OIS0 | Safe level of `pwm_o[n]`, at bit 8 + n. |
| 12 | CLP | Active level of the reference clear input. |
| 13 | OSYN | Synchronized re-arm: the re-arm command waits for an update event. |
| 15:14 | LOCK | Write lock level. |
| 16 | SAFE | Read only: the outputs are in the safe state. Written bits are ignored. |
| 17 | RARM | Read only: a re-arm is pending. Written bits are ignored. |
| 31:18 | | Reserved: read 0, writes ignored. |

**Write lock.** A write does not change a protected field; the fields of the same register that are not protected are stored as usual.

| LOCK | Protected fields |
|---|---|
| 00 | None. |
| 01 | Bits 15:0 of BRK. |
| 10 | Bits 15:0 of BRK; POL and CLE of every CHCFGn. |
| 11 | Bits 15:0 of BRK; POL, CLE, PLE, OCM, BM and OCX of every CHCFGn. |

A write to BRK while LOCK = 00 stores PWDATA[15:0] in the fields of bits 15:0.

### CHCFGn (0x30 + 4n)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCE | Channel enable: the output pin in compare mode (see "Output pins"), captures in capture mode (see "Capture channels"). |
| 1 | CCS | Channel function: 0 = compare / PWM, 1 = capture. |
| 2 | POL | Output polarity (see "Output pins"). |
| 3 | PLE | Compare preload enable (see "Compare channels"). |
| 6:4 | OCM | Output mode (see "Compare channels"). |
| 7 | CLE | Reference clear enable (see "Compare channels"). |
| 9:8 | EDGE | Input transition select: 00 = rising, 01 = falling, 10 and 11 = both. |
| 10 | XSEL | Input select: 0 = the channel's own input, 1 = the paired channel's pin. |
| 11 | BM | Buffer mode: circular compare buffer in compare mode (see "Compare channels"), overwrite on overcapture in capture mode (see "Capture channels"). |
| 13:12 | ICPSC | Capture event prescaler select (see "Capture channels"). |
| 15:14 | OCX | Output extension: 00 = none, 01 = combined OR, 10 = combined AND, 11 = asymmetric PWM (see "Compare channels"). |
| 19:16 | FILT | Filter length of pin `cap_i[n]` (see "Capture pin filter"). |
| 23:20 | | Reserved: read 0, writes ignored. |
| 25:24 | CLV | Read only: the capture level `CLVn` (see "Capture channels"). Written bits are ignored. |
| 26 | CLR | Read only: the reference clear latch `CLRn` (see "Compare channels"). Written bits are ignored. |
| 31:27 | | Reserved: read 0, writes ignored. |

A write to CHCFGn stores the fields in bits 19:0, except those that the write lock protects.

## Capture pin filter

The four pins share one sample divider: an 8-bit counter `FDC` without an address (reset 0).

- An edge is a **filter tick** when, before the edge, `FDC` = FDIV.
- On every edge, `FDC` becomes 0 if the edge is a filter tick; otherwise it becomes `FDC` + 1, and 255 is followed by 0.

Each pin `cap_i[n]` has its own synchronizer and filter. Items without an address, per pin: two synchronizer bits `SAn` and `SBn` (reset 0), the **filtered level** `FLTn` (1 bit, reset 0) and the **filter counter** `FCNTn` (4 bits, reset 0).

On every edge, `SAn` takes `cap_i[n]`, and `SBn` takes `SAn`.

On every filter tick (FILT is the field of CHCFGn):
- If `SBn` = `FLTn`: `FCNTn` becomes 0.
- Otherwise, if `FCNTn` >= FILT: `FLTn` takes `SBn`, and `FCNTn` becomes 0.
- Otherwise `FCNTn` becomes `FCNTn` + 1.

On an edge that is not a filter tick, `FLTn` and `FCNTn` hold.

## Channel input and transition detection

Every channel has an own input, a selected input and a transition detector. One bit per channel without an address: the **previous input** `PREVn` (reset 0).

- The **own input** `INn` of channels 1, 2 and 3 is `FLTn`. The own input of channel 0 is `IN0` = `FLT0` if HALL = 0, and `IN0` = `FLT0` XOR `FLT1` XOR `FLT2` if HALL = 1.
- The **selected input** `SELn` = `INn` if XSEL = 0. If XSEL = 1 it is the filtered level of the paired channel's pin: `FLT1` for channel 0, `FLT0` for channel 1, `FLT3` for channel 2, `FLT2` for channel 3. `INn` and `SELn` are combinational: they follow HALL, XSEL and the filtered levels without delay.
- On every edge, `PREVn` takes `SELn`.
- An edge **sees a rising transition** on channel n if, before the edge, `SELn` = 1 and `PREVn` = 0, and **sees a falling transition** if `SELn` = 0 and `PREVn` = 1. It **sees a transition** if it sees either of the two.
- An edge **sees a selected transition** on channel n if it sees a rising transition with EDGE = 00, a falling transition with EDGE = 01, or either of the two with EDGE = 10 or 11.

## Slave modes

The **trigger channel** is channel TSEL, written t. The slave-mode controller uses its selected input `SELt`, its transition detector and its EDGE field.

| `SM` | Mode | Effect |
|---|---|---|
| 000 | Off | None. |
| 001 | Reset | Every trigger is a forced update (see "Update events and shadow registers"). |
| 010 | Gated | Clock events happen only while the gate is active. |
| 011 | Start | Every trigger sets EN (rule 1 of EN). |
| 100 | Reset and start | Every trigger is a forced update and sets EN. |
| 101 | External clock | Only triggers are clock events. |
| 110 | Encoder | Only quadrature steps are clock events, and DIR follows them (rule 1 of DIR). |
| 111 | Reserved | Same as 000. |

The codes 001, 011, 100 and 101 are the **trigger modes**.

**Trigger prescaler.** One 3-bit item without an address: the **trigger event counter** `TEVC` (reset 0). Let `TM` = 0, 1, 3, 7 for TPSC = 00, 01, 10, 11. `TEVC`, on each edge, first rule that applies:
1. If `SM` is not a trigger mode, `TEVC` becomes 0.
2. If the edge sees a selected transition on the trigger channel: `TEVC` becomes 0 if `TEVC` >= `TM`, otherwise `TEVC` + 1.
3. Otherwise `TEVC` holds.

**Trigger.** A trigger is an edge on which `SM` is a trigger mode and either
- the edge sees a selected transition on the trigger channel and `TEVC` >= `TM`, or
- the command TG is active.

Every trigger sets TF.

**Gate.** The gate is **active** when `SELt` = 1 and bit 0 of the trigger channel's EDGE field is 0, or when `SELt` = 0 and that bit is 1. While `SM` = 010, TF sets on every edge that sees a transition on the trigger channel.

**Encoder.** Phase A is `SEL0` and phase B is `SEL1`. A **quadrature step** is an edge that sees a transition on channel 0 or on channel 1, but not on both. Its direction `QD` (0 = up, 1 = down) is computed from `SEL0` and `SEL1` before that edge:
- for a step on channel 0: `QD` = 1 if `SEL0` = `SEL1`, otherwise 0;
- for a step on channel 1: `QD` = 0 if `SEL0` = `SEL1`, otherwise 1.

While `SM` = 110, EF sets on every edge that sees a transition on both channel 0 and channel 1.

## Clock events, prescaler and count ticks

The counter is **halted** while SAFE = 1 and BKH = 1 (see "Output protection").

An edge is a **clock event** when, before the edge, EN = 1, the counter is not halted, and the condition for the slave mode holds:

| `SM` | Additional condition |
|---|---|
| 010 | the gate is active |
| 101 | the edge is a trigger |
| 110 | the edge is a quadrature step |
| 000, 001, 011, 100, 111 | none |

Two 16-bit items without an address: the **active prescaler** `PDIV` (reset 0) and the **prescaler counter** `PCNT` (reset 0).

- An edge is a **count tick** when it is a clock event and, before the edge, `PCNT` = `PDIV`.
- `PCNT`, on each edge, first rule that applies:
  1. On a forced update, `PCNT` becomes 0.
  2. On a clock event, `PCNT` becomes 0 if `PCNT` = `PDIV`, otherwise `PCNT` + 1.
  3. Otherwise `PCNT` holds.
- `PDIV` takes PSC on every update event and holds otherwise.

## Counter

One 32-bit item without an address: the **period shadow** `ARRS` (reset 0xFFFFFFFF). On every edge where ARPE = 0, and on every update event, `ARRS` takes ARR; otherwise it holds. Three values are derived for each edge:

- the **active period** `P` = ARR if ARPE = 0, `ARRS` if ARPE = 1;
- the **reload value** `RL` = ARR if ARPE = 0 or the edge is an update event, `ARRS` otherwise;
- the **count direction** `D` = `QD` if `SM` = 110, DIR otherwise (0 = up, 1 = down).

A **limit tick** is a count tick on which, before the edge, the counter is at the limit of the count direction: CNT >= `P` if `D` = 0, or CNT = 0 if `D` = 1.

CNT, on each edge, first rule that applies:
1. On a write to CNT, CNT takes PWDATA.
2. On a forced update, CNT becomes `RL` if counting is edge-aligned and DIR = 1, otherwise 0.
3. On a count tick, CNT changes as in the table below.
4. Otherwise CNT holds.

| Counting | On a count tick that is not a limit tick | On a limit tick |
|---|---|---|
| Edge-aligned, `D` = 0 | CNT + 1 | 0 |
| Edge-aligned, `D` = 1 | CNT − 1 | `RL` |
| Center-aligned, `D` = 0 | CNT + 1 | CNT − 1, or 0 if CNT = 0 |
| Center-aligned, `D` = 1 | CNT − 1 | 1, or 0 if `P` = 0 |

## Repetition counter

One 8-bit item, readable as RCR[15:8]: the **repetition counter** `REP` (reset 0). On each edge, first rule that applies:
1. On a forced update while UDIS = 0, `REP` takes RCR.
2. On a limit tick, `REP` takes RCR if `REP` = 0, otherwise `REP` − 1.
3. Otherwise `REP` holds.

## Update events and shadow registers

- A **counter update event** is a limit tick on which, before the edge, `REP` = 0 and UDIS = 0.
- A **software update** is an edge on which the command UG is active.
- A **forced update** is a software update, or a trigger while `SM` = 001 or 100.
- An **update event** is a counter update event, or a forced update while UDIS = 0.

The items loaded at an update event are `PDIV` (see "Clock events, prescaler and count ticks"), `ARRS` (see "Counter"), `SMSS` (see "SMCR") and every `CCRSn` (see "Compare channels"). The other effects of these four events are given with the registers and items they change.

## COM events and output control

One bit, readable as CTRL[11]: the **pending COM** `COMP` (reset 0). On each edge, first rule that applies:
1. If CCUS is not 11, `COMP` clears.
2. On a trigger, `COMP` sets.
3. On an update event, `COMP` clears.
4. Otherwise `COMP` holds.

A **COM event** is an edge on which the command COMG is active, or on which the condition selected by CCUS holds:

| CCUS | Condition |
|---|---|
| 00 | none |
| 01 | the edge is a trigger |
| 10 | the edge is an update event |
| 11 | the edge is an update event and, before the edge, `COMP` = 1 |

Every COM event sets COMF.

The **output control fields** of channel n are CCE, POL, OCM and OCX of CHCFGn. Each has an active copy without an address: `CCEAn` (1 bit), `POLAn` (1 bit), `OCMAn` (3 bits) and `OCXAn` (2 bits), all reset 0. On every edge where CCPC = 0, and on every COM event, the four copies take the four fields; otherwise they hold.

The **output control in effect**, written `eCCE`, `ePOL`, `eOCM` and `eOCX`, is the four fields if CCPC = 0, and the four active copies if CCPC = 1.

## Compare channels

Channel n is a compare channel while CHCFGn.CCS = 0. Items per channel without an address: the **compare shadow** `CCRSn` (32 bits, reset 0), the **output reference** `REFn` (1 bit, reset 0) and the **reference clear latch** `CLRn` (1 bit, reset 0, readable as CHCFGn[26]).

**Compare value.** On every edge where PLE = 0, and on every update event, `CCRSn` takes CCRn; otherwise it holds. The **compare value** is `Cn` = CCRn if PLE = 0, `CCRSn` if PLE = 1.

CCRn, on each edge while CCS = 0, first rule that applies:
1. On a write to CCRn, CCRn takes PWDATA[31:0].
2. On an update event while BM = 1 and PLE = 1, CCRn takes `CCRSn`.
3. Otherwise CCRn holds.

A **compare match** of channel n is a count tick on which, before the edge, CNT = `Cn` and CCS = 0.

**Output reference.** On each edge:
- if CCS = 1, `REFn` holds;
- otherwise it follows `eOCM`:

| `eOCM` | Name | `REFn` on each edge |
|---|---|---|
| 000 | Frozen | holds |
| 001 | Set on match | sets on a compare match, otherwise holds |
| 010 | Clear on match | clears on a compare match, otherwise holds |
| 011 | Toggle on match | inverts on a compare match, otherwise holds |
| 100 | Force inactive | becomes 0 |
| 101 | Force active | becomes 1 |
| 110 | PWM 1 | becomes 1 if CNT < `Vn`, or if CNT = `Vn` and DIR = 1; otherwise becomes 0 |
| 111 | PWM 2 | becomes 0 if CNT < `Vn`, or if CNT = `Vn` and DIR = 1; otherwise becomes 1 |

The **PWM compare value** is `Vn` = `Cp`, the compare value of the paired channel, if `eOCX` = 11 and DIR = 1; otherwise `Vn` = `Cn`.

**Channel flag.** On a compare match, CCFn sets if CMS allows it:

| CMS | CCFn sets on |
|---|---|
| 00 | every compare match |
| 01 | compare matches on which `D` = 1 |
| 10 | compare matches on which `D` = 0 |
| 11 | every compare match |

**Software event.** CCFn sets on an edge on which the command CCGn is active and CCS = 0.

**Reference clear.** The **clear input** is the filtered level `FLTc` of pin c = CLSEL; it is **active** when `FLTc` = CLP. `CLRn`, on each edge, first rule that applies:
1. If CLE = 1 and the clear input is active, `CLRn` sets.
2. On an update event, `CLRn` clears.
3. Otherwise `CLRn` holds.

The **masked reference** is `MREFn` = `REFn` AND NOT `CLRn`.

**Channel output.** `OUTn` follows `eOCX`:

| `eOCX` | `OUTn` |
|---|---|
| 00 | `MREFn` |
| 01 | `MREFn` OR `MREFp` |
| 10 | `MREFn` AND `MREFp` |
| 11 | `MREFn` |

## Capture channels

Channel n is a capture channel while CHCFGn.CCS = 1. Items per channel without an address: the **event counter** `EVCn` (3 bits, reset 0), the **second capture entry** `CAPBn` (32 bits, reset 0) and the **capture level** `CLVn` (2 bits, reset 0, readable as CHCFGn[25:24]).

**Capture events.**
- Let `M` = 0, 1, 3, 7 for ICPSC = 00, 01, 10, 11. `EVCn`, on each edge, first rule that applies:
  1. If CCS = 0 or CCE = 0, `EVCn` becomes 0.
  2. If the edge sees a selected transition on channel n: `EVCn` becomes 0 if `EVCn` >= `M`, otherwise `EVCn` + 1.
  3. Otherwise `EVCn` holds.
- A **capture event** of channel n is an edge on which CCS = 1 and CCE = 1 and either
  - the edge sees a selected transition on channel n and `EVCn` >= `M`, or
  - the command CCGn is active.

**Capture buffer.** The channel keeps up to two captured values that have not been read: CCRn is the older one, `CAPBn` the newer one, and `CLVn` (0, 1 or 2) is their number.
- A **pop** of channel n is a read of CCRn on an edge where CCS = 1, CCE = 1 and `CLVn` is not 0.
- For each edge let `L` = `CLVn` − 1 if the edge is a pop, and `L` = `CLVn` otherwise. A capture event is **stored** if `L` is 0 or 1, and is an **overcapture** if `L` = 2.
- On a pop on which `CLVn` = 2, CCRn takes `CAPBn`.
- On a stored capture event, CNT is written to CCRn if `L` = 0, and to `CAPBn` if `L` = 1.
- On an overcapture, CNT is written to `CAPBn` if BM = 1, and nothing is written if BM = 0.
- `CLVn`, on each edge: if CCS = 0 or CCE = 0 it becomes 0; otherwise it becomes `L` + 1 on a stored capture event and `L` on any other edge.
- While CCS = 1, CCRn changes in no other way. `CAPBn` changes in no other way at all.
- Every capture event sets CCFn. An overcapture also sets OVFn.

## Output protection

Two bits, readable as BRK[17:16]: the **safe state** `SAFE` (reset 1) and the **pending re-arm** `RARM` (reset 0).

- The **break input** is the filtered level `FLTk` of pin k = BKSEL.
- A **break request** is an edge on which, before the edge, BKE = 1 and `FLTk` = BKP; or an edge on which the command BG is active.
- `SAFE`, on each edge, first rule that applies:
  1. On a break request, `SAFE` sets.
  2. On an update event while AOE = 1 or `RARM` = 1, `SAFE` clears.
  3. On an edge on which the command OEN is active while OSYN = 0, `SAFE` clears.
  4. Otherwise `SAFE` holds.
- `RARM`, on each edge, first rule that applies:
  1. On a break request, `RARM` clears.
  2. On an edge on which the command OEN is active while OSYN = 1, `RARM` sets.
  3. On an update event, `RARM` clears.
  4. Otherwise `RARM` holds.
- Every break request sets BF.

## Output pins

`pwm_o[n]` is a register (reset 0). On every edge it takes:
- 0 if `eCCE` = 0 or CCS = 1;
- otherwise OISn if `SAFE` = 1;
- otherwise `OUTn` XOR `ePOL`.

## Flags and interrupt

Each bit of STAT is a sticky flag (reset 0). On each edge, for each flag: if its set condition holds, it sets; otherwise, if its clear condition holds, it clears; otherwise it holds.

| Flag | Set condition | Clear condition |
|---|---|---|
| UF | a counter update event; or a forced update while UDIS = 0 and URS = 0 | a write to STAT with PWDATA[0] = 1 |
| TF | a trigger; or, while `SM` = 010, an edge that sees a transition on the trigger channel | a write to STAT with PWDATA[1] = 1 |
| BF | a break request | a write to STAT with PWDATA[2] = 1 |
| EF | while `SM` = 110, an edge that sees a transition on both channel 0 and channel 1 | a write to STAT with PWDATA[3] = 1 |
| CCFn | a capture event of channel n; or a compare match of channel n that CMS allows; or an edge on which the command CCGn is active and CCS = 0 | a write to STAT with PWDATA[4 + n] = 1; or a read of CCRn while CCS = 1 and `CLVn` is not 2 |
| OVFn | an overcapture of channel n | a write to STAT with PWDATA[8 + n] = 1 |
| COMF | a COM event (see "COM events and output control") | a write to STAT with PWDATA[12] = 1 |
| DIRF | an edge on which rule 1 or rule 2 of DIR is the rule that applies and DIR changes its value | a write to STAT with PWDATA[13] = 1 |

`IRQ` is a register (reset 0). On every edge it becomes 1 if any bit of MIS (STAT AND IEN) is 1 before the edge, otherwise 0.

## Reset

While PRESETn = 0, and from the moment it falls, every register holds its reset value, and writes, reads, commands, ticks and pin activity have no effect: CTRL (with `COMP`), SMCR, STAT, IEN, CMD, PSC, CNT, RCR (with `REP`), FDIV, CHCFG0 to CHCFG3 (with `CLVn` and `CLRn`) and CCR0 to CCR3 are 0; ARR is 0xFFFFFFFF; BRK is 0x00010000 (`SAFE` = 1, `RARM` = 0, all fields 0); `PDIV`, `PCNT`, `TEVC`, `FDC`, `SMSS`, and every `CCRSn`, `REFn`, `CCEAn`, `POLAn`, `OCMAn`, `OCXAn`, `SAn`, `SBn`, `FLTn`, `FCNTn`, `PREVn`, `EVCn` and `CAPBn` are 0; `ARRS` is 0xFFFFFFFF. The outputs are then `pwm_o` = 0000, `IRQ` = 0, PREADY = 1 and PRDATA = 0x00000000. The first edge with PRESETn = 1 is an ordinary edge that starts from these values.
