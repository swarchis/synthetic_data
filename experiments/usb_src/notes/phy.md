# PHY notes: usb_phy, usb_rx_phy, usb_tx_phy (and how usb1_core wires them)

Abbreviations for citations: `phy` = usb_phy/usb_phy.v, `rx` = usb_phy/usb_rx_phy.v, `tx` = usb_phy/usb_tx_phy.v,
`core` = usb1_funct/usb1_core.v, `utmi` = usb1_funct/usb1_utmi_if.v, `defs` = usb1_funct/usb1_defines.v,
`pd` = usb1_funct/usb1_pd.v, `dt` = scripts/diff_test.py. Versions: phy rev 1.4 (phy:41), rx rev 1.5 (rx:42), tx rev 1.4 (tx:42).

## 0. Method and conventions

- Every line of phy/rx/tx was read. Every timing number in this file was measured in Icarus Verilog 12.0 (`rtl-env:latest`
  docker image, `iverilog -g2012`) unless tagged **[read]**. Experiments are tagged [e1]..[e24]; scratch benches live in
  `/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/usbphy/`
  (not in the repo, may be wiped).
- Two benches: (a) usb_phy alone plus a UTMI link model that behaves like utmi's DataOut/TxValid registers (utmi:135-144);
  (b) full usb1_core with a behavioral stand-in for `generic_fifo_sc_a` (that module is NOT in the source tree, README.txt:68-70)
  and an ep1 IN FIFO model. The stand-ins only matter for payload contents, not for PHY timing.
- Cycle convention = the harness's: in loop iteration ("cycle") c, inputs are applied after the falling edge and outputs are
  read at ReadOnly (dt:107, 133-147, 156). The value read in cycle c is the state after the rising edge that ended cycle c-1.
  So a flop fed only by an input applied in cycle c reads the new value in cycle c+1.
- `t0` = the cycle in which the host applies the first K of SYNC. "Wire bit m" = the m-th bit on the wire counting from that K
  (SYNC = bits 0..7, stuffed bits included). A host bit is 4 cycles: bit m is applied in cycles t0+4m .. t0+4m+3.
- `strobe` = internal `fs_ce` (rx:120, 235). "fs_ce reads 1 in cycle c" means flops gated by fs_ce update at the edge ending c.

## 1. Purpose and wiring

usb_phy is a minimal USB 1.1 full-speed PHY for a discrete transceiver (README.txt:8-9 Philips part). It turns the
transceiver pins into an 8-bit UTMI-like interface for usb1_utmi_if:
- usb_rx_phy: input synchronizers and glitch filters, a 4-phase DPLL that makes the 12 MHz bit strobe from the 48 MHz clock,
  SYNC detector, NRZI decoder, bit unstuffer, serial-to-parallel, EOP handling, three error flags. Its strobe `fs_ce` is also
  the TX bit clock (phy:121, 143).
- usb_tx_phy: SYNC generation, parallel-to-serial, bit stuffer, NRZI encoder, EOP generation, output enable.
- usb_phy: instantiates both and detects bus reset (`usb_rst`) from LineState (phy:159-176).

### 1.1 usb_phy ports and what drives them (instance `phy`, core:352-375)

| usb_phy port | dir | core net | source / sink |
|---|---|---|---|
| clk | in | clk_i | top input |
| rst | in | rst_i | top input, active low, "ONLY external reset" (core:354); never usb_rst |
| phy_tx_mode | in | phy_tx_mode | top input (core:73-77: tie high or low); -> tx `phy_mode` (phy:122) |
| usb_rst | out | usb_rst | top output; also `rst_local <= #1 rst_i & ~usb_rst` (core:344-345) and ep0 FIFO `clr` (core:482, 501) |
| rxd, rxdp, rxdn | in | rx_d, rx_dp, rx_dn | top inputs (core:359-361) |
| txdp, txdn, txoe | out | tx_dp, tx_dn, tx_oe | top outputs (core:362-364) |
| DataIn_o[7:0] | out | DataIn | utmi `rx_data <= DataIn` every clock, no reset (utmi:127-128) |
| RxValid_o, RxActive_o, RxError_o | out | RxValid, RxActive, RxError | utmi 1-clock registers, async reset by rst_local (utmi:115-125) |
| DataOut_i[7:0] | in | DataOut | utmi register, loaded with tx_data when `TxReady \| tx_first` (utmi:135-136) |
| TxValid_i | in | TxValid | utmi register `tx_valid \| tx_valid_last \| (TxValid & !TxReady)` (utmi:141-144) |
| TxReady_o | out | TxReady | utmi: DataOut load enable, `tx_ready <= TxReady` (utmi:138-139), TxValid hold term |
| LineState_o[1:0] | out | LineState | declared (core:282), connected (core:374), used nowhere else in the core |

Internal: `i_tx_phy` gets `fs_ce` from rx and `phy_mode = phy_tx_mode` (phy:118-133). `i_rx_phy` gets `RxEn_i = txoe` (phy:155):
the receiver is enabled exactly when the PHY is not driving.

usb_rx_phy ports (rx:76-94): clk, rst, fs_ce (OUTPUT), rxd, rxdp, rxdn, RxValid_o, RxActive_o, RxError_o, DataIn_o[7:0],
RxEn_i, LineState[1:0]. usb_tx_phy ports (tx:74-91): clk, rst, fs_ce (input), phy_mode, txdp, txdn, txoe, DataOut_i[7:0],
TxValid_i, TxReady_o.

### 1.2 Reset and build facts

- Every reset in phy/rx/tx is `ifdef USB_ASYNC_REST always @(posedge clk or negedge rst) else always @(posedge clk)`
  (phy:164, 7 sites in rx, 19 in tx). `USB_ASYNC_REST` is defined nowhere (no `` `define `` in usb_phy/, none in defs), so in
  this build every PHY reset is **synchronous, active low** on rst_i. The rest of the core uses async resets on rst_local
  (e.g. utmi:115).
- The PHY is NOT reset by usb_rst. usb_rst resets utmi/pl/ctrl through rst_local one clock later (core:344-345, 380, 401, 443)
  and clears the ep0 FIFOs directly (core:481-482, 500-501).
- Each PHY file does `` `include "timescale.v" `` (phy:70, rx:74, tx:72) = `` `timescale 1ns / 10ps ``. No `#` delays in the
  PHY; the link side uses `<= #1` (utmi:116 etc.). Single-file packaging must inline timescale.v.

## 2. Line states and input conditioning (rx:149-175)

Host-side encoding (what a host model drives):

| state | rx_dp | rx_dn | rx_d | LineState {dn,dp} |
|---|---|---|---|---|
| J (idle) | 1 | 0 | 1 | 01 |
| K | 0 | 1 | 0 | 10 |
| SE0 | 0 | 0 | design-visible, see 3.3 | 00 |
| SE1 (illegal) | 1 | 1 | any | 11 |

Two independent input paths. Write a(c) = pin value applied in cycle c.
- **rx_d (data + DPLL).** rxd_s0, rxd_s1 two-flop sync, then hysteresis: rxd_s goes 1 when s0&s1, 0 when !s0&!s1, else holds
  (rx:154-159). So `rxd_s(c) = 1 if a(c-2)&a(c-3); 0 if !a(c-2)&!a(c-3); else rxd_s(c-1)`. A clean level change applied in
  cycle e appears on rxd_s in cycle e+3. A 1-cycle pulse of either polarity is removed. [e16]
- **rx_dp, rx_dn (line states).** s0, s1, `s_r <= s0&s1`, `s <= (s0&s1) | s_r` (rx:161-169), i.e.
  `rxdp_s(c) = a(c-3) & (a(c-2) | a(c-4))`. Clean edges also appear 3 cycles later. A 1-cycle HIGH pulse is removed; a 1-cycle
  LOW pulse passes as a 1-cycle low. The comment "Avoid detecting Line Glitches" (rx:164, 169) only holds for high glitches. [e16]
- `k = !rxdp_s & rxdn_s`, `j = rxdp_s & !rxdn_s`, `se0 = !rxdp_s & !rxdn_s` (rx:171-173), combinational, used by the SYNC FSM,
  RxActive clear and byte_err. `se0_s <= se0` at each strobe (rx:175).
- **LineState = {rxdn_s1, rxdp_s1}** (rx:139): unfiltered 2-flop copy, 2-cycle latency. Used only for usb_rst. [e16]
- The three formulas above (rxd_s, rxdp_s/rxdn_s, LineState) matched the RTL in all 2994 cycles of random pin activity [e22].
- Measured glitches in J idle [e16]: 1-cycle rx_dp low -> se0=1 for 1 cycle (applied c -> se0 in c+3), LineState 00 for 1 cycle;
  1-cycle rx_dn high -> no k/j/se0 change, LineState 11 for 1 cycle; 1-cycle rx_d low -> nothing; 2-cycle rx_d low -> two DPLL
  `change` pulses; **1-cycle K (dp low, dn high, d low) -> 1-cycle se0** (dp low passes, dn high is filtered); 2-cycle K -> k.
- Data bits come only from rx_d; SYNC/EOP/SE0 come only from rx_dp/rx_dn. A host model must keep them consistent.

## 3. DPLL and the bit strobe (rx:179-235)

### 3.1 Definition

- `lock_en = rx_en` (rx:192), `rx_en <= RxEn_i` (rx:141), RxEn_i = txoe (phy:155). So lock_en(c) = tx_oe(c-1).
- `rxd_r <= rxd_s`, `change = rxd_r != rxd_s` (rx:194-197): 1 in the first cycle rxd_s shows a new level.
- dpll_state (2 bits) resets to 1 (rx:205). Next state (rx:208-227), with E = lock_en & change:

| state | fs_ce_d | next if E | next if !E |
|---|---|---|---|
| 0 | 0 | 0 | 1 |
| 1 | 1 | 3 | 2 |
| 2 | 0 | 0 | 3 |
| 3 | 0 | 0 | 0 |

- `fs_ce` = fs_ce_d delayed 3 flops (fs_ce_r1, fs_ce_r2, fs_ce; rx:231-235; none reset): **fs_ce reads 1 three cycles after
  dpll_state reads 1.**
- Free-running period 4 (1,2,3,0). An edge seen in state 0 stretches one period to 5; in state 1 or 2 shrinks it to 3; in state 3
  it changes nothing (that is the locked condition).
- This model (state table + `change` definition + fs_ce = [state was 1 three cycles ago]) matched dpll_state and fs_ce in all
  6000 cycles of random rx_d activity including 9 transmissions [e23].

### 3.2 Locked timing [e2: 8 start phases x 3 SE0 conventions, identical results]

- Bit m (applied t0+4m..t0+4m+3): **fs_ce reads 1 in cycle t0+4m+4**. That strobe uses rxd_s built from the rx_d pin applied in
  cycles t0+4m+1 and t0+4m+2, and rxdp_s/rxdn_s built from the pins applied in t0+4m..t0+4m+2 (all inside bit m).
- Lock is reached within the first 2 SYNC transitions from any phase; every bit is sampled exactly once even before lock.
- Hence strobes are in cycles congruent to t0 (mod 4), and so are TX bit boundaries afterwards (3.4).

### 3.3 What moves the phase (spec-critical)

- Any filtered rx_d edge while tx_oe was 1 in the previous cycle: idle noise, edges inside SE0, the J after EOP. Only rx_d
  matters, rx_dp/rx_dn never do. So the host's rx_d value during SE0 (undefined for a real transceiver) changes the internal
  phase: RX packet timing was identical for rx_d = 0 / hold / 1 during SE0 [e2], but usb_rst timing differs [e3, e20] and
  stuck-state recovery differs [e12].
- Locking is off from the cycle after tx_oe falls through the cycle tx_oe rises (lock_en = tx_oe delayed one cycle).
- Reset: dpll_state is held at 1, so fs_ce_d=1 every reset cycle. With rst_i low in cycles 0..n-1 and no rx_d edges:
  fs_ce is X in cycles 0-3, reads 1 in every cycle 4..n+3, then in n+7, n+11, ... [e18, n=1,2,3,8]. A 1-cycle mid-run reset
  pulse applied in cycle p re-phases the strobe to p+4, p+8, ...; strobes already in the 3-flop pipeline still fire, so two
  strobes can be 1-3 cycles apart (e18b: 23, 27, then 29, 33, ...).
- Tracking [e13, DATA0 + 8 bytes, 12 phases each]: one 5-cycle or 3-cycle bit every 8 or every 4 bits (+-3%, +-6%): 12/12 ok;
  every 2nd bit 5 cycles (-11%): 0/12; random 3/4/5 per bit: 1/12; 1 in 5 bits off by 1 at random: 6/12.

### 3.4 Consequence for TX and usb_rst

TX bit timing and the usb_rst counter both use this strobe, so every tx_dp/tx_dn/tx_oe transition cycle and the usb_rst rise
cycle depend on the last rx_d edges. After a host packet with bit starts congruent to t0 (mod 4), tx outputs change only in
cycles congruent to t0+1 (mod 4) (e9: t0=204, tx_oe fell 609; e10: t0=66, tx_oe fell 219).

## 4. SYNC detector (rx:243-337)

fs_state (3 bits) resets to FS_IDLE (rx:257). It moves only when `fs_ce && !rx_active && !se0 && !se0_s` (rx:265), otherwise
holds. synced_d and sync_err_d are combinational and only possible in strobe cycles.

| state | at strobe | next | output |
|---|---|---|---|
| FS_IDLE 0 | k && rx_en | K1 | none; anything else stays IDLE, no error (rx:267-270) |
| K1 1 | j && rx_en | J1 | else IDLE + sync_err_d (rx:271-279) |
| J1 2 | k && rx_en | K2 | else IDLE + err (rx:280-288) |
| K2 3 | j && rx_en | J2 | else IDLE + err (rx:289-297) |
| J2 4 | k && rx_en | K3 | else IDLE + err (rx:298-306) |
| K3 5 | j && rx_en -> J3; k && rx_en -> IDLE + synced_d ("Allow missing first K-J", rx:313-314) | | else IDLE + err (rx:307-321) |
| J3 6 | k && rx_en | K4 | else IDLE + err (rx:322-330) |
| K4 7 | k -> synced_d (no rx_en term); always -> IDLE; **no error if not k** (rx:331-335) | | |

- Accepts KJKJKJKK (8-bit) and KJKJKK (first K-J lost). `sync_err <= !rx_active & sync_err_d` (rx:142, no reset).
- Frozen while rx_active=1, in any strobe with se0, and in the first strobe after an SE0 strobe (se0_s). So the first
  non-SE0 bit after an EOP is always ignored; a SYNC that starts right after SE0 loses its first K and is caught by the
  6-bit path.
- rx_en=0 (from the cycle after tx_oe falls through the cycle tx_oe rises) blocks IDLE->K1 and makes K1..J3 error out.

Measured [e5] (locked, 8-bit SYNC): level of SYNC bit m flipped, m=1..6 -> RxError pulse reads 1 in cycle t0+4m+5, FSM restarts
and often re-syncs later on a KJKJKK-like pattern inside the packet (garbage packet). m=0 -> 6-bit path, RxActive at t0+33 as
normal. m=7 (KJKJKJKJ) -> no error and no RxActive. 12-bit SYNC -> not accepted (errors, then re-sync inside data). SE0 at bit 3
of SYNC -> FSM frozen 2 bits, still synced, RxActive t0+33. Lone K then idle -> error at t0+13. 6-bit SYNC -> RxActive t0+25.

## 5. Receive datapath (rx:339-446)

Equations (strobe = fs_ce cycle):
- rx_active: reset 0; set when `synced_d && rx_en`; cleared when `se0 && rx_valid_r`, checked every cycle (rx:344-353).
- `sd_r <= rxd_s` at strobes (rx:365-366). sd_nrzi: reset 0, forced 1 every cycle while !rx_active, else at strobes
  `!(rxd_s ^ sd_r)` (rx:368-377): NRZI decode, no transition = 1.
- `shift_en <= synced_d | rx_active` at strobes (rx:408-409).
- one_cnt (3 bits): reset 0, cleared every cycle while !shift_en; at strobes 0 if `!sd_nrzi || drop_bit` else +1
  (rx:384-397). `drop_bit = one_cnt==6` (rx:399).
- `hold_reg <= {sd_nrzi, hold_reg[7:1]}` at strobes when shift_en && !drop_bit (rx:411-413), LSB first. DataIn_o = hold_reg
  (rx:138), no reset.
- bit_cnt (3 bits): reset 0, cleared every cycle while !shift_en, +1 at strobes when !drop_bit (rx:420-429).
- rx_valid1: reset 0; set at strobe && !drop_bit && bit_cnt==7; cleared at the next strobe with !drop_bit (rx:431-440).
  `rx_valid <= !drop_bit & rx_valid1 & fs_ce` (rx:442) = RxValid_o, 1-cycle pulse.
- rx_valid_r: 1 from the cycle after rx_valid until the next strobe (rx:355-358).

Pipeline detail: the strobe that sets rx_active leaves sd_nrzi=1 (forced), so the next shift inserts the SYNC's final 1 into
hold_reg, bit_cnt and one_cnt. rx_valid1 therefore fires one bit early and rx_valid one strobe later, after the SYNC bit has
been shifted out: at RxValid, DataIn = the 8 newest unstuffed bits = the byte. The SYNC's final 1 counts toward stuffing,
which is what USB requires.

Timing (locked, 4-cycle bits) [e2, e4, e17]:
- **RxActive reads 1 from t0+33** (= t0+4*7+5; 6-bit SYNC: t0+25).
- **RxValid for byte k reads 1 for one cycle at t0+4*L_k+9**, L_k = wire index of the byte's last bit (stuffed bits counted).
  No stuffing: t0+69+32k. DataIn holds the byte in that cycle and the next 3, then keeps shifting.
- A stuffed bit is dropped (no shift, no bit_cnt++): each adds 4 cycles. 7 consecutive 1s -> bit-stuff error (section 7).
- **RxActive reads 0 from t0+4L+11** if SE0 starts at wire bit L+1 (L = last bit of last byte), **t0+4L+12** if exactly one
  extra bit (the host's trailing stuff bit, or a dribble bit) precedes SE0.
- After RxActive falls, hold_reg shifts once more (shift_en still 1 for that strobe); bit_cnt/one_cnt clear next cycle
  [e24: SETUP token, DataIn 0x10 held t0+133..136, shifted to 0x88 at t0+137, bit_cnt 0 from t0+138].
- Canonical SETUP(0,0) token (2D 00 10, 24 bits, no stuffing): RxActive 1 in t0+33..t0+134, RxValid at t0+69 (2D), t0+101
  (00), t0+133 (10); SE0 applied t0+128..t0+135, J t0+136..t0+139.

## 6. EOP detection and the stuck-RxActive state

- RxActive only clears (other than rst_i) on `se0 && rx_valid_r` (rx:353), i.e. filtered SE0 must be 1 in one of the 3 cycles
  after an RxValid pulse. With 4-cycle bits this means SE0 must start at wire bit L+1 or L+2. A 1-bit SE0, a 3-bit SE0 and an
  EOP with no J all terminate [e15]. An EOP SE0 of 1-3 cycles does not (RxActive sticks, no error at the SE0); 4 cycles does
  [e21].
- Measured [e4], token + n extra bits before SE0: n=0,1 clean; n=2..6 -> byte_err pulse and **RxActive stays 1**; n=7 -> byte_err,
  one extra RxValid (partial byte), then clean end; n=8 -> extra byte, clean.
- While stuck, the decoder keeps decoding rx_d at every strobe, through SE0 and idle J: idle J decodes as 1s, giving RxValid
  pulses (DataIn 0xFF / 0xFE-like) every 8 kept bits and a bit-stuff RxError every 7 bits [e4, e5]. The SYNC FSM is frozen,
  so following host packets are not recognized; their bits are decoded as data [e11]. pd only leaves a packet on !rx_active
  (pd:363-367, 378-380), so the packet decoder is stuck too [read].
- Also enters the stuck state: a SYNC followed by idle (no EOP) [e5], k stuff violations with k mod 8 in 2..7 (each drops one
  bit) [e4].
- Recovery [e12, 27 phases]: SE0 >= 32 cycles (rx_d=0 in SE0) or >= 40 cycles (rx_d held) always cleared it; 8-cycle SE0 cleared
  it in 9-10/27 phases; 4-cycle SE0 never [e11]. Any bus-reset SE0 clears it.

## 7. RxError sources (rx:137)

| source | condition | reads 1 at (locked) |
|---|---|---|
| sync_err | `!rx_active & sync_err_d` (rx:142) | t0+4m+5, m = bad SYNC bit [e5] |
| bit_stuff_err | `drop_bit & sd_nrzi & fs_ce & !se0 & rx_active` (rx:401) | t0+4m+9, m = wire index of the 7th consecutive 1 [e4] |
| byte_err | `se0 & !se0_r & (bit_cnt in 2..7) & rx_active` (rx:444-446) | t0+4b+4, b = first SE0 bit [e4] |

All are 1-cycle pulses from flops without reset. None ends reception. On a stuff error the offending bit is dropped and
one_cnt restarts, so every later byte is misaligned by one bit. sync_err happens only while RxActive=0; pd's IDLE state does
not look at rx_err (pd:338).

## 8. usb_rst (phy:159-176)

- rst_cnt (5 bits): sync reset 0; cleared in any cycle LineState != 00; +1 at each strobe while LineState == 00 and !usb_rst
  (phy:169-173). `usb_rst <= (rst_cnt == 5'h1f)` every cycle, **no reset** (phy:175-176).
- So usb_rst rises 1 cycle after the 31st strobe counted during an unbroken SE0, stays high while SE0 lasts (counting stops at
  31), and **reads 0 four cycles after the first non-SE0 cycle applied** [e3, every case].
- Formula: s = first SE0 cycle, f1 = first cycle >= s+2 where fs_ce reads 1 (strobes every 4 thereafter). usb_rst reads 1 at
  f1+122; minimum SE0 length f1-s+119 cycles. Measured [e20]: minimum SE0 120..124 cycles depending on phase and rx_d
  convention, rise at min+3. SE0 <= 119 cycles never triggered, >= 124 always did, with rx_d constant inside the SE0 (an rx_d
  change exactly at SE0 start was included). rx_d edges inside the SE0 re-time the DPLL; edges landing in DPLL state 1 or 2
  shorten strobe periods to 3 cycles and would make usb_rst come earlier [read].
- Because LineState is unfiltered, one non-SE0 cycle on the pins restarts the count [read, phy:171]. A 1-cycle SE0 glitch can add
  at most one count, then the next cycle clears it.
- usb_rst reads X in cycles 0 and 1 (before and right after the first edge), 0 from cycle 2 [e18]. Not reset by rst_i, so a reset pulse during a bus
  reset leaves usb_rst=1 for one more cycle, then the count restarts [read].
- 31 strobes = 2.58 us at 12 Mbit/s, matching the comment "at least 2.5uS" (phy:161).

## 9. Transmit path (tx)

### 9.1 TX FSM (tx:98-103, 407-459), state reset IDLE

| state | condition | next | combinational outputs |
|---|---|---|---|
| IDLE 0 | TxValid_i | SOP | ld_sop_d |
| SOP 1 | sft_done_e | DATA | tx_ready_d, ld_data_d |
| DATA 2 | sft_done_e && data_done | DATA | tx_ready_d, ld_data_d |
| DATA 2 | sft_done_e && !data_done | EOP1 | ld_eop_d |
| EOP1 3 | eop_done | EOP2 | |
| EOP2 4 | !eop_done && fs_ce | WAIT | |
| WAIT 5 | fs_ce | IDLE | |

States 6, 7 unused; the case has no default (Verilator CASEINCOMPLETE at tx:424), unreachable from reset.

### 9.2 Datapath

- `TxReady_o <= tx_ready_d & TxValid_i` (tx:143-149), reset 0. `ld_data <= ld_data_d` (tx:151, no reset).
- hold_reg: `8'h80` on ld_sop_d (the SYNC byte, sent LSB first = 00000001), DataOut_i on ld_data (tx:234-237);
  `hold_reg_d <= hold_reg` (tx:239). No reset.
- tx_ip: set by ld_sop_d, cleared by eop_done (tx:158-167). `tx_ip_sync <= tx_ip` at strobes (tx:169-176).
- data_done: set when `TxValid_i && !tx_ip`, cleared when !TxValid_i (tx:182-191). TxValid_i low for even one cycle ends the
  packet at the next byte boundary.
- bit_cnt: cleared while !tx_ip_sync, +1 at strobes when !stuff (tx:198-207). `sd_raw_o <= hold_reg_d[bit_cnt]` EVERY cycle,
  0 while !tx_ip_sync (tx:211-223). `sft_done <= !stuff & bit_cnt==7` (tx:225-226), `sft_done_e` = its rising edge (tx:231).
- one_cnt: cleared while !tx_ip_sync; at strobes 0 if `!sd_raw_o || stuff`, else +1 (tx:246-259); `stuff = one_cnt==6` (tx:261).
- `sd_bs_o` at strobes: 0 if !tx_ip_sync, 0 if stuff (the stuffed zero; bit_cnt holds so the raw bit goes next), else sd_raw_o
  (tx:263-270).
- sd_nrzi_o: reset 1; forced 1 while `!tx_ip_sync || !txoe_r1`; at strobes holds if sd_bs_o else toggles (tx:277-286).
- EOP chain: append_eop set by ld_eop_d, cleared by sync2 (tx:293-302); sync1, sync2, sync3, sync4 at strobes (tx:304-339);
  `eop_done = sync3` (tx:341), forced 2 strobes wide by `sync3 & !sync4`.
- `txoe_r1 <= tx_ip_sync`, `txoe_r2 <= txoe_r1`, `txoe <= !(txoe_r1|txoe_r2)` at strobes (tx:348-373), resets 0, 0, 1.
- Output flops at strobes (tx:380-400), resets txdp=1, txdn=0:
  - phy_tx_mode=1 (VPO/VMO): `txdp = !sync3 & nrzi`, `txdn = !sync3 & !nrzi` -> J=10, K=01, SE0=00.
  - phy_tx_mode=0 (VO/FSE0): `txdp = nrzi`, `txdn = sync3` -> (txdp,txdn) J=(1,0), K=(0,0), SE0=(nrzi,1) (txdp in SE0: 9.4).

Invariants over ~16k cycles with TX [e7, e8, e14]: tx_dp/tx_dn/tx_oe change only in the cycle after a strobe, and tx_oe=1
implies (tx_dp, tx_dn) = (1, 0) in both modes. phy_tx_mode changes are invisible while tx_oe=1 [read, tx:385-400 with nrzi
forced 1 and sync3=0]. Lock is off from the cycle after tx_oe falls, so after the first few TX bits the strobe period is
exactly 4 until tx_oe rises. Before that lock is still on: an off-grid rx_d edge (filtered `change` up to the cycle tx_oe
falls) re-times the strobe, so the lead J or the next bit can last 3 or 5 cycles; bytes stay correct because the first byte
boundary is 8 bits later [e23: 9 ACKs under random rx_d, all decoded correctly, bit lengths 3/4/5].

### 9.3 Exact TX timeline [e6, e7, e10]

T = first cycle TxValid_i reads 1 (FSM in IDLE). tx_ip reads 1 at T+1. f0 = first cycle >= T+1 in which fs_ce reads 1
(f0-T in 1..4, set by the DPLL phase). B = number of bits actually sent after SYNC (8 per byte + stuffed bits sent).
Valid when no rx_d edge re-times the DPLL after f0, i.e. no off-grid rx_d pin edge in cycles T-3 .. f0+6 (pin edge -> filtered
`change` 3 cycles later; lock off from f0+10). A protocol-respecting host (idle J after its EOP, with or without echo) never
does this. Checked on 22 + 5 packets at all 4 values of f0-T: tx_oe at f0+9 and first TxReady at f0+31 every time [e7, e8].
With random rx_d edges in that window: f0-T up to 5, tx_oe at f0+8..10, first TxReady f0+29..32 [e23].
- tx_oe reads 0 from **f0+9**; the line is J for one bit (f0+9..f0+12).
- SYNC bit j (K J K J K J K K) from f0+13+4j.
- payload bit i (i = 0..B-1) from f0+45+4i.
- SE0 from f0+45+4B for 8 cycles; J from f0+53+4B for 4 cycles.
- tx_oe reads 1 from **f0+57+4B**; FSM is IDLE in the same cycle. Handshake packet: B=8, tx_oe low for 80 cycles.
- TxReady 1-cycle pulses: first at **f0+31** (DataOut_i is copied into hold_reg at the end of that cycle). Each later TxReady is
  10 cycles before the wire bit carrying bit 7 of the previous byte begins (also true with stuffing; e10 spacing 32 + 4 per
  stuffed bit). EOP is decided at the byte boundary after TxValid_i has dropped.
- Full core (informational, timing owned by pe/pa): TxValid stays high through the whole packet and drops the cycle after the
  last TxReady [e10]. Observed turnaround: ACK to a SETUP's DATA0, tx_oe fell 9 cycles after the host EOP's J bit ended [e9];
  DATA to an IN on ep1, 13 cycles [e10].
- TX never looks at RX. A reset (rst_i) mid-packet forces tx_oe=1, txdp=1, txdn=0 at the next edge [read, tx:353-400].

### 9.4 TX quirks [verified]

- **Trailing stuff bit omitted.** If the last data bit completes six 1s, the stuff 0 is generated one strobe later but sync3
  turns that bit time into SE0 (tx:270, 341, 387-400). Sent without the final stuff bit: [C3 FC], [C3 FD], [4B FF FF FF],
  [... FD]; all other stuffing (inside bytes, across byte boundaries, 0xFF runs, 6 ones before a 0) correct [e7]. USB requires
  the stuff bit even before EOP. This core's own RX accepts such packets without error [e17]. Frequency for DATA packets with
  random payloads: 0.7-0.8% for payload lengths 1, 8, 64 (20k payloads each), never for zero-length (CRC 0000) [e21].
- **Mode 0 EOP.** During the first SE0 bit tx_dp = the NRZI level after one more encoded bit: the omitted stuff 0 (toggle) if
  the run was 6, else bit 0 of the LAST byte re-read from hold_reg_d (bit_cnt wrapped to 0). During the second SE0 bit tx_dp=1.
  tx_dn=1 for both. [e8: D2 -> 1,1; C3 F8 -> 0,1; C3 7C -> 0,1; C3 00 -> 1,1; C3 FC -> 1,1]

### 9.5 RX/TX interaction

- RX ignores the line from the cycle after tx_oe falls through the cycle tx_oe rises (rx_en = tx_oe delayed one cycle; lock_en
  and the SYNC FSM's rx_en terms). LineState/usb_rst and se0 still see it.
- Echoing the device's own transmission onto rx_dp/rx_dn/rx_d (same-cycle, bus level; mode 0: tx_dn=1 -> SE0, else tx_dp)
  changed **no top-level output** of the golden core in both modes [e14: 2126 cycles, ACK + 11-byte DATA0 + host ACK].
- A host SYNC starting up to 8 cycles before tx_oe rises is still received (6-bit path); starting 12+ cycles before is lost and
  the receiver re-syncs inside the packet [e19].

## 10. Counters

| counter | width | reset | clear | increment |
|---|---|---|---|---|
| rst_cnt (phy:103, 169-173) | 5 | 0 (rst_i) | LineState != 00 | strobe && !usb_rst; holds at 31 |
| rx bit_cnt (rx:109, 425-429) | 3 | 0 | !shift_en (every cycle) | strobe && !drop_bit, wraps |
| rx one_cnt (rx:116, 389-397) | 3 | 0 | !shift_en; strobe with !sd_nrzi or drop_bit | strobe && sd_nrzi, max 6 |
| tx bit_cnt (tx:113, 203-207) | 3 | 0 | !tx_ip_sync | strobe && !stuff, wraps |
| tx one_cnt (tx:125, 251-259) | 3 | 0 | !tx_ip_sync; strobe with !sd_raw_o or stuff | strobe && sd_raw_o, max 6 |
| dpll_state (rx:118, 205) | 2 | 1 | | section 3.1 |

## 11. Registers without reset, X timeline, simulation-order notes

No reset: phy usb_rst (175-176). rx: rx_en (141), sync_err (142), rxd_s0/s1/s (154-159), rxdp_s0/s1/s_r/s (161-164),
rxdn_s0/s1/s_r/s (166-169), se0_s (175), rxd_r (194), fs_ce_r1/fs_ce_r2/fs_ce (233-235), rx_valid_r (355-358), sd_r (365-366),
bit_stuff_err (401), shift_en (408-409), hold_reg (411-413), rx_valid (442), se0_r (444), byte_err (446).
tx: ld_data (151), sd_raw_o (211-223, forced 0 while !tx_ip_sync), sft_done (225-226), sft_done_r (228-229), hold_reg (234-237),
hold_reg_d (239).

Measured X timeline with J driven from cycle 0 and rst_i low for n cycles [e1, e18]: tx_dp/tx_dn/tx_oe X only in cycle 0;
usb_rst X in cycles 0-1; fs_ce X in 0-3; RxValid/RxError/rx_en X in cycles 0-1; shift_en and se0_s X in cycles 0-4; DataIn X
until the first received bits are shifted (first packet); tx hold_reg/hold_reg_d X until the first transmission (harmless).

Simulation-order and X-semantics notes:
- Combinational `always @(...)` blocks (rx:208, 260; tx:415) do not run at time 0 until an input changes; without a reset the
  PHY stays X forever. Sensitivity lists are complete.
- Icarus `if (X)` takes the else branch: in the cycle after the first strobe after reset, rx bit_cnt and one_cnt read 1 because
  shift_en was still X (e1 cycle 5). Internal only, never observable [e1]. A 2-state simulator would differ here, also invisibly.
- No races with the link: PHY flops update at the edge, link flops at edge+1ns (`<= #1`), and each samples the other at the next
  edge. Needs a clock period > 1 ns (fine).
- Inputs must not change at the rising edge (2-flop synchronizers would race with the testbench); the harness drives them after
  the falling edge (dt:107, 156).
- With a 1-cycle initial rst_i pulse, usb_rst is still X when rst_i rises, so `rst_local = rst_i & ~usb_rst` is X for one cycle
  [read, core:345]. Use >= 4 reset cycles.

## 12. Quirks and likely bugs (summary)

1. TX drops the stuff bit that should follow a final run of six 1s (9.4). [verified e7]
2. RxActive clears only if SE0 overlaps a 3-cycle window after an RxValid; otherwise RxActive sticks, the line is decoded as
   0xFF data with stuff errors, and later packets are ignored until a long SE0 (6). [verified e4, e11, e12]
3. SYNC ending K J K J K J K J (last bit wrong) is dropped silently: K4 never raises sync_err (rx:331-335). [verified e5]
4. rx_dp/rx_dn filter passes 1-cycle low pulses; a 1-cycle K glitch looks like a 1-cycle SE0 that can end a packet (if it hits
   the window) or freeze the SYNC FSM for a bit. [verified e16]
5. Bit-stuff errors and byte errors do not end reception; a stuff error shifts all later bytes by one bit. [verified e4]
6. TX bit timing and usb_rst timing come from the RX DPLL; any off-grid rx_d edge while lock is on re-times them. [verified e3,
   e9, e10, e20, e23]
7. usb_rst and many datapath flops have no reset (11). [verified e1, e18]
8. K4 sets synced_d without checking rx_en (rx:333), so shift_en can pulse during a device transmission; no visible effect. [read]
9. LineState is unfiltered and not used by the core except for usb_rst; one glitch cycle restarts the reset count. [read]
10. PHY is not reset by usb_rst; a device transmission in progress when usb_rst rises would end at the next byte boundary when
    rst_local clears TxValid. [read, not simulated: needs a host SE0 during device TX]
11. TX FSM case not full (states 6, 7). [read, lint]
12. sd_raw_o reads hold_reg_d in the same edge hold_reg_d reloads, so TX bytes are only correct with a 4-cycle strobe at byte
    boundaries; safe only because locking is off while tx_oe is low. [read]

## 13. Host model: exact waveform for rx_dp / rx_dn / rx_d

- 4 cycles per bit, values change only at bit boundaries, applied after the falling edge (the harness already does this).
  Optional drift mode: at most one 3- or 5-cycle bit per 8 bits (tolerated, 3.3).
- Idle = J (1, 0, 1) **from cycle 0**. The harness starts every input at 0 (dt:105), which is SE0, which causes a bus reset
  about 125 cycles later unless the driver overrides it.
- Packet = NRZI(stuff(SYNC + payload)) then EOP:
  - SYNC bits 0,0,0,0,0,0,0,1 -> K J K J K J K K starting from J.
  - Payload bits LSB first: PID byte = pid | (~pid << 4); token: addr[6:0] LSB first, endp[3:0] LSB first, CRC5; data packet:
    bytes, CRC16.
  - Stuff a 0 after every six consecutive 1s counted from the SYNC's final 1, including after the very last CRC bit.
  - NRZI from J: 0 toggles, 1 holds.
  - EOP: SE0 (0, 0, rx_d per convention) for 8 cycles, J for 4 cycles, then idle J.
  - CRC5: init 0x1F, poly 0x05, shift in the 11 bits in wire order, invert, send register bit 4 first. CRC16: init 0xFFFF,
    poly 0x8005, invert, send bit 15 first. Checked: SETUP(0,0) = 2D 00 10; DATA0 80 06 00 01 00 00 40 00 -> CRC bytes DD 94;
    zero-length -> 00 00.

```python
def crc5(bits):            # bits = 11 field bits in wire order
    c = 0x1F
    for b in bits:
        fb = ((c >> 4) & 1) ^ b; c = (c << 1) & 0x1F
        if fb: c ^= 0x05
    c ^= 0x1F
    return [(c >> (4 - i)) & 1 for i in range(5)]
def crc16(bits):           # bits = payload bits in wire order
    c = 0xFFFF
    for b in bits:
        fb = ((c >> 15) & 1) ^ b; c = (c << 1) & 0xFFFF
        if fb: c ^= 0x8005
    c ^= 0xFFFF
    return [(c >> (15 - i)) & 1 for i in range(16)]
def stuff(bits):           # apply to SYNC + payload
    out, ones = [], 0
    for b in bits:
        out.append(b); ones = ones + 1 if b else 0
        if ones == 6: out.append(0); ones = 0
    return out
def nrzi(bits, lvl="J"):
    out = []
    for b in bits:
        if b == 0: lvl = "K" if lvl == "J" else "J"
        out.append(lvl)
    return out
# levels = nrzi(stuff([0]*7 + [1] + payload_bits)) + ["SE0", "SE0", "J"]; each level held 4 cycles
```

- rx_d during SE0: pick per run (0 = follow rx_dp, hold last, or 1). It changes DPLL phase, so usb_rst timing and stuck-state
  recovery differ; vary it across runs for coverage.
- Bus reset: measured threshold 120-124 cycles with rx_d constant inside the SE0 (8). Use >= 132 cycles for a bus reset and
  <= 110 for any SE0 that must not reset; keep rx_d constant inside long SE0s or the threshold moves.
- Resync SE0 (clears a stuck RxActive without a bus reset): 48 to 100 cycles.
- While golden tx_oe = 0: do not drive anything new. Either hold J or (recommended) echo the device's bus level: it is invisible
  to the golden core [e14] and is the only way mutants of the rx_en / lock_en gating can be killed.
- Next host packet may start once tx_oe reads 1 (immediately is fine; USB wants >= 2 bits). Host ACK after device data and
  DATA after SETUP/OUT must arrive within the core's timeouts (USBF_RX_ACK_TO_VAL_FS and USBF_TX_DATA_TO_VAL_FS = 200,
  defs:136, 144; exact semantics belong to the pe notes).
- Back-to-back host packets need no gap: zero extra idle bits after the EOP's J, and even SE0 directly followed by the next
  SYNC, were received [e15].

### 13.1 Harness integration

- Needs a new bus-style driver that emits rx_d/rx_dp/rx_dn every cycle and takes golden outputs as feedback (dt:138 passes
  them when the driver has `wants_feedback`), to wait on tx_oe, echo, and time the host ACK.
- Reset: rst_i is active low; >= 4 cycles; start traffic >= 10 cycles after release (fs_ce, shift_en, se0_s defined by cycle 5).
  Random mid-run 1-2 cycle resets (dt:122) are deterministic: they reset PHY state but not filters, hold_reg or the strobe
  pipeline, and re-phase the DPLL; a reset during device TX cuts the packet [read, tx:353-400].
- phy_tx_mode: constant per run, random across runs (both modes must be covered).

### 13.2 Deliberate errors and what they do (all measured)

| injection | PHY effect |
|---|---|
| SYNC bit m flipped, m=1..6 | sync_err at t0+4m+5, packet lost, possible false sync inside data [e5] |
| SYNC bit 0 flipped / first KJ missing | accepted via 6-bit path [e5] |
| SYNC bit 7 flipped | silently lost, no error [e5] |
| 7 ones (host skips a stuff bit) | bit-stuff error at t0+4m+9, one bit dropped, later bytes shifted; EOP then misaligned [e4] |
| 1 extra (dribble) bit before SE0 | no error, RxActive falls 1 cycle later [e4] |
| 2..6 extra bits / truncated last byte | byte_err, RxActive stuck [e4] |
| no EOP (SYNC or packet then idle) | RxActive stuck [e5] |
| SE0 of 1-3 cycles as EOP | RxActive stuck, no error at the SE0 [e21] |
| SE0 >= 40 cycles | clears stuck state [e12] |
| SE0 >= 124 cycles, rx_d constant inside | usb_rst [e20] |
| 1-cycle glitches | rx_d: none; rx_dp low / K: 1-cycle se0; rx_dn high: LineState only [e16] |
| rx_d inconsistent with dp/dn | data follows rx_d only; dp/dn only frame the packet [read] |
| bit-length drift / jitter | ok up to one 3/5-cycle bit per 4 bits; fails at 11% or random jitter [e13] |
| host drives during device TX | ignored by RX while tx_oe low, device packet unchanged [e19]; rx_d edges from TxValid until 1 cycle after tx_oe falls re-time the TX strobe (lead J 3 or 5 cycles), bytes intact [e23] |

## 14. Stimulus needed to reach each PHY behavior

| behavior | stimulus |
|---|---|
| DPLL all 4 lock paths | idle gaps that are not multiples of 4 before packets; drift mode; rx_d edges inside SE0 |
| SYNC FSM every arc | good 8-bit and 6-bit SYNCs, each SYNC bit corrupted, SE0 inside SYNC, K4+J |
| unstuffing | payloads with runs of 6 and 7+ ones (0xFF, 0x7F, 0x3F, 0xFC) incl. across bytes and before EOP |
| RxActive window | EOP at L+1, L+2 (dribble / trailing stuff), L+3 and later |
| errors | 13.2 table |
| stuck state + recovery | misaligned EOP, then SE0 of 8..100 cycles at varied phases |
| usb_rst threshold | SE0 lengths swept 110..135 cycles at all 4 phases and rx_d conventions; J glitch inside a long SE0 |
| TX stuffing, mode 0/1 | IN data with 0xFF runs and long packets (app side: epN_din/epN_empty), both phy_tx_mode values |
| TX trailing-stuff quirk | search payloads whose stuffed bitstream (SYNC+PID+data+CRC16) ends with a stuff bit; use them as IN data |
| TX handshakes | SETUP/OUT/IN traffic that yields ACK, NAK, STALL |
| rx_en gating | echo of device TX on rx pins |

## 15. Why this is hard to spec and to drive

- The internal DPLL phase is state that every observable timing depends on (tx_* transition cycles, usb_rst rise cycle), and it is
  moved by rx_d edges at any time tx_oe was high, including inside SE0. A cycle-exact spec has to state the 4-state DPLL and the
  3-cycle strobe delay (3.1), the input filters (2), and the strobe behavior in reset (3.3).
- RX framing has hidden modal state: the 3-cycle EOP window turns small host timing errors into a long stuck state with periodic
  RxValid/RxError, and the SYNC FSM has a silent failure and a 6-bit shortcut.
- The TX path has two non-USB behaviors (dropped final stuff bit, mode-0 tx_dp during SE0) that a spec must state literally.
- The host generator must be bit-exact (NRZI, stuffing incl. the SYNC 1 and the final bit, CRC5/16), reactive to golden tx_oe,
  must echo to kill gating mutants, and must follow error injections with a resync SE0 or a bus reset or the rest of the run is
  wasted in the stuck state.

## 16. Not verified

- Behavior when usb_rst asserts during a device transmission (12 item 10).
- rst_local X with a 1-cycle initial reset (11, last bullet) is from reading core:345, not simulated.
- Payload contents of device data packets depend on the real generic_fifo_sc_a and the epN FIFO read timing; with my FIFO
  stand-ins the ep1 payload came out shifted by one byte (CRC was correct for what was sent). PHY encoding was correct in every
  case; FIFO semantics belong to other notes.
- Turnaround numbers in 9.3 are two examples, not bounds.
