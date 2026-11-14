# gen_timer: general-purpose 32-bit timer with four capture/compare channels, APB interface

A general-purpose timer of the kind found in microcontrollers. A 16-bit prescaler divides PCLK into counter ticks. A 32-bit counter counts up, down, or up and down (center-aligned) between 0 and an auto-reload value. Each of the four channels either captures the counter when its filtered input pin changes, or compares the counter with a programmed value to drive a compare or PWM output pin. The prescaler, auto-reload and compare values are preloaded and take effect at update events, and software can force an update event. The timer can stop itself at the end of a period (one-pulse mode) and can be started by an input capture on channel 0. Status flags (write 1 to clear, with overcapture flags) and interrupt enables drive one interrupt output. Software controls the timer through an APB3 slave port.

The file `gen_r3_opus.v` contains these modules: `gen_timer` (top: APB registers, flags and interrupt), `gen_timer_base` (prescaler, counter and update events), `gen_timer_chan` (one capture/compare channel, instantiated four times) and `gen_timer_filt` (input synchronizer, filter and transition detector). Tests use only the top-level ports.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register in the block changes only on rising edges of PCLK, apart from reset. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded (see "APB writes and reads"). |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data, combinational (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Capture inputs. Bit i belongs to channel i. They are asynchronous: each is synchronized inside the block (see "Input path"). |
| pwm_o | out | 4 | Channel outputs. Bit i belongs to channel i (see "Channel output"). |
| IRQ | out | 1 | Interrupt request. It is a register (see "Flags and interrupt"). |

## Conventions

- An **edge** is a rising edge of PCLK while PRESETn = 1. A **cycle** is the time from one edge to the next.
- Every rule of the form "on an edge, X becomes Y" uses the values that Y and every condition have **during the cycle that ends at that edge**, that is, the values from before the edge. The new value of X is visible from just after the edge. All registers update together: no rule sees another register's new value from the same edge, except where a rule says so explicitly ("the value A takes at this edge").
- An APB **write in a cycle** means PSEL = 1, PENABLE = 1 and PWRITE = 1 during that cycle. An APB **read in a cycle** means PSEL = 1, PENABLE = 1 and PWRITE = 0 during that cycle. Their effects happen on the edge that ends that cycle. A cycle with PSEL = 1 and PENABLE = 0 (the setup phase) does nothing.
- Channels are numbered 0 to 3. Channel i uses `cap_i[i]`, `pwm_o[i]`, CCMRi and CCRi.
- All register values are unsigned, and every comparison (=, <, ≤, ≥) is an unsigned comparison of the full register widths.

## APB writes and reads

- **PREADY** is always 1: every transfer completes in its first access cycle. There is no error response.
- **Address decoding.** PADDR[11:2] selects the register. PADDR[31:12] and PADDR[1:0] are ignored, so the register map repeats every 0x1000 bytes, and an address that is not a multiple of 4 accesses the register whose word contains it.
- **Writes.** On the edge ending a write cycle, the selected register takes the PWDATA bits listed for it in "Register map". Reserved bits ignore writes. Writes to unmapped addresses and to STAT do nothing. A write to CCRi while channel i is in capture mode does nothing.
- **Reads.** PRDATA is combinational. In every cycle, whether or not a transfer is in progress, it shows the current contents of the register selected by PADDR[11:2]. Reserved bits read 0. EGR and every unmapped address read 0x00000000.
- **Read side effect.** A read of CCRi in a cycle where channel i is in capture mode (CCMRi.CCS = 1) clears flag CCiIF on the edge ending that cycle (subject to the set-wins rule in "Flags and interrupt"). No other read has a side effect.

## Register map

| Offset | Name | Width | Access | Reset value | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 8 | RW | 0x00000000 | Control: counter enable, counting mode, one-pulse mode, ARR preload, update control, trigger start. |
| 0x04 | IER | 8 | RW | 0x00000000 | Interrupt enables. |
| 0x08 | SR | 12 | R, W1C | 0x00000000 | Status flags. Writing 1 to a flag bit clears it; writing 0 has no effect. |
| 0x0C | EGR | 8 | W | (not stored) | Event generation. Reads return 0x00000000. |
| 0x10 | CNT | 32 | RW | 0x00000000 | Counter value. Written from PWDATA[31:0]. |
| 0x14 | PSC | 16 | RW | 0x00000000 | Prescaler preload value. Written from PWDATA[15:0]; reads are zero-extended. |
| 0x18 | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload preload value. Written from PWDATA[31:0]. |
| 0x1C | STAT | 8 | R | 0x00000000 | Counting direction and filtered input levels. |
| 0x20, 0x24, 0x28, 0x2C | CCMR0 to CCMR3 | 12 | RW | 0x00000000 | Channel 0 to 3 configuration. |
| 0x30, 0x34, 0x38, 0x3C | CCR0 to CCR3 | 32 | RW in compare mode, R in capture mode | 0x00000000 | Channel 0 to 3 compare preload value or captured value. Written from PWDATA[31:0]. |

Offsets 0x40 to 0xFFC are unmapped: they read 0 and ignore writes.

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CEN | Counter enable. Besides CTRL writes, hardware can set it (trigger start) and clear it (one-pulse stop); see "Counter enable". |
| 2:1 | MODE | Counting mode: 00 up; 01 down; 10 center-aligned with update events at underflows only; 11 center-aligned with update events at overflows and underflows. |
| 3 | OPM | One-pulse mode. |
| 4 | ARPE | ARR preload enable. |
| 5 | UDIS | Update disable (see "Update events"). |
| 6 | URS | Update request source: 1 = a software update event does not set UIF. |
| 7 | TRGE | Trigger start enable (see "Counter enable"). |
| 31:8 | | Reserved. |

A CTRL write stores PWDATA bits 7:1 into bits 7:1. Bit 0 follows the rules in "Counter enable".

### IER (0x04)

| Bits | Name | Meaning |
|---|---|---|
| 0 | UIE | UIF interrupt enable. |
| 1 | TIE | TIF interrupt enable. |
| 3:2 | | Reserved. |
| 7:4 | CC0IE to CC3IE | Bit 4 + i enables the interrupt of CCiIF. |
| 31:8 | | Reserved. |

### SR (0x08)

| Bits | Name | Meaning |
|---|---|---|
| 0 | UIF | Update flag. |
| 1 | TIF | Trigger flag. |
| 3:2 | | Reserved. |
| 7:4 | CC0IF to CC3IF | Bit 4 + i: channel i capture/compare flag. |
| 11:8 | CC0OF to CC3OF | Bit 8 + i: channel i overcapture flag. |
| 31:12 | | Reserved. |

The set and clear rules of every flag are in "Flags and interrupt".

### EGR (0x0C, write only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | UG | Writing 1 requests a software update (see "Software update"). |
| 3:1 | | Ignored. |
| 7:4 | CC0G to CC3G | Writing 1 to bit 4 + i generates a software event on channel i (see "Capture" and "Compare"). |
| 31:8 | | Ignored. |

EGR stores nothing: a bit written as 1 acts only on the edge ending that write cycle. Bits written as 0 do nothing. One EGR write may set several bits, and each acts as described.

### CNT (0x10), PSC (0x14), ARR (0x18)

CNT reads the counter, and a CNT write loads it (see "Counter writes"). PSC and ARR read and write the **preload** registers. The values the time base actually uses are separate **active** registers that cannot be read (see "Update events").

### STAT (0x1C, read only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | DIR | Counting direction: 0 up, 1 down (see "Direction"). |
| 3:1 | | Reserved. |
| 7:4 | IN0 to IN3 | Bit 4 + i: the filtered level F of channel i (see "Input path"). |
| 31:8 | | Reserved. |

### CCMRi (0x20 + 4i)

| Bits | Name | Compare mode (CCS = 0) | Capture mode (CCS = 1) |
|---|---|---|---|
| 0 | CCS | 0: compare mode. | 1: capture mode. |
| 1 | CCE | Output enable (see "Channel output"). | Capture enable (see "Capture"). |
| 2 | CCP | Output polarity: 0 = `pwm_o[i]` equals the reference level, 1 = its inverse. | Direction: 0 = rises qualify, 1 = falls qualify (ignored when bit 3 = 1). |
| 3 | PE / BD | OCPE: CCRi preload enable (see "Compare"). | Both directions: 1 = rises and falls both qualify. |
| 6:4 | OCM / ICPSC | OCM: output compare mode (see "Compare"). | Bits 5:4 = ICPSC: capture prescaler (see "Capture"). Bit 6 has no effect. |
| 7 | | Reserved. | Reserved. |
| 11:8 | ICF | Input filter length (see "Input path"). | Input filter length. |
| 31:12 | | Reserved. | Reserved. |

A CCMRi write stores PWDATA bits 6:0 and 11:8. These bits read back as written in either mode. What they mean at any time depends on CCS at that time.

### CCRi (0x30 + 4i)

In compare mode, CCRi is the compare **preload** register: writes store PWDATA, and reads return it. In capture mode, CCRi holds the counter value from the last capture: writes do nothing, and reads clear CCiIF (see "APB writes and reads"). Both modes use the same register, so its value is kept when CCS changes.

## Time base

The time base has these hidden registers: the **active prescaler** P (16 bits, reset 0), the **prescaler count** (16 bits, reset 0), and the **active auto-reload** A (32 bits, reset 0xFFFFFFFF). The direction DIR (reset 0) is readable in STAT.

### Prescaler and ticks

On each edge, the prescaler count:
- becomes 0 if UG is written in this cycle (an EGR write with bit 0 = 1), whatever UDIS and CEN are;
- otherwise, if CEN = 1: becomes 0 if it equals P, else increments by 1;
- otherwise (CEN = 0) holds its value.

A **tick** is a cycle in which CEN = 1 and the prescaler count equals P. While CEN stays 1 and nothing resets the count, there is one tick every P + 1 cycles; with P = 0 every cycle is a tick. The prescaler count is not reset when CEN changes, nor by writes to CNT or PSC.

### Counter steps

A **step** happens on the edge that ends a tick, unless A = 0, or UG is written in that cycle, or CNT is written in that cycle. A tick without a step is lost. On a step, the counter CNT changes according to MODE:

- **MODE = 00 (up):** if CNT ≥ A, CNT becomes 0 (an **overflow**); otherwise CNT increments by 1.
- **MODE = 01 (down):** if CNT = 0, CNT becomes the value A takes at this edge (see "Preload") (an **underflow**); otherwise CNT decrements by 1.
- **MODE = 10 or 11 (center-aligned), DIR = 0 (counting up):** if CNT ≥ A − 1, CNT becomes A and DIR becomes 1 (an **overflow**); otherwise CNT increments by 1.
- **MODE = 10 or 11 (center-aligned), DIR = 1 (counting down):** if CNT ≤ 1, CNT becomes 0 and DIR becomes 0 (an **underflow**); otherwise CNT decrements by 1.

(A ≥ 1 on every step, so A − 1 does not wrap.) While A = 0 there are no steps: ticks change nothing, and there are no overflows or underflows. The prescaler keeps running.

CNT changes only by steps, by CNT writes (see "Counter writes") and by UG (see "Software update").

### Direction

DIR is shown in STAT bit 0. On each edge:
- if UG is written in this cycle, DIR becomes 1 if MODE = 01, else 0;
- otherwise, if MODE = 00, DIR becomes 0, and if MODE = 01, DIR becomes 1;
- otherwise (MODE = 10 or 11), DIR changes only on a step, as given in "Counter steps", and holds otherwise.

### Counter writes

A CNT write loads PWDATA into the counter on the edge ending the write cycle. There is no step on that edge, so no overflow or underflow. The write does not change DIR or the prescaler count; they follow their own rules.

## Update events

An **update event** happens on an edge in either of these cases:
- **counter update event:** UDIS = 0, and the step on this edge is an underflow, or is an overflow while MODE is not 10. In MODE = 10, overflows are not update events.
- **software update event:** UDIS = 0, and UG is written in this cycle.

While UDIS = 1 there are no update events of either kind. The counter still overflows and underflows as given in "Counter steps".

On an edge with an update event:
- P takes the PSC register's value from before this edge;
- A takes the ARR register's value from before this edge, except as given in "Preload";
- each channel's active compare value C takes that channel's CCRi value from before this edge. This applies to all four channels, in compare mode and in capture mode alike, except as given in "Compare";
- UIF is set if it is a counter update event, or a software update event while URS = 0;
- if it is a counter update event and OPM = 1, CEN is cleared (see "Counter enable").

### Preload

- A PSC write changes only the PSC register. P changes only at update events.
- An ARR write always stores PWDATA in the ARR register. If ARPE = 0, A also takes PWDATA on the same edge, and this takes priority over an update event on that edge. If ARPE = 1, A changes only at update events.
- **The value A takes at this edge** means: PWDATA if ARR is written in this cycle while ARPE = 0; otherwise the ARR register's value if there is an update event on this edge; otherwise the current value of A.

### Software update

On the edge ending an EGR write with bit 0 (UG) = 1, whatever UDIS is:
- the prescaler count becomes 0 (see "Prescaler and ticks");
- CNT becomes the value A takes at this edge if MODE = 01, and 0 for any other MODE;
- DIR follows the rule in "Direction";
- there is no step on this edge.

If UDIS = 0, this edge also has a software update event, with the effects listed in "Update events". UG itself never changes CEN.

## Counter enable

On each edge, CEN (CTRL bit 0) is decided by the first rule that applies:
1. **Trigger start:** if TRGE = 1 and an input capture happens on channel 0 on this edge (see "Capture"; a software capture by CC0G does not count), CEN becomes 1.
2. **One-pulse stop:** if OPM = 1 and there is a counter update event on this edge, CEN becomes 0.
3. **Software:** if CTRL is written in this cycle, CEN takes PWDATA bit 0.
4. Otherwise CEN holds.

## Input path

Each channel has its own input path. It runs on every edge whatever the channel's mode and CCE are. Only PRESETn resets it.

1. **Synchronizer.** Two registers in series, both reset to 0. The first takes `cap_i[i]` on every edge, and the second takes the first. Call the second one the synchronized input S.
2. **Filter.** A filtered level F (reset 0) and a 4-bit filter count (reset 0). On each edge, with ICF = CCMRi[11:8]:
   - if S = F, the filter count becomes 0;
   - otherwise, if the filter count ≥ ICF, F takes the value of S and the filter count becomes 0;
   - otherwise, the filter count increments by 1.
3. **Transition detection.** A register (reset 0) takes F on every edge. A cycle in which F = 1 and this register is 0 is a **rise**. A cycle in which F = 0 and this register is 1 is a **fall**.

STAT bit 4 + i shows F.

## Capture

A channel is in capture mode while CCMRi.CCS = 1.

**Qualifying transitions.** If CCMRi bit 3 = 1, every rise and every fall of the channel's filtered input qualifies. If bit 3 = 0, only rises qualify when CCP = 0, and only falls qualify when CCP = 1.

**Capture prescaler.** Each channel has a 3-bit transition count (reset 0). Its limit L is 0, 1, 3 or 7 for ICPSC = 0, 1, 2 or 3. On each edge:
- if CCS = 0 or CCE = 0, the transition count becomes 0;
- otherwise, if this cycle has a qualifying transition: if the transition count ≥ L, an **input capture** happens on this edge and the transition count becomes 0; otherwise the transition count increments by 1;
- otherwise the transition count holds.

**Software capture.** An EGR write with bit 4 + i = 1, in a cycle where CCS = 1, causes a capture on channel i on the edge ending that cycle. CCE does not matter, and the transition count does not change. If an input capture and a software capture happen on the same edge, they count as one capture.

**Effects of a capture** (input or software) on the edge where it happens:
- CCRi takes the value CNT has during that cycle (before any step, write or reload on this edge);
- CCiIF is set;
- CCiOF is set if CCiIF was already 1 during that cycle.

## Compare

A channel is in compare mode while CCMRi.CCS = 0.

**Active compare value.** Each channel has a hidden 32-bit active compare value C (reset 0). On each edge:
- if CCRi is written in this cycle while the channel is in compare mode and OCPE (CCMRi bit 3) = 0, C takes PWDATA;
- otherwise, if there is an update event on this edge, C takes CCRi's value from before this edge (in either mode);
- otherwise C holds.

**Match.** A cycle has a **match** on channel i if CEN = 1, CNT = C, and in the previous cycle CNT and C (as they were in that cycle) were not equal. The result of the comparison is recorded on every edge, whatever CEN, CCS and CCE are. For the first cycle after reset, the previous cycle counts as "not equal". CCS and CCE do not affect whether a cycle has a match.

**Flag.** In compare mode, CCiIF is set on the edge ending a cycle with a match, whatever CCE is. An EGR write with bit 4 + i = 1 in a cycle where CCS = 0 sets CCiIF on the edge ending that cycle and has no other effect. Overcapture flags are never set in compare mode.

**Reference level.** Each channel has a reference level R (reset 0). On each edge where CCS = 0 (during the cycle), R changes according to OCM:

| OCM | Mode | R on the edge |
|---|---|---|
| 000 | Frozen | Holds. |
| 001 | Set on match | Becomes 1 if the cycle has a match, else holds. |
| 010 | Clear on match | Becomes 0 if the cycle has a match, else holds. |
| 011 | Toggle on match | Inverts if the cycle has a match, else holds. |
| 100 | Force inactive | Becomes 0. |
| 101 | Force active | Becomes 1. |
| 110 | PWM mode 1 | Becomes 1 if CNT < C, else 0. |
| 111 | PWM mode 2 | Becomes 0 if CNT < C, else 1. |

On edges where CCS = 1, R holds.

### Channel output

`pwm_o[i]` = R XOR CCP while CCS = 0 and CCE = 1, and 0 otherwise. It is combinational from these register values, so it changes just after the edge where R, CCS, CCE or CCP changes.

## Flags and interrupt

Each SR flag changes on an edge as follows. If its set condition holds, it becomes 1, even if a clear condition also holds in that cycle (set wins). Otherwise, if a clear condition holds, it becomes 0. Otherwise it holds.

| Flag | Set condition | Clear conditions |
|---|---|---|
| UIF | A counter update event, or a software update event while URS = 0. | SR write with bit 0 = 1. |
| TIF | TRGE = 1 and an input capture on channel 0 (the trigger start condition of "Counter enable" rule 1, whether or not CEN was already 1). | SR write with bit 1 = 1. |
| CCiIF | Capture mode: a capture (input or software). Compare mode: a match, or an EGR write with bit 4 + i = 1. | SR write with bit 4 + i = 1; a read of CCRi while CCS = 1. |
| CCiOF | A capture while CCiIF = 1 (see "Capture"). | SR write with bit 8 + i = 1. |

IRQ is a register (reset 0). On every edge it takes (UIF AND UIE) OR (TIF AND TIE) OR (CCiIF AND CCiIE for any i), using the flag and enable values from before that edge. The overcapture flags do not affect IRQ.

## Reset state

While PRESETn = 0, all registers hold the reset values in "Register map". The hidden registers hold: P = 0, prescaler count = 0, A = 0xFFFFFFFF, DIR = 0, every active compare value C = 0, every reference level R = 0, and every synchronizer, filter, filter count, transition detection and transition count register 0. The outputs are then: `pwm_o` = 0, IRQ = 0, PREADY = 1, and PRDATA shows the register selected by PADDR.
