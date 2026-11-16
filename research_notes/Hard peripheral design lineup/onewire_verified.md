# 1-Wire rules checked against primary sources

Sources read on 2026-11-15. Paraphrased, not quoted.

- **AN126** "1-Wire Communication Through Software" (Analog Devices/Maxim), read from the mirror at https://timestech.in/1-wire-communication-through-software/ . The ADI original (https://www.analog.com/en/resources/technical-articles/1wire-communication-through-software.html) timed out twice, so the mirror's fidelity to the current ADI text is unverified.
- **DS2482-100 datasheet** (Maxim, "Single-Channel 1-Wire Master", 22 pages), PDF fetched from https://www.abelectronics.co.uk/viewpdf/ds2482s and text-extracted locally. The analog.com and other mirrors timed out or refused. Page refs are the datasheet's own "N of 22".
- **AN120** "Communicating through the 1-Wire Master" (DS1WM), read at https://www.phenix.bnl.gov/~suhanov/ncc/components/1wire/appnotes_communicating_through_1-wire_master.htm . The DS1WM datasheet itself was not read.

## Verified

| Rule | Source |
|---|---|
| AN126 Table 2, standard / overdrive in us: A 6/1.0, B 64/7.5, C 60/7.5, D 10/2.5, E 9/1.0, F 55/7, G 0/2.5, H 480/70, I 70/8.5, J 410/40. Matches the lineup report. | AN126 Table 2 |
| Write 1: low A, release, wait B. Write 0: low C, release, wait D. Read: low A, release, wait E, sample, wait F. Reset: wait G, low H, release, wait I, sample (low = device present), wait J. | AN126 Table 1 |
| Example code delays are in 0.25 us ticks (value x 4). | AN126 code |
| Overdrive E inconsistency: table 1.0 us, code 0.75 us (3 ticks). Confirmed. | AN126 Table 2 vs SetSpeed() |
| Bytes go LSB first on write and on read (first bit read lands in bit 0). | AN126 OWWriteByte / OWReadByte |
| DS2482 command set: Device Reset, Set Read Pointer, Write Configuration, 1-Wire Reset, 1-Wire Single Bit, Write Byte, Read Byte, Triplet (78h). | DS2482 p.9 to 14 |
| Config register: bits APU, PPM, SPU, 1WS in the low nibble. A write is accepted only if bits 7..4 are the ones' complement of bits 3..0. Reads return 0 in the upper nibble. Reads 00h after device reset. New settings take effect immediately. | DS2482 p.6, p.10 |
| Every 1-Wire command, and Write Configuration, is ignored (not acknowledged) if 1WB = 1 when it arrives. | DS2482 p.10 to 14 |
| 1-Wire Reset: 1WB high for tRSTL + tRSTH. Line sampled at tSI (short) and tMSP (presence). SD updated at tRSTL + tSI, PPD at tRSTL + tMSP. If SD = 1 then PPD = 0. SD clears on a later reset only if the short is gone. | DS2482 p.8, p.10 |
| Single Bit: one slot, a 0 makes a write-0 slot, a 1 makes a write-1 slot that is also a read slot; the line is sampled at tMSR into SBR. | DS2482 p.11 |
| Triplet: two read slots, then one write slot. Both reads 0: writes the direction-byte bit V. Reads 0 then 1: writes 0. Reads 1 then 0: writes 1. Both 1 (error case): writes 1. SBR updated at the first tMSR; TSB and DIR at the second tMSR (tSLOT + tMSR). DIR = the bit written in the third slot. 1WB high for 3 x tSLOT. | DS2482 p.8, p.14 |
| Strong pullup: SPU is set immediately before a Write Byte or Single Bit command. Pullup starts at the rising edge of the last slot of that command and stays on until a new 1-Wire command, SPU written 0, or Device Reset. SPU reads back 0 once the pullup ends. SPU applies to Write Byte and Single Bit only (Read Byte, Reset and Triplet list only 1WS and APU as applying). | DS2482 p.6 to 7, p.11 to 14 |
| 1WS: written to 1 right after the byte command that switches the slaves to overdrive. Writing 1WS = 0 then issuing a 1-Wire Reset returns everything to standard speed (the reset itself runs at standard timing). | DS2482 p.8 |
| APU (active pullup) does not apply to the rising edge of a presence pulse or to recovery after a short. | DS2482 p.6 |
| DS2482 timing, typical, standard / overdrive in us: tW1L 8/1, tMSR 14/1.5, tSLOT 69.3/10.5, tW0L 64/7.5, tREC0 5.3/3.0, tRSTL 600/72, tMSP 70/7.5, tSI 8/0.75, tRSTH 584/74. | DS2482 p.3 |
| DS1WM register order from AN120: Command at +0 (0x01 = bus reset), data at +1, Interrupt at +2, Interrupt Enable at +3, Clock Divisor at +4 (0x0F for a 50 MHz clock). | AN120 |

## New detail

- **AN126 overdrive A is also inconsistent.** The table says 1.0 us, the code uses 1.5 us (6 ticks). Not in the lineup report.
- **AN126 presence polarity.** OWTouchReset's comment says it returns 1 for no presence, but its code returns 1 when a device pulls the line low. The contradiction is inside AN126, not only in AN120.
- **AN120 presence bit.** The text and code agree that low means present. The disagreement is the bit position (text "bit 2", code mask 0x02) and the enable value (text 0x3D, code 0x09). The lineup report's "presence polarity contradiction" is really a bit-numbering one in AN120.
- **DS2482 and AN126 disagree on numbers.** DS2482 uses a longer reset (600 low) and samples reads at 14 us, not AN126's 6 + 9 = 15. The DS2482 is self-timed and has no slave-stretch rule. "Wait for filtered bus high before the next slot" is our design choice, not a DS2482 rule.
- **Short detect point tSI** (8 us standard, 0.75 overdrive after release) exists only in DS2482; AN126 has no short check.
- **DIR also changes on Single Bit** per the Single Bit "status bits affected" line ("DIR may change"), which contradicts the DIR description ("updated only with a Triplet"). A datasheet inconsistency; our spec must decide.

## Still open (the spec must decide)

- Overdrive A and E in ticks (table vs code). Proposal: use the table, A = 1.0 us, E = 1.0 us.
- Which sample points to use: AN126 (presence at release + I, read at A + E) or DS2482 (tMSP, tMSR). Proposal: AN126 for slots and presence, DS2482 tSI for the short check.
- Presence polarity of our status bit (proposal: 1 = present), and whether a reset with a short reports presence 0 (DS2482 does).
- Whether SPU applies after Read Byte and Triplet (DS2482: no), and whether a reset cancels it (DS2482: any new 1-Wire command ends it).
- When a speed change applies (DS2482: immediately, but writes are ignored while busy).
- Filter length, synchronizer depth, recovery wait and its timeout, divisor compare (equality or >=). None of these exist in the sources.
- DIR on a Single Bit command (datasheet contradicts itself).
- DS1WM clock divisor encoding (datasheet not read).
