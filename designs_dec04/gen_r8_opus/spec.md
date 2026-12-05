# gen_spi_tgt: SPI target controller with APB interface

An SPI target (slave) interface. An external SPI controller drives the clock `sck_i`, the active-low chip select `cs_n_i` and the data input `mosi_i`; the block answers on `miso_o`, enabled by `miso_oe`. All three inputs are sampled on PCLK through two-stage synchronizers, so the block works entirely in the PCLK domain; SCK must be at most PCLK / 8 (each SCK level lasts at least 4 PCLK cycles). The block supports the four SPI clock modes (CPOL, CPHA), defined by numbering the SCK edges of each transaction. Words are 8, 16 or 32 bits, sent MSB or LSB first. There are 4-entry TX and RX FIFOs, a one-shot transmit-arm bit sampled when CS is asserted, an underrun pattern register, overflow, underrun and CS-abort flags, a CS-inactive timeout, and an interrupt output. Software controls the block through an APB3 slave port.

The file `gen_r8_opus.v` contains these modules: `gen_spi_tgt` (top: APB registers, interrupts), `spi_tgt_sync` (two-stage synchronizer), `spi_tgt_fifo` (4-entry FIFO), `spi_tgt_engine` (transaction engine) and `spi_tgt_tmo` (CS-inactive timeout). Tests use only the top-level ports.

## Conventions

- An **edge** is a rising edge of PCLK. Every register of the block changes only at edges, except that PRESETn = 0 resets them asynchronously.
- "Before the edge" means the value a register holds during the PCLK cycle that ends at that edge. **Every rule in this document that reads a register uses its value before the edge**, including registers written by an APB write at that same edge. An APB write changes its register at the edge that ends the access cycle, so the new value is used from the next edge on.
- Several rules can apply at the same edge. Unless a rule says otherwise, all of them take effect.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn is 0 and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [7:2] are decoded (see "APB writes and reads"). |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data, combinational (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1: no wait states. |
| IRQ | out | 1 | Interrupt request, a register (see "Interrupts"). Reset 0. |
| sck_i | in | 1 | SPI clock from the controller. |
| cs_n_i | in | 1 | SPI chip select from the controller, active low. |
| mosi_i | in | 1 | SPI data from the controller. |
| miso_o | out | 1 | SPI data to the controller, a register. It is 0 whenever `miso_oe` is 0. Reset 0. |
| miso_oe | out | 1 | Output enable for `miso_o` (1 = the block drives the MISO line), a register. Reset 0. |

## APB writes and reads

- **Writes:** a write happens at an edge where PSEL = 1, PENABLE = 1 and PWRITE = 1 (the access cycle). The register is selected by PADDR[7:2]; PADDR[31:8] and PADDR[1:0] are ignored, so every register also appears at aliased addresses. The register takes the bits of PWDATA listed in its field table; other PWDATA bits are ignored. Writes to read-only registers (STATUS, RXDATA, IPEND, ID) and to unmapped offsets have no effect at all. There is no error response.
- **Reads:** PRDATA is combinational. In every cycle (whether or not a transfer is in progress, and whatever PSEL, PENABLE and PWRITE are) it shows the register selected by PADDR[7:2], with its current contents. Reserved bits read 0. The write-only registers CMD and TXDATA, and every unmapped offset, read 0x00000000.
- **Read side effect:** only RXDATA has one. At an edge where PSEL = 1, PENABLE = 1, PWRITE = 0 and PADDR[7:2] selects RXDATA, the RX FIFO is popped if it is not empty (see "FIFOs"). The value read in that cycle is the entry being popped. Cycles with PENABLE = 0 never pop.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x00 | CTRL | 1 | RW | 0x00000000 | [0] EN: block enable. |
| 0x04 | CMD | 2 | W | (none) | [0] ARM, [1] DISARM: set or clear TXARM. Reads 0. |
| 0x08 | CFG | 5 | RW | 0x00000000 | [0] CPHA, [1] CPOL, [3:2] WSIZE, [4] LSBF. Latched at each CS assertion. |
| 0x0C | STATUS | 32 | R | 0x00000000 | [2:0] RXLVL, [6:4] TXLVL, [8] ACTIVE, [9] TXARM, [20:16] BITCNT, [31:24] WCNT. |
| 0x10 | TXDATA | 32 | W | (none) | Write pushes into the TX FIFO. Reads 0. |
| 0x14 | RXDATA | 32 | R | 0x00000000 | Oldest RX FIFO entry (0 when empty). A read transfer pops it. |
| 0x18 | UNDR | 32 | RW | 0xFFFFFFFF | Underrun pattern, sent when a word must be loaded while the TX FIFO is empty. |
| 0x1C | TOCFG | 24 | RW | 0x00000000 | [11:0] TOVAL (timeout length in ticks, 0 = off), [23:16] TOPRE (tick prescaler). |
| 0x20 | FIFOCTL | 10 | RW | 0x00000001 | [2:0] RXWM (RX watermark), [6:4] TXWM (TX watermark), [8] TXFLUSH (write-only), [9] RXFLUSH (write-only). |
| 0x24 | ISTAT | 9 | R/W1C | 0x00000002 | Interrupt status. Bits 0 and 1 are read-only levels; bits 8:2 are sticky, write 1 to clear. |
| 0x28 | IEN | 9 | RW | 0x00000000 | Interrupt enable, one bit per ISTAT bit. |
| 0x2C | IPEND | 9 | R | 0x00000000 | ISTAT AND IEN. |
| 0x30 | ID | 32 | R | 0x53540100 | Constant identification value. |

Offsets 0x34 to 0xFC (PADDR[7:2] = 13 to 63) are unmapped. The reset value of ISTAT is the value it reads right after reset (bit 1 is a level that is 1 when the TX FIFO is empty and TXWM = 0).

### CTRL (0x00)

| Bits | Name | Reset | Meaning |
|---|---|---|---|
| 0 | EN | 0 | Block enable (see "Transactions"). |
| 31:1 | - | 0 | Reserved: ignored on write, read 0. |

### CMD (0x04, write-only)

| Bits | Name | Meaning |
|---|---|---|
| 0 | ARM | Writing 1 sets TXARM (STATUS[9]). |
| 1 | DISARM | Writing 1 clears TXARM. |
| 31:2 | - | Ignored. |

CMD reads 0. Writing 0 to a bit has no effect. TXARM (reset 0) is a 1-bit register, visible as STATUS.TXARM. At each edge, the first of these rules that applies is used:

1. CMD is written with PWDATA[1] = 1: TXARM becomes 0 (DISARM wins over ARM).
2. CMD is written with PWDATA[0] = 1: TXARM becomes 1.
3. The edge is a CS assertion edge (see "Transactions"): TXARM becomes 0.
4. Otherwise TXARM holds.

### CFG (0x08)

| Bits | Name | Reset | Meaning |
|---|---|---|---|
| 0 | CPHA | 0 | Clock phase (see "SCK edges and clock modes"). |
| 1 | CPOL | 0 | Clock polarity: the idle level of SCK. |
| 3:2 | WSIZE | 0 | Word size N: 0 = 8 bits, 1 = 16 bits, 2 = 32 bits, 3 = 32 bits. |
| 4 | LSBF | 0 | 0 = most significant bit first, 1 = least significant bit first. |
| 31:5 | - | 0 | Reserved: ignored on write, read 0. |

All five bits are stored and read back as written (WSIZE = 3 reads back as 3). The transaction engine does not use CFG directly: it uses the copy latched at the CS assertion edge (see "Transactions"). A write to CFG during a transaction therefore affects only later transactions.

### STATUS (0x0C, read-only)

| Bits | Name | Meaning |
|---|---|---|
| 2:0 | RXLVL | Number of entries in the RX FIFO, 0 to 4. |
| 6:4 | TXLVL | Number of entries in the TX FIFO, 0 to 4. |
| 8 | ACTIVE | 1 while a transaction is in progress (see "Transactions"). |
| 9 | TXARM | The transmit-arm bit (see "CMD" and "Transmit"). |
| 20:16 | BITCNT | Number of bits of the current word sampled so far, 0 to 31 (see "Receive"). |
| 31:24 | WCNT | Number of words completed since the last CS assertion edge (see "Receive"). |
| others | - | Read 0. |

### TXDATA (0x10, write-only)

A write pushes all 32 bits of PWDATA into the TX FIFO (see "FIFOs"). Reads return 0 and have no side effect.

### RXDATA (0x14, read-only)

Reads the oldest RX FIFO entry, or 0x00000000 when the RX FIFO is empty. A read transfer pops it (see "APB writes and reads"). Writes have no effect.

### UNDR (0x18)

32-bit underrun pattern, reset 0xFFFFFFFF. See "Transmit".

### TOCFG (0x1C)

| Bits | Name | Reset | Meaning |
|---|---|---|---|
| 11:0 | TOVAL | 0 | Timeout length in ticks. 0 disables the timeout flag. |
| 23:16 | TOPRE | 0 | Tick prescaler. |
| 31:24, 15:12 | - | 0 | Reserved: ignored on write, read 0. |

### FIFOCTL (0x20)

| Bits | Name | Access | Reset | Meaning |
|---|---|---|---|---|
| 2:0 | RXWM | RW | 1 | RX watermark (see "Interrupts"). All values 0 to 7 are stored. |
| 6:4 | TXWM | RW | 0 | TX watermark (see "Interrupts"). All values 0 to 7 are stored. |
| 8 | TXFLUSH | W | - | Writing 1 empties the TX FIFO at the edge of that write (see "FIFOs"). Reads 0. |
| 9 | RXFLUSH | W | - | Writing 1 empties the RX FIFO at the edge of that write. Reads 0. |
| 31:10, 7, 3 | - | - | 0 | Reserved: ignored on write, read 0. |

Every FIFOCTL write updates both RXWM and TXWM. A FIFOCTL write with PWDATA[8] = 0 (or PWDATA[9] = 0) does not flush that FIFO.

### ISTAT (0x24), IEN (0x28), IPEND (0x2C)

See "Interrupts". IEN stores PWDATA[8:0]. Bits 31:9 of all three read 0.

## Pin sampling

Each of `sck_i`, `cs_n_i` and `mosi_i` passes through a two-stage synchronizer clocked by PCLK. Write X@t for the value of input X at edge t. In the cycle that ends at edge e, the block sees:

- the **current view** of each input: SCKs = `sck_i`@(e−2), CSs = `cs_n_i`@(e−2), MOSIs = `mosi_i`@(e−2);
- the **previous view** of SCK and CS: SCKp = `sck_i`@(e−3), CSp = `cs_n_i`@(e−3).

Edges at which PRESETn was 0, and edges before PRESETn last rose, count as having sampled `sck_i` = 0, `cs_n_i` = 1 and `mosi_i` = 0. So in the first cycle after reset, SCKs = SCKp = 0 and CSs = CSp = 1.

## Transactions

The block is either idle or in a transaction, shown by STATUS.ACTIVE (reset 0). At each edge, exactly one of the following applies, checked in this order:

1. **EN = 0.** ACTIVE becomes 0, `miso_oe` and `miso_o` become 0, BITCNT becomes 0 and the edge numbering is reset (the next transaction starts with no edge seen). WCNT and TXARM keep their values, and APB writes, CMD writes and reads still work as usual, so the FIFOs still change through APB (TXDATA writes push, RXDATA read transfers pop and FIFOCTL flushes empty them, as described in "FIFOs"). No transaction flag (CSSTART, CSEND, CSABT, CSTO, TXUNF, RXOVF) is set, but a TXDATA write that finds the TX FIFO level at 4 still sets ISTAT.TXOVF (see "FIFOs"). The timeout timer is cleared (see "CS-inactive timeout").
2. **CS assertion edge:** EN = 1, CSs = 0 and CSp = 1. ACTIVE becomes 1 and a transaction starts:
   - CPHA, CPOL, WSIZE and LSBF are latched from CFG (values before the edge) for the whole transaction. All transaction rules below use the latched copy;
   - the transaction's **armed** state is latched from TXARM (value before the edge), and TXARM is updated as stated under "CMD";
   - BITCNT and WCNT become 0, and no SCK edge has been seen yet;
   - `miso_oe` becomes the armed state; `miso_o` becomes bit 0 of the word loaded at this edge if the transaction is armed and CPHA = 0 (see "Transmit"), and 0 otherwise;
   - ISTAT.CSSTART sets.
3. **CS deassertion edge:** EN = 1, ACTIVE = 1 and CSs = 1. ACTIVE becomes 0 and the transaction ends:
   - if BITCNT ≠ 0, the partly received word is discarded and ISTAT.CSABT sets; then BITCNT becomes 0;
   - `miso_oe` and `miso_o` become 0;
   - ISTAT.CSEND sets and the timeout timer is armed (see "CS-inactive timeout"). WCNT keeps its value.
4. **SCK change:** EN = 1, ACTIVE = 1, CSs = 0 and SCKs ≠ SCKp. The change is handled as described in "SCK edges and clock modes".
5. Otherwise nothing in this section changes.

A transaction starts only at a CS assertion edge. If CS is already low when EN becomes 1, the block stays idle until CS goes high and low again. SCK changes that the block sees at a CS assertion edge or at a CS deassertion edge are ignored.

## SCK edges and clock modes

Inside a transaction, the SCK changes of rule 4 are numbered using the latched CPOL:

- Until edge 1 has been seen, an SCK change with SCKs ≠ CPOL (SCK leaving its idle level, the *leading* direction) is **edge 1**. An SCK change with SCKs = CPOL is ignored: it has no effect and gets no number.
- After edge 1, every SCK change, in either direction, is the next edge: 2, 3, 4, and so on.

With N the latched word size, the edges are grouped into words of 2N edges: word 0 is edges 1 to 2N, word 1 is edges 2N+1 to 4N, and so on. Let j (1 to 2N) be an edge's position within its word. The N bits of a word are numbered k = 0 to N−1 in the order they cross the wire. With LSBF = 0, bit k is data bit N−1−k (most significant first); with LSBF = 1, it is data bit k.

| Action | CPHA = 0 | CPHA = 1 |
|---|---|---|
| Sample received bit k | position j = 2k+1 | position j = 2k+2 |
| Drive transmitted bit k, k ≥ 1 | position j = 2k | position j = 2k+1 |
| Load a word and drive its bit 0 | word 0: at the CS assertion edge; every later word: at position j = 2N of the previous word | position j = 1 |

So with CPHA = 0, a load happens at the CS assertion edge and at the last edge of every word, whether or not the controller goes on to clock the next word. With CPHA = 1 a word is loaded only when its edge 1 arrives.

Sampling happens in every transaction. Driving and loading happen only in armed transactions (see "Transmit").

## Receive

At an edge that samples received bit k (table above), the bit's value is MOSIs (that is, `mosi_i`@(e−2)).

- If k < N−1, BITCNT becomes k+1.
- If k = N−1, the **word completes** at this edge: the N sampled bits, placed at the data bit positions given by LSBF, with all bits above N−1 equal to 0, are pushed into the RX FIFO (see "FIFOs"). BITCNT becomes 0 and WCNT increments (it is 8 bits and wraps from 255 to 0). WCNT increments even if the RX FIFO drops the word.

BITCNT always equals the number of bits sampled since the last word completion or the start of the transaction. It becomes 0 at a CS assertion edge, a CS deassertion edge (where a nonzero value discards a partial word and sets CSABT) and every edge with EN = 0. WCNT becomes 0 only at a CS assertion edge.

## Transmit

**Arming.** A transaction is armed if TXARM was 1 before its CS assertion edge. TXARM is then cleared at that edge (unless a CMD write with ARM or DISARM = 1 happens at the same edge, see "CMD"), so software writes CMD.ARM again for each transaction that is to transmit.

- In an **unarmed** transaction, `miso_oe` and `miso_o` stay 0, no word is loaded, the TX FIFO is not popped and no underrun is reported. Receiving works normally.
- In an **armed** transaction, `miso_oe` is 1 from the CS assertion edge until rule 1 or rule 3 of "Transactions" clears it.

**Loading.** At each load (see "SCK edges and clock modes") of an armed transaction:

- if the TX FIFO is not empty before the edge, its oldest entry is the new word and is popped at this edge;
- if the TX FIFO is empty before the edge, the new word is UNDR (value before the edge), ISTAT.TXUNF sets, and the FIFO is not popped.

Only data bits N−1 to 0 of the loaded word are sent; its upper bits are ignored. At the load edge `miso_o` becomes bit 0 of the new word (data bit N−1 if LSBF = 0, data bit 0 if LSBF = 1).

**Driving.** At an edge that drives bit k ≥ 1, `miso_o` becomes bit k of the most recently loaded word.

In an armed transaction with CPHA = 0, the first word is loaded at the CS assertion edge itself (using CFG and TXARM as they were before that edge). With CPHA = 1, `miso_o` is 0 from the CS assertion edge until edge 1. `miso_o` changes only at the edges listed here and in "Transactions".

## FIFOs

Each FIFO holds 4 words of 32 bits; its level (STATUS.TXLVL or RXLVL) is 0 to 4 and resets to 0. The TX FIFO is pushed by TXDATA writes and popped by word loads. The RX FIFO is pushed by word completions and popped by RXDATA read transfers.

At each edge:

- A **push** is accepted only if the level before the edge is below 4. A push to a FIFO with level 4 is dropped (its data is not stored anywhere) and sets ISTAT.TXOVF (TX FIFO) or ISTAT.RXOVF (RX FIFO). A pop at the same edge does not make room for it.
- A **pop** removes the oldest entry only if the level before the edge is above 0. Popping an empty FIFO does nothing. A push at the same edge does not give the pop anything to take.
- An accepted push and a pop at the same edge leave the level unchanged; otherwise the level goes up by 1 for an accepted push and down by 1 for a pop.
- A **flush** (FIFOCTL write with PWDATA[8] = 1 for TX, PWDATA[9] = 1 for RX) makes that FIFO empty at the edge of the write, overriding any push or pop at the same edge. Everything else that happens at that edge still happens: a word load at that edge still takes the oldest TX entry (or UNDR with TXUNF if the TX FIFO was empty), and a word completing at that edge still sets RXOVF if the RX level was 4, but the FIFO is empty after the edge.

Entries leave in the order they entered. RXDATA shows the oldest RX entry, or 0 when the RX FIFO is empty.

## CS-inactive timeout

The timeout tells software that the controller has not started a new transaction for a set time after the last one ended.

**Prescaler.** An 8-bit prescaler P (reset 0) updates at every edge, whatever EN is: if P = TOPRE before the edge, P becomes 0; otherwise P increments, wrapping from 255 to 0. A cycle in which P = TOPRE is a **tick**. With TOPRE = 0 every cycle is a tick.

**Timer.** A 12-bit timer T (reset 0) and an armed flag A (reset 0). At each edge, the first of these rules that applies is used:

1. EN = 0: A and T become 0.
2. CS assertion edge: A and T become 0.
3. CS deassertion edge: A becomes 1 and T becomes 0.
4. A = 1, TOVAL ≠ 0 and T ≥ TOVAL: ISTAT.CSTO sets and A becomes 0 (T keeps its value).
5. A = 1, the cycle is a tick and T < 4095: T increments.
6. Otherwise A and T hold.

TOVAL and TOPRE are used as they are before each edge, so a write to TOCFG changes the comparisons from the next edge on.

## Interrupts

ISTAT bits:

| Bit | Name | Kind | Meaning |
|---|---|---|---|
| 0 | RXWM | level | 1 while RXLVL ≥ RXWM. |
| 1 | TXWM | level | 1 while TXLVL ≤ TXWM. |
| 2 | RXOVF | sticky | A word completed while the RX FIFO level was 4 (word dropped). |
| 3 | TXUNF | sticky | A word was loaded from UNDR because the TX FIFO was empty. |
| 4 | TXOVF | sticky | A TXDATA write found the TX FIFO level at 4 (data dropped). |
| 5 | CSABT | sticky | CS was deasserted with BITCNT ≠ 0. |
| 6 | CSTO | sticky | CS-inactive timeout. |
| 7 | CSSTART | sticky | A CS assertion edge. |
| 8 | CSEND | sticky | A CS deassertion edge. |

- **Level bits** (0 and 1) are computed combinationally from the current FIFO levels and the current RXWM and TXWM; writes to them have no effect.
- **Sticky bits** (2 to 8) reset to 0 and set at the edge where their event happens (as stated in the sections above). An ISTAT write clears, at its edge, each sticky bit whose PWDATA bit is 1. If a bit's event happens at the same edge as a write that clears it, the bit is 1 after the edge: setting wins. Writing 0 to a bit has no effect.

IPEND = ISTAT AND IEN, combinational. IRQ is a register (reset 0): at every edge it takes the OR of the nine IPEND bits as they are before that edge. So IRQ follows IPEND one cycle late, and also responds to IEN writes and level-bit changes one cycle late.

## Reset

While PRESETn = 0: every register takes the reset value given in the tables above. STATUS, RXDATA and IPEND read 0, ISTAT reads 0x00000002, both FIFOs are empty, the prescaler P, timer T and armed flag A are 0, the block is idle, the synchronizers hold the values listed under "Pin sampling", and the outputs are `miso_o` = 0, `miso_oe` = 0, IRQ = 0 and PREADY = 1. PRDATA follows PADDR as usual.
