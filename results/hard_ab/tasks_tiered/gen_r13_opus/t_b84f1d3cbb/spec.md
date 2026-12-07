# gen_wdt: windowed watchdog timer with key-protected APB interface

A windowed watchdog for a processor subsystem. A 12-bit down-counter steps on ticks that a programmable prescaler derives from PCLK. Software must refresh the counter by writing a key value, and a refresh counts only while the counter is inside a programmable window. If the counter expires, or software refreshes too early, the block raises a reset request on `rst_req_o` and holds it until software clears it; a sticky cause register records what happened. An early-warning interrupt marks a programmable counter value before expiry. The configuration registers are protected by a key-based lock and reach the counter through shadow registers with busy flags. A debug input, `freeze_i`, can halt the counter while a debugger has the processor stopped.

The file `gen_r13_opus.v` contains these modules: `gen_wdt` (top), `wdt_regs`, `wdt_keyif`, `wdt_sync2`, `wdt_presc`, `wdt_shadow`, `wdt_counter`, `wdt_viol` and `wdt_irq`. Tests use only the top-level ports.

## Ports

| Port | Dir | Width | Description |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes only on a rising edge of PCLK, except for the asynchronous reset. |
| PRESETn | in | 1 | Reset, active low, asynchronous (see "Reset"). |
| PSEL | in | 1 | APB select. |
| PENABLE | in | 1 | APB enable. |
| PWRITE | in | 1 | APB direction: 1 = write, 0 = read. |
| PADDR | in | 32 | APB address. Only PADDR[11:2] is decoded. |
| PWDATA | in | 32 | APB write data. |
| PRDATA | out | 32 | APB read data (see "APB interface"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, active high (see "Interrupts"). |
| rst_req_o | out | 1 | Reset request to the system reset controller, active high. It always equals RCAUSE.REQ (see "Violations and the reset request"). |
| freeze_i | in | 1 | Debug freeze request, active high, asynchronous to PCLK (see "Freeze input"). |

## Timing conventions

- An **edge** is a rising edge of PCLK while PRESETn = 1. "Edge N+k" is the k-th edge after edge N.
- "Before edge N" means during the PCLK cycle that ends with edge N. "After edge N" means during the PCLK cycle that starts with edge N.
- Every rule that says something happens on an edge uses the values that registers and inputs have before that edge, and its result is present after that edge. This holds for every rule, including a rule that uses a value that another rule changes on the same edge.
- A **write edge** is the edge on which an APB write access phase completes (see "APB interface"). For a register write, cycle 0 of every delay is its write edge.

## APB interface

- PREADY is always 1, so every transfer completes in its access phase. The block has no error response.
- **Writes.** A write happens on the edge that ends a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1. That edge is the write edge. The register selected by PADDR[11:2] takes PWDATA as the register table describes. A cycle with PSEL = 1 and PENABLE = 0 (setup phase) has no effect.
- **Reads.** PRDATA is combinational. In every cycle, whether or not a transfer is in progress, it equals the register selected by PADDR[11:2], with every reserved bit 0. A read transfer returns PRDATA from its access phase. So a value that changes on edge N is returned by a read whose access phase completes on edge N+1 or later.
- **Decode.** PADDR[31:12] and PADDR[1:0] are ignored. Word addresses that the register table does not list (offsets 0x034 to 0xFFC) are unmapped: they read 0 and ignore writes.
- A write to a read-only register (STATUS, COUNT, RFCAP, ID) or to an unmapped word changes nothing.
- Reads have no side effects.

## Register map

"Protected" registers are CTRL, PRESC, RELOAD, WINDOW and EWARN (see "Keys and the configuration lock"). "Transfer edge" is defined in "Shadowed configuration fields". Field names are unique across the block, and the text below uses them without the register name.

| Offset | Register | Field | Bits | Access | Reset | Write timing | Description and side effects |
|---|---|---|---|---|---|---|---|
| 0x000 | KEY | KEY | 15:0 | WO | none; reads 0 | Immediate | Key command (values and effects in "Keys and the configuration lock"). Every write sets UNLK to 1 if KEY is UNLOCK and to 0 otherwise, so any other key value re-engages the lock. A value that is none of the four keys sets KEYERR, recording a suspected runaway write. START and REFRESH have the effects that section lists. |
| 0x000 | KEY | (none) | 31:16 | WO | none; reads 0 | Ignored | Ignored on write. |
| 0x004 | CTRL | FRZEN | 0 | RW | 0: `freeze_i` has no effect | Immediate; rejected while UNLK = 0 | 0: the block is never halted. 1: the block is halted in every cycle in which FRZIN = 1 (see "Freeze input"). A rejected write changes no CTRL bit and sets WRERR, recording a blocked configuration attempt. |
| 0x004 | CTRL | DBLV | 1 | RW | 0: a double refresh is not a violation | Immediate; rejected while UNLK = 0 | 0: a double refresh is not a violation. 1: a double refresh is a violation with cause DBL (see "Refresh"). |
| 0x004 | CTRL | (reserved) | 31:2 | RO | 0 | Ignored | Reads 0. |
| 0x008 | PRESC | PDIV | 2:0 | RW | 7: divisor 128 | Holding value immediate; active value at the transfer edge; rejected while UNLK = 0 or PVU = 1 | Prescaler divisor code; all 8 codes are legal (table in "Prescaler"). Reads return the holding value. An accepted write sets PVU. A rejected write changes nothing in PRESC and sets WRERR, recording a blocked configuration attempt. |
| 0x008 | PRESC | (reserved) | 31:3 | RO | 0 | Ignored | Reads 0. |
| 0x00C | RELOAD | RLD | 11:0 | RW | 0xFFF | Holding value immediate; active value at the transfer edge; rejected while UNLK = 0 or RVU = 1 | The value COUNT loads (see "Down-counter"); all values 0 to 4095 are legal. Reads return the holding value. An accepted write sets RVU. A rejected write changes nothing in RELOAD and sets WRERR, recording a blocked configuration attempt. |
| 0x00C | RELOAD | (reserved) | 31:12 | RO | 0 | Ignored | Reads 0. |
| 0x010 | WINDOW | WIN | 11:0 | RW | 0xFFF: no refresh request is early | Holding value immediate; active value at the transfer edge; rejected while UNLK = 0 or WVU = 1 | Window value: a refresh request is early while COUNT is above the active WIN (see "Refresh"); all values 0 to 4095 are legal. Reads return the holding value. An accepted write sets WVU. A rejected write changes nothing in WINDOW and sets WRERR, recording a blocked configuration attempt. |
| 0x010 | WINDOW | (reserved) | 31:12 | RO | 0 | Ignored | Reads 0. |
| 0x014 | EWARN | EWV | 11:0 | RW | 0x000: the early-warning event happens when COUNT steps down to 0 | Holding value immediate; active value at the transfer edge; rejected while UNLK = 0 or EVU = 1 | Early-warning value (see "Down-counter"); all values 0 to 4095 are legal. Reads return the holding value. An accepted write sets EVU. A rejected write changes nothing in EWARN and sets WRERR, recording a blocked configuration attempt. |
| 0x014 | EWARN | (reserved) | 31:12 | RO | 0 | Ignored | Reads 0. |
| 0x018 | STATUS | PVU | 0 | RO | 0 | Ignored | PDIV busy flag (see "Shadowed configuration fields"). |
| 0x018 | STATUS | RVU | 1 | RO | 0 | Ignored | RLD busy flag. |
| 0x018 | STATUS | WVU | 2 | RO | 0 | Ignored | WIN busy flag. |
| 0x018 | STATUS | EVU | 3 | RO | 0 | Ignored | EWV busy flag. |
| 0x018 | STATUS | RFP | 4 | RO | 0 | Ignored | Refresh pending (see "Refresh" and "Down-counter"). |
| 0x018 | STATUS | RUN | 5 | RO | 0 | Ignored | Watchdog running. Set by the START key; cleared only by PRESETn. |
| 0x018 | STATUS | UNLK | 6 | RO | 0 | Ignored | Configuration unlocked (see "Keys and the configuration lock"). |
| 0x018 | STATUS | FRZIN | 7 | RO | 0 | Ignored | Synchronized `freeze_i` (see "Freeze input"). |
| 0x018 | STATUS | WOPEN | 8 | RO | 0 | Ignored | Window open: 1 in every cycle in which RUN = 1 and COUNT is less than or equal to the active WIN; 0 in every other cycle. |
| 0x018 | STATUS | (reserved) | 31:9 | RO | 0 | Ignored | Reads 0. |
| 0x01C | COUNT | COUNT | 11:0 | RO | 0xFFF | Ignored | The down-counter (see "Down-counter"). |
| 0x01C | COUNT | (reserved) | 31:12 | RO | 0 | Ignored | Reads 0. |
| 0x020 | IFLAG | EWIF | 0 | W1C | 0 | Immediate | Early-warning event recorded. Writing 1 clears it, acknowledging the event; writing 0 has no effect. |
| 0x020 | IFLAG | DRIF | 1 | W1C | 0 | Immediate | Double refresh recorded. Writing 1 clears it, acknowledging the event; writing 0 has no effect. |
| 0x020 | IFLAG | KEYERR | 2 | W1C | 0 | Immediate | Bad key value recorded. Writing 1 clears it, acknowledging the event; writing 0 has no effect. |
| 0x020 | IFLAG | WRERR | 3 | W1C | 0 | Immediate | Rejected write to a protected register recorded. Writing 1 clears it, acknowledging the event; writing 0 has no effect. |
| 0x020 | IFLAG | (reserved) | 31:4 | RO | 0 | Ignored | Reads 0. |
| 0x024 | IEN | EWIE | 0 | RW | 0: EWIF does not drive IRQ | Immediate; not protected | Interrupt enable for EWIF (see "Interrupts"). |
| 0x024 | IEN | DRIE | 1 | RW | 0: DRIF does not drive IRQ | Immediate; not protected | Interrupt enable for DRIF. |
| 0x024 | IEN | KEYIE | 2 | RW | 0: KEYERR does not drive IRQ | Immediate; not protected | Interrupt enable for KEYERR. |
| 0x024 | IEN | WRIE | 3 | RW | 0: WRERR does not drive IRQ | Immediate; not protected | Interrupt enable for WRERR. |
| 0x024 | IEN | (reserved) | 31:4 | RO | 0 | Ignored | Reads 0. |
| 0x028 | RCAUSE | TMO | 0 | W1C | 0 | Immediate; not protected | A timeout violation occurred. Writing 1 clears it, acknowledging the recorded cause; writing 0 has no effect. |
| 0x028 | RCAUSE | EARLY | 1 | W1C | 0 | Immediate; not protected | An early-refresh violation occurred. Writing 1 clears it, acknowledging the recorded cause; writing 0 has no effect. |
| 0x028 | RCAUSE | DBL | 2 | W1C | 0 | Immediate; not protected | A double-refresh violation occurred. Writing 1 clears it, acknowledging the recorded cause; writing 0 has no effect. |
| 0x028 | RCAUSE | MULT | 3 | W1C | 0 | Immediate; not protected | A violation occurred while REQ was already 1. Writing 1 clears it, acknowledging the recorded cause; writing 0 has no effect. |
| 0x028 | RCAUSE | (reserved) | 7:4 | RO | 0 | Ignored | Reads 0. |
| 0x028 | RCAUSE | REQ | 8 | W1C | 0: no reset request | Immediate; not protected | Reset request; `rst_req_o` equals REQ. Writing 1 clears it, withdrawing the request once the system has handled it; writing 0 has no effect. |
| 0x028 | RCAUSE | (reserved) | 31:9 | RO | 0 | Ignored | Reads 0. |
| 0x02C | RFCAP | CVAL | 11:0 | RO | 0x000 | Ignored | COUNT as judged by the most recent refresh request (see "Refresh"). |
| 0x02C | RFCAP | RES | 13:12 | RO | 0: no refresh request since reset | Ignored | Outcome of the most recent refresh request: 1 accepted, 2 early, 3 double. |
| 0x02C | RFCAP | (reserved) | 31:14 | RO | 0 | Ignored | Reads 0. |
| 0x030 | ID | ID | 31:0 | RO | 0x57440102 | Ignored | Block identifier, a constant: bits 31:16 = 0x5744, bits 15:8 = major revision 0x01, bits 7:0 = minor revision 0x02. |

No register access has any effect other than those listed in the register table.

## Reset

While PRESETn = 0, every register holds its reset value from the register table, `rst_req_o` = 0, IRQ = 0, PREADY = 1, and PRDATA shows the reset value of the register that PADDR selects. When PRESETn falls, every register takes its reset value at once, whatever PCLK does. The first edge after PRESETn rises is an ordinary edge: every rule in this document applies to it.

| Item | During reset | First edge on which it can change after PRESETn rises |
|---|---|---|
| FRZIN | 0 | The 2nd edge after PRESETn rises. |
| `rst_req_o` | 0 | The first violation edge. |
| IRQ | 0 | The first edge before which some IFLAG bit and its IEN bit are both 1. |
| Every other register bit | Its reset value | The first edge on which a rule in this document changes it. |
| PREADY | 1 | Never changes. |

## Keys and the configuration lock

A write to KEY is a key command. The block compares KEY (PWDATA[15:0]) with four key values and ignores PWDATA[31:16]. On the write edge:

| Key | KEY value | Effect on the write edge |
|---|---|---|
| START | 0x7A3C | If RUN = 0: RUN becomes 1 and COUNT loads the active RLD (this edge is the **START edge**). If RUN = 1: no effect besides UNLK. UNLK becomes 0. |
| UNLOCK | 0x51C7 | UNLK becomes 1. |
| REFRESH | 0xB4E2 | If RUN = 1: a refresh request (see "Refresh"). If RUN = 0: no effect besides UNLK. UNLK becomes 0. |
| RELOCK | 0x2D98 | UNLK becomes 0. |
| Any other value | | UNLK becomes 0. KEYERR becomes 1. |

A write to a protected register is **accepted** if, before its write edge, UNLK = 1 and, for PRESC, RELOAD, WINDOW and EWARN, that register's busy flag is 0. Otherwise it is **rejected**. A rejected write changes no field of any register except WRERR, which becomes 1 on its write edge. Only KEY writes change UNLK.

## Freeze input

`freeze_i` passes through a synchronizer of 2 stages, both reset to 0. On every edge, stage 1 takes `freeze_i` and stage 2 takes stage 1. FRZIN is stage 2: the level `freeze_i` has at edge t is in FRZIN after edge t+1.

The block acts on the level of FRZIN, not on its edges. The block is **halted** in every cycle in which FRZEN = 1 and FRZIN = 1. Being halted has no effect other than on counting edges (see "Prescaler").

`freeze_i` must stay at each level for at least 2 PCLK cycles, so that at least 2 consecutive edges sample each level. Faster input is illegal. There is no timeout: while `freeze_i` stays at 1 and FRZEN = 1, the block stays halted.

## Prescaler

A **counting edge** is an edge before which RUN = 1 and the block is not halted.

The prescaler keeps a **division count**, which is 0 at reset. On a counting edge, if the division count equals D − 1, where D is the divisor that the active PDIV selects in the table below, that edge is a **tick edge** and the division count becomes 0; otherwise the division count increases by 1. On every edge that is not a counting edge, the division count holds. Nothing else changes the division count.

| PDIV | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| D (counting edges per tick edge) | 1 | 2 | 4 | 8 | 16 | 32 | 64 | 128 |

## Shadowed configuration fields

PDIV, RLD, WIN and EWV are shadowed. Each has a **holding value**, which is what an APB read of the field returns; an **active value**, which is what the block uses and which no register returns; and a **busy flag** in STATUS (PVU, RVU, WVU and EVU respectively). The holding value and the active value both reset to the field's reset value.

On the write edge W of an accepted write, the holding value takes the written bits and the busy flag becomes 1.

The **transfer edge** of that write is edge W+1 if RUN = 0 before edge W+1, and otherwise the first tick edge later than edge W. On the transfer edge, the active value takes the holding value and the busy flag becomes 0.

An accepted write needs its busy flag at 0 and a transfer needs it at 1, so no edge both sets and clears a busy flag.

## Down-counter

COUNT is a 12-bit down-counter. Besides the START edge (see "Keys and the configuration lock"), COUNT changes only on tick edges. On a tick edge, the first of these rules that matches applies:

1. RFP = 1: COUNT loads the active RLD and RFP becomes 0. This is the pending refresh being applied.
2. COUNT = 0: COUNT loads the active RLD. This is a **timeout**, a violation with cause TMO.
3. Otherwise COUNT decreases by 1. If the new COUNT equals the active EWV, this is the **early-warning event**: EWIF becomes 1.

| Same-edge sources of EWIF | Result after the edge |
|---|---|
| Early-warning event, and an IFLAG write with PWDATA[0] = 1 | EWIF = 1 |

## Refresh

A KEY write of REFRESH while RUN = 1 is a **refresh request**. It is judged on its write edge; the first of these rules that matches applies:

1. RFP = 1: the request is a **double refresh**. DRIF becomes 1, and if DBLV = 1 the request is also a violation with cause DBL. RFP and COUNT do not change.
2. COUNT is greater than the active WIN: the request is an **early refresh**, a violation with cause EARLY. RFP and COUNT do not change.
3. Otherwise the request is an **accepted refresh**: RFP becomes 1.

On the write edge of every refresh request, CVAL takes COUNT and RES takes the outcome code: 1 for an accepted refresh, 2 for an early refresh, 3 for a double refresh.

An accepted refresh needs RFP = 0 and rule 1 of "Down-counter" needs RFP = 1, so no edge both sets and clears RFP.

## Violations and the reset request

A **violation** is a timeout, an early refresh, or a double refresh while DBLV = 1. On the edge of a violation:

- REQ becomes 1;
- the violation's cause bit (TMO, EARLY or DBL) becomes 1;
- MULT becomes 1 if REQ = 1 before that edge.

`rst_req_o` equals REQ in every cycle. REQ stays 1 until the write edge of an RCAUSE write with PWDATA[8] = 1, on which it becomes 0. TMO, EARLY, DBL and MULT stay 1 until the write edge of an RCAUSE write with a 1 in their bit position, on which they become 0. A violation does not change RUN, does not stop the prescaler, and has no effect on COUNT or RFP other than the rules in "Down-counter".

Same-edge collisions (an RCAUSE write cannot share its write edge with a KEY write, so EARLY and DBL have none):

| Bit | Events on the same edge | Result after the edge |
|---|---|---|
| REQ | A timeout, and an RCAUSE write with PWDATA[8] = 1 | REQ = 1 |
| TMO | A timeout, and an RCAUSE write with PWDATA[0] = 1 | TMO = 1 |
| MULT | A timeout while REQ = 1, and an RCAUSE write with PWDATA[3] = 1 | MULT = 1 |

## Interrupts

IFLAG holds four interrupt flags: EWIF (set by the early-warning event, see "Down-counter"), DRIF (set by a double refresh, see "Refresh"), KEYERR (set by a KEY write that is none of the four keys) and WRERR (set by a rejected write to a protected register). A flag becomes 1 on the edge of its event whatever its IEN bit is, and stays 1 until the write edge of an IFLAG write with a 1 in its bit position, on which it becomes 0. DRIF, KEYERR and WRERR are set only by KEY writes and protected-register writes, so they never share an edge with an IFLAG write; the EWIF collision is in "Down-counter".

IRQ is a register. On every edge it takes the OR, over the four flags, of (flag AND its IEN bit). While an IEN bit is 0, its flag still sets, holds and clears by these rules but does not drive IRQ. The write edge that changes an IEN bit does not change IRQ through that bit: IRQ uses the new IEN value from the next edge.
