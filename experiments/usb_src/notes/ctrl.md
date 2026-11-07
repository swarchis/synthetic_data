# usb1_ctrl, usb1_rom1, usb1_core top level

Area: control endpoint 0 (hardware enumeration, `usb1_ctrl`), descriptor ROM (`usb1_rom1`), and the
`usb1_core` top level (ports, wiring, EP0 FIFOs, endpoint muxes). File references are to
`experiments/usb_src/usb1_funct/` unless another directory is named.

## 0. How this was checked

- Everything marked **[sim]** was observed in Icarus 12 + cocotb 2.1 (`rtl-env` docker image), with `usb1_core` as
  the top, all provided sources, and a host BFM that drives `rx_dp/rx_dn/rx_d` bit by bit (section 10). Claims
  without that tag come from reading the code. Section 9 lists what is still unverified.
- `generic_fifo_sc_a` is **not in the provided sources** (section 1). The simulations used a model I wrote from
  memory of the OpenCores generic_fifos core: a 64-entry FIFO, synchronous reset, combinational `empty`/`full`,
  read data registered every clock (`dout <= mem[rp]`, X for one clock when the slot being read is written in
  the same cycle). Two variants were also run: no collision-X, and registered read *address*
  (`ra <= rp; dout = mem[ra]`, write-through). Every result in this file is the same for all three variants,
  except the wValue/wIndex transients in section 3.3.
- Timing notation: "edge n" is the n-th rising edge of `clk_i`; "cycle n" is the period after edge n. A register
  "high in cycle n" was loaded at edge n. For bus timing, **E** is the first rising edge at which the DUT samples
  SE0 (`rx_dp=rx_dn=0`) at the end of the packet named. The BFM changes the lines on the falling edge, so a line
  change is sampled one half-cycle later.
- Scratch simulation files (temporary, outside the repo):
  `/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/ctrl_agent_sim/`
  (`usbhost.py` BFM, `test_ctrl*.py`, `generic_fifo_sc_a.v`, `log_*.txt`).

## 1. Integration blockers (read first)

1. `usb1_core` instantiates `generic_fifo_sc_a #(8,6,0)` twice (usb1_core.v:479, :498). The module is not in
   `usb1_funct/` or `usb_phy/`, and nothing else in the repo provides it. Without it, iverilog fails to elaborate:
   "Unknown module type: generic_fifo_sc_a" **[sim]**. The README calls it external
   (README.txt:68-70, :80-82). The README also states the 64-byte descriptor limit (README.txt:38-39).
2. The original OpenCores `generic_dpram`, which `generic_fifo_sc_a` uses, has an output port named `do` (from
   memory, unverified). `do` is an SV keyword: a port named `do` is a syntax error under `iverilog -g2012`, while
   `-g2005` accepts it **[sim, toy module]**. Use a behavioral FIFO, or rename the port.
3. The FIFO's exact read semantics are observable at the top level, so the FIFO model is part of the spec:
   - The control logic depends on a **one-clock registered read**: if `re` is high in cycle c, the popped byte
     must be on `dout` during cycle c+1, which is sampled at edge c+2. Both users rely on this: header capture
     (usb1_ctrl.v:287-325) and the IN data path (usb1_core.v:536-546 with usb1_idma.v:356-363). A
     show-ahead/combinational FIFO shows the next slot in cycle c+1 and corrupts every header byte (from the
     code, not simulated).
   - While the controller waits for header bytes 2-5, `wValue`/`wIndex` continuously show `dout`, which is the
     old content of the next FIFO slot (section 3.3). Memory contents, the X-on-collision choice, and
     registered-data vs registered-address therefore all show up on top-level outputs. Registered address makes
     each final wValue/wIndex byte appear **one clock earlier** than registered data **[sim]**.
   - Writing a full FIFO or reading an empty one is "undefined" in the original core. The controller can write
     a full FIFO (section 4.4, bug B9).
4. Compile warnings (iverilog -Wall) **[sim]**: implicit wires `idma_re`, `idma_we` (usb1_core.v:435-436),
   `ep0_full` (:489), `ep0_empty` (:509), and `int_upid_set` (usb1_pl.v:402); "extra digits" in the hex
   constants `4'h00`..`4'h07` (usb1_core.v:606-622, usb1_ctrl.v:229-232, :244-247). These are harmless.
5. Keep `USB1_BF_ENABLE` undefined (usb1_defines.v:71). With it undefined, `dropped_frame` and `misaligned_frame`
   are constant 0 (usb1_idma.v:227-231), and the racy `ep_bf_*` registers (section 2.5) are unused.

## 2. usb1_core (top level)

### 2.1 Parameters and defines
- `usb1_core` has no Verilog parameters. Its configuration comes from `` `defines`` (usb1_defines.v) and the
  FIFO instance parameters `#(8,6,0)`: dw=8, aw=6 (64 entries), n=0 (usb1_core.v:479, :498).
- Defines used in this area: ROM layout `ROM_SIZE0..2D` and `ROM_START0..2D` (usb1_defines.v:81-93); endpoint
  config constants `IN`=bit 9, `OUT`=bit 10, `CTRL`=bits 13 and 11, `ISO`=bit 12, `BULK`=bit 13, `INT`=0
  (usb1_defines.v:96-101); PIDs (:104-120); `USBF_HMS_DEL`=22 (:128); `USBF_RX_ACK_TO_VAL_FS`=200 and
  `USBF_TX_DATA_TO_VAL_FS`=200 (:136, :144).
- `epN_cfg[13:0]` format, as the PE reads it: [13]=BULK, [12]=ISO, [11]=CTRL, [10]=OUT, [9]=IN, [8:0]=max
  packet size (usb1_pe.v:238-247, usb1_pl.v:359). EP0 is hardwired to `` `CTRL | ep0_size``, i.e. 0x2800 |
  {6'b0, ep0_size} (usb1_core.v:342).

### 2.2 Ports (usb1_core.v:134-267)
All signals are synchronous to `clk_i`. **`rst_i` is active LOW.**

| Port | Dir/width | Driven by / goes to | Notes |
|---|---|---|---|
| clk_i | in | everything | One clock. 4 clocks per full-speed bit. Use a period well above 2 ns (#1 delays everywhere). |
| rst_i | in, active low | `usb_phy.rst` directly (:353-354); both EP0 FIFOs' `.rst` directly (:481, :500); everything else through `rst_local <= #1 rst_i & ~usb_rst` (:344-345) | `rst_local` is a register with no reset, so the core resets one edge after `rst_i` is sampled low. |
| rx_d, rx_dp, rx_dn | in | usb_phy (:359-361) | rx_d = differential receiver (NRZI data), rx_dp/rx_dn = single-ended (SYNC/K/J/SE0). |
| tx_dp, tx_dn, tx_oe | out | usb_tx_phy (:362-364) | tx_oe is active LOW (0 = device driving). phy_tx_mode=1 gives D+/D- (SE0 = 0/0); 0 gives VO/FSE0 (usb_tx_phy.v:387-400). |
| phy_tx_mode | in | usb_tx_phy | Constant tie-off. |
| usb_rst | out | usb_phy (:356; usb_phy.v:164-176) | Bus-reset detect: SE0 for 31 fs_ce ticks. Feeds `rst_local` and the EP0 FIFOs' `clr`. |
| dropped_frame, misaligned_frame | out | usb1_idma (:430-431) | X before the first clock edge (from the code), then constant 0 with BF disabled **[sim]**. |
| crc16_err | out | usb1_pe `int_crc16_set = rx_data_done & crc16_err` (usb1_pe.v:582) | Combinational one-cycle pulse at the end of ANY received DATA packet with a bad CRC16, whatever its address or endpoint. |
| v_set_int, v_set_feature | out | usb1_ctrl (:465-466; usb1_ctrl.v:448-454) | One-cycle pulses (section 3.4). |
| wValue[15:0], wIndex[15:0] | out | usb1_ctrl `{hdr3,hdr2}`, `{hdr5,hdr4}` (usb1_ctrl.v:396-397) | No reset (section 3.3). |
| vendor_data[15:0] | in | usb1_ctrl, VEND_DATA mux (usb1_ctrl.v:345) | Sampled on two specific edges (section 4.2). |
| usb_busy | out | usb1_pl `x_busy = tx_busy | rx_busy` (usb1_pl.v:213) | X until about 2 edges after reset **[sim]**. |
| ep_sel[3:0] | out | usb1_pd `token_endp = {token1[2:0], token0[7]}` (usb1_pd.v:259) | Combinational from the token registers, which have no reset (usb1_pd.v:217-221). X until the first token **[sim]**. Updated by EVERY token, including SOF (frame bits [10:7]), bad-CRC5 tokens, and tokens to other addresses **[sim]**. Bit 0 updates one byte-time (32 clocks) before bits [3:1] **[sim]**. |
| epN_cfg[13:0] (N=1..7) | in | `cfg` mux to PE `csr` and idma `size` (:522-533) | Constant per endpoint. |
| epN_din[7:0] | in | `tx_data_st` registered mux (:536-546) | IN-endpoint data from the application FIFO (section 2.4). |
| epN_re | out | `idma_re & (ep_sel==N) & !epN_empty` (:607-613) | Combinational. |
| epN_empty | in | `ep_empty` registered mux (:549-559), and the epN_re gate (comb) | |
| epN_dout[7:0] | out | `rx_data_st` for all N (:598-604) | Shared bus. From the code (usb1_pd.v:281-286, usb1_pl.v:263-264), it follows the usb1_pd delay line on every DATA packet on the bus, whatever its address or endpoint. All seven changed together for an EP4 OUT **[sim]**. X until the first data byte. |
| epN_we | out | `idma_we & (ep_sel==N) & !epN_full` (:616-622) | Combinational. X for about 2 edges at power-up **[sim]**. |
| epN_full | in | `ep_full` comb mux (:562-573), and the epN_we gate | |
| epN_bf_en, epN_bf_size[6:0] | in | `ep_bf_en`/`ep_bf_size` registers (:575-596) | Unused while BF is disabled. |

Internal signals left unconnected or unobservable: usb1_ctrl `configured` and `halt` (:462-463); usb1_pl
`int_to_set`, `int_seqerr_set`, `pid_cs_err`, `nse_err`, `crc5_err`, `rx_size`, `rx_done`, `token_valid`, and
`frm_nat` other than [26:16] (:417-424, :412). Timeouts, sequence errors, PID-check errors, CRC5 errors and
"no such endpoint" are therefore visible only through behavior.

### 2.3 EP0 plumbing (usb1_core.v:442-515)
- **u10: EP0 OUT/SETUP FIFO**, host to controller. din=`rx_data_st`, we=`ep0_we = idma_we & (ep_sel==0)`
  (:615, with no `!full` gate), dout→`usb1_ctrl.ep0_din`, re←`usb1_ctrl.ep0_re`, empty→`ep0_ctrl_stat[1]`,
  full→`ep0_full`→`ep_full` mux (:479-496).
- **u11: EP0 IN FIFO**, controller to host. din←`usb1_ctrl.ep0_dout`, we←`usb1_ctrl.ep0_we`, dout→`ep0_dout`
  →`tx_data_st`, re=`ep0_re = idma_re & (ep_sel==0)` (:606, with no `!empty` gate), full→`ep0_ctrl_stat[2]`,
  empty→`ep0_empty`→`ep_empty` (:498-515).
- `ep0_ctrl_stat[0]` and `[3]` are undriven and unused (usb1_ctrl.v:169-170 reads only [1] and [2]).
- Both FIFOs reset on `rst_i` and clear on `usb_rst`, one edge before the rest of the core (`rst_local` is
  registered). **The FIFO memories are never cleared**, so stale bytes reappear (section 3.3).
- **Every** DATA packet byte is written into u10 when the last token named address `fa` and endpoint 0
  (`fsel` checks the address only, usb1_pl.v:269; usb1_pl.v:272; usb1_idma.v:250-253). This does not depend on
  the PE state, the CRC16 result, the PID toggle, the token's CRC5, or the handshake the device sends
  **[sim: bad-CRC16 SETUP, bad-CRC5 SETUP, OUT data on EP0]**. Writes stop only when u10 is full.
- `frame_no` comes from `frm_nat[26:16]`, the last SOF frame number with a good CRC5
  (usb1_core.v:460; usb1_pl.v:232-240, :251) **[sim]**.

### 2.4 Application endpoint FIFO contract (core muxes)
- IN (device to host): when `epN_re`=1 in cycle c, the application must drive the popped byte on `epN_din`
  during cycle c+1. The core samples `epN_din` into `tx_data_st` at every edge (:536-546) and uses the sample
  from edge c+1 (prefetch write `ff_we` is 2 cycles after `mre`, usb1_idma.v:359-363). This matches
  `generic_fifo_sc_a`, i.e. the same timing as u11. It was verified only for EP0 **[sim]**. `epN_empty` must be a
  same-cycle status: it gates `epN_re` combinationally and is also registered (:549-559).
- OUT (host to device): the application writes `epN_dout` on the edge that ends a cycle with `epN_we`=1.
  `epN_full` is combinational into `epN_we` and into the PE NAK decision (:562-573).
- Recommended stimulus: drive random values on `epN_din` in every cycle except the one after `epN_re`. This
  catches mutants that sample at the wrong time.

### 2.5 Simulation-order and latch hazards in usb1_core
- `ep_bf_en` and `ep_bf_size` use **blocking** `=` inside `always @(posedge clk_i)` (:575-596). This is a race
  if any clocked block reads them. Today they are read only under `USB1_BF_ENABLE` (usb1_idma.v:175-233), so
  there is no effect. `ep_bf_size` also has no case for ep_sel=0 (:588-596).
- `cfg` and `ep_full` are combinational `case(ep_sel)` blocks without a default (:522-533, :562-573), and
  `tx_data_st`/`ep_empty` are registered blocks without a default (:536-559). For ep_sel 8..15, which a host can
  reach with a token to endpoint 8-15 or with an SOF, simulation holds the previous value (a latch). The
  `full_case` pragma lets synthesis do something else, so a synthesis/simulation mismatch is possible.
- usb1_ctrl.v:500 `state <= next_state` has no `#1`, while every other usb1_ctrl register uses `<= #1`. Sample
  top-level outputs mid-cycle (falling edge) or after `#1`, never at the rising edge itself.

## 3. usb1_ctrl: header capture and decode

### 3.1 Ports (usb1_ctrl.v:62-101)
| Port | Dir | Connected to (usb1_core.v:442-470) | Meaning |
|---|---|---|---|
| clk, rst | in | clk_i, rst_local (active low, sync) | |
| rom_adr[6:0] | out | usb1_rom1.adr | ROM read address (:212, :258-263). |
| rom_data[7:0] | in | usb1_rom1.dout | Registered ROM output (1 cycle). |
| ctrl_setup/ctrl_in/ctrl_out | in | usb1_pl (usb1_pl.v:222-229) | One-cycle pulses `token_valid & pid_X & (ep_sel==0)`. **No address and no CRC5 check** **[sim]**. |
| ep0_din[7:0] | in | u10.dout | |
| ep0_dout[7:0] | out | u11.din | |
| ep0_re | out | u10.re | `= get_hdr & !fifo_empty` (:168, :287). |
| ep0_we | out | u11.we | Registered (:348-349). |
| ep0_stat[3:0] | in | {nc, u11.full, u10.empty, nc} | `fifo_empty=[1]`, `fifo_full=[2]` (:169-170). |
| ep0_size[7:0] | out | ep0_cfg[7:0] → IN packet size for EP0 | (:351-358) |
| send_stall | out | usb1_pe.send_stall | One-cycle pulse (:468-469). |
| frame_no[10:0] | in | frm_nat[26:16] | |
| funct_adr[6:0] | out | usb1_pl.fa | Device address (:488-491). |
| configured, halt | out | unconnected | |
| v_set_int, v_set_feature, wValue, wIndex | out | top | |
| vendor_data | in | top | |

### 3.2 Header capture (state GET_HDR, usb1_ctrl.v:287-325, :542-546)
- In GET_HDR, `get_hdr`=1. `fifo_re1 = get_hdr & !fifo_empty` pops u10 in **every** cycle in which it is not
  empty (:287). `adv <= get_hdr & !fifo_empty & !adv` (:289-290) is a pulse that steps the one-hot `le[7:0]`:
  it clears outside GET_HDR, becomes 1 on the first GET_HDR edge, and shifts left on each edge where adv=1
  (:292-299, reset 0). `hdrK <= ep0_din` on **every** edge where `le[K]`=1 (:301-323). The last load before the
  shift wins. `hdr_done = le[7] & adv` (:325) moves the FSM back to IDLE (:545).
- Normal case: bytes arrive 32 clocks apart, so u10 holds at most one byte. If byte K is written at edge W, it is
  popped at W+1, `adv` is high in cycle W+1, and hdrK is final at edge W+2, where `le` also shifts. **[sim]**
- **Bug (B1), verified:** if u10 already holds two or more bytes when GET_HDR runs, it pops one byte per clock
  but `le` steps only every other clock. Bytes 1, 3, 5, ... of the backlog are skipped. For an 8-byte backlog,
  hdr0..3 = b0, b2, b4, b6, and hdr4..7 are taken from the NEXT bytes to arrive. The leftover bytes stay in u10.
  **[sim t2b/t2c/t2e/t2j]**
- Field mapping (:390-398): bmRequestType=hdr0 (dir=[7], type=[6:5], recipient=[4:0]), bRequest=hdr1,
  wValue={hdr3,hdr2}, wIndex={hdr5,hdr4}, wLength={hdr7,hdr6}.

### 3.3 wValue / wIndex observable behavior
- hdr0..hdr7 have **no reset**. `wValue` and `wIndex` are **X from power-up until the first header capture**
  **[sim]**. They keep their value across `rst_i` and bus reset.
- They change only during GET_HDR, byte by byte. Header byte k = 2, 3, 4, 5 maps to wValue[7:0], wValue[15:8],
  wIndex[7:0], wIndex[15:8].
  - From the edge after byte k-1 is final until byte k is final, the byte tracks u10 `dout`: the old content of
    the FIFO slot that byte k will be written to. That is X if the slot was never written since power-up (the
    first 8 SETUPs), otherwise the byte written 64 FIFO bytes earlier. The registered-data model also gives one
    clock of X when the slot is written. **[sim]**
  - Higher bytes keep their old value until their turn, so for about 32 clocks the output mixes new and old
    bytes, e.g. `0x0105`→`0x0005` **[sim]**.
- Final-value timing **[sim]**: header byte k is final at the edge **14 clocks after the DUT first samples the
  last bit-time (including stuffing) of packet byte k+3**, i.e. the byte two positions after it (the PID is
  packet byte 0, CRC16 bytes are 9 and 10). With a write-through FIFO it is 13 clocks **[sim]**. For an 8-byte
  SETUP, header byte k is final 32*(7-k) clocks before v_set_int rises, plus 4 per stuffed bit in between. So
  wIndex[15:8] is final 2 byte-times before v_set_int and wValue[7:0] 5 byte-times before **[sim]**.
- After the header is complete they stay stable until the next GET_HDR, which begins at the next accepted
  `ctrl_setup`. A SETUP to ANY address enters GET_HDR, but the outputs change only when bytes reach u10.
- Checker note: the transient values depend on the FIFO model and on old memory contents. Either specify the
  FIFO exactly (registered read, `dout = mem[rp]` delayed one clock, X or zero init), or mask wValue/wIndex
  while a header is being received.

### 3.4 Request decode (usb1_ctrl.v:375-469)
At the edge after `hdr_done` (cycle E+10 for the SETUP DATA0 packet, **[sim]**), exactly one of these one-cycle
flags is set (:404-458). They check only `bRequest` and the type field `bmRequestType[6:5]`:

| flag | bRequest | type | | flag | bRequest | type |
|---|---|---|---|---|---|---|
| get_status | 0x00 | 0 std | | set_config | 0x09 | 0 |
| clear_feature | 0x01 | 0 | | get_interface | 0x0A | 0 |
| set_feature | 0x03 | 0 | | set_interface | 0x0B | 0 |
| set_address | 0x05 | 0 | | synch_frame | 0x0C | 0 |
| get_descriptor | 0x06 | 0 | | **v_set_int** (output) | 0x0F | 2 vendor |
| set_descriptor | 0x07 | 0 | | **v_set_feature** (output) | 0x03 | 2 |
| get_config | 0x08 | 0 | | v_get_status | 0x00 | 2 |

- The direction bit, the recipient (except in GET_STATUS), wIndex, and wLength (except in GET_DESCRIPTOR) are
  ignored.
- Anything else, including class requests (type 1), reserved type 3, and undefined standard codes 0x02, 0x04,
  0x0D+: `config_err` is high in cycle E+11 (:461-466), `send_stall` in E+12 (:468-469), and the PE latch
  `send_stall_r` from E+13 (usb1_pe.v:587-594) **[sim]**. The FSM stays in IDLE. See 4.7 for what the STALL
  does.
- `v_set_int`/`v_set_feature` pulse even if the device did not ACK the SETUP: bad CRC16, CRC5 error, or a
  stalled handshake **[sim t2b, t2f]**.

## 4. usb1_ctrl: main FSM and data engines

### 4.1 State machine (usb1_ctrl.v:108-125, :498-685)
State is a 20-bit one-hot register with 18 states, bits 18-19 unused. It resets to IDLE (sync, :498-500).
Defaults every cycle (:510-517): stay; get_hdr=0; data_sel=ZERO_DATA; fifo_we_d=0; in_size_*=0; rom_sel=0.

| State | Outputs | Next state |
|---|---|---|
| IDLE (:522-539) | none | if ctrl_setup → GET_HDR. Then (later ifs win) each request flag → its `_S` state. v_set_int and v_set_feature both → V_SET_INT_S. **ctrl_setup is honored ONLY in IDLE.** |
| GET_HDR (:542-546) | get_hdr=1 | hdr_done → IDLE (the flags arrive one cycle later). |
| GET_STATUS_S (:550-566) | data_sel = ZERO_ONE_DATA if recipient==0, else ZERO_DATA; in_size_2; fifo_we_d=!fifo_full | write_done_r & !fifo_full → WAIT_IN_DATA (2 cycles). |
| V_GET_STATUS_S (:567-576) | VEND_DATA; in_size_2; fifo_we_d=!fifo_full | same, 2 cycles |
| SYNCH_FRAME_S (:651-661) | SYNC_FRAME_DATA; in_size_2 | same, 2 cycles |
| GET_CONFIG_S (:616-626) | CONFIG_DATA; in_size_1 | !fifo_full → WAIT_IN_DATA (1 cycle) |
| GET_INTERFACE_S (:634-643) | ZERO_DATA (0x00); in_size_1 | !fifo_full → WAIT_IN_DATA (1 cycle) |
| CLEAR_FEATURE_S, SET_FEATURE_S, SET_ADDRESS_S, SET_CONFIG_S, SET_INTERFACE_S, V_SET_INT_S | none | → STATUS_IN (1 cycle) |
| SET_DESCRIPTOR_S (:609-614) | none | → **IDLE** (1 cycle; no status tracking) |
| GET_DESCRIPTOR_S (:596-607) | rom_sel=1 if wValue[15:8] ∈ {1,2,3} | other types → IDLE (1 cycle, nothing written). Types 1-3 → IDLE after rom_done (N+2 cycles, N = bytes copied). **Does not wait for the data or status stage.** |
| WAIT_IN_DATA (:669-672) | none | ctrl_in → STATUS_OUT |
| STATUS_IN (:674-678) | in_size_0 (ep0_size ← 0 every cycle) | ctrl_in → IDLE |
| STATUS_OUT (:680-683) | none | ctrl_out → IDLE |

Cycle counts verified **[sim]**: GET_STATUS/V_GET_STATUS 2 cycles, GET_CONFIG 1, GET_DESCRIPTOR(dev, 18) 20
(N+2), config 53 bytes 55, config 9 bytes 11.

Consequences, all **[sim]**:
- A SETUP that arrives while the FSM is in GET_HDR, WAIT_IN_DATA, STATUS_IN, STATUS_OUT or any `_S` state is
  ignored, but its 8 bytes go into u10 (see 4.8).
- WAIT_IN_DATA and STATUS_OUT need exactly one IN and then one OUT. A host that runs GET_STATUS with wLength=0
  (status stage = IN) receives the 2 data bytes as its "status", and the FSM then sits in STATUS_OUT, ignoring
  the next SETUP.
- IN/OUT tokens to EP0 at any address, or with a CRC5 error, advance WAIT_IN_DATA, STATUS_IN and STATUS_OUT.

### 4.2 Data return path (usb1_ctrl.v:331-367)
- `ep0_dout` is a register loaded every cycle from the `data_sel` mux (:339-346); `ep0_we` is registered
  (:348-349). So a byte is selected in cycle c and written into u11 at edge c+2.
- ZERO_DATA: `rom_sel ? rom_data : 0`. ZERO_ONE_DATA: `high_sel ? 1 : 0`. CONFIG_DATA: `{7'b0, configured}`.
  SYNC_FRAME_DATA: `high_sel ? {5'b0, frame_no[10:8]} : frame_no[7:0]`. VEND_DATA:
  `high_sel ? vendor_data[15:8] : vendor_data[7:0]`. `high_sel = write_done_r` (:337).
- Two-byte sequencer (:361-367), no reset: first state cycle high_sel=0, second high_sel=1. The first byte
  written is the "low" choice.
  - **GET_STATUS(device) sends bytes `00 01`**, i.e. wStatus=0x0100, so bit 8 is set instead of bit 0 (bug B4).
    Any other recipient sends `00 00`. **[sim]**
  - V_GET_STATUS sends `vendor_data[7:0]` sampled at **edge E+12** and `vendor_data[15:8]` sampled at **edge
    E+13** (E = SETUP DATA0 EOP). Verified by driving a different vendor_data value every clock **[sim t3]**.
  - SYNCH_FRAME sends `frame_no[7:0]` (E+12) and `{5'b0, frame_no[10:8]}` (E+13), from the last good-CRC SOF,
    e.g. SOF 0x5A3 gives `a3 05` **[sim]**.
  - GET_CONFIG samples `configured` at E+12.

### 4.3 ep0_size (usb1_ctrl.v:351-358)
- No reset, so **X after power-up** **[sim]**. It survives bus reset.
- Priority each edge: in_size_0 → 0 (every STATUS_IN cycle); in_size_1 → 1; in_size_2 → 2; rom_sel →
  `{0, rom_size_d}`. Otherwise it holds. Updated at edge E+12 **[sim]**.
- It sets the EP0 IN packet length through `ep0_cfg[8:0]` and idma `sizd_c` (usb1_idma.v:308-317). The device
  sends min(ep0_size, bytes in u11), and a ZLP when u11 is empty. The X does not reach the bus while u11 is
  empty: an IN before any SETUP returns a clean DATA0 ZLP **[sim p0]**.

### 4.4 ROM read engine for GET_DESCRIPTOR (usb1_ctrl.v:212-280)
- Start/size decode uses only `wValue[11:8]` and `wValue[3:0]` (:223-251). Type 1 → (0x00, 18); type 2 → (0x12,
  53); type 3 with index nibble 0 or ≥4 → (0x47, 4); nibble 1 → (0x50, 10); 2 → (0x60, 10); 3 → (0x70, 10).
  GET_DESCRIPTOR_S first requires `wValue[15:8]` ∈ {1,2,3} in full (:598-603).
- `rom_size_d = min(rom_size_dd, wLength[6:0])` (:253). **Only wLength[6:0] counts** (bug B6) **[sim]**:
  wLength 0→0 bytes, 1→1, 52→52, 53/54/127→53, **128→0, 130→2, 200→53, 256→0, 265→9**.
- Pipeline: `rom_sel` rising (`rom_sel & !rom_sel_r`) loads rom_adr←start and rom_size←rom_size_d (:258-270).
  Each later cycle with `!fifo_full` does rom_adr+1 and rom_size-1. rom_size wraps to 127 on the last cycle,
  which does no harm. The write strobe `fifo_we_rom = rom_sel & fifo_we_rom_r2` is a 2-stage delay of rom_sel
  (:272-278). ROM data is registered (1 cycle), then `ep0_dout` (1 cycle). `rom_done = rom_size==0 & !first`
  (:280).
  - Result: with c0 the first GET_DESCRIPTOR_S cycle (cycle E+11), u11 is written ROM[start..start+N-1] at
    edges c0+4 .. c0+N+3, and the FSM is in IDLE from c0+N+2 **[sim: u11.wp stepped at 604..621 for c0=600,
    N=18]**. N=0 writes nothing.
- Counters: `rom_adr[6:0]` (sync reset 0) and `rom_size[6:0]` (sync reset 0). After a copy, rom_adr holds
  `start+N+1` **[sim]**. Section 5.3 explains why that matters.
- **Bug B9:** `fifo_we_rom` is not gated by `fifo_full`. If u11 fills, rom_adr/rom_size stall but writes
  continue, so a full FIFO is overrun. This needs more than 64 unread bytes in u11, e.g. two 53-byte config
  SETUPs with no IN between. With my FIFO model the FIFO state was corrupted and the next IN returned 43 mixed
  bytes **[sim q3]**. Do not rely on this; it is FIFO-model-dependent.

### 4.5 SET_ADDRESS timing (usb1_ctrl.v:476-491)
- set_address flag in cycle E+10 (SETUP DATA0). At edge E+11, `funct_adr_tmp ← wValue[6:0]` (bit 7 dropped;
  0x85 becomes 5, **[sim]**) and `set_adr_pending ← 1`, unless ctrl_in/out/setup fires in that same cycle, since
  clear has priority (:479).
- `funct_adr ← funct_adr_tmp` on the first **ctrl_in** while pending (:491). That is the edge after the IN
  token's ctrl_in: **edge E+9 of the status-stage IN token** **[sim]**. This happens before the device sends its
  ZLP and before the host's ACK. The ZLP and ACK still complete, because `fsel` for that token was sampled
  before the change.
- ctrl_out or ctrl_setup while pending cancels the change. These, and ctrl_in, are address-agnostic: an IN to
  **another device's EP0** commits our new address, and a following status IN at address 0 then gets no answer
  **[sim t2f]**.
- With no retry handling, if the host loses the ZLP and retries the status IN at the old address, the device no
  longer answers.

### 4.6 configured / addressed / halt (usb1_ctrl.v:176-206)
- `configured` (sync reset) is set by ANY SET_CONFIGURATION, **including wValue=0** **[sim]**. Only rst_i or a
  bus reset clears it. It is visible only through GET_CONFIGURATION, which returns 0x00 or 0x01. Endpoints 1-7
  work whether or not the device is configured (OUT to EP4 at address 0 was ACKed with ep4_we pulses **[sim p0]**).
- `addressed` is set by SET_ADDRESS and never used. `halt` is always 0 (`set_halt=0`, :180).
  CLEAR_FEATURE/SET_FEATURE do nothing; in particular they do not reset data toggles.

### 4.7 STALL mechanism (usb1_ctrl.v:461-469 + usb1_pe.v:587-594, :790-795)
- The PE handshake for the SETUP data is decided in cycle E+8 (OUT2A), **before** the header is decoded (E+9).
  An unsupported request therefore always gets its SETUP **ACKed** **[sim]**.
- `send_stall_r` is armed from E+13. The **next OUT2A on any endpoint** sends STALL instead of ACK/NAK and skips
  the toggle update (UPDATE state).
  - It is cleared by `send_token`, i.e. by any handshake the device sends, including a NAK from an interrupt-IN
    endpoint with an empty FIFO (usb1_pe.v:659-666) **[sim q1]**.
  - The data bytes of the STALLed packet are still written to the endpoint FIFO, e.g. ep4_we pulsed 3 times
    for a STALLed EP4 OUT **[sim q1]**.
- Observed outcomes **[sim]**:
  - Unsupported control **read**: the IN data stage returns a ZLP (or stale u11 data), and the **status OUT is
    STALLed**.
  - Unsupported **no-data** request: the status IN returns a ZLP, so the host sees success. The armed STALL then
    lands on the next SETUP's handshake. That SETUP is still executed, and because the toggle was not updated,
    its IN data stage comes back as DATA0.

### 4.8 EP0 desynchronization (the main hazard for stimulus)
u10 holds raw bytes with no framing. It is cleared only by bus reset or rst_i, and the controller consumes
exactly 8 bytes per accepted `ctrl_setup` (fewer if B1 skips). Any extra or missing byte shifts all later
headers, and B1 makes the drift worse. The same applies to u11: GET_DESCRIPTOR returns to IDLE straight away, so
unread IN data is served first to later requests. Each of these was observed **[sim]** to misparse later
requests (STALLs, or e.g. GET_DESCRIPTOR executed as SET_CONFIGURATION) until a bus reset:

| Trigger | What happens |
|---|---|
| SETUP DATA0 with bad CRC16 (no handshake, host retries) | First copy executed (v_set_int pulsed). FSM in STATUS_IN ignores the retry, whose 8 bytes stay in u10. |
| Duplicate SETUP while in STATUS_IN or WAIT_IN_DATA | Same as above. |
| New SETUP while a GET_STATUS/GET_CONFIG/GET_INTERFACE/SYNCH_FRAME/V_GET_STATUS awaits its IN | The new SETUP is not executed. Its IN returns the old 1-2 bytes. |
| OUT data stage on EP0: SET_DESCRIPTOR, or any vendor/class control write with wLength>0 | Data bytes go to u10 and are parsed as header bytes. |
| SETUP to our address with a CRC5 error | No handshake, but the request IS executed (v_set_int pulsed) and the FSM moves on, so the retry desyncs. |
| SETUP/IN/OUT to **another** address's EP0 | ctrl_setup puts the FSM in GET_HDR (harmless if a real SETUP follows). ctrl_in/ctrl_out advance the status states and commit a pending address. |
| SETUP data that is not 8 bytes | Misalignment. |
| GET_DESCRIPTOR SETUP twice, or aborted (no IN) | u11 keeps the unread copy. The next IN gets the stale bytes, e.g. a cfg9 request returned device-descriptor bytes. |
| Aborted GET_DESCRIPTOR, then a no-data request | Status IN with ep0_size=0 but u11 non-empty: the PA sends a "data" packet from the idma prefetch FIFO, which was never refilled. After the DATA1 PID, **tx_dp/tx_dn were X for 37 bit-times**, then EOP (prefetch memory never written since power-up) **[sim r1]**. Later in a run this would be stale bytes instead of X. |
| IN data stage not ACKed, host retries | The FIFO read is destructive, so the retry gets a **ZLP with the same PID**. There is no retransmission **[sim t2d]**. |

A bus reset (SE0 ≥ ~130 clocks) clears u10/u11, the FSM, funct_adr and configured, and restores normal
behavior **[sim t2j/t2k]**. It does NOT clear wValue/wIndex, ep0_size, the ROM output register, the FIFO
memories, or the PHY. `usb_rst` rose 122-125 edges after SE0 was first sampled (31 fs_ce ticks; the exact
count depends on the DPLL phase). funct_adr and configured cleared 2 edges later. `usb_rst` fell 3 edges after J
returned **[sim]**.

### 4.9 Registers without reset and counters
- usb1_ctrl, no reset: hdr0..7 (X until the first capture; these drive wValue/wIndex); `ep0_size` (X until the
  first request that sets it); `adv`, `rom_sel_r`, `fifo_we_rom_r/_r2`, `ep0_dout`, `ep0_we`, `write_done(_r)`,
  `hdr_done_r`, all request flags, `config_err`, `send_stall` (:256, :273-276, :290, :301-323, :339-367,
  :400-469). Apart from hdr and ep0_size, these settle within 2-4 edges because their inputs come from reset
  state.
  - **v_set_int and v_set_feature are X for the first 2 edges** even with rst_i low from time 0, and are 0 from
    edge 3 **[sim p0]**. Hold rst_i low for at least 4 clocks and start comparing after that.
- With sync reset (rst_local): addressed, configured, halt, rom_adr, rom_size, le, set_adr_pending,
  funct_adr_tmp, funct_adr, state.
- Counters: `le` (8-bit one-hot shift), `rom_adr` (7-bit up), `rom_size` (7-bit down, wraps),
  `write_done/_r` (2-step sequencer).
- usb1_rom1: `dout` has no reset. With rst_i low from time 0 it is X until edge 3, then 0x12: edge 1 loads
  rst_local, edge 2 rom_adr=0, edge 3 dout=ROM[0] **[sim]**.

## 5. usb1_rom1 (descriptor ROM)

### 5.1 Implementation (usb1_rom1.v:59-243)
`always @(posedge clk) case(adr)`: registered output with one cycle of latency (:66-67). There is **no
default** (:240 commented out), so for addresses 0x47-0x7F `dout` **holds its previous value**. The string
descriptors at 0x47-0x79 are commented out (:173-235).

### 5.2 Contents, decoded (addresses in hex). Verified on the bus **[sim]**
Raw bytes:
```
00: 12 01 00 01 ff 00 ff 40 34 12 78 56 10 00 00 00
10: 00 01 09 02 35 00 01 01 00 40 00 09 04 00 00 05
20: ff 01 ff 00 07 05 81 01 00 01 01 07 05 02 01 00
30: 01 01 07 05 83 02 40 00 01 07 05 04 02 40 00 01
40: 07 05 85 03 40 00 01                            (0x47-0x7F: no entry, dout holds)
```
- **Device** (0x00-0x11, 18 bytes, :73-90): bLength 18, type 1, **bcdUSB 0x0100 (USB 1.0)**, class 0xFF,
  subclass 0x00, protocol 0xFF, bMaxPacketSize0 64, idVendor 0x1234, idProduct 0x5678, bcdDevice 0x0010,
  iManufacturer/iProduct/iSerial 0, bNumConfigurations 1.
- **Configuration** (0x12-0x1A, :95-103): bLength 9, type 2, wTotalLength 53 (9+9+5×7), bNumInterfaces 1,
  bConfigurationValue 1 (commented "number of configurations" at :100), iConfiguration 0, **bmAttributes 0x40
  (self-powered; reserved bit 7 is not set, as USB 1.1 requires)**, bMaxPower 0.
- **Interface** (0x1B-0x23, :108-116): number 0, alt 0, bNumEndpoints 5, class 0xFF, subclass 0x01, protocol
  0xFF, iInterface 0.
- **Endpoints** (7 bytes each):

  | Address | bEndpointAddress | Type | wMaxPacketSize | bInterval | Lines |
  |---|---|---|---|---|---|
  | 0x24 | 0x81 (EP1 IN) | iso (0x01) | 256 | 1 | :121-127 |
  | 0x2B | 0x02 (EP2 OUT) | iso | 256 | 1 | :132-138 |
  | 0x32 | 0x83 (EP3 IN) | bulk (0x02) | 64 | 1 | :143-149 |
  | 0x39 | 0x04 (EP4 OUT) | bulk | 64 | 1 | :154-160 |
  | 0x40 | 0x85 (EP5 IN) | interrupt (0x03) | 64 | 1 | :165-171 |

  These describe the ROM only. The real endpoint behavior comes from the `epN_cfg` inputs, which the test
  must tie to match.
- Define inconsistency: `ROM_SIZE2A`=4 (usb1_defines.v:83), while the commented-out language-ID descriptor has
  bLength 6 (:178).

### 5.3 What string requests return (bug B8)
GET_DESCRIPTOR(type 3) still copies `min(4 or 10, wLength[6:0])` bytes from 0x47/0x50/0x60/0x70. All of them
are unassigned, so every byte equals the held ROM output H, repeated. **[sim]**
- H = ROM[A], where A is the last address ≤ 0x46 that rom_adr presented.
- After reset H = ROM[0] = 0x12. After a device-descriptor copy of N bytes, H = ROM[N+1] (N=18 gives 0x02). After
  a config copy of N bytes, H = ROM[0x13+N] if 0x13+N ≤ 0x46, else ROM[0x46] = 0x01. String copies and
  unsupported types do not change H.
- Examples **[sim]**: `01 01 01 01` after a config-255 read; `02 02 02 02` after a device-64 read; index nibble
  1-3 gives 10 bytes.

## 6. What the host sees for each request (all **[sim]** unless noted)
Status column, for a correct host sequence:
- Control read: SETUP → ACK; IN → DATA1 + data; host ACK; OUT DATA1 ZLP → ACK.
- No-data: SETUP → ACK; IN → DATA1 ZLP; host ACK.

| Request | Data stage | Status | Side effects |
|---|---|---|---|
| GET_DESCRIPTOR dev (0x80 06 0001) | 18 bytes, one packet | ACK | ep0_size=N, rom_adr=N+1 |
| GET_DESCRIPTOR config (0200) | min(53, wLength[6:0]) bytes, one packet | ACK | |
| GET_DESCRIPTOR string (03xx) | N copies of H (5.3) | ACK | |
| GET_DESCRIPTOR other types (4, 5, 6, 0x11, 0x21) | ZLP (no STALL) | ACK | ep0_size unchanged |
| GET_STATUS (std) | 2 bytes: `00 01` if recipient=0, else `00 00` (direction ignored) | ACK | |
| GET_CONFIGURATION | 1 byte `{0, configured}` | ACK | |
| GET_INTERFACE | 1 byte 0x00 | ACK | |
| SYNCH_FRAME | `frame[7:0], frame[10:8]` | ACK | |
| vendor GET_STATUS (0xC0 00) | `vendor_data[7:0]`@E+12, `vendor_data[15:8]`@E+13 | ACK | |
| SET_ADDRESS / SET_CONFIGURATION / SET_INTERFACE / CLEAR_FEATURE / SET_FEATURE | n/a | ZLP | address commit on status IN; configured=1 |
| vendor 0x0F, vendor SET_FEATURE (0x03) | n/a (must be wLength=0) | ZLP | v_set_int / v_set_feature pulse in cycle E+10 |
| SET_DESCRIPTOR | its OUT data is ACKed and poisons u10 | IN → ZLP | desync |
| Anything else (class, vendor ≠ 00/03/0F, reserved, std 02/04/0D..) | read: ZLP | read: STALL on status OUT; no-data: ZLP, then the next SETUP is STALLed | 4.7 |

- EP0 IN is never NAKed. `txfr_int`=0 for EP0, so an IN gets data or a ZLP (usb1_pe.v:659-671).
- EP0 OUT/SETUP is NAKed only when u10 is full (usb1_pe.v:797-802).
- Measured bus latencies with this BFM **[sim]**:

  | Event | Latency |
  |---|---|
  | ctrl_setup / ctrl_in / ctrl_out (token) | cycle E+8 |
  | FSM step on that token | E+9 |
  | Device handshake starts (tx_oe low) after a DATA packet | E+20 |
  | Device data packet starts after an IN token | E+24 |

## 7. Quirks and likely bugs (one line each)
- B1. Header capture pops 2 bytes per step when u10 has a backlog (usb1_ctrl.v:287 vs :289-299).
- B2. u10/u11 have no framing and no flush except bus reset, so the control pipe desyncs (4.8).
- B3. SETUP is accepted only in IDLE (usb1_ctrl.v:524). The USB spec requires a SETUP to abort any transfer.
- B4. GET_STATUS(device) returns 0x0100, not 0x0001: bytes reversed (usb1_ctrl.v:342, :361-367).
- B5. SET_CONFIGURATION(0) sets configured (usb1_ctrl.v:196-199). There is no deconfigure, and toggles are
  not reset.
- B6. GET_DESCRIPTOR truncates with wLength[6:0] only (usb1_ctrl.v:253).
- B7. Unsupported descriptor type: no STALL, ZLP, stale ep0_size (usb1_ctrl.v:598-603).
- B8. String descriptors: ROM entries removed but the decode is still live, and dout holds, so stale bytes come
  back (usb1_rom1.v:173-240; usb1_ctrl.v:227-249).
- B9. ROM copy writes into a full u11 (usb1_ctrl.v:278).
- B10. The STALL is armed after the SETUP handshake, is endpoint-agnostic, and is consumed by any handshake (4.7).
- B11. ctrl_setup/in/out ignore the address and CRC5 (usb1_pl.v:222-229).
- B12. The address commits on the status IN token, not on its ACK (usb1_ctrl.v:491).
- B13. EP0 IN has no retransmission (destructive FIFO read).
- B14. wLength is ignored for fixed-size replies and the direction bit is ignored everywhere. Control-write data
  stages are unsupported.
- B15. halt is unimplemented (usb1_ctrl.v:180).
- B16. ROM: bcdUSB 1.00, bmAttributes bit 7 clear, bMaxPower 0.
- B17. usb1_core: `ep0_re`/`ep0_we` lack the empty/full guards that EP1-7 have (usb1_core.v:606, :615).
  Underflow is possible if u11 holds fewer bytes than ep0_size (unverified).
- B18. usb1_core: incomplete ep_sel muxes for EP8-15, plus blocking assignments in clocked blocks (2.5).

## 8. Stimulus guidance (host and application)
- **Sequencing.** Half duplex: wait for the device's packet to finish (tx_oe back to 1, then 12 or more clocks)
  before sending. The device receiver is disabled while tx_oe=0 (usb_phy.v:155, usb_rx_phy.v:141), so anything
  sent then is lost.
  - Gaps the BFM used: 8 clocks between consecutive host packets (token→data, IN→ACK); about 16 clocks after a
    device packet.
  - The device answers within about 24 clocks. Its timeouts are about 200 clocks (usb1_defines.v:136, :144).
- **Golden-path control transfers:**
  - SETUP + DATA0 with exactly 8 bytes → expect ACK.
  - Reads: GET_DESCRIPTOR, GET_STATUS, GET_CONFIGURATION, GET_INTERFACE, SYNCH_FRAME, vendor GET_STATUS. Do one
    IN (expect DATA1; send ACK), then OUT DATA1 ZLP. **Always** run the IN data stage for the fixed-size
    requests, even if wLength=0.
  - No-data: SET_ADDRESS, SET_CONFIGURATION, SET_INTERFACE, CLEAR/SET_FEATURE, vendor 0x0F/0x03 with wLength=0.
    Do one IN (expect DATA1 ZLP; send ACK).
  - Never send OUT data to EP0.
- **Coverage targets for this area:**
  - GET_DESCRIPTOR with wLength in {0, 1, 8, 9, 17, 18, 52, 53, 64, 127, 128, 130, 255, 256}.
  - String requests after different previous reads, and types 4/5/6.
  - GET_STATUS with each recipient.
  - SET_ADDRESS to random 7-bit values (and bit 7 set), then traffic at the old and new address.
  - SET_CONFIGURATION 0/1/n, then GET_CONFIGURATION.
  - SOFs with random frame numbers (some with bad CRC5), then SYNCH_FRAME.
  - vendor 0x0F/0x03 with random wValue/wIndex.
  - Vendor GET_STATUS while `vendor_data` changes every clock: this pins edges E+12/E+13.
  - Unsupported requests (class, vendor, reserved), followed by OUT to EP4 and NAK on EP5, to exercise STALL
    arming and consumption.
  - Bus resets at random points, including in the middle of a transfer.
- **Error injection.** Each item in 4.8 desyncs EP0 until a bus reset. Either follow such errors with a bus
  reset (SE0 for at least 140 clocks, then J) before more EP0 traffic, or keep them deliberately and accept a
  long chaotic tail.
  - Errors that do not touch EP0 state are safe at any time: bad CRC5/PID on tokens to EP1-7, bad CRC16 on
    EP1-7 data, and tokens or data to other addresses on EP1-7.
  - Exceptions to "safe": `crc16_err` pulses for any bad data packet, and `ep_sel` and `epN_dout` change for
    everything on the bus.
- **Reset and checker.**
  - Hold rst_i low for at least 4 clocks.
  - Before the first SETUP, wValue/wIndex are X; before the first token, ep_sel is X; before the first data
    byte, epN_dout is X. The checker already skips golden X.
  - Mask or exactly specify wValue/wIndex during header reception (3.3).
- **Application side.**
  - `vendor_data` is read only at E+12/E+13 of a vendor GET_STATUS.
  - Endpoint FIFO models must follow 2.4. epN_cfg must be constant and should match the ROM (5.2).

## 9. Unverified
- The exact original `generic_fifo_sc_a`/`generic_dpram` source (from memory), including the `do` port name.
- Behavior with tokens to EP8-15 (latched muxes).
- Possible u11 underflow (B17).
- B9 overrun details with the real FIFO.
- The bus latencies in sections 4-6 were measured only with this BFM's phase (lines change on the falling
  edge, rx_d=0 during SE0, J for 1 bit after the 2-bit SE0). Other phases or jitter may shift them by about
  1 clock. The PHY notes should define this exactly.

## 10. Minimal host BFM (worked against this PHY **[sim]**)
```python
BIT = 4                                  # clk_i per bit; drive on falling edge
PID = dict(OUT=0xE1, IN=0x69, SOF=0xA5, SETUP=0x2D, DATA0=0xC3, DATA1=0x4B, ACK=0xD2, NAK=0x5A, STALL=0x1E)
def crc5(addr, endp):                    # returns the 5-bit field as stored in token byte 2 bits [7:3]
    v, c = addr | endp << 7, 0x1F
    for i in range(11):
        c = ((c << 1) ^ 0x05) & 0x1F if ((c >> 4) & 1) ^ ((v >> i) & 1) else (c << 1) & 0x1F
    c ^= 0x1F
    return int(f"{c:05b}"[::-1], 2)
def token(addr, ep):                     # 2 bytes after the PID; SETUP addr0 ep0 -> 00 10
    v = addr | ep << 7 | crc5(addr, ep) << 11
    return [v & 0xFF, v >> 8]
def crc16(data):                         # appended low byte first
    c = 0xFFFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    c ^= 0xFFFF
    return [c & 0xFF, c >> 8]
def levels(byts):                        # dp level per bit-time (1=J, 0=K): SYNC + NRZI + stuffing
    bits = [0] * 7 + [1] + [(b >> i) & 1 for b in byts for i in range(8)]
    out, lvl, ones = [], 1, 0
    for b in bits:
        if b == 0: lvl ^= 1; ones = 0
        else: ones += 1
        out.append(lvl)
        if ones == 6: lvl ^= 1; out.append(lvl); ones = 0      # stuffed 0
    return out
# Line drive: each level held 4 clocks as (rx_dp, rx_dn, rx_d) = (l, 1-l, l); then EOP = SE0 (0,0,0)
# for 8 clocks, then J (1,0,1) for 4 clocks; idle J.
# Receive: oversample (tx_dp, tx_dn) every clock while tx_oe=0 plus about 12 clocks; run-length/4 gives bits;
# NRZI-decode from J, drop the bit after six 1s, strip SYNC 00000001, split LSB-first into bytes.
# Bus reset: SE0 (0,0,0) for >= 140 clocks (usb_rst rises 122-125 clocks in).
```
