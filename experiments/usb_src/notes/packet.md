# Packet layer: usb1_utmi_if, usb1_pd, usb1_pa, usb1_crc5, usb1_crc16 (and their interface to usb1_pl)

File shorthands (all under `experiments/usb_src/`):
`utmi` = usb1_funct/usb1_utmi_if.v, `pd` = usb1_funct/usb1_pd.v, `pa` = usb1_funct/usb1_pa.v,
`crc5` = usb1_funct/usb1_crc5.v, `crc16` = usb1_funct/usb1_crc16.v, `pl` = usb1_funct/usb1_pl.v,
`pe` = usb1_funct/usb1_pe.v, `idma` = usb1_funct/usb1_idma.v, `core` = usb1_funct/usb1_core.v,
`ctrl` = usb1_funct/usb1_ctrl.v, `defs` = usb1_funct/usb1_defines.v, `phy` = usb_phy/usb_phy.v,
`rxphy` = usb_phy/usb_rx_phy.v, `txphy` = usb_phy/usb_tx_phy.v.

## 0. Evidence tags, setup, cycle notation

- **[SIM]** = observed in simulation (Icarus 12.0 + cocotb 2.1.0, the `rtl-env` docker image, top = usb1_core).
  **[CODE]** = from reading RTL only, not simulated. Anything without a tag is a plain description of the code at the cited line.
- Sim setup: clk_i period 20 ns; a Python host drove rx_dp/rx_dn/rx_d on falling edges, exactly 4 clocks per bit;
  outputs sampled at ReadOnly right after the falling edge (the same convention as scripts/diff_test.py).
  `generic_fifo_sc_a` (EP0 FIFOs, core:479-515) is **not in the provided sources**; I used a behavioral stand-in
  (registered read address like OpenCores generic_dpram). Only EP0/control timing depends on that choice.
- Line encoding used: J = (rx_dp,rx_dn,rx_d) = (1,0,1); K = (0,1,0); SE0 = (0,0, rx_d held at its last J/K value). Idle = J.
- Cycle notation in timing tables (one cycle = one clk_i period, numbered like diff_test.py: inputs applied after a
  falling edge, outputs read in the same time step; a register that captures an input applied in cycle c is visible in cycle c+1):
  - `S` = first cycle of the first SYNC K on the pins. With an 8-bit SYNC, `P = S+32` = first cycle of the PID's first bit.
  - `E` = first cycle of the J that follows the host's 2-bit SE0 (SE0 occupies E-8..E-1).
    For an unstuffed packet of n bytes (PID included): `E = P + 32n + 8`. Each stuffed bit adds 4 cycles to everything after it.

## 1. Purpose and data flow

```
rx_dp/rx_dn/rx_d -> usb_rx_phy -> (DataIn,RxValid,RxActive,RxError) -> usb1_utmi_if (1-cycle regs) -> usb1_pd -> usb1_pl/pe/idma -> core FIFO ports
tx_dp/tx_dn/tx_oe <- usb_tx_phy <- (DataOut,TxValid / TxReady) <- usb1_utmi_if <- usb1_pa <- pe (handshakes) / idma (data bytes)
```

- `usb1_utmi_if`: registers the PHY's UTMI-like RX outputs by one clock, and holds/loads the TX byte and TxValid (utmi:115-144).
- `usb1_pd` ("Packet Disassembler"): latches the PID, decodes it, captures token bytes (address, endpoint, CRC5 or frame number),
  checks CRC5, streams DATA payload through a 3-byte delay line so the 2 CRC bytes are never output, checks CRC16, and
  raises rx_busy (pd:64-397).
- `usb1_pa` ("Packet Assembler"): sends handshakes (ACK/NAK/STALL) and DATA0/DATA1 packets with a CRC16 it computes
  on the fly (pa:60-331).
- `usb1_crc5`, `usb1_crc16`: purely combinational one-step parallel CRC equations (crc5:67-88, crc16:67-97).
- `usb1_pl` glues pd/pa/idma/pe together and derives a few control signals from pd outputs (section 7).

## 2. Ports and what drives them

### 2.1 usb1_utmi_if (utmi:61-92), instance `u0` in core:378-397

| Port | Dir | W | Connected to (driver -> load) |
|---|---|---|---|
| phy_clk | in | 1 | clk_i (core:379) |
| rst | in | 1 | rst_local (core:380). Active low. rst_local <= rst_i & ~usb_rst, registered, no reset of its own (core:344-345) |
| DataOut | out | 8 | -> usb_phy DataOut_i (core:381) -> txphy hold_reg when ld_data (txphy:234-237) |
| TxValid | out | 1 | -> usb_phy TxValid_i (core:382); also -> pl.tx_valid_out (core:411) -> pe.tx_valid (pl:374), used only by the rx_ack_to timer clear (pe:525-526) |
| TxReady | in | 1 | <- txphy TxReady_o (txphy:143-149) |
| RxValid/RxActive/RxError | in | 1 each | <- rxphy rx_valid, rx_active, sync_err\|bit_stuff_err\|byte_err (rxphy:135-137) |
| DataIn | in | 8 | <- rxphy hold_reg (rxphy:138, 408-413; hold_reg has no reset) |
| rx_data | out | 8 | -> pl.rx_data -> pd.rx_data (core:402, pl:283) |
| rx_valid, rx_err | out | 1 | -> pd (pl:284,286) |
| rx_active | out | 1 | -> pd (pl:285) and pe.rx_active (pl:375), the tx_data_to timer clear (pe:543) |
| tx_data, tx_valid, tx_valid_last, tx_first | in | 8,1,1,1 | <- pa (pl:320-324). pa.tx_valid also goes to idma.tx_valid (pl:339) |
| tx_ready | out | 1 | -> pa.tx_ready (pl:323) |

### 2.2 usb1_pd (pd:64-113), instance `u0` in pl:280-315

| Port | Dir | W | Driver / load |
|---|---|---|---|
| clk, rst | in | 1 | clk_i, rst_local |
| rx_data, rx_valid, rx_active, rx_err | in | 8,1,1,1 | utmi registered copies |
| pid_OUT, pid_IN, pid_SOF, pid_SETUP, pid_DATA0..2, pid_MDATA, pid_ACK, pid_PING | out | 1 | -> pe (pl:376-385); also pl: ACK/PING -> pid_bad (pl:216), SOF -> frame_no_we (pl:232), SETUP/IN/OUT -> ctrl_setup/in/out (pl:222-229) |
| pid_NACK, pid_STALL, pid_NYET, pid_PRE, pid_ERR, pid_SPLIT | out | 1 | -> pl.pid_bad only (pl:216-217). Functionally dead, see section 11 |
| pid_cks_err | out | 1 | -> pl.pid_cs_err -> core wire pid_cs_err (core:300, 420), never read. Dead |
| token_fadr | out | 7 | = token0[6:0] (pd:258) -> pl.fsel = (token_fadr == fa) (pl:269) |
| token_endp | out | 4 | = {token1[2:0], token0[7]} (pd:259) -> pl.ep_sel -> **top-level output ep_sel** (core:414) and every ep mux in core:522-622, pe (pl:397), idma (pl:347) |
| token_valid | out | 1 | -> pl (match_o, ctrl_*, frame_no_we), pe (pl:386), core wire (unused at top) |
| crc5_err | out | 1 | -> pl match_o (pl:219) and frame_no_we (pl:232); core wire crc5_err is unused (core:301) |
| frame_no | out | 11 | = {token1[2:0], token0} (pd:257) -> pl frame_no_r (pl:237-240) |
| rx_data_st | out | 8 | = d2 (pd:288) -> pl rx_data_st_d -> registered rx_data_st (pl:263-264) -> **top-level ep1..7_dout** (core:598-604) and EP0 OUT FIFO din (core:483) |
| rx_data_valid | out | 1 | = data_valid0 (pd:289) -> idma mwe_r / rx_cnt (idma:250-253, 293) |
| rx_data_done | out | 1 | = data_done (pd:290) -> idma rx_data_done_r (idma:263-264), pe OUT state and int_crc16_set (pe:582, 751) |
| crc16_err | out | 1 | -> pe (pe:582, 748). **Top-level crc16_err = rx_data_done & crc16_err** (pe:582, pl:116, core:416) |
| seq_err | out | 1 | -> pl.rx_seq_err (pl:165, 313), never read. Dead |
| rx_busy | out | 1 | -> pl.x_busy = tx_busy \| rx_busy (pl:213) -> **top-level usb_busy** (core:415) |

### 2.3 usb1_pa (pa:60-95), instance `u1` in pl:318-332

| Port | Dir | W | Driver / load |
|---|---|---|---|
| tx_data | out | 8 | comb mux (pa:181-195) -> utmi |
| tx_valid | out | 1 | = tx_valid_d from the FSM (pa:199) -> utmi, idma (ff_clr = !tx_valid idma:367; ep_empty_r idma:338-343) |
| tx_valid_last | out | 1 | = send_token \| last (pa:198) -> utmi |
| tx_first | out | 1 | = (send_token \| send_data) & !tx_first_r (pa:201-204) -> utmi |
| tx_ready | in | 1 | <- utmi tx_ready (TxReady delayed 1 clock) |
| send_token | in | 1 | <- pe send_token, a registered 1-cycle pulse (pe:256-257) |
| token_pid_sel | in | 2 | <- pe token_pid_sel, registered (pe:259-260); 0 ACK, 1 NAK, 2 STALL, 3 NYET (never selected by pe) |
| send_data | in | 1 | <- idma send_data, combinational (idma:353-354) |
| data_pid_sel | in | 2 | <- pe this_dpid (pe:448); only 0 (DATA0) and 1 (DATA1) are reachable for transmit [CODE, pe:406-445 with tr_fr_d=0 pe:327] |
| tx_data_st | in | 8 | <- idma 2-entry prefetch FIFO output tx_data_st_o (idma:375-383, usb1_fifo2:98) |
| rd_next | out | 1 | -> idma: siz_dec, send_data_r clear, mre, ff_re (idma:315, 350, 356, 365) |
| ep_empty | in | 1 | <- idma ep_empty_int = core's registered ep_empty when USB1_BF_ENABLE is off (idma:193; core:549-559) |

### 2.4 usb1_crc5 / usb1_crc16

- crc5 (crc5:67-88): `crc_in[4:0]`, `din[10:0]`, `crc_out[4:0]`. One instance, pd:238-251, with crc_in = 5'h1f and
  din = {fadr[0..6], endp[0..3]} (din[10] = first bit on the wire).
- crc16 (crc16:67-97): `crc_in[15:0]`, `din[7:0]`, `crc_out[15:0]`. Two instances: pd:305-309 (din = bit-reversed rx_data)
  and pa:224-230 (din = bit-reversed tx_data_st).

## 3. usb1_utmi_if behavior

- RX: rx_valid, rx_active, rx_err are RxValid/RxActive/RxError delayed one clock, async reset to 0 (utmi:115-125).
  rx_data = DataIn delayed one clock, **no reset** (utmi:127-128). [SIM] RxValid in cycle t gives rx_valid in t+1.
  [SIM] DataIn already holds the complete byte in the cycle RxValid is 1.
- TX:
  - `DataOut <= tx_data` whenever `TxReady | tx_first` (utmi:135-136), no reset.
  - `tx_ready <= TxReady` (utmi:138-139), no reset.
  - `TxValid <= tx_valid | tx_valid_last | (TxValid & !TxReady)` (utmi:141-144), async reset 0. Once set, TxValid stays
    high until a cycle where TxReady=1 and both tx_valid and tx_valid_last are 0.
  - Handshake with the PHY: TxReady is a 1-cycle pulse in the cycle in which the PHY also has ld_data=1, so at the end of
    that cycle the PHY copies the *current* DataOut into its shift register (txphy:148-151, 234-237) while utmi loads the
    *next* byte (the #1 delay makes the ordering explicit). So DataOut always runs one byte ahead, tx_first preloads the
    first byte (the PID), and pa (which only sees the delayed tx_ready) must present the byte for TxReady k+1 during the
    cycle of TxReady k. [SIM: every transmitted packet decoded correctly.]

## 4. usb1_pd behavior

### 4.1 PID register and decode
- `pid` (8 bits) loads rx_data when `pid_le_sm & rx_active & rx_valid` (pd:186-191). pid_le_sm = 1 only in IDLE (pd:337).
  Async reset value 8'hF0 (pd:189), which decodes as RES (no pid_* output true). [SIM: pid=240 after reset]
- Only `pid[3:0]` is decoded (pd:195-211). `pid_cks_err = (pid[3:0] != ~pid[7:4])` (pd:193) is never used:
  **packets with a wrong PID check nibble are processed normally.** [SIM: IN with PID byte 0x79 to a BULK IN endpoint
  was answered with DATA0 + data.]
- PID codes (defs:104-120): OUT 1, IN 9, SOF 5, SETUP D, DATA0 3, DATA1 B, DATA2 7, MDATA F, ACK 2, NAK A, STALL E,
  NYET 6, PRE and ERR both C, SPLIT 8, PING 4, RES 0.
- `pid_TOKEN = OUT|IN|SOF|SETUP|PING` (pd:213); `pid_DATA = DATA0|DATA1|DATA2|MDATA` (pd:214).
- The pid register is reloaded by the first byte received while pd is in IDLE, which includes a 3rd byte after a token
  (pd returns to IDLE after the 2nd token byte, before EOP) and garbage bytes from a stuck receiver. pid_* outputs are
  level signals used continuously by pe (e.g. in_token/out_token/setup_token update every cycle, pe:467-486).
  [SIM: IN token + extra byte 0xC3 -> token_valid for the IN, then pid became 0xC3 (DATA0).]
- The device's own transmissions are not received: the sync detector needs rx_en = txoe (phy:155, rxphy:141, 269-335,
  351), and txoe is 0 while transmitting. [SIM: pid never changed during device packets.]

### 4.2 State machine (pd:319-395), one-hot, async reset to IDLE

`next_state` defaults to `state`; all strobes default to 0 (pd:326-333). `full_case parallel_case`, no default branch.

| State | Code | Conditions (in priority order) and actions |
|---|---|---|
| IDLE | 4'b0001 | pid_le_sm=1. `rx_valid & rx_active` -> ACTIVE (that byte is the PID). rx_err is ignored here. |
| ACTIVE | 4'b0010 | 1) `pid_ACK & !rx_err`: pid_ack=1; if `!rx_active` -> IDLE. 2) `pid_TOKEN & rx_valid & rx_active & !rx_err`: token_le_1=1 -> TOKEN. 3) `pid_DATA & rx_valid & rx_active & !rx_err`: data_valid_d=1 -> DATA. 4) `!rx_active \| rx_err \| (rx_valid & !(pid_TOKEN\|pid_DATA))`: seq_err=!rx_err; if `!rx_active` -> IDLE. Else stay. |
| TOKEN | 4'b0100 | `rx_valid & rx_active & !rx_err`: token_le_2=1 -> IDLE. Else `!rx_active \| rx_err`: seq_err=!rx_err; if `!rx_active` -> IDLE. |
| DATA | 4'b1000 | `rx_valid & rx_active & !rx_err`: data_valid_d=1. `!rx_active \| rx_err`: data_done=1; if `!rx_active` -> IDLE. |

Consequences:
- rx_err never ends a packet inside pd (only !rx_active does): in ACTIVE/TOKEN the FSM just waits; in DATA every rx_err
  cycle produces a data_done pulse (see 4.4), which aborts the pe transaction but pd keeps receiving. [SIM: bit-stuff error inside a token's address byte, the token still completed (with crc5_err).]
- ACK: pid_ack is high in every ACTIVE cycle while pid_ACK & !rx_err, so token_valid is **2 cycles** for a legal ACK
  and stays high until rx_active falls if bytes follow the ACK PID. [SIM: 2 cycles; 34 cycles with one trailing byte]
- Handshake PIDs other than ACK (NAK/STALL/NYET/PRE/SPLIT/RES) and PID-only packets: only the pid register changes,
  then ACTIVE -> IDLE with a seq_err pulse (dead). [SIM for all six]
- Token missing its 2nd byte: token0 is updated (ep_sel[0] and token_fadr/fsel change) but no token_valid. [SIM]
- DATA PID with no following byte: ACTIVE error branch, no data_done, so **no crc16_err**. [CODE]
  DATA PID + 1 byte: DATA state, data_done at EOP with crc16_err=1. [SIM]

### 4.3 Token capture and CRC5 (pd:216-260)
- `token0 <= rx_data` on token_le_1, `token1 <= rx_data` on token_le_2 (pd:217-221). No reset.
- `token_valid_r1 <= token_le_2`; `token_valid_str1 <= token_valid_r1 | pid_ack`; `token_valid = token_valid_str1`
  (pd:223-232). So token_valid is 2 cycles after the 2nd token byte's rx_valid cycle, normally the same cycle as E. [SIM]
- `token_fadr = token0[6:0]`, `token_endp = {token1[2:0], token0[7]}`, `token_crc5 = token1[7:3]`,
  `frame_no = {token1[2:0], token0}` (pd:257-260).
- `crc5_err = token_valid & (crc5_out2 != token_crc5)` with `crc5_out2 = ~bitreverse(crc5_out)` (pd:236, 254-255).
  Only meaningful while token_valid=1. During an ACK's token_valid it compares stale token bytes (harmless, ACK is in pid_bad).
  [SIM: 60 random tokens (OUT/IN/SETUP/PING, random addr/endp, half with one flipped bit): crc5_err=1 exactly for the corrupted ones, in the token_valid cycle.]
- ep_sel is **not** address-filtered and changes in two steps: bit 0 when byte 1 arrives, bits 3:1 one byte (32 cycles)
  later; in between it shows {old token1[2:0], new token0[7]}. For SOF it shows frame_no[10:7]. CRC5-bad tokens update it too.
  [SIM: SOF 0x5A3 -> ep_sel 0xB; SOF 0x123 with bad CRC5 -> ep_sel 2]

### 4.4 DATA path and CRC16 check (pd:262-312)
- Delay line, shifted on every data_valid_d (every DATA byte after the PID, including both CRC bytes):
  `d0 <= rx_data; d1 <= d0; d2 <= d1` (pd:281-286), no reset. Output rx_data_st = d2 (pd:288).
- `rxv1` set on data_valid_d, `rxv2` set on `rxv1 & data_valid_d`, both cleared by data_done (pd:264-276, async reset).
  `data_valid0 <= rxv2 & data_valid_d` (pd:278-279). So rx_data_valid pulses for the 3rd..last strobes, i.e. one pulse
  per payload byte, and the 2 CRC bytes never come out (N payload bytes give exactly N pulses, N=0 gives none). [SIM N=0,1,2,3]
- A mid-packet rx_err makes data_done=1 for that cycle, which clears rxv1/rxv2: the next 2 bytes are swallowed by the
  delay line (never written), later bytes are written again. [SIM: bit-stuff violation in a 7-byte DATA0 -> FIFO got 4 or 6 shifted/garbled bytes]
- CRC16: `crc16_clr = rx_active & !rx_active_r` (pd:295-298) sets crc16_sum to 16'hFFFF on every rx_active rising edge;
  `crc16_sum <= crc16_out` on data_valid_d (pd:300-303). Both CRC bytes are folded in, and
  `crc16_err = data_done & (crc16_sum != 16'h800D)` (pd:312), the standard USB residual.
  [SIM: 40 random OUT DATA0 packets, lengths 0..64, half with one flipped bit after the PID: top-level crc16_err pulsed exactly for the corrupted ones.]
- `rx_busy_d` set by `rx_valid & (state==DATA)`, cleared when state != DATA (pd:175-180, async reset);
  `rx_busy <= rx_busy_d` (pd:182-183, no reset). The first byte after the PID arrives while still in ACTIVE, so rx_busy
  rises only after the 2nd byte after the PID. [SIM]

## 5. usb1_pa behavior

### 5.1 Handshakes (no FSM involved)
- `send_token_r` set by send_token, cleared by tx_ready (pa:155-160, async reset).
- `tx_data = token_pid` while `send_token | send_token_r` (pa:181-183); token_pid = {~code, code} from token_pid_sel
  (pa:163-169): ACK 0xD2, NAK 0x5A, STALL 0x1E, NYET 0x96.
- In the send_token cycle: tx_first=1 (DataOut <= PID) and tx_valid_last=1 (TxValid=1 next cycle). TxValid then holds
  until the first TxReady (end of SYNC), drops, and the PHY sends only the PID. [SIM]
- pe resets token_pid_sel to ACK every cycle (pe:617), so after the send_token cycle tx_data shows the ACK PID and utmi
  reloads DataOut with it at the TxReady edge. Harmless: the PHY already took the right PID. [CODE]

### 5.2 Data packet FSM (pa:254-329), one-hot, async reset to IDLE

| State | Code | Actions / transitions |
|---|---|---|
| IDLE | 4'b0001 | `zero_length & send_data`: tx_valid_d=1, dsel=1 (data PID) -> CRC1. Else `send_data`: tx_valid_d=1, dsel=1 -> DATA. |
| DATA | 4'b0010 | tx_valid_d=1; `rd_next = tx_ready & tx_valid_r`; if `!send_data & tx_ready & tx_valid_r`: dsel=1, crc_sel1=1 -> CRC1. |
| CRC1 | 4'b0100 | dsel=1, tx_valid_d=1; `tx_ready`: last=1, crc_sel2=1 -> CRC2; else crc_sel1=1. |
| CRC2 | 4'b1000 | dsel=1, crc_sel2=1, tx_valid_d=0; `tx_ready` -> IDLE; else last=1. |

- zero_length = ep_empty (pa:140). Byte muxes (pa:185-193): dsel=0 -> tx_data_st (prefetch FIFO head); dsel=1 ->
  data PID (no crc_sel), crc16_rev[15:8] (crc_sel1), crc16_rev[7:0] (crc_sel2). data PIDs (pa:171-177): DATA0 0xC3,
  DATA1 0x4B, DATA2 0x87, MDATA 0x0F.
- The last rd_next (the one that moves DATA -> CRC1) pops one extra prefetch entry; harmless because idma clears its
  2-entry FIFO when tx_valid drops (idma:367). [CODE]
- CRC16 generation (pa:207-247): `crc16_clr = send_data & !send_data_r` loads 16'hFFFF;
  `crc16_add <= !zero_length_r & ((send_data_r & !send_data_r2) | (rd_next & !crc_sel1))`; when crc16_add,
  `crc16 <= crc16_next(crc16, tx_data_st)`. The bytes added are the prefetch head 2 cycles after send_data rises, then
  the new head after every rd_next except the final one. `zero_length_r` captures ep_empty at crc16_clr and is cleared by
  `last` (pa:139-147); it keeps a ZLP's CRC at 0xFFFF, which inverts to 00 00.
  Output bytes: crc16_rev is bitwise NOT plus bit reversal of each byte (pa:232-247); on the wire this is the standard
  USB CRC16, low byte first. [SIM: 30 random IN packets of 1..64 bytes, all CRCs and payloads correct; ZLP = C3 00 00 / 4B 00 00]
- IN outcomes: BULK IN with empty FIFO -> zero-length DATA packet [SIM] (ISO IN takes the same pe path [CODE, pe:659-671]);
  INT IN with empty FIFO -> NAK (decision in pe:661) [SIM]; more than max-packet bytes available -> exactly max-packet
  bytes (size = epN_cfg[8:0]) [SIM: 70 available -> 64 sent]; 2 bytes present at the IN plus 2 pushed about 60 cycles
  after the token -> a 2-byte packet, the late bytes were not appended [SIM].

## 6. CRC modules and reference algorithms

Both modules are single-step parallel CRCs, verified only through pd/pa behavior [SIM]:
- CRC5: polynomial x^5+x^2+1, init 0x1F, over 11 bits sent LSB first (addr[6:0] then endp[3:0], or frame[10:0]), inverted.
- CRC16: polynomial x^16+x^15+x^2+1, init 0xFFFF, bytes sent LSB first, inverted, transmitted low byte first. Receive residual 0x800D.

Host-side reference (these matched the RTL in every [SIM] check):
```python
def crc5(v11):                       # v11 = addr | endp << 7, or the 11-bit frame number
    c = 0x1F
    for i in range(11):
        c = (c >> 1) ^ 0x14 if (c ^ (v11 >> i)) & 1 else c >> 1
    return ~c & 0x1F                 # token = [PID, v11 & 0xFF, (v11 >> 8) & 7 | crc5 << 3]

def crc16(data):
    c = 0xFFFF
    for b in data:
        for i in range(8):
            c = (c >> 1) ^ 0xA001 if (c ^ (b >> i)) & 1 else c >> 1
    return ~c & 0xFFFF               # append [crc & 0xFF, crc >> 8]
```
Known vectors [SIM]: SETUP addr 0 ep 0 = 2D 00 10; DATA0 GET_DESCRIPTOR = C3 80 06 00 01 00 00 40 00 DD 94;
SOF 0x5A3 = A5 A3 E5; device data [11 22 33] -> CRC bytes 86 8F; ZLP CRC 00 00.

## 7. Interface to the protocol layer (usb1_pl) and downstream effects

| Signal | Definition | Notes |
|---|---|---|
| pid_bad | ACK\|NACK\|STALL\|NYET\|PRE\|ERR\|SPLIT\|PING (pl:216-217) | Only ACK and PING can coincide with token_valid, the other terms are dead |
| match_o | `!pid_bad & token_valid & !crc5_err` (pl:219) | **Not address-qualified.** Any CRC-good OUT/IN/SETUP/SOF token, to any address, forces pe to IDLE (pe:601-605). pe qualifies with fsel only in match_r (pe:249-250) and abort (pe:512) |
| fsel | `token_fadr == fa` (pl:269) | fa = ctrl funct_adr (core:413), reset 0 |
| ctrl_setup / ctrl_in / ctrl_out | `<= token_valid & pid_X & (ep_sel==0)` (pl:222-229), no reset | **Not gated by fsel or crc5_err.** [SIM: SETUP with bad CRC5, and SETUP to address 9, both pulsed ctrl_setup; the ctrl FSM entered GET_HDR.] [CODE] ctrl_in from another device's IN can complete a pending SET_ADDRESS (ctrl:476-491) |
| frame_no_we | `token_valid & !crc5_err & pid_SOF` (pl:232) | frame_no_r (11 bit, async reset 0) loads 2 cycles after token_valid (pl:234-240). Observable only through a SYNCH_FRAME control read (ctrl:344). [SIM: SOF 0x3C5 then SYNCH_FRAME -> DATA1 C5 03] |
| sof_time, hms_cnt, hms_clk, clr_sof_time | pl:243-261 | Feed only frm_nat[11:0] (pl:251); core uses frm_nat[26:16] only (core:460). Dead. hms_cnt counts 0..23 (period 24 = USBF_HMS_DEL+2, defs:128) [SIM] |
| rx_data_st | `rx_data_st <= rx_data_st_d` (pl:263-264), **no #1, no reset** | = top ep1..7_dout (shared by all endpoints) |
| idma_we | `idma_we_d & fsel` (pl:272) | idma_we_d = mwe = rx_data_valid delayed 1 & !ep_full (idma:250-253). Not gated by pe state, PID sequence, CRC result, endpoint direction, or token type |
| x_busy | `tx_busy \| rx_busy` (pl:213) | = top usb_busy. tx_busy = send_data \| tx_dma_en_r \| tx_dma_en (idma:327) |

Downstream consequences that a spec must state (they are caused by the packet layer's lack of filtering) [SIM unless tagged]:
1. **FIFO writes are streamed and ungated.** Any DATA packet whose preceding token's address field equals fa is written,
   byte by byte, into the FIFO of ep_sel: after OUT/SETUP (normal), after IN (into an IN endpoint's we port: ep3_we pulsed),
   after SOF (fadr = frame[6:0], ep_sel = frame[10:7]: SOF 0x080 then DATA0 wrote ep1_we; SOF 0x000 then DATA0 wrote the EP0 OUT FIFO),
   after CRC5-bad tokens [CODE], with bad CRC16 (all bytes written, then crc16_err), and with a repeated DATA PID
   (data written and ACKed, toggle not advanced).
2. **Endpoint numbers 8..15 alias the previous endpoint.** core:522-596 case statements have no default, so cfg/ep_full
   hold (latch) and the ep_empty/tx_data_st registers hold, while epN_re/we decode to nothing. IN to ep 9 right after
   ep1 (BULK IN 64) produced a 64-byte DATA1 packet of one repeated stale byte with a valid CRC.
3. **Direction comes from epN_cfg, not the token PID** (pe:659-678): OUT token to an IN endpoint makes the device
   transmit a DATA packet; IN token to an OUT endpoint waits in OUT for 200 cycles (pe:543-552); SETUP to a non-control
   OUT endpoint is handled as OUT and ACKed.
4. crc16_err (top) and usb_busy (rx part) react to every DATA packet on the bus, any address. ep1..7_dout shifts on every
   received DATA byte (including CRC bytes and other devices' packets); between packets it shows stale CRC bytes.

## 8. Top-level-observable timing [SIM]

Conditions: 4 clocks/bit, 8-bit SYNC, 2-bit SE0, no stuffing (add 4 cycles per stuffed bit after the point where it
occurs), device address 0. Results were identical for all four host bit phases (DPLL lock), measured relative to S/P/E.

RX side:

| Event | Cycle |
|---|---|
| rxphy RxActive rises (internal) | P+1 (S+33) |
| rxphy RxValid for byte k (k=0 is PID) | P+37+32k |
| utmi rx_valid | P+38+32k |
| pd pid visible, state ACTIVE | P+39 |
| **ep_sel[0]** (token byte 1) | P+71 |
| **ep_sel[3:1]** (token byte 2) | P+103 |
| rxphy RxActive falls | E-1 (only if SE0 starts within 1 bit of a byte boundary, section 13.2) |
| pd token_valid (1 cycle) | P+104 = E for a 3-byte token. For an ACK packet: E and E+1 |
| pl ctrl_setup/ctrl_in/ctrl_out | token_valid+1 |
| pe leaves IDLE | token_valid+2 |
| pl frame_no_r updates (SOF, CRC5 good) | token_valid+2 |
| **usb_busy** rises (rx part) | P+104 (2 cycles after RxValid of the 2nd byte after PID). ZLP: E |
| **epN_we pulse + epN_dout = payload byte j** (j=1..N) | P+104+32j; the last one (j=N) is at E |
| pd rx_data_done, **crc16_err** (1-cycle pulse if bad) | E |
| **usb_busy** falls (rx part) | E+3 |

TX side (E = end of the host packet that triggers the response):

| Response | Timing |
|---|---|
| ACK/NAK/STALL (after OUT/SETUP DATA, or NAK after IN to empty INT ep) | TxValid E+3, **tx_oe low E+13**, J E+13..E+16, first SYNC K at **E+17**, PID E+49..E+80, SE0 E+81..E+88, J E+89..E+92, **tx_oe high E+93** |
| DATA packet (after IN) | TxValid E+4, **tx_oe low E+17**, SYNC at **E+21**, tx_oe high at E+17+4*(1+8+8(N+3)+stuff+3) |
| IN FIFO reads (epN_re 1-cycle pulses) | E+2 and E+3 (2-byte prefetch; only E+2 if 1 byte; none if empty), then byte k>=3 at E+40+32(k-3) |
| usb_busy during IN | from token_valid+1 until send_data falls |

Device bits are exactly 4 cycles (fs_ce free-runs because lock_en = rx_en = txoe = 0 while transmitting, rxphy:192).
Device packet framing on tx_dp/tx_dn (phy_tx_mode=1): 1 bit of J with tx_oe low, SYNC KJKJKJKK, NRZI data with
stuffing, 2 bits SE0, 1 bit J, then tx_oe high (txphy:371-400).

Host deadlines (pe, not my modules, but the generator needs them): ACK after an IN data packet must give token_valid
within about 200 cycles after TxValid falls (pe:525-535, defs:136); TxValid falls about 57 cycles before tx_oe returns
high, so the host ACK SYNC should start within about 70 cycles of tx_oe rising [SIM: 60 cycles OK; exact limit not pinned].
After OUT/SETUP, the DATA packet must raise rx_active within about 200 cycles of the token's rx_active falling (pe:543-552, defs:144) [CODE].
Minimum host gaps [SIM]: a host packet may start 0 cycles after tx_oe rises, and 0 idle bits after the previous host EOP's J bit.

## 9. Counters (my area and its pl interface)

pd, pa, utmi: no counters (only FSM and pipeline registers). pl: hms_cnt 5 bit, async reset 0, counts 0..23 then
clears (pl:254-261); sof_time 12 bit, no reset, cleared by clr_sof_time, +1 per hms_clk, wraps (pl:246-249); frame_no_r
11 bit, async reset 0. Related PHY counters (not mine): rx bit_cnt 3 bit, one_cnt 3 bit (stuff after six 1s),
usb_rst counter rst_cnt 5 bit (usb_rst after 32 bit-times of SE0, phy:164-176). pe timers: rx_ack_to_cnt, tx_data_to_cnt 8 bit, no reset.

## 10. Reset, X risk, and simulation-order notes

Reset: everything in my modules resets on rst_local (async, active low). rst_local is a registered `rst_i & ~usb_rst`
with no reset of its own (core:344-345): it asserts one cycle after rst_i falls, releases one cycle after rst_i rises,
and is also asserted by a USB bus reset (SE0 >= 32 bit times) [SIM: usb_rst rose ~125 cycles into a 40-bit SE0]. The PHY
uses rst_i directly and synchronously (USB_ASYNC_REST is not defined).

Registers without reset:

| Register | Where | Becomes defined |
|---|---|---|
| rx_data | utmi:127-128 | when the PHY hold_reg has shifted in real bits (first packet) |
| DataOut | utmi:135-136 | first tx_first |
| tx_ready | utmi:138-139 | 1 cycle |
| token0, token1 | pd:217-221 | first token byte 1 / byte 2 -> **top ep_sel is X (then partially X) until the first token completes** |
| token_valid_r1, token_valid_str1, token_valid_str2 | pd:223-230 | 1-2 cycles (FSM is IDLE in reset) |
| rx_busy | pd:182-183 | 1 cycle |
| d0, d1, d2 | pd:281-286 | 3rd data strobe of the first DATA packet -> **top ep1..7_dout X until then (a ZLP is not enough)** |
| data_valid0, rx_active_r | pd:278-279, 295-296 | 1 cycle |
| crc16_sum | pd:300-303 | first rx_active rising edge |
| tx_valid_r1, tx_valid_r, tx_first_r, send_data_r, send_data_r2, crc16_add, crc16 | pa:149-153, 201-202, 207-222 | 1-3 cycles; crc16 at the first send_data |
| ctrl_setup/in/out, frame_no_we_r, clr_sof_time, hms_clk, rx_data_st | pl:222-229, 234-235, 243-244, 260-264 | 1 cycle (rx_data_st follows d2) |
| sof_time | pl:246-249 | first CRC-good SOF (dead anyway) |

[SIM] Fresh simulator, rst_i low for 2 cycles: tx_dp/tx_dn/tx_oe = 1/0/1 from the first cycle; usb_busy, crc16_err,
usb_rst, v_set_*, dropped_frame, misaligned_frame, epN_we, epN_re are defined by the 3rd cycle; still X are ep_sel,
ep1..7_dout, wValue and wIndex. Note that diff_test.py runs its runs as several cocotb tests in **one** simulator, so these
non-reset registers carry over into later runs (they will not be X at the start of run 2). [SIM: sof_time carried over between two tests.]

Simulation-order notes:
- pl:264 `rx_data_st <= rx_data_st_d` has no #1 while its neighbors use #1. If outputs are sampled in the rising-edge
  time step after NBA updates, ep1..7_dout appears to change 1 ns before epN_we does. Sample at least 1 ns after the
  rising edge (diff_test.py samples after the falling edge, which is fine). Clock period must exceed 2 ns.
- The PHY has no #1 delays; the core does. Consistent under NBA semantics. [SIM]
- Combinational case blocks without default keep their old value on unmatched selects: pa:163-177 (only when the
  select is X at time 0) and core:522-533, 562-573 (ep_sel 8..15, see section 7 item 2). These are latches in simulation.
- One-hot FSMs with `full_case` and no default: a non-one-hot state value would freeze the FSM (next_state = state).
  Only reachable through X or a mutation.
- Compile order: usb1_pl.v has no `include and no `timescale but uses `USBF_HMS_DEL (pl:261) and #1 delays, so it
  must be compiled after usb1_defines.v. usb1_pl.v also uses the undeclared net int_upid_set (pl:402; implicit wire,
  breaks under `default_nettype none`). Icarus warns about 4'h00 constants (ctrl:229-247, core:606-622), harmless.

## 11. Dead or unobservable logic in my area (equivalent-mutant sites)

- pd: seq_err (whole output), token_valid_str2 (pd:229-230), pid_RES (pd:211), pid_cks_err (pd:193), and the outputs
  pid_NACK/STALL/NYET/PRE/ERR/SPLIT (they only feed pid_bad, and pid_bad only matters while token_valid=1, when the PID
  can only be a token or ACK) [CODE].
- pl: sof_time, clr_sof_time, hms_cnt, hms_clk, frm_nat bits other than [26:16]; core wires crc5_err, pid_cs_err, nse_err,
  rx_size, rx_done, int_to_set, int_seqerr_set are never read (core:296-309) [CODE].
- pa: token_pid_sel=3 (NYET) and data_pid_sel=2/3 (DATA2/MDATA) are never produced by pe [CODE].
- crc5_err outside the token_valid cycle (it is ANDed with token_valid).

## 12. Quirks and likely bugs (most important first)

1. Receiver stuck active after a misaligned EOP (rxphy:353-358). Section 13.2. [SIM]
2. ep_sel output reflects every token on the bus, two-step update, SOF frame bits, CRC-bad tokens. [SIM]
3. Streamed, ungated FIFO writes (section 7 item 1), including writes into IN endpoints and EP0 after SOF. [SIM]
4. Endpoint 8..15 aliasing (section 7 item 2). [SIM]
5. PID check nibble ignored. [SIM]
6. ctrl_setup/in/out not gated by address or CRC5. [SIM for ctrl_setup]
7. crc16_err can pulse several times per packet: once per RxError cycle while pd is in DATA, plus at EOP; a bit-stuff
   error mid-packet gave 2-3 pulses and aborted the transaction in pe. If the running CRC happened to equal 0x800D
   at an error cycle, pe would see rx_data_done without crc16_err and send an ACK mid-packet [CODE, not simulated].
8. Mid-packet rx_err restarts the 2-byte delay line: 2 bytes are silently not written. [SIM]
9. Repeated DATA PID (host retry) is written to the FIFO again and ACKed (duplicate data). [SIM]
10. Direction from cfg, not PID (section 7 item 3). [SIM]
11. ACK token_valid is 2 cycles, longer with trailing bytes; a byte following a token overwrites pid. [SIM]
12. generic_fifo_sc_a missing from the sources: usb1_core does not elaborate as provided.

## 13. Stimulus requirements

### 13.1 Host line driver
- Per bit: 4 clk_i cycles, change lines on the falling edge. J=(1,0,1), K=(0,1,0), SE0=(0,0, hold rx_d).
  rx_d must equal rx_dp outside SE0 (the PHY decodes data from rx_d, rxphy:154-159, 365-377, and J/K/SE0 from rx_dp/rx_dn).
- Drive J from cycle 0: diff_test.py starts every input at 0, and rx_dp=rx_dn=0 is SE0 (128 cycles of it is a bus reset).
- Packet = SYNC (KJKJKJKK from idle J) + bytes LSB first, NRZI (0 toggles, 1 holds), stuff a 0 after six 1s
  (a run cannot cross the SYNC/PID boundary at length 6, so counting the SYNC's last 1 or not gives the same result) +
  EOP (SE0, SE0, J). A 6-bit SYNC (KJKJKK) is also accepted [SIM].
- Never drive a host packet while tx_oe=0, and do not start one between the end of a packet that will be answered and
  the device's response (E..E+13 handshake, E..E+17 data): rx_en is still 1 there, so the reception would collide with the device's own transmit [CODE]. A host packet overlapping device tx is lost or garbled [SIM, by accident].

### 13.2 EOP alignment rule (biggest generator hazard)
rxphy drops RxActive only when SE0 is seen while rx_valid_r is high, i.e. within about one bit after a byte completes
(rxphy:353-358). [SIM, IN token to addr 0 ep 7] Extra 1-bits before SE0: 0-1 OK, 2-6 stuck, 7-8 OK (with the stuffed
bit the receiver again ends within one bit of a byte boundary). Extra 0-bits: 1 OK, 2-3 stuck.
SE0 1-3 bits early: 1 OK (the PHY decodes one phantom bit during SE0), 2-3 stuck. SE0 of 1 or 3 bits: OK.
When stuck: RxActive stays 1; the idle line decodes as 1s (RxError every 7 bits, RxValid about every 9-10 bits);
pd takes the first garbage byte as a PID (0xFF -> MDATA -> DATA state, writes to the FIFO if fsel, crc16_err pulses on every
RxError); following host packets are not SYNC-detected (rxphy:265) but shifted in with the old alignment. Recovery only when an SE0
overlaps an RxValid window; a 16-bit SE0 recovered every case I ran (it also produces data_done/crc16_err pulses);
32+ bits of SE0 is a bus reset. A token still produces token_valid before its bad EOP, so the device can respond to it.
A single bit-stuff violation drops one bit (rxphy:399, 412), which is the tolerated "1 bit early" case; two violations misalign the EOP.

### 13.3 Application FIFO models (core ports)
- IN endpoint (core reads): drive epN_empty (level) and epN_din. The core pops with 1-cycle epN_re pulses
  (`idma_re & ep_sel==N & !epN_empty`, core:607-613). **epN_din must follow generic_fifo_sc_a read timing**: after a pop
  in cycle c, epN_din still shows the popped byte in cycle c+1 and the next byte from c+2 (epN_din(c) = mem[rp(c-1)]);
  epN_empty may update in c+1. [SIM: with that model all packets were correct; with a zero-latency model the first byte was
  lost and a stale byte appended, CRC still valid over the wrong data.] Data must be in the FIFO when the IN token
  completes (empty is sampled through the registered ep_empty, core:549-559).
- OUT endpoint (core writes): 1-cycle epN_we pulses with the byte on epN_dout (shared bus) in the same cycle; capture
  at the end of that cycle. epN_full high suppresses that endpoint's epN_we (core:616-622) and gives NAK at packet end.
- epN_cfg is a constant: [13:12] type (00 INT, 01 ISO, 10 BULK), [11] CTRL, [10] OUT, [9] IN, [8:0] max packet size
  (defs:96-101, pe:238-247, pl:359). The driver must be reactive (it needs epN_re/epN_we/tx_oe each cycle).

### 13.4 Error injection catalogue (stimulus -> effect) [SIM unless tagged]
| Stimulus | Effect |
|---|---|
| Wrong PID check nibble | processed by low nibble only |
| Bad CRC5 | token_valid with crc5_err: no transaction, no frame capture; ep_sel, fsel, ctrl_* still update |
| Bad CRC16 | bytes already written; crc16_err pulse at E; no handshake (ISO: transaction dropped, pe:748) |
| Bit-stuff violation in token | RxError pulse, bit lost, usually crc5_err |
| Bit-stuff violation in DATA | immediate crc16_err pulse, pe abort, 2 bytes swallowed, later bytes written, extra pulses at EOP |
| Corrupt SYNC | RxError (sync_err) pulses only; packet ignored, pd unaffected |
| PID only / token missing byte / DATA PID + 1 byte | pid change only / token0 change, no token_valid / crc16_err at E |
| Extra byte after token / after ACK | pid overwritten / token_valid stretched |
| NAK, STALL, NYET, PRE, SPLIT, RES from host | pid change only |
| EOP misaligned by >= 2 bits | stuck receiver (13.2) |
| SE0 >= 32 bit times | usb_rst -> rst_local: pd/pa/utmi/pl reset [SIM: pid back to 0xF0, ep_sel unchanged]; ep_sel and epN_dout keep old values because token0/1 and d0-d2 have no reset [CODE] |
| Traffic to other addresses, SOF with varied frame numbers, endpoints 8-15 | exercises ep_sel, epN_dout, crc16_err, usb_busy, aliasing |

### 13.5 Reaching each behavior
- pd FSM: token (ACTIVE->TOKEN->IDLE), DATA with N=0,1,2,>=3 (delay line edges), ACK with and without trailing bytes, ACK
  with an RxError cycle, non-ACK handshakes, PID-only packets, token missing a byte, RxError in ACTIVE/TOKEN/DATA (use
  bit-stuff violations or byte_err from an early SE0), all 16 PID nibbles, good/bad check nibbles, good/bad CRC5/CRC16.
- pa: ACK (OUT/SETUP data accepted), NAK (INT IN empty, or OUT with epN_full=1), STALL (needs send_stall from ctrl:
  an unsupported standard request in a SETUP, then the next OUT/SETUP data handshake) [CODE], DATA0/DATA1 toggling (needs host ACKs),
  ZLP path (BULK/ISO IN with empty FIFO), N=1..max path, max-size cutoff (more data than epN_cfg[8:0]), underrun mid-packet,
  stuffing in transmitted data (bytes with runs of 1s, e.g. 0xFF), ISO IN (no ACK expected).
- pl interface: SOF with good/bad CRC5 then SYNCH_FRAME read (frame_no_r is otherwise invisible), SETUP/IN/OUT to ep0 of
  other addresses (ctrl_* side effects), DATA after IN/SOF/PING to own address (stray writes).
- Everything addressed to the device uses address 0 until a SET_ADDRESS control transfer completes, which needs the
  missing EP0 FIFO module.
