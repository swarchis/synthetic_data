# ef_psram: rules-only spec, draft log

- New spec: `designs/ef_psram/spec_rules.md`
- Source spec (unchanged): `designs/ef_psram/spec.md`
- Golden RTL (line numbers below): `designs/ef_psram/EF_PSRAM_CTRL_AHBL.v`
- Hidden stimulus: `designs/ef_psram/diff.json`, driven by `scripts/drivers.py` (AhbLiteDriver) and `scripts/diff_test.py`
- Style: `experiments/spec_style/RULES_STYLE.md`

What the hidden checker drives, and therefore what the spec must determine: HTRANS is IDLE (0) or NONSEQ (2) only.
Idle cycles carry a random 24-bit HADDR, random HSEL and HWRITE, and HSIZE 2, so the captured address (and with it the
HRDATA lanes) changes while nothing is accepted. 4% of transfers are NONSEQ with HSEL = 0, which still load the
captured size and update the read flag. Data accesses use HSIZE 0, 1 and 2, plus the illegal values 3, 4 and 7.
Configuration addresses select one register, two (0x800300, 0x803000, 0x80C000) or none (0xC00000). HWDATA is held
through a stalled data phase. HREADY equals the golden HREADYOUT in every cycle except the first cycle of a reset,
where it is the HREADYOUT from before the reset. din is random. Resets last 1 or 2 cycles, outputs are compared
during reset, and an output with any X bit is skipped.

Names used in spec_rules.md for RTL signals (the spec itself uses only the descriptive names):

| RTL | spec_rules.md |
|---|---|
| ahb_addr_phase | "an address phase is accepted" |
| last_HSEL, last_HADDR, last_HWRITE, last_HTRANS | the captured HSEL, captured address, captured HWRITE, captured HTRANS |
| last_HSIZE | the captured size |
| last_ahb_addr_phase | the acceptance flag |
| data_cfg | the data-access flag |
| data_i | the write data register (W) |
| rd_wr_reg (engine port rd_wr) | the read flag |
| start | the launch condition |
| state (ST_IDLE / ST_WAIT) | the slave state (idle / waiting) |
| MCTRL.state (IDLE / BUSY) | the engine state (idle / busy) |
| counter | the step counter (c in "Pin values") |
| done | the end condition |
| wait_start, data_start, final_count | the wait start count, the data start count, the end count |
| size | the transfer length |
| mctrl_addr (engine port addr) | the memory address |
| cmd, short_cmd | the command byte, "the command is short" |
| qpi or qspi | quad |
| has_wait_states | "wait steps apply" |
| data[0..3], data_o | capture bytes 0 to 3, the capture word (C) |
| data_i_sized | the outgoing data |
| byte_index | the index i |

## 1. Statements of spec.md removed

| # | spec.md statement | Why it goes | Follows from (spec_rules.md) |
|---|---|---|---|
| 1 | "The file contains: `EF_PSRAM_CTRL_AHBL` (top: AHB-Lite slave, configuration registers) and `EF_PSRAM_CTRL` (the serial engine)." | Module list (RULES_STYLE: not needed). | Not a behavior statement. |
| 2 | Overview: SPI mode "(1 bit per clock)" | Rate claim. Replaced by "(one data line in each direction)", a functional description (see 2.1). | sck rule (inverts on every edge while ce_n = 0), step counter rule (counts only on edges where sck = 1), SPI dout list (one bit per count). |
| 3 | Ports, dout: "one value per serial step" | Timing claim. | The dout lists are functions of the step counter. |
| 4 | Ports, din: "In SPI mode only din[1] is used." | Repeats a rule. | Capture rule: with quad = 0 a capture byte shifts in din[1]; din appears in no other rule. |
| 5 | "The address space is split by HADDR[23]: data accesses have HADDR[23] = 0 and go to the memory; configuration accesses have HADDR[23] = 1 and reach the registers below." | Summary. The function stays in the overview ("configuration address range"). | Data-access flag (1 when HADDR[23] = 0 at an accepted phase); launch condition (needs the data-access flag); configuration write rule (needs bit 23 of the captured address = 1). |
| 6 | "HADDR[31:24] are ignored." | Consequence. | No rule uses bits 31 to 24 of the captured address: bit 23 is used by the data-access flag, slave state, HREADYOUT and config writes; bits 22 to 0 by the memory address; bits 15 to 8 by the select bits; bits 1 and 0 by the byte lanes. |
| 7 | "So a data access holds HREADYOUT low from the edge after its address phase until its serial transaction completes, and a configuration access holds it low for two cycles." | Consequence. | HREADYOUT rule, acceptance flag, data-access flag, launch condition, slave state, engine state, step counter, end condition. |
| 8 | "(several registers can be written at once)" | Consequence. | Configuration write rule: "each register whose select bit is 1 ... loads". |
| 9 | "Because the `last_*` registers hold while HREADY = 0, this repeats on every edge of a stalled data phase (with a well-behaved master HWDATA is stable, so the result is the same)." | Consequence and hint. | Captured registers hold on edges where HREADY = 0; the configuration write rule applies on every edge where the captured values qualify, with the HWDATA of that cycle. |
| 10 | "Configuration reads change nothing." | Consequence. | Configuration write rule requires the captured HWRITE = 1; "On all other edges every register holds." |
| 11 | "So after `start`, `ce_n` falls one edge after the engine enters BUSY, `sck` then toggles every clock (one serial step = one `sck` period of 2 clocks, counted on the falling edge of `sck`), and when `counter` reaches `final_count` the transaction ends." | Latency and period walk-through. | Engine state, ce_n, sck and step counter rules; end condition. |
| 12 | SPI list: "(address bits 23 down to 0)" | Consequence. | "bit 31 - c of the memory address for c = 8 to 31". |
| 13 | SPI list: "(So the data goes out byte 0 first, each byte MSB first.)" | Consequence. | k = 39 - c for c = 32 to 39, 55 - c for c = 40 to 47, and so on. |
| 14 | Register table, ENTER_QPI use: "Send EQPI_CMD instead of the next accesses' commands" | Behavior summary in the function column. Replaced by "Enter-QPI flag". | Command byte rule (EQPI_CMD when ENTER_QPI = 1); short command (end count 8). |
| 15 | Register table, EXIT_QPI use: "Send XQPI_CMD instead of the next accesses' commands" | Same. Replaced by "Exit-QPI flag". | Command byte rule (XQPI_CMD when EXIT_QPI = 1 and ENTER_QPI = 0); short command. |

Also dropped, not counted above because they are not behavior statements: the two cross-references "(see "Read data")"
(ports table, HRDATA row, and "The registers cannot be read back (see "Read data")"); spec.md has no section of that
name, and the content is in "Byte lanes". Also dropped: "(call this `addr_phase`)" (an RTL identifier) and the bold
emphasis on "asynchronous", "accepted" and "HREADYOUT".

Kept although the deletion test alone would allow deleting them, because each rules out a natural default
assumption (RULES_STYLE, Keep, last item): "whatever HSEL and HTRANS are" (address-phase capture), "This condition
uses the slave's own output HREADYOUT, not the HREADY input, and does not look at HSEL" (captured size), "The
configuration registers cannot be read back", "An index i above 3 changes no byte", and "HRDATA is this combinational
value in every cycle, whatever the access is".

## 2. Rules rephrased or restructured

| # | spec.md | spec_rules.md | Note |
|---|---|---|---|
| 2.1 | Overview "SPI mode (1 bit per clock)", "optional wait (dummy) cycles" | "SPI mode (one data line in each direction)", "optional wait (dummy) steps", "wait steps" | Rate claim removed (item 2 of section 1). "Cycles" could be read as HCLK cycles, so it is now "steps". |
| 2.2 | HCLK: "Everything happens on its rising edge." | "Everything except reset happens on its rising edge." | Reset is asynchronous; the old wording contradicted that. |
| 2.3 | HRESETn row: "Reset, active low, **asynchronous**: registers with a reset value clear immediately when HRESETn falls." | Row: "Reset, active low, asynchronous (see "Reset")". Section "Reset": every register that has a reset value takes it as soon as HRESETn falls and keeps it while HRESETn is 0. | Moved out of the ports table. "Keeps it while HRESETn is 0" is now explicit (RTL: every register with a reset value is in an `always @(posedge ... or negedge ...)` block whose first branch is the reset). |
| 2.4 | "(a register)" on HREADYOUT, sck, ce_n; "(combinational ...)" on HRDATA, dout, douten | Section "Conventions": HREADYOUT, sck and ce_n are registers; HRDATA, dout, douten and all values called combinational are functions of the current cycle. | Moved from the ports table into one rule. |
| 2.5 | "All conditions use values before the edge." (end of the AHB section) | "Conventions": every rule about a clock edge uses the values in the cycle that the edge ends (the values before the edge), even when the same edge also updates them. | Moved to the top and made general; wording as in oc_sasc_prose.md. |
| 2.6 | `data_i (no reset)`, `data[0..3] (no reset)` | "have no reset; their power-up values are undefined" | Made explicit (RULES_STYLE: values that are undefined). The RTL has no reset branch for them (lines 500 to 502, 178 to 184), so they are X at power-up. |
| 2.7 | addr_phase definition | "An address phase is *accepted* in a cycle in which HTRANS[1] = 1 (NONSEQ or SEQ), HSEL = 1 and HREADY = 1." | Identifier dropped, bold dropped. |
| 2.8 | last_HSEL, last_HADDR, last_HWRITE, last_HTRANS: "all reset to 0 and loaded on every edge where HREADY = 1, whether or not anything is selected" | captured HSEL (1 bit), captured address (32 bits), captured HWRITE (1 bit), captured HTRANS (2 bits), cleared by reset; load on every edge where HREADY = 1, "whatever HSEL and HTRANS are"; otherwise hold | Widths added (RTL lines 273 to 276). |
| 2.9 | last_HSIZE rule with "(the slave's own ready, not HREADY, and without checking HSEL)" | captured size (3 bits) rule plus a plain sentence saying the same | Width added (line 277); emphasis dropped. |
| 2.10 | last_addr_phase, data_cfg, data_i, rd_wr as a bulleted register list with bracketed reset values | One prose paragraph each: the acceptance flag, the data-access flag, the write data register, the read flag | "becomes NOT last_HWRITE (1 = read)" is now "becomes 1 if the captured HWRITE is 0 and 0 if it is 1". |
| 2.11 | `state` with "Here start = ... and done comes from the serial engine (below)" | The launch condition is defined on its own; the slave state refers to "the end condition (see "Serial engine")" | Restructured, same rule. |
| 2.12 | Register table column "Selected by `last_HADDR` bit", column "Use" | "Select bit of the captured address", "Function" (a few words) | WAIT_STATES: "Wait (dummy) serial steps for reads" is now "Wait (dummy) steps for reads"; MODE layout kept; ENTER/EXIT see section 1, items 14 and 15. |
| 2.13 | Write rule "each register whose selecting bit of `last_HADDR` is 1 takes the low bits of the current HWDATA" | "... loads the low bits of HWDATA (as many bits as the register is wide), and each register whose select bit is 0 holds. On all other edges every register holds." | "Current" is covered by the convention; the hold cases are now stated. |
| 2.14 | "Inputs from the wrapper: the transaction address {0, last_HADDR[22:0]} (24 bits); ... `size` = 1, 2, 4, 4 bytes for `last_HSIZE` = 0, 1, 2, and anything else; ..." | "Combinational values derived from the slave" list: memory address, transfer length (0 gives 1, 1 gives 2, 2 gives 4, 3 to 7 give 4), QSPI/QPI/quad, short command, command byte, outgoing data | Same rules, descriptive names. |
| 2.15 | "Derived counts (8-bit values)" with wait_start, data_start, final_count, done | "Combinational counts (8-bit values)": wait start count, data start count, end count; the end condition | Same formulas. |
| 2.16 | `counter` [0]: "increments if `sck` = 1 and NOT `done`; else becomes 0 if `estate` = IDLE; else holds." | "The step counter (8 bits, wrapping from 255 to 0) is cleared by reset ..." | Width and wrap added (RULES_STYLE: widths and wrap-around). spec.md gave the width only for the derived counts. The RTL counter is `reg [7:0]` (line 67) incremented by `counter + 1'b1` (line 117). Never reached under the stimulus (maximum count 79, see section 6). |
| 2.17 | `estate`, `sck`, `ce_n` bracketed lists | Prose, one paragraph each, same priority order | `ce_n`: "else 0 if `estate` = BUSY; else 1" is now "0 if the engine state is busy, and 1 if the engine state is idle". |
| 2.18 | "`dout` depends on the mode and the current `counter` value. Unlisted counts give 0." | "In this section c is the value of the step counter. The QPI rules apply when MODE bit 1 is 1 (whatever bit 0 is), the QSPI rules when MODE = 1, and the SPI rules when MODE = 0. Counts that are not listed give dout = 0." | The mode headings "SPI (QPI = 0, QSPI = 0)", "QSPI (QPI = 0, QSPI = 1)", "QPI (QPI = 1, either QSPI)" are now this one sentence. |
| 2.19 | SPI: "`dout[0]` carries one bit per count and `dout[3:1]` are 0" | "dout[3:1] = 0. dout[0] is ..." | Summary phrase replaced by the rule itself. |
| 2.20 | QSPI/QPI nibble lists | Same lists, with "dout =" written out | Unchanged content. |
| 2.21 | douten with `has_wait` | "Wait steps apply when WAIT_STATES ≠ 0 and the read flag is 1"; the three lists unchanged | The has_wait clause is redundant (whenever it holds, the read flag is 1 and the next clause also gives 0000). It is kept as the RTL states it; see open question 5. |
| 2.22 | "Read capture" section | "Capture bytes" section | Title changed because the capture happens for writes too (the rule has no read condition); no statement added about that. "quad modes" / "SPI" are now "when quad is 1" / "when quad is 0". The hold cases are stated. |
| 2.23 | Byte-lane table with `data_i_sized`, `data_i`, `data_o` | Same table with "Outgoing data", W (write data register) and C (capture word) | Rows unchanged. |
| 2.24 | "HRDATA is combinational and is shown in every cycle, whatever the access is." | "HRDATA is this combinational value in every cycle, whatever the access is." | Same rule. |

## 3. Rules checked against the RTL

Every rule of spec_rules.md, read against `designs/ef_psram/EF_PSRAM_CTRL_AHBL.v` line by line:

| Rule (spec_rules.md) | RTL lines | Result |
|---|---|---|
| Clock: everything except reset on the rising edge | 79, 84, 94, 113, 178, 371, 388, 405, 434, 458, 477, 493, 500, 506 (every sequential block is `posedge HCLK`, with `negedge HRESETn` where it has a reset) | matches |
| Pre-edge values | all sequential assignments are nonblocking (`<=`): 81, 86 to 90, 96 to 102, 115 to 119, 182, 184, 373 to 383, 390 to 392, 407 to 424, 436 to 438, 460 to 473, 479 to 481, 495 to 497, 502, 508 to 510 | matches |
| Registers: HREADYOUT, sck, ce_n; combinational: HRDATA, dout, douten | 256 and 458 to 474; 57 to 58, 84 to 102; HRDATA is `output reg` (257) but is assigned only in `always @(*)` (344 to 369), so it is combinational; dout 172 to 174; douten 204 to 206 | matches |
| Reset asynchronous, held while HRESETn = 0 | reset branches (`!HRESETn`, `HRESETn == 0`, or `!rst_n` in the engine, whose rst_n is HRESETn, line 523): 80, 85, 95, 114, 372, 389, 406, 435, 459, 478, 494, 507 | matches |
| Write data register and capture bytes have no reset, undefined at power-up | 500 to 502 (`always @(posedge HCLK)`, no reset), 178 to 184 | matches |
| Accepted address phase: HTRANS[1], HSEL, HREADY | 287 | matches |
| Captured HSEL / address / HWRITE / HTRANS: widths, reset 0, load when HREADY = 1, else hold | 273 to 276, 371 to 386 | matches |
| Captured size: 3 bits, reset 0, loads HSIZE when HTRANS[1] and HREADYOUT (the register), no HSEL | 277, 388 to 393 | matches |
| Acceptance flag: reset 0, copies "accepted" every edge | 455, 493 to 498 | matches |
| Data-access flag: reset 0, on accepted phase becomes NOT HADDR[23], else holds | 284, 506 to 510 | matches |
| Write data register: loads HWDATA when the acceptance flag is 1 | 299, 500 to 502 | matches |
| Read flag: reset 0, when captured HTRANS[1] = 1 becomes NOT captured HWRITE, else holds | 290, 476 to 481 | matches |
| Launch condition: acceptance flag, slave state idle, data-access flag | 504 | matches |
| Slave state: idle to waiting on launch; waiting to idle on end condition and captured address bit 23 = 0 | 267 to 270, 285 (`last_data_cfg = ~last_HADDR[23]`), 434 to 454 | matches |
| HREADYOUT: reset 1; idle: 0 if acceptance flag or accepted, else 1; waiting: 1 if end condition and bit 23 = 0, else 0 | 458 to 474 | matches |
| Configuration registers: widths, reset values | 396 to 403, 405 to 415 (WAIT_STATES gets `8'd0`, truncated to 4 bits: 0) | matches |
| Configuration write: captured bit 23, HWRITE, HSEL, HTRANS[1]; select bits 8 to 15; low bits of HWDATA | 416 (`~last_data_cfg` = captured address bit 23, from 285), 417 to 424 (HWDATA truncated to each register's width) | matches |
| Configuration registers cannot be read back | HRDATA (344 to 369) depends only on data_o, last_HSIZE and last_HADDR[1:0] | matches |
| Memory address {0, captured address [22:0]} | 487, 524 | matches |
| Transfer length 1, 2, 4, 4 | 279 to 281, 527 | matches |
| QSPI = MODE bit 0, QPI = MODE bit 1, WAIT_STATES to the engine | 429 to 431, 530, 533, 534 | matches |
| Short command | 486, 540 | matches |
| Command byte priority | 482 to 485, 531; the engine's rd_wr is rd_wr_reg (532) | matches |
| Wait start count | 105 to 106. `~qpi` is the condition of `?:`, which is self-determined, so it is the 1-bit inverse of QPI: (2 if QPI, else 8) | matches |
| Data start count, end count, 8-bit | 107 to 109 (all `wire [7:0]`; maximum value 47 + 32 = 79, no overflow) | matches |
| End condition | 111 | matches |
| Engine state | 63 to 66, 73 to 81, start from 504 via 528 | matches |
| sck: 0 on end condition, else invert if ce_n = 0, else hold | 84 to 90 | matches |
| ce_n: 1 on end condition, else 0 if busy, else 1 | 94 to 102 | matches |
| Step counter: 8 bits, +1 if sck and not end condition, else 0 if engine idle, else hold | 67, 113 to 119 | matches |
| Mode precedence for dout and douten | 172 to 174, 204 to 206 | matches |
| SPI dout | 126 to 134. All ternary operands are 1 bit, so the 4-bit dout_spi gets dout[3:1] = 0. spi_bit_index is 0 for counter ≥ 64 (130) | matches |
| QSPI dout | 137 to 152. The 1-bit command operand is zero-extended in the 4-bit ternary, so dout[3:1] = 0 for counts 0 to 7; other counts give 4'b0000 (152) | matches |
| QPI dout | 154 to 170 | matches |
| douten and has_wait | 188 to 206, 191 | matches |
| Capture rule: condition, index, shift | 177 to 184. The index is 8 bits; the guard on 179 keeps counter ≥ data_start | matches |
| An index above 3 changes no byte | 69 (`data [3:0]`), 182, 184: in Verilog a write to an array element outside the declared range has no effect | matches |
| Capture word | 185 | matches |
| Outgoing data lanes | 304 to 314, 316 to 342 (narrower right-hand sides are zero-extended into the 32-bit reg), 525 | matches |
| HRDATA lanes | 344 to 369 | matches |

Not in either spec: the parameter `REGISTER_HWDATA` (244) has no effect, because the generate block that would use
it is commented out (489 to 519); the wire `control` (286) and the reg `saddr` (68) are unused.

## 4. Places where spec.md and the RTL seem to disagree

None found. Every rule of spec.md matches the RTL. Editorial only: spec.md refers twice to a section "Read data"
that does not exist (the content is in "Byte lanes"); spec_rules.md has no such reference.

## 5. Open questions

1. `REGISTER_HWDATA` appears in the module header the model sees but has no effect (section 3). spec.md does not
   mention it, so spec_rules.md does not either. Should both list it in a parameters table as "no effect"?
2. "The configuration registers cannot be read back." follows from the HRDATA table, so the deletion test would
   delete it. It was kept because it rules out a natural default assumption (RULES_STYLE, Keep). The same applies
   to the four other statements listed at the end of section 1. This needs a reviewer's call, consistent across
   seeds.
3. The overview keeps "1, 2 or 4 data bytes" and "optional wait (dummy) steps for reads". These are the block's
   function, but they summarize the transfer-length and data-start rules. oc_sasc_prose.md kept similar overview
   facts ("8 data bits ... LSB first").
4. The HREADY row keeps "(in a one-slave system, this slave's HREADYOUT)". It is an integration note, not a design
   rule. The hidden checker ties HREADY to HREADYOUT, so the note tells a test writer how to drive HREADY.
5. The douten clause "c < the data start count and wait steps apply: 0000" can never change the result, because
   the next clause gives 0000 whenever wait steps apply. It is kept verbatim. Simplifying it would hand the reader
   a derived fact.
6. Rules the hidden stimulus never exercises; for these only the RTL reading backs them, not the simulation: the
   step counter's wrap at 255 (maximum seen 79); a capture index above 3 (maximum seen 3); HREADY different from
   HREADYOUT outside the first reset cycle (this also makes the HREADYOUT-versus-HREADY condition of the captured
   size unobservable, since everything is held in reset in that cycle); HADDR[31:24] not 0; HTRANS SEQ or BUSY; a
   waiting slave state with bit 23 of the captured address = 1; a launch while the end condition still holds;
   HWDATA changing during a stalled configuration write.
7. Harness note for later validation runs: `experiments/spec_style/model_test.py` starts a new clock at the start
   of every run. The RTL sees a rising edge there (HRESETn still 1) that the model is never told about. Storage
   without reset carries over from run to run, so a correct model can then mismatch at the start of the next run.
   This is not a spec defect. See section 6. A fix would belong in model_test.py, which this task may not modify.

## 6. Simulation check (optional step)

A cycle model written from spec_rules.md (it follows the text, using the descriptive names) was compared with the
golden RTL by `experiments/spec_style/model_check.py`. That script uses the hidden checker's stimulus: the same
drivers and random seeds, 4 runs of 30,000 cycles. It compares every output in every cycle where the RTL value is
defined. The model files are in the session scratch directory
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_ef_psram/`.
The repository was mounted read-only:

    docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 -v "$(pwd)":/work:ro -v <scratch>:/scratch \
        -w /work rtl-env python3 experiments/spec_style/model_check.py ef_psram /scratch/model_rules.py

| Model | Stimulus | Values compared | Mismatches | Model unknown |
|---|---|---|---|---|
| model_rules.py | hidden | 719,835 | 8 (HRDATA, run 2, cycles 3 to 10) | 0 |
| model_rules_runedge.py (same model, plus one edge at each run start) | hidden | 719,835 | 0 | 0 |
| model_rules_runedge.py | salt rulesA | 719,755 | 0 | 0 |
| model_rules_runedge.py | salt rulesB | 719,751 | 0 | 0 |
| broken variant (data nibble order changed) | hidden | 719,835 | 6,786 (dout) | 0 |

The 8 mismatches, traced with `--trace`: at run 1's last cycle (29999) the RTL and the model agree. A SPI capture is
in progress, capture byte 3 = 0x55, and the edge that ends the cycle sets sck to 1. In run 2, cycles 0 and 1 are
reset (sck held at 0, so no capture) and sck is 0 in cycle 2. Yet at cycle 3 (captured size 2, HRDATA = C) the
RTL's byte 3 is 0xAA = (0x55 << 1) | 0, while the model has 0x55. So the RTL made exactly one capture (with din[1]
= 0) at an edge the model was not called for: the clock restart between runs. The model variant that applies one
edge (HRESETn = 1, other inputs 0) at each run start removes all 8 mismatches, and stays at 0 on two fresh salts. Not
established: whether the inputs at that edge are 0 or the previous run's last values (din[1] is 0 either way
here).

Coverage of the hidden stimulus, counted in the model (edges, 4 runs):

- Engine busy in every MODE value: 0: 71,851; 1: 16,724; 2: 8,830; 3: 10,331. Launches of reads and writes in all
  four modes.
- Short commands while busy in every mode (8,391 / 4,212 / 3,928 / 3,969). Reads with WAIT_STATES ≠ 0 while busy in
  every mode.
- Captured size at launch: 0 (599), 1 (591), 2 (1,019), 3 (47), 4 (41), 7 (54). Byte lanes 0 to 3, both half
  lanes, word. HRDATA shown with all 24 combinations of captured size (0 to 4, 7) and address bits [1:0].
- Configuration writes with 0 (93), 1 (4,209) and 2 (255) select bits.
- Step counter maximum 79; capture index maximum 3.
- 29 reset starts after the first one (the resets at the starts of runs 1 to 3 included): 28 during a busy
  transaction, all 29 with HREADYOUT low, all 29 with HREADY = 0 in the first reset cycle.
- 177 cycles with HTRANS = NONSEQ, HSEL = 0 and HREADY = 1 (not accepted, but they load the captured registers);
  1,836 edges where the read flag changed while the engine was idle.

## Review

Reviewer pass, 2026-11-07. Read: `RULES_STYLE.md`, `oc_sasc_prose.md`, `spec_rules.md`, `spec.md`, the RTL, `diff.json`,
`scripts/drivers.py` (AhbLiteDriver), `scripts/diff_test.py`, `model_check.py`, `model_test.py` and this log. Scratch
files (reviewer model, stress test, results):
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/rules_ef_psram/review/`.

### Changes made to spec_rules.md

| # | Kind | Before | After | Evidence |
|---|---|---|---|---|
| R1 | ambiguity | "QPI: c = 0 and 1: dout = command byte bits [7:4] and [3:0]." | "QPI: c = 0 and 1: dout = command byte bits [7:4] and [3:0], in this order." | RTL 154 to 155: counter 0 gives cmd[7:4], counter 1 gives cmd[3:0]. It was the only list in "Pin values" without an order phrase. The order is observable: the reviewer model with the two nibbles swapped gives 6,566 dout mismatches on the hidden stimulus. |

No other change: the checks below found no other defect.

### 1. Correctness

Every rule of spec_rules.md re-read against the RTL; the result agrees with section 3 of this log. Details checked
beyond that table: `~qpi` is the condition of `?:` and so 1 bit wide (105); the 1-bit command operand of the 4-bit
QSPI ternary is zero-extended, so dout[3:1] = 0 for counts 0 to 7 (137); the counts cannot overflow 8 bits (largest end
count 32 + 15 + 32 = 79; 105 to 109); WAIT_STATES resets to `8'd0`, truncated to 0 (411); the configuration write
condition `~last_data_cfg` is bit 23 of the captured address (285, 416) and does not look at HREADY or the slave
state; the read flag follows bit 1 of the captured HTRANS, not the acceptance flag (480); the captured size uses the
HREADYOUT register and no HSEL (391); the slave state leaves waiting only with captured bit 23 = 0 (449); a write to
`data[i]` with i above 3 is ignored (69, 182, 184).

### 2. Simulation with an independent model

The reviewer wrote a new cycle model from the text of spec_rules.md alone (`review/rev_model.py`; every rule cites its
spec line; storage without reset is tracked bit by bit as unknown until written). It was not derived from the
drafter's model.

| Stimulus | Values compared | Mismatches | Model unknown |
|---|---|---|---|
| hidden (model_check.py, 4 runs of 30,000 cycles, run-start edge applied as in section 6) | 719,835 | 0 | 0 |
| hidden, without the run-start edge | 719,835 | 8 (HRDATA, run 2, cycles 3 to 10, RTL 0xAA68684B, model 0x5568684B) | 0 |
| stress (own cocotb test `review/stress/stress_test.py`, seeds 1 to 3, 60,000 cycles each) | 1,072,444 | 0 | 0 |

The 8 mismatches without the run-start edge are the drafter's harness artifact (section 6), reproduced with an
independently written model.

The stress stimulus goes beyond the hidden checker: each 1,500-cycle phase is, with probability 0.6, one in which
HREADY is random (1 with probability 0.7) in half of the cycles instead of following HREADYOUT; HTRANS takes all four
values; HADDR[31:24] is often nonzero; HWDATA is new in every
cycle (also during stalled configuration writes); configuration addresses carry random select bits; HSIZE is 0 to 7;
resets of 1 to 3 cycles come at random. In every compared cycle the RTL's internal step counter equaled the model's.
Measured in the model over the three seeds (edges): step counter wraps from 255 to 0: 54; captures with index above
3: 10; launches while the end condition held: 36; waiting slave state with captured bit 23 = 1: 42,052; busy edges
where the end count changed: 2,988; stalled configuration writes with a changed HWDATA: 12,864; HREADY different from
HREADYOUT: 39,519; HTRANS SEQ or BUSY: 48,544; HADDR[31:24] not 0: 66,271; engine busy with MODE 0 / 1 / 2 / 3:
65,319 / 13,626 / 16,804 / 14,857; busy reads with WAIT_STATES = 15: 1,264; busy with ENTER_QPI and EXIT_QPI both 1:
16,186. So every rule listed in section 5, item 6 as backed only by the RTL reading is now also backed by simulation.

Sensitivity check: each wrong reading below, put into the same model, is caught (mismatches on stress seed 3 / on the
hidden stimulus): a capture index above 3 taken modulo 4: 4,913 / 0; captured size loaded on HREADY instead of
HREADYOUT: 50,519 / 0; captured size also needing HSEL = 1: 97 / 144; step counter stopping at 255: 31,217 / 0;
configuration write only on edges with HREADY = 1: 21,065 / 806; QPI command nibbles swapped: 12,134 / 6,566.

### 3. Completeness under the hidden stimulus

Every RTL register and every piece of logic that reaches an output has a rule: captured HSEL, address, HWRITE, HTRANS
(371 to 386) and captured size (388 to 393) in "AHB-Lite slave"; acceptance flag (493 to 498), data-access flag (506
to 510), write data register (500 to 502), read flag (477 to 481), launch condition (504), slave state (434 to 454),
HREADYOUT (458 to 474); configuration registers (405 to 427); memory address (487), transfer length (279 to 281),
QSPI / QPI / quad (430 to 431), short command (486), command byte (482 to 485), wait start, data start and end counts
and the end condition (105 to 111), engine state (73 to 81), sck (84 to 90), ce_n (94 to 102), step counter (113 to
119); dout (122 to 174); douten (188 to 206); capture bytes, index and capture word (177 to 185); outgoing data and
HRDATA lanes (304 to 369). Without effect on any output: `saddr` (68), `control` (286), parameter `REGISTER_HWDATA`
(244; its generate block is commented out, 489 to 519).

First cycle of a reset: every register with a reset value is in an asynchronous-reset block, so none keeps an old
value; the write data register and the capture bytes hold during reset because their update conditions use the
acceptance flag and sck, both reset to 0 (follows from stated rules). The HREADY of the first reset cycle (the
pre-reset HREADYOUT, possibly 0) reaches nothing, since everything that reads HREADY is held in reset. Undefined
storage, simultaneous events and unusual register values (0, all ones, MODE = 3, both QPI flags) are determined by the
stated rules; the zero model-unknown counts above confirm that the text determines every compared value. The 15
statements removed from spec.md (section 1) were re-checked: each follows from rules that remain.

### 4. Ambiguity and style

Every sentence was read for a second implementable meaning; only R1 had one. Style scan: no "so", "therefore",
"note that", "that is", "because", "for example"; no bold; no em dashes; italics only on defined terms (as in
oc_sasc_prose.md); no RTL identifiers for internal state ("start" and "counter" occur only inside descriptive names
such as "data start count" and "step counter"); no next-state tables (besides the ports table, the tables are the
register map and the combinational byte-lane encoding).

### 5. Open questions of this draft: reviewer's position

1. `REGISTER_HWDATA`: not changed (unresolved). It has no effect, and tests run at default parameters. If it is
   documented, it should go into both spec.md and spec_rules.md, so that the two specs stay comparable.
2. The five statements kept as "rules out a natural default": not changed (unresolved; needs one decision applied to
   all seeds). Evidence for that decision:
   - "An index i above 3 changes no byte." is not deletable: without it, "capture byte i" for i of 4 or more has two
     readings (no effect, or i modulo 4) that differ (4,913 mismatches on the stress stimulus). It is a rule; keep it
     whatever the decision.
   - "whatever HSEL and HTRANS are" (captured address phase) and "whatever the access is" (HRDATA) restate rules that
     already have no such condition. Both behaviors are observable on the hidden stimulus (idle cycles load the
     captured address, which moves the HRDATA lanes).
   - "This condition uses the slave's own output HREADYOUT, not the HREADY input, and does not look at HSEL." is a
     second sentence that repeats the condition of the sentence before it, the pattern of the RULES_STYLE Remove
     example ("note that ..." when the rule already says it). Its HSEL half is observable on the hidden stimulus
     (144 mismatches if a reader adds HSEL); its HREADYOUT half is not (0). If the decision is that repetitions go,
     delete this sentence: the preceding rule states the exact condition.
   - "The configuration registers cannot be read back." follows from the HRDATA table and "whatever the access is";
     two statements rule out the same default.
3. Overview facts ("1, 2 or 4 data bytes", "optional wait (dummy) steps for reads") and the HREADY note "(in a
   one-slave system, this slave's HREADYOUT)": not changed (unresolved, judgment). They state the block's function
   and port use, not timing; the accepted oc_sasc_prose.md overview keeps facts of the same kind ("8 data bits ...
   LSB first", "four per bit").
4. Redundant douten clause: not changed. It is a rule in the form the RTL states it (195, 200) and spec.md states it,
   not a consequence, so RULES_STYLE does not ask for its removal.
5. Rules the hidden stimulus never reaches: now backed by simulation (section 2 of this review).
6. Harness artifact in model_test.py: reproduced (section 2 of this review). Not a spec defect; outside this task's
   write scope. By reading, scripts/diff_test.py starts a new clock for each run in the same way (lines 96 to 107);
   there the golden and the candidate design see the same edge, so grading is not affected.
