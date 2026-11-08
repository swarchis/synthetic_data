# apb_intc: APB interrupt controller

Collects up to `NUM_SRC` interrupt requests, picks the most urgent one, and signals a processor through `irq` /
`irq_id`. Software configures it and handles interrupts over an APB3 slave port, using a claim/complete handshake:
reading CLAIM takes ownership of the interrupt that `irq` reports; writing its ID back to CLAIM releases it.

The design is original, written in-house. Tests use only the top-level ports.

## Parameters

| Name      | Default | Meaning |
|-----------|---------|---------|
| NUM_SRC   | 8       | Number of interrupt sources, 2 to 32. Sources are numbered 0 to NUM_SRC-1; source i has ID i + 1. |
| PRIO_BITS | 3       | Width of each source's priority, 1 to 4. |

`IDW = clog2(NUM_SRC + 1)` is the width of an interrupt ID.

## Ports

| Port    | Dir | Width   | Meaning |
|---------|-----|---------|---------|
| PCLK    | in  | 1       | Clock. All state changes on the rising edge. |
| PRESETn | in  | 1       | Synchronous reset, active low (see "Reset"). |
| PSEL    | in  | 1       | APB select. |
| PENABLE | in  | 1       | APB enable. |
| PWRITE  | in  | 1       | 1 = write, 0 = read. |
| PADDR   | in  | 8       | Byte address. |
| PWDATA  | in  | 32      | Write data. |
| PRDATA  | out | 32      | Read data. |
| PREADY  | out | 1       | Always 1. |
| PSLVERR | out | 1       | Error response. |
| irq_src | in  | NUM_SRC | Interrupt request lines; bit i is the line of source i. |
| irq     | out | 1       | Interrupt request to the processor. |
| irq_id  | out | IDW     | ID of the interrupt that `irq` reports. |

Every rule below about a rising edge uses the values in the cycle that the edge ends (the values before the edge),
even when the same edge also updates them.

## Reset

Reset is synchronous. On every rising edge with PRESETn = 0, every stored value of the design (GEN, ENABLE,
TRIGGER, THRESHOLD, the priorities, the pending flags, the in-service flags and the three request registers of each
source) becomes 0, and no other rule applies on that edge. Every other rule about rising edges describes edges with
PRESETn = 1. In the first cycle of a reset, every stored value still holds its value from before the reset.
PRESETn does not act on PRDATA, PSLVERR, `irq` or `irq_id` directly: their definitions apply in every cycle. At
power-up, every stored value is undefined.

## APB transfers

A transfer is a setup cycle (PSEL = 1, PENABLE = 0) followed by an access cycle (PSEL = 1, PENABLE = 1). A cycle is
an access cycle exactly when PSEL = 1 and PENABLE = 1. PADDR, PWRITE and PWDATA below mean their values in the
access cycle.

An access cycle has an error exactly when at least one of these holds:
- PADDR is not a multiple of 4;
- PADDR is not the offset of a register in the register map;
- PWRITE = 1 and PADDR is the offset of a read-only register (INSERVICE, STATUS, ID).

An access cycle without an error is a read of the register at PADDR if PWRITE = 0, and a write of it if PWRITE = 1.
An access cycle with an error is neither a read nor a write. A write, and any side effect of a read, takes effect on
the rising edge that ends the access cycle.

In a read, PRDATA is the register's read value (see the register map), formed from the values of that cycle; in
every other cycle PRDATA is 0. PSLVERR is 1 in an access cycle with an error and 0 in every other cycle.

## Register map

All registers are 32 bits. Bits not listed read as 0 and ignore writes. "Bit i" refers to source i.

| Offset    | Name      | Access | Contents |
|-----------|-----------|--------|----------|
| 0x00      | CTRL      | RW     | Bit 0: GEN, global enable. |
| 0x04      | ENABLE    | RW     | Bits [NUM_SRC-1:0]: per-source enable. |
| 0x08      | TRIGGER   | RW     | Bits [NUM_SRC-1:0]: 1 = rising-edge triggered, 0 = level triggered. |
| 0x0C      | PENDING   | R / W1C | Bits [NUM_SRC-1:0]: pending flags. |
| 0x10      | FORCE     | W      | Bits [NUM_SRC-1:0]: software set of pending flags. Reads return 0. |
| 0x14      | THRESHOLD | RW     | Bits [PRIO_BITS-1:0]: priority threshold. |
| 0x18      | CLAIM     | R: claim / W: complete | Read: bits [IDW-1:0]: `irq_id`. Write: bits [31:0]: ID to complete. See "Claim and complete". |
| 0x1C      | INSERVICE | RO     | Bits [NUM_SRC-1:0]: in-service flags. |
| 0x20      | STATUS    | RO     | Bit 0: `irq`. Bits [15:8]: `irq_id`. |
| 0x24      | ID        | RO     | Constant 0x1C0D0000 + (PRIO_BITS << 8) + NUM_SRC. |
| 0x40 + 4k | PRIO_k    | RW     | For each j from 0 to 7 with 8k + j < NUM_SRC: bits [4j+PRIO_BITS-1 : 4j] are the priority of source 8k+j. Words exist for k = 0 to ceil(NUM_SRC/8) - 1. |

GEN, the ENABLE bits, the TRIGGER bits, THRESHOLD and the priorities are stored values. A write of CTRL, ENABLE,
TRIGGER, THRESHOLD or a PRIO word sets the fields of that register to the corresponding bits of PWDATA; otherwise
they keep their values.

## Request lines

Each source has three request registers. On every rising edge, the first takes the source's `irq_src` bit, the
second takes the first, and the third takes the second. Below, the source's request is the value of its second
register, and its previous request is the value of its third register.

## Pending flags

On every rising edge, a source's pending flag becomes 1 if the source's set condition holds; otherwise it becomes 0
if its clear condition holds; otherwise it keeps its value.

The set condition of source i holds when at least one of these is true:
- its TRIGGER bit is 0 and its request is 1;
- its TRIGGER bit is 1, its request is 1 and its previous request is 0;
- the cycle is a write of FORCE and bit i of PWDATA is 1.

The clear condition of source i holds when at least one of these is true:
- the cycle is a write of PENDING and bit i of PWDATA is 1;
- the cycle is a claim of source i.

Pending flags are set regardless of ENABLE, priority, GEN, or in-service state.

## Selecting the interrupt

A source is eligible when its pending flag is 1, its ENABLE bit is 1 and its in-service flag is 0. Priorities and
THRESHOLD are unsigned. The best source is the eligible source with the highest priority; when several eligible
sources share the highest priority, it is the lowest-numbered of them.

In every cycle, `irq` is 1 when GEN is 1, at least one source is eligible and the best source's priority is greater
than THRESHOLD; otherwise `irq` is 0. `irq_id` is the best source's ID when `irq` is 1, and 0 otherwise.

## Claim and complete

A read of CLAIM in a cycle in which `irq` is 1 is a claim of the source whose ID is `irq_id`.

On every rising edge, a source's in-service flag becomes 1 if the cycle is a claim of that source, and becomes 0 if
the cycle is a write of CLAIM whose PWDATA, taken as a 32-bit unsigned number, equals the source's ID; otherwise it
keeps its value.
