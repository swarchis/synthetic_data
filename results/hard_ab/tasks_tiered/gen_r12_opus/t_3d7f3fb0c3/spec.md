# gen_wdt: windowed watchdog timer with key-protected APB registers

A windowed watchdog. Once software starts it, a 12-bit down-counter, clocked by a prescaled tick derived from PCLK, counts toward zero, and software must refresh it in time, but not too early: a refresh is accepted only while the counter is at or below a window value. A tick that finds the counter already at zero (a timeout) raises a reset request on `rst_req_o`. Writing the refresh key outside the window, writing it again while an earlier refresh is still waiting to be applied, and key-protection violations are faults: each always sets an interrupt flag and, if enabled, also raises the reset request. The reset request stays high until software releases it, and a sticky register records the cause. An early-warning interrupt fires when the counter counts down to a programmable value, and a debug freeze input can stop the counter.

The configuration registers (CFG, PR, RLR, WINR, EWR) are protected by a key sequence. The prescaler, reload, window and early-warning registers are double-buffered: a write sets a busy flag, and the new value takes effect only at the next update point.

The file `gen_r12_opus.v` contains these modules: `gen_wdt` (top: APB slave and registers), `gen_wdt_sync2` (freeze input synchronizer), `gen_wdt_keyctl` (keys and write protection), `gen_wdt_shadow` (double-buffered register), `gen_wdt_core` (prescaler and counter), `gen_wdt_rstctl` (reset request and reset cause) and `gen_wdt_irq` (interrupts). Tests use only the top-level ports.

## Ports (gen_wdt)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. Apart from reset, every register changes only on rising edges of PCLK. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value as soon as PRESETn is 0 and holds it while PRESETn is 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, a register (see "Interrupts"). Reset 0. |
| rst_req_o | out | 1 | Reset request, a register (see "Reset request and reset cause"). Reset 0. |
| freeze_i | in | 1 | Debug freeze request, active high (see "Debug freeze"). |

## Conventions

An *edge* is a rising edge of PCLK. A *cycle* is the clock period that ends at an edge. When a rule says a register changes "at the end of cycle c" (or "at the edge ending cycle c"), the new value is visible from cycle c + 1 on. A condition that names a register or flag ("if CNT = 0", "while RUN = 1") uses the value that register has during that cycle, that is, before the edge that ends the cycle.

A write takes place in a cycle with PSEL = PENABLE = PWRITE = 1 (the APB access cycle); its *write edge* is the edge that ends that cycle. "Edge E + n" means the n-th edge after edge E.

## APB writes and reads

- **Writes:** on the write edge, the register selected by PADDR[11:2] takes the bits of PWDATA listed for it; all other PWDATA bits are ignored. PADDR[31:12] and PADDR[1:0] are ignored, so the 4 KB register block repeats every 4 KB, and an unaligned address selects the word that contains it. Writes to unmapped addresses and to the read-only registers (SR, CNT, ID) have no effect. There are no wait states and no error response.
- **Reads:** PRDATA is combinational. In every cycle with PSEL = 1 and PWRITE = 0 (both the setup and the access cycle of a read), PRDATA shows the current value of the register selected by PADDR[11:2], with reserved bits 0. KEY and every unmapped address read as 0. In all other cycles (PSEL = 0, or PWRITE = 1) PRDATA is 0. Reads have no side effects.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x000 | KEY | 16 | W | (reads 0) | Key register: PWDATA[15:0] is the key value (see "Keys and write protection"). |
| 0x004 | CFG | 5 | RW, protected | 0x02 | Fault reactions, freeze enable, lock (see below). |
| 0x008 | PR | 8 | RW, protected, double-buffered | 0xFF | Prescaler: one tick every PR + 1 counting cycles. |
| 0x00C | RLR | 12 | RW, protected, double-buffered | 0xFFF | Reload value of the counter. |
| 0x010 | WINR | 12 | RW, protected, double-buffered | 0xFFF | Window value: a refresh is early while CNT > WINR. |
| 0x014 | EWR | 12 | RW, protected, double-buffered | 0x000 | Early-warning value. |
| 0x018 | SR | 8 | R | 0x00 | Status (see below). |
| 0x01C | CNT | 12 | R | 0xFFF | Current counter value. |
| 0x020 | IER | 4 | RW | 0x0 | Interrupt enables, same bit layout as IFR. Written from PWDATA[3:0] at the write edge. |
| 0x024 | IFR | 4 | R, write 1 to clear | 0x0 | Interrupt flags (see "Interrupts"). |
| 0x028 | RSTSR | 9 | R, write 1 to clear / release | 0x000 | Reset cause and reset request (see "Reset request and reset cause"). |
| 0xFFC | ID | 32 | R | 0x57440102 | Identification value (constant). |

All other word offsets in the 4 KB block are unmapped. For the double-buffered registers, reads return the *active* value (see "Double-buffered registers"), not the last value written. The value of every register is zero-extended to 32 bits on PRDATA.

**CFG** (protected; not double-buffered):

| Bit | Name | Meaning |
|---|---|---|
| 0 | FRZEN | 1: a high synchronized `freeze_i` stops counting (see "Debug freeze"). |
| 1 | ERST | 1: an early refresh is also a reset event. |
| 2 | DRST | 1: a double refresh is also a reset event. |
| 3 | KRST | 1: a key violation is also a reset event. |
| 4 | LOCK | Set-only. 1: the UNLOCK key value is no longer accepted. |

A write to CFG that the protection permits sets bits 3:0 to PWDATA[3:0] at the write edge, and sets LOCK to 1 if PWDATA[4] = 1 (PWDATA[4] = 0 leaves LOCK unchanged). LOCK returns to 0 only through PRESETn. New CFG values are in effect from the cycle after the write edge.

**SR** (read only):

| Bit | Name | Meaning |
|---|---|---|
| 0 | PVU | PR busy: a written PR value is waiting to become active. |
| 1 | RVU | RLR busy. |
| 2 | WVU | WINR busy. |
| 3 | EVU | EWR busy. |
| 4 | RUN | The watchdog is running. |
| 5 | UNLK | The protected registers are writable. |
| 6 | RFP | A refresh is pending. |
| 7 | FRZ | Counting is frozen: the synchronized `freeze_i` AND CFG.FRZEN, whether or not RUN = 1. |

## Keys and write protection

A write to KEY is decoded from PWDATA[15:0]; PWDATA[31:16] is ignored. The key values are:

| PWDATA[15:0] | Name | Effect at the write edge |
|---|---|---|
| 0xC3C3 | START | If RUN = 0: starts the watchdog (see "Prescaler and counter"). If RUN = 1: no effect. |
| 0x5A5A | UNLOCK | If CFG.LOCK = 0: opens the unlock window. If CFG.LOCK = 1: a bad key. |
| 0xA5A5 | REFRESH | If RUN = 1: a refresh request (see "Refresh"). If RUN = 0: no effect. |
| 0x3C3C | RELOCK | UNLK becomes 0. |
| any other value | (bad key) | A key violation; UNLK becomes 0. |

**Unlock window.** An accepted UNLOCK sets UNLK to 1 at its write edge E. UNLK then stays 1 during the 64 cycles that end at edges E + 1 to E + 64, and becomes 0 at edge E + 64, unless the window ends earlier or is restarted:
- RELOCK or a bad key makes UNLK 0 at its write edge.
- Another accepted UNLOCK restarts the window: 64 cycles counted from its own write edge.

START, REFRESH and writes to registers other than KEY do not change UNLK or the remaining length of the window. The window is counted in PCLK cycles; `freeze_i` does not affect it.

**Protected registers** are CFG, PR, RLR, WINR and EWR; KEY, IER, IFR and RSTSR can be written at any time. A write to a protected register is *permitted* if UNLK = 1 in its access cycle. A permitted write to CFG takes effect as described under CFG; a permitted write to PR, RLR, WINR or EWR follows the rules in "Double-buffered registers". A write to a protected register while UNLK = 0 is ignored and is a key violation.

**Key violation.** A key violation happens in the access cycle of (a) a write of a bad key to KEY, or (b) a write to a protected register while UNLK = 0. At its write edge, IFR.KEYF becomes 1, and if CFG.KRST = 1 the cycle is a reset event with cause KEY. Nothing else is a key violation: in particular START while RUN = 1, REFRESH while RUN = 0, RELOCK while UNLK = 0, a permitted write that is ignored because the register is busy, and writes to unprotected or unmapped addresses are not.

## Double-buffered registers (PR, RLR, WINR, EWR)

Each of these registers has an *active* value, which is what reads return and what the watchdog uses, and a busy bit in SR (PVU, RVU, WVU, EVU). PR is written from PWDATA[7:0]; RLR, WINR and EWR from PWDATA[11:0].

- A permitted write in a cycle where the register's busy bit is 0 is *accepted*: the written value is held as the register's pending value, and the busy bit becomes 1 at the write edge. The active value does not change at that edge.
- A permitted write in a cycle where the register's busy bit is 1 is ignored. The pending value is not replaced. This is not a key violation.
- **Update points** are the tick cycles (see "Prescaler and counter") and every cycle in which RUN = 0.
- At the end of an update-point cycle in which a register's busy bit is 1, its active value takes the pending value and its busy bit becomes 0.

Every rule that uses an active value in some cycle uses the value the register has in that cycle. When an update point is also a tick, the tick's actions use the active values from before the update; the new values apply from the next cycle on.

## Prescaler and counter

After reset the watchdog is stopped (RUN = 0) and CNT is 0xFFF. Only PRESETn stops a running watchdog.

**Start.** A START write in a cycle with RUN = 0 makes, at its write edge, RUN = 1, CNT = the active RLR value, and the prescaler count 0.

**Counting cycles.** A counting cycle is a cycle with RUN = 1 and SR.FRZ = 0.

**Prescaler.** An 8-bit prescaler count (reset 0, not readable) runs on counting cycles. A *tick cycle* is a counting cycle in which the prescaler count equals the active PR value. At the end of a tick cycle the prescaler count becomes 0; at the end of any other counting cycle it increases by 1. In cycles that are not counting cycles it holds (apart from START, above). With PR = 0 every counting cycle is a tick cycle; with PR = 1, every second one.

**Counter.** CNT changes only at a START write edge and at the end of tick cycles. At the end of a tick cycle, the first matching rule applies:

1. If RFP = 1: the pending refresh is applied. CNT takes the active RLR value and RFP becomes 0. This tick is neither a timeout nor an early warning, whatever the value of CNT.
2. Otherwise, if CNT = 0: a **timeout**. CNT takes the active RLR value, and the cycle is a reset event with cause TMO.
3. Otherwise CNT decreases by 1. If the new value (CNT − 1) equals the active EWR value, it is an **early warning**: IFR.EWF becomes 1.

The counter never wraps below 0. With RLR = 0, every tick cycle without a pending refresh is a timeout.

## Refresh

A REFRESH write in a cycle with RUN = 1 is evaluated with the values of that access cycle, in this order:

1. If RFP = 1, it is a **double refresh**. IFR.DBLF becomes 1 at the write edge, and if CFG.DRST = 1 the cycle is a reset event with cause DBL. The write has no other effect: there is no window check, and the refresh that is already pending stays pending.
2. Otherwise, if CNT > the active WINR value, it is an **early refresh**. IFR.EARLYF becomes 1 at the write edge, and if CFG.ERST = 1 the cycle is a reset event with cause EARLY. The refresh is discarded: RFP stays 0 and CNT is not affected.
3. Otherwise the refresh is accepted: RFP becomes 1 at the write edge. It is applied at the end of the next tick cycle that follows the write edge (counter rule 1). If the access cycle of the REFRESH write is itself a tick cycle, that tick acts with RFP = 0.

With WINR = 0xFFF no refresh is early. With WINR = 0 a refresh is accepted only while CNT = 0.

## Early warning

IFR.EWF becomes 1 at the end of a tick cycle in which counter rule 3 decrements CNT to the active EWR value. Loading CNT (at START, when a refresh is applied, or at a timeout) never sets EWF, even if the loaded value equals EWR. With EWR = 0, the warning comes at the tick that takes CNT from 1 to 0. A decrement never produces 0xFFF, so EWR = 0xFFF never gives an early warning.

## Debug freeze

`freeze_i` passes through a two-stage synchronizer clocked by PCLK (both stages reset to 0): the synchronized value during the cycle that ends at edge k + 2 is the value `freeze_i` had at edge k. SR.FRZ is the synchronized value AND CFG.FRZEN in the current cycle.

While SR.FRZ = 1 there are no counting cycles: the prescaler count and CNT hold, and there are no tick cycles. So no refresh is applied, no timeout or early warning occurs, and while RUN = 1 no update point occurs. Everything else continues normally while frozen: APB accesses, all key handling (START, the unlock window, refresh evaluation, double and early refresh detection), the reset request hold time, interrupt flags and IRQ.

## Reset request and reset cause

A **reset event** is a cycle with at least one of: a timeout; an early refresh with CFG.ERST = 1; a double refresh with CFG.DRST = 1; a key violation with CFG.KRST = 1 (CFG values of that cycle). Several of these in the same cycle are one reset event. At the end of a reset-event cycle:
- `rst_req_o` becomes 1 (if it is already 1, it stays 1);
- the RSTSR cause bit of every cause present in that cycle becomes 1;
- the hold time restarts from that edge.

A reset event has no other effect on the watchdog (the counter reload at a timeout is part of the counter rules, not of the reset event). `rst_req_o` does not reset the block; only PRESETn does.

**RSTSR**:

| Bit | Name | Read | Write |
|---|---|---|---|
| 0 | TMO | Cause: timeout. | 1 clears. |
| 1 | EARLY | Cause: early refresh (with ERST = 1). | 1 clears. |
| 2 | DBL | Cause: double refresh (with DRST = 1). | 1 clears. |
| 3 | KEY | Cause: key violation (with KRST = 1). | 1 clears. |
| 7:4 | | 0 | Ignored. |
| 8 | RRQ | The current value of `rst_req_o`. | 1 requests release (below). |

**Cause bits** are sticky: once set they stay 1 until software clears them or PRESETn. A write to RSTSR clears, at its write edge, each cause bit whose PWDATA bit (3 to 0) is 1, except a cause bit that is being set by a reset event in that same cycle: setting wins, and that bit stays 1. Writing 0 to a cause bit leaves it unchanged. RSTSR is not protected.

**Release.** `rst_req_o` stays 1 until a write to RSTSR with PWDATA[8] = 1 releases it. With the most recent reset event's edge at E, a release whose write edge is E + 16 or later makes `rst_req_o` 0 at that write edge; a release whose write edge is E + 1 to E + 15 is ignored (it is not remembered). A release in an access cycle that is itself a reset event is overridden: `rst_req_o` stays 1 and the hold time restarts. A release while `rst_req_o` = 0 has no effect. Clearing cause bits does not release `rst_req_o`, and releasing does not clear cause bits; one write can do both. The hold time is counted in PCLK cycles; `freeze_i` does not affect it.

## Interrupts

IFR flags:

| Bit | Name | Set by |
|---|---|---|
| 0 | EWF | An early warning. |
| 1 | EARLYF | An early refresh (whatever CFG.ERST is). |
| 2 | DBLF | A double refresh (whatever CFG.DRST is). |
| 3 | KEYF | A key violation (whatever CFG.KRST is). |

Each flag becomes 1 at the end of a cycle in which its event happens, and stays 1 until cleared. A write to IFR clears, at its write edge, each flag whose PWDATA bit (3 to 0) is 1, except a flag that is being set by its event in the same cycle: setting wins. Writing 0 leaves a flag unchanged. IER bits enable the flags with the same bit numbers; IER does not affect whether flags set.

IRQ is a register (reset 0). At every edge it takes the OR, over bits 0 to 3, of (IFR bit AND IER bit) as they are in the cycle that the edge ends. So IRQ is 1 in cycle c + 1 exactly when some IFR bit and the same IER bit are both 1 in cycle c.
