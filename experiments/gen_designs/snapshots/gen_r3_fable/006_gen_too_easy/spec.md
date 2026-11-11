# gen_timer: general-purpose 32-bit timer with capture/compare channels, APB interface

A general-purpose timer in the style of a microcontroller timer. A 32-bit counter behind a 16-bit prescaler counts up, down, or up and down (center-aligned) over a programmable period. The prescaler normally counts PCLK cycles; a slave mode controller can instead gate it with a trigger input, clock it from trigger edges, or clock it from a quadrature encoder on two inputs, and a trigger can restart or start the counter. Four channels each work either as a **compare** channel (a flag on a counter match, and an output pin that is set, cleared, toggled, forced or pulse-width modulated, alone, combined with the paired channel or as its complement, with a dead time) or as a **capture** channel (the counter value is stored in a 4-entry FIFO when an edge arrives on an input, after a synchronizer, a programmable digital filter, an input select, an edge select and an edge prescaler). The prescaler, the period, the compare values and the output controls have preload registers that take effect at the **update event**. A break input or a software break switches the output pins to idle levels until the outputs are enabled again, and a write-once lock freezes the safety-related settings. One-pulse mode stops the counter at the update event. Twelve sticky flags with interrupt enables drive one interrupt output. Software controls the block through an APB3 slave port.

The file contains these modules: `gen_timer` (top: APB decode, read multiplexer, filter sample divider), `gen_timer_base` (control register, prescaler, counter, repetition counter, update event), `gen_timer_smc` (slave mode controller), `gen_timer_prot` (output protection), `gen_timer_chan` (one capture/compare channel, used four times), `gen_timer_capin` (capture input path), `gen_timer_fifo` (capture FIFO), `gen_timer_filter` (digital filter), `gen_timer_sync` (two-flop synchronizer) and `gen_timer_flags` (flags and interrupt). Tests use only the top-level ports. The design is original work.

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
- A term in bold that is defined by a condition (a **count tick**, a **trigger event**, a **capture event** and so on) is an event: it occurs on every edge at which its condition holds, whatever else happens on that edge.
- Where an item of state has a numbered list of rules, the first rule whose condition holds is applied and the others are skipped. If no rule applies, the item keeps its value.
- A value that is described as "not a register" is worked out from the present values of the state it is made from; it has no delay of its own.
- All arithmetic and comparisons are unsigned. Additions and subtractions wrap modulo the width of the item (for the 32-bit counter: 0xFFFFFFFF + 1 = 0 and 0 − 1 = 0xFFFFFFFF).
- n is a channel number, 0 to 3, and m is its **paired channel**: m = 1, 0, 3, 2 for n = 0, 1, 2, 3. For a field of CCMRn such as CCS, "CCS[n]" is that field of channel n.
- A **write to R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 1 and PADDR selecting register R. A **read of R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 0 and PADDR selecting R. Every such edge counts, also when PSEL and PENABLE stay 1 for several cycles.

## APB writes and reads

- **Selection.** The register is selected by PADDR[11:2]: it is the register at offset 4 × PADDR[11:2] in the register map. PADDR[1:0] and PADDR[31:12] are ignored for writes, reads and read side effects. Offsets 0x054 to 0xFFC are unmapped.
- **Writes.** On a write, the selected register takes the bits of PWDATA that it implements; the other bits of PWDATA are ignored. The exceptions are:
  - writes to STAT and EVT do not store the data (see "Flags and interrupt" and "EVT");
  - writes to MIS, PINS, CAPS and unmapped offsets do nothing;
  - a write to CCRn does nothing while CCS[n] = 1;
  - DIR (CTRL bit 2) is written only under rule 1 of "Direction";
  - MOE (BRK bit 3) is written only under rule 2 of "Main output enable";
  - fields protected by the lock keep their values (see "Lock").

  There is no error response. PREADY is 1 in every cycle, so every transfer completes in its first access cycle.
- **Reads.** PRDATA is combinational and depends only on PADDR[11:2] and on the selected register, in every cycle (not only during a read transfer, and whatever PSEL, PENABLE and PWRITE are). It shows the present value of the selected register, with every bit that the register does not implement as 0. EVT and unmapped offsets return 0x00000000.
- **Read side effects.** A read of CCRn while CCS[n] = 1 acts on the capture FIFO and on the channel flag CCF[n] (see "Capture FIFO"). No other read changes anything.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 11 | RW | 0x000 | Control (see "CTRL"). CEN and DIR are also changed by hardware. |
| 0x04 | STAT | 12 | R, write 1 to clear | 0x000 | Flags (see "Flags and interrupt"). |
| 0x08 | IEN | 12 | RW | 0x000 | Interrupt enables, same bit positions as STAT. |
| 0x0C | MIS | 12 | R | 0x000 | STAT AND IEN, bit by bit. |
| 0x10 | EVT | 11 | W | reads 0 | Software events (see "EVT"). |
| 0x14 | CNT | 32 | RW | 0x00000000 | The counter. |
| 0x18 | PSC | 16 | RW | 0x0000 | Prescaler preload register. |
| 0x1C | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload (period) preload register. |
| 0x20 | RCR | 8 | RW | 0x00 | Repetition value (see "Repetition counter"). |
| 0x24 | PINS | 4 | R | 0x0 | Bit n = FLT[n], the filtered level of `cap_i[n]` (see "Input conditioning"). |
| 0x28 | SMC | 8 | RW | 0x00 | Slave mode control (see "SMC"). |
| 0x2C | BRK | 14 | RW | 0x0000 | Output protection and dead time (see "BRK"). MOE is also changed by hardware. |
| 0x30, 0x34, 0x38, 0x3C | CCMR0 to CCMR3 | 22 | RW | 0x000000 | Channel n mode (see "CCMRn"). |
| 0x40, 0x44, 0x48, 0x4C | CCR0 to CCR3 | 32 | RW (R only while CCS[n] = 1) | 0x00000000 | Channel n compare preload value, or oldest captured value. |
| 0x50 | CAPS | 15 | R | 0x0000 | Capture FIFO levels (see "CAPS"). |

A read returns the register itself: PSC, ARR and RCR return the value last written to that register, not the working values described under "Working state". A read of CCRn returns ENT[n][0] while CCS[n] = 0, and ENT[n][RP[n]] while CCS[n] = 1 (see "Capture FIFO").

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CEN | Counter enable. Also set and cleared by hardware (see "Counter enable"). |
| 1 | OPM | One-pulse mode. |
| 2 | DIR | Counting direction: 0 = up, 1 = down. Changed by software and by hardware as described under "Direction". A read returns the present direction. |
| 4:3 | CMS | 0 = edge-aligned: the counter keeps one direction. 1, 2, 3 = center-aligned: the counter turns around at each end. The three center-aligned values differ only in which compare matches set the channel flag (see "Compare match"). |
| 5 | ARPE | Auto-reload preload enable. |
| 6 | UDIS | Update disable. |
| 7 | URS | Update request source. |
| 9:8 | FDIV | Filter sample divider (see "Input conditioning"). |
| 10 | OCPE | Output control preload enable (see "Output control"). |
| 31:11 | (reserved) | Read 0, writes ignored. |

A write to CTRL stores PWDATA bits 10:3 and 1:0 into these fields, CEN included. Bit 2 follows "Direction".

### EVT (0x10, write only)

A write to EVT stores nothing. Each 1 in PWDATA bits 3:0 and 10:8 requests an event on that edge; 0 bits, and bits 7:4 and 31:11, do nothing.

| Bits | Name | Event |
|---|---|---|
| 3:0 | CCG | Bit n = 1: software capture/compare event on channel n (see "Capture events" and "Flags and interrupt"). |
| 8 | UG | 1: **software update** (see "Time base"). |
| 9 | TG | 1: **software trigger** (see "Trigger"). |
| 10 | BG | 1: software break (see "Break"). |

### SMC (0x28)

| Bits | Name | Meaning |
|---|---|---|
| 2:0 | SMS | Slave mode (see "Slave modes"). |
| 3 | TINV | Trigger input inversion. |
| 5:4 | TSEL | Trigger input select: the trigger is made from FLT[TSEL]. |
| 7:6 | TPS | Trigger prescaler. |
| 31:8 | (reserved) | Read 0, writes ignored. |

### BRK (0x2C)

| Bits | Name | Meaning |
|---|---|---|
| 0 | BKE | Break input enable. |
| 1 | BKP | Break input polarity: the break input is active while FLT[3] ≠ BKP. |
| 2 | AOE | Automatic output enable. |
| 3 | MOE | Main output enable (see "Main output enable"). |
| 7:4 | OIS | Bit 4 + n: idle level of `pwm_o[n]`. |
| 9:8 | LOCK | Lock level (see "Lock"). |
| 13:10 | DTG | Dead time, in PCLK cycles (see "Output pin"). |
| 31:14 | (reserved) | Read 0, writes ignored. |

### CCMRn (0x30 + 4n)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCE | Channel enable: enables the pin output in compare mode and the pin captures in capture mode. |
| 1 | CCS | Channel mode: 0 = compare, 1 = capture. |
| 2 | POL | Output polarity preload (see "Output control"). |
| 3 | CCPE | Compare preload enable. |
| 6:4 | OCM | Output mode preload (see "Output control" and "Output reference"). |
| 7 | ASY | Asymmetric PWM (see "Output reference"). |
| 9:8 | OCX | Output combination (see "Output pin"). |
| 11:10 | ICS | Capture input select (see "Edge detector"). |
| 13:12 | EDGE | Capture edge select: bit 12 = 1 selects rising edges, bit 13 = 1 selects falling edges. |
| 15:14 | ICPSC | Capture prescaler (see "Capture events"). |
| 19:16 | ICF | Filter length (see "Input conditioning"). |
| 20 | OVW | Capture FIFO overwrite (see "Capture FIFO"). |
| 21 | OCCE | Output clear enable (see "Output pin"). |
| 31:22 | (reserved) | Read 0, writes ignored. |

All 22 bits are stored and read back in both channel modes.

### CAPS (0x50, read only)

| Bits | Meaning |
|---|---|
| 2:0 | LVL[0] |
| 6:4 | LVL[1] |
| 10:8 | LVL[2] |
| 14:12 | LVL[3] |
| 3, 7, 11, 31:15 | Read 0. |

## Working state

The rules use the following state in addition to the registers of the map. It is not readable, except FLT (in PINS), LVL (in CAPS) and ENT (through CCRn).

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
| SYN[n] | 1 | 0 | Synchronized `cap_i[n]`. |
| FLT[n] | 1 | 0 | Filtered `cap_i[n]`. |
| FCNT[n] | 4 | 0 | Filter counter of input n. |
| FDC | 3 | 0 | Filter sample divider counter. |
| TPREV | 1 | 0 | Previous value of the trigger level. |
| TPC | 3 | 0 | Trigger edge counter. |
| QAP, QBP | 1 each | 0 | Previous values of FLT[0] and FLT[1]. |
| PREV[n] | 1 | 0 | Previous value of the selected capture input of channel n. |
| EVC[n] | 3 | 0 | Capture edge counter of channel n. |
| ENT[n][0..3] | 32 each | 0 | The four FIFO entries of channel n. ENT[n][0] is also the compare preload value. |
| WP[n], RP[n] | 2 each | 0 | FIFO write and read pointers of channel n. |
| LVL[n] | 3 | 0 | FIFO level of channel n, 0 to 4. |

## Input conditioning

This path works on every edge for every input n, whatever the channel modes, the enables and the slave mode are.

- **Synchronizer.** Two registers in series, both reset to 0: on every edge the first takes `cap_i[n]` and the second, SYN[n], takes the first.
- **Sample divider.** FDC takes FDC + 1 on every edge; nothing else changes it. An edge is a **sample tick** if the low FDIV bits of FDC are all 0: every edge for FDIV = 0; FDC[0] = 0 for FDIV = 1; FDC[1:0] = 0 for FDIV = 2; FDC[2:0] = 0 for FDIV = 3. FDC and the sample tick are shared by the four inputs.
- **Filter.** On a sample tick:
  1. if SYN[n] = FLT[n], FCNT[n] takes 0;
  2. otherwise, if FCNT[n] ≥ ICF[n], FLT[n] takes SYN[n] and FCNT[n] takes 0;
  3. otherwise FCNT[n] takes FCNT[n] + 1.

  On an edge that is not a sample tick, FLT[n] and FCNT[n] keep their values.

## Trigger and clock

### Trigger

- The trigger level TRGL is FLT[TSEL] XOR TINV. It is not a register.
- TPREV takes TRGL on every edge.
- A **trigger edge** occurs on an edge with TRGL = 1 and TPREV = 0.
- TPC takes TPC + 1 on every trigger edge; nothing else changes it.
- A trigger edge **passes** if the low TPS bits of TPC are all 1: always for TPS = 0; TPC[0] = 1 for TPS = 1; TPC[1:0] = 3 for TPS = 2; TPC = 7 for TPS = 3.
- A **software trigger** occurs on a write to EVT with PWDATA[9] = 1.
- A **trigger event** occurs on an edge with a trigger edge that passes, or with a software trigger.

All of this works on every edge, whatever SMS is. Every trigger event sets the flag TIF.

### Quadrature decoder

- QAP takes FLT[0] and QBP takes FLT[1] on every edge.
- A **quadrature step** occurs on an edge where exactly one of FLT[0] ≠ QAP and FLT[1] ≠ QBP holds. Its direction QDIR is 1 (down) if FLT[0] ≠ QAP and FLT[0] = FLT[1], or if FLT[1] ≠ QBP and FLT[0] ≠ FLT[1]; otherwise QDIR is 0 (up).
- A **quadrature error** occurs on an edge where FLT[0] ≠ QAP and FLT[1] ≠ QBP both hold. It is not a quadrature step.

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
| 6 | Encoder | every edge with a quadrature step | has no effect on the counter |
| 7 | Encoder with index | every edge with a quadrature step | is a restart |

SMS = 6 and SMS = 7 are the **encoder modes**.

## Time base

### Events

On every edge:

- A **count tick** occurs if CEN = 1, the edge is a clock event, and PCNT = PSC_A.
- The **count direction** D is QDIR in the encoder modes, and DIR otherwise.
- An **overflow** occurs if there is a count tick, D = 0 and CNT = ARR_A.
- An **underflow** occurs if there is a count tick, D = 1 and CNT = 0.
- A **period end** occurs if there is an overflow or an underflow, and RCNT = 0.
- A **software update** occurs on a write to EVT with PWDATA[8] = 1.
- A **restart** occurs if there is a software update, or a trigger event while SMS = 1, 4 or 7.
- An **update event** occurs if there is a period end or a restart (or both), and UDIS = 0.

CNT is compared with ARR_A and with 0 for equality only.

### Prescaler

PCNT:

1. On a restart, PCNT takes 0.
2. Otherwise, on a clock event while CEN = 1: PCNT takes 0 if PCNT = PSC_A, else PCNT + 1.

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
2. Otherwise, on a quadrature step in an encoder mode, DIR takes QDIR.
3. Otherwise, on a restart while CMS ≠ 0, DIR takes 0.
4. Otherwise, on an overflow or an underflow while CMS ≠ 0, DIR is inverted.

### Counter enable

CEN (CTRL bit 0):

1. On a write to CTRL, CEN takes PWDATA[0].
2. Otherwise, on a trigger event while SMS = 3 or SMS = 4, CEN takes 1.
3. Otherwise, on an update event while OPM = 1, CEN takes 0.

## Compare channels

### Compare value

A write to CCRn while CCS[n] = 0 stores PWDATA in ENT[n][0], the compare preload value.

CCR_A[n]:

1. On a write to CCRn while CCS[n] = 0 and CCPE[n] = 0, CCR_A[n] takes PWDATA.
2. Otherwise, on an update event while CCS[n] = 0 and CCPE[n] = 1, CCR_A[n] takes ENT[n][0].

### Compare match

A **compare match** of channel n occurs on an edge that has a count tick, with CCS[n] = 0 and CNT = CCR_A[n]. It acts on REF[n] as described under "Output reference". It sets CCF[n] if CMS = 0 or CMS = 3, or if CMS = 1 and D = 1, or if CMS = 2 and D = 0.

### Output control

The output mode and the polarity that act on the pin are the active copies OCM_A[n] and POL_A[n].

OCM_A[n]:

1. On a write to CCMRn while OCPE = 0 and LOCK ≠ 3, OCM_A[n] takes PWDATA[6:4].
2. Otherwise, on an update event while OCPE = 1, OCM_A[n] takes OCM[n].

POL_A[n]:

1. On a write to CCMRn while OCPE = 0 and LOCK < 2, POL_A[n] takes PWDATA[2].
2. Otherwise, on an update event while OCPE = 1, POL_A[n] takes POL[n].

### Output reference

On an edge with CCS[n] = 1, REF[n] keeps its value. On an edge with CCS[n] = 0, it is updated according to OCM_A[n]:

| OCM_A | Name | REF[n] |
|---|---|---|
| 0 | Frozen | keeps its value |
| 1 | Set on match | takes 1 on a compare match of channel n, else keeps its value |
| 2 | Clear on match | takes 0 on a compare match of channel n, else keeps its value |
| 3 | Toggle on match | is inverted on a compare match of channel n, else keeps its value |
| 4 | Force low | takes 0 |
| 5 | Force high | takes 1 |
| 6 | PWM mode 1 | takes P[n] |
| 7 | PWM mode 2 | takes NOT P[n] |

P[n] is 1 if (DIR = 0 and CNT < CCR_A[n]) or (DIR = 1 and CNT ≤ C), and 0 otherwise, where C is CCR_A[n] if ASY[n] = 0, and CCR_A[m] of the paired channel if ASY[n] = 1. DIR here is CTRL bit 2 in every slave mode. For OCM_A 4 to 7 the update is done on every edge with CCS[n] = 0, with or without a count tick.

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

`pwm_o[n]`, on every edge:

1. If CCE[n] = 0 or CCS[n] = 1, `pwm_o[n]` takes 0.
2. Otherwise, if MOE = 0, `pwm_o[n]` takes OIS[n].
3. Otherwise, if OUT[n] = 1 and DTC[n] ≥ DTG, `pwm_o[n]` takes NOT POL_A[n].
4. Otherwise `pwm_o[n]` takes POL_A[n].

## Output protection

### Break

The **break** is asserted on an edge if BKE = 1 and FLT[3] ≠ BKP, or if the edge is a write to EVT with PWDATA[10] = 1 (whatever BKE is). Every edge with the break asserted sets the flag BIF.

### Main output enable

MOE (BRK bit 3):

1. On an edge with the break asserted, MOE takes 0.
2. Otherwise, on a write to BRK while BIF = 0, MOE takes PWDATA[3].
3. Otherwise, on an update event while AOE = 1 and BIF = 0, MOE takes 1.

BIF here is the flag in STAT bit 10, with its value before the edge.

### Lock

LOCK is 0 after reset. A write to BRK while LOCK = 0 stores PWDATA[9:8] in LOCK. Once LOCK is not 0, only reset changes it.

LOCK protects fields against writes. The LOCK value that counts is the one before the edge of the write:

| LOCK | Fields that a write does not change |
|---|---|
| 0 | none |
| 1 | BKE, BKP, AOE, OIS, LOCK and DTG in BRK |
| 2 | those of level 1, and POL[n] in every CCMRn |
| 3 | those of level 2, and CCPE[n], OCM[n], ASY[n] and OCX[n] in every CCMRn |

All other fields of BRK and CCMRn are written normally at every lock level.

## Capture channels

### Edge detector

- **Input select.** The selected input X[n] is FLT[n] for ICS[n] = 0, FLT[m] for ICS[n] = 1, the trigger level TRGL for ICS[n] = 2, and 0 for ICS[n] = 3. X[n] is not a register.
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

Each channel has four entries ENT[n][0..3], a write pointer WP[n], a read pointer RP[n] and a level LVL[n].

- A read of CCRn on an edge with CCS[n] = 1 and LVL[n] ≠ 0 is a **pop**.
- A read of CCRn on an edge with CCS[n] = 1 and LVL[n] ≤ 1 clears CCF[n].
- A capture event of channel n on an edge with LVL[n] < 4, or with OVW[n] = 1, is **stored**: ENT[n][WP[n]] takes CNT.
- A capture event of channel n on an edge with LVL[n] = 4 and OVW[n] = 0 is **lost**: no entry changes.
- A capture event of channel n on an edge with LVL[n] = 4, OVW[n] = 1 and no pop is stored and also **drops** the oldest entry.
- A lost capture and a drop each set OVC[n].

WP[n], RP[n] and LVL[n]:

1. On an edge with CCS[n] = 0, all three take 0.
2. Otherwise: WP[n] takes WP[n] + 1 on a stored capture; RP[n] takes RP[n] + 1 on a pop or a drop; LVL[n] takes LVL[n] + 1 on a stored capture with LVL[n] < 4 and no pop, LVL[n] − 1 on a pop without a stored capture, and keeps its value in every other case.

An entry changes only when a capture is stored in it, and, for ENT[n][0], on a write to CCRn while CCS[n] = 0.

## Flags and interrupt

STAT, IEN and MIS use the same bit positions:

| Bits | Name | Set by |
|---|---|---|
| 3:0 | CCF | Bit n: a compare match of channel n, under the CMS condition of "Compare match"; a capture event of channel n; a write to EVT with PWDATA[n] = 1 (in either channel mode). |
| 7:4 | OVC | Bit 4 + n: a lost capture or a drop of channel n (see "Capture FIFO"). |
| 8 | UIF | An update event on an edge that has a period end; any update event while URS = 0. |
| 9 | TIF | A trigger event. |
| 10 | BIF | The break asserted. |
| 11 | QEF | A quadrature error in an encoder mode. |
| 31:12 | (reserved) | Read 0, writes ignored. |

- **Clearing.** A write to STAT clears each flag whose PWDATA bit is 1 and does not change the others. A read of CCRn while CCS[n] = 1 and LVL[n] ≤ 1 clears CCF[n], and only that flag.
- **Set wins.** A flag that is set and cleared on the same edge is 1 after the edge.
- A flag with no set and no clear on an edge keeps its value.

A write to EVT with PWDATA[n] = 1 while CCS[n] = 0 sets CCF[n], and that bit has no other effect: it is not a compare match.

IEN is a plain 12-bit read/write register. MIS reads STAT AND IEN and is not a register of its own.

`IRQ` is a register: on every edge it takes 1 if (STAT AND IEN) is not zero, and 0 otherwise.

## Limit values

- **Prescaler.** PCNT is compared with PSC_A for equality. With PSC_A = 0 and PCNT = 0, every clock event with CEN = 1 is a count tick.
- **Counter.** CNT + 1 and CNT − 1 wrap as stated under "Conventions". A wrap is not an overflow or an underflow unless the conditions under "Events" hold.
- **Filter.** With ICF[n] = 0, rule 2 of the filter applies on every sample tick with SYN[n] ≠ FLT[n]. At FCNT[n] = 15 rule 2 applies for every ICF[n], so FCNT[n] never wraps.
- **Dead time.** With DTG = 0, DTC[n] stays 0 and DTC[n] ≥ DTG always holds. DTC[n] never passes 15.
- **FIFO full.** With LVL[n] = 4 and OVW[n] = 0 a capture event is lost, also on an edge that has a pop. With LVL[n] = 4 and OVW[n] = 1 a capture event is stored in ENT[n][WP[n]], and WP[n] = RP[n] then.
- **FIFO empty.** With LVL[n] = 0 a read of CCRn is not a pop: no pointer changes, and PRDATA shows ENT[n][RP[n]] as it is.
- **Small counters.** FDC, TPC and EVC[n] wrap from 7 to 0. WP[n] and RP[n] wrap from 3 to 0. RCNT is decremented only when it is not 0.

## Reset

While PRESETn = 0, all state holds its reset value, taken as soon as PRESETn falls (no clock edge is needed), and rising edges of PCLK and bus transfers have no effect. Reset values: ARR and ARR_A are 0xFFFFFFFF; every other register of the map, every item under "Working state", both synchronizer registers of each input, `pwm_o` and `IRQ` are 0. PREADY is 1 and PRDATA keeps showing the selected register (at its reset value) during reset. The first rising edge of PCLK after PRESETn has returned to 1 is a normal edge. PRESETn is expected to change away from rising edges of PCLK.
