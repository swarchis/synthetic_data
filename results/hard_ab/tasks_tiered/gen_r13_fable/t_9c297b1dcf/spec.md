# gen_wdt: windowed watchdog timer with a key-protected APB interface

A watchdog timer for an APB system. A 12-bit down-counter is stepped by a tick that a prescaler derives from PCLK. Software starts the watchdog with a key write and must then refresh it with another key write before the counter runs out and, when a window is programmed, not before the counter has fallen to the window value. A timeout or an early refresh is a reset event: it is recorded in a sticky cause register and can raise the reset request `rst_req_o`, which stays high until software clears it. The prescaler select, the reload value, the window value and the early-warning threshold are written to pending fields and move to the active fields that the hardware uses at later events, each tracked by a busy flag. The block also has an early-warning interrupt, a refresh capture register, two event counters and a debug freeze input.

The file `gen_r13_fable.v` contains `gen_wdt` (top) and its submodules `gen_wdt_sync2`, `gen_wdt_keydec`, `gen_wdt_cfgch`, `gen_wdt_ratio`, `gen_wdt_presc`, `gen_wdt_rfpipe`, `gen_wdt_counter`, `gen_wdt_rstlog`, `gen_wdt_diag` and `gen_wdt_irq`. Tests use only the top-level ports.

## Ports (gen_wdt)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Every register changes on its rising edge. |
| PRESETn | in | 1 | Reset, active low, asynchronous (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | APB address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | APB write data. |
| PRDATA | out | 32 | APB read data (see "APB reads and writes"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, active high (see "Interrupts"). |
| freeze_i | in | 1 | Debug freeze request, active high (see "Freeze input"). |
| rst_req_o | out | 1 | Reset request, active high. It equals CAUSE.REQ. |

## Timing conventions

- An **edge** is a rising edge of PCLK at which PRESETn = 1. "Edge E+N" and "exactly N PCLK cycles after edge E" both mean the N-th edge after edge E.
- Fields change only on edges and on reset. The value of a field **before** an edge is the value it held during the PCLK cycle that ends at that edge. A field that "sets on", "clears on", "changes on" or "takes a value on" edge E holds the new value from the start of the PCLK cycle that begins at edge E.
- Every condition and every source value in this document is evaluated on an edge with the values that all fields have before that edge and the values that the input ports have at that edge.
- An output or field that "equals" an expression of other fields follows that expression in the same PCLK cycle, with no register in between.

## APB reads and writes

The block relies on these bus rules. A transfer takes two consecutive PCLK cycles: a setup cycle with PSEL = 1 and PENABLE = 0, then an access cycle with PSEL = 1 and PENABLE = 1. PADDR, PWRITE and PWDATA hold the same values in both cycles. Because PREADY is always 1, the transfer completes on the edge that ends the access cycle. There is no error response.

- A **write edge** is an edge at which PSEL = 1, PENABLE = 1 and PWRITE = 1. It writes PWDATA to the register that PADDR selects at that edge.
- A **read edge** is an edge at which PSEL = 1, PENABLE = 1 and PWRITE = 0.
- The block does not check that a setup cycle came before a write edge or a read edge. At an edge with PSEL = 0, the values of PENABLE, PWRITE and PWDATA have no effect.
- PADDR[11:2] selects the register. PADDR[31:12] and PADDR[1:0] are ignored. The offset of a register in the table is the value of PADDR[11:0] with bits [1:0] taken as 0.
- PRDATA equals the value of the register selected by PADDR[11:2], in every PCLK cycle and for every value of PSEL, PENABLE and PWRITE. A read transfer therefore returns the field values from before its read edge, and a field that changes on edge E is first returned by a read transfer whose read edge is E+1.
- Offsets 0x034 to 0xFFC hold no register: PRDATA is 0x00000000 there and writes do nothing. Bits of a register that the table does not list read 0 and ignore writes. A write to an RO field does nothing. A write to an RC field does nothing.
- No register access has any effect other than those listed in the register table.

## Register map

Access types: RW is read and write; RO is read only; WO is write only; W1C is read, and write 1 to clear; RC is read, and cleared by a read edge. "Protected" marks a register for which a write edge with STATUS.UNLOCKED = 0 is a rejected write (see "Key commands and lock").

| Offset | Register | Field | Bits | Access | Reset value | Write timing | Function, read and write side effects |
|---|---|---|---|---|---|---|---|
| 0x000 | KEY | KEY | 15:0 | WO | Reads return 0. | On the write edge. | Key command (see "Key commands and lock"). PWDATA[31:16] is ignored. Write side effect: the selected key command, which is how software starts, refreshes, unlocks and relocks the watchdog. A read has no side effect. |
| 0x004 | CTRL (protected) | FRZEN | 0 | RW | 0: `freeze_i` has no effect. | On the write edge, in every state of the watchdog. | 1: `freeze_i` is honored (see "Freeze input"). Reads return the stored value. Side effect of a rejected write: INTSTAT.WRERR sets, which reports the lost write. |
| 0x004 | CTRL (protected) | RSTMODE | 2:1 | RW | 1: every reset event sets CAUSE.REQ. | On the write edge, in every state of the watchdog. | Reset-request mode (see "Reset events"). Reads return the stored value. Side effect of a rejected write: INTSTAT.WRERR sets, which reports the lost write. |
| 0x008 | PRESC (protected) | DIV | 3:0 | RW | 4: ratio 8. | On the write edge of an accepted write. Ignored write while STATUS.PBUSY = 1. | Pending prescaler select. Reads return the value of the latest accepted write. Side effect of an accepted write: STATUS.PBUSY sets and a configuration update of DIV_ACT starts. Side effect of a rejected write or an ignored write: INTSTAT.WRERR sets, which reports the lost write. |
| 0x008 | PRESC | DIV_ACT | 19:16 | RO | 4: ratio 8. | On the load event of a PRESC update. | Active prescaler select, used by the prescaler. No side effect. |
| 0x00C | RELOAD (protected) | RLD | 11:0 | RW | 0xFFF. | On the write edge of an accepted write. Ignored write while STATUS.RBUSY = 1. | Pending reload value. Reads return the value of the latest accepted write. Side effect of an accepted write: STATUS.RBUSY sets and a configuration update of RLD_ACT starts. Side effect of a rejected write or an ignored write: INTSTAT.WRERR sets, which reports the lost write. |
| 0x00C | RELOAD | RLD_ACT | 27:16 | RO | 0xFFF: a counter reload sets CNT to 0xFFF. | On the load event of a RELOAD update. | Active reload value, used by every counter reload. No side effect. |
| 0x010 | WINDOW (protected) | WIN | 11:0 | RW | 0xFFF. | On the write edge of an accepted write. Ignored write while STATUS.WBUSY = 1. | Pending window value. Reads return the value of the latest accepted write. Side effect of an accepted write: STATUS.WBUSY sets and a configuration update of WIN_ACT starts. Side effect of a rejected write or an ignored write: INTSTAT.WRERR sets, which reports the lost write. |
| 0x010 | WINDOW | WIN_ACT | 27:16 | RO | 0xFFF: STATUS.WOPEN is 1 for every CNT value. | On the load event of a WINDOW update. | Active window value, used by STATUS.WOPEN. No side effect. |
| 0x014 | EWARN (protected) | EWT | 11:0 | RW | 0x000. | On the write edge of an accepted write. Ignored write while STATUS.EBUSY = 1. | Pending early-warning threshold. Reads return the value of the latest accepted write. Side effect of an accepted write: STATUS.EBUSY sets and a configuration update of EWT_ACT starts. Side effect of a rejected write or an ignored write: INTSTAT.WRERR sets, which reports the lost write. |
| 0x014 | EWARN | EWT_ACT | 27:16 | RO | 0x000: the early-warning event occurs on the decrement that takes CNT to 0. | On the load event of an EWARN update. | Active early-warning threshold (see "Early warning"). No side effect. |
| 0x018 | STATUS | RUN | 0 | RO | 0: the watchdog is stopped. | See "Key commands and lock". | 1: the watchdog runs. No side effect. |
| 0x018 | STATUS | UNLOCKED | 1 | RO | 0: a write to a protected register is a rejected write. | See "Key commands and lock". | 1: the protected registers accept writes. No side effect. |
| 0x018 | STATUS | FROZEN | 2 | RO | 0: the prescaler is not held. | See "Freeze input". | 1: the prescaler is held. No side effect. |
| 0x018 | STATUS | RFPEND | 3 | RO | 0: no refresh is pending. | See "Refresh". | 1: an issued refresh has not reached its execution edge. No side effect. |
| 0x018 | STATUS | WOPEN | 4 | RO | 1: the window is open. | See "Counter". | 1: the window is open. No side effect. |
| 0x018 | STATUS | PBUSY | 8 | RO | 0: no PRESC update is in progress. | See "Configuration updates". | Busy flag of PRESC. No side effect. |
| 0x018 | STATUS | RBUSY | 9 | RO | 0: no RELOAD update is in progress. | See "Configuration updates". | Busy flag of RELOAD. No side effect. |
| 0x018 | STATUS | WBUSY | 10 | RO | 0: no WINDOW update is in progress. | See "Configuration updates". | Busy flag of WINDOW. No side effect. |
| 0x018 | STATUS | EBUSY | 11 | RO | 0: no EWARN update is in progress. | See "Configuration updates". | Busy flag of EWARN. No side effect. |
| 0x01C | COUNT | CNT | 11:0 | RO | 0xFFF. | See "Counter". | The down-counter. No side effect. |
| 0x01C | COUNT | PSC | 23:16 | RO | 0. | See "Prescaler". | The prescaler count. No side effect. |
| 0x020 | CAUSE (protected) | TO | 0 | W1C | 0: no timeout event is recorded. | On the write edge. | Sticky: a timeout event occurred. Write side effect: a written 1 clears the bit, which acknowledges the recorded cause. Side effect of a rejected write: INTSTAT.WRERR sets, which reports the lost write. |
| 0x020 | CAUSE (protected) | EARLY | 1 | W1C | 0: no early refresh is recorded. | On the write edge. | Sticky: an early refresh occurred. Write side effects: as for TO. |
| 0x020 | CAUSE (protected) | MULT | 2 | W1C | 0: no repeated reset event is recorded. | On the write edge. | Sticky: a reset event occurred while TO or EARLY was already 1. Write side effects: as for TO. |
| 0x020 | CAUSE (protected) | REQ | 3 | W1C | 0: `rst_req_o` is 0. | On the write edge. | The reset request. Write side effect: a written 1 clears the bit, which releases `rst_req_o`. Side effect of a rejected write: as for TO. |
| 0x024 | INTEN | EWIE, UPDIE, RSTEVIE, RFDUPIE, KEYERRIE, WRERRIE | 0, 1, 2, 3, 4, 5 | RW | 0: no source drives IRQ. | On the write edge, in every state of the watchdog. | Bit n enables INTSTAT bit n for IRQ. Reads return the stored value. No side effect. |
| 0x028 | INTSTAT | EW | 0 | W1C | 0. | On the write edge. | Sticky: early-warning event. Write side effect: a written 1 clears the bit, which acknowledges the event. |
| 0x028 | INTSTAT | UPD | 1 | W1C | 0. | On the write edge. | Sticky: a busy flag cleared. Write side effect: as for EW. |
| 0x028 | INTSTAT | RSTEV | 2 | W1C | 0. | On the write edge. | Sticky: reset event. Write side effect: as for EW. |
| 0x028 | INTSTAT | RFDUP | 3 | W1C | 0. | On the write edge. | Sticky: duplicate refresh. Write side effect: as for EW. |
| 0x028 | INTSTAT | KEYERR | 4 | W1C | 0. | On the write edge. | Sticky: bad key. Write side effect: as for EW. |
| 0x028 | INTSTAT | WRERR | 5 | W1C | 0. | On the write edge. | Sticky: rejected write or ignored write. Write side effect: as for EW. |
| 0x02C | RFCAP | CAP | 11:0 | RO | 0. | On every execution edge. | CNT from before the latest execution edge (see "Refresh"). No side effect. |
| 0x02C | RFCAP | RFOK | 16 | RO | 0. | On every execution edge. | 1: the latest executed refresh was an accepted refresh. 0: it was an early refresh, or no refresh has executed since reset. No side effect. |
| 0x030 | EVCNT | NREF | 7:0 | RC | 0. | See "Event counters". | Number of accepted refreshes. Read side effect: a read edge clears the field, so that each read returns the count since the previous read. |
| 0x030 | EVCNT | NEVT | 15:8 | RC | 0. | See "Event counters". | Number of reset events. Read side effect: a read edge clears the field, so that each read returns the count since the previous read. |

## Reset

While PRESETn = 0, every field holds its reset value from the register table, the synchronized freeze level is 0, IRQ = 0, `rst_req_o` = 0, PREADY = 1, and PRDATA follows its rule with the reset values. The reset values are taken asynchronously, at the moment PRESETn falls. Reset discards an issued refresh that has not reached its execution edge and a configuration update that has not reached its load event. The first edge after PRESETn rises is the first edge on which a field, IRQ or `rst_req_o` can change.

## Key commands and lock

A write edge at KEY executes the command that PWDATA[15:0] selects.

| PWDATA[15:0] | Command | Effect on the write edge |
|---|---|---|
| 0x3C96 | UNLOCK | STATUS.UNLOCKED sets. |
| 0xC369 | RELOCK | STATUS.UNLOCKED clears. |
| 0xA5E1 | START | If STATUS.RUN = 0: RUN sets and a counter reload occurs (see "Counter"). If RUN = 1: no effect. |
| 0x6D2B | REFRESH | If RUN = 1: see "Refresh". If RUN = 0: no effect. |
| any other value | bad key | STATUS.UNLOCKED clears and INTSTAT.KEYERR sets. |

A command changes nothing other than what its row lists. RUN is cleared only by reset.

CTRL, PRESC, RELOAD, WINDOW, EWARN and CAUSE are the **protected registers**. A write edge at a protected register with UNLOCKED = 0 is a **rejected write**: INTSTAT.WRERR sets on that edge and nothing else changes. INTEN and INTSTAT are not protected.

## Configuration updates

PRESC, RELOAD, WINDOW and EWARN each have a pending field (DIV, RLD, WIN, EWT), an active field (DIV_ACT, RLD_ACT, WIN_ACT, EWT_ACT) and a busy flag in STATUS. The hardware uses only the active fields.

- An **accepted write** is a write edge at one of these registers with UNLOCKED = 1 and that register's busy flag = 0. On the write edge the pending field takes the low bits of PWDATA (4 bits for DIV, 12 bits for RLD, WIN and EWT) and the busy flag sets. All values of the pending field are legal. RUN and FROZEN do not enter this condition.
- An **ignored write** is a write edge at one of these registers with UNLOCKED = 1 and that register's busy flag = 1: INTSTAT.WRERR sets on that edge and nothing else changes.
- The **load event** of an accepted write with write edge W is the first of the edges W+3, W+4, W+5, ... at which the register's load condition holds. On the load event the active field takes the value of the pending field.
- The busy flag clears exactly 2 PCLK cycles after the load event. INTSTAT.UPD sets on the edge on which a busy flag clears.

| Register | Busy flag | Load condition |
|---|---|---|
| PRESC | PBUSY | Holds at every edge. |
| RELOAD | RBUSY | RUN = 0, or the edge is a tick edge. |
| WINDOW | WBUSY | RUN = 0, or the edge is a tick edge. |
| EWARN | EBUSY | RUN = 0, or a counter reload occurs on the edge. |

Same-edge collision for a busy flag:

| Events on one edge | Result |
|---|---|
| The busy flag clears and a write edge at its register with UNLOCKED = 1 | The write is an ignored write; the busy flag is 0 after the edge. |

## Prescaler

DIV_ACT selects the division ratio:

| DIV_ACT | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ratio | 2 | 3 | 4 | 6 | 8 | 12 | 16 | 24 | 32 | 48 | 64 | 96 | 128 | 192 | 256 | 256 |

For DIV_ACT = 0 to 14 the ratio is (2 + DIV_ACT[0]) × 2^DIV_ACT[3:1]; DIV_ACT = 15 selects 256. Worked example: DIV_ACT = 11 is binary 1011, so DIV_ACT[0] = 1 and DIV_ACT[3:1] = 5, and the ratio is (2 + 1) × 2^5 = 96.

COUNT.PSC is the prescaler count. On every edge:

| Condition | PSC after the edge | Kind of edge |
|---|---|---|
| RUN = 1, FROZEN = 0 and PSC ≥ ratio − 1 | 0 | **tick edge** |
| RUN = 1, FROZEN = 0 and PSC < ratio − 1 | PSC + 1 | not a tick edge |
| RUN = 0 or FROZEN = 1 | unchanged | not a tick edge |

The largest value PSC reaches is 255.

## Freeze input

`freeze_i` is sampled at every edge by a 2-stage synchronizer. The **synchronized freeze level** is 0 during reset and stays 0 on the first edge after reset. On every later edge E+1 it takes the level that `freeze_i` had at edge E. STATUS.FROZEN equals the synchronized freeze level AND CTRL.FRZEN. FROZEN acts only through the prescaler table.

The block acts on the sampled level of `freeze_i`, not on either of its edges. `freeze_i` must stay at each level for at least 2 PCLK cycles; a shorter high or low time is illegal. `freeze_i` may stay at either level for any length of time: there is no timeout, and the synchronized freeze level keeps following it.

## Counter

COUNT.CNT is the down-counter. On every edge the first row whose condition holds applies:

| Row | Condition | CNT after the edge | Name of the event |
|---|---|---|---|
| 1 | The edge is the write edge of a START command with RUN = 0. | RLD_ACT | **counter reload** |
| 2 | The edge is the execution edge of an accepted refresh. | RLD_ACT | **counter reload** |
| 3 | The edge is a tick edge and CNT = 0. | RLD_ACT | **timeout event**, which is also a **counter reload** |
| 4 | The edge is a tick edge and CNT ≠ 0. | CNT − 1 | **decrement** |
| 5 | None of the above. | unchanged | |

STATUS.WOPEN equals 1 when CNT ≤ WIN_ACT and 0 otherwise.

All values of RLD_ACT and WIN_ACT, including 0, 1 and 0xFFF, follow these rules with no special case. CNT never wraps.

## Refresh

- An **issued refresh** is a write edge of a REFRESH command with RUN = 1 and STATUS.RFPEND = 0. RFPEND sets on that write edge. The **execution edge** of the issued refresh is exactly 3 PCLK cycles after its write edge. RFPEND clears on the execution edge.
- A **duplicate refresh** is a write edge of a REFRESH command with RUN = 1 and RFPEND = 1: INTSTAT.RFDUP sets on that edge and nothing else changes.
- On the execution edge, the refresh is an **accepted refresh** if WOPEN = 1 and an **early refresh** if WOPEN = 0. An accepted refresh is a counter reload and increments EVCNT.NREF. An early refresh is a reset event and does not reload the counter.
- On every execution edge RFCAP.CAP takes CNT and RFCAP.RFOK takes WOPEN.

Same-edge collision for RFPEND:

| Events on one edge | Result |
|---|---|
| The execution edge of an issued refresh and a write edge of a REFRESH command | The write is a duplicate refresh; RFPEND is 0 after the edge. |

## Early warning

An **early-warning event** occurs on a decrement for which CNT − 1 equals EWT_ACT. INTSTAT.EW sets on that edge. With EWT_ACT = 0xFFF no decrement can produce the event.

## Reset events

A **reset event** is a timeout event or an early refresh. On the edge of a reset event:

- CAUSE.TO sets if the event is a timeout event; CAUSE.EARLY sets if it is an early refresh;
- CAUSE.MULT sets if CAUSE.TO = 1 or CAUSE.EARLY = 1;
- CAUSE.REQ sets as CTRL.RSTMODE selects:

| RSTMODE | CAUSE.REQ on a reset event |
|---|---|
| 0 | Does not set. |
| 1 | Sets. |
| 2 | Sets if CAUSE.TO = 1 or CAUSE.EARLY = 1. |
| 3 | Reserved value. It is stored and read back as 3 and acts as RSTMODE = 1. |

- INTSTAT.RSTEV sets;
- EVCNT.NEVT increments.

A write edge at CAUSE with UNLOCKED = 1 clears each of TO, EARLY, MULT and REQ whose PWDATA bit is 1.

Same-edge collision for each CAUSE bit:

| Events on one edge | Result |
|---|---|
| A reset event sets the bit and a write clears it | The bit is 1 after the edge. |

## Event counters

EVCNT.NREF increments on every accepted refresh and EVCNT.NEVT increments on every reset event. Each field saturates: an increment at 255 leaves 255. A read edge at EVCNT clears both fields.

Same-edge collision for each EVCNT field:

| Events on one edge | Result |
|---|---|
| The field's increment and a read edge at EVCNT | The read transfer returns the value from before the edge; the field is 1 after the edge. |

## Interrupts

| INTSTAT bit | Name | Sets on the edge of |
|---|---|---|
| 0 | EW | an early-warning event |
| 1 | UPD | a busy flag clearing |
| 2 | RSTEV | a reset event |
| 3 | RFDUP | a duplicate refresh |
| 4 | KEYERR | a bad key |
| 5 | WRERR | a rejected write or an ignored write |

Each INTSTAT bit sets on the edge of its event whatever INTEN holds, and stays 1 until it is cleared. A write edge at INTSTAT clears each bit whose PWDATA bit is 1. A write edge at INTEN stores PWDATA[5:0].

IRQ is a register. On every edge it takes 1 if (INTSTAT AND INTEN) ≠ 0 and takes 0 otherwise. A source whose INTEN bit is 0 sets its INTSTAT bit and has no effect on IRQ. When a write edge U sets an INTEN bit whose INTSTAT bit is 1, IRQ is 1 from edge U+1.

Same-edge collision for each INTSTAT bit:

| Events on one edge | Result |
|---|---|
| The bit's event and a write that clears the bit | The bit is 1 after the edge. |
