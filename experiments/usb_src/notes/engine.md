# Protocol engine: usb1_pl, usb1_pe, usb1_idma, usb1_fifo2

Area: transaction sequencing (SETUP/IN/OUT), address/endpoint matching, data toggle, handshake choice, host
timeouts, epN_cfg, endpoint FIFO ports, block frames, frame number, crc16_err, usb_busy, ep_sel.

Paths are relative to `experiments/usb_src/usb1_funct/` unless prefixed (`usb_phy/...`). Short names:
pl = usb1_pl.v, pe = usb1_pe.v, idma = usb1_idma.v, fifo2 = usb1_fifo2.v, core = usb1_core.v, pd = usb1_pd.v,
pa = usb1_pa.v, utmi = usb1_utmi_if.v, ctrl = usb1_ctrl.v, defs = usb1_defines.v.

Evidence tags:
- **[SIM]** reproduced in Icarus 12.0 (rtl-env docker image, `-g2012`) with a Verilog host model (NRZI, bit stuffing,
  CRC5/CRC16, EOP, error injection), per-endpoint IN/OUT FIFO models and a from-memory reconstruction of
  `generic_fifo_sc_a` (see Q1). Harness lives only in the session scratchpad (`.../scratchpad/engine_sim/`).
- **[RTL]** derived from the code, not separately simulated.

Build assumed: `USB1_BF_ENABLE` **not defined** (defs:71, commented out). 48 MHz, 4 clk per FS bit.
Cycle numbers in timing tables come from a host that drives exactly 4-clk bits changing at the clock negedge.
Pin-level latencies can shift by a few clocks with a different host bit phase (DPLL, PHY area).

Notation: **T** = the cycle in which `token_valid`=1 for a token (also the cycle utmi `rx_active` falls).
**S** = first cycle of the host's EOP SE0 on rx_dp/rx_dn. Measured: T = S+7, and `rx_data_done` = S+7 for DATA packets.

---

## 0. Findings that make a complete spec or a host generator hard (read first)

1. **OUT FIFO writes ignore the protocol engine.** Every payload byte of every DATA packet is written to the FIFO of
   `ep_sel` when the *last token-type packet's* address field equals the function address and the FIFO is not full
   (idma:250-253, pl:269-272, core:615-622). Not gated by PE state, direction, toggle, CRC, handshake, or max packet
   size. So: CRC-bad data is stored, duplicate (wrong-toggle) packets are stored again, data after an IN token goes to
   an IN endpoint's `we`, data after an SOF whose frame[6:0]==address goes to endpoint frame[10:7], data to an
   unconfigured endpoint is stored, OUT packets longer than max packet size are stored and ACKed. [SIM all]
2. **Handshake decision samples `ep_full` once, after the packet** (pe:797, state OUT2A). Exactly-full after the last
   byte gives NAK although every byte was stored (retry duplicates it; packet size == free space livelocks). Full at
   the start but drained mid-packet gives ACK with the early bytes silently dropped. [SIM]
3. **Direction is not checked for non-control endpoints.** Any OUT/SETUP/IN token to an IN endpoint starts an IN data
   phase (device transmits); any token to an OUT endpoint starts the OUT phase (pe:659-678). [SIM]
4. **Endpoints 8..15 alias**: core muxes have no case for 8..15 and hold the last value (core:522-596), including a
   transient `ep_sel` = {previous token1[2:0], new ENDP[0]} seen for ~32 clk mid-token. An IN to ep 9 can send 8 copies
   of a stale byte, an OUT to ep 9 can get NAK using ep3's config. [SIM]
5. **STALL is global and deferred.** `send_stall_r` (pe:587-594) is set by ctrl 4 cycles *after* the SETUP handshake
   was already decided, then consumed by the next OUT2A on *any* endpoint (the status OUT, the next SETUP, or a bulk OUT
   on ep2), or cleared by any NAK. Two unsupported SETUPs in a row: the second SETUP is STALLed. [SIM]
6. **Control endpoint desyncs on errors or foreign traffic.** `ctrl_setup/in/out` are not qualified by address or CRC5
   (pl:222-229) and the ep0 OUT FIFO receives any matching DATA packet, but ctrl consumes exactly 8 bytes per accepted
   SETUP. A corrupted or foreign-address control transfer leaves bytes in the ep0 FIFOs and every later request is
   answered with stale data until a bus reset. A foreign-address IN completes our pending SET_ADDRESS. [SIM]
7. **ep0 IN FIFO can underflow** (core:606 has no `!ep0_empty` gate, unlike core:607-613; idma uses a 1-cycle-old
   empty). Occupancy 1 with ep0_size >= 2 corrupts the ep0 FIFO pointers; later packets carry X in simulation. [SIM]
8. **Unacknowledged IN data is lost** (bytes are popped as sent; no rewind). Retry gets the next bytes with the same
   PID. [SIM]
9. **External FIFO contract is not FWFT**: `epN_din` must show the popped byte in the cycle *after* `epN_re`
   (generic_fifo_sc_a style). The generator's application model must be reactive (or recorded from a golden run). [RTL+SIM]
10. **Block frames are compiled out by default**: `dropped_frame`/`misaligned_frame` are constant 0 after the first
    clock and `epN_bf_en/epN_bf_size` are ignored (idma:224-233). If enabled: frame length is bf_size+1, partial IN
    frames transmit garbage/X, and core:575-596 assigns `ep_bf_en/ep_bf_size` with blocking `=` in a clocked block
    (simulation race). [SIM]
11. **Many outputs are X for a long time**: `ep_sel` until the first token-type packet, `epN_dout` until the first DATA
    packet with >=3 bytes after the PID (any address). No reset on these paths. [SIM]
12. **Bit-stuff errors / misaligned EOPs wedge the receiver** (PHY): following packets are taken as payload, written to
    the last selected FIFO, `crc16_err` pulses every ~28 clk, `usb_busy` stays high, device is deaf until a chance
    aligned SE0 or a bus reset. [SIM]
13. **generic_fifo_sc_a (ep0 FIFOs, core:479-515) is not in the sources.** Its exact behavior (registered read address,
    sync reset, flags, overflow/underflow, memory init) is part of observable ep0 behavior. The original
    `generic_dpram` uses a port named `do`, a SystemVerilog keyword rejected by `iverilog -g2012`. [SIM compile]

---

## 1. Purpose and structure

usb1_pl is the "SIE": it wires the packet decoder (pd, u0 pl:280-315), packet assembler (pa, u1 pl:318-332), internal
DMA (idma, u2 pl:335-367) and protocol engine (pe, u3 pl:370-408), and adds: function-address match `fsel`
(pl:269), write gating `idma_we` (pl:272), ep0 control pulses `ctrl_setup/in/out` (pl:222-229), SOF frame number
(pl:231-240), SOF time counter (pl:242-261), the registered OUT data bus `rx_data_st` (pl:263-264) and `x_busy`
(pl:213).

- pe decides per token: transmit data, NAK, receive data then ACK/NAK/STALL/nothing; keeps per-endpoint data toggles
  for endpoints 0..7; runs two host timeouts.
- idma moves bytes: OUT direction is a pure pipeline from pd to the endpoint FIFO write port; IN direction reads the
  endpoint FIFO into a 2-entry prefetch FIFO (usb1_fifo2) that pa drains, bounded by max packet size (csr[8:0]).
- fifo2 is that 2-entry prefetch buffer.

---

## 2. Top-level ports this area drives or consumes

| usb1_core port | Source / sink | Refs |
|---|---|---|
| `usb_busy` (out) | `x_busy = tx_busy \| rx_busy` | pl:213, core:415, idma:327, pd:175-183 |
| `ep_sel[3:0]` (out) | pd `token_endp = {token1[2:0], token0[7]}`, no reset | pd:259, pl:305, core:414 |
| `crc16_err` (out) | pe `int_crc16_set = rx_data_done & crc16_err` (combinational) | pe:582, pl:403, core:416 |
| `dropped_frame`, `misaligned_frame` (out) | idma; constant 0 unless `USB1_BF_ENABLE` | idma:219-231, core:430-431 |
| `ep1..ep7_dout[7:0]` (out) | all = `rx_data_st` (pl register of pd d2) | pl:263-264, core:598-604 |
| `ep1..ep7_we` (out) | `idma_we & (ep_sel==N) & !epN_full` | core:616-622, pl:272 |
| `ep1..ep7_re` (out) | `idma_re & (ep_sel==N) & !epN_empty` | core:607-613, idma:356-357 |
| `tx_dp/tx_dn/tx_oe` (out) | PHY; content decided by pe/pa/idma | |
| `ep1..ep7_cfg[13:0]` (in) | selected into `csr` by combinational latch-mux | core:522-533 |
| `ep1..ep7_din[7:0]` (in) | registered mux `tx_data_st` (IN data) | core:536-546 |
| `ep1..ep7_empty` (in) | registered mux `ep_empty` (to pe and idma) and live gate on `epN_re` | core:549-559, 607-613 |
| `ep1..ep7_full` (in) | combinational latch-mux `ep_full` and live gate on `epN_we` | core:562-573, 616-622 |
| `ep1..ep7_bf_en/bf_size` (in) | registered mux (blocking `=`), used only with BF | core:575-596 |

Note the naming: `epN_din` is data *into the core* from the IN FIFO and `epN_dout` is data *out of the core* to the
OUT FIFO. The comment at core:120-126 groups them the other way round.

pl outputs with **no top-level load** (unobservable): `token_valid`, `int_to_set`, `int_seqerr_set`, `pid_cs_err`,
`nse_err`, `crc5_err`, `rx_size`, `rx_done`, `frm_nat[31:27,15:0]` (core:296-309, 412-424). `frm_nat[26:16]` reaches
ctrl as `frame_no` (core:460) and is observable only through a SYNCH_FRAME request. pe `int_upid_set` is an implicit
net in pl (pl:402) with no load.

---

## 3. Module ports

### 3.1 usb1_pl (pl:65-142), instance u1 core:400-440

| Port | Dir | W | Driven by / goes to |
|---|---|---|---|
| clk | in | 1 | clk_i |
| rst | in | 1 | `rst_local` = registered `rst_i & ~usb_rst`, active low, no reset of its own (core:344-345). Follows rst_i 1 clk late; also asserted during USB bus reset |
| rx_data, rx_valid, rx_active, rx_err | in | 8,1,1,1 | utmi registered PHY outputs (utmi:115-128) |
| tx_data, tx_valid, tx_valid_last, tx_first | out | 8,1,1,1 | pa (pl:318-332) to utmi |
| tx_ready | in | 1 | utmi registered TxReady (utmi:138-139) |
| tx_valid_out | in | 1 | utmi `TxValid` (core:411); only used as pe `tx_valid` for the ACK timer (pl:374) |
| token_valid | out | 1 | pd; no load in core |
| fa | in | 7 | ctrl `funct_adr` (core:413, ctrl:488-491) |
| ep_sel | out | 4 | pd token_endp (pl:305) |
| x_busy | out | 1 | pl:213 |
| int_crc16_set, int_to_set, int_seqerr_set | out | 1 each | pe |
| frm_nat | out | 32 | `{4'h0,1'b0,frame_no_r,4'h0,sof_time}` (pl:251) |
| pid_cs_err, nse_err, crc5_err | out | 1 each | pd/pe, no load |
| rx_size, rx_done | out | 8,1 | idma rx_cnt / rx_done, no load |
| ctrl_setup, ctrl_in, ctrl_out | out | 1 each | pl:222-229, to ctrl |
| ep_bf_en, ep_bf_size | in | 1,7 | core:575-596 |
| dropped_frame, misaligned_frame | out | 1 each | idma |
| csr | in | 14 | core `cfg` (core:432, 522-533) |
| tx_data_st | in | 8 | core:536-546 |
| rx_data_st | out | 8 | pl:263-264 |
| idma_re, idma_we | out | 1 each | idma `mre`; `mwe & fsel` (pl:272) |
| ep_empty, ep_full | in | 1 each | core:549-559 (registered), core:562-573 (combinational) |
| send_stall | in | 1 | ctrl:468-469 |

### 3.2 usb1_pe (pe:60-138), instance u3 pl:370-408

| Port | Dir | W | Notes |
|---|---|---|---|
| clk, rst | in | | |
| tx_valid | in | 1 | utmi TxValid (pl:374) |
| rx_active | in | 1 | utmi rx_active; clears OUT data timer |
| pid_OUT/IN/SOF/SETUP/DATA0/DATA1/DATA2/MDATA/ACK/PING | in | 1 each | decodes of pd's `pid` register (pd:188-210): levels that hold until the next packet's first byte |
| token_valid | in | 1 | pd:232 |
| rx_data_done, crc16_err | in | 1 each | pd:290, pd:312 |
| send_token, token_pid_sel | out | 1, 2 | registered (pe:256-260); 0=ACK 1=NAK 2=STALL 3=NYET(never used) (pe:147-150, pa:163-169) |
| data_pid_sel | out | 2 | `= this_dpid` (pe:448); 0=DATA0 1=DATA1 2=DATA2 3=MDATA (pa:171-177) |
| rx_dma_en, tx_dma_en | out | 1 each | combinational FSM outputs (pe:619-620, 669, 676) |
| abort | out | 1 | registered (pe:511-512); effectively dead (section 5.6) |
| idma_done | in | 1 | idma:280-281 |
| fsel | in | 1 | pl:269 |
| ep_sel | in | 4 | |
| ep_full, ep_empty | in | 1 each | **raw** core muxes (pl:398-399), not idma `ep_empty_int` |
| match | in | 1 | `match_o = !pid_bad & token_valid & !crc5_err` (pl:219) |
| nse_err | out | 1 | registered (pe:253-254), no top load |
| int_upid_set, int_crc16_set, int_to_set, int_seqerr_set | out | 1 each | pe:572-585; only int_crc16_set is observable |
| csr | in | 14 | |
| send_stall | in | 1 | |

### 3.3 usb1_idma (idma:62-125), instance u2 pl:335-367

| Port | Dir | W | Notes |
|---|---|---|---|
| rx_data_valid, rx_data_done | in | 1 each | pd `data_valid0`, `data_done` (pd:289-290) |
| send_data | out | 1 | to pa |
| rd_next | in | 1 | pa, `tx_ready & tx_valid_r` in pa DATA (pa:286-287) |
| tx_valid | in | 1 | pa's own `tx_valid` (pl:339), not utmi TxValid |
| tx_data_st_i / tx_data_st_o | in/out | 8 | core tx_data_st -> fifo2 -> pa |
| tx_dma_en, rx_dma_en | in | 1 each | pe |
| idma_done | out | 1 | registered |
| ep_sel | in | 4 | **unused** inside idma |
| size | in | 9 | `csr[8:0]` (pl:359) = max packet size |
| rx_cnt, rx_done | out | 8, 1 | unobservable |
| tx_busy | out | 1 | idma:327 |
| ep_bf_en, ep_bf_size, dropped_frame, misaligned_frame | | 1,7,1,1 | section 8 |
| mwe, mre | out | 1 each | idma:253, idma:356-357 |
| ep_empty (in), ep_empty_int (out), ep_full (in) | | 1 each | ep_empty_int = ep_empty unless BF (idma:191-193); ep_empty_int also drives pa `zero_length` (pl:331, pa:140) |

### 3.4 usb1_fifo2 (fifo2:59-104), instance ff idma:375-383

| Port | Connected to |
|---|---|
| clk, rst | |
| clr | `ff_clr = !tx_valid` (pa's tx_valid) (idma:367) |
| din | tx_data_st (core register of epN_din) |
| we | `ff_we` = mre delayed 2 clk (idma:359-363) |
| dout | `mem[rp]`, combinational (fifo2:98) -> pa tx_data_st |
| re | `rd_next` (idma:365) |

---

## 4. Endpoint configuration (`epN_cfg`) and endpoint selection

### 4.1 Bit meaning (pe:238-247, defs:96-101, core:110-118)

| Bit | Name | Macro |
|---|---|---|
| 13 | BULK transfer type (`txfr_bulk`) | `BULK = 14'b10_000_...` |
| 12 | ISO transfer type (`txfr_iso`) | `ISO = 14'b01_000_...` |
| 11 | control endpoint (`CTRL_ep`) | `CTRL = 14'b10_100_...` (also sets BULK) |
| 10 | OUT endpoint (`OUT_ep`) | `OUT` |
| 9 | IN endpoint (`IN_ep`) | `IN` |
| 8:0 | max packet size in bytes (0..511), `size` of idma (pl:359) | add e.g. `14'd064` |

`txfr_int = !csr[12] & !csr[13]` (pe:244); `ep_type = csr[10:9]`, `txfr_type = csr[13:12]` (pe:246-247).
ep0: `ep0_cfg = CTRL | ep0_size` (core:342) where `ep0_size` is written by ctrl (ctrl:351-358, **no reset**, X until
the first decoded request): 0 in STATUS_IN, 1 or 2 for GET_CONFIG/INTERFACE/STATUS/SYNCH_FRAME, `min(desc size,
wLength[6:0])` for GET_DESCRIPTOR (ctrl:253). So ep0's "max packet size" is the length of the queued response, and a
whole descriptor goes out as one packet.

Effect of combinations (pe:648-679, 329-445) [SIM where marked]:
- IN (INT/BULK/ISO): any OUT/SETUP/IN token starts the IN path. [SIM: OUT token to BULK IN ep1 -> DATA0 with FIFO data]
- OUT: any OUT/SETUP/IN token starts the OUT path. [SIM: SETUP to BULK OUT ep2 -> data stored, handshake; IN to OUT ep2 -> no response, timeout]
- IN|OUT both set: IN path for every token (IN checked first, pe:659). [SIM: OUT token -> device sent IN data]. Toggle casex has no arm for ep_type 11, toggles freeze (hold). [RTL]
- No direction and no CTRL (e.g. cfg=0): no response to any token, but DATA is still written to the FIFO. [SIM]
- CTRL (ep1..7 configured with `CTRL`): behaves as a user control endpoint for toggles and IN/OUT/SETUP sequencing, never NAKs IN (CTRL implies BULK); ctrl_setup etc. only fire for ep_sel==0. [RTL]
- CTRL combined with IN or OUT: ep_type != 00, so non-control toggle rules apply while `CTRL_ep` still widens the token checks. [RTL]
- ISO|BULK (bits 13:12 = 11): `txfr_iso`=1 (no ACK wait, no handshake) but toggle casex has no arm, toggles hold. [RTL]
- Max packet size 0 with a non-empty IN FIFO: no FIFO reads, but a packet with stale/X bytes is sent (section 7.3). [SIM]
- Max packet size is **not** checked for OUT; longer packets are stored and ACKed (pe:495-500 is an empty stub, OUT2B unreachable). [SIM: 20 bytes to max-8 endpoint -> ACK]

### 4.2 Endpoint mux in core (affects everything per endpoint)

| Signal | Kind | Refs | 8..15 behavior |
|---|---|---|---|
| `cfg` -> `csr` | combinational `always`, no default | core:522-533 | holds last value (latch) |
| `ep_full` | combinational `always`, no default | core:562-573 | holds |
| `ep_empty` | flop, no reset | core:549-559 | holds; X until first known ep_sel |
| `tx_data_st` | flop, no reset | core:536-546 | holds |
| `ep_bf_en` | flop, **blocking `=`**, ep0 forced 0 | core:575-585 | holds |
| `ep_bf_size` | flop, **blocking `=`**, no ep0 arm | core:587-596 | holds (also for ep0) |
| `ep0_re` | `idma_re & (ep_sel==0)` | core:606 | **no empty gate** |
| `epN_re` N=1..7 | `idma_re & (ep_sel==N) & !epN_empty` | core:607-613 | none asserted |
| `ep0_we` | `idma_we & (ep_sel==0)` | core:615 | (idma already gates full) |
| `epN_we` N=1..7 | `idma_we & (ep_sel==N) & !epN_full` | core:616-622 | none asserted |

Because ep_sel changes in two steps during every token (bit 0 when the 1st token byte is latched, bits 3:1 one byte
time later, pd:217-221, 259), the muxes see a transient endpoint `{old token1[2:0], new ENDP[0]}` for ~32 clk. For a
final ep_sel in 0..7 the muxes then settle; for 8..15 they keep whatever the transient (if <8) or earlier traffic
selected. `uc_dpd` in pe (pe:310-320) has the same hold behavior, and toggle updates to ep 8..15 are discarded
(pe:270-308 only exist for 0..7). [SIM: after a BULK-IN ep1 transaction, IN to ep9 sent DATA0 + 8 x stale byte 0x30
with no epN_re; after OUT ep2 (token1[2:0]=001), OUT to ep9 passed transient ep_sel=3 and got NAK from ep3's INT-IN
config and empty flag.] `synopsys full_case` on these cases (core:524 etc.) means synthesis would not build latches;
simulation semantics (hold) are what the golden model shows.

---

## 5. usb1_pe

### 5.1 Token qualification (pl:216-219, pe:249-254, pe:601-605)

- `pid_bad = ACK|NACK|STALL|NYET|PRE|ERR|SPLIT|PING` (pl:216-217). `match_o = !pid_bad & token_valid & !crc5_err`.
  So `match` = any OUT/IN/SETUP/SOF token with good CRC5, **any address, any endpoint**. PID check bits are ignored
  (pd:193 `pid_cks_err` has no load). [SIM: IN with bad check nibble 0xE9 was served normally]
- `match` forces `state <= IDLE` the same edge (pe:604), so **any** valid token on the bus (foreign address, SOF)
  aborts an in-progress transaction (e.g. waiting for ACK or DATA). [RTL]
- `match_r <= match & fsel` (pe:249-250), `fsel = (token_fadr == fa)` (pl:269), `token_fadr = token0[6:0]` (pd:258).
  IDLE acts in cycle T+1 on `match_r & !pid_SOF` (pe:648). SOF can satisfy fsel by frame bits but is excluded here.
- PING is in pid_bad: never answered. Tokens with CRC5 errors: no PE action (but see 9.4 and 6.4).
- `nse_err <= token_valid & (OUT|IN|SETUP) & !match` (pe:253-254) is in practice a CRC5-error flag; no load.

### 5.2 State machine (pe:153-163 encoding, pe:601-605 register, pe:607-833 next state)

One-hot 10 bit, async reset to IDLE. Defaults every cycle (pe:616-623): `token_pid_sel_d=ACK, send_token_d=0,
rx_dma_en=0, tx_dma_en=0, uc_stat_set_d=0, rx_ack_to_clr_d=1, int_seqerr_set_d=0`. `match` overrides next_state.

| State | Code | Condition (priority order) | Outputs | Next |
|---|---|---|---|---|
| IDLE | 001 | `match_r & !pid_SOF` and `IN_ep \| (CTRL_ep & pid_IN)`, and `txfr_int & ep_empty` | send_token_d, sel=NAK | TOKEN |
| | | same, else | tx_dma_en | IN |
| | | `match_r & !pid_SOF` and `OUT_ep \| (CTRL_ep & (pid_OUT\|pid_SETUP))` | rx_dma_en | OUT |
| | | otherwise | | IDLE |
| TOKEN | 002 | always | | IDLE |
| IN | 004 | `idma_done` and `txfr_iso` | rx_ack_to_clr_d=0 | UPDATE |
| | | `idma_done` and not iso | rx_ack_to_clr_d=0 | IN2 |
| IN2 | 008 | `rx_ack_to` | rx_ack_to_clr_d=0 | IDLE |
| | | `token_valid & pid_ACK` | rx_ack_to_clr_d=0 | UPDATE |
| OUT | 010 | `tx_data_to \| crc16_err \| abort` | | IDLE |
| | | `rx_data_done` and iso | int_seqerr_set_d=pid_seq_err | UPDATEW |
| | | `rx_data_done` and not iso | | OUT2A |
| OUT2A | 020 | `abort` | | IDLE |
| | | `send_stall_r` | send_token_d, sel=STALL | IDLE |
| | | `ep_full` | send_token_d, sel=NAK | IDLE |
| | | else | send_token_d, sel=ACK | `pid_seq_err` ? IDLE : UPDATE |
| OUT2B | 040 | unreachable (no arc into it) | | `abort` ? IDLE : OUT2B |
| UPDATEW | 080 | always | | UPDATE |
| UPDATE | 100 | always | uc_stat_set_d=1 | IDLE |
| UPDATE2 | 200 | declared, never used, no case arm | | |

Notes:
- `idma_done` is registered and often already 1 from the previous transfer (stale `sizd_c==0` or empty), so IN
  usually lasts 1 cycle and IN2 is entered while data is still being sent; harmless because the ACK timer is held
  clear while utmi TxValid is high. For ISO the toggle UPDATE then happens before transmission ends. [SIM]
- `ep_empty` in IDLE is core's registered flag: value of `epN_empty` in cycle T.
- `ep_full` in OUT2A is the live combinational mux, cycle `rx_data_done`+1.

### 5.3 Transaction outcomes and handshake choice

| Token to us (match_r) | Endpoint | Condition | Device response | Toggle update |
|---|---|---|---|---|
| any non-SOF | IN or CTRL+IN token | INT and `ep_empty` at T | **NAK** | no |
| any non-SOF | IN or CTRL+IN token | otherwise (BULK, ISO, CTRL, or INT with data) | DATAx with min(available, max size) bytes, **ZLP if empty** (BULK/CTRL/ISO never NAK) | non-ISO: on host ACK before timeout; ISO: always |
| any non-SOF | OUT or CTRL+OUT/SETUP | DATA ok, `send_stall_r` | **STALL** | no |
| | | DATA ok, `ep_full` at D+1 | **NAK** | no |
| | | DATA ok | **ACK** (even on toggle mismatch) | only if PID matched |
| | | CRC16 error / rx_err while receiving | none | no |
| | | no DATA within timeout | none | no |
| | ISO OUT | any DATA | never a handshake | always (CRC ok) |
| none matching | | | nothing (but FIFO writes still happen, finding 1) | |

Never sent: NYET, STALL on IN tokens, NAK on BULK/ISO/CTRL IN. [SIM: BULK IN empty -> ZLP DATA0, INT IN empty -> NAK,
ISO IN -> DATA0 no ACK wait, ISO OUT -> no handshake, NAK on full, STALL via send_stall_r.]

### 5.4 Host timeouts (pe:519-552, defs:136,144)

| Timer | Width / reset | Clear | Fires | Window (measured) |
|---|---|---|---|---|
| `rx_ack_to_cnt` (ACK after our DATA) | 8 bit, no reset | `rx_ack_to_clr <= TxValid \| rx_ack_to_clr_d` (pe:525-526); clr_d=0 only in IN/IN2 | `rx_ack_to <= (cnt==200)` (pe:532-533) | ACK's `token_valid` must be at or before F+201, F = first cycle utmi TxValid=0. Pins: ACK SE0 start <= tx_oe rise + 134 accepted, +138 timed out (3-byte packet, no trailing stuff bit) |
| `tx_data_to_cnt` (DATA after our OUT/SETUP token) | 8 bit, no reset, X until first rx_active | `rx_active` (pe:543-547) | `tx_data_to <= (cnt==200)` (pe:549-550), used only in OUT | DATA's utmi rx_active must rise by G+200, G = token's rx_active fall. Pins: DATA SYNC start <= token SE0 start + 174 (2-byte payload: SE0-to-SE0 364 ok, 368 no response) |

Both counters free-run modulo 256 when not cleared. The defines' comments claim 622 ns; the value 200 is ~4.2 us
(~50 bit times), far looser than USB's 16-18 bit times. On timeout the PE returns to IDLE without handshake and
without toggle update. [SIM sweep]

### 5.5 send_stall_r (pe:587-594) and STALL

`send_stall_r` (async reset 0) is set by the ctrl pulse `send_stall <= config_err` (ctrl:461-469) and cleared by
`send_token` (any handshake the PE sends, including INT-IN NAKs). It is read only in OUT2A. Ctrl decodes the SETUP
header as the bytes stream into the ep0 FIFO, so `send_stall` pulses ~4 cycles after OUT2A for that same SETUP
(OUT2A at D+1, send_stall at D+5): the unsupported SETUP itself is ACKed, and the STALL lands on the next OUT2A of any
endpoint. [SIM: unsupported bRequest 0x0D -> SETUP ACK, IN gets ZLP, status OUT gets STALL; with a bulk OUT on ep2
next, ep2 gets STALL (data still stored, toggle not updated); two unsupported SETUPs back to back -> second SETUP
STALLed and send_stall_r set again; an INT-IN NAK in between clears it -> status OUT ACKed.]

### 5.6 Dead or unobservable logic in pe (equivalent-mutant candidates)

- `abort <= match & fsel & (state != IDLE)` (pe:511-512): match also forces IDLE on the same edge and is a 1-cycle
  pulse, so abort=1 only in an IDLE cycle; OUT/OUT2A/OUT2B never see it. [RTL]
- OUT2B (pe:762-775) unreachable; UPDATE2 (pe:163) unused; `tr_fr_d` is constant 0 (pe:327) so every `2'b10/2'b11`
  tr_fr arm of the toggle casex (pe:333-338, 342-370, 410-415, 420-425) and the inner `case` on pid_MDATA are dead.
- `int_upid_set`, `int_to_set`, `int_seqerr_set`, `nse_err`, `pid_OUT_r/IN_r/PING_r/SETUP_r` (pe:558-580): no
  top-level load.
- For non-control OUT endpoints the whole toggle state is unobservable: the handshake is ACK whether or not the PID
  matched and the data is stored either way; the toggle only feeds the next `pid_seq_err` (5.7). Exception: aliasing of
  `uc_dpd` through endpoints 8..15. ISO OUT toggles are unobservable too.

### 5.7 Data toggle (pe:262-455, 462-492, 507-508)

Storage: `ep0_dpid..ep7_dpid` 2 bit, async reset 00 (also by USB bus reset via rst_local), no `#1` (pe:267-308).
Written with `next_dpid` when `uc_dpd_set & (ep_sel==N)`; `uc_dpd_set <= uc_stat_set_d` (pe:507-508), so the write
lands the cycle after UPDATE. Pipeline (all registered every cycle, no reset): `uc_dpd <= epN_dpid[ep_sel]`
(pe:310-320) -> `this_dpid`, `next_dpid` (pe:329-445) -> `pid_seq_err` (pe:451-455). `data_pid_sel = this_dpid`.

Control-transfer flags (async reset 0; set from the pid register level, **for packets to any address**):
`in_token` set by IN, cleared by OUT/SETUP; `out_token` set by OUT/SETUP, cleared by IN; `setup_token` set by SETUP,
cleared by OUT/IN (pe:467-486). `in_op = IN_ep | (CTRL_ep & in_token)`, `out_op = OUT_ep | (CTRL_ep & out_token)`
(pe:489-492).

| Endpoint type (ep_type, txfr_type) | PID sent on IN / expected on OUT (`this_dpid`) | After update (`next_dpid`) |
|---|---|---|
| INT or BULK, IN or OUT | `{0, uc_dpd[0]}`: DATA0/DATA1 | `{0, ~uc_dpd[0]}` |
| ISO IN | DATA0 always | 00 |
| ISO OUT | `allow_pid` = PID of the last DATA packet (combinational latch pe:398-404, no default) | 00 |
| CTRL, `setup_token`=1 | DATA0 | **11** (both directions -> DATA1) |
| CTRL, IN op | `{0, uc_dpd[1]}` | `uc_dpd[1] ? 01 : 11` (bit0 forced 1: status OUT = DATA1) |
| CTRL, OUT op | `{0, uc_dpd[0]}` | `uc_dpd[0] ? 10 : 11` (bit1 forced 1: status IN = DATA1) |
| CTRL with in_op=out_op=0 (after reset before any token), ep_type 11, ISO\|BULK | no casex arm | hold previous value |

`ep_type=00` also covers endpoints with no direction bit; they never transact.

Mismatch handling: `pid_seq_err` only suppresses UPDATE (OUT2A still ACKs, data already stored). DATA2/MDATA on a
BULK OUT -> ACK, no toggle change, data stored. SETUP with DATA1 -> ACK, toggle not reset (stays at old value), ctrl
still executes the request, so the following IN goes out as DATA0. [SIM all]
Observed ep0 sequence [SIM]: SETUP -> 11; control-read IN ACKed -> 01; status OUT ACKed -> 10; next SETUP -> 11.

### 5.8 Exact timing at the pins (measured, host phase as in the harness)

| Event | Cycle |
|---|---|
| token_valid / rx_data_done / utmi rx_active fall | S+7 (= T or D) |
| IDLE acts (match_r), `tx_dma_en` or `rx_dma_en`, usb_busy rises for IN | T+1 |
| PE in IN/OUT/TOKEN | T+2 |
| `epN_re` prefetch reads | T+2, T+3 (second only if size>=2 and data was there at T+2) |
| utmi TxValid rises (data) | T+4 |
| tx_oe falls, DATA response | T+17 = S+24; line J for 1 bit, first SYNC K at T+21 |
| tx_oe falls, NAK to INT IN | T+13 = S+20 |
| OUT2A | D+1; handshake `send_token` D+2; tx_oe falls D+13 = S+20 |
| further `epN_re` | first at T+40, then every 32 clk (+4 per stuffed bit), one per data byte (`rd_next`, pa:286-287) |
| tx_oe low duration | handshake 80 clk; DATA with N bytes 4*(36+8N+stuffed bits) clk |
| host ACK -> toggle update | ACK token_valid A, UPDATE at A+1, `epN_dpid` changes at A+3 |

---

## 6. usb1_pl local logic

### 6.1 ctrl_setup / ctrl_in / ctrl_out (pl:222-229)

`ctrl_X <= token_valid & pid_X & (ep_sel==0)`, no reset, 1-cycle pulse at T+1. Not qualified by `fsel` or `crc5_err`.
[SIM: SETUP with bad CRC5 at our address, and SETUP to a foreign address, both moved ctrl to GET_HDR; IN to foreign
address 3 after our SET_ADDRESS(5) made `funct_adr`=5 and ctrl IDLE, so our status IN to address 0 got no response.]

### 6.2 Frame number and SOF time (pl:231-261)

- `frame_no_we = token_valid & !crc5_err & pid_SOF` (pl:232), `frame_no_we_r` 1 cycle later (no reset), `frame_no_r`
  11 bit async reset 0 (pl:237-240) loads `frame_no = {token1[2:0], token0}` (pd:257) at T+2. Observable only via
  SYNCH_FRAME (ctrl:344, requires bmRequestType standard). [SIM: SOF 0x5A3 then SOF 0x111 with bad CRC5 ->
  frame_no_r stays 0x5A3; SYNCH_FRAME returns A3 05; USB bus reset -> 0.]
- `hms_cnt` 5 bit async reset (pl:254-258) and `hms_clk` (no reset, pl:260-261): pulse every 24 clk (USBF_HMS_DEL=22,
  +2), restarted by `frame_no_we_r`. `sof_time` 12 bit **no reset** (pl:246-249), cleared 1 cycle after a valid SOF,
  X before the first SOF. Unobservable at the top (frm_nat[11:0] has no load).

### 6.3 rx_data_st and epN_dout (pl:263-264, pd:278-289)

`rx_data_st <= d2` (no `#1`, no reset). pd shifts `d0 <- rx_data, d1 <- d0, d2 <- d1` on every `data_valid_d`, i.e.
every byte after the PID of **every DATA packet on the bus**, CRC bytes included (pd:281-286). `data_valid0` (write
strobe) is high from the 3rd post-PID byte on, so writes never contain CRC bytes, but `epN_dout` does show them: during
a short packet it shows the previous packet's last bytes and CRC. epN_dout is X until 3 post-PID bytes have been
received after power-up; it is not reset by rst_i or bus reset. [SIM]

### 6.4 fsel, idma_we, usb_busy (pl:213, 269-272)

- `fsel` is combinational from `token0` (no reset): the address of the last token-type packet (OUT/IN/SETUP/SOF/PING,
  any CRC), compared with the current `fa`. It stays valid until the next token. `fa` changing (SET_ADDRESS
  completion at our status IN) clears fsel mid-transaction; only writes are affected.
- `idma_we = mwe & fsel`. See section 7.1.
- `x_busy = tx_busy | rx_busy`, see 9.1.

---

## 7. usb1_idma

### 7.1 OUT direction (write path)

Pipeline: `rx_data_valid` (pd data_valid0) -> `mwe_r` (idma:250-251, no reset) -> `mwe = mwe_r & !ep_full_int`
(idma:253) -> `idma_we = mwe & fsel` (pl:272) -> `epN_we = idma_we & (ep_sel==N) & !epN_full` (core:616-622).
`epN_dout = rx_data_st` is the matching byte in the same cycle (both are one cycle after `data_valid0`). [SIM]

Timing: payload byte k is written 2 cycles after the utmi rx_valid of post-PID byte k+2; consecutive writes 32 clk
apart (+4 per stuffed bit). The last payload byte's write, `rx_data_done` and the `crc16_err` pulse fall in the same
cycle D = S+7 [SIM, well-formed packets].

What does **not** gate writes: PE state, `rx_dma_en` (only used by BF logic), endpoint direction/config, data toggle,
CRC16 result, handshake (NAK/STALL), max packet size. Full is checked per byte; a byte arriving while full is dropped
silently. [SIM: duplicate DATA1 stored twice; bad-CRC packet stored; 2 of 6 bytes stored then NAK; exactly-full ->
NAK with all 8 stored, retry while full -> all dropped + NAK, retry after drain -> stored again + NAK (livelock with
8-deep FIFO and 8-byte packets); full at start, app drained mid-packet -> first byte lost, ACK; data after IN token
-> ep1_we on a BULK-IN endpoint; data after SOF frame 0x100 -> ep2_we; data to cfg=0 endpoint stored.]

`rx_cnt_r`/`rx_cnt` (8 bit, async reset, idma:288-298) count payload bytes of any DATA packet and latch at
`rx_data_done_r`; outputs `rx_size`/`rx_done` have no load. Unobservable.

### 7.2 IN direction (read path)

Registers: `sizd_c` 9 bit async reset 0x1FF, loaded with `size` when `tx_dma_en`, decremented by
`siz_dec = (tx_dma_en_r | tx_dma_en_r1 | rd_next) & !sizd_is_zero_d` (idma:308-317). `tx_dma_en_r` (`#1`),
`tx_dma_en_r1/r2/r3` (no `#1`, no reset, r3 unused) (idma:267-277).

```
mre       = (tx_dma_en_r1 | tx_dma_en_r | rd_next) & !sizd_is_zero_d & !ep_empty_int
            & (send_data | tx_dma_en_r1 | tx_dma_en_r)                         (idma:356-357)
send_data_r: async 0; set if tx_dma_en_r & !ep_empty_int;
             else clear if rd_next & (sizd_is_zero_d | ep_empty_int)           (idma:345-351)
ep_empty_r : async 0; clear if !tx_valid(pa); else load ep_empty_int when tx_dma_en_r2   (idma:338-343)
send_data  = (send_data_r & !ep_empty_r & !(sizd_is_zero & size==1)) | tx_dma_en_r1     (idma:353-354)
ff_we      = mre delayed 2 clk; fifo2 writes tx_data_st then                   (idma:359-363)
idma_done <= rx_data_done_r | sizd_is_zero_d | ep_empty_int                    (idma:280-281)
tx_busy    = send_data | tx_dma_en_r | tx_dma_en                               (idma:327)
```

Timeline (T = token_valid): T+1 tx_dma_en (pe), `sizd_c<=size`; T+2 `tx_dma_en_r`: first read, `send_data_r` set if
not empty; T+3 `tx_dma_en_r1`: second read, `send_data`=1, pa leaves IDLE and loads the PID via `tx_first`; pa's
`zero_length` = `ep_empty_int` at T+3 decides ZLP vs data (pa:139-147, 270-282); T+4 `tx_dma_en_r2`: `ep_empty_r`
captures empty (stops a 1-byte packet after one byte); then one read per `rd_next` until `sizd_c`=0 or empty.

Empty-flag sample points (core register, so value of `epN_empty` one cycle earlier): NAK decision uses `epN_empty`
in T; first read and `send_data_r` use T+1; ZLP decision uses T+2; `ep_empty_r` uses T+3. [SIM: FIFO empty at T,
app pushed 3 bytes at T+1 -> BULK IN sent the 3 bytes, not a ZLP.]

Bytes sent = number of `epN_re` pulses = min(bytes available as reads happen, max packet size) for endpoints 1..7
[SIM: max 8 with 3/8/12 bytes; 1 and 2 byte FIFOs; max size 1 and 2; app pushing 1 byte per 20 clk during the packet
-> 8 bytes]. The app may refill during the packet; each `rd_next` re-checks.

External IN FIFO contract [RTL, consistent with SIM using generic_fifo_sc_a]: if `epN_re`=1 in cycle k, `epN_din`
during cycle k+1 must be the popped byte (core samples it into `tx_data_st` at the end of k+1, `ff_we` writes it at
k+2). A first-word-fall-through FIFO would send every byte one position late. `epN_empty` must be the live flag.

Hazards:
- **ep0 underflow** (core:606 not gated, `ep_empty_int` is 1 cycle old): if the ep0 IN FIFO holds exactly 1 byte at
  T+2 and ep0_size>=2, the T+3 read pops an empty FIFO and the pointers wrap (63 phantom bytes in a 64-deep FIFO).
  [SIM: GET_DESCRIPTOR wLength=1, GET_DESCRIPTOR wLength=2, IN, IN, IN -> third IN sent X bytes.] For ep1..7 the core
  gate prevents the pop; a garbage byte enters fifo2 but is not sent [SIM: 1-byte FIFO -> correct 1-byte packet].
- **Max packet size 0 with data present**: no reads (`sizd_is_zero_d`), `send_data_r` still set, a 2-byte packet of
  stale fifo2 content with X CRC was sent [SIM]. ep0 uses size 0 in STATUS_IN, fine while its FIFO is empty.
- **No rewind**: unacked or timed-out IN data is gone [SIM].

### 7.3 tx_busy, idma_done, dead logic

- `idma_done` only matters to pe state IN; for OUT the pe uses `rx_data_done` directly.
- Dead: `rx_data_valid_r` (idma:260-261), `tx_valid_r`/`tx_valid_e` (idma:329-332), `tx_dma_en_r3`
  (idma:276-277), `adr_incw`, `adr_incb`, `ff_full`, `ff_empty` (declared only), input `ep_sel`.

---

## 8. Block frames (`USB1_BF_ENABLE`, idma:170-233, core:575-596)

Default (not defined): `ep_empty_int = ep_empty`, `ep_full_int = ep_full`, `dropped_frame <= 0`,
`misaligned_frame <= 0` every clock (no reset, so X only before the first clock edge). `epN_bf_en/epN_bf_size` have no
effect. [SIM: both 0 from cycle 1.]

If defined (all flops below use synchronous `if(!rst)`):
- IN: `ec` 7 bit counts `mre`, cleared by `!ep_bf_en | ec_clr`, `ec_clr = (ec==ep_bf_size) | tx_dma_en`;
  `ep_empty_latched <= ep_empty` on `ec_clr`; `ep_empty_int = ep_bf_en ? ep_empty_latched : ep_empty`
  (idma:177-191). Empty is checked only at frame boundaries, so a partial frame in the FIFO is "padded" with
  unpopped garbage. [SIM: bf_size=3, 6 bytes, max 8 -> 6 good bytes + 2 X bytes, bad CRC.]
- OUT: `rc_cnt` 7 bit counts `mwe_r` (any DATA byte), cleared by `!ep_bf_en | rc_clr`,
  `rc_clr = ((rc_cnt==ep_bf_size) & mwe_r) | rx_dma_en`; `ep_full_latched <= ep_full` on rc_clr;
  `dropped_frame <= rc_clr & ep_full & ep_bf_en`; `misaligned_frame <= rx_data_done_r & ep_bf_en & (rc_cnt!=0)`
  (idma:203-223). Frame length is **bf_size+1** bytes. [SIM: bf_size=3: 4- and 8-byte packets aligned, 6 and 3
  misaligned (1-cycle pulse at D+2); full FIFO: dropped_frame pulsed at the OUT transaction start (rx_dma_en) and at
  the 4th byte.]
- ep0 always has bf disabled (core:577); `ep_bf_size` has no ep0 arm and holds.
- **Race**: core:575-596 use blocking `=` inside `always @(posedge clk_i)`; idma flops read `ep_bf_en/ep_bf_size` at
  the same edge. Order-dependent on the cycle after any ep_sel change. Only matters when BF is defined.

---

## 9. Top-level output definitions (spec-ready)

### 9.1 usb_busy
`usb_busy = rx_busy | tx_dma_en | tx_dma_en_r | send_data`.
- `rx_busy` (pd:175-183): `rx_busy_d` set by `rx_valid & state==DATA`, cleared when pd leaves DATA; registered once
  more. High from 2 cycles after the 2nd post-PID byte's rx_valid of **any** DATA packet (any address) until
  `rx_data_done`+3. ZLP: 3 cycles. Not set by tokens or handshakes. Stays high during an RX wedge.
- tx part: rises at T+1 of an IN data phase. ZLP: exactly T+1..T+3. 1-byte packet: T+1..T+4. N>=2 bytes: falls the
  cycle after the (N-1)th `rd_next` (before the last data byte and CRC go out). Low during handshakes and while
  waiting for ACK. [SIM: 3-byte packet T+1..T+73, 8-byte T+1..T+233]
- So usb_busy does not mean "endpoint busy"; it is low during most of the device's own transmission tail and all
  handshakes, and high for foreign DATA packets.

### 9.2 ep_sel
`{token1[2:0], token0[7]}` of the last token-type packet (OUT/IN/SETUP/SOF/PING, any address, any CRC5). Bit 0
updates one cycle after the 1st post-PID byte's rx_valid, bits 3:1 one cycle after the 2nd (~32 clk later); partially
X on the first token. For SOF it is frame[10:7]. X from power-up until the first token, unaffected by rst_i and USB
reset after that. Not changed by DATA or handshake packets. [SIM]

### 9.3 crc16_err
Combinational `data_done & (crc16_sum != 16'h800d)` (pd:312, pe:582). 1-cycle pulse at the end (D) of any DATA packet
(any address, any endpoint) with a bad CRC16, and on every `rx_err` cycle while pd is in DATA. Not raised for a DATA
PID followed directly by EOP (pd goes ACTIVE->IDLE without data_done). Bit-stuff error mid-packet -> repeated pulses
(~every 28 clk) while the receiver is wedged. [SIM]

### 9.4 epN_we / epN_re / epN_dout
See 7.1, 7.2, 6.3. Every write is one cycle wide; reads are one cycle wide (two back to back at T+2/T+3). With
rst_i low from time 0: `epN_we` is X in cycles 1-2 and 0 from cycle 3; `epN_re` is 0 from cycle 1. [SIM]

### 9.5 dropped_frame / misaligned_frame
Section 8.

### 9.6 Reset and X profile [SIM, rst_i low from t=0 for 4 cycles]
Before the first clock edge every output is X. `rst_local` = rst_i delayed 1 clk (core:344-345). Cycle 1:
crc16_err/dropped/misaligned 0, epN_re 0, usb_busy and epN_we X; cycle 3: usb_busy and epN_we 0. tx_dp/tx_dn/tx_oe
are known from cycle 1. `ep_sel`, `epN_dout` stay X as described. USB bus reset (SE0 for 32 fs_ce) resets dpids to
00, PE to IDLE, frame_no_r to 0, funct_adr to 0, but keeps ep_sel and rx_data_st. [SIM]
Keep rst_i low for at least 2 clocks: with rst_i high at the first edge `usb_rst` is X and `rst_local` becomes X. [RTL]

---

## 10. Counters and timers

| Counter | Width | Reset | Refs | Observable |
|---|---|---|---|---|
| pe rx_ack_to_cnt | 8 | none | pe:528-530 | via ACK acceptance |
| pe tx_data_to_cnt | 8 | none (X until 1st rx_active) | pe:545-547 | via OUT handshake |
| idma sizd_c | 9 | async 0x1FF | idma:308-313 | via bytes per IN packet |
| idma rx_cnt_r / rx_cnt | 8 | async 0 | idma:288-298 | no |
| idma ec (BF) | 7 | sync 0 | idma:177-182 | BF only |
| idma rc_cnt (BF) | 7 | sync 0 | idma:203-208 | BF only |
| pl hms_cnt | 5 | async 0 | pl:254-258 | no |
| pl sof_time | 12 | none | pl:246-249 | no |
| pl frame_no_r | 11 | async 0 | pl:237-240 | via SYNCH_FRAME |
| fifo2 wp, rp | 1 | async 0, sync clr | fifo2:83-95 | indirectly |

Buffers: fifo2 2 x 8 bit (no reset, X until written, fifo2:74); ep0 OUT and IN FIFOs 64 x 8 each
(`generic_fifo_sc_a #(8,6,0)`, rst=rst_i, clr=usb_rst, core:479-515); ep1..7 FIFOs external.

---

## 11. Registers without reset and simulation-order sensitivity

No reset, in this area: pl `ctrl_setup/in/out`, `frame_no_we_r`, `clr_sof_time`, `sof_time`, `hms_clk`,
`rx_data_st`; pe `match_r`, `nse_err`, `send_token`, `token_pid_sel`, `uc_dpd`, `next_dpid`, `this_dpid`,
`pid_seq_err`, `uc_dpd_set`, `abort`, both timers and their flags, `pid_*_r`, `int_upid_set`, `int_seqerr_set`;
latch `allow_pid`; idma `mwe_r`, `rx_data_valid_r`, `rx_data_done_r`, `tx_dma_en_r..r3`, `idma_done`,
`sizd_is_zero`, `ff_we1`, `ff_we`, `tx_valid_r`, default-mode `dropped_frame/misaligned_frame`; fifo2 `mem`.
Feeding in: pd `token0/token1` (ep_sel, fsel), `d0..d2`, `data_valid0`, `crc16_sum`, `token_valid_*`; core
`tx_data_st`, `ep_empty`, `ep_bf_*`, latches `cfg`, `ep_full`. Most self-clear within 3 cycles of reset; the
long-lived X are ep_sel, epN_dout, sof_time, tx_data_to_cnt, `ep_empty`/`tx_data_st` before the first token, fifo2 mem.

Order and build sensitivity:
- Blocking `=` in clocked blocks: core:575-596 only (grep). Race only with `USB1_BF_ENABLE`.
- Mixed `#1` and zero-delay NBAs: `rx_data_st` (pl:264), `tx_dma_en_r1..r3` (idma:271-277), `ff_we1/ff_we`
  (idma:360-363), `epN_dpid` (pe:271-308), PHY and `ctrl.state` have no `#1`; most others update 1 ns after the
  edge. Sample DUT outputs mid-cycle (falling edge) so golden and mutant compare settled values even if a mutation
  touches a delay.
- usb1_pl.v has no `include` but uses `USBF_HMS_DEL`; it must be compiled after a file that includes
  usb1_defines.v, else `iverilog` errors (pl:261) [SIM]. It and other files without `timescale` inherit the previous
  file's timescale, so list usb1_defines.v (or a file including timescale.v) first.
- `casex` with an X case expression matches the first arm in simulation (toggle logic before csr is known); latches
  (`allow_pid`, core `cfg`/`ep_full`) under `full_case` pragmas: simulation holds, synthesis would not.
- Iverilog warns "Extra digits given for sized hex constant" at core:606-622 (`4'h00`); value is correct.

---

## 12. Quirks and likely bugs (all observable)

| # | Quirk | Refs | Evidence |
|---|---|---|---|
| Q1 | generic_fifo_sc_a missing; original dpram port `do` illegal in SV | core:479-515 | compile |
| Q2 | OUT writes independent of PE (finding 1) | idma:250-253, pl:272 | SIM |
| Q3 | Exactly-full -> NAK + duplicate; mid-packet drain -> ACK + loss | pe:797, idma:253 | SIM |
| Q4 | No direction check on non-control endpoints | pe:659, 674 | SIM |
| Q5 | Endpoints 8..15 alias via latches and transient ep_sel | core:522-596, pe:310-320 | SIM |
| Q6 | STALL deferred and global; can STALL a SETUP | pe:587-594, 790-795, ctrl:461-469 | SIM |
| Q7 | ctrl pulses not qualified by address/CRC5 | pl:222-229 | SIM |
| Q8 | ep0 FIFO underflow -> X/garbage | core:606, idma:356-357 | SIM |
| Q9 | IN data lost without ACK | idma (no rewind) | SIM |
| Q10 | BULK/CTRL/ISO IN never NAK; empty -> ZLP | pe:661 | SIM |
| Q11 | OUT max packet size not enforced | pe:495-500 | SIM |
| Q12 | Toggle mismatch does not discard data | pe:807, idma:253 | SIM |
| Q13 | Any valid token (foreign, SOF) aborts our transaction | pe:604, pl:219 | RTL |
| Q14 | PID check nibble ignored | pd:193 | SIM |
| Q15 | Timeouts ~50 bit times, not 16-18 | defs:136,144 | SIM |
| Q16 | usb_busy is not a transfer-busy flag | pl:213, idma:327, pd:175-183 | SIM |
| Q17 | BF: frame = bf_size+1, partial IN frames send garbage, blocking-assign race | idma:184,210, core:575-596 | SIM |
| Q18 | Max packet size 0 with data -> stale/X packet | idma:315-354 | SIM |
| Q19 | ep0 desync after corrupted/foreign control traffic (ctrl reads 8 bytes per SETUP only, leftovers persist until bus reset) | pl:222-229, ctrl:287-325, core:479-515 | SIM: bad-CRC5 SETUP GET_DESCRIPTOR then good retry -> later GET_CONFIG answered 0x12 |
| Q20 | SETUP with DATA1 accepted (ACK), toggle not reset | pe:439, 807 | SIM |

---

## 13. Stimulus guide

### 13.1 Host side (what this area needs; bit-level details in the PHY notes)
- Idle J (`rx_dp`=1, `rx_dn`=0, `rx_d`=1); SE0 = dp=dn=0 (harness held `rx_d` at its last value). 4 clk per bit,
  NRZI, stuffing counted from the SYNC's final 1 and applied at packet end too (a trailing stuffed bit before EOP was
  received correctly [SIM]). EOP = 2 bits SE0 + 1 bit J. Keep rx lines at J while `tx_oe`=0 (receiver is gated by
  txoe, usb_phy/usb_phy.v:155).
- Wait for `tx_oe` to rise before the next packet. Device responds S+20 (handshake) or S+24 (data).
- Send ACK with SYNC start <= ~70 clk (~17 bit times) after `tx_oe` rises; DATA after OUT/SETUP with SYNC start
  <= 174 clk after the token's SE0 start. Use 2-4 bit gaps normally; exceed the windows to test timeouts.
- Bus reset: SE0 >= 32 fs_ce periods (>=128 clk; harness used 36-40 bit times). This is the only recovery from Q19 and
  the RX wedge.
- Stimulus can be computed reactively against the golden copy and replayed to both copies: any divergence of an
  output is already a detection, so inputs never need to depend on the mutant.

### 13.2 Application side
- One IN FIFO and one OUT FIFO model per endpoint (connect both; the README says ground unused ports, but driving
  both exercises Q2/Q4). IN: registered-read semantics (7.2), live empty. OUT: capture `epN_dout` when `epN_we`, live
  full. Initialize FIFO memories (no X) so underflow cases stay defined.
- Vary per test: FIFO depth (to hit full exactly), prefill level, pushes/pops timed around T, T+1, T+2, T+3 and
  mid-packet, `epN_cfg` (keep constant during a test).
- `vendor_data` and ep0 are driven through ctrl (other notes).

### 13.3 Coverage recipes (behavior -> stimulus)

| Behavior | Stimulus |
|---|---|
| IN data / ZLP / short / full / multi-packet | BULK IN, FIFO 0, <max, =max, >max bytes; ACK each |
| INT NAK vs data | INT IN with empty FIFO, then with data; push at T-1/T/T+1 to hit the sample point |
| ISO IN, ISO OUT | ISO endpoints, no ACK; send DATA0/DATA1/DATA2 and a bad CRC to ISO OUT |
| Toggle advance / no advance | ACK vs no ACK (timeout) vs late ACK (> window) on IN; repeat same PID on OUT |
| OUT ACK/NAK/STALL/none | normal; FIFO exactly full; FIFO full at start; force_full; unsupported SETUP before; bad CRC16; no DATA (timeout) |
| Data written without handshake | bad CRC16 OUT, DATA after IN token, DATA after SOF with frame[6:0]=addr, cfg=0 endpoint |
| Wrong direction | OUT/SETUP to IN endpoint; IN/SETUP to OUT endpoint; IN\|OUT cfg |
| Endpoints 8..15 | tokens to ep 8..15 after transactions on different endpoints (controls the transient) |
| Foreign traffic | tokens and DATA to other addresses; foreign IN during our SET_ADDRESS status stage |
| Control flow and toggles | GET_DESCRIPTOR device (wLength 64) and config (wLength 0xFF), SET_ADDRESS, SET_CONFIG, GET_STATUS, GET_CONFIG, SYNCH_FRAME after SOFs, unsupported request |
| crc16_err | bad CRC on our and foreign DATA; bit-stuff error inside DATA |
| usb_busy | ZLP vs 1, 2, N-byte IN; DATA reception of various lengths, foreign DATA |
| ep_sel | SOF frames with frame >= 1024 (ep_sel 8..15), tokens alternating endpoints |
| Bus reset | SE0 >= 128 clk mid-traffic, then verify toggles reset to DATA0 |
| BF (only if enabled) | bf_size small, packets multiple/non-multiple of bf_size+1, full FIFO |

### 13.4 Risky stimulus (deterministic in sim but hard to specify)
- Errors or foreign traffic during ep0 control transfers (Q7, Q19): follow with a bus reset if later ep0 behavior
  should stay specifiable.
- Bit-stuff errors, truncated/misaligned EOPs (RX wedge, many crc16_err pulses, garbage FIFO writes): follow with a
  bus reset.
- ep0 IN with occupancy 1 and ep0_size >= 2 (Q8), IN on max-size-0 endpoints with data (Q18), BF partial frames:
  produce X or memory-model-dependent bytes on the bus. Avoid unless the spec pins down the FIFO model.
- Tokens to endpoints 8..15 (Q5): fully deterministic, but the spec must describe the latch/transient model.
