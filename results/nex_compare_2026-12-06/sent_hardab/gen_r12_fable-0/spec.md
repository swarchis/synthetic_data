# gen_wdt: windowed watchdog timer with key-protected APB interface

A system watchdog. A 12-bit down-counter is clocked by a tick that an 8-bit prescaler derives from PCLK. Software starts the watchdog with a key and must then refresh it with another key before the counter expires, and, when a window is programmed, not before the counter has fallen to the window value. A timeout, an early refresh and (in strict mode) an invalid key or a write to a locked register are *reset events*: each sets a sticky cause flag and, depending on the control register, raises the reset request `rst_req_o`, which then stays high until software clears it. The configuration registers are write-protected by a lock that is opened and closed with keys and that also closes by itself after a fixed time. Each configuration register has a busy flag, and a newly written value takes effect only at a later event (the next tick, or the next load of the counter). An early-warning point in the count-down can raise an interrupt, and a debug freeze input stops the time base.

The file `gen_r12_fable.v` contains these modules: `gen_wdt` (top: APB decode, control register, read data), `wdt_sync2` (freeze synchronizer), `wdt_keylock` (keys, lock and unlock timer), `wdt_cfgreg` (configuration register with busy flag, used three times), `wdt_prescaler` (divider register and tick generator), `wdt_counter` (down-counter, refresh and window), `wdt_rstctl` (reset events and reset request) and `wdt_intc` (interrupt flags and IRQ). Tests use only the top-level ports.

## Ports (gen_wdt)

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, **asynchronous**: every register takes its reset value immediately when PRESETn falls and holds it while PRESETn = 0. |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [11:2] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB writes and reads"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request, active high (see "Interrupts"). |
| freeze_i | in | 1 | Debug freeze request, active high (see "Debug freeze"). |
| rst_req_o | out | 1 | Reset request, active high. Equal to RSTSTAT.REQ in every cycle. |

## Timing conventions

Everything is clocked by rising edges of PCLK. A *cycle* is the time from one rising edge to the next. A register changes at a rising edge and holds the new value during the following cycle. In this document "on an edge" means on a rising edge of PCLK at which PRESETn = 1. All inputs, PRESETn included, are assumed to change between rising edges, never exactly on one.

Every rule that makes something happen on an edge decides it from the values that the inputs and the registers have in the cycle that ends at that edge (their values *before the edge*). Nothing that is written or changed on an edge is seen by any other rule on that same edge. Where two rules would change the same bit on the same edge, the priority is stated with the rule.

A bit described as *combinational* is a function of the current register values and changes in the same cycle as they do.

## APB writes and reads

- **Writes.** A write happens on the edge that ends a cycle with PSEL = 1, PENABLE = 1 and PWRITE = 1 (the *write cycle*; the edge is the *write edge*). The register is selected by PADDR[11:2] in that cycle and the data is PWDATA in that cycle. PADDR[31:12] and PADDR[1:0] are ignored, so each register also answers at every address that differs from its offset only in those bits. A write to STATUS, to COUNT or to an unmapped offset (PADDR[11:0] from 0x02C to 0xFFF) does nothing at all. Writes to read-only fields and to reserved bits are ignored. There is no error response.
- **Reads.** PRDATA is combinational: in every cycle, whatever PSEL, PENABLE and PWRITE are, it shows the current value of the register selected by PADDR[11:2]. Reserved bits read 0. KEY and every unmapped offset read 0x00000000. No read has any side effect.
- PREADY is always 1: every transfer completes in its access cycle.

## Register map

| Offset | Name | Bits used | Access | Reset value | Meaning |
|---|---|---|---|---|---|
| 0x000 | KEY | 16 | W | (reads 0x00000000) | Key register (see "Keys and the register lock"). |
| 0x004 | CTRL | 4 | RW, protected | 0x00000004 | Control. |
| 0x008 | PRESC | 8 | RW, protected, busy flag | 0x00000003 | [7:0] DIV: prescaler divider. |
| 0x00C | RELOAD | 12 | RW, protected, busy flag | 0x00000FFF | [11:0] RLD: counter reload value. |
| 0x010 | WINDOW | 12 | RW, protected, busy flag | 0x00000FFF | [11:0] WIN: refresh window value. |
| 0x014 | EWARN | 12 | RW, protected, busy flag | 0x00000000 | [11:0] EWT: early-warning threshold. |
| 0x018 | STATUS | 9 | R | 0x00000000 | State flags. |
| 0x01C | COUNT | 12 | R | 0x00000FFF | [11:0] CNT: the watchdog counter. |
| 0x020 | RSTSTAT | 6 + 12 | W1C / R, protected | 0x00000000 | Reset-cause flags and reset request. |
| 0x024 | INTFLAG | 5 | W1C | 0x00000000 | Interrupt flags. |
| 0x028 | INTEN | 5 | RW | 0x00000000 | Interrupt enables. |

"Protected" registers can be written only while the lock is open (see "Keys and the register lock"). All bits not listed here or below are reserved.

**CTRL**

| Bit | Name | Reset | Meaning |
|---|---|---|---|
| 0 | FRZEN | 0 | 1: `freeze_i` is honoured (see "Debug freeze"). |
| 1 | STRICT | 0 | 1: strict mode requested (see "Strict mode"). |
| 2 | RSTEN | 1 | Reset request enable. 0: no reset event raises the reset request (see "Reset events, RSTSTAT and rst_req_o"). |
| 3 | TWOSTG | 0 | 1: two-stage mode: a reset event raises the reset request only while INTFLAG.EVT is still set. |

A write to CTRL in a cycle with UNLK = 1 stores PWDATA[3:0] in these bits on the write edge. CTRL has no busy flag: the new values hold from the cycle after the write edge.

**STATUS** (read-only)

| Bit | Name | Meaning |
|---|---|---|
| 0 | RUN | The watchdog has been started. |
| 1 | UNLK | The lock is open (1 = protected registers can be written). |
| 2 | PEND | A load of the counter is pending. |
| 3 | FRZ | The time base is frozen. Combinational (see "Debug freeze"). |
| 4 | PBUSY | Busy flag of PRESC. |
| 5 | RBUSY | Busy flag of RELOAD. |
| 6 | WBUSY | Busy flag of WINDOW. |
| 7 | EBUSY | Busy flag of EWARN. |
| 8 | WOPEN | Window open. Combinational (see "Refresh and the window"). |

**RSTSTAT**

| Bits | Name | Access | Meaning |
|---|---|---|---|
| 0 | TOF | W1C | Cause flag: timeout. |
| 1 | WINF | W1C | Cause flag: early refresh. |
| 2 | KEYF | W1C | Cause flag: invalid key in strict mode. |
| 3 | ACCF | W1C | Cause flag: lock violation in strict mode. |
| 4 | REQ | W1C, only while HOLD = 0 | Reset request; drives `rst_req_o`. |
| 5 | HOLD | R | REQ cannot be cleared yet. |
| 27:16 | FCNT | R | CNT captured at the first reset event. |

**INTFLAG** (W1C) and **INTEN** (RW): bit 0 EWF, bit 1 KEYERR, bit 2 LOCKERR, bit 3 BUSYERR, bit 4 EVT. INTEN bit i enables INTFLAG bit i.

## Keys and the register lock

A write to KEY is a *key write*. Only PWDATA[15:0] is examined; PWDATA[31:16] is ignored. KEY is never locked: a key write acts whatever the state of the lock. Nothing is stored in KEY.

| Key | PWDATA[15:0] | Effect on the write edge |
|---|---|---|
| START | 0xB007 | If RUN = 0: RUN sets and PEND sets. If RUN = 1: no effect. |
| UNLOCK | 0x0C5A | UNLK sets, and the unlock timer is loaded. |
| REFRESH | 0xFEED | If RUN = 1: a refresh request (see "Refresh and the window"). If RUN = 0: no effect. |
| RELOCK | 0x10CC | UNLK clears. |
| invalid | any other value | UNLK clears and INTFLAG.KEYERR sets. In strict mode it is also a reset event (see "Strict mode"). |

START and REFRESH do not change UNLK themselves. UNLK resets to 0 (locked).

**Unlock timer.** A 6-bit timer, reset to 0, closes the lock again. The write edge of every UNLOCK key loads it with 63, whether UNLK is 0 or 1 before that edge and whatever else happens on it. On every other edge, if the timer is not 0, it decrements by 1. On an edge before which the timer is 0, UNLK clears, unless an UNLOCK key is written on that edge.

**Reset events.** Every reset event clears UNLK on the edge of the event. This has priority over an UNLOCK key written on the same edge (the timer is still loaded).

**Protected registers.** CTRL, PRESC, RELOAD, WINDOW, EWARN and RSTSTAT are the protected registers. A write to one of them in a cycle with UNLK = 0 is a *lock violation*: nothing is written, and INTFLAG.LOCKERR sets on the write edge. In strict mode it is also a reset event. A write to one of them in a cycle with UNLK = 1 is handled by that register's own rules. INTFLAG and INTEN are not protected.

## Configuration registers and busy flags

PRESC, RELOAD, WINDOW and EWARN are the *configuration registers*. Each has a busy flag (PBUSY, RBUSY, WBUSY, EBUSY, all reset to 0). What is read at a configuration register's offset is always its *programmed value*: the last value accepted from a write (DIV, RLD, WIN, EWT).

RELOAD, WINDOW and EWARN each also have a *value in effect* (RLDE, WINE, EWTE: 12 bits, reset to 0xFFF, 0xFFF and 0x000, the same as the programmed values). The watchdog logic uses only the values in effect. They cannot be read.

For a write to a configuration register in a cycle with UNLK = 1:

- if its busy flag is 0, the write is *accepted*: on the write edge the programmed value takes the low bits of PWDATA (8 bits for PRESC, 12 bits for the others) and the busy flag sets;
- if its busy flag is 1, the write is *refused*: nothing changes, and INTFLAG.BUSYERR sets on the write edge.

Each configuration register has an *apply event*:

| Register | Apply event | On an edge with the apply event |
|---|---|---|
| PRESC | every tick edge (see "Prescaler and ticks") | PBUSY clears (the tick edge is also where the prescaler takes DIV). |
| RELOAD | every tick edge | RLDE takes RLD; RBUSY clears. |
| WINDOW | every edge on which the counter is loaded (see "Watchdog counter") | WINE takes WIN; WBUSY clears. |
| EWARN | every edge on which the counter is loaded | EWTE takes EWT; EBUSY clears. |

The value in effect takes the programmed value as it was before the edge. If a write to the register is accepted on the same edge as its apply event, the busy flag ends up 1 (the write has priority over the clearing); the value written is applied by the next apply event. Apply events happen whether or not RUN is set and whether or not the busy flag is set.

## Prescaler and ticks

PCNT is an 8-bit prescale counter, reset to 0. It cannot be read. A cycle in which PCNT = 0 and FRZ = 0 is a *tick cycle*, and the edge that ends it is a *tick edge*. On every edge:

- if FRZ = 1, PCNT holds;
- otherwise, if PCNT = 0 (a tick edge), PCNT takes DIV, the programmed value of PRESC;
- otherwise PCNT decrements by 1.

The prescaler runs from reset on, whether or not the watchdog has been started. With DIV = 0 every cycle with FRZ = 0 is a tick cycle; with DIV = 1 every second one is; in general, while DIV is constant and FRZ = 0, tick edges are DIV + 1 cycles apart.

## Debug freeze

`freeze_i` passes through two flip-flops in series, both reset to 0: on every edge the first takes `freeze_i` and the second takes the first, whatever FRZEN is. So the value of `freeze_i` before edge t is the value of the second flip-flop after edge t + 1. FRZ is combinational: FRZ = (second flip-flop) AND CTRL.FRZEN.

While FRZ = 1 there are no tick cycles and PCNT holds. FRZ has no other effect: key writes, register writes, the lock and its timer, the window check, all flags, IRQ and `rst_req_o` follow their rules as usual.

## Watchdog counter

CNT is a 12-bit down-counter, reset to 0xFFF. RUN and PEND reset to 0.

RUN sets on the write edge of a START key written while RUN = 0. Only reset clears it: once started, the watchdog cannot be stopped.

PEND means that a load of the counter has been requested and not yet done. It sets on the write edge of a START key written while RUN = 0, and on the write edge of an accepted refresh request written while PEND = 0 (see "Refresh and the window"). It clears on a tick edge before which it is 1.

CNT changes only on tick edges. On a tick edge, the first case that applies is taken:

1. PEND = 1: **load.** CNT takes RLDE and PEND clears.
2. RUN = 1 and CNT = 0: **timeout.** This is a reset event (cause TOF), and CNT takes RLDE.
3. RUN = 1: **decrement.** CNT takes CNT - 1.
4. Otherwise CNT holds.

Cases 1 and 2 are the edges on which *the counter is loaded*; they are the apply event of WINDOW and EWARN. The counter never wraps: from 0 it is always loaded. RLDE = 0 is allowed and is loaded like any other value.

Example of these conventions: let edge 1 be the first rising edge of PCLK with PRESETn = 1 after a reset, let FRZ stay 0, and let the only write be a START key whose write edge is edge 6. PCNT is 0 before edge 1, so edge 1 is a tick edge and PCNT takes DIV = 3; the tick edges are edges 1, 5, 9, 13 and so on. STATUS reads RUN = 1 and PEND = 1 in the cycle after edge 6. Edge 9 is a load (CNT takes 0xFFF, PEND clears). Edge 13 is the first decrement: COUNT reads 0x00000FFE in the cycle after edge 13.

## Refresh and the window

A REFRESH key written while RUN = 1 is a *refresh request*. Its *check value* is

- CNT, if PEND = 0;
- RLDE, if PEND = 1 (while a load is pending the counter is judged as if it had already been loaded).

On the write edge:

- if the check value is greater than WINE, the request is an **early refresh**: a reset event (cause WINF). It has no other effect: it neither sets nor clears PEND and does not change CNT;
- otherwise the request is *accepted*. If PEND = 0, PEND sets. If PEND = 1, the request has no effect at all.

STATUS.WOPEN is combinational: WOPEN = RUN AND (check value <= WINE), with the check value as defined above.

## Early warning

On a tick edge on which the counter decrements (case 3), if the new counter value CNT - 1 equals EWTE, INTFLAG.EWF sets on that edge. A load never sets EWF, whatever value is loaded.

## Reset events, RSTSTAT and rst_req_o

There are four kinds of reset event:

| Cause flag | Event | Edge of the event |
|---|---|---|
| TOF | timeout (case 2 of "Watchdog counter") | the tick edge |
| WINF | early refresh | the write edge of the REFRESH key |
| KEYF | invalid key in strict mode | the write edge of the key |
| ACCF | lock violation in strict mode | the write edge of the violating write |

Events of different kinds can fall on the same edge; each then acts. On the edge of a reset event:

- its cause flag sets;
- INTFLAG.EVT sets;
- UNLK clears;
- if the event *raises the request* (below), REQ sets and the hold counter is loaded;
- if TOF, WINF, KEYF and ACCF are all 0 before the edge, FCNT takes CNT (the value before the edge). FCNT resets to 0x000 and changes at no other time.

A reset event does not stop the watchdog: RUN, PEND and CNT follow their own rules.

**Raising the request.** A reset event raises the request if, before the edge of the event, RSTEN = 1 and either TWOSTG = 0 or INTFLAG.EVT = 1. Everything else in the list above happens for every reset event, whether or not it raises the request.

**Hold counter.** A 3-bit counter, reset to 0, guarantees a minimum length of the reset request. On the edge of a reset event that raises the request it is loaded with 4, whether or not REQ is already set. Otherwise, on a tick edge before which it is not 0, it decrements by 1. RSTSTAT.HOLD is combinational: HOLD = (hold counter != 0).

**Writing RSTSTAT.** A write to RSTSTAT in a cycle with UNLK = 1 acts on the write edge:

- each of TOF, WINF, KEYF, ACCF whose PWDATA bit (0, 1, 2, 3) is 1 clears;
- REQ clears if PWDATA[4] = 1 and HOLD = 0;
- nothing else changes (HOLD and FCNT cannot be written).

A reset event on the same edge has priority: a cause flag that the event sets, and REQ if the event raises the request, end up 1.

REQ resets to 0 and is cleared only by such a write or by reset. `rst_req_o` equals REQ in every cycle.

## Strict mode

Strict mode is *active* on an edge when STRICT = 1 and RUN = 1 before that edge. While it is active:

- an invalid key is a reset event with cause KEYF, in addition to its normal effects;
- a lock violation is a reset event with cause ACCF, in addition to its normal effect.

## Interrupts

| INTFLAG bit | Name | Sets on |
|---|---|---|
| 0 | EWF | the early-warning edge (see "Early warning") |
| 1 | KEYERR | the write edge of an invalid key, in every mode |
| 2 | LOCKERR | the write edge of a lock violation, in every mode |
| 3 | BUSYERR | the write edge of a refused write to a configuration register |
| 4 | EVT | the edge of every reset event, whether or not it raises the request |

A write to INTFLAG clears, on the write edge, every flag whose PWDATA bit is 1. If the flag's set condition falls on the same edge, the flag ends up 1 (setting has priority). A write to INTEN stores PWDATA[4:0]. Neither register needs the lock to be open.

IRQ is a register, reset to 0. On every edge it takes the OR of (INTFLAG AND INTEN) over the five bits, using the values before the edge.

## Reset

While PRESETn = 0 every register holds its reset value: the registers of the map hold the reset values listed there (so RUN = 0, UNLK = 0, PEND = 0, CNT = 0xFFF, all busy flags 0, all flags 0), RLDE = 0xFFF, WINE = 0xFFF, EWTE = 0x000, PCNT = 0, the unlock timer and the hold counter are 0, both freeze flip-flops are 0, IRQ = 0 and `rst_req_o` = 0. PREADY is 1, and PRDATA shows the reset value of the register selected by PADDR[11:2]. A write whose write edge falls while PRESETn = 0 is lost. The first rising edge of PCLK with PRESETn = 1 follows the normal rules, starting from the reset values.
