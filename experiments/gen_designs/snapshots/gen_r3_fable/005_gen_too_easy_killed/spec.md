# gen_timer: general-purpose 32-bit timer with capture/compare channels, APB interface

A general-purpose timer in the style of a microcontroller timer. A 32-bit counter, clocked through a 16-bit prescaler, counts up, down, or up and down (center-aligned) over a programmable period. A trigger controller can start the counter, restart it, gate its prescaler, or step its prescaler from a capture input. Four channels each work either as a **compare** channel (a flag on a counter match, and an output reference that is set, cleared, toggled, forced or pulse-width modulated, and that the channel's capture input can clear until the next update event) or as a **capture** channel (the counter value is stored in a 4-word FIFO when an edge arrives on an input pin, after a synchronizer, a programmable digital filter, an input select, an edge select and an edge prescaler). The prescaler, the period, the compare values and the output modes have preload registers that take effect at the **update event**. An output stage drives the pins, optionally as complementary pairs with dead time. A fault removes the main output enable; software or an update event restores it. Part of the configuration is write-protected, some of it by a write-once lock. Eleven sticky flags with interrupt enables drive one interrupt output. Software controls the block through an APB3 slave port.

The file contains these modules: `gen_timer` (top: APB decode, read multiplexer, filter sample divider), `gen_timer_base` (control registers, trigger controller, prescaler, counter, repetition counter, update event), `gen_timer_chan` (one capture/compare channel, used four times), `gen_timer_capin` (capture input path), `gen_timer_filter` (digital filter), `gen_timer_sync` (two-flop synchronizer), `gen_timer_fifo` (capture FIFO), `gen_timer_pair` (output stage of a channel pair, used twice), `gen_timer_prot` (dead-time, fault and lock register) and `gen_timer_flags` (flags and interrupt). Tests use only the top-level ports. The design is original work.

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
- n is a channel number, 0 to 3. m is the channel **paired** with n: m = 1, 0, 3, 2 for n = 0, 1, 2, 3. p is a pair number, 0 or 1: pair p is made of the even channel 2p and the odd channel 2p + 1. For a field of CCMRn such as CCS, "CCS[n]" is that field of channel n.
- A **write to R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 1 and PADDR selecting register R. A **read of R** is an edge with PSEL = 1, PENABLE = 1, PWRITE = 0 and PADDR selecting R. Every such edge counts, also when PSEL and PENABLE stay 1 for several cycles.
- Example of these conventions: the first transfer after reset is a write to CTRL with PWDATA = 0x001, on edge E. CEN reads 1 from just after E. Edge E + 1 is the first count tick, so CNT reads 0 between E and E + 1, and 1 just after E + 1.

## APB writes and reads

- **Selection.** The register is selected by PADDR[11:2]: it is the register at offset 4 × PADDR[11:2] in the register map. PADDR[1:0] and PADDR[31:12] are ignored for writes, reads and read side effects. Offsets 0x054 to 0xFFC are unmapped.
- **Writes.** On a write, the selected register takes the bits of PWDATA that it implements; the other bits of PWDATA are ignored. The exceptions are: the fields listed under "Write protection" are written only under the conditions given there; STAT and EVT do not store the data (see "Flags and interrupt" and "EVT"); a write to MIS, PINS, CSTAT or an unmapped offset does nothing. There is no error response. PREADY is 1 in every cycle, so every transfer completes in its first access cycle.
- **Reads.** PRDATA is combinational and depends only on PADDR[11:2] and on the selected register, in every cycle (not only during a read transfer, and whatever PSEL, PENABLE and PWRITE are). It shows the present value of the selected register, with every bit that the register does not implement as 0. EVT and unmapped offsets return 0x00000000.
- **Read side effects.** A read of CCRn while CCS[n] = 1 can pop the capture FIFO of channel n and can clear CCF[n] (see "Capture FIFO"). No other read changes anything.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 10 | RW | 0x000 | Control (see "CTRL"). CEN and DIR are also changed by hardware. |
| 0x04 | STAT | 11 | R, write 1 to clear | 0x000 | Flags (see "Flags and interrupt"). |
| 0x08 | IEN | 11 | RW | 0x000 | Interrupt enables, same bit positions as STAT. |
| 0x0C | MIS | 11 | R | 0x000 | STAT AND IEN, bit by bit. |
| 0x10 | EVT | 11 | W | reads 0 | Software events (see "EVT"). |
| 0x14 | CNT | 32 | RW | 0x00000000 | The counter. |
| 0x18 | PSC | 16 | RW | 0x0000 | Prescaler preload register. |
| 0x1C | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload (period) preload register. |
| 0x20 | RCR | 8 | RW | 0x00 | Repetition value (see "Repetition counter"). |
| 0x24 | PINS | 4 | R | 0x0 | Bit n = FLT[n], the filtered level of `cap_i[n]` (see "Capture input path"). |
| 0x28 | SMC | 7 | RW | 0x00 | Trigger controller (see "SMC"). |
| 0x2C | BDT | 16 | RW | 0x0000 | Dead time, complementary mode, fault and lock (see "BDT"). MOE is also changed by hardware. |
| 0x30, 0x34, 0x38, 0x3C | CCMR0 to CCMR3 | 21 | RW | 0x000000 | Channel n mode (see "CCMRn"). |
| 0x40, 0x44, 0x48, 0x4C | CCR0 to CCR3 | 32 | see "CCRn" | 0x00000000 | Channel n compare preload register, or capture FIFO read port. |
| 0x50 | CSTAT | 15 | R | 0x0000 | Capture FIFO levels (see "CSTAT"). |

A read returns the register itself: PSC, ARR, RCR, CCMRn and (while CCS[n] = 0) CCRn return the value last stored in that register by a write, not the working values described under "Working state".

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CEN | Counter enable. Also set and cleared by hardware (see "Counter enable"). |
| 1 | OPM | One-pulse mode. |
| 2 | DIR | Counting direction: 0 = up, 1 = down. Changed by hardware while CMS ≠ 0 (see "Direction"). A read returns the present direction. |
| 4:3 | CMS | 0 = edge-aligned: the counter keeps one direction. 1, 2, 3 = center-aligned: it turns around at each end. The three center-aligned values differ only in which compare matches set the channel flags (see "Compare match"). |
| 5 | ARPE | Auto-reload preload enable. |
| 6 | UDIS | Update disable. |
| 7 | URS | Update request source. |
| 9:8 | FDIV | Filter sample divider (see "Capture input path"). |
| 31:10 | (reserved) | Read 0, writes ignored. |

### EVT (0x10, write only)

A write to EVT stores nothing. Each 1 in PWDATA bits 10:0 requests an event on that edge; 0 bits, and bits 31:11, do nothing.

| Bits | Name | Event |
|---|---|---|
| 3:0 | CCG | Bit n = 1: while CCS[n] = 1, a software capture of channel n (see "Capture events"); while CCS[n] = 0, CCF[n] is set and nothing else happens. |
| 7:4 | CFL | Bit 4 + n = 1: flush of the capture FIFO of channel n (see "Capture FIFO"). |
| 8 | UG | 1: software update (see "Events"). |
| 9 | TG | 1: software trigger (see "Events"). |
| 10 | BG | 1: software fault (see "Fault and main output enable"). |

### SMC (0x28)

| Bits | Name | Meaning |
|---|---|---|
| 1:0 | TSEL | Trigger channel: the number of the channel whose pin capture is the trigger and whose selected input is the gate. |
| 2 | TSTART | A trigger sets CEN. |
| 3 | TRST | A trigger is a restart. |
| 4 | TGATE | Gated mode: the prescaler steps only while the gate is open. |
| 5 | TCLK | External clock mode: the prescaler steps only on triggers. |
| 6 | TINV | Gate polarity: the gate is open while the selected input of channel TSEL differs from TINV. |
| 31:7 | (reserved) | Read 0, writes ignored. |

TSTART, TRST, TGATE and TCLK are independent and can be set in any combination.

### BDT (0x2C)

| Bits | Name | Meaning |
|---|---|---|
| 7:0 | DT | Dead time, in clock cycles (see "Dead-time generator"). |
| 9:8 | CPL | Bit 8 + p = 1: pair p is in complementary mode (see "Output pins"). |
| 10 | BKE | Fault input enable. |
| 11 | BKP | Fault input active level. |
| 12 | AOE | Automatic output enable: an update event sets MOE. |
| 13 | MOE | Main output enable. Also changed by hardware (see "Fault and main output enable"). |
| 15:14 | LOCK | Lock level (see "Write protection"). |
| 31:16 | (reserved) | Read 0, writes ignored. |

### CCMRn (0x30 + 4n)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CCE | Channel enable: enables the pin output in compare mode and the pin captures in capture mode. |
| 1 | CCS | Channel mode: 0 = compare, 1 = capture. |
| 2 | POL | Output polarity: 1 = the pin is inverted. |
| 3 | OIS | Output idle level: the pin level while MOE = 0. |
| 6:4 | OCM | Output mode preload (see "Compare value and output mode"). |
| 7 | CCPE | Compare preload enable: the compare value and the output mode are loaded at the update event. |
| 8 | OCCE | Reference clear enable (see "Reference clear"). |
| 9 | ICX | Input select: 0 = the channel's own filtered input, 1 = the filtered input of the paired channel. |
| 11:10 | EDGE | Capture edge select: bit 10 = 1 selects rising edges, bit 11 = 1 selects falling edges. |
| 13:12 | ICPSC | Capture prescaler (see "Capture events"). |
| 15:14 | ICW | Capture FIFO watermark for the channel flag (see "Capture FIFO"). |
| 19:16 | ICF | Filter length (see "Capture input path"). |
| 20 | FOVW | Capture FIFO overwrite: 0 = a capture that finds the FIFO full is lost, 1 = it replaces the oldest word (see "Capture events"). |
| 31:21 | (reserved) | Read 0, writes ignored. |

All 21 bits are stored and read back in both channel modes. A rule uses a field with its stored value in both channel modes, unless the rule itself has a condition on CCS[n].

### CCRn (0x40 + 4n)

Each channel has a 32-bit compare preload register, CCRn (reset 0), and a capture FIFO; both are reached at this offset.

- While CCS[n] = 0: a write to CCRn stores PWDATA in the preload register, and PRDATA shows the preload register.
- While CCS[n] = 1: a write to CCRn does nothing, PRDATA shows the FIFO word at the read position (see "Capture FIFO"), and the preload register keeps its value.

### CSTAT (0x50, read only)

| Bits | Name | Meaning |
|---|---|---|
| 2:0 | LVL0 | LVL[0], the number of words in the capture FIFO of channel 0 (0 to 4). |
| 6:4 | LVL1 | LVL[1]. |
| 10:8 | LVL2 | LVL[2]. |
| 14:12 | LVL3 | LVL[3]. |
| 3, 7, 11, 31:15 | (reserved) | Read 0. |

## Working state

The rules use the following state in addition to the registers of the map. It is not readable, except FLT (in PINS), LVL (in CSTAT) and the FIFO words (through CCRn).

| Name | Width | Reset | Meaning |
|---|---|---|---|
| PSC_A | 16 | 0 | Active prescaler value. |
| PCNT | 16 | 0 | Prescaler counter. |
| ARR_A | 32 | 0xFFFFFFFF | Active auto-reload value. |
| RCNT | 8 | 0 | Repetition counter. |
| CCR_A[n] | 32 | 0 | Active compare value of channel n. |
| OCM_A[n] | 3 | 0 | Active output mode of channel n. |
| REF[n] | 1 | 0 | Output reference of channel n. |
| RCL[n] | 1 | 0 | Reference clear hold of channel n. |
| SYN[n] | 1 | 0 | Synchronized `cap_i[n]`. |
| FLT[n] | 1 | 0 | Filtered `cap_i[n]`. |
| FCNT[n] | 4 | 0 | Filter counter of channel n. |
| PREV[n] | 1 | 0 | Previous value of the selected input of channel n. |
| EVC[n] | 3 | 0 | Capture edge counter of channel n. |
| FDC | 3 | 0 | Filter sample divider counter. |
| W[n][0] to W[n][3] | 32 each | 0 | Capture FIFO words of channel n. |
| WP[n], RP[n] | 2 each | 0 | Write and read position of the capture FIFO of channel n. |
| LVL[n] | 3 | 0 | Number of words in the capture FIFO of channel n. |
| MAIN[p], COMP[p] | 1 each | 0 | Main and complementary drive of pair p. |
| DTC[p] | 8 | 0 | Dead-time counter of pair p. |

## Write protection

Some fields are written only under a condition. Like every rule, each condition is evaluated with the values before the edge of the write. A field whose condition does not hold keeps its value; the other fields of the same write are written as usual.

- **CTRL.** A write to CTRL stores PWDATA[4:3] in CMS only if CEN = 0. It stores PWDATA[2] in DIR only if CMS = 0 (see "Direction"). CEN, OPM, ARPE, UDIS, URS and FDIV take PWDATA bits 0, 1, 5, 6, 7 and 9:8 on every write to CTRL.
- **BDT.** LOCK is the 2-bit lock level in BDT bits 15:14. A write to BDT while LOCK = 0 stores PWDATA bits 15:14 and 12:0 in LOCK, AOE, BKP, BKE, CPL and DT. A write to BDT while LOCK ≠ 0 changes none of these six fields. MOE follows its own rules (see "Fault and main output enable") at every lock level. LOCK returns to 0 only by reset.
- **CCMRn.** On a write to CCMRn:
  - CCS[n] takes PWDATA[1] only if CCE[n] = 0, and not (LOCK ≥ 2 and CCS[n] = 0);
  - POL[n] and OIS[n] take PWDATA[2] and PWDATA[3], unless LOCK ≥ 2 and CCS[n] = 0;
  - OCM[n], CCPE[n] and OCCE[n] take PWDATA[6:4], PWDATA[7] and PWDATA[8], unless LOCK = 3 and CCS[n] = 0;
  - CCE[n] and bits 20:9 take PWDATA[0] and PWDATA[20:9] on every write.
- **CCRn.** A write to CCRn stores PWDATA in the compare preload register only while CCS[n] = 0.

## Time base

### Events

On every edge:

- A **trigger** occurs if there is a pin capture of channel TSEL (see "Capture events"), or a write to EVT with PWDATA[9] = 1 (software trigger).
- The **gate is open** if TGATE = 0, or if X[TSEL] ≠ TINV (X is defined under "Capture input path").
- A **prescaler step** occurs if CEN = 1, the gate is open, and (TCLK = 0 or there is a trigger).
- A **count tick** occurs if there is a prescaler step and PCNT = PSC_A.
- An **overflow** occurs if there is a count tick, DIR = 0 and CNT = ARR_A.
- An **underflow** occurs if there is a count tick, DIR = 1 and CNT = 0.
- A **period end** occurs if there is an overflow or an underflow, and RCNT = 0.
- A **software update** occurs on a write to EVT with PWDATA[8] = 1.
- A **restart** occurs if there is a software update, or a trigger while TRST = 1.
- An **update event** occurs if there is a period end or a restart (or both), and UDIS = 0.

### Prescaler

PCNT:

1. On a restart, PCNT takes 0.
2. Otherwise, on a prescaler step: PCNT takes 0 if PCNT = PSC_A, else PCNT + 1.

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

| DIR | CNT | CNT takes, if CMS = 0 | CNT takes, if CMS ≠ 0 |
|---|---|---|---|
| 0 | = ARR_A (overflow) | 0 | CNT − 1 |
| 0 | ≠ ARR_A | CNT + 1 | CNT + 1 |
| 1 | = 0 (underflow) | RLD | 1 |
| 1 | ≠ 0 | CNT − 1 | CNT − 1 |

### Direction

DIR (CTRL bit 2):

1. On a write to CTRL while CMS = 0, DIR takes PWDATA[2].
2. Otherwise, if CMS ≠ 0 and there is a restart, DIR takes 0.
3. Otherwise, if CMS ≠ 0 and there is an overflow or an underflow, DIR is inverted.

### Counter enable

CEN (CTRL bit 0):

1. On a write to CTRL, CEN takes PWDATA[0].
2. Otherwise, on a trigger while TSTART = 1, CEN takes 1.
3. Otherwise, on an update event while OPM = 1, CEN takes 0.

## Capture input path

This path works on every edge for every channel, whatever CCS[n], CCE[n] and CEN are.

- **Synchronizer.** Two registers in series, both reset to 0: on every edge the first takes `cap_i[n]` and the second, SYN[n], takes the first.
- **Sample divider.** FDC takes FDC + 1 on every edge; nothing else changes it. An edge is a **sample tick** if the low FDIV bits of FDC are all 0: every edge for FDIV = 0; FDC[0] = 0 for FDIV = 1; FDC[1:0] = 0 for FDIV = 2; FDC[2:0] = 0 for FDIV = 3. FDC and the sample tick are shared by the four channels.
- **Filter.** On a sample tick:
  1. if SYN[n] = FLT[n], FCNT[n] takes 0;
  2. otherwise, if FCNT[n] ≥ ICF[n], FLT[n] takes SYN[n] and FCNT[n] takes 0;
  3. otherwise FCNT[n] takes FCNT[n] + 1.

  On an edge that is not a sample tick, FLT[n] and FCNT[n] keep their values.
- **Input select.** The selected input X[n] is FLT[n] if ICX[n] = 0, and FLT[m] if ICX[n] = 1 (m is the paired channel). X[n] is not a register: it is the present value of the selected FLT.
- **Edge detector.** PREV[n] takes X[n] on every edge. An edge has a **selected input edge** of channel n if (X[n] = 1, PREV[n] = 0 and CCMRn bit 10 = 1) or (X[n] = 0, PREV[n] = 1 and CCMRn bit 11 = 1).

## Capture channels (CCS[n] = 1)

### Capture events

Channel n is **armed** when CCE[n] = 1 and CCS[n] = 1.

EVC[n]:

1. If channel n is not armed, EVC[n] takes 0.
2. Otherwise, on a selected input edge of channel n, EVC[n] takes EVC[n] + 1 (modulo 8).

A **pin capture** of channel n occurs on an edge where the channel is armed, there is a selected input edge of channel n, and the low ICPSC[n] bits of EVC[n] are all 1: always for ICPSC = 0; EVC[n] bit 0 = 1 for ICPSC = 1; EVC[n] bits 1:0 = 3 for ICPSC = 2; EVC[n] = 7 for ICPSC = 3.

A **software capture** of channel n occurs on a write to EVT with PWDATA[n] = 1 while CCS[n] = 1.

A **capture event** of channel n is a pin capture or a software capture of channel n; both on one edge are one capture event.

A capture event of channel n is **stored** if FOVW[n] = 1, or if LVL[n] < 4 and OVC[n] = 0 (OVC[n] is the overcapture flag, STAT bit 4 + n). Otherwise it is **lost**. A stored capture event is an **overrun** if LVL[n] = 4 and the edge has no pop of channel n (see "Capture FIFO").

- A stored capture event writes CNT into the FIFO (see "Capture FIFO"), and sets CCF[n] if LVL[n] ≥ ICW[n].
- A lost capture event and an overrun set OVC[n].

### Capture FIFO

A **pop** of channel n occurs on a read of CCRn while CCS[n] = 1 and LVL[n] ≠ 0. A **flush** of channel n occurs on a write to EVT with PWDATA[4 + n] = 1.

On a stored capture event of channel n, the word W[n][WP[n]] takes CNT. The words change at no other time.

WP[n], RP[n] and LVL[n]:

1. If CCS[n] = 0, or on a flush of channel n, all three take 0.
2. Otherwise:
   - WP[n] takes WP[n] + 1 (modulo 4) on a stored capture event;
   - RP[n] takes RP[n] + 1 (modulo 4) on a pop, and on an overrun;
   - LVL[n] takes LVL[n] + 1 on a stored capture event that is not an overrun, on an edge without a pop; it takes LVL[n] − 1 on a pop on an edge without a stored capture event; otherwise it keeps its value.

While CCS[n] = 1, PRDATA for CCRn shows W[n][RP[n]], whatever LVL[n] is.

A read of CCRn while CCS[n] = 1 and LVL[n] ≤ ICW[n] + 1 clears CCF[n], with or without a pop (see "Flags and interrupt" for a set on the same edge).

## Compare channels (CCS[n] = 0)

While CCS[n] = 1 there are no compare matches of channel n, and CCR_A[n] and REF[n] keep their values.

### Compare value and output mode

CCR_A[n]:

1. On a write to CCRn while CCS[n] = 0 and CCPE[n] = 0, CCR_A[n] takes PWDATA.
2. Otherwise, on an update event while CCS[n] = 0 and CCPE[n] = 1, CCR_A[n] takes CCRn (the preload register).

OCM_A[n]:

1. On a write to CCMRn while CCPE[n] = 0, and not (LOCK = 3 and CCS[n] = 0), OCM_A[n] takes PWDATA[6:4].
2. Otherwise, on an update event while CCS[n] = 0 and CCPE[n] = 1, OCM_A[n] takes OCM[n].

### Compare match

A **compare match** of channel n occurs on an edge that has a count tick, with CCS[n] = 0 and CNT = CCR_A[n].

A compare match sets CCF[n], except on an edge with CMS = 1 and DIR = 0, and except on an edge with CMS = 2 and DIR = 1.

### Reference clear

RCL[n]:

1. If CCS[n] = 0, OCCE[n] = 1 and X[n] = 1, RCL[n] takes 1.
2. Otherwise, on an update event, RCL[n] takes 0.

### Output reference

On an edge with CCS[n] = 0, REF[n]:

1. If OCM_A[n] = 4, REF[n] takes 0. If OCM_A[n] = 5, REF[n] takes 1.
2. Otherwise, if OCCE[n] = 1 and (X[n] = 1 or RCL[n] = 1), REF[n] takes 0.
3. Otherwise REF[n] follows OCM_A[n]:

| OCM_A | Name | REF[n] |
|---|---|---|
| 0 | Frozen | keeps its value |
| 1 | Set on match | takes 1 on a compare match of channel n, else keeps its value |
| 2 | Clear on match | takes 0 on a compare match of channel n, else keeps its value |
| 3 | Toggle on match | is inverted on a compare match of channel n, else keeps its value |
| 4 | Force low | (rule 1) |
| 5 | Force high | (rule 1) |
| 6 | PWM mode 1 | takes P[n] |
| 7 | PWM mode 2 | takes NOT P[n] |

P[n] is 1 if (DIR = 0 and CNT < CCR_A[n]) or (DIR = 1 and CNT ≤ CCR_A[n]), and 0 otherwise. Rules 1 and 2, and modes 6 and 7, act on every edge with CCS[n] = 0, with or without a count tick and whatever CEN and CCE[n] are.

## Output stage

### Dead-time generator

Each pair p has a generator that works on every edge, whatever CPL, MOE and the channel modes are. With R = REF[2p], the output reference of the even channel of the pair:

1. If MAIN[p] = 1 and R = 0: MAIN[p] takes 0; and if DT = 0, COMP[p] takes 1, otherwise DTC[p] takes DT.
2. Otherwise, if COMP[p] = 1 and R = 1: COMP[p] takes 0; and if DT = 0, MAIN[p] takes 1, otherwise DTC[p] takes DT.
3. Otherwise, if MAIN[p] = 0 and COMP[p] = 0: if DTC[p] > 1, DTC[p] takes DTC[p] − 1; otherwise DTC[p] takes 0, MAIN[p] takes R and COMP[p] takes NOT R.

### Output pins

The drive D[n] of channel n is REF[n] while the CPL bit of its pair is 0. While the CPL bit of pair p is 1, D[2p] is MAIN[p] and D[2p + 1] is COMP[p].

On every edge, `pwm_o[n]`:

1. takes 0 if CCE[n] = 0 or CCS[n] = 1;
2. otherwise takes OIS[n] if MOE = 0;
3. otherwise takes D[n] XOR POL[n].

## Fault and main output enable

A **fault** occurs on an edge if BKE = 1 and FLT[3] = BKP, or on a write to EVT with PWDATA[10] = 1 (software fault, whatever BKE is).

MOE (BDT bit 13):

1. On a fault, MOE takes 0.
2. Otherwise, on a write to BDT, MOE takes PWDATA[13].
3. Otherwise, on an update event while AOE = 1, MOE takes 1.

## Flags and interrupt

STAT, IEN and MIS use the same bit positions:

| Bits | Name | Set by |
|---|---|---|
| 3:0 | CCF | Bit n: a compare match of channel n (with the two exceptions under "Compare match"); a stored capture event of channel n with LVL[n] ≥ ICW[n]; a write to EVT with PWDATA[n] = 1 while CCS[n] = 0. |
| 7:4 | OVC | Bit 4 + n: a lost capture event of channel n; an overrun of channel n. |
| 8 | UIF | An update event on an edge that has a period end; any update event while URS = 0. |
| 9 | TIF | A trigger. |
| 10 | BIF | A fault. |
| 31:11 | (reserved) | Read 0, writes ignored. |

- **Clearing.** A write to STAT clears each flag whose PWDATA bit is 1 and does not change the others. A read of CCRn while CCS[n] = 1 and LVL[n] ≤ ICW[n] + 1 clears CCF[n], and only that flag.
- **Set wins.** A flag that is set and cleared on the same edge is 1 after the edge.
- A flag with no set and no clear on an edge keeps its value.

IEN is a plain 11-bit read/write register. MIS reads STAT AND IEN and is not a register of its own.

`IRQ` is a register: on every edge it takes 1 if (STAT AND IEN) is not zero, and 0 otherwise.

## Limit values

- **Counter wrap.** CNT + 1 and CNT − 1 wrap as stated under "Conventions". Such a wrap is not an overflow or an underflow unless the conditions under "Events" hold.
- **Small counters.** FDC and EVC[n] wrap from 7 to 0, WP[n] and RP[n] from 3 to 0. PCNT, RCNT, FCNT[n], LVL[n] and DTC[p] change only as their rules state.
- **Values 0 and 1.** PSC_A, ARR_A, RCR, DT, ICF[n], ICPSC[n], ICW[n] and FDIV have no special handling at 0 or 1: the rules apply to these values as written.
- **FIFO full and empty.** The conditions LVL[n] < 4, LVL[n] = 4 and LVL[n] ≠ 0 in the capture rules use the level before the edge, whatever else happens on that edge. LVL[n] is never above 4.

## Reset

While PRESETn = 0, all state holds its reset value, taken as soon as PRESETn falls (no clock edge is needed), and rising edges of PCLK and bus transfers have no effect. Reset values: ARR and ARR_A are 0xFFFFFFFF; every other register of the map, the four compare preload registers, every item under "Working state", both synchronizer registers of each channel, `pwm_o` and `IRQ` are 0. PREADY is 1 and PRDATA keeps showing the selected register (at its reset value) during reset. The first rising edge of PCLK after PRESETn has returned to 1 is a normal edge. PRESETn is expected to change away from rising edges of PCLK.
