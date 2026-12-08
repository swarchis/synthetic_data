# gen_spi_tgt: SPI target controller with APB interface

An SPI target (slave) controller. An external SPI controller drives the serial clock `sck_i`, the active-low chip select `cs_n_i` and the serial data `mosi_i`; the block returns serial data on `miso_o`, which it puts on the MISO line only while `miso_oe` is 1. The block samples all three inputs with PCLK. It supports four SCK formats, words of 8, 16 or 32 bits sent most significant or least significant bit first, a 4-entry transmit (TX) FIFO and a 4-entry receive (RX) FIFO, a transmit-arm bit captured when CS falls, an underrun pattern that is sent when the TX FIFO has no data, overflow, underrun and CS-abort flags with error counters, a receive timeout that runs while CS is inactive, and an interrupt output. Software controls the block through an APB3 slave port.

The file `gen_r9_opus.v` contains `gen_spi_tgt` (top: APB registers and read path), `gst_sync2` (pin synchronizer), `gst_fifo4` (FIFO), `gst_engine` (serial engine), `gst_idle_timer` (receive timeout) and `gst_events` (flags, counters and interrupt output). Tests use only the top-level ports.

## Ports (gen_spi_tgt)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register of the block changes only on rising edges of PCLK, called "edges" below. |
| PRESETn | in | 1 | Reset, active low, asynchronous: every register takes its reset value as soon as PRESETn is 0 and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | APB address. |
| PWDATA | in | 32 | APB write data. |
| PRDATA | out | 32 | APB read data. |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, active high. |
| sck_i | in | 1 | SPI serial clock from the controller. |
| cs_n_i | in | 1 | SPI chip select from the controller, active low. |
| mosi_i | in | 1 | Serial data from the controller. |
| miso_o | out | 1 | Serial data to the controller. |
| miso_oe | out | 1 | Output enable for `miso_o`: 1 = the block drives the MISO line with `miso_o`, 0 = the block leaves the line undriven. |

## Reset

While PRESETn is 0: PREADY = 1, IRQ = 0, `miso_o` = 0, `miso_oe` = 0, and PRDATA follows the rule in "APB access" with every register at its reset value. The first edge after PRESETn rises is the first edge on which any register can change. After PRESETn rises, IRQ can first become 1 on the edge given in "Interrupts", and `miso_o` and `miso_oe` can first change on the first transaction start ("Transactions").

## APB access

- **Write edge.** A write happens on an edge with PSEL = 1, PENABLE = 1 and PWRITE = 1 (the write edge). The register selected by PADDR takes its fields from PWDATA on that edge.
- **Read edge.** A read completes on an edge with PSEL = 1, PENABLE = 1 and PWRITE = 0 (the read edge). The only read side effect, the RXDATA pop, happens on the read edge.
- **PRDATA** is combinational. While PSEL = 1 and PWRITE = 0 it shows the register selected by PADDR as that register stands after the most recent edge; at all other times it is 0. A read therefore returns the value from before its own read edge, and a field that changes on edge E is first returned by a read whose read edge is E + 1. This holds for every status field in this document.
- **Decoding.** PADDR[11:2] selects the register; PADDR[31:12] and PADDR[1:0] are ignored. Offsets 0x034 to 0xFFC are unmapped: reads return 0 and writes are ignored.
- Reserved bits read as 0 and ignore writes. Writes to read-only registers and read-only fields are ignored. Write-only registers read as 0.
- **Register values in rules.** A register written on write edge W holds the new value after W, and a read of an RW field returns the last written (or reset) value whether or not the block has started to use it. Every rule in this document that uses a register value or a FIFO state on an edge uses the value from before that edge, so a write on edge W takes part in the block's behavior from edge W + 1 on. The effects marked "on the write edge" in the register table are the exceptions: they happen on the write edge itself.

No register access has any effect other than those listed in the register table.

## Register map

Bits not listed are reserved.

| Offset | Register | Field | Bits | Access | Reset | Write timing | Description and side effects |
|---|---|---|---|---|---|---|---|
| 0x000 | CTRL | EN | 0 | RW | 0 | Used from the edge after the write edge, also during a transaction | Block enable. 0 (reset): disabled, see "Enable". 1: enabled. |
| | | TXARM | 1 | RW | 0 | Captured at each transaction start; a write during a transaction affects the next transaction | Transmit arm. 0 (reset): a transaction that starts while TXARM is 0 does not transmit. 1: it transmits. See "Transmit". |
| 0x004 | FMT | CKMODE | 1:0 | RW | 0 | Captured at each transaction start; a write during a transaction affects the next transaction | SCK format, see "SCK formats and edge numbering". 0 (reset): SCK idles low, MOSI is sampled on odd SCK edges. |
| | | WSIZE | 5:4 | RW | 0 | Captured at each word start; a write during a word affects the next word start | Word size N: 0 = 8 bits (reset), 1 = 16 bits, 2 = 32 bits. A write with PWDATA[5:4] = 3 is rejected for this field: WSIZE keeps its value, and CKMODE and LSBF take the write. |
| | | LSBF | 8 | RW | 0 | Captured at each word start; a write during a word affects the next word start | Bit order. 0 (reset): most significant bit first. 1: least significant bit first. |
| 0x008 | STAT | BUSY | 0 | RO | 0 | — | 1 while a transaction is in progress, see "Transactions". |
| | | ARMED | 1 | RO | 0 | — | The TXARM value captured at the most recent transaction start. |
| | | TXLVL | 6:4 | RO | 0 | — | Number of entries in the TX FIFO, 0 to 4. |
| | | RXLVL | 10:8 | RO | 0 | — | Number of entries in the RX FIFO, 0 to 4. |
| | | BITCNT | 21:16 | RO | 0 | — | Number of sample edges in the current word, 0 to 32, see "Words". |
| 0x00C | CMD | TXFLUSH | 0 | WO | — | On the write edge | Writing 1 flushes the TX FIFO on the write edge, discarding queued transmit data (see "FIFOs" and "Transmit"). Writing 0 does nothing. Reads as 0. |
| | | RXFLUSH | 1 | WO | — | On the write edge | Writing 1 flushes the RX FIFO on the write edge, discarding received words (see "FIFOs"). Writing 0 does nothing. Reads as 0. |
| 0x010 | TXDATA | DATA | 31:0 | WO | — | On the write edge | A write pushes PWDATA into the TX FIFO on the write edge, queueing a word to transmit; the push is rejected when the FIFO is full (see "FIFOs"). Reads as 0. |
| 0x014 | RXDATA | DATA | 31:0 | RO | 0 | — | Returns the oldest RX FIFO entry, or 0 when the RX FIFO is empty. The read edge pops that entry, consuming the received word; a read of an empty RX FIFO changes nothing. |
| 0x018 | UPAT | PATTERN | 31:0 | RW | 0xFFFFFFFF | Used at the next word start that copies UPAT; a copy already made is not changed | Underrun pattern, the word sent when the TX FIFO is empty, see "Transmit". Reset: all ones. |
| 0x01C | WMARK | RXWM | 1:0 | RW | 0 | Used from the edge after the write edge | RX watermark: RXRDY is 1 while RXLVL ≥ RXWM + 1. 0 (reset): RXRDY while the RX FIFO holds 1 or more entries. |
| | | TXWM | 5:4 | RW | 0 | Used from the edge after the write edge | TX watermark: TXREQ is 1 while TXLVL ≤ TXWM. 0 (reset): TXREQ while the TX FIFO is empty. |
| 0x020 | TOCFG | TOLIM | 7:0 | RW | 0 | Used from the edge after the write edge, also while the timer runs | Receive timeout length in ticks, see "Receive timeout". 0 (reset): timeout off. |
| | | TOSCALE | 10:8 | RW | 0 | Used from the edge after the write edge, also while the timer runs | Tick period select, see "Receive timeout". 0 (reset): 1 PCLK cycle per tick. |
| 0x024 | RIS | RXRDY | 0 | RO | 0 | — | Level source, see "Interrupts". |
| | | TXREQ | 1 | RO | 1 | — | Level source, see "Interrupts". 1 after reset because the TX FIFO is empty and TXWM is 0. |
| | | OVF | 2 | W1C | 0 | On the write edge | RX overflow flag. Writing 1 clears OVF and OVFCNT on the write edge, acknowledging the dropped words. Writing 0 does nothing. |
| | | UNF | 3 | W1C | 0 | On the write edge | TX underrun flag. Writing 1 clears UNF and UNFCNT on the write edge, acknowledging the underruns. Writing 0 does nothing. |
| | | ABT | 4 | W1C | 0 | On the write edge | CS-abort flag. Writing 1 clears ABT on the write edge, acknowledging the abort. Writing 0 does nothing. |
| | | TMO | 5 | W1C | 0 | On the write edge | Receive timeout flag. Writing 1 clears TMO on the write edge. Writing 0 does nothing. |
| | | EOT | 6 | W1C | 0 | On the write edge | End-of-transaction flag. Writing 1 clears EOT on the write edge. Writing 0 does nothing. |
| 0x028 | IER | IE | 6:0 | RW | 0 | Used from the edge after the write edge | Interrupt enable, bit k for RIS bit k. 0 (reset): all sources masked. |
| 0x02C | MIS | MIS | 6:0 | RO | 0 | — | Masked status: RIS AND IER. |
| 0x030 | ERRSTAT | OVFCNT | 3:0 | RO | 0 | — | Dropped-word count, see "Interrupts". |
| | | UNFCNT | 11:8 | RO | 0 | — | Underrun count, see "Interrupts". |
| | | ABTBITS | 21:16 | RO | 0 | — | Abort capture: the BITCNT of an aborted word, see "Interrupts". |

## Pin sampling

- The block sees each of `sck_i`, `cs_n_i` and `mosi_i` only as the level the pin has at each edge. A *change* of a pin is an edge at which the pin's level differs from its level at the previous edge; that edge is the change's *sampling edge*. For the first edge after PRESETn rises, the previous levels are taken as `cs_n_i` = 1 and `sck_i` = 0.
- Each pin passes through a synchronizer of 2 flip-flop stages. The block acts on a change of `cs_n_i` or `sck_i` on the change's *action edge*, exactly 2 PCLK cycles after its sampling edge. Every effect of a CS or SCK change described in this document happens on its action edge, unless the rule names a later edge (the push edge in "Receive", the timer in "Receive timeout" and IRQ in "Interrupts").
- When the block takes a MOSI bit for an SCK change, it takes the level `mosi_i` had at that SCK change's sampling edge. `mosi_i` has no other effect.
- **Timing requirements.** `sck_i` must hold each level for at least 4 PCLK cycles: each SCK high time and each SCK low time is seen at 4 or more consecutive edges. Faster SCK is illegal. `cs_n_i` and `mosi_i` have no minimum high or low time.
- **Stopped inputs.** `sck_i` may stop at either level for any time. While a transaction is in progress and SCK does not change, the block keeps its state; there is no SCK timeout. `cs_n_i` may stay at either level for any time.

## Enable

On every edge at which EN is 0, the block ends a transaction in progress without setting EOT or ABT (BUSY = 0, BITCNT = 0, `miso_o` = 0, `miso_oe` = 0), discards a partly received word, and ignores changes of `cs_n_i` and `sck_i`. The FIFOs, flags, counters and all registers keep their values, APB accesses work as described, and a push edge ("Receive") still pushes its word.

## Transactions

The block follows these SPI rules. The controller selects the block by driving `cs_n_i` low for a transfer and deselects it by driving `cs_n_i` high. While the block is selected the controller toggles `sck_i`, starting from the idle level of the SCK format. On every sample edge each side takes the other side's current bit; on every present edge each side puts out its next bit. Consecutive words of a transfer follow each other with no gap in edge numbering.

- **Transaction start.** The action edge of a change of `cs_n_i` from 1 to 0 (a *CS fall*) at which EN is 1 starts a transaction. On that edge BUSY becomes 1, BITCNT becomes 0, ARMED takes TXARM, and the block captures CKMODE for the whole transaction.
- **Transaction end.** The action edge of a change of `cs_n_i` from 0 to 1 (a *CS rise*) at which BUSY is 1 and EN is 1 ends the transaction. On that edge BUSY becomes 0, BITCNT becomes 0, `miso_o` and `miso_oe` become 0, and EOT sets. If 1 ≤ BITCNT ≤ N − 1 before that edge (N is the size of the current word, see "Words"), the end is a *CS abort* and ABT sets. A word whose N-th sample edge has not occurred is discarded. A transaction also ends on an edge at which EN is 0 ("Enable").
- A CS rise while BUSY is 0 has no effect.
- An SCK change is ignored if its action edge is also the action edge of a CS change, or if BUSY is 0.

Same-edge outcomes for BUSY:

| EN before the edge | CS change acted on at the edge | BUSY after the edge |
|---|---|---|
| 0 | any | 0 |
| 1 | CS fall | 1 |
| 1 | CS rise | 0 |
| 1 | none | unchanged |

## SCK formats and edge numbering

CKMODE[1] is the SCK idle level and CKMODE[0] selects which edges sample.

| CKMODE | SCK idle level | Leading change | Sample edges | Present edges |
|---|---|---|---|---|
| 0 | 0 | 0 to 1 | odd | even |
| 1 | 0 | 0 to 1 | even | odd |
| 2 | 1 | 1 to 0 | odd | even |
| 3 | 1 | 1 to 0 | even | odd |

Within a transaction, a *leading* change is an SCK change away from the captured idle level, and a *trailing* change is an SCK change to it. **SCK edge 1** is the first leading change whose action edge comes after the transaction start edge; trailing changes before SCK edge 1 are ignored. From SCK edge 1 on, every SCK change of the transaction is counted and numbered SCK edge 1, 2, 3, and so on in order. "Odd" and "even" in the table refer to these numbers. On a *sample edge* the block takes a MOSI bit ("Receive"); on a *present edge* it puts its next bit on `miso_o` ("Transmit"). An effect said to happen on an SCK edge (a sample edge, a present edge or a word start) happens on that SCK change's action edge.

## Words

A transaction carries a sequence of words. Each word has N bits, set by WSIZE, and a bit order, set by LSBF, both captured at the word's *word start*:

- Word 1 starts on the transaction start edge when CKMODE[0] = 0, and on SCK edge 1 when CKMODE[0] = 1.
- Each later word starts on the first present edge after the N-th sample edge of the previous word.

The j-th sample edge of a word (j = 1 to N) carries word bit N − j when LSBF = 0, and word bit j − 1 when LSBF = 1. The j-th bit a word shows on `miso_o` is the same word bit: N − j when LSBF = 0, j − 1 when LSBF = 1.

BITCNT is 0 at each transaction start, becomes 0 at each word start, increases by 1 on each sample edge, and becomes 0 when the transaction ends.

## Receive

On each sample edge the block takes the MOSI bit ("Pin sampling") into the current word. The N-th sample edge completes the word; its bits above bit N − 1 are 0. Exactly 1 PCLK cycle after the action edge of the N-th sample edge, on the word's *push edge*, the word is pushed into the RX FIFO, whatever EN, BUSY and `cs_n_i` are at that time. A push that the RX FIFO rejects ("FIFOs") drops the word: OVF sets and OVFCNT counts ("Interrupts").

## Transmit

ARMED decides for each transaction whether the block transmits.

**ARMED = 0.** `miso_oe` and `miso_o` are 0 for the whole transaction. The TX FIFO is not used and no underrun is recorded.

**ARMED = 1.** `miso_oe` becomes 1 on the transaction start edge and stays 1 until the transaction ends.

- **Copy.** On each word start the block copies the word to send: the oldest TX FIFO entry if the TX FIFO is not empty, otherwise UPAT. Bits N − 1 to 0 of the copy are sent and the other bits are ignored. On the word start edge `miso_o` shows the copy's first bit.
- **Next bits.** On each later present edge of the same word, `miso_o` shows the copy's next bit.
- **Commit.** On the word's first sample edge: if the copy came from the TX FIFO, that entry is popped from the TX FIFO on that edge; if the copy came from UPAT, UNF sets and UNFCNT counts ("Interrupts"). A TXFLUSH whose write edge is on or after the word start edge and before the word's first sample edge cancels the pop: the copy is still sent, and its first sample edge pops nothing. If the transaction ends before the word's first sample edge, nothing is popped and no underrun is recorded.
- When CKMODE[0] = 1, `miso_o` is 0 from the transaction start edge until SCK edge 1.

`miso_o` changes only on the edges named in this section, on a transaction end, and on edges at which EN is 0.

## FIFOs

Each FIFO has 4 entries of 32 bits. TXLVL and RXLVL show how many entries each holds. On each edge the FIFO acts on its state from before that edge:

| Flush | Pop | Push | FIFO before the edge | Result |
|---|---|---|---|---|
| yes | any | any | any | Empty. The pop and the push have no effect. |
| no | yes | no | not empty | The oldest entry is removed. |
| no | yes | no | empty | No change. |
| no | no | yes | not full | The pushed word is added as the newest entry. |
| no | no | yes | full | The push is rejected. No change. |
| no | yes | yes | empty | The pop has no effect; the pushed word is added. |
| no | yes | yes | 1 to 3 entries | The oldest entry is removed and the pushed word is added. |
| no | yes | yes | full | The oldest entry is removed and the pushed word is added. |

The TX FIFO is pushed by TXDATA writes, popped by commits ("Transmit") and flushed by TXFLUSH. A rejected TXDATA write sets no flag.
The RX FIFO is pushed on push edges ("Receive"), popped by RXDATA read edges and flushed by RXFLUSH.

## Receive timeout

The receive timeout tells software that received words are waiting in the RX FIFO while the controller is not selecting the block. The timer *runs* on an edge if, before that edge, EN = 1, BUSY = 0, RXLVL ≠ 0 and TOLIM ≠ 0. It has a prescaler PS (0 to 1023), a tick count TC (0 to 255) and a done state, all cleared by reset. On each edge:

- If the timer does not run, PS and TC become 0 and the done state clears.
- If it runs and is done, nothing changes.
- If it runs and is not done: if TC ≥ TOLIM, TMO sets and the timer becomes done. Otherwise, if PS ≥ P − 1, PS becomes 0 and TC increases by 1. Otherwise PS increases by 1.

P is the number of PCLK cycles per tick, selected by TOSCALE:

| TOSCALE | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| P | 1 | 2 | 4 | 8 | 16 | 64 | 256 | 1024 |

Worked example, TOLIM = 3 and TOSCALE = 2 (P = 4), counting consecutive edges on which the timer runs: running edges 1 to 3 make PS 1, 2, 3; running edge 4 makes PS 0 and TC 1; running edge 8 makes TC 2; running edge 12 makes TC 3; running edge 13 sets TMO.

## Interrupts

| RIS bit | Name | Type | Meaning |
|---|---|---|---|
| 0 | RXRDY | level | 1 while RXLVL ≥ RXWM + 1. |
| 1 | TXREQ | level | 1 while TXLVL ≤ TXWM. |
| 2 | OVF | sticky | Sets on the push edge of a dropped word ("Receive"). |
| 3 | UNF | sticky | Sets on the first sample edge of a word copied from UPAT ("Transmit"). |
| 4 | ABT | sticky | Sets on a CS abort ("Transactions"). |
| 5 | TMO | sticky | Sets on the edge given in "Receive timeout". |
| 6 | EOT | sticky | Sets on every transaction end caused by a CS rise. |

A level bit shows its condition on the current FIFO levels and WMARK after every edge; RIS writes do not affect it.

A sticky bit sets on the edge of its event and stays 1 until a RIS write with a 1 in its position. No other access, no flush, no change of EN, TXARM, FMT, WMARK, TOCFG or IER, and no FIFO activity clears a sticky bit. Same-edge outcomes for a sticky bit:

| Event on the edge | RIS write with 1 in the bit on the edge | Bit after the edge |
|---|---|---|
| no | no | unchanged |
| yes | no | 1 |
| no | yes | 0 |
| yes | yes | 1 |

**Error counters.** OVFCNT counts OVF events and UNFCNT counts UNF events since the flag was last cleared; each stops at 15. Same-edge outcomes (OVFCNT with RIS bit 2, UNFCNT with RIS bit 3):

| Event on the edge | RIS write with 1 in the flag's bit on the edge | Counter after the edge |
|---|---|---|
| no | no | unchanged |
| yes | no | counter + 1, or 15 if it was 15 |
| no | yes | 0 |
| yes | yes | 1 |

**Abort capture.** On the edge of a CS abort, ABTBITS takes BITCNT from before that edge (the number of sample edges the aborted word received) if ABT is 0 before that edge or a RIS write with bit 4 = 1 happens on that edge; otherwise ABTBITS keeps its value. Clearing ABT does not change ABTBITS.

| CS abort on the edge | ABT before the edge | RIS write with bit 4 = 1 on the edge | ABTBITS after the edge |
|---|---|---|---|
| no | any | any | unchanged |
| yes | 0 | any | BITCNT |
| yes | 1 | no | unchanged |
| yes | 1 | yes | BITCNT |

**Masking and IRQ.** MIS = RIS AND IER. On every edge IRQ takes the OR of the 7 MIS bits as they were before that edge. While its IER bit is 0, a source still sets and clears its RIS bit by the rules above, and its MIS bit is 0. If IER bit k is written 1 on write edge W and RIS bit k is 1 after W, MIS bit k is 1 after W and IRQ becomes 1 on edge W + 1.
