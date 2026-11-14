# gen_timer: 32-bit general-purpose timer with four capture/compare channels, APB interface

A microcontroller-style timer. A 32-bit counter, clocked through a 16-bit prescaler, counts up, down or center-aligned (up then down), turning around or wrapping at 0 and at an auto-reload value. Counter wraps produce update events, optionally only every N-th wrap (repetition counter); update events load the preloaded (shadow) copies of the prescaler, auto-reload and compare registers. Four capture/compare channels each either capture the counter on selected edges of a filtered input pin, or compare the counter with a value to drive an output pin (set, clear or toggle on match, forced levels, two PWM modes). There are also a one-pulse mode, a slave mode controller that lets an input pin reset, gate or start the counter, software event generation, write-1-to-clear status flags with overcapture detection, and an interrupt output. Software controls it through an APB3 slave port.

The file `gen_r3_opus.v` contains these modules: `gen_timer` (top: APB registers, flags, interrupt, slave mode controller), `gtm_timebase` (prescaler, counter, repetition counter, update events), `gtm_channel` (one capture/compare channel; four instances), `gtm_sync2` (two-flop synchronizer) and `gtm_filter` (input filter). Tests use only the top-level ports.

## Ports (gen_timer)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes only on rising edges of PCLK, except when PRESETn falls. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: while PRESETn = 0 every register holds its reset value (see "Reset state"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Channel input pins; bit i belongs to channel i. Asynchronous to PCLK. |
| pwm_o | out | 4 | Channel output pins; bit i belongs to channel i (see "Output compare and PWM"). |
| IRQ | out | 1 | Interrupt request, active high (see "Flags and interrupt"). |

There is no PSLVERR: no access reports an error.

## Conventions

- "Edge" means a rising edge of PCLK. A rule "at an edge, X takes Y" uses the values that registers, fields and input pins have **before** that edge (in the clock cycle that the edge ends); X shows its new value after the edge. This holds for every rule in this document unless a rule says otherwise.
- "An APB write to R at an edge" means that edge ends the access cycle of a write transfer to register R.
- Counter arithmetic is modulo 2^32 (0xFFFFFFFF + 1 = 0 and 0 - 1 = 0xFFFFFFFF). All comparisons are unsigned.
- Channel fields are written with the channel number: CCSi is the CCS field of channel i, and so on.
- `pwm_o` and `PRDATA` are combinational from register values (and, for PRDATA, from PSEL, PWRITE and PADDR). `IRQ` is a register.

## APB writes and reads

- **Access cycle:** a cycle with PSEL = 1 and PENABLE = 1. PREADY is always 1, so every transfer ends with its first access cycle.
- **Writes:** at an edge that ends an access cycle with PWRITE = 1, the register selected by PADDR[11:2] takes PWDATA as described for that register. PADDR[31:12] and PADDR[1:0] are ignored: the register map repeats every 4 KB, and an address that is not a multiple of 4 selects the word that contains it. Writes to the unmapped offsets 0x040 to 0xFFC, writes to STAT, and the reserved bits of any write are ignored.
- **Reads:** while PSEL = 1 and PWRITE = 0 (in both the setup and the access cycle of a read transfer), PRDATA shows the current value of the register selected by PADDR[11:2], zero-extended to 32 bits. Reserved bits read 0. EGR and the unmapped offsets 0x040 to 0xFFC read 0. While PSEL = 0 or PWRITE = 1, PRDATA is 0. The bus master samples PRDATA at the edge that ends the access cycle, so a read returns the register value from before that edge.
- **Read side effect:** an access cycle of a read transfer to CCRi while CCSi = 1 (capture mode) clears CCIFi at the edge that ends it (see "Flags and interrupt"). No other read has a side effect.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 7 | RW | 0x00000000 | Counter control. |
| 0x04 | SMCR | 6 | RW | 0x00000000 | Slave mode control. |
| 0x08 | IER | 10 | RW | 0x00000000 | Interrupt enables. |
| 0x0C | SR | 10 | R, W1C | 0x00000000 | Status flags. |
| 0x10 | EGR | 10 | W | reads 0 | Event generation. |
| 0x14 | CCMR | 32 | RW | 0x00000000 | Channel modes, one byte per channel. |
| 0x18 | CCER | 15 | RW | 0x00000000 | Channel enables and polarities, one nibble per channel. |
| 0x1C | CNT | 32 | RW | 0x00000000 | Counter. |
| 0x20 | PSC | 16 | RW | 0x00000000 | Prescaler (preload). |
| 0x24 | ARR | 32 | RW | 0xFFFFFFFF | Auto-reload (preload). |
| 0x28 | RCR | 8 | RW | 0x00000000 | Repetition count. |
| 0x2C | CCR0 | 32 | RW (R in capture mode) | 0x00000000 | Channel 0 capture/compare value. |
| 0x30 | CCR1 | 32 | RW (R in capture mode) | 0x00000000 | Channel 1 capture/compare value. |
| 0x34 | CCR2 | 32 | RW (R in capture mode) | 0x00000000 | Channel 2 capture/compare value. |
| 0x38 | CCR3 | 32 | RW (R in capture mode) | 0x00000000 | Channel 3 capture/compare value. |
| 0x3C | STAT | 9 | R | 0x00000000 | Live input, output and direction status. |

### CTRL (0x00)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CEN | Counter enable. Besides software, set by a trigger in trigger mode and cleared by an update event in one-pulse mode. |
| 1 | UDIS | Update disable: 1 = no update events are generated (see "Repetition counter and update events"). |
| 2 | URS | Update request source: 1 = a re-initialization does not set UIF. |
| 3 | OPM | One-pulse mode. |
| 5:4 | MODE | 00 up, 01 down, 10 center-aligned with updates at both turns, 11 center-aligned with updates at the bottom turn only. |
| 6 | ARPE | Auto-reload preload enable. |
| 31:7 | | Reserved. |

A write stores PWDATA[6:0] in these fields, except that CEN follows the priority in "One-pulse mode" and "Slave mode controller".

### SMCR (0x04)

| Bits | Name | Meaning |
|---|---|---|
| 1:0 | SMS | Slave mode: 00 off, 01 reset mode, 10 gated mode, 11 trigger mode. |
| 3:2 | | Reserved. |
| 5:4 | TS | Trigger source: the channel (0 to 3) whose input path drives the trigger. |
| 31:6 | | Reserved. |

### IER (0x08), SR (0x0C), EGR (0x10)

These three share one bit layout:

| Bit | IER | SR | EGR |
|---|---|---|---|
| 0 to 3 | CCIEi: enable CCIFi | CCIFi: channel i capture/compare flag | CCGi: channel i capture/compare event |
| 4 to 7 | COIEi (bit 4 + i): enable CCOFi | CCOFi (bit 4 + i): channel i overcapture flag | (ignored) |
| 8 | UIE: enable UIF | UIF: update flag | UG: update generation (re-initialization) |
| 9 | TIE: enable TIF | TIF: trigger flag | TG: trigger generation |
| 31:10 | reserved | reserved | ignored |

- **IER** stores PWDATA[9:0].
- **SR** is write-1-to-clear: a write with bit k = 1 clears flag k at that edge, unless the flag is set at the same edge (see "Flags and interrupt"); bits written as 0 leave their flags unchanged.
- **EGR** stores nothing and reads 0. A write with a bit = 1 generates that event at the edge of the write: UG causes a re-initialization ("Re-initialization"), TG a trigger event ("Slave mode controller"), CCGi a channel event ("Input capture", "Output compare and PWM"). Several bits in one write generate all those events at the same edge.

### CCMR (0x14)

Channel i uses bits [8i+7:8i]. All 32 bits are stored and read back. Bit 0 of a channel's byte, CCSi, selects its mode (0 = compare, 1 = capture) and decides what bits 1 to 4 mean. Bit numbers below are within the channel's byte:

| Field | Bits | Used when | Meaning |
|---|---|---|---|
| CCS | 0 | always | Mode select: 0 compare mode, 1 capture mode. |
| OCPE | 1 | CCS = 0 | Compare preload enable. |
| OCM | 4:2 | CCS = 0 | Output compare mode. |
| ICPSC | 2:1 | CCS = 1 | Capture prescaler. |
| ICF | 7:4 | always | Input filter setting. |

The fields overlap: in compare mode bit 1 is OCPE and bits 4:2 are OCM; in capture mode the same bits 2:1 are ICPSC and bit 3 has no effect. The input path of every channel runs in both modes and always takes ICF from bits 7:4, so in compare mode bit 4 is both OCM[2] and ICF[0].

### CCER (0x18)

Channel i uses bits [4i+3:4i]:

| Bit | Name | Compare mode (CCS = 0) | Capture mode (CCS = 1) |
|---|---|---|---|
| 4i | CCEi | Output enable. | Capture enable. |
| 4i + 1 | CCPi | Output polarity: 1 = inverted. | Edge select (with CCNPi). |
| 4i + 2 | CCNPi | No effect on the output. | Edge select (with CCPi). |
| 4i + 3 | | Reserved. | Reserved. |

Bits 31:15 are reserved. CCPi and CCNPi also select the edge for the channel's input path in compare mode, which matters when the channel is the trigger source (see "Channel input path").

### CNT (0x1C), PSC (0x20), ARR (0x24), RCR (0x28)

- **CNT** reads the counter. A write loads PWDATA into it, with the priority given in "Counter".
- **PSC** stores PWDATA[15:0]. It only takes effect when it is copied to the active prescaler at an update event.
- **ARR** stores PWDATA. It takes effect as described in "Auto-reload value".
- **RCR** stores PWDATA[7:0]. It only takes effect when it is copied to the repetition counter.

Reads return the stored register, not the active copies.

### CCR0 to CCR3 (0x2C to 0x38)

In compare mode (CCSi = 0 before the edge), a write stores PWDATA in CCRi. In capture mode (CCSi = 1 before the edge), writes are ignored; CCRi is loaded only by captures. A read returns CCRi (in compare mode this is the written value, not the compare shadow).

### STAT (0x3C)

| Bits | Name | Meaning |
|---|---|---|
| 3:0 | TIi (bit i) | Filtered input level of channel i (see "Channel input path"). |
| 7:4 | OCREFi (bit 4 + i) | Output reference of channel i (see "Output compare and PWM"). |
| 8 | DIR | Counting direction: 0 up, 1 down (see "Counting modes"). |
| 31:9 | | Reserved. |

## Time base

The time base holds, besides CNT and the registers above, these registers that are not readable: the **active prescaler** (16 bits, reset 0), the **prescaler counter** (16 bits, reset 0), the **auto-reload shadow** (32 bits, reset 0xFFFFFFFF), the **repetition counter** (8 bits, reset 0) and the **step marker** (1 bit, reset 0), plus the direction flag DIR shown in STAT.

### Prescaler and ticks

The counter clock is **running** in a cycle where CEN = 1 and, if SMS = 10 (gated mode), the gate is open (see "Slave mode controller"). A **tick** happens at an edge where the counter clock is running and the prescaler counter equals the active prescaler.

At every edge the prescaler counter:
1. becomes 0 at a re-initialization;
2. otherwise, if the counter clock is running: becomes 0 at a tick, and increments otherwise;
3. otherwise holds.

The active prescaler takes PSC at every update event and holds otherwise.

### Auto-reload value

The **active auto-reload value** ARRA is ARR while ARPE = 0, and the auto-reload shadow while ARPE = 1. At every edge the auto-reload shadow takes ARR if ARPE = 0 or an update event happens at that edge, and holds otherwise.

The **reload value** (used by down mode) is ARR if ARPE = 0 or an update event happens at that edge, and the auto-reload shadow otherwise.

### Count steps

A **count step** happens at an edge with a tick where ARRA ≠ 0, unless that edge is a re-initialization or has an APB write to CNT. A tick that is not a count step does not itself change CNT, DIR or the repetition counter and causes no overflow or underflow (a re-initialization or CNT write at that edge still has its own effects, and the prescaler counter still follows its rules).

At every edge the step marker takes 1 if the edge is a count step, and 0 otherwise.

### Counter

At every edge CNT takes, in this priority:
1. at a re-initialization: 0 if MODE = 00, 10 or 11; the reload value if MODE = 01;
2. at an APB write to CNT: PWDATA;
3. at a count step: the next value given in "Counting modes";
4. otherwise its current value.

### Counting modes

At a count step:

| MODE | Condition | CNT becomes | DIR | Event |
|---|---|---|---|---|
| 00 (up) | CNT = ARRA | 0 | | overflow |
| 00 (up) | CNT ≠ ARRA | CNT + 1 | | |
| 01 (down) | CNT = 0 | the reload value | | underflow |
| 01 (down) | CNT ≠ 0 | CNT - 1 | | |
| 10, 11 (center), DIR = 0 | CNT = ARRA | CNT - 1 | becomes 1 | overflow (top turn) |
| 10, 11 (center), DIR = 0 | CNT ≠ ARRA | CNT + 1 | | |
| 10, 11 (center), DIR = 1 | CNT = 0 | 1 | becomes 0 | underflow (bottom turn) |
| 10, 11 (center), DIR = 1 | CNT ≠ 0 | CNT - 1 | | |

An up count from 0xFFFFFFFF to 0 is not an overflow; only the rows marked overflow are.

DIR (reset 0): in MODE 00 and 01, at every edge DIR takes MODE[0]. In MODE 10 and 11, DIR becomes 0 at a re-initialization, changes at the turns given in the table, and holds otherwise.

### Repetition counter and update events

An **update wrap** is an overflow while MODE = 00 or 10, or an underflow while MODE = 01, 10 or 11. In MODE 11 the top turn is not an update wrap.

At every edge the repetition counter:
1. takes RCR at a re-initialization;
2. otherwise, at an update wrap: takes RCR if it is 0, and decrements if it is not 0;
3. otherwise holds.

An **update event** happens at an edge where either:
- an update wrap happens while the repetition counter is 0 and UDIS = 0 (a **counter update**), or
- a re-initialization happens while UDIS = 0.

At an update event the active prescaler takes PSC, the auto-reload shadow takes ARR, and every channel's compare shadow may load (see "Output compare and PWM"). UIF sets at every counter update, and at every re-initialization that happens while UDIS = 0 and URS = 0.

### Re-initialization

A **re-initialization** happens at an edge with an APB write to EGR with UG = 1, and at an edge with a trigger event while SMS = 01 (reset mode). It happens whatever the values of CEN and UDIS. Its effects (prescaler counter, CNT, DIR, repetition counter, and the update event if UDIS = 0) are given in the sections above. An edge that is a re-initialization is not a count step.

## One-pulse mode

At an edge with an update event while OPM = 1, CEN becomes 0. This takes priority over a trigger setting CEN and over the CEN bit of an APB write to CTRL at the same edge; the other CTRL fields of that write are stored normally.

## Slave mode controller

The trigger input is the input path of channel TS (see "Channel input path"). A **trigger event** happens at an edge where channel TS has an edge event, or where an APB write to EGR has TG = 1. The edge event of channel TS uses that channel's CCP and CCNP bits whatever its CCS and CCE bits are.

| SMS | Mode | Behavior |
|---|---|---|
| 00 | off | Trigger events have no effect. |
| 01 | reset | A trigger event is a re-initialization. |
| 10 | gated | The gate is open in a cycle where TI of channel TS is 1 and CCP of channel TS is 0, or TI is 0 and CCP is 1. The counter clock runs only while CEN = 1 and the gate is open. Trigger events have no other effect than setting TIF. |
| 11 | trigger | At a trigger event, CEN becomes 1. This takes priority over the CEN bit of an APB write to CTRL at the same edge (the one-pulse clear still wins over both). |

TIF sets at every trigger event that happens while SMS ≠ 00.

## Channel input path

Every channel runs its input path at every edge, whatever CCSi and CCEi are:

1. **Synchronizer:** two registers (reset 0). At every edge the first takes cap_i[i] and the second takes the first. The second is the synchronized input S.
2. **Filter:** the filtered level TIi (STAT bit i, reset 0) and a 4-bit filter counter (reset 0). ICF is bits [7:4] of the channel's CCMR byte. At every edge: if S = TIi, the filter counter becomes 0; otherwise, if the filter counter equals ICF, TIi takes S and the filter counter becomes 0; otherwise the filter counter increments (15 becomes 0).
3. **Edge detector:** a delayed copy of TIi (reset 0) takes TIi at every edge. In a cycle where TIi = 1 and the delayed copy is 0 there is a rising edge; where TIi = 0 and the delayed copy is 1, a falling edge.
4. **Edge event:** channel i has an edge event at an edge if, in the cycle before it, there is a rising edge and (CCNPi, CCPi) is (0, 0); or a falling edge and (CCNPi, CCPi) is (0, 1); or either edge and CCNPi = 1.

For example, with ICF = 0 and cap_i[i] previously stable, a new level on cap_i[i] that is first sampled at edge t (present before edge t, but not before edge t - 1) becomes TIi at edge t + 2 and, if it is a selected edge, gives an edge event at edge t + 3.

## Input capture

Channel i is **capture-enabled** in a cycle where CCSi = 1 and CCEi = 1.

**Capture prescaler.** Each channel has a 3-bit edge counter (reset 0) and a limit L = 0, 1, 3 or 7 for ICPSC = 00, 01, 10 or 11. At every edge the edge counter becomes 0 if the channel is not capture-enabled; otherwise, at an edge event, it becomes 0 if it equals L and increments otherwise (7 becomes 0); otherwise it holds.

A **capture** of channel i happens at an edge where:
- the channel is capture-enabled, it has an edge event, and its edge counter equals L (hardware capture); or
- an APB write to EGR has CCGi = 1 while CCSi = 1 (software capture; CCEi may be 0).

Both at the same edge are one capture. At a capture, CCRi takes the value CNT has before that edge, CCIFi sets, and CCOFi sets if CCIFi is 1 before that edge.

## Output compare and PWM

Each channel has a **compare shadow** (32 bits, reset 0, not readable). Channel i's **active compare value** is the compare shadow while CCSi = 0 and OCPEi = 1, and CCRi otherwise. At every edge the compare shadow takes CCRi, except when CCSi = 0, OCPEi = 1 and no update event happens at that edge; then it holds.

A **compare match** of channel i happens at an edge where the step marker is 1, CCSi = 0 and CNT equals the active compare value. At a compare match CCIFi sets, whatever OCM is.

The output reference OCREFi (STAT bit 4 + i, reset 0) at every edge takes:

| Condition | OCREFi becomes |
|---|---|
| CCSi = 1 | 0 |
| CCSi = 0, OCM = 000 (frozen) | its current value |
| CCSi = 0, OCM = 001 (active on match) | 1 at a compare match, otherwise its current value |
| CCSi = 0, OCM = 010 (inactive on match) | 0 at a compare match, otherwise its current value |
| CCSi = 0, OCM = 011 (toggle on match) | its inverse at a compare match, otherwise its current value |
| CCSi = 0, OCM = 100 (force inactive) | 0 |
| CCSi = 0, OCM = 101 (force active) | 1 |
| CCSi = 0, OCM = 110 (PWM mode 1) | 1 if CNT < the active compare value, otherwise 0 |
| CCSi = 0, OCM = 111 (PWM mode 2) | 1 if CNT ≥ the active compare value, otherwise 0 |

An APB write to EGR with CCGi = 1 while CCSi = 0 sets CCIFi; it does not change OCREFi, CCRi or CCOFi.

**Output pin:** pwm_o[i] = OCREFi XOR CCPi while CCSi = 0 and CCEi = 1, and 0 otherwise.

## Flags and interrupt

The SR flags (all reset 0) set at these edges:

| Flag | Sets at an edge with |
|---|---|
| CCIFi | a capture of channel i, a compare match of channel i, or an APB write to EGR with CCGi = 1 (either mode). |
| CCOFi | a capture of channel i while CCIFi is 1 before the edge. |
| UIF | a counter update, or a re-initialization while UDIS = 0 and URS = 0. |
| TIF | a trigger event while SMS ≠ 00. |

A flag clears at an edge with an APB write to SR that has its bit = 1. CCIFi also clears at the edge that ends an access cycle of a read transfer to CCRi while CCSi = 1. If a flag is set and cleared at the same edge, it is 1 after the edge. Flags never clear otherwise.

IRQ is a register (reset 0). At every edge it takes 1 if some SR bit and the same IER bit are both 1, and 0 otherwise.

## Reset state

Reset values (taken as soon as PRESETn falls and held while it is 0): CTRL, SMCR, IER, SR, CCMR, CCER, CNT, PSC, RCR and all CCRi are 0; ARR is 0xFFFFFFFF; STAT is 0 (all TIi, all OCREFi and DIR are 0). The hidden registers take the reset values given in their sections: active prescaler 0, prescaler counter 0, auto-reload shadow 0xFFFFFFFF, repetition counter 0, step marker 0, compare shadows 0, synchronizers, filter counters, delayed levels and edge counters 0. The outputs are pwm_o = 0, IRQ = 0, PREADY = 1, and PRDATA as given in "APB writes and reads".
