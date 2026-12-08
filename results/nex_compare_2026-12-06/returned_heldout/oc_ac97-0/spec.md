# ac97_top: AC'97 audio controller with Wishbone interface

An AC'97 digital controller. Software writes PCM samples into six output FIFOs and reads recorded
samples from three input FIFOs through a Wishbone slave port; the core exchanges 256-bit frames with an
AC'97 codec over the AC-link (`bit_clk_pad_i`, `sync_pad_o`, `sdata_pad_o`, `sdata_pad_i`), handles
codec register reads and writes, raises interrupts and DMA requests, drives the codec's cold reset,
and detects and wakes a suspended link.

The file contains `ac97_top` and its submodules (`ac97_wb_if`, `ac97_rf`, `ac97_soc`, `ac97_sout`,
`ac97_sin`, `ac97_prc`, `ac97_fifo_ctrl`, `ac97_cra`, `ac97_out_fifo`, `ac97_in_fifo`, `ac97_int`,
`ac97_dma_if`, `ac97_dma_req`, `ac97_rst`). Tests use only the top-level ports. It is Rudolf
Usselmann's OpenCores AC'97 controller, built with all channels and 4-word FIFOs.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| clk_i | in | 1 | System (Wishbone) clock. |
| rst_i | in | 1 | Reset, **active low** (see "Reset"). |
| wb_data_i | in | 32 | Write data. |
| wb_data_o | out | 32 | Read data (registered, see "Wishbone port"). |
| wb_addr_i | in | 32 | Address. |
| wb_sel_i | in | 4 | Byte selects: ignored (every access is 32 bits). |
| wb_we_i, wb_cyc_i, wb_stb_i | in | 1 each | Wishbone write enable, cycle, strobe. |
| wb_ack_o | out | 1 | Acknowledge. |
| wb_err_o | out | 1 | Always 0. |
| int_o | out | 1 | Interrupt. |
| dma_req_o | out | 9 | DMA requests, one per channel (see "DMA requests"). |
| dma_ack_i | in | 9 | DMA acknowledges, same bit order. |
| suspended_o | out | 1 | The AC-link is suspended (bit clock stopped). |
| bit_clk_pad_i | in | 1 | AC-link bit clock from the codec. |
| sync_pad_o | out | 1 | AC-link SYNC. |
| sdata_pad_o | out | 1 | AC-link serial data to the codec. |
| sdata_pad_i | in | 1 | AC-link serial data from the codec. |
| ac97_reset_pad_o_ | out | 1 | Codec cold reset, active low. |

## Clocks and reset

There are two clock domains. The **bit clock domain** (`bit_clk_pad_i`) holds the frame counter, the
frame-timing flags, the output shift register and the input shift register and slot latches; all of them
change on rising edges of `bit_clk_pad_i`, except the input sample register (falling edge, see "Receive
side"). Everything else is in the **system domain** and changes on rising edges of `clk_i`.

A register in one domain that uses a signal from the other domain simply reads its current value at its
own clock edge; only the frame-timing flags `valid` and `in_valid` pass through two-register
synchronizers (see "Frame timing"). Behavior is defined only when no edge of `bit_clk_pad_i`
coincides with a rising edge of `clk_i`, and when `bit_clk_pad_i` stays at each level for at least one
full `clk_i` period (the bit clock is slower than the system clock).

`rst_i` = 0 is reset. Registers described as having a reset value take it **asynchronously** (as soon as
`rst_i` falls) and hold it while `rst_i` = 0; registers described with "no reset" keep following their
normal rules during reset. Unless a register's reset is stated, it has none. If `rst_i` falls at the same
moment as a rising bit clock edge, the registers updated by that edge still use the values from just
before the reset (the reset takes effect right after the edge; a register with a reset value takes its
reset value). If `rst_i` rises at the same moment as a rising bit clock edge, that edge is already outside
reset: the registers it updates follow their normal rules, starting from the reset values.

Registers with no reset are **unknown** at power-up until their rules give them known values. Unknown values
combine like logic X: a 0 in an AND (or a 1 in an OR) decides the result; otherwise the result is unknown.
Where an unknown condition decides whether something happens on an edge, it does not happen: the next
"otherwise" rule is tried, or the register holds. For example, an unknown handshake pulse does not read or
write a FIFO, even on an edge where the handshake unit's own registers change.

## Wishbone port

**Address decoding.** An access is *selected* when `wb_addr_i[31:29]` = 0. Only selected accesses can
start the handshake below (one exception follows from it: a write that starts in the cycle right after the
ACK cycle of a *selected* write is accepted even if it is unselected). Bits [6:2] (the *word number*) choose the target; bits [28:7] and
[1:0] are ignored.

| Word | Byte offset | Write | Read |
|---|---|---|---|
| 0 | 0x00 | CSR | CSR |
| 1 | 0x04 | OCC0 | OCC0 |
| 2 | 0x08 | OCC1 | OCC1 |
| 3 | 0x0C | ICC | ICC |
| 4 | 0x10 | CRAC (starts a codec register access) | CRAC |
| 5 | 0x14 | INTM | INTM |
| 6 | 0x18 | ignored (INTS is read-only) | INTS, and the read clears INTS |
| 7 | 0x1C | ignored | see "Register read value" |
| 8 to 13 | 0x20 to 0x34 | push into output FIFO o3, o4, o6, o7, o8, o9 (in this order) | register read value |
| 14, 15, 16 | 0x38, 0x3C, 0x40 | ignored | input FIFO i3, i4, i6 read data, and the read pops that FIFO |
| 17 to 31 | 0x44 to 0x7C | ignored | register read value |

**Handshake.** The slave works with four internal flags, each updated on every `clk_i` edge (no reset):

- `RD1` takes (not `RD2`) and CYC and STB and (not WE) and selected;
- `RD2` takes `RD` and CYC and STB and (not WE);
- `WR1` takes (not `WR`) and CYC and STB and WE and selected;
- `WR2` takes `WR1` and CYC and STB and WE;

where `RD` = `RD1` and (not `RD2`) and CYC and STB and (not WE), and `WR` = `WR1` and (not `WR2`) and CYC
and STB and WE, both combinational (CYC, STB, WE are `wb_cyc_i`, `wb_stb_i`, `wb_we_i`). `wb_ack_o`
(no reset) takes (`RD` or `WR`) and CYC and STB and (not `wb_ack_o`) on every edge.

So a read is acknowledged in its third cycle. A write is too, except that a write starting in the cycle
right after the ACK cycle of a selected write is acknowledged in its second cycle (`WR1` is already set). A master
holds CYC and STB (and its address and data) until it sees ACK; the transfer ends with the ACK cycle.

**Effects.** The cycle in which `RD` or `WR` is high is the *accept cycle* (the cycle before ACK).

- A write's data is `wb_data_i` as sampled at the edge ending the accept cycle. The write itself happens
  at the edge ending the ACK cycle (one edge later): register writes, CRAC command start, and FIFO
  pushes all happen there.
- A read's data is `wb_data_o` in the ACK cycle. `wb_data_o` (no reset) is a register that, on every
  edge, takes: for word 14, 15 or 16 the input FIFO's output word; for every other address the register
  read value. So it follows the address every cycle, whether or not a transfer is in progress.
- Reading INTS (word 6) clears all INTS bits on the edge ending the accept cycle (the same edge that
  captures the value into `wb_data_o`); any INTS bit that would have been set on that edge is lost.
- Reading word 14, 15 or 16 pops that input FIFO at the edge ending the ACK cycle.
- Whether a write goes to a register at all (word < 8), and which FIFO a push or pop goes to, are decided
  by the word number during the accept cycle. Which register a write to words 0 to 7 reaches is decided by
  address bits [4:2] during the ACK cycle. (The two differ only if the address changes during the ACK
  cycle, for example when a reset makes the master abandon a transfer.)
- These write-edge effects also happen while `rst_i` = 0: registers with a reset value ignore them (they
  hold their reset value), but registers without one still take them.

**Register read value.** It is selected by address bits [4:2] alone: 0 CSR, 1 OCC0, 2 OCC1, 3 ICC,
4 CRAC, 5 INTM, 6 INTS. While bits [4:2] are not 7, the value follows the selected register's current
contents. For bits [4:2] = 7 there is no register: the value is frozen at what it was just before bits
[4:2] became 7, and later changes of that register do not change it (this includes a reset that starts at
the same moment as the address change: the frozen value is the one from before the reset). Address inputs
are assumed to change only between rising edges of `clk_i`.

## Registers

All registers below reset to 0 (asynchronously), except where noted.

- **CSR** (word 0). Read: bit 1 = `suspended_o`, all other bits 0. Write: nothing readable is stored;
  instead two registers (no reset) take, on every edge, "CSR written on this edge with bit 0 = 1"
  (`rst_force`, a cold reset request) and "... with bit 1 = 1" (`resume_req`, a resume request). So each
  is a one-cycle pulse in the cycle after the write (see "Cold reset" and "Suspend and resume").
- **OCC0** (word 1, 32 bits): four output channel configuration bytes: [7:0] o3, [15:8] o4, [23:16] o6,
  [31:24] o7.
- **OCC1** (word 2, 16 bits; written from `wb_data_i[15:0]`, read zero-extended): [7:0] o8, [15:8] o9.
- **ICC** (word 3, 24 bits): input channel configuration bytes: [7:0] i3, [15:8] i4, [23:16] i6.
- **CRAC** (word 4). Written: bit 31 (1 = codec register read, 0 = write), bits [22:16] (codec register
  address) and bits [15:0] (data to write). Read: {bit 31, 8 zeros, bits [22:16], last read data}, where
  "last read data" is a separate 16-bit register (reset 0) loaded when a codec register read completes
  (see "Codec register access"). Bit 31 and bits [22:16] reset to 0. The written data [15:0] goes into
  another separate 16-bit register that has **no reset**: it is unknown until the first CRAC write and
  keeps its value through `rst_i`. It is not readable; it is sent in slot 2 of every frame.
- **INTM** (word 5, 29 bits): interrupt mask.
- **INTS** (word 6, 29 bits): interrupt status (see "Interrupts").

**Channels.** o3, o4, o6, o7, o8, o9 send samples in output slots 3, 4, 6, 7, 8, 9. i3, i4, i6 receive
samples from input slots 3, 4, 6. In the order used for `dma_req_o`/`dma_ack_i` bits and INTS groups,
the channels are: o3, o4, o6, o7, o8, o9, i3, i4, i6 (index 0 to 8). Each configuration byte is:

| Bits | Name | Meaning |
|---|---|---|
| 0 | EN | Channel enable. While 0 the channel's FIFO is held empty (pointers 0). |
| 1 | SRS | 1: also require the codec's per-slot request/valid bit (see "Slot handshake"). |
| 3:2 | MODE | Sample size: 0 = 16 bits (two samples per FIFO word), 1 = 18 bits, 2 = 20 bits (one sample per word). 3 is reserved and must not be used. |
| 5:4 | TH | Threshold select for the channel's interrupt and DMA request (see "FIFO status"). |
| 6 | DMA | DMA request enable. |
| 7 | (none) | Stored, no effect. |

## FIFOs

Every FIFO has 4 words of 32 bits (data has no reset), and a write pointer `wp` and read pointer `rp`
that become 0 on every edge while the channel's EN = 0 and otherwise advance as below. These pointers
and the FIFO flags and output registers below have no reset of their own (EN resets to 0).
A push into a full FIFO, or a pop of an empty one, is not blocked: the pointers move anyway.

**Output FIFO** (o3 to o9). `wp` (3 bits) counts words: a push stores the 32-bit `wb_data_i` value (see
"Effects") at word `wp`[1:0] (even while EN = 0) and increments `wp` (only while EN = 1). `rp` (4 bits)
counts half-words: a *read* (from the slot handshake) adds 1 in 16-bit mode and 2 in the other modes.
The current word is word `rp`[2:1]; in 16-bit mode its low half is the first sample and its high half
the second (`rp`[0] selects the half). On each edge:

- the **slot data** register (20 bits) becomes 0 while EN = 0; otherwise on a read it takes the sample
  at the current position (before the read moves `rp`), left-aligned: 16-bit mode {half, 4 zeros},
  18-bit mode {word[17:0], 2 zeros}, 20-bit mode word[19:0]; otherwise it holds;
- **status** (2 bits) takes (`wp`[1:0] - `rp`[2:1] - 1) mod 4;
- **empty** takes (`rp`+1)[3:1] = `wp` and, in 16-bit mode only, (`rp`+1)[0] = 1 (`rp`+1 computed mod
  16). With `rp` even in the 18/20-bit modes, this means "no sample left unread" (`rp` = 2 x `wp`).

**full** is combinational: `wp`[1:0] = `rp`[2:1] and `wp`[2] != `rp`[3].

**Input FIFO** (i3, i4, i6). `wp` (4 bits) counts half-words: a *write* (from the slot handshake) adds 1
in 16-bit mode and 2 in the other modes. `rp` (3 bits) counts words: a pop adds 1. Every write with
`wp`[0] = 0 (in any mode) saves the received sample's top 16 bits as the *saved half*. In 16-bit mode a
write with `wp`[0] = 0 stores nothing else, and a write with `wp`[0] = 1 stores the word {this sample's
top 16 bits, the saved half} at word `wp`[2:1]. In 18-bit mode each write stores {14 zeros,
sample[19:2]}, in 20-bit mode {12 zeros, sample[19:0]}, at word `wp`[2:1]. Writes save and store even
while EN = 0 (only the pointers are held at 0). (The *sample* is the 20-bit input slot value.) On each edge:

- the **output word** register takes word `rp`[1:0] (this is what a read of word 14/15/16 returns);
- **status** takes (`rp`[1:0] - `wp`[2:1] - 1) mod 4;
- **empty** takes (`wp`[3:1] = `rp`[2:0]) and `wp`[0] = 0 in 16-bit mode, and **0 in the other
  modes** (a quirk of the original core);
- **full** takes `wp`[2:1] = `rp`[1:0] and `wp`[3] != `rp`[2].

## FIFO status: interrupts and DMA

For each channel, define its **level condition** from the channel's TH and its FIFO's status and
*edge flag* (the output FIFO's empty flag, or the input FIFO's full flag):

| TH | Level condition |
|---|---|
| 0 | edge flag or status < 3 |
| 1 | edge flag or status < 2 |
| 2 | edge flag or status = 0 |
| 3 | edge flag |

**Interrupt sources.** Each channel has three interrupt source flags (all reset 0), updated every edge:

- **[0] level:** takes EN and (level condition);
- **[1] underrun:** becomes 1 on an edge with a pop/read of the FIFO while its empty flag is 1, and then
  stays 1 until reset (it is never cleared otherwise);
- **[2] overrun:** becomes 1 on an edge with a push/write while its full flag is 1, then stays 1 until
  reset.

("Read" for an output FIFO and "write" for an input FIFO are the slot handshake's pulses; "push" and
"pop" are the Wishbone accesses.)

**DMA requests.** For channel k: `req_now` = EN and DMA and (level condition), combinational. A register
`r1` (no reset) takes `req_now` and not `dma_ack_i[k]`. `dma_req_o[k]` (reset 0) becomes 1 on an edge
where `r1` and `req_now` and not `dma_ack_i[k]`; otherwise it becomes 0 if `dma_ack_i[k]` = 1; otherwise
it holds.

## Interrupts

INTS bits (all reset 0): 0 codec register read done, 1 codec register write done, then three bits per
channel in channel order: bits 2 to 4 for o3 (level, underrun, overrun), 5 to 7 o4, 8 to 10 o6, 11 to 13
o7, 14 to 16 o8, 17 to 19 o9, 20 to 22 i3, 23 to 25 i4, 26 to 28 i6. On each edge, unless INTS is being
cleared by a read (which wins), each bit whose source is 1 becomes 1; bits never clear otherwise.
`int_o` (no reset) takes OR(INTM AND INTS) on every edge.

## Frame timing (bit clock domain)

A frame is 256 bit clocks. An 8-bit **frame counter** (reset to 255) takes 255 on every rising bit
clock edge where `suspended_o` = 1, and otherwise increments (mod 256). These registers (no reset) are
updated on every rising bit clock edge from the counter value *before* the edge (`c`):

| Register | Takes |
|---|---|
| `ld` | c = 0 |
| `sync_beat` | c <= 15 |
| `valid` | c > 57 (0x39) |
| `le0`, `le1`, `le2`, `le3`, `le4`, `le6` | c = 17, 37, 57, 77, 97, 137 (0x11, 0x25, 0x39, 0x4D, 0x61, 0x89) |
| `in_valid3`, `in_valid4`, `in_valid6` | c > 77, c > 97, c > 137 |

`sync_pad_o` = `sync_beat` OR `sync_resume` (see "Suspend and resume"), combinational.

In the system domain, `valid_s` is `valid` through two registers (`valid_s1` takes `valid`, `valid_s`
takes `valid_s1`, every `clk_i` edge, no reset), and likewise `in_valid3_s`, `in_valid4_s`,
`in_valid6_s`.

## Transmit side

The output shift register is 256 bits: slot 0 (16 bits) followed by slots 1 to 12 (20 bits each). On a
rising bit clock edge with `ld` = 1 it loads all slots at once (values as currently present, see below);
on every other rising edge it shifts by one toward the output, shifting in 0. `sdata_pad_o` is its first
bit (slot 0 bit 15), so a frame's bits go out MSB first, slot by slot. Bit j of a frame (j = 0 is slot 0
bit 15) is on `sdata_pad_o` while the frame counter equals 2 + j (mod 256), counting from the load.

Slot values loaded:

- **Slot 0 (tag):** bit 15 = OR of bits 14 to 6; bit 14 = slot 1 valid (`crac_valid_r`); bit 13 = slot 2
  valid (`crac_wr_r`); bits 12, 11, 9, 8, 7, 6 = the latched handshake flags (`en_l`) of o3, o4, o6, o7,
  o8, o9; bits 10 and 5 to 0 = 0.
- **Slot 1:** bit 19 = CRAC bit 31, bits 18:12 = CRAC address, bits 11:0 = 0.
- **Slot 2:** bits 19:4 = CRAC write data, bits 3:0 = 0.
- **Slots 3, 4, 6, 7, 8, 9:** the slot data register of o3, o4, o6, o7, o8, o9.
- **Slots 5, 10, 11, 12:** 0.

## Receive side

On every falling edge of the bit clock, an input sample register takes `sdata_pad_i` (if `sdata_pad_i`
changes at the same moment as the falling edge, the new value is taken). On every rising
edge, a 20-bit shift register takes {its bits [18:0], the input sample register}. On a rising edge with
`le0` = 1, received slot 0 takes the shift register's bits [15:0]; with `le1`, `le2`, `le3`, `le4`, `le6`,
received slots 1, 2, 3, 4, 6 take all 20 bits (values before that edge's shift). These have no reset.
With the alignment above, received bit j of a frame is the value of `sdata_pad_i` at the falling edge
while the frame counter equals 2 + j: slot 0 is sampled while the counter is 2 to 17, and slot k >= 1
while it is 18 + 20(k - 1) to 37 + 20(k - 1).

In received slot 0, bit 15 is **codec ready**, and bits 12, 11, 9 are the slot-valid tags for input
slots 3, 4, 6. In received slot 1, bits 11, 10, 8, 7, 6, 5 are the codec's slot requests for output
slots 3, 4, 6, 7, 8, 9, **active low** (0 = the codec wants a sample in that slot). Received slot 2
bits 19:4 are codec register read data.

## Slot handshake (system domain)

Each channel has a handshake unit with three registers (no reset): `fe_r`, `en_l` and `en_l2`. Its
inputs are a gate `g` (`valid_s` for output channels; `in_valid3_s`, `in_valid4_s`, `in_valid6_s` for
i3, i4, i6), the channel's EN and SRS, the edge flag (output FIFO empty flag, or input FIFO full flag),
`ready` = received slot 0 bit 15, and `req` (output channels: NOT the channel's slot-request bit in
received slot 1; input channels: the channel's slot-valid tag in received slot 0). Let `ok` = EN and
(not `fe_r`) and `ready` and ((not SRS) or `req`). On each edge:

- `fe_r` takes the edge flag while `g` = 0, and holds while `g` = 1;
- `en_l` becomes 1 if `g` and `ok`; else becomes 0 if (not `g`) and (not `ok`); else holds;
- `en_l2` takes `en_l` and `g`.

The unit's pulse is `en_l` and (not `en_l2`) and `g` (combinational). For an output channel the pulse is
the FIFO *read* (it moves `rp` and loads the slot data register); for an input channel it is the FIFO
*write* of the channel's received slot (3, 4 or 6). So a channel moves at most one sample per high
window of its gate, which is once per frame.

## Codec register access (system domain)

`valid_r` (no reset) takes `valid_s` every edge; `valid_pe` = `valid_s` and not `valid_r`, `valid_ne` =
(not `valid_s`) and `valid_r` (combinational). A write to CRAC sets `we_r` (no reset; it takes "CRAC
written on this edge" every edge). The following registers reset to 0:

- `crac_wr` becomes 1 if `we_r` and CRAC bit 31 = 0; else becomes 0 on `valid_ne`;
- `crac_rd` becomes 1 if `we_r` and CRAC bit 31 = 1; else becomes 0 if `rdd1` and `valid_pe`;
- `rdd1` becomes 1 if `crac_rd` and `valid_ne`; else becomes 0 if `crac_rd` = 0;
- `rdd2` becomes 1 if (`crac_rd` and `valid_ne`) or (`rdd2` and not `rdd3`); else becomes 0 on `rd_done`;
- `rdd3` becomes 1 if `rdd2` and `valid_pe`; else becomes 0 on `rd_done`;

and `rd_done` (no reset) takes `rdd3` and `valid_pe` every edge. On an edge with `rd_done` = 1, the CRAC
"last read data" register takes received slot 2 bits 19:4. `wr_done` = `crac_wr` and `valid_ne`
(combinational). `wr_done` and `rd_done` are the sources of INTS bits 1 and 0.

`crac_valid` = `crac_wr` or `crac_rd`. While `valid_s` = 1, `crac_valid_r` takes `crac_valid` and
`crac_wr_r` takes (`crac_valid` and `crac_wr`) on every edge (no reset; they hold while `valid_s` = 0).
These are tag bits 14 and 13.

## Cold reset

A 6-bit prescaler (reset 0) returns to 0 on an edge where it equals 49 or `rst_force` = 1, otherwise
increments; `ps_tick` = (prescaler = 49), combinational. A 3-bit counter (reset 0) becomes 0 when
`rst_force` = 1, otherwise increments on `ps_tick` while it is not 4. `ac97_reset_pad_o_` (reset 0)
becomes 0 when `rst_force` = 1, otherwise becomes 1 on an edge where the counter is 4, otherwise holds. So after reset or a cold reset request the codec reset is held low for
about 200 `clk_i` cycles.

## Suspend and resume (system domain)

Two registers sample the bit clock every `clk_i` edge (`b1` takes `bit_clk_pad_i`, `b2` takes `b1`, no
reset), and `toggled` (no reset) takes `b1` XOR `b2`. A 6-bit idle counter (reset 0) becomes 0 when
`toggled` = 1, otherwise increments while it is not 33. `suspended_o` (no reset) takes (idle counter =
33) every edge. So `suspended_o` rises when the bit clock has not toggled for a while, and falls shortly
after it toggles again.

`sync_resume` (reset 0) becomes 0 when the resume counter is 5; otherwise becomes 1 on an edge with
`suspended_o` = 1 and `resume_req` = 1; otherwise holds. The 4-bit resume
counter (no reset) becomes 0 while `sync_resume` = 0, and otherwise increments on `ps_tick`. While
`sync_resume` = 1, `sync_pad_o` is 1.
