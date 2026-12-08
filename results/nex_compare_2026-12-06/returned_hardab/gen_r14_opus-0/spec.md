# gen_timer: 32-bit general-purpose timer with four capture/compare channels, APB interface

A microcontroller-style general-purpose timer. A 16-bit prescaler divides PCLK into counter ticks, and a 32-bit counter counts up, down, or up and down (center-aligned) between 0 and an auto-reload value. The prescaler, auto-reload and compare values are written to preload registers and copied into active registers at an update event. An update event comes from the counter wrapping, from software, or from a capture on channel 0. Each of the four channels works either as a compare/PWM output on `pwm_o[n]` or as a capture input on `cap_i[n]` (synchronizer, sample-count filter, edge select, capture prescaler). Status flags are write-1-to-clear and drive one interrupt output. Software controls the block through an APB3 slave port.

The file `gen_r14_opus.v` contains these modules: `gen_timer` (top: APB registers, flags, interrupt), `gtm_timebase` (prescaler, counter, preload registers, update events), `gtm_channel` (one capture/compare channel; four instances), `gtm_capin` (capture filter, edge select and capture prescaler) and `gtm_sync2` (two-flop synchronizer). Tests use only the top-level ports.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes only on rising edges of PCLK. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only PADDR[11:2] is decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB interface"). |
| PREADY | out | 1 | Always 1. |
| cap_i | in | 4 | Capture inputs; bit n belongs to channel n. May change at any time (they are synchronized inside). |
| pwm_o | out | 4 | Channel outputs; bit n belongs to channel n (see "Compare and PWM output"). |
| IRQ | out | 1 | Interrupt request, a register (see "Flags and interrupt"). |

Reset values of the outputs: `pwm_o` = 0, `IRQ` = 0, `PREADY` = 1; `PRDATA` shows the reset value of the register selected by PADDR.

## Conventions

- An **edge** is a rising edge of PCLK while PRESETn = 1. A **cycle** is the time from one edge to the next. "During a cycle" means the values registers hold after the edge that starts the cycle.
- "At the end of cycle C" means on the edge that ends C; the new value is visible from the next cycle on.
- Every rule evaluated on an edge uses the values during the cycle that edge ends (before the edge), unless the rule says "after the edge".
- **Write cycle**: the access cycle of an APB write (PSEL = 1, PENABLE = 1, PWRITE = 1). **Read cycle**: the access cycle of an APB read (PSEL = 1, PENABLE = 1, PWRITE = 0). A register "is written in a cycle" when that cycle is a write cycle whose PADDR selects it.
- Numbers like `0x10` are hexadecimal. Counter comparisons (`<`, `>=`) are unsigned.

## APB interface

- **Transfers.** Every transfer has a setup cycle (PSEL = 1, PENABLE = 0) followed by an access cycle (PSEL = 1, PENABLE = 1). PREADY is always 1, so every transfer completes in its access cycle. There is no error response.
- **Address decode.** The register is selected by PADDR[11:2]. PADDR[31:12] and PADDR[1:0] are ignored: for example 0x0000_1004, 0xFFFF_0004 and 0x0000_0006 all select IER.
- **Writes** take effect at the end of the write cycle. The selected register takes the low bits of PWDATA as described for that register. Cycles that are not write cycles never write, whatever PADDR, PWDATA and PWRITE carry. Writes to unmapped addresses and to ID do nothing. Reserved bits ignore writes.
- **Reads.** PRDATA is combinational and depends only on PADDR[11:2] and register contents, in **every** cycle, whether or not a transfer is in progress and whatever PSEL, PENABLE and PWRITE are. It shows the selected register's value during that cycle, zero-extended to 32 bits; reserved bits read 0. EGR and every unmapped address read 0.
- **Read side effect.** The only one: a read cycle that selects CCRn while channel n is in capture mode clears CCnF (see "Flags and interrupt"). Setup cycles, write cycles, idle cycles and PRDATA itself never have side effects.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x000 | CTRL | 9 | RW | 0x000 | Control (see "CTRL"). Bit 4 (DIR) ignores writes while CMS ≠ 0. |
| 0x004 | IER | 9 | RW | 0x000 | Interrupt enables. Bit i enables SR bit i. |
| 0x008 | SR | 9 | R/W1C | 0x000 | Status flags (see "SR and IER bits"). Writing 1 clears a bit; writing 0 has no effect. |
| 0x00C | EGR | 9 | W | — | Event generation (see "EGR"). Reads 0. |
| 0x010 | CNT | 32 | RW | 0x0000_0000 | Counter. Reads return the current counter value. |
| 0x014 | PSC | 16 | RW | 0x0000 | Prescaler preload register (written from PWDATA[15:0]). |
| 0x018 | ARR | 32 | RW | 0xFFFF_FFFF | Auto-reload preload register. |
| 0x01C | — | — | — | — | Unmapped. |
| 0x020 + 4n | CHnCR | 16 | RW | 0x0000 | Channel n configuration, n = 0 to 3 (0x020, 0x024, 0x028, 0x02C). Bit 7 is reserved. |
| 0x030 + 4n | CCRn | 32 | RW in compare mode, R in capture mode | 0x0000_0000 | Channel n capture/compare register, n = 0 to 3 (0x030, 0x034, 0x038, 0x03C). |
| 0x0FC | ID | 32 | R | 0x4754_0101 | Identification constant. |

Every other offset in 0x000 to 0xFFF (0x01C, 0x040 to 0x0F8, 0x100 to 0xFFC) is unmapped: it reads 0 and ignores writes.

The timer also has registers that are not readable: the active prescaler value P, the prescaler counter, the active auto-reload value A, each channel's active compare value Cn and output reference Rn, and each channel's capture input state. Their rules are given below; they are observable through CNT, SR, CCRn, `pwm_o` and IRQ.

### CTRL (0x000)

| Bits | Name | Meaning |
|---|---|---|
| 0 | CEN | Counter enable. Cleared by hardware in one-pulse mode (see "One-pulse mode"). |
| 1 | UDIS | Update disable: 1 = no loading update events and no UIF; reinitializations still happen (see "Update events and preload"). |
| 2 | URS | Update request source: 1 = a reinitialization does not set UIF. |
| 3 | OPM | One-pulse mode. |
| 4 | DIR | Direction: 0 = up, 1 = down. Writable only while CMS = 0 (see "Direction"). |
| 6:5 | CMS | 0 = edge-aligned; 1, 2, 3 = center-aligned modes 1, 2, 3. |
| 7 | ARPE | Auto-reload preload enable. |
| 8 | CAPRST | 1 = every channel 0 capture reinitializes the counter. |
| 31:9 | — | Reserved. |

A CTRL write sets bits 0 to 3 and 5 to 8 from PWDATA[8:0]. Bit 4 follows "Direction".

### SR and IER bits (0x008, 0x004)

| Bit | SR flag | Set by |
|---|---|---|
| 0 to 3 | CCnF (bit n) | Channel n compare match or capture (see "Compare and PWM output", "Capture"). |
| 4 to 7 | CCnOF (bit 4 + n) | Channel n overcapture (see "Capture"). |
| 8 | UIF | Update (see "Update events and preload"). |
| 31:9 | — | Reserved. |

IER has the same layout: bit i of IER enables SR bit i onto IRQ. A write to IER sets all nine bits from PWDATA[8:0].

### EGR (0x00C)

| Bit | Name | Effect of writing 1 |
|---|---|---|
| 0 to 3 | CCnG (bit n) | Software capture/compare event on channel n, in the write cycle (see "Compare and PWM output" and "Capture"). |
| 8 | UG | Software reinitialization, in the write cycle (see "Update events and preload"). |
| 7:4, 31:9 | — | Ignored. |

Bits written 0 do nothing. One EGR write can carry several 1 bits; each acts as described, all in the same write cycle. EGR stores nothing and reads 0.

### CHnCR (0x020 + 4n)

| Bits | Name | Meaning |
|---|---|---|
| 0 | EN | Channel enable. Compare mode: output enable for `pwm_o[n]`. Capture mode: capture input enable. |
| 1 | MODE | 0 = compare/PWM output, 1 = capture input. |
| 4:2 | OCM | Output mode (compare mode). |
| 5 | PE | CCRn preload enable (compare mode). |
| 6 | POL | Output polarity (compare mode): 1 inverts `pwm_o[n]`. |
| 7 | — | Reserved: reads 0, ignores writes. |
| 9:8 | EDGE | Capture edges: bit 8 = rising, bit 9 = falling. 0 = no edge captures (software captures only); 3 = both edges. |
| 11:10 | ICPSC | Capture prescaler: capture on every N-th selected edge, N = 1, 2, 4, 8 for ICPSC = 0, 1, 2, 3. |
| 15:12 | ICF | Capture filter: the filter needs ICF + 1 samples (see "Capture input path"). |
| 31:16 | — | Reserved. |

A CHnCR write sets all fields from PWDATA[15:0] (bit 7 ignored). All fields are stored and read back in both modes; fields that do not apply to the current mode have no effect. The new configuration applies from the cycle after the write cycle. Changing MODE or EN does not change CCRn, Cn, CCnF or CCnOF.

## Prescaler and ticks

The active prescaler value **P** (16 bits, reset 0) is loaded from PSC at loading update events (see "Update events and preload"). Writing PSC changes only PSC. The PSC read value is the PSC register, not P.

The **prescaler counter** (16 bits, reset 0) changes at each edge as follows:

1. if a reinitialization happens in the cycle, it becomes 0;
2. otherwise, if CEN = 1: it becomes 0 if it equals P, and otherwise increments by 1;
3. otherwise (CEN = 0) it holds its value.

A **tick** is a cycle in which CEN = 1 and the prescaler counter equals P. With P = 0, every cycle with CEN = 1 is a tick. The counter steps, and compare matches happen, only in tick cycles.

## Counter

The active auto-reload value **A** (32 bits, reset 0xFFFF_FFFF) is the limit the counter uses. The ARR register is its preload:

- When ARR is written in a cycle with ARPE = 0, ARR and A both take the written value at the end of that cycle.
- When ARR is written in a cycle with ARPE = 1, only ARR takes the written value; the write does not change A.
- Otherwise A changes only at loading update events (see "Update events and preload").
- The ARR read value is the ARR register, not A.

**Counting modes.** CMS = 0 is edge-aligned: DIR = 0 counts up, DIR = 1 counts down. CMS = 1, 2 or 3 is center-aligned: the counter counts up and down, and DIR shows the current direction. The three center-aligned modes count identically. They differ only in which compare matches set the CCnF flags (see "Compare and PWM output").

**CNT at each edge**, in priority order:

1. If a reinitialization happens in the cycle, CNT becomes the reload value if CMS = 0 and DIR = 1, and 0 otherwise.
2. Otherwise, if CNT is written in the cycle, CNT takes PWDATA[31:0].
3. Otherwise, if the cycle is a tick, CNT steps as in the table below.
4. Otherwise CNT holds.

**Step table**: what a tick does, from CMS, DIR, CNT and A during the tick cycle.

| Mode | Condition in the tick cycle | CNT becomes (rule 3) | Wrap event |
|---|---|---|---|
| Edge-aligned up (CMS = 0, DIR = 0) | CNT >= A | 0 | overflow |
| | CNT < A | CNT + 1 | — |
| Edge-aligned down (CMS = 0, DIR = 1) | CNT = 0 | the reload value | underflow |
| | CNT ≠ 0 | CNT − 1 | — |
| Center-aligned, DIR = 0 | CNT >= A | CNT − 1; or 0 if CNT = 0 | peak (DIR becomes 1) |
| | CNT < A | CNT + 1 | — |
| Center-aligned, DIR = 1 | CNT = 0 | 1 | valley (DIR becomes 0) |
| | CNT ≠ 0 | CNT − 1 | — |

Overflow, underflow, peak and valley are the **wrap events**. Whether a tick cycle has a wrap event depends only on that cycle's CMS, DIR, CNT and A. A wrap event therefore also happens when rule 1 or rule 2 decides CNT's new value in that cycle. Its other effects still follow their own rules: the update event and UIF ("Update events and preload"), the DIR change ("Direction") and the one-pulse stop ("One-pulse mode").

None of these rules has a special case for A = 0, A = 0xFFFF_FFFF, CNT > A, or P = 0: the table applies as written.

The **reload value** is the value A has *after* that edge:
- PWDATA[31:0], if ARR is written in that cycle with ARPE = 0;
- otherwise the ARR register value from before the edge, if that cycle has a loading update event;
- otherwise A unchanged.

For example, with P = 0, A = 3 and CEN = 1 throughout:
- up, from CNT = 0: 0, 1, 2, 3, 0, 1, …
- down, from CNT = 3: 3, 2, 1, 0, 3, 2, …
- center-aligned, from CNT = 0 with DIR = 0: 0, 1, 2, 3, 2, 1, 0, 1, …

### Direction

DIR (CTRL bit 4, reset 0) is one bit that both modes use:

- A CTRL write takes PWDATA[4] into DIR only if CMS = 0 during the write cycle (the CMS value from before the write). If CMS ≠ 0, the DIR bit of the write is ignored, even if the same write sets CMS to 0.
- While CMS ≠ 0, at the end of a cycle with a reinitialization, DIR becomes 0. Otherwise it becomes 1 at the end of a cycle with a peak, and 0 at the end of a cycle with a valley.
- While CMS = 0, only CTRL writes change DIR.
- Changing CMS does not change DIR.

## Update events and preload

**Reinitialization.** A reinitialization happens in a cycle that has either of these:
- (a) an EGR write with UG (bit 8) = 1;
- (b) a channel 0 capture (hardware or software, see "Capture") while CAPRST = 1.

At the end of that cycle:
- the prescaler counter becomes 0;
- CNT is set by rule 1 of "Counter";
- DIR becomes 0 if CMS ≠ 0.

A reinitialization happens whatever CEN and UDIS are. It does not change CEN.

**Loading update event.** A cycle has a loading update event when UDIS = 0 and the cycle has a wrap event, a reinitialization, or both (two sources in one cycle make a single event). At the end of a cycle with a loading update event:
- P takes the PSC register value from before the edge. A PSC write in the same cycle reaches P only at a later loading update event.
- A takes the ARR register value from before the edge. The exception: if ARR is written in that cycle with ARPE = 0, A takes the written value.
- In every channel, in either mode, Cn takes the CCRn register value from before the edge. The exception: if CCRn is written in that cycle while channel n is in compare mode with PE = 0, Cn takes the written value.

While UDIS = 1, wrap events and reinitializations still change CNT, DIR and the prescaler counter as described, but P, A and the Cn are not loaded and UIF is not set.

**UIF** sets at the end of a cycle with UDIS = 0 and at least one of:
- a wrap event;
- a reinitialization while URS = 0.

## One-pulse mode

At the end of a cycle that has a wrap event while OPM = 1, CEN becomes 0. The exception is a CTRL write in that same cycle: then CEN takes PWDATA[0], like the other CTRL bits. A reinitialization does not stop the counter. While CEN = 0 there are no ticks: CNT then changes only by CNT writes and reinitializations, and the prescaler counter changes only by reinitializations.

## Channels

Each channel n has:
- its configuration CHnCR;
- the register CCRn;
- an active compare value **Cn** (32 bits, reset 0);
- an output reference **Rn** (reset 0);
- the capture input state (see "Capture input path");
- the flags CCnF and CCnOF.

The channel is in **compare mode** while MODE = 0 and in **capture mode** while MODE = 1. All rules use the configuration during the cycle in question.

**CCRn writes.** In compare mode, a write to CCRn sets CCRn to PWDATA[31:0]. If PE = 0, it also sets Cn to the written value at the same edge. If PE = 1, the write does not change Cn. Otherwise Cn changes only at loading update events (in both modes). In capture mode, CCRn is read-only and writes to it are ignored. CCRn reads return the CCRn register in both modes: the last value written or captured.

### Compare and PWM output

A **compare match** of channel n happens in a cycle where all of these hold:
- the channel is in compare mode;
- the cycle is a tick;
- CNT = Cn.

EN does not matter.

**CCnF in compare mode** sets at the end of a compare-match cycle if CMS and DIR during that cycle satisfy one of:

| CMS | CCnF sets on matches when |
|---|---|
| 0 | always |
| 1 | DIR = 1 |
| 2 | DIR = 0 |
| 3 | always |

An EGR write with CCnG = 1 also sets CCnF at the end of the write cycle when channel n is in compare mode, whatever CMS, DIR, EN and CNT are. Compare mode never sets CCnOF.

**Output reference Rn**, at each edge:
- In capture mode, Rn becomes 0.
- In compare mode, Rn changes according to OCM during the cycle:

| OCM | Name | Rn at the end of the cycle |
|---|---|---|
| 0 | Frozen | holds |
| 1 | Set on match | 1 if the cycle has a compare match, else holds |
| 2 | Clear on match | 0 if the cycle has a compare match, else holds |
| 3 | Toggle on match | inverted if the cycle has a compare match, else holds |
| 4 | Force low | 0 |
| 5 | Force high | 1 |
| 6 | PWM A | 1 if CNT < Cn, else 0 |
| 7 | PWM B | 0 if CNT < Cn, else 1 |

The PWM modes compare CNT and Cn in **every** cycle, not only in ticks. Modes 1 to 3 act on every compare match, whatever CMS and DIR are (the CMS/DIR table above only affects CCnF). EGR.CCnG does not affect Rn.

**Output pin.** `pwm_o[n]` = Rn XOR POL while MODE = 0 and EN = 1, and 0 otherwise. It is combinational from these registers, so it changes right after the edge that changes Rn, POL, EN or MODE.

### Capture input path

Each channel has a two-flop synchronizer (both flops reset 0) that runs in every mode. At every edge the first flop samples `cap_i[n]` and the second takes the first. **S** is the second flop. So the value of `cap_i[n]` sampled at edge k is on S during the cycle that starts at edge k + 1.

A channel is an **enabled capture channel** during a cycle with MODE = 1 and EN = 1. The filter has:
- an output F (reset 0);
- a sample count (4 bits, reset 0);
- a previous-output register F′ (reset 0);
- an edge count (3 bits, reset 0).

At each edge:
- If the channel is not an enabled capture channel during the cycle, F, the sample count, F′ and the edge count all become 0.
- Otherwise:
  - F′ takes F.
  - If S = F, the sample count becomes 0.
  - Otherwise, if the sample count >= ICF, F takes S and the sample count becomes 0.
  - Otherwise the sample count increments by 1.

**Edges.** A cycle is a rising edge when F = 1 and F′ = 0, and a falling edge when F = 0 and F′ = 1. A cycle has a **selected edge** when the channel is an enabled capture channel and either:
- it is a rising edge and EDGE bit 8 = 1, or
- it is a falling edge and EDGE bit 9 = 1.

**Capture prescaler.** Let N = 1, 2, 4, 8 for ICPSC = 0, 1, 2, 3. In a cycle with a selected edge:
- If the edge count >= N − 1, that cycle has a **hardware capture request** and the edge count becomes 0 at its end.
- Otherwise the edge count increments by 1 at its end.

The edge count otherwise holds, except for the clearing to 0 described above. ICF = 0 and ICPSC = 0 are not special cases: the rules apply as written.

### Capture

A **capture** of channel n happens in a cycle where the channel is in capture mode and the cycle has a hardware capture request, an EGR write with CCnG = 1, or both. Both in the same cycle count as one capture. A software capture does not need EN = 1. At the end of a capture cycle:

- CCRn takes CNT as it is during the capture cycle, before any change CNT makes at that edge.
- CCnF becomes 1.
- CCnOF becomes 1 if CCnF was already 1 during the capture cycle.
- For channel 0 with CAPRST = 1, the cycle also has a reinitialization (see "Update events and preload").

Capture mode never sets CCnF from compare matches.

## Flags and interrupt

The SR flags are UIF, CCnF and CCnOF (reset 0). Each sets as described in its section, and then stays 1 until cleared. Neither the end of its condition nor a change of configuration clears it. Flags clear only as follows:

- **SR write.** For every bit of PWDATA[8:0] that is 1, the corresponding flag clears at the end of the write cycle. Bits written 0 do not change, and PWDATA[31:9] is ignored.
- **CCRn read in capture mode.** A read cycle that selects CCRn while channel n is in capture mode clears CCnF at the end of that cycle. It does not clear CCnOF. A read of CCRn in compare mode has no side effect.
- **Setting wins.** If a flag's set condition and a clear land in the same cycle, the flag is 1 after the edge.

**IRQ** is a register (reset 0). At every edge it becomes 1 if (SR AND IER) ≠ 0 during that cycle, and 0 otherwise.

## Same-cycle priorities (summary)

| State | Highest priority first |
|---|---|
| CNT | reinitialization; CNT write; tick step; hold |
| Prescaler counter | reinitialization; count (CEN = 1); hold |
| DIR | CTRL write (only while CMS = 0); reinitialization (only while CMS ≠ 0); peak / valley (only while CMS ≠ 0); hold |
| CEN | CTRL write; one-pulse stop; hold |
| P | loading update event (takes PSC from before the edge); hold |
| A | ARR write with ARPE = 0; loading update event; hold |
| Cn | CCRn write in compare mode with PE = 0; loading update event; hold |
| CCRn | capture (capture mode) and write (compare mode only), which never coincide |
| Flags | set; clear (SR write or CCRn read); hold |
