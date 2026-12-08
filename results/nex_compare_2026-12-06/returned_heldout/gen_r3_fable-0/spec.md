# gen_timer: general-purpose 32-bit timer with capture/compare channels, APB interface

A general-purpose timer in the style of a microcontroller timer. A 32-bit counter behind a 16-bit prescaler counts up, down, or up and down (center-aligned) over a programmable period. The prescaler normally counts PCLK cycles; a slave mode controller can instead gate it with a trigger input, clock it from trigger edges, or clock it from a quadrature encoder on two inputs, and a trigger can restart or start the counter. Four channels each work either as a **compare** channel (a flag on a counter match, and an output pin that is set, cleared, toggled, forced or pulse-width modulated, alone, combined with the paired channel or as its complement, with a dead time) or as a **capture** channel (the counter value is stored in a 4-entry FIFO when an edge arrives on an input, after a synchronizer, a programmable digital filter, an input select, an edge select and an edge prescaler; a capture can also restart the counter). The prescaler, the period, the compare values and the output controls have preload registers that take effect at the **update event**, either at every update event or only at one that software has armed. A break (from an input, from software, from a quadrature error or from an activity watchdog) switches the output pins off and then to idle levels until the outputs are enabled again, and a write-once lock freezes the safety-related settings. One-pulse mode stops the counter at the update event. Fifteen sticky flags with interrupt enables drive one interrupt output. Software controls the block through an APB3 slave port.

The file contains these modules: `gen_timer` (top: APB decode, read multiplexer, read data register, filter sample divider), `gen_timer_base` (control register, prescaler, counter, repetition counter, update event), `gen_timer_smc` (slave mode controller), `gen_timer_prot` (output protection), `gen_timer_wdg` (activity watchdog), `gen_timer_chan` (one capture/compare channel, used four times), `gen_timer_capin` (capture input path), `gen_timer_fifo` (capture FIFO), `gen_timer_filter` (digital filter), `gen_timer_sync` (two-flop synchronizer) and `gen_timer_flags` (flags and interrupt). Tests use only the top-level ports. The design is original work.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. All state changes on its rising edge. |
| PRESETn | in | 1 | Reset, active low, **asynchronous** (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data. A register (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Capture input pins. Bit n belongs to channel n. |
| pwm_o | out | 4 | Compare output pins. Bit n belongs to channel n. Each bit is a register. |
| IRQ | out | 1 | Interrupt request, active high. A register. |

## Conventions

- An **edge** is a rising edge of PCLK at which PRESETn = 1. State changes only on edges, or by reset.
- Every rule is evaluated with the values that the state, the bus signals and the pins have **just before the edge**, and all changes of one edge happen together. So state that changes on an edge (by a bus write or by hardware) is seen with its old value by every other rule on that same edge. "X takes Y" means that X has the value Y after the edge, with Y worked out from the values before the edge.
- A term in bold that is defined by a condition (a **count tick**, a **trigger event**, a **capture event** and so on) is an event: it occurs on every edge at which its condition holds, whatever else happens on that edge.
- Where an item of state has a numbered list of rules, the first rule whose condition holds is applied and the others are skipped. If no rule applies, the item keeps its value.
- A value that is described as "not a register" is worked out from the present values of the state it is made from; it has no delay of its own.
- All arithmetic and comparisons are unsigned. Additions and subtractions wrap modulo the width of the item (for the 32-bit counter: 0xFFFFFFFF + 1 = 0 and 0 − 1 = 0xFFFFFFFF).
- n is a channel number, 0 to 3, and m is its **paired channel**: m = 1, 0, 3, 2 for n = 0, 1, 2, 3. For a field of CCMRn such as CCS, "CCS[n]" is that field of channel n.
- A **write to R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 1 and PADDR selecting register R. A **read of R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 0 and PADDR selecting R. Every such edge counts, also when PSEL and PENABLE stay 1 for several cycles.

## APB writes and reads

- **Selection.** The register is selected by PADDR[11:2]: it is the register at offset 4 × PADDR[11:2] in the register map. PADDR[1:0] and PADDR[31:12] are ignored for writes, reads, read data and read side effects. Offsets 0x058 to 0xFFC are unmapped.
- **Writes.** On a write, the selected register takes the bits of PWDATA that it implements; the other bits of PWDATA are ignored. The exceptions are:
  - writes to STAT and EVT do not store the data (see "Flags and interrupt" and "EVT");
  - writes to MIS, MON, CAPS and unmapped offsets do nothing;
  - a write to CCRn stores nothing while CCS[n] = 1;
  - DIR (CTRL bit 2) is written only under rule 1 of "Direction";
  - MOE (BRK bit 3) is written only under rule 2 of "Main output enable";
  - WDC (WDG bits 25:16) is read only;
  - fields protected by the lock keep their values (see "Lock").

  There is no error response. PREADY is 1 in every cycle, so every transfer completes in its first access cycle.
- **Read data.** PRDATA is a 32-bit register with reset value 0x00000000. On every edge, whatever PSEL, PENABLE and PWRITE are, PRDATA takes the **read value** of the register that PADDR[11:2] selects on that edge. The read value of a register is its value before that edge, with every bit that the register does not implement as 0. The read value of EVT and of every unmapped offset is 0x00000000. PRDATA changes at no other time.
- **Read side effects.** A read of CCRn while CCS[n] = 1 acts on the capture FIFO and on the channel flag CCF[n] (see "Capture FIFO"). No other read changes anything other than PRDATA.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 15 | RW | 0x0000 | Control (see "CTRL"). CEN, DIR and LDOK are also changed by hardware. |
| 0x04 | STAT | 15 | R, write 1 to clear | 0x0000 | Flags (see "Flags and interrupt"). |
| 0x08 | IEN | 15 | RW | 0x0000 | Interrupt enables, same bit positions as STAT. |
| 0x0C | MIS | 15 | R | 0x0000 | STAT AND IEN, bit by bit. |
| 0x10 | EVT | 16 | W | reads 0 | Software events (see "EVT"). |
| 0x14 | CNT | 32 | RW | 0x00000000 | The counter. |
| 0x18 | PSC | 16 | RW | 0x0000 | Prescaler preload register. |
| 0x1C | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload (period) preload register. |
| 0x20 | RCR | 8 | RW | 0x00 | Repetition value (see "Repetition counter"). |
| 0x24 | MON | 9 | R | 0x000 | Monitor (see "MON"). |
| 0x28 | SMC | 11 | RW | 0x000 | Slave mode control (see "SMC"). |
| 0x2C | BRK | 23 | RW | 0x000000 | Output protection and dead time (see "BRK"). MOE is also changed by hardware. |
| 0x30, 0x34, 0x38, 0x3C | CCMR0 to CCMR3 | 23 | RW | 0x000000 | Channel n mode (see "CCMRn"). |
| 0x40, 0x44, 0x48, 0x4C | CCR0 to CCR3 | 32 | RW (R only while CCS[n] = 1) | 0x00000000 | Channel n compare preload value, or oldest captured value. |
| 0x50 | CAPS | 30 | R | 0x00000000 | Capture FIFO status (see "CAPS"). |
| 0x54 | WDG | 26 | RW (bits 25:16 R) | 0x0000000 | Activity watchdog (see "WDG" and "Watchdog"). |

The read value of PSC, ARR and RCR is the value last written to that register, not the working values described under "Working state". The read value of CCRn is ENT[n][0] while CCS[n] = 0, and ENT[n][RP[n]] while CCS[n] = 1 (see "Capture FIFO"). The read value of CNT is CNT while UIFR = 0; while UIFR = 1 its bits 30:0 are CNT[30:0] and its bit 31 is the flag UIF (STAT bit 8).

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CEN | Counter enable. Also set and cleared by hardware (see "Counter enable"). |
| 1 | OPM | One-pulse mode. |
| 2 | DIR | Counting direction: 0 = up, 1 = down. Changed by software and by hardware as described under "Direction". Its read value is the present direction. |
| 4:3 | CMS | 0 = edge-aligned: the counter keeps one direction. 1, 2, 3 = center-aligned: the counter turns around at each end. The three center-aligned values differ only in which compare matches set the channel flag (see "Compare match"). |
| 5 | ARPE | Auto-reload preload enable. |
| 6 | UDIS | Update disable. |
| 7 | URS | Update request source. |
| 9:8 | FDIV | Filter sample divider (see "Input conditioning"). |
| 10 | OCPE | Output control preload enable (see "Output control"). |
| 11 | LDM | Load mode (see "Events"). |
| 12 | LDOK | Load request (see "Load request"). Also cleared by hardware. |
| 13 | IRQM | Interrupt request mode: 0 = level, 1 = pulse (see "Flags and interrupt"). |
| 14 | UIFR | UIF remap: the read value of CNT shows UIF in bit 31 (see "Register map"). |
| 31:15 | (reserved) | Read 0, writes ignored. |

A write to CTRL stores PWDATA bits 14:3 and 1:0 into these fields, CEN and LDOK included. Bit 2 follows "Direction".

### EVT (0x10, write only)

A write to EVT stores nothing. Each 1 in PWDATA bits 3:0, 10:8 and 15:12 requests an event on that edge; 0 bits, and bits 7:4, 11 and 31:16, do nothing.

| Bits | Name | Event |
|---|---|---|
| 3:0 | CCG | Bit n = 1: software capture/compare event on channel n (see "Capture events" and "Flags and interrupt"). |
| 8 | UG | 1: **software update** (see "Time base"). |
| 9 | TG | 1: **software trigger** (see "Trigger"). |
| 10 | BG | 1: software break (see "Break"). |
| 15:12 | FOC | Bit 12 + n = 1: forced match on channel n (see "Compare match"). |

### MON (0x24, read only)

| Bits | Meaning |
|---|---|
| 3:0 | Bit n = FLT[n], the filtered level of `cap_i[n]` (see "Input conditioning"). |
| 7:4 | Bit 4 + n = MREF[n], the masked output reference of channel n (see "Output pin"). |
| 8 | TRGL, the trigger level (see "Trigger"). |
| 31:9 | Read 0. |

### SMC (0x28)

| Bits | Name | Meaning |
|---|---|---|
| 2:0 | SMS | Slave mode (see "Slave modes"). |
| 3 | TINV | Trigger input inversion. |
| 5:4 | TSEL | Trigger input select: the trigger is made from FLT[TSEL]. |
| 7:6 | TPS | Trigger prescaler. |
| 8 | TBE | Trigger on both edges. |
| 10:9 | ENCM | Encoder counting mode (see "Encoder"). |
| 31:11 | (reserved) | Read 0, writes ignored. |

### BRK (0x2C)

| Bits | Name | Meaning |
|---|---|---|
| 0 | BKE | Break input enable. |
| 1 | BKP | Break input polarity: the break input is active while FLT[3] ≠ BKP. |
| 2 | AOE | Automatic output enable. |
| 3 | MOE | Main output enable (see "Main output enable"). |
| 7:4 | OIS | Bit 4 + n: idle level of `pwm_o[n]`. |
| 9:8 | LOCK | Lock level (see "Lock"). |
| 13:10 | DTG | Dead time and off-state delay, in PCLK cycles (see "Output pin"). |
| 17:14 | BKB | Break input blanking time, in PCLK cycles (see "Break"). |
| 19:18 | RSD | Restart delay, in update events (see "Main output enable"). |
| 20 | BKQ | An encoder error is a break source. |
| 21 | BKW | A watchdog timeout is a break source. |
| 22 | BKH | A break stops the counter (see "Counter enable"). |
| 31:23 | (reserved) | Read 0, writes ignored. |

### CCMRn (0x30 + 4n)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCE | Channel enable: enables the pin output in compare mode and the pin captures in capture mode. |
| 1 | CCS | Channel mode: 0 = compare, 1 = capture. |
| 2 | POL | Output polarity preload (see "Output control"). |
| 3 | CCPE | Compare preload enable. |
| 6:4 | OCM | Output mode preload (see "Output control" and "Output reference"). |
| 7 | ASY | Asymmetric compare (see "Compare match"). |
| 9:8 | OCX | Output combination (see "Output pin"). |
| 11:10 | ICS | Capture input select (see "Edge detector"). |
| 13:12 | EDGE | Capture edge select: bit 12 = 1 selects rising edges, bit 13 = 1 selects falling edges. |
| 15:14 | ICPSC | Capture prescaler (see "Capture events"). |
| 19:16 | ICF | Filter length (see "Input conditioning"). |
| 20 | OVW | Capture FIFO overwrite (see "Capture FIFO"). |
| 21 | OCCE | Output clear enable (see "Output pin"). |
| 22 | CRS | Capture restart (see "Events"). |
| 31:23 | (reserved) | Read 0, writes ignored. |

All 23 bits are stored and read back in both channel modes.

### CAPS (0x50, read only)

Channel n uses the byte in bits 8n + 7 : 8n.

| Bits | Meaning |
|---|---|
| 8n + 2 : 8n | LVL[n] (bits 2:0, 10:8, 18:16, 26:24). |
| 8n + 4 | ETAG[n][RP[n]], the edge tag of the entry at the read pointer (bits 4, 12, 20, 28). |
| 8n + 5 | WTAG[n][RP[n]], the wrap tag of the entry at the read pointer (bits 5, 13, 21, 29). |
| 8n + 3, 8n + 7 : 8n + 6 | Read 0. |

### WDG (0x54)

| Bits | Name | Meaning |
|---|---|---|
| 0 | WDE | Watchdog enable. |
| 2:1 | WDS | Activity select (see "Watchdog"). |
| 12:3 | WDV | Timeout value, in sample ticks. |
| 15:13 | (reserved) | Read 0, writes ignored. |
| 25:16 | WDC | Watchdog counter. Read only. |
| 31:26 | (reserved) | Read 0, writes ignored. |

## Working state

The rules use the following state in addition to the registers of the map. Of this state, only FLT (in MON), LVL and the tags (in CAPS) and ENT (through CCRn) have a read value; MON also shows MREF, which is made from REF and OCL.

| Name | Width | Reset | Meaning |
|---|---|---|---|
| PSC_A | 16 | 0 | Active prescaler value. |
| PCNT | 16 | 0 | Prescaler counter. |
| ARR_A | 32 | 0xFFFFFFFF | Active auto-reload value. |
| RCNT | 8 | 0 | Repetition counter. |
| CCR_A[n] | 32 | 0 | Active compare value of channel n. |
| OCM_A[n] | 3 | 0 | Active output mode of channel n. |
| POL_A[n] | 1 | 0 | Active output polarity of channel n. |
| REF[n] | 1 | 0 | Output reference of channel n. |
| OCL[n] | 1 | 0 | Output clear latch of channel n. |
| DTC[n] | 4 | 0 | Dead time counter of channel n. |
| OFC | 4 | 0 | Off-state delay counter. |
| BLC | 4 | 0 | Break blanking counter. |
| RSC | 2 | 0 | Restart delay counter. |
| SYN[n] | 1 | 0 | Synchronized `cap_i[n]`. |
| FLT[n] | 1 | 0 | Filtered `cap_i[n]`. |
| FCNT[n] | 4 | 0 | Filter counter of input n. |
| FDC | 3 | 0 | Filter sample divider counter. |
| TPREV | 1 | 0 | Previous value of the trigger level. |
| TPC | 3 | 0 | Trigger edge counter. |
| QAP, QBP | 1 each | 0 | Previous values of FLT[0] and FLT[1]. |
| PREV[n] | 1 | 0 | Previous value of the selected capture input of channel n. |
| EVC[n] | 3 | 0 | Capture edge counter of channel n. |
| WRL[n] | 1 | 0 | Wrap latch of channel n. |
| ENT[n][0..3] | 32 each | 0 | The four FIFO entries of channel n. ENT[n][0] is also the compare preload value. |
| ETAG[n][0..3] | 1 each | 0 | The edge tags of the four FIFO entries of channel n. |
| WTAG[n][0..3] | 1 each | 0 | The wrap tags of the four FIFO entries of channel n. |
| WP[n], RP[n] | 2 each | 0 | FIFO write and read pointers of channel n. |
| LVL[n] | 3 | 0 | FIFO level of channel n, 0 to 4. |

## Input conditioning

This path works on every edge for every input n, whatever the channel modes, the enables and the slave mode are.

- **Synchronizer.** Two registers in series, both reset to 0: on every edge the first takes `cap_i[n]` and the second, SYN[n], takes the first.
- **Sample divider.** FDC takes FDC + 1 on every edge; nothing else changes it. An edge is a **sample tick** if the low FDIV bits of FDC are all 0: every edge for FDIV = 0; FDC[0] = 0 for FDIV = 1; FDC[1:0] = 0 for FDIV = 2; FDC[2:0] = 0 for FDIV = 3. FDC and the sample tick are shared by the four inputs and the watchdog.
- **Filter.** On a sample tick:
  1. if SYN[n] = FLT[n], FCNT[n] takes 0;
  2. otherwise, if FCNT[n] ≥ ICF[n], FLT[n] takes SYN[n] and FCNT[n] takes 0;
  3. otherwise FCNT[n] takes FCNT[n] + 1.

  On an edge that is not a sample tick, FLT[n] and FCNT[n] keep their values.

## Trigger and clock

### Trigger

- The trigger level TRGL is FLT[TSEL] XOR TINV. It is not a register.
- TPREV takes TRGL on every edge.
- A **trigger edge** occurs on an edge with TRGL = 1 and TPREV = 0 and, while TBE = 1, also on an edge with TRGL = 0 and TPREV = 1.
- TPC takes TPC + 1 on every trigger edge; nothing else changes it.
- A trigger edge **passes** if the low TPS bits of TPC are all 1: always for TPS = 0; TPC[0] = 1 for TPS = 1; TPC[1:0] = 3 for TPS = 2; TPC = 7 for TPS = 3.
- A **software trigger** occurs on a write to EVT with PWDATA[9] = 1. It is not a trigger edge.
- A **trigger event** occurs on an edge with a trigger edge that passes, or with a software trigger.

All of this works on every edge, whatever SMS is. Every trigger event sets the flag TIF.

### Quadrature decoder

- QAP takes FLT[0] and QBP takes FLT[1] on every edge.
- A **quadrature step** occurs on an edge where exactly one of FLT[0] ≠ QAP and FLT[1] ≠ QBP holds.
- The quadrature direction QDIR is, on every edge, 1 (down) if FLT[0] ≠ QAP and FLT[0] = FLT[1], or if FLT[1] ≠ QBP and FLT[0] ≠ FLT[1]; otherwise QDIR is 0 (up). It is not a register.
- A **quadrature error** occurs on an edge where FLT[0] ≠ QAP and FLT[1] ≠ QBP both hold. It is not a quadrature step.

All of this works on every edge, whatever SMS and ENCM are.

### Encoder

ENCM selects which edges are **encoder steps** and what the encoder direction EDIR is. EDIR is not a register.

| ENCM | Encoder step | EDIR |
|---|---|---|
| 0 | every quadrature step | QDIR |
| 1 | a quadrature step with FLT[0] ≠ QAP | QDIR |
| 2 | a quadrature step with FLT[1] ≠ QBP | QDIR |
| 3 | an edge with FLT[0] = 1 and QAP = 0, whatever FLT[1] and QBP are | FLT[1] |

An **encoder error** occurs on an edge with a quadrature error while SMS is an encoder mode and ENCM ≠ 3.

### Slave modes

SMS selects which edges are **clock events** (the edges the prescaler counts) and what a trigger event does to the counter:

| SMS | Name | Clock event | A trigger event |
|---|---|---|---|
| 0 | Off | every edge | has no effect on the counter |
| 1 | Reset | every edge | is a restart |
| 2 | Gated | every edge with TRGL = 1 | has no effect on the counter |
| 3 | Start | every edge | sets CEN |
| 4 | Reset and start | every edge | is a restart and sets CEN |
| 5 | External clock | every edge with a trigger event | has no other effect on the counter |
| 6 | Encoder | every edge with an encoder step | has no effect on the counter |
| 7 | Encoder with index | every edge with an encoder step | is a restart |

SMS = 6 and SMS = 7 are the **encoder modes**.

## Time base

### Events

On every edge:

- A **count tick** occurs if CEN = 1, the edge is a clock event, and PCNT = PSC_A.
- The **count direction** D is EDIR in the encoder modes, and DIR otherwise.
- An **overflow** occurs if there is a count tick, D = 0 and CNT = ARR_A.
- An **underflow** occurs if there is a count tick, D = 1 and CNT = 0.
- The **move direction** M is NOT D on an edge with an overflow or an underflow while CMS ≠ 0, and D on every other edge.
- A **period end** occurs if there is an overflow or an underflow, and RCNT = 0.
- A **software update** occurs on a write to EVT with PWDATA[8] = 1.
- A **capture restart** occurs if a channel n with CRS[n] = 1 has a capture event (see "Capture events").
- A **restart** occurs if there is a software update, a capture restart, or a trigger event while SMS = 1, 4 or 7.
- An **update event** occurs if there is a period end or a restart (or both), and UDIS = 0.
- A **load event** occurs if there is an update event, and LDM = 0 or LDOK = 1.

CNT is compared with ARR_A and with 0 for equality only.

### Load request

LDOK (CTRL bit 12):

1. On a write to CTRL, LDOK takes PWDATA[12].
2. Otherwise, on an update event, LDOK takes 0.

### Prescaler

PCNT:

1. On a restart, PCNT takes 0.
2. Otherwise, on a clock event while CEN = 1: PCNT takes 0 if PCNT = PSC_A, else PCNT + 1.

PSC_A takes PSC on every load event, and changes at no other time. A write to PSC changes only PSC.

### Auto-reload

ARR_A:

1. On a write to ARR while ARPE = 0, ARR_A takes PWDATA.
2. Otherwise, on a load event while ARPE = 1, ARR_A takes ARR.

Every write to ARR stores PWDATA in ARR, whatever ARPE is.

**RLD**, the reload value used by the "Counter" rules, is ARR if the edge has a load event and ARPE = 1, and ARR_A otherwise.

### Repetition counter

RCNT:

1. On a restart, RCNT takes RCR.
2. Otherwise, on an overflow or an underflow: RCNT takes RCR if RCNT = 0, else RCNT − 1.

A write to RCR changes only RCR.

### Counter

CNT:

1. On a write to CNT, CNT takes PWDATA.
2. Otherwise, on a restart: CNT takes 0 if CMS ≠ 0 or DIR = 0, and RLD if CMS = 0 and DIR = 1.
3. Otherwise, on a count tick, CNT takes the value given by this table:

| D | CNT | CNT takes, if CMS = 0 | CNT takes, if CMS ≠ 0 |
|---|---|---|---|
| 0 | = ARR_A (overflow) | 0 | CNT − 1 |
| 0 | ≠ ARR_A | CNT + 1 | CNT + 1 |
| 1 | = 0 (underflow) | RLD | 1 |
| 1 | ≠ 0 | CNT − 1 | CNT − 1 |

### Direction

DIR (CTRL bit 2):

1. On a write to CTRL while CMS = 0 and SMS is not an encoder mode, DIR takes PWDATA[2].
2. Otherwise, on an encoder step in an encoder mode, DIR takes EDIR.
3. Otherwise, on a restart while CMS ≠ 0, DIR takes 0.
4. Otherwise, on an overflow or an underflow while CMS ≠ 0, DIR is inverted.

### Counter enable

CEN (CTRL bit 0):

1. On a write to CTRL, CEN takes PWDATA[0].
2. Otherwise, on an edge with the break asserted (see "Break") while BKH = 1, CEN takes 0.
3. Otherwise, on a trigger event while SMS = 3 or SMS = 4, CEN takes 1.
4. Otherwise, on an update event while OPM = 1, CEN takes 0.

## Compare channels

### Compare value

A write to CCRn while CCS[n] = 0 stores PWDATA in ENT[n][0], the compare preload value.

CCR_A[n]:

1. On a write to CCRn while CCS[n] = 0 and CCPE[n] = 0, CCR_A[n] takes PWDATA.
2. Otherwise, on a load event while CCS[n] = 0 and CCPE[n] = 1, CCR_A[n] takes ENT[n][0].

### Compare match

The compare value CV[n] of channel n is CCR_A[m] of the paired channel if ASY[n] = 1 and M = 1, and CCR_A[n] otherwise. It is not a register.

A **compare match** of channel n occurs on an edge that has a count tick, with CCS[n] = 0 and CNT = CV[n]. It sets CCF[n] if CMS = 0 or CMS = 3, or if CMS = 1 and M = 1, or if CMS = 2 and M = 0.

A **forced match** of channel n occurs on a write to EVT with PWDATA[12 + n] = 1 while CCS[n] = 0. It sets no flag.

A **reference event** of channel n is a compare match or a forced match of channel n (or both). It acts on REF[n] as described under "Output reference".

### Output control

The output mode and the polarity that act on the pin are the active copies OCM_A[n] and POL_A[n].

OCM_A[n]:

1. On a write to CCMRn while OCPE = 0 and LOCK ≠ 3, OCM_A[n] takes PWDATA[6:4].
2. Otherwise, on a load event while OCPE = 1, OCM_A[n] takes OCM[n].

POL_A[n]:

1. On a write to CCMRn while OCPE = 0 and LOCK < 2, POL_A[n] takes PWDATA[2].
2. Otherwise, on a load event while OCPE = 1, POL_A[n] takes POL[n].

### Output reference

On an edge with CCS[n] = 1, REF[n] keeps its value. On an edge with CCS[n] = 0, it is updated according to OCM_A[n]:

| OCM_A | Name | REF[n] |
|---|---|---|
| 0 | Frozen | keeps its value |
| 1 | Set on match | takes 1 on a reference event of channel n, else keeps its value |
| 2 | Clear on match | takes 0 on a reference event of channel n, else keeps its value |
| 3 | Toggle on match | is inverted on a reference event of channel n, else keeps its value |
| 4 | Force low | takes 0 |
| 5 | Force high | takes 1 |
| 6 | PWM mode 1 | takes PV on a PWM event of channel n, else keeps its value |
| 7 | PWM mode 2 | takes NOT PV on a PWM event of channel n, else keeps its value |

An edge is a **PWM event** of channel n, with the value PV, according to these rules:

1. On a restart: PV is 1 if CMS ≠ 0 or DIR = 0, and 0 if CMS = 0 and DIR = 1.
2. Otherwise, on an overflow or an underflow while CMS = 0: PV is NOT D.
3. Otherwise, on a reference event of channel n: PV is M.

An edge to which none of the three rules applies is not a PWM event. For OCM_A = 4 and 5 the update is done on every edge with CCS[n] = 0, with or without a count tick.

### Output pin

OCL[n], on every edge:

1. If OCCE[n] = 0, OCL[n] takes 0.
2. Otherwise, if TRGL = 1, OCL[n] takes 1.
3. Otherwise, on an update event, OCL[n] takes 0.

The masked reference MREF[n] is REF[n] AND NOT OCL[n]. OUT[n] is made from MREF[n] and from MREF[m] of the paired channel, according to OCX[n]. MREF[n] and OUT[n] are not registers.

| OCX | OUT[n] |
|---|---|
| 0 | MREF[n] |
| 1 | MREF[n] AND MREF[m] |
| 2 | MREF[n] OR MREF[m] |
| 3 | NOT MREF[m] |

DTC[n], on every edge:

1. If OUT[n] = 0, DTC[n] takes 0.
2. Otherwise, if DTC[n] < DTG, DTC[n] takes DTC[n] + 1.

OFC, on every edge:

1. If MOE = 1, OFC takes 0.
2. Otherwise, if OFC < DTG, OFC takes OFC + 1.

`pwm_o[n]`, on every edge:

1. If CCE[n] = 0 or CCS[n] = 1, `pwm_o[n]` takes 0.
2. Otherwise, if MOE = 0 and OFC < DTG, `pwm_o[n]` takes POL_A[n].
3. Otherwise, if MOE = 0, `pwm_o[n]` takes OIS[n].
4. Otherwise, if OUT[n] = 1 and DTC[n] ≥ DTG, `pwm_o[n]` takes NOT POL_A[n].
5. Otherwise `pwm_o[n]` takes POL_A[n].

## Output protection

### Break

The **break** is asserted on an edge on which at least one of these holds:

- BKE = 1, FLT[3] ≠ BKP and BLC = 0;
- the edge is a write to EVT with PWDATA[10] = 1 (whatever BKE and BLC are);
- BKQ = 1 and the edge has an encoder error (see "Encoder");
- BKW = 1 and the edge has a watchdog timeout (see "Watchdog").

Every edge with the break asserted sets the flag BIF.

BLC, on every edge:

1. On an update event, BLC takes BKB.
2. Otherwise, if BLC ≠ 0, BLC takes BLC − 1.

### Main output enable

MOE (BRK bit 3):

1. On an edge with the break asserted, MOE takes 0.
2. Otherwise, on a write to BRK while BIF = 0, MOE takes PWDATA[3].
3. Otherwise, on an update event while AOE = 1, BIF = 0 and RSC = 0, MOE takes 1.

BIF here is the flag in STAT bit 10, with its value before the edge.

RSC:

1. On an edge with the break asserted, RSC takes RSD.
2. Otherwise, on an update event while RSC ≠ 0, RSC takes RSC − 1.

### Lock

LOCK is 0 after reset. A write to BRK while LOCK = 0 stores PWDATA[9:8] in LOCK. Once LOCK is not 0, only reset changes it.

LOCK protects fields against writes. The LOCK value that counts is the one before the edge of the write:

| LOCK | Fields that a write does not change |
|---|---|
| 0 | none |
| 1 | every field of BRK except MOE; WDE, WDS and WDV in WDG |
| 2 | those of level 1, and POL[n] in every CCMRn |
| 3 | those of level 2, and CCPE[n], OCM[n], ASY[n] and OCX[n] in every CCMRn |

MOE and all other fields of CCMRn are written normally at every lock level.

A write to BRK, WDG or CCMRn is a **lock violation** if, for at least one field of that register that LOCK protects on that edge, the PWDATA bits of the field differ from the value of the field before the edge. Every lock violation sets the flag PEF.

## Capture channels

### Edge detector

- **Input select.** The selected input X[n] is FLT[n] for ICS[n] = 0, FLT[m] for ICS[n] = 1, the trigger level TRGL for ICS[n] = 2, and MREF[m], the masked output reference of the paired channel, for ICS[n] = 3. X[n] is not a register.
- **Edge detector.** PREV[n] takes X[n] on every edge. An edge has a **selected input edge** of channel n if (X[n] = 1, PREV[n] = 0 and CCMRn bit 12 = 1) or (X[n] = 0, PREV[n] = 1 and CCMRn bit 13 = 1).

### Capture events

Channel n is **armed** when CCE[n] = 1 and CCS[n] = 1.

EVC[n]:

1. If channel n is not armed, EVC[n] takes 0.
2. Otherwise, on a selected input edge of channel n, EVC[n] takes EVC[n] + 1.

A **pin capture** of channel n occurs on an edge where the channel is armed, there is a selected input edge of channel n, and the low ICPSC[n] bits of EVC[n] are all 1: always for ICPSC = 0; EVC[n] bit 0 = 1 for ICPSC = 1; EVC[n] bits 1:0 = 3 for ICPSC = 2; EVC[n] = 7 for ICPSC = 3.

A **software capture** of channel n occurs on a write to EVT with PWDATA[n] = 1 while CCS[n] = 1.

A **capture event** of channel n is a pin capture or a software capture of channel n; both on one edge are one capture event. Every capture event sets CCF[n].

### Capture FIFO

Each channel has four entries ENT[n][0..3] with their tags ETAG[n][0..3] and WTAG[n][0..3], a write pointer WP[n], a read pointer RP[n], a level LVL[n] and a wrap latch WRL[n].

WRL[n], in both channel modes:

1. On an overflow or an underflow, WRL[n] takes 1.
2. Otherwise, on a capture event of channel n, WRL[n] takes 0.

- A read of CCRn on an edge with CCS[n] = 1 and LVL[n] ≠ 0 is a **pop**.
- A read of CCRn on an edge with CCS[n] = 1 and LVL[n] ≤ 1 clears CCF[n].
- A capture event of channel n on an edge with LVL[n] < 4, or with OVW[n] = 1, is **stored**: ENT[n][WP[n]] takes CNT, ETAG[n][WP[n]] takes X[n] and WTAG[n][WP[n]] takes WRL[n].
- A capture event of channel n on an edge with LVL[n] = 4 and OVW[n] = 0 is **lost**: no entry and no tag changes.
- A capture event of channel n on an edge with LVL[n] = 4, OVW[n] = 1 and no pop is stored and also **drops** the oldest entry.
- A lost capture and a drop each set OVC[n].

WP[n], RP[n] and LVL[n]:

1. On an edge with CCS[n] = 0, all three take 0.
2. Otherwise: WP[n] takes WP[n] + 1 on a stored capture; RP[n] takes RP[n] + 1 on a pop or a drop; LVL[n] takes LVL[n] + 1 on a stored capture with LVL[n] < 4 and no pop, LVL[n] − 1 on a pop without a stored capture, and keeps its value in every other case.

An entry changes only when a capture is stored in it, and, for ENT[n][0], on a write to CCRn while CCS[n] = 0. A tag changes only when a capture is stored in its entry.

## Watchdog

An edge has **activity** according to WDS:

| WDS | Activity |
|---|---|
| 0 | a trigger edge (whatever TPS and SMS are) |
| 1 | a quadrature step (whatever SMS and ENCM are) |
| 2 | a capture event of any channel |
| 3 | a count tick |

WDC (WDG bits 25:16), on every edge:

1. If WDE = 0 or the edge has activity, WDC takes 0.
2. Otherwise, on a sample tick: WDC takes 0 if WDC = WDV, else WDC + 1.

A **watchdog timeout** occurs on an edge that is a sample tick, with WDE = 1, no activity and WDC = WDV. Every watchdog timeout sets the flag TOF.

A write to WDG stores PWDATA[0] in WDE, PWDATA[2:1] in WDS and PWDATA[12:3] in WDV, unless the lock protects them. It does not change WDC.

## Flags and interrupt

STAT, IEN and MIS use the same bit positions:

| Bits | Name | Set by |
|---|---|---|
| 3:0 | CCF | Bit n: a compare match of channel n, under the CMS condition of "Compare match"; a capture event of channel n; a write to EVT with PWDATA[n] = 1 (in either channel mode). |
| 7:4 | OVC | Bit 4 + n: a lost capture or a drop of channel n (see "Capture FIFO"). |
| 8 | UIF | An update event on an edge that has a period end; any update event while URS = 0. |
| 9 | TIF | A trigger event. |
| 10 | BIF | The break asserted. |
| 11 | QEF | An encoder error (see "Encoder"). |
| 12 | DIRF | An encoder step while SMS is an encoder mode, on an edge with EDIR ≠ DIR. |
| 13 | TOF | A watchdog timeout. |
| 14 | PEF | A lock violation (see "Lock"); a write to CCRn while CCS[n] = 1. |
| 31:15 | (reserved) | Read 0, writes ignored. |

- **Setting.** A flag has a **set event** on every edge on which a condition of its "Set by" entry holds, whether or not the flag is already 1. A set event makes the flag 1.
- **Clearing.** A write to STAT clears each flag whose PWDATA bit is 1 and does not change the others. A read of CCRn while CCS[n] = 1 and LVL[n] ≤ 1 clears CCF[n], and only that flag.
- **Set wins.** A flag that has a set event and is cleared on the same edge is 1 after the edge.
- A flag with no set event and no clear on an edge keeps its value.

A write to EVT with PWDATA[n] = 1 while CCS[n] = 0 sets CCF[n], and that bit has no other effect: it is not a compare match.

IEN is a plain 15-bit read/write register. MIS is not a register of its own: its read value is STAT AND IEN.

`IRQ` is a register. On every edge:

1. If IRQM = 0, `IRQ` takes 1 if (STAT AND IEN) is not zero, and 0 otherwise.
2. If IRQM = 1, `IRQ` takes 1 if at least one flag whose IEN bit is 1 has a set event on that edge, and 0 otherwise.

## Limit values

- **Prescaler.** PCNT is compared with PSC_A for equality. With PSC_A = 0 and PCNT = 0, every clock event with CEN = 1 is a count tick.
- **Counter.** CNT + 1 and CNT − 1 wrap as stated under "Conventions". A wrap is not an overflow or an underflow unless the conditions under "Events" hold.
- **Filter.** With ICF[n] = 0, rule 2 of the filter applies on every sample tick with SYN[n] ≠ FLT[n]. At FCNT[n] = 15 rule 2 applies for every ICF[n], so FCNT[n] never wraps.
- **Dead time and off-state delay.** With DTG = 0, DTC[n] and OFC stay 0, and DTC[n] ≥ DTG always holds and OFC < DTG never holds. DTC[n] and OFC never pass 15.
- **Blanking and restart delay.** BLC and RSC count down to 0 and stay there. With BKB = 0, BLC stays 0. With RSD = 0, RSC stays 0.
- **Watchdog.** WDC is compared with WDV for equality; WDC + 1 wraps from 1023 to 0. With WDV = 0 and WDC = 0, every sample tick without activity is a watchdog timeout while WDE = 1.
- **FIFO full.** With LVL[n] = 4 and OVW[n] = 0 a capture event is lost, also on an edge that has a pop. With LVL[n] = 4 and OVW[n] = 1 a capture event is stored in ENT[n][WP[n]], and WP[n] = RP[n] then.
- **FIFO empty.** With LVL[n] = 0 a read of CCRn is not a pop: no pointer changes.
- **Small counters.** FDC, TPC and EVC[n] wrap from 7 to 0. WP[n] and RP[n] wrap from 3 to 0. RCNT is decremented only when it is not 0.

## Reset

While PRESETn = 0, all state holds its reset value, taken as soon as PRESETn falls (no clock edge is needed), and rising edges of PCLK and bus transfers have no effect. Reset values: ARR and ARR_A are 0xFFFFFFFF; every other register of the map, every item under "Working state", both synchronizer registers of each input, PRDATA, `pwm_o` and `IRQ` are 0. PREADY is 1 during reset. The first rising edge of PCLK after PRESETn has returned to 1 is a normal edge. PRESETn is expected to change away from rising edges of PCLK.
