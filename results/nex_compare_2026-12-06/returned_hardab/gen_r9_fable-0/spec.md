# gen_spi_tgt: SPI target controller with FIFOs and APB interface

An SPI target: the device on an SPI bus that is selected and clocked by an external SPI controller. The controller drives the serial clock `sck_i`, the active-low chip select `cs_n_i` and the data line `mosi_i`; the block drives the data line `miso_o` together with its output enable `miso_oe`. The block has no SPI-side clock domain: it samples the three inputs with PCLK and acts on the transitions it sees. It has four clock modes, words of 8, 16 or 32 bits sent MSB first or LSB first, a 4-word transmit FIFO and a 4-word receive FIFO, a transmit-arm bit, a fill pattern for transmit underrun, a capture register for transactions that end inside a word, a CS-inactive timeout and nine interrupt sources. Software controls it through an APB slave port.

The file contains these modules: `gen_spi_tgt` (top: APB registers, event flags, interrupt), `gen_spi_pins` (input synchronizers and transition detectors), `gen_spi_sync` (synchronizer for one pin), `gen_spi_fifo` (4-word FIFO, used twice), `gen_spi_shift` (transaction engine) and `gen_spi_tmo` (timeout counter). Tests use only the top-level ports.

## Ports (gen_spi_tgt)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Apart from reset, every register changes on rising edges of PCLK only. |
| PRESETn | in | 1 | Reset, active low, asynchronous (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [7:2] are decoded; bits [31:8] and [1:0] are ignored. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB interface"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, active high (see "Interrupts"). |
| sck_i | in | 1 | SPI clock from the controller. |
| cs_n_i | in | 1 | SPI chip select from the controller, active low. |
| mosi_i | in | 1 | SPI data from the controller. |
| miso_o | out | 1 | SPI data to the controller. |
| miso_oe | out | 1 | Output enable for `miso_o`: 1 = the block drives the line. |

## Terms and timing conventions

- **Edge**: a rising edge of PCLK at which PRESETn = 1. Edge E + n is the n-th edge after edge E, so it is exactly n PCLK cycles after E.
- **Before edge E / after edge E**: the value held during the PCLK cycle that ends at E / that begins at E.
- **Sampled on edge E**: an input is read on an edge with the level it has before that edge.
- **"X changes on edge E"**: X has its old value before E and its new value after E. An output pin carries the new value from E on. An APB read that completes on edge E returns the value before E, so the first read that returns the new value is a read that completes on edge E + 1. This holds for every status bit and register field in this document.
- **Same-edge rule**: everything the block does on an edge is decided from the values before that edge (register fields, status bits, FIFO levels and FIFO contents). A write that completes on edge E changes its register on E, so the decisions of edge E still use the old value. Every exception to this rule is stated in the section of the field or event it concerns.
- **N**: the word length in bits selected by CTRL.WLEN.

## Reset

While PRESETn = 0 every register field and status bit has the reset value given in the register map, both FIFOs are empty, IRQ = 0, `miso_o` = 0, `miso_oe` = 0 and PREADY = 1. PRDATA stays combinational (see "APB interface") and shows the reset values. The block's record of earlier pin samples is `sck_i` = 0 and `cs_n_i` = 1. The reset values are taken at the moment PRESETn falls, without a PCLK edge. APB accesses and pin activity have no effect while PRESETn = 0.

Call the first rising edge of PCLK with PRESETn = 1 edge R. Edge R is the first edge on which an APB access can complete and the first edge on which the pins are sampled. The first edge on which each output and status bit can change is:

| Item | First edge |
|---|---|
| Every field written by an APB write, STAT.TXLVL, IFLG.TXLOW, IFLG.RXRERR, IPEND | R |
| IRQ | R + 1 |
| STAT.SEL, STAT.SCKS, STAT.BUSY, STAT.TXON, STAT.TXREM, IFLG.TXUDR, `miso_o`, `miso_oe` | R + 2 |
| STAT.RXBITS | R + 3 |
| IFLG.EOT, IFLG.ABORT, ABTCAP | R + 6 |
| STAT.RXLVL, IFLG.RXRDY, STAT.TORUN | R + 7 |
| IFLG.TOUT, IFLG.TXWERR | R + 8 |
| IFLG.RXOVF | R + 39 |

## APB interface

An APB transfer takes two consecutive PCLK cycles. In the first cycle (setup) the master drives PSEL = 1, PENABLE = 0, and the address, direction and write data. In the second cycle (access) it drives PSEL = 1, PENABLE = 1 and holds the address, direction and write data. PREADY is always 1, so no transfer is extended, and there is no error response.

- An access **completes** on every edge before which PSEL = 1 and PENABLE = 1. It is a write when PWRITE = 1 before that edge and a read when PWRITE = 0. The block uses the PADDR and PWDATA values before that edge. For every delay counted from a register access, cycle 0 is the edge on which the access completes.
- On an edge before which PSEL = 0 or PENABLE = 0, no access completes, whatever the other APB inputs carry.
- PRDATA is combinational. In every cycle, also outside transfers, it is the read value of the register selected by PADDR[7:2], computed from the values held in that cycle. It does not depend on PSEL, PENABLE or PWRITE. A read returns the value PRDATA has before the edge on which the read completes.
- Offsets 0x2C to 0xFC are unmapped: they read 0x00000000 and ignore writes.
- Reserved bits read 0 and ignore writes. Read-only registers and fields ignore writes. Write-only fields read 0.
- No register access has any effect other than those listed in the register table.

## Register map

Access: RW = read and write, RO = read only, WO = write only, W1C = read, and write 1 to clear (writing 0 leaves the bit unchanged).

| Offset | Register | Field | Bits | Access | Reset | Write timing | Read and write side effects |
|---|---|---|---|---|---|---|---|
| 0x00 | CTRL | EN | 0 | RW | 0: disabled, no transaction can start | Immediate. | A write of 0 is a disable write (see "Transactions"): it ends a running transaction without flags and stops the timeout, because software uses it to take the block off the bus. No read side effect. |
| | | TXARM | 1 | RW | 0: the next transaction does not transmit | Immediate. The block uses it only at a transaction start. While a transaction runs, a write changes the field (reads return the written value) and does not change that transaction. | None. |
| | | CKMODE | 3:2 | RW | 0: clock mode 0 | Immediate, except ignored while locked (see "Configuration lock"): the field keeps its value and reads return it. | None. |
| | | WLEN | 5:4 | RW | 0: N = 8 | As CKMODE. In addition a write of 3 is ignored at any time: the field keeps its value. 0: N = 8, 1: N = 16, 2: N = 32. | None. |
| | | LSBF | 6 | RW | 0: MSB first | As CKMODE. 0: MSB first, 1: LSB first. | None. |
| | | (reserved) | 31:7 | RO | 0 | | |
| 0x04 | STAT | BUSY | 0 | RO | 0 | | None. See "Transactions". |
| | | TXON | 1 | RO | 0 | | None. See "Transmit". |
| | | SEL | 2 | RO | 0 | | None. See "Pin sampling". |
| | | SCKS | 3 | RO | 0 | | None. See "Pin sampling". |
| | | TXLVL | 6:4 | RO | 0 | | None. Number of words in the TX FIFO, 0 to 4. |
| | | (reserved) | 7 | RO | 0 | | |
| | | RXLVL | 10:8 | RO | 0 | | None. Number of words in the RX FIFO, 0 to 4. |
| | | TORUN | 11 | RO | 0 | | None. See "CS-inactive timeout". |
| | | (reserved) | 15:12 | RO | 0 | | |
| | | RXBITS | 20:16 | RO | 0 | | None. See "Receive". |
| | | (reserved) | 23:21 | RO | 0 | | |
| | | TXREM | 28:24 | RO | 0 | | None. See "Transmit". |
| | | (reserved) | 31:29 | RO | 0 | | |
| 0x08 | TXD | DATA | 31:0 | WO | reads 0 | Immediate. | A write is a push request to the TX FIFO with PWDATA[31:0], because TXD is the software end of that FIFO (see "FIFOs"). No read side effect. |
| 0x0C | RXD | DATA | 31:0 | RO | 0 | | Reads the oldest word of the RX FIFO, or 0x00000000 when the RX FIFO is empty. A read is a pop request to the RX FIFO, because RXD is the software end of that FIFO (see "FIFOs"). Writes are ignored. |
| 0x10 | FILL | PATTERN | 31:0 | RW | 0xFFFFFFFF: underrun words are all ones | Immediate. The block uses it only at a load (see "Transmit"). While a word loaded from FILL is being presented, a write changes the field (reads return the written value) and does not change that word. | None. |
| 0x14 | IDLECFG | TOCNT | 7:0 | RW | 0: timeout disabled | Immediate. | A write to IDLECFG while STAT.TORUN = 1 restarts the timeout, so that the interval always has the length last written, except on an edge with a transaction start, where the timeout stops instead (see "CS-inactive timeout"). No read side effect. |
| | | TOPRE | 10:8 | RW | 0: prescaler period 1 | Immediate. | As TOCNT. |
| | | (reserved) | 31:11 | RO | 0 | | |
| 0x18 | FIFOC | TXFLUSH | 0 | WO | reads 0 | Immediate. | Writing 1 flushes the TX FIFO, so that software can discard queued words (see "FIFOs"). Writing 0 does nothing. |
| | | RXFLUSH | 1 | WO | reads 0 | Immediate. | Writing 1 flushes the RX FIFO, so that software can discard received words (see "FIFOs"). Writing 0 does nothing. |
| | | (reserved) | 3:2 | RO | 0 | | |
| | | TXWM | 5:4 | RW | 0: TXLOW when the TX FIFO is empty | Immediate, also while a transaction runs. | None. |
| | | (reserved) | 7:6 | RO | 0 | | |
| | | RXWM | 9:8 | RW | 0: RXRDY when the RX FIFO holds 1 or more words | Immediate, also while a transaction runs. | None. |
| | | (reserved) | 31:10 | RO | 0 | | |
| 0x1C | IFLG | RXRDY | 0 | RO | 0 | | None. See "Interrupts". |
| | | TXLOW | 1 | RO | 1 | | None. |
| | | RXOVF | 2 | W1C | 0 | Immediate. | Writing 1 clears the flag: software acknowledges the event. No read side effect. The same holds for bits 3 to 8. |
| | | TXUDR | 3 | W1C | 0 | Immediate. | |
| | | ABORT | 4 | W1C | 0 | Immediate. | A write of 1 also lets the next CS abort load ABTCAP.ABITS again (see "CS abort capture"). |
| | | TOUT | 5 | W1C | 0 | Immediate. | |
| | | EOT | 6 | W1C | 0 | Immediate. | |
| | | TXWERR | 7 | W1C | 0 | Immediate. | |
| | | RXRERR | 8 | W1C | 0 | Immediate. | |
| | | (reserved) | 31:9 | RO | 0 | | |
| 0x20 | IEN | IEN | 8:0 | RW | 0: every source masked | Immediate. | None. Bit i enables IFLG bit i. |
| | | (reserved) | 31:9 | RO | 0 | | |
| 0x24 | IPEND | IPEND | 8:0 | RO | 0 | | None. Bit i = IFLG bit i AND IEN bit i, in every cycle. |
| | | (reserved) | 31:9 | RO | 0 | | |
| 0x28 | ABTCAP | ABITS | 4:0 | RO | 0 | | None. See "CS abort capture". |
| | | (reserved) | 7:5 | RO | 0 | | |
| | | ACNT | 11:8 | RO | 0 | | None. |
| | | (reserved) | 31:12 | RO | 0 | | |

## Pin sampling

`sck_i`, `cs_n_i` and `mosi_i` are sampled on every edge, each through a 2-stage synchronizer.

- A **transition** of `sck_i` or `cs_n_i` is a pair of consecutive edges at which the pin is sampled at different levels. The second edge of the pair is the transition's **sampling edge** S. At edge R of "Reset", the earlier sample is the reset record.
- The block acts on a transition on edge S + 2, exactly 2 PCLK cycles after the sampling edge. That edge is the transition's **event edge**, and the transition is then called an **event**: SCK rising event, SCK falling event, CS falling event, CS rising event. Everything this document says happens "on" an event happens on its event edge.
- The MOSI value of an SCK event is the level `mosi_i` had at the sampling edge of that event.
- STAT.SEL becomes 1 on every CS falling event and 0 on every CS rising event. STAT.SCKS becomes 1 on every SCK rising event and 0 on every SCK falling event. Both follow the pins whatever CTRL.EN is and whatever else happens on the event edge.

Legal input timing:

- After each transition, `sck_i` must be sampled at its new level on at least 4 consecutive edges, the sampling edge included. So its high time and its low time are each at least 4 PCLK cycles and its frequency is at most PCLK/8. Faster input is illegal.
- After each transition, `cs_n_i` must be sampled at its new level on at least 4 consecutive edges, the sampling edge included. Shorter levels are illegal.
- Two exceptions to the two rules above make a shorter level of `sck_i` or `cs_n_i` legal. First, a reset ends the requirement: PRESETn may fall at any time after the first reset, also before the pin has been sampled at its new level on 4 edges, and everything then follows "Reset". Second, a level may be sampled on fewer than 4 edges if CTRL.EN = 0 before the event edge of the transition that starts it and before the event edge of the transition that ends it. Both transitions are then still events on their own event edges, and each changes only STAT.SEL or STAT.SCKS, because with CTRL.EN = 0 there is no transaction start and STAT.BUSY is 0. This includes a level that starts with a transition at edge R against the reset record and ends before CTRL.EN is written to 1.
- `mosi_i` has no timing requirement.
- No relation is required between transitions of different pins; two of them may have the same sampling edge. `sck_i` may toggle while `cs_n_i` is high.

The block has no timer on `sck_i`: while a transaction runs and no SCK event occurs, all transaction state holds for any number of cycles. A transaction lasts for as long as `cs_n_i` stays low. The only timer is the CS-inactive timeout.

## Transactions

- A **transaction start** happens on a CS falling event before which CTRL.EN = 1. On it, STAT.BUSY becomes 1.
- A **transaction end** happens on a CS rising event before which STAT.BUSY = 1. On it, STAT.BUSY becomes 0 and IFLG.EOT is set.
- A transaction **runs** while STAT.BUSY = 1.
- A CS falling event that is not a transaction start and a CS rising event that is not a transaction end change STAT.SEL only.
- An SCK event has an effect other than on STAT.SCKS only if STAT.BUSY = 1 before its event edge.
- A **disable write** is a CTRL write with bit 0 = 0. On the edge it completes, besides writing CTRL: STAT.BUSY becomes 0, STAT.RXBITS becomes 0 and the bits captured for the current word are discarded, STAT.TXREM becomes 0, `miso_o` becomes 0, and STAT.TORUN becomes 0. It sets no IFLG bit and leaves STAT.TXON and both FIFOs unchanged.

Same-edge winners:

| On the same edge | Outcome |
|---|---|
| Disable write and CS falling event | No transaction start. |
| Disable write and CS rising event | No transaction end: IFLG.EOT is not set and there is no CS abort. |
| Disable write and SCK event | The SCK event has no effect other than on STAT.SCKS. |
| CS rising event and SCK event | The SCK event has no effect other than on STAT.SCKS. |

### Configuration lock

CTRL.CKMODE, CTRL.WLEN and CTRL.LSBF are locked on every edge before which STAT.BUSY = 1, and on every edge on which a transaction start happens (an exception to the same-edge rule). A CTRL write that completes on such an edge writes EN and TXARM and leaves the three locked fields unchanged.

## Clock modes

CTRL.CKMODE selects which SCK events are **sample events** (the block captures a MOSI bit) and which are **drive events** (the block presents a MISO bit), and whether the first word is loaded at the transaction start.

| CKMODE | SCK level at which the controller starts | Sample events | Drive events | Load at transaction start |
|---|---|---|---|---|
| 0 | 0 | even edge index: SCK rising events | odd edge index: SCK falling events | yes |
| 1 | 0 | odd edge index: SCK falling events | even edge index: SCK rising events | no |
| 2 | 1 | even edge index: SCK falling events | odd edge index: SCK rising events | yes |
| 3 | 1 | odd edge index: SCK rising events | even edge index: SCK falling events | no |

The edge index of an SCK event is its position, counted from 0, among the SCK events of one transaction when the controller starts that transaction with SCK at the level in the second column. The block classifies every SCK event by its direction (rising or falling) alone, as the table lists. It does not check the SCK level at the transaction start and it does not count SCK events.

## Receive

STAT.RXBITS is the number of MOSI bits captured for the current word. Receive works the same whether STAT.TXON is 0 or 1.

- On every sample event the block captures the MOSI value of that event. If STAT.RXBITS = N - 1 before the edge, the word is **complete** and STAT.RXBITS becomes 0; otherwise STAT.RXBITS increments by 1.
- **Word value.** For a word of k captured bits, numbered j = 0 for the first captured bit: with CTRL.LSBF = 0, captured bit j is bit k - 1 - j of the word value; with CTRL.LSBF = 1, captured bit j is bit j of the word value. All other bits of the 32-bit word value are 0. A complete word has k = N.
- **Push step.** A complete word is offered to the RX FIFO as a push request (see "FIFOs") on the edge exactly 1 PCLK cycle after the sample event that completed it.
- **CS abort.** A transaction end with STAT.RXBITS != 0 before that edge is a CS abort. On that edge IFLG.ABORT is set, ABTCAP is updated (see "CS abort capture") and STAT.RXBITS becomes 0. The **residual word**, the word value of the k = STAT.RXBITS bits captured before that edge, is offered to the RX FIFO as a push request on the edge exactly 1 PCLK cycle after the transaction end.
- Once a word is complete or a CS abort has happened, its push request is made on the stated edge whatever happens on that edge, a disable write included.

## Transmit

STAT.TXON takes the value of CTRL.TXARM on every transaction start and changes at no other time. `miso_oe` is 1 in exactly the cycles in which STAT.BUSY = 1 and STAT.TXON = 1. `miso_o` is 0 whenever `miso_oe` is 0.

STAT.TXREM is the number of bits of the loaded word that have not yet been presented on `miso_o`.

- A **load** takes the next word to transmit. If the TX FIFO is empty before the edge, the word is FILL.PATTERN as it is before the edge, IFLG.TXUDR is set, and the TX FIFO gets no pop request. Otherwise the word is the oldest word of the TX FIFO and the load is a pop request to the TX FIFO (see "FIFOs"). On the same edge `miso_o` takes the first bit of the word and STAT.TXREM becomes N - 1. The word is copied by the load: nothing that happens to FILL or to the TX FIFO after the load edge changes the bits of that word.
- A **shift** makes `miso_o` take the next bit of the loaded word, and STAT.TXREM decrements by 1.
- **Bit order.** The bits of a loaded word are presented in order j = 0 (at the load), 1, 2, ... With CTRL.LSBF = 0, presented bit j is bit N - 1 - j of the word; with CTRL.LSBF = 1 it is bit j. Bits [31:N] of the word are not used.
- On a transaction start: if CTRL.TXARM = 1 before the edge and the clock mode has "Load at transaction start" = yes, a load happens on that edge. Otherwise STAT.TXREM stays 0 and `miso_o` stays 0.
- On a drive event with STAT.TXON = 1: a load happens if STAT.TXREM = 0 before the edge, and a shift happens otherwise. With STAT.TXON = 0 a drive event does nothing.
- On a transaction end, STAT.TXREM becomes 0 and `miso_o` becomes 0. Bits not yet presented are discarded.

## FIFOs

The TX FIFO and the RX FIFO each hold at most 4 words of 32 bits and deliver them in the order they were accepted. STAT.TXLVL and STAT.RXLVL are their levels. On each edge, with L the level before the edge:

- A **push request** is accepted if L < 4: the word becomes the newest word of the FIFO. If L = 4 it is rejected: the word is discarded.
- A **pop request** is taken if L > 0: the oldest word is removed. If L = 0 nothing is removed.
- A push request and a pop request on the same edge are each judged on L as above, independently of each other. The level after the edge is L, plus 1 for an accepted push, minus 1 for a taken pop.
- A **flush** (a FIFOC write with that FIFO's flush bit = 1) makes the level 0 on the edge the write completes. A push request and a pop request on that edge are still judged on L as above and still set their flags, and a pop request still delivers the oldest word; a word accepted on that edge is discarded with the others.
- A flush changes nothing but its FIFO: a word already loaded for transmit, STAT.RXBITS and a push request of a later edge are not affected.

TX FIFO: a TXD write is the push request and stores all 32 bits. A rejected TXD write sets IFLG.TXWERR and changes nothing else. A load is the pop request.

RX FIFO: the push requests are those of "Receive". A rejected push request sets IFLG.RXOVF and changes nothing else. An RXD read is the pop request. An RXD read with L = 0 sets IFLG.RXRERR and changes nothing else.

FIFO accesses work the same whatever CTRL.EN and STAT.BUSY are.

## CS abort capture

ABTCAP records CS aborts. On the edge of a CS abort:

- If IFLG.ABORT = 0 before that edge, or an IFLG write with bit 4 = 1 completes on that edge (an exception to the same-edge rule): ABITS takes the value STAT.RXBITS has before that edge, and ACNT becomes 1.
- Otherwise ABITS is unchanged and ACNT increments by 1, except that ACNT = 15 stays 15.

ABTCAP changes at no other time; clearing IFLG.ABORT does not change it.

## CS-inactive timeout

The timeout measures how long the controller leaves the block unselected after a transaction. STAT.TORUN = 1 while an interval is being measured. An interval has a length of TOCNT x P PCLK cycles, where P is the prescaler period selected by IDLECFG.TOPRE:

| TOPRE | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| P (PCLK cycles) | 1 | 2 | 4 | 8 | 16 | 64 | 256 | 1024 |

- **Begin.** The edge exactly 1 PCLK cycle after a transaction end is the **begin edge**. On the begin edge, if IDLECFG.TOCNT != 0, an interval begins and STAT.TORUN becomes 1; if IDLECFG.TOCNT = 0, nothing begins.
- **Restart.** An IDLECFG write that completes on an edge before which STAT.TORUN = 1 makes the interval begin again on that edge with the written TOCNT and TOPRE, unless a transaction start happens on that edge (see "Stop" and "Same-edge winners"). If the written TOCNT is 0, the interval is cancelled instead: STAT.TORUN becomes 0 on that edge. An IDLECFG write with STAT.TORUN = 0 before the edge writes the fields and restarts nothing.
- **Stop.** On a transaction start and on a disable write, STAT.TORUN becomes 0 and the interval is cancelled.
- **Expiry.** An interval that began, or last began again, on edge B with the values TOCNT and P expires on edge B + TOCNT x P, unless it is restarted or stopped on that edge or on an earlier one. On the expiry edge IFLG.TOUT is set and STAT.TORUN becomes 0. This holds for every TOCNT from 1 to 255 and every TOPRE.

Same-edge winners:

| On the same edge | Outcome |
|---|---|
| Begin edge and IDLECFG write | The interval uses the written TOCNT and TOPRE (an exception to the same-edge rule); if the written TOCNT is 0, nothing begins. |
| Begin edge and disable write | Nothing begins. |
| Expiry and IDLECFG write | The interval is restarted or cancelled as in "Restart"; IFLG.TOUT is not set. |
| Expiry and transaction start, or expiry and disable write | The interval is stopped; IFLG.TOUT is not set. |
| Transaction start and IDLECFG write, with or without expiry | The interval is stopped as in "Stop": STAT.TORUN becomes 0, nothing begins again and IFLG.TOUT is not set. The write still updates TOCNT and TOPRE. |

Worked example: TOCNT = 6 and TOPRE = 5 give P = 64 and an interval of 6 x 64 = 384 PCLK cycles. A transaction end on edge E has its begin edge at E + 1 and sets IFLG.TOUT on edge E + 385.

## Interrupts

| IFLG bit | Name | Kind | Value or set condition |
|---|---|---|---|
| 0 | RXRDY | level | 1 in exactly the cycles in which STAT.RXLVL > FIFOC.RXWM. |
| 1 | TXLOW | level | 1 in exactly the cycles in which STAT.TXLVL <= FIFOC.TXWM. |
| 2 | RXOVF | sticky | Set on the edge on which an RX FIFO push request is rejected. |
| 3 | TXUDR | sticky | Set on the edge of a load with the TX FIFO empty. |
| 4 | ABORT | sticky | Set on the edge of a CS abort. |
| 5 | TOUT | sticky | Set on the edge on which a timeout interval expires. |
| 6 | EOT | sticky | Set on the edge of a transaction end. |
| 7 | TXWERR | sticky | Set on the edge on which a TXD write is rejected. |
| 8 | RXRERR | sticky | Set on the edge on which an RXD read completes with the RX FIFO empty. |

A level bit is not stored: it follows its condition in every cycle and changes on the same edge as the level or watermark that changes it. Writes to it are ignored.

A sticky bit stays 1 until an IFLG write with 1 in its bit position completes; it becomes 0 on that edge. Same-edge collisions:

| Flag | Set condition and write of 1 to the flag on the same edge | Cause of the set condition and disable write on the same edge |
|---|---|---|
| RXOVF | The flag is 1 after the edge. | The push request is made and judged; the flag is set if it is rejected. |
| TXUDR | The flag is 1 after the edge. | No load happens; the flag is not set. |
| ABORT | The flag is 1 after the edge; ABTCAP follows "CS abort capture". | No transaction end happens; the flag is not set. |
| TOUT | The flag is 1 after the edge. | The interval is stopped; the flag is not set. |
| EOT | The flag is 1 after the edge. | No transaction end happens; the flag is not set. |
| TXWERR | Cannot happen: both are APB writes. | Cannot happen: both are APB writes. |
| RXRERR | Cannot happen: one is a read, the other a write. | Cannot happen: one is a read, the other a write. |

IEN does not affect IFLG: a source whose IEN bit is 0 sets and holds its IFLG bit as above, reads 0 in IPEND, and does not reach IRQ.

IRQ is a register. On every edge it takes the OR of the nine IPEND bits as they are before that edge. So IRQ changes exactly 1 PCLK cycle after the IFLG or IEN change that causes it: when an IEN write that completes on edge W unmasks an IFLG bit that is 1 after W, IRQ becomes 1 on edge W + 1.
