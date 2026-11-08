# EF_PSRAM_CTRL_AHBL: serial PSRAM / SRAM controller with AHB-Lite interface

A memory controller that maps a serial pseudo-static RAM (PSRAM) or serial SRAM into an AHB-Lite address space.
Each AHB data access becomes one serial transaction on the memory pins: a command byte, a 24-bit address,
optional wait (dummy) steps for reads, and 1, 2 or 4 data bytes. The serial link runs in SPI mode (one data line
in each direction), QSPI mode (command on 1 line, address and data on 4 lines) or QPI mode (everything on 4
lines). Read/write command codes, wait steps, mode and two special commands are programmable through a
configuration address range.

The design is Efabless's open-source EF_PSRAM_CTRL IP (Apache-2.0). Tests use only the top-level ports.

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| HCLK | in | 1 | Clock. Everything except reset happens on its rising edge. |
| HRESETn | in | 1 | Reset, active low, asynchronous (see "Reset"). |
| HSEL, HADDR, HTRANS, HWRITE, HSIZE | in | 1, 32, 2, 1, 3 | AHB-Lite address-phase signals. |
| HWDATA | in | 32 | AHB-Lite write data (data phase). |
| HREADY | in | 1 | AHB-Lite ready (in a one-slave system, this slave's HREADYOUT). |
| HREADYOUT | out | 1 | This slave's ready. |
| HRDATA | out | 32 | Read data. |
| sck | out | 1 | Memory serial clock. |
| ce_n | out | 1 | Memory chip enable, active low. |
| dout | out | 4 | Data to the memory. |
| douten | out | 4 | Output enables for the four data lines (1 = drive). |
| din | in | 4 | Data from the memory. |

## Conventions

Every rule below about a clock edge uses the values in the cycle that the edge ends (the values before the
edge), even when the same edge also updates them. HREADYOUT, sck and ce_n are registers. HRDATA, dout, douten
and every value this document calls combinational are functions of the values in the current cycle.

## Reset

HRESETn = 0 is reset, and it is asynchronous: every register that has a reset value takes it as soon as
HRESETn falls, without waiting for a clock edge, and keeps it while HRESETn is 0. The write data register and
the four capture bytes have no reset; their power-up values are undefined.

## AHB-Lite slave

An address phase is *accepted* in a cycle in which HTRANS[1] = 1 (NONSEQ or SEQ), HSEL = 1 and HREADY = 1.

The captured HSEL (1 bit), the captured address (32 bits), the captured HWRITE (1 bit) and the captured HTRANS
(2 bits) are cleared by reset. On every edge where HREADY = 1 they load HSEL, HADDR, HWRITE and HTRANS, whatever
HSEL and HTRANS are; on other edges they hold.

The captured size (3 bits) is cleared by reset. On every edge where HTRANS[1] = 1 and HREADYOUT = 1 it loads
HSIZE; on other edges it holds. This condition uses the slave's own output HREADYOUT, not the HREADY input, and
does not look at HSEL.

The acceptance flag is cleared by reset. On every edge it becomes 1 if an address phase is accepted, and 0
otherwise.

The data-access flag is cleared by reset. On every edge where an address phase is accepted it becomes 1 if
HADDR[23] = 0 and 0 if HADDR[23] = 1; on other edges it holds.

The write data register (32 bits) has no reset. On every edge where the acceptance flag is 1 it loads HWDATA; on
other edges it holds.

The read flag (1 = read, 0 = write) is cleared by reset. On every edge where bit 1 of the captured HTRANS is 1 it
becomes 1 if the captured HWRITE is 0 and 0 if the captured HWRITE is 1; on other edges it holds.

The *launch condition* holds in a cycle in which the acceptance flag is 1, the slave state is idle and the
data-access flag is 1 (combinational).

The slave state is idle or waiting; reset sets it to idle. On every edge, an idle slave state becomes waiting if
the launch condition holds, and a waiting slave state becomes idle if the end condition (see "Serial engine")
holds and bit 23 of the captured address is 0; otherwise the slave state keeps its value.

HREADYOUT is set to 1 by reset. On every edge where the slave state is idle, HREADYOUT becomes 0 if the
acceptance flag is 1 or an address phase is accepted, and 1 otherwise. On every edge where the slave state is
waiting, HREADYOUT becomes 1 if the end condition holds and bit 23 of the captured address is 0, and 0 otherwise.

## Configuration registers

| Register | Select bit of the captured address | Width | Reset | Function |
|---|---|---|---|---|
| RD_CMD | 8 | 8 | 0x03 | Command byte for reads |
| WR_CMD | 9 | 8 | 0x02 | Command byte for writes |
| EQPI_CMD | 10 | 8 | 0x35 | "Enter QPI" command byte |
| XQPI_CMD | 11 | 8 | 0xF5 | "Exit QPI" command byte |
| WAIT_STATES | 12 | 4 | 0 | Wait (dummy) steps for reads |
| MODE | 13 | 2 | 0 | Bit 0: QSPI; bit 1: QPI |
| ENTER_QPI | 14 | 1 | 0 | Enter-QPI flag |
| EXIT_QPI | 15 | 1 | 0 | Exit-QPI flag |

Reset sets each register to the value in the Reset column. On every edge where bit 23 of the captured address
is 1, the captured HWRITE is 1, the captured HSEL is 1 and bit 1 of the captured HTRANS is 1, each register
whose select bit is 1 in the captured address loads the low bits of HWDATA (as many bits as the register is
wide), and each register whose select bit is 0 holds. On all other edges every register holds. The configuration
registers cannot be read back.

## Serial engine

Combinational values derived from the slave:

- The memory address (24 bits) is {0, bits 22 to 0 of the captured address}.
- The transfer length in bytes follows the captured size: 0 gives 1, 1 gives 2, 2 gives 4, and 3 to 7 give 4.
- QSPI is MODE bit 0 and QPI is MODE bit 1; quad means that QSPI or QPI is 1.
- The command is short when ENTER_QPI or EXIT_QPI is 1.
- The command byte is EQPI_CMD if ENTER_QPI is 1; otherwise XQPI_CMD if EXIT_QPI is 1; otherwise RD_CMD if the
  read flag is 1; otherwise WR_CMD.
- The outgoing data (32 bits) is given in "Byte lanes".

Combinational counts (8-bit values):

- the wait start count = (2 if QPI, else 8) + (6 if quad, else 24);
- the data start count = the wait start count + (WAIT_STATES if the read flag is 1, else 0);
- the end count = 8 if the command is short, else the data start count + (2 if quad, else 8) × the transfer
  length.

The *end condition* holds in a cycle in which the step counter equals the end count (combinational).

The engine state is idle or busy; reset sets it to idle. On every edge, an idle engine state becomes busy if the
launch condition holds, and a busy engine state becomes idle if the end condition holds; otherwise the engine
state keeps its value.

sck is set to 0 by reset. On every edge it becomes 0 if the end condition holds; otherwise it inverts if ce_n
is 0; otherwise it holds.

ce_n is set to 1 by reset. On every edge it becomes 1 if the end condition holds; otherwise it becomes 0 if the
engine state is busy, and 1 if the engine state is idle.

The step counter (8 bits, wrapping from 255 to 0) is cleared by reset. On every edge it increases by 1 if sck is
1 and the end condition does not hold; otherwise it becomes 0 if the engine state is idle; otherwise it holds.

## Pin values

In this section c is the value of the step counter. The QPI rules apply when MODE bit 1 is 1 (whatever bit 0
is), the QSPI rules when MODE = 1, and the SPI rules when MODE = 0. Counts that are not listed give dout = 0.

dout:

- SPI: dout[3:1] = 0. dout[0] is bit 7 - c of the command byte for c = 0 to 7; bit 31 - c of the memory address
  for c = 8 to 31; and a bit k of the outgoing data for c = 32 and up, with k = 39 - c for c = 32 to 39, 55 - c
  for c = 40 to 47, 71 - c for c = 48 to 55, 87 - c for c = 56 to 63, and k = 0 for c = 64 and up.
- QSPI: c = 0 to 7: dout[0] = bit 7 - c of the command byte, dout[3:1] = 0. c = 8 to 13: dout = the memory
  address nibbles [23:20], [19:16], [15:12], [11:8], [7:4], [3:0], in this order. c = 14 to 21: dout = the
  outgoing data nibbles [7:4], [3:0], [15:12], [11:8], [23:20], [19:16], [31:28], [27:24], in this order.
- QPI: c = 0 and 1: dout = command byte bits [7:4] and [3:0], in this order. c = 2 to 7: dout = the six memory
  address nibbles in the QSPI order. c = 8 to 15: dout = the eight outgoing data nibbles in the QSPI order.

douten (written as bits 3 to 0). Wait steps apply when WAIT_STATES ≠ 0 and the read flag is 1.

- SPI: 0001.
- QSPI: c < 8: 0001; else c < 14: 1111; else if c < the data start count and wait steps apply: 0000; else if
  the read flag is 1: 0000; else 1111.
- QPI: c < 8: 1111; else if c < the data start count and wait steps apply: 0000; else if the read flag is 1:
  0000; else 1111.

## Capture bytes

Four capture bytes, numbered 0 to 3, 8 bits each, have no reset. On every edge where sck is 1 and the data start
count ≤ the step counter ≤ the end count, capture byte i shifts in data from din, with i = (the step counter -
the data start count) shifted right by 1 bit when quad is 1 and by 3 bits when quad is 0: when quad is 1 the byte
becomes {its bits [3:0], din[3:0]}; when quad is 0 it becomes {its bits [6:0], din[1]}. An index i above 3
changes no byte. The other capture bytes hold on that edge, and all four hold on every other edge. The capture
word is {byte 3, byte 2, byte 1, byte 0}.

## Byte lanes

The outgoing data and HRDATA follow the captured size and bits [1:0] of the captured address. W is the write
data register and C is the capture word.

| Captured size | Captured address [1:0] | Outgoing data | HRDATA |
|---|---|---|---|
| 2 (word) | any | W | C |
| 1 (half) | bit 1 = 0 | {16'b0, W[15:0]} | {16'b0, C[15:0]} |
| 1 (half) | bit 1 = 1 | {16'b0, W[31:16]} | {C[15:0], 16'b0} |
| 0 (byte) | 00 | {24'b0, W[7:0]} | {24'b0, C[7:0]} |
| 0 (byte) | 01 | {24'b0, W[15:8]} | {16'b0, C[7:0], 8'b0} |
| 0 (byte) | 10 | {24'b0, W[23:16]} | {8'b0, C[7:0], 16'b0} |
| 0 (byte) | 11 | {24'b0, W[31:24]} | {C[7:0], 24'b0} |
| 3 to 7 | any | {24'b0, W[31:24]} | {C[7:0], 24'b0} |

HRDATA is this combinational value in every cycle, whatever the access is.
