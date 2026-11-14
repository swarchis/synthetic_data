# gen_timer: general-purpose 32-bit timer with capture and compare/PWM channels, APB interface

A microcontroller-style general-purpose timer. A 16-bit prescaler divides PCLK into count ticks for a 32-bit counter that counts up, down, or up and down (center-aligned), and can stop itself after one period (one-pulse mode). Four channels each work either as an output compare / PWM channel that drives `pwm_o[n]`, or as an input capture channel that copies the counter into a register when a rising or falling transition arrives on a filtered `cap_i` pin. An input transition can also start the counter or re-initialize it (trigger). The prescaler, the period and the compare values have shadow registers that are loaded at update events (counter overflow / underflow, a software command, or a trigger). Sticky flags record updates, triggers, compare matches, captures and overcaptures; they are cleared by writing 1 and drive `IRQ` through interrupt enables. Software controls the block through an APB3 slave port.

The file `gen_r3_fable.v` contains these modules: `gen_timer` (top: APB decode and control registers), `gen_timer_presc` (prescaler), `gen_timer_count` (counter), `gen_timer_sync` and `gen_timer_filter` (capture pin synchronizer and filter), `gen_timer_chan` (one channel, used four times) and `gen_timer_flags` (flags and interrupt). Tests use only the top-level ports. The design is original work written for this benchmark.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Everything is clocked on its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [7:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Capture pins. Bit n is the pin of channel n. |
| pwm_o | out | 4 | Compare / PWM outputs. Bit n belongs to channel n. |
| IRQ | out | 1 | Interrupt request (a register, see "Flags and interrupt"). |

There is no PSLVERR, PSTRB or PPROT. Channels are numbered n = 0 to 3.

## Terms and timing conventions

- An **edge** is a rising edge of PCLK. A **cycle** is the time from one edge to the next. Every register in the block changes only at an edge, or asynchronously at reset.
- **Before and after.** In every rule of the form "on an edge where *condition*, *register* becomes *value*", the condition and the value are computed from what the registers, the input pins and the APB signals hold just before that edge, and the register shows its new value just after that edge. All rules that apply on one edge use the same before-the-edge values: no rule sees the result of another rule from the same edge. Where rules for one register are numbered "first rule that applies", the numbering decides only that register's new value; every other effect of the same events still happens.
- **A write to R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 1 and PADDR[7:2] selecting register R. **A read of R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 0 and PADDR[7:2] selecting R. Every such edge counts, also when PENABLE stays 1 for several cycles.
- A change of level on a capture input is called a **transition** (rising or falling), never an edge.
- "Sets" means becomes 1, "clears" means becomes 0, "holds" means keeps its value.
- All comparisons are unsigned.
- Several rules use state that has no register address (shadow registers, the prescaler counter, filter state). Each such item is given a name where it is defined, with its width and reset value.

## APB writes and reads

- **Address decoding.** PADDR[7:2] selects the register. PADDR[31:8] and PADDR[1:0] are ignored, so every register is also reached at any address with the same bits [7:2].
- **Writes.** On a write, the selected register takes the bits of PWDATA listed for it; all other bits of PWDATA are ignored. A write to MIS, or to an offset from 0x40 to 0xFC, does nothing. A write to CCRn does nothing while channel n is a capture channel. Other special cases (STAT, CMD, the EN and DIR bits of CTRL) are described with the register. There is no error response.
- **Reads.** PRDATA is combinational. In every cycle it shows the current value of the register selected by PADDR[7:2], whatever PSEL, PENABLE and PWRITE are. Bits above a register's width and bits marked reserved read 0. CMD and the offsets 0x40 to 0xFC read 0x00000000.
- **Read side effect.** Only one register has one: a read of CCRn while channel n is a capture channel clears that channel's flag (see "Flags and interrupt"). It happens only on a read as defined above, not merely because PADDR points at CCRn.
- PREADY is always 1: every transfer completes in its first access cycle.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 12 | RW | 0x000 | Counter and trigger control. |
| 0x04 | STAT | 12 | R, write 1 to clear | 0x000 | Status flags. |
| 0x08 | IEN | 12 | RW | 0x000 | Interrupt enables, same bit positions as STAT. |
| 0x0C | MIS | 12 | R | 0x000 | Masked status: STAT AND IEN. Writes do nothing. |
| 0x10 | CMD | 8 | W | reads 0 | Commands. Nothing is stored. |
| 0x14 | PSC | 16 | RW | 0x0000 | Prescaler value (takes effect at an update event). |
| 0x18 | ARR | 32 | RW | 0xFFFFFFFF | Period. |
| 0x1C | CNT | 32 | RW | 0x00000000 | The counter. |
| 0x20, 0x24, 0x28, 0x2C | CHCFG0 to CHCFG3 | 20 | RW | 0x00000 | Channel n configuration, at 0x20 + 4n. |
| 0x30, 0x34, 0x38, 0x3C | CCR0 to CCR3 | 32 | RW in compare mode, R in capture mode | 0x00000000 | Channel n compare value / captured value, at 0x30 + 4n. |
| 0x40 to 0xFC | (none) | | | | Read 0, writes do nothing. |

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | EN | Counter enable. 1 = the prescaler and the counter run. |
| 1 | DIR | Counting direction: 0 = up, 1 = down. |
| 3:2 | CMS | Counting mode. 00 = edge-aligned (the counter counts in the direction given by DIR and restarts at the limit). 01, 10, 11 = center-aligned (the counter counts up, then down, and DIR follows it). The three center-aligned codes count identically; they differ only in which compare matches set a channel flag (see "Compare channels"). |
| 4 | OPM | One-pulse mode. |
| 5 | ARPE | Period preload enable: 0 = the counter uses ARR directly, 1 = it uses the period shadow. |
| 6 | UDIS | Update disable: 1 = no update events are produced. |
| 7 | URS | Update request source: 1 = a forced update does not set UF. |
| 8 | TSTART | Trigger start: a trigger sets EN. |
| 9 | TRESET | Trigger reset: a trigger is a forced update. |
| 11:10 | TSEL | Number of the channel whose input is the trigger input. |
| 31:12 | | Reserved: read 0, writes ignored. |

A write to CTRL stores PWDATA[11:2] in TSEL, TRESET, TSTART, URS, UDIS, ARPE, OPM and CMS. EN and DIR have their own rules.

**EN.** On each edge, first rule that applies:
1. On a trigger with TSTART = 1 (see "Trigger"), EN sets.
2. On a counter update event with OPM = 1 (see "One-pulse mode"), EN clears.
3. On a write to CTRL, EN takes PWDATA[0].
4. Otherwise EN holds.

**DIR.** On each edge, first rule that applies (CMS is the value before the edge):
1. If CMS is not 00, on a forced update (see "Update events and shadow registers") DIR clears.
2. If CMS is not 00, on a limit tick (see "Counter") DIR inverts.
3. If CMS is not 00, DIR holds; a write to CTRL does not change DIR, even if the same write changes CMS to 00.
4. If CMS = 00, a write to CTRL makes DIR take PWDATA[1]; otherwise DIR holds.

### STAT (0x04), IEN (0x08), MIS (0x0C)

| Bits | Name | Meaning |
|---|---|---|
| 0 | UF | Update flag. |
| 1 | TF | Trigger flag. |
| 3:2 | | Reserved: read 0, writes ignored. |
| 7:4 | CCF3 to CCF0 | Channel flag of channel n at bit 4 + n: a compare match or a capture happened. |
| 11:8 | OVF3 to OVF0 | Overcapture flag of channel n at bit 8 + n. |
| 31:12 | | Reserved: read 0, writes ignored. |

A write to STAT clears flags (see "Flags and interrupt"); it never sets one. A write to IEN stores PWDATA bits 1:0, 7:4 and 11:8. MIS reads as STAT AND IEN, bit by bit.

### CMD (0x10)

| Bits | Name | Meaning when written with 1 |
|---|---|---|
| 0 | UG | Software update (see "Update events and shadow registers"). |
| 7:4 | CCG3 to CCG0 | Software event on channel n, at bit 4 + n (see "Compare channels" and "Capture channels"). |

Bits written with 0, and bits 3:1 and 31:8, do nothing. All bits written with 1 in one write act on that same edge. CMD always reads 0.

### PSC (0x14), ARR (0x18), CNT (0x1C)

A write to PSC stores PWDATA[15:0]; PSC reads back zero-extended. A write to ARR stores PWDATA[31:0]. A write to CNT loads the counter (see "Counter").

### CHCFGn (0x20 + 4n)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCE | Channel enable. Compare mode: enables the output pin. Capture mode: enables captures. |
| 1 | CCS | Channel function: 0 = compare / PWM, 1 = capture. |
| 2 | POL | Output polarity (compare mode): 1 inverts the pin. No effect in capture mode. |
| 3 | PLE | Compare preload enable: 0 = the channel compares against CCRn directly, 1 = against the compare shadow. |
| 6:4 | OCM | Output mode (compare mode), see "Compare channels". |
| 7 | | Reserved: reads 0, writes ignored. |
| 9:8 | EDGE | Input transition select: 00 = rising, 01 = falling, 10 and 11 = both. |
| 10 | XSEL | Input select: 0 = this channel's own pin, 1 = the paired channel's pin. Channels 0 and 1 are a pair; channels 2 and 3 are a pair. |
| 11 | | Reserved: reads 0, writes ignored. |
| 13:12 | ICPSC | Capture event prescaler: capture on every 1st (00), 2nd (01), 4th (10) or 8th (11) selected transition. |
| 15:14 | | Reserved: read 0, writes ignored. |
| 19:16 | FILT | Filter length of pin `cap_i[n]` (see "Capture pin filter"). It always belongs to pin n, whatever CCS and XSEL say, and also when another channel selects that pin. |
| 31:20 | | Reserved: read 0, writes ignored. |

A write to CHCFGn stores all listed fields. Changing a field never clears CCRn, the flags, or any of the unaddressed state described below, except where a rule says so.

## Prescaler and count ticks

Two 16-bit items without an address: the **active prescaler** `PDIV` (reset 0) and the **prescaler counter** `PCNT` (reset 0).

- An edge is a **count tick** when, before the edge, EN = 1 and `PCNT` = `PDIV`.
- `PCNT`, on each edge, first rule that applies:
  1. On a forced update, `PCNT` becomes 0.
  2. If EN = 1: `PCNT` becomes 0 if `PCNT` = `PDIV`, otherwise `PCNT` + 1.
  3. Otherwise (EN = 0) `PCNT` holds.
- `PDIV` takes PSC on every update event and holds otherwise. A write to PSC alone never changes `PDIV`.

So while EN stays 1, `PDIV` stays N and no forced update occurs, count ticks are N + 1 cycles apart; with N = 0 every edge with EN = 1 is a count tick.

## Counter

One 32-bit item without an address: the **period shadow** `ARRS` (reset 0xFFFFFFFF). Its loading is described in "Update events and shadow registers". Two values are derived from it:

- the **active period** `P` = ARR if ARPE = 0, `ARRS` if ARPE = 1;
- the **reload value** `RL` = `ARRS` if ARPE = 1 and UDIS = 1, otherwise ARR.

A **limit tick** is a count tick on which, before the edge, the counter is at the limit of its direction: CNT >= `P` if DIR = 0, or CNT = 0 if DIR = 1. This definition is the same in all counting modes.

CNT, on each edge, first rule that applies:
1. On a write to CNT, CNT takes PWDATA.
2. On a forced update, CNT becomes `RL` if CMS = 00 and DIR = 1, otherwise 0.
3. On a count tick, CNT changes as in the table below.
4. Otherwise CNT holds.

| Mode | On a count tick that is not a limit tick | On a limit tick |
|---|---|---|
| Edge-aligned up (CMS = 00, DIR = 0) | CNT + 1 | 0 |
| Edge-aligned down (CMS = 00, DIR = 1) | CNT − 1 | `RL` |
| Center-aligned, counting up (CMS not 00, DIR = 0) | CNT + 1 | CNT − 1, or 0 if CNT = 0 |
| Center-aligned, counting down (CMS not 00, DIR = 1) | CNT − 1 | 1, or 0 if `P` = 0 |

In center-aligned mode a limit tick also inverts DIR (see CTRL). In edge-aligned mode DIR changes only by a write to CTRL.

A count tick, and whether it is a limit tick, are decided by the values before the edge only. A count tick on which rule 1 or 2 decides the new CNT is still a count tick, and still a limit tick if the limit condition held, with all the other effects described in this document (DIR, update event, flags, one-pulse stop, compare matches).

## Update events and shadow registers

- A **counter update event** is a limit tick on which UDIS = 0.
- A **software update** is a write to CMD with PWDATA[0] = 1.
- A **forced update** is a software update, or a trigger on which TRESET = 1 (see "Trigger"). The two act identically.
- An **update event** is a counter update event, or a forced update on which UDIS = 0.

On every **update event**:
- `PDIV` takes PSC;
- `ARRS` takes ARR;
- every channel's compare shadow `CCRSn` takes CCRn (see "Compare channels").

In addition, on every edge where ARPE = 0, `ARRS` takes ARR, and on every edge where channel n has PLE = 0, `CCRSn` takes CCRn. In all other cases the shadows hold.

On every **counter update event**: UF sets, and if OPM = 1, EN clears (unless rule 1 of EN applies).

On every **forced update**, whatever UDIS is: `PCNT` becomes 0, CNT follows rule 2 of "Counter" (a write to CNT on the same edge still wins), and in center-aligned mode DIR clears. If also UDIS = 0, it is an update event (the shadows load); and if UDIS = 0 and URS = 0, UF sets. A forced update never clears EN. It works the same with EN = 0 or 1.

With UDIS = 1 the counter still restarts or turns around on a limit tick exactly as in the table above, but that tick is not an update event: nothing is loaded, UF does not set, and EN is not cleared.

## One-pulse mode

On a counter update event with OPM = 1, EN clears. This wins over a write to CTRL on the same edge: EN is 0 after the edge whatever PWDATA[0] is, and the other CTRL fields take the written values as usual. It loses to a trigger with TSTART = 1 on the same edge: then EN is 1 after the edge. Nothing else is special in one-pulse mode: the counter takes its usual value for that limit tick, and the timer runs again when EN next becomes 1.

## Compare channels

Channel n is a compare channel while CHCFGn.CCS = 0. One 32-bit item without an address per channel: the **compare shadow** `CCRSn` (reset 0), loaded as described in "Update events and shadow registers" (the loading rules apply in both channel functions).

- A write to CCRn while CCS = 0 stores PWDATA[31:0].
- The **compare value** `Cn` = CCRn if PLE = 0, `CCRSn` if PLE = 1.
- A **compare match** of channel n is a count tick on which, before the edge, CNT = `Cn` and CCS = 0.

**Output reference.** One bit per channel without an address, `REFn` (reset 0). On each edge:
- if CCS = 1, `REFn` holds;
- otherwise it follows OCM:

| OCM | Name | `REFn` on each edge |
|---|---|---|
| 000 | Frozen | holds |
| 001 | Set on match | sets on a compare match, otherwise holds |
| 010 | Clear on match | clears on a compare match, otherwise holds |
| 011 | Toggle on match | inverts on a compare match, otherwise holds |
| 100 | Force inactive | becomes 0 |
| 101 | Force active | becomes 1 |
| 110 | PWM 1 | becomes 1 if CNT < `Cn`, otherwise 0 |
| 111 | PWM 2 | becomes 0 if CNT < `Cn`, otherwise 1 |

The rows for 100 to 111 apply on every edge, count tick or not, with EN = 0 or 1, and with CCE = 0 or 1.

**Output pin.** `pwm_o[n]` = `REFn` XOR POL when CCE = 1 and CCS = 0; otherwise `pwm_o[n]` = 0. It is combinational from these registers.

**Channel flag.** On a compare match, CCFn sets if CMS allows it:

| CMS | CCFn sets on |
|---|---|
| 00 | every compare match |
| 01 | compare matches on which DIR = 1 (counting down) |
| 10 | compare matches on which DIR = 0 (counting up) |
| 11 | every compare match |

DIR here is the value before the edge. CMS does not affect `REFn`: the output reference reacts to every compare match. CCE does not affect `REFn` or the flag.

**Software event.** A write to CMD with bit 4 + n = 1 while CCS = 0 sets CCFn (whatever CMS and CCE are) and does nothing else.

## Capture pin filter

Each pin `cap_i[n]` has its own synchronizer and filter. They run on every edge, whatever the channel configuration is. Items without an address, per pin: two synchronizer bits `SAn` and `SBn` (reset 0), the **filtered level** `FLTn` (1 bit, reset 0) and the **filter counter** `FCNTn` (4 bits, reset 0).

On each edge:
- `SAn` takes `cap_i[n]`, and `SBn` takes `SAn`.
- If `SBn` = `FLTn`: `FCNTn` becomes 0.
- Otherwise, if `FCNTn` >= FILT (of CHCFGn): `FLTn` takes `SBn`, and `FCNTn` becomes 0.
- Otherwise `FCNTn` becomes `FCNTn` + 1.

## Channel input and transition detection

Every channel has a selected input and a transition detector. They work on every edge in both channel functions and with CCE = 0 or 1; captures and the trigger use them. One bit per channel without an address: the **previous input** `PREVn` (reset 0).

- The **selected input** `SELn` = `FLTn` if XSEL = 0, or the filtered level of the paired channel's pin (`FLT1` for channel 0, `FLT0` for channel 1, `FLT3` for channel 2, `FLT2` for channel 3) if XSEL = 1. It is combinational: it follows XSEL and the filtered levels without delay.
- On every edge, `PREVn` takes `SELn`.
- An edge **sees a rising transition** on channel n if, before the edge, `SELn` = 1 and `PREVn` = 0, and **sees a falling transition** if `SELn` = 0 and `PREVn` = 1.
- An edge **sees a selected transition** on channel n if it sees a rising transition with EDGE = 00, a falling transition with EDGE = 01, or either of the two with EDGE = 10 or 11.

## Capture channels

Channel n is a capture channel while CHCFGn.CCS = 1. It captures only while CCE = 1. One 3-bit item per channel without an address: the **event counter** `EVCn` (reset 0).

- Let `M` = 0, 1, 3, 7 for ICPSC = 00, 01, 10, 11. `EVCn`, on each edge, first rule that applies:
  1. If CCS = 0 or CCE = 0, `EVCn` becomes 0.
  2. If the edge sees a selected transition on channel n: `EVCn` becomes 0 if `EVCn` >= `M`, otherwise `EVCn` + 1.
  3. Otherwise `EVCn` holds.
- A **capture event** of channel n is an edge on which CCS = 1 and CCE = 1 and either
  - the edge sees a selected transition on channel n and `EVCn` >= `M`, or
  - CMD is written with bit 4 + n = 1 (a software capture; it does not change `EVCn`).
- On a capture event CCRn takes CNT (the counter value before the edge), CCFn sets, and OVFn may set (see "Flags and interrupt"). Both conditions on the same edge make one capture event.
- A write to CCRn while CCS = 1 does nothing. A write to CMD with bit 4 + n = 1 while CCS = 1 and CCE = 0 does nothing.
- While CCS = 1 the channel's `pwm_o[n]` is 0, its `REFn` holds, and it has no compare matches.

## Trigger

An input transition can start the counter, re-initialize it, or both. CTRL.TSEL is the number of the channel whose selected input and transition detector are used, with that channel's XSEL and EDGE fields. That channel's CCS, CCE, ICPSC and event counter play no part in the trigger.

- A **trigger** is an edge on which TSTART = 1 or TRESET = 1 (or both), and which sees a selected transition on channel TSEL.
- On every trigger, TF sets.
- On a trigger with TSTART = 1, EN sets (rule 1 of EN).
- A trigger with TRESET = 1 is a forced update (see "Update events and shadow registers").

While TSTART = 0 and TRESET = 0 there are no triggers.

## Flags and interrupt

Each bit of STAT is a sticky flag (reset 0). On each edge, for each flag: if its set condition holds, it sets; otherwise, if its clear condition holds, it clears; otherwise it holds. **Setting wins** when both hold on the same edge.

| Flag | Set condition | Clear condition |
|---|---|---|
| UF | a counter update event; or a forced update with UDIS = 0 and URS = 0 | a write to STAT with PWDATA[0] = 1 |
| TF | a trigger | a write to STAT with PWDATA[1] = 1 |
| CCFn | a capture event of channel n; or a compare match of channel n that CMS allows; or a write to CMD with bit 4 + n = 1 while CCS = 0 | a write to STAT with PWDATA[4 + n] = 1; or a read of CCRn while CCS = 1 |
| OVFn | a capture event of channel n on an edge where CCFn = 1 and the clear condition of CCFn does not hold | a write to STAT with PWDATA[8 + n] = 1 |

A read of CCRn while CCS = 0 has no effect on any flag. A capture event on an edge where CCFn = 1 and CCFn's clear condition holds leaves CCFn at 1 and does not set OVFn.

`IRQ` is a register (reset 0). On every edge it becomes 1 if any bit of MIS (STAT AND IEN) is 1 before the edge, otherwise 0.

## Reset

While PRESETn = 0, and from the moment it falls, every register holds its reset value, and writes, reads, ticks and pin activity have no effect: CTRL, STAT, IEN, PSC, CNT, CHCFG0 to CHCFG3 and CCR0 to CCR3 are 0; ARR is 0xFFFFFFFF; `PDIV`, `PCNT`, and every `CCRSn`, `REFn`, `SAn`, `SBn`, `FLTn`, `FCNTn`, `PREVn` and `EVCn` are 0; `ARRS` is 0xFFFFFFFF. The outputs are then `pwm_o` = 0000, `IRQ` = 0, PREADY = 1, and PRDATA shows the reset value of the register selected by PADDR[7:2]. The first edge with PRESETn = 1 is an ordinary edge that starts from these values.
