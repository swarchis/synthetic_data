# PLAN: add the OpenCores USB 1.1 function core as `designs/oc_usb1`

Inputs read for this plan: the four reader notes in this folder (phy.md, packet.md, engine.md, ctrl.md), the RTL in
`experiments/usb_src/`, `scripts/diff_test.py`, `scripts/diffcheck.py`, `scripts/drivers.py`, `scripts/build_tasks.py`,
`scripts/sim.py`, `scripts/testgen.py`, `scripts/spec_checks/README.md`, and `designs/oc_ac97/` (plus oc_sasc, oc_i2c for
in-house tops).

Short names (as in the notes): core = usb1_funct/usb1_core.v, ctrl, pe, pl, pd, pa, idma, utmi = usb1_funct/usb1_*.v;
phy = usb_phy/usb_phy.v, rx = usb_phy/usb_rx_phy.v, tx = usb_phy/usb_tx_phy.v; dt = scripts/diff_test.py,
dc = scripts/diffcheck.py, drv = scripts/drivers.py.

Evidence tags: **[MEAS]** measured by me for this plan (scratch files only, in
`/private/tmp/claude-501/-Users-swarchisk--Downloads-rtl-env/d585e866-5242-44ba-9716-b7543cc59f06/scratchpad/usbplan/`;
nothing written in the repo except this file); **[RTL]** read by me in the source; **[phy]/[packet]/[engine]/[ctrl]**
taken from that reader's notes (their own SIM/CODE tags apply).

---

## 0. Decisions to confirm (recommended defaults)

| # | Question | Recommendation | Reason |
|---|---|---|---|
| D1 | `generic_fifo_sc_a` is missing (core:479, core:498) | Write an **in-house** module with the same name, parameters and ports, so usb1_core.v is unchanged. Semantics in 2.3: guarded reads/writes, output register loaded only on a read. | Any FIFO choice is visible at the top level [ctrl 1.3]. The guarded, load-on-read version should remove (reasoned in 2.3, not yet simulated) the EP0 underflow/X path [engine Q8, ctrl B17], the ROM overrun [ctrl B9] and the stale-memory wValue/wIndex transients [ctrl 3.3]. Fetching the original generic_fifos needs a download (needs your OK) and brings those behaviors back. |
| D2 | Top level | **usb1_core directly**, no endpoint FIFOs in RTL. The application FIFOs for ep1..ep7 live in the stimulus driver. | Keeps all third-party logic unchanged, keeps the epN_* handshake observable (epN_re/epN_we are compared every cycle), and lets the driver put random junk on epN_din outside the read cycle, which kills sampling-time mutants [ctrl 2.4]. An in-house FIFO wrapper would add mutation surface and hide those ports. |
| D3 | epN_cfg | Top-level inputs, **constant per run**, drawn from 3 profiles (5.1). Supported encodings: exactly one of IN/OUT, type INT/ISO/BULK, or `CTRL` alone; max packet size 1..511. Not supported (spec says "not specified", checker never drives): IN and OUT both set, ISO and BULK both set, size 0. | Unsupported combos freeze toggles or send stale prefetch bytes with X CRC [engine 4.1, 7.2]. |
| D4 | Endpoints 8..15 (tokens to them, SOF frames >= 1024) | **Keep**, spec states the hold rule. | Any SOF with frame[10]=1 already sets ep_sel to 8..15 [packet 4.3]; excluding it means restricting frame numbers. Behavior is deterministic [engine 4.2]. |
| D5 | EP0 protocol errors | Allowed, but every "EP0-poisoning" op (list in 4.6) is followed by a **bus reset before the next EP0 token** (any address). No chaotic tails in v1. | A poisoned EP0 stays wrong until bus reset [ctrl 4.8] and some tails send stale prefetch bytes (X at power-up) [ctrl 4.8 row r1]. |
| D6 | Harness | Add a second feedback channel to dt: the golden outputs **settled in the previous cycle** (`prev`), plus a `feedback_names` list. Old drivers unchanged. | Needed for exact app FIFO modeling (section 3). |
| D7 | Spec style | Same as AC'97: every rule stated (tables + equations for PHY), derived timing summaries checked against the spec model. | House rule; a prose-implied variant can be made later if we want a harder version. |

---

## 1. What I verified for this plan

- **[MEAS] The flattened core works in the existing harness.** I concatenated the 15 RTL files (one `timescale`,
  usb1_defines.v once, all `` `include `` lines removed) plus a scratch FIFO prototype (5,613 lines, 163 KB) and ran
  `diffcheck.diff_check(golden, golden)` in the `rtl-env` image: compile, port parsing (`grade.interface`) and module
  renaming all worked, status `pass`. The implicit nets (`idma_re`, `idma_we`, `ep0_full`, `ep0_empty`, `int_upid_set`)
  are fine because dc's wrapper sets `` `default_nettype wire `` (dc:84).
- **[MEAS] Harness speed on usb1_core (49 inputs incl. clock and reset, 34 outputs):** 6,000 cycles in 1.59 s with an idle bus; 30,000 cycles
  in 8.09 s with random toggling on rx_dp/rx_dn/rx_d. About **3,700 cycles/s**; Python per-cycle overhead dominates, not
  the RTL. A reactive USB driver will cost more per cycle; I assume 2,500-3,500 cycles/s until measured.
- **[MEAS] CVDP contamination check:** `~/Downloads/cvdp_benchmark/data/NOTICE` lists only `cvdp_agentic_heavy_usb_cdc`
  from github.com/ulixxe/usb_cdc (MIT, a different USB core). The local data file has no `usb1_*`/`usb_phy`/`usb_rx_phy`
  module names; its only "USB" hits are an IR-remote device code. The agentic dataset is not on disk, so the usb_cdc
  problem text itself was not inspected (different repo, different code).
- **[RTL] License:** every RTL file except timescale.v carries "Copyright (C) 2000-2002 Rudolf Usselmann" with the same
  permissive notice as oc_sasc/oc_ac97. CVS revisions: usb1_core 1.2 (2002-10-11), usb1_ctrl/defines/idma/pd/pl 1.2-1.3
  (2002-09-25), crc5/crc16/fifo2/pa/pe/rom1/utmi_if 1.1.1.1 (2002-09-19), usb_phy 1.4 (2003-10-21), usb_rx_phy 1.5 and
  usb_tx_phy 1.4 (2004-10-19). **Not verified:** the upstream URL/commit these copies came from (README.txt points to
  opencores.org/cores/usb1_funct). NOTICE.md needs it; confirming means fetching the upstream repo (needs your OK).
- **[RTL] Feedback timing in dt:** the driver's feedback is read at dt:138, after the falling edge and before the driver
  writes its inputs, so it reflects the state after the last rising edge **combined with the previous cycle's driver
  inputs**. That is exact for registered outputs (tx_dp, tx_dn, tx_oe, usb_rst) but not for outputs that are
  combinational in driver inputs: `epN_re = idma_re & (ep_sel==N) & !epN_empty` (core:607-613) and
  `epN_we = idma_we & (ep_sel==N) & !epN_full` (core:616-622). The values read at ReadOnly (dt:143-147) are the ones the
  next rising edge acts on. Hence D6.
- **[RTL] Delay and ifdef inventory:** all 382 delays are the `<= #1` form (space or tab before the RHS); `ifdef` sites are USB1_BF_ENABLE (idma:175-194,
  202-233), USBF_DEBUG/USBF_VERBOSE_DEBUG ($display only, idma:236-242, pe:629-827), USB_ASYNC_REST (phy:164 and 7 sites in
  rx, 19 in tx). None of these macros is defined (defs:67-71).

---

## 2. Top level and packaging

### 2.1 Folder `designs/oc_usb1/`

| File | Content |
|---|---|
| `usb1_core.v` | One file: `` `timescale 1ns / 10ps``, then usb1_defines.v's macros once, then each source file with its original header, in this order: usb_phy, usb_rx_phy, usb_tx_phy, usb1_utmi_if, usb1_crc5, usb1_crc16, usb1_pd, usb1_pa, usb1_fifo2, usb1_idma, usb1_pe, usb1_pl, usb1_rom1, usb1_ctrl, usb1_core, then the in-house `generic_fifo_sc_a` under a `// ---- in-house (rtl-env founders) ----` banner. |
| `NOTICE.md` | Source, revisions (section 1), the list of changes below, the Usselmann notice, "generic_fifo_sc_a is in-house, not the OpenCores generic_fifos module", contamination check result. |
| `meta.json` | `"top": "usb1_core"`, `"kind": "multi_module"`, `"build": {"presample_per_op": 25, "multi_k": [2,3,4], "multi_per_k": 10, "multi_cross_module": true, "holes_per_kind": 4, "timeout": 1200}`. |
| `diff.json` | Section 6.1. |
| `spec.md` | Section 8. |

Mechanical changes (same policy as oc_ac97/oc_sasc NOTICE files), and nothing else:
1. Remove `` `include `` lines; keep one `timescale`; macros from usb1_defines.v once at the top (usb1_pl.v uses
   `USBF_HMS_DEL` without an include [packet 10], so order matters).
2. Resolve configuration ifdefs for this build: USB1_BF_ENABLE undefined (keep the `else` branches: `ep_empty_int = ep_empty`,
   `dropped_frame <= 0`, `misaligned_frame <= 0`), USB_ASYNC_REST undefined (keep `always @(posedge clk)`), drop the
   USBF_DEBUG/USBF_VERBOSE_DEBUG blocks. This removes dead block-frame code that would only produce unkillable mutants.
3. Remove the 382 `#1` delays (regex `<=\s*#1\s*` -> `<= `). Pure NBA everywhere removes the mixed-delay hazards the readers
   flagged (pl:264 `rx_data_st` and ctrl:500 `state` have no `#1` while their neighbors do [packet 10, ctrl 2.5]).
   Blocking assignments remain only in core:575-596 (`ep_bf_en`, `ep_bf_size`); after step 2 nothing reads them, so no race.
4. Keep CVS logs or trim them (license only requires the notice and disclaimer). Trimming saves roughly 20-30 KB of
   prompt per task; decide when packaging.
5. No `begin_keywords` needed: the flattened file compiled under the harness's -g2012 build [MEAS].

Checks after packaging: `iverilog -g2012 -Wall` (expect only the known implicit-net and `4'h00` warnings [ctrl 1.4]),
golden-vs-golden diff pass, and the encoder/decoder vectors in 7.1.

### 2.2 Why not a wrapper (D2), and what the wrapper would have been

A wrapper `usb1_sys` with seven in-house FIFOs (app push/pop ports, levels) would make the application side trivially
drivable with InputGen rules and would need no harness change. Rejected for v1 because: (a) it adds roughly 7 x 30 lines of
in-house mutation surface; (b) the core's own handshake (`epN_re` timing, the "byte in the cycle after epN_re" rule,
`epN_full` gating per byte) becomes internal, and only its effects on the app ports are compared; (c) junk on `epN_din`
outside the read cycle is impossible behind a real FIFO. The wrapper stays the fallback if the reactive app model proves
fragile.

### 2.3 In-house `generic_fifo_sc_a` (exact semantics; spec states them)

Port list identical to the instance (core:479-515): `clk, rst, clr, din, we, dout, re, full, empty, full_r, empty_r,
full_n, empty_n, full_n_r, empty_n_r, level`, parameters `dw, aw, n` (instance `#(8,6,0)`).

- 2^aw = 64 entries, `cnt` 0..64. `empty = (cnt == 0)`, `full = (cnt == 64)`, both combinational from registers.
- At a rising edge: if `!rst | clr`: cnt, pointers and `dout` cleared to 0. Else a write happens iff `we & !full`
  (stores `din`), a read happens iff `re & !empty` (`dout <= oldest byte`); both may happen in one cycle.
- `dout` changes **only** on a read (or clear). Memory needs no reset (only written slots are ever read).
- Unused outputs (`full_r`, `empty_r`, `full_n`, `empty_n`, `full_n_r`, `empty_n_r`, `level`) tied to 0.

Expected consequences (my reasoning from the RTL, **not simulated**; verify during bring-up 7.2 and pin in the spec model).
They replace the readers' stand-in-specific findings:
- u11 (EP0 IN) underflow from the ungated `ep0_re` (core:606) becomes a no-op, so EP0 should behave like ep1..7 with the
  core's empty gate (the extra prefetch write gets a copy of the last byte, which the readers saw is not sent for ep1..7
  [engine 7.2]). No X on the bus from this path.
- u11 overrun by the ROM copy (ctrl:278, B9) drops the writes made while full; rom_adr/rom_size hold while full
  (ctrl:263, 270). Unreachable anyway under D5.
- While `le[K]` is set (ctrl waiting for header byte K, ctrl:292-323), `hdrK` follows u10's output register, which holds
  the **last byte read**: header byte K-1 of the same SETUP for K >= 1; for K = 0 the previous SETUP's last byte, or 0
  after reset/clear. Header registers not yet reached keep their old values. No dependence on old FIFO memory. The exact
  edges come from the spec model (the readers' "14 clocks after byte k+2" [ctrl 3.3] used a different FIFO).

### 2.4 Who drives every top-level port in the checker

| Port(s) | Driven by | Rule |
|---|---|---|
| clk_i | harness clock | period 10 ns (value irrelevant) |
| rst_i | harness reset | active 0, 6 cycles at start, random 1-2 cycle pulses at 1e-5/cycle |
| rx_dp, rx_dn, rx_d | UsbDriver host side | J idle from cycle 0; packets; echo of the device while golden tx_oe=0 |
| phy_tx_mode | UsbDriver | constant per run, 0 or 1 |
| ep1..7_cfg | UsbDriver | constant per run from the profile |
| ep1..7_din, ep1..7_empty, ep1..7_full | UsbDriver app side | reactive FIFO models (section 5) |
| vendor_data | InputGen `random` | new value every cycle (pins the two sampling edges [ctrl 4.2]) |
| ep1..7_bf_en, ep1..7_bf_size | InputGen `random` | ignored by the build; random checks "ignored" |
| all 34 outputs | compared every cycle | no masks (wValue/wIndex are deterministic with 2.3) |

---

## 3. Harness changes (small, backward compatible)

dt (`scripts/diff_test.py`):
1. Driver selection (dt:89-90): add `UsbDriver(CFG["usb"], rng) if CFG.get("usb")`.
2. Keep `prev = None`; after the ReadOnly read of outputs (dt:146-147) set `prev = {o: env[o] for o in OUTPUTS}`.
3. Feedback (dt:138): read only `getattr(drv, "feedback_names", OUTPUTS)`; call `drv.step(fb, prev)` when
   `getattr(drv, "wants_prev", False)`, else unchanged. Existing drivers consume the RNG exactly as before, so hidden-check
   streams of existing seeds do not change. Regression: rerun dc golden-vs-golden on the 18 seeds that have a diff.json and
   one known mutant per seed; results (including the first mismatch cycle) must be identical.
4. Optional speedup (measure first): cache input/output handles once per run; skip writing an input whose value did not
   change. No semantic change.

dc (`scripts/diffcheck.py`): copy the new driver module into the work dir if it lives in its own file (dc:118-119), and
make the visible check length configurable (`cfg.get("visible_cycles", 1500)` at dc:107). 1,500 cycles is about one
control transfer on USB, so agent-mode visible checks would test nothing; use ~20,000.

---

## 4. USB host driver (new code: `scripts/usb_host.py`, imported by drivers.py)

### 4.1 Structure and per-cycle order

```
UsbDriver
  wants_feedback = True;  wants_prev = True
  feedback_names = ["tx_oe", "tx_dp", "tx_dn", "usb_rst"]     # registered outputs: exact in the current cycle
  .profile, .mode (phy_tx_mode), .se0_rxd ("zero" | "hold" | "one"), .jitter   # chosen per run
  .line   Line      -- level queue -> (rx_dp, rx_dn, rx_d) each cycle
  .mon    Monitor   -- samples golden tx_* while tx_oe = 0, decodes the device packet when tx_oe rises
  .host   Host      -- transaction sequencer (generators), owns protocol bookkeeping
  .app    App       -- ep1..7 IN/OUT FIFO models

step(fb, prev):
  app.observe(prev)                      # pops/pushes that the last rising edge performed (prev = settled values)
  oe = fb.tx_oe (X -> 1)
  pkt = mon.step(oe, fb.tx_dp, fb.tx_dn, mode)
  if oe == 0:                            # device drives the bus
      if line.mid_packet: line.abort(); host.rx_suspect = True     # unexpected: should not happen
      pins = echo(fb.tx_dp, fb.tx_dn)     # same-cycle echo of the bus level
  else:
      if pkt: line.deliver(pkt)          # resumes a pending ("listen", ...)
      pins = line.next(host)             # pulls the next action from the host generator when idle
  return {rx_dp, rx_dn, rx_d = pins, phy_tx_mode, ep*_cfg} | app.drive(host.events)
```

`reset()` (called by dt every reset cycle): line drives J, monitor cleared, host restarts at `attach()`, host believes
address 0 and unconfigured. App queues are not touched (rst_i does not reach the application).

### 4.2 Line layer

- Levels: J = (1,0,1), K = (0,1,0), SE0 = (0,0, rx_d by run convention: 0 / hold last / 1), SE1 = (1,1, hold). Data is
  taken from rx_d only and framing from rx_dp/rx_dn only [phy 2], so they must stay consistent except in deliberate
  "inconsistent rx_d" errors.
- Bit timing: 4 cycles per bit. Phase diversity comes from idle gaps of any length (not multiples of 4); the DPLL locks
  within the first SYNC transitions [phy 3.2]. Drift mode (per packet, p ~0.15): at most one 3- or 5-cycle bit per 8 bits
  (12/12 phases received [phy 3.3]); a rare "excess jitter" error (every 2nd bit 5 cycles) is a framing error.
- Echo while golden tx_oe = 0: J/K/SE0 from (tx_dp, tx_dn) per phy_tx_mode (mode 1: 10=J, 01=K, 00=SE0; mode 0: tx_dn=1
  is SE0, else tx_dp=1 is J, 0 is K). Same-cycle echo changed no golden output on clean traffic [phy 9.5, e14] and is the
  only stimulus that kills mutants of the rx_en/lock_en gating (phy:155, rx:141). Caveat (my reading of rx:349-358, not
  simulated): while the receiver is stuck (H2) the device can still answer a token [packet 13.2], and the echoed device
  EOP can then end the stuck state, so echo is not invisible there. Deterministic; follows from the RX rules.
- Glitches (idle only, low rate): 1-cycle rx_dp low, 1-cycle rx_dn high, 1-2 cycle rx_d pulses, 1-cycle K, SE1. Effects
  are exact consequences of the filters [phy 2].

### 4.3 Packet encoder (bit-exact; error knobs default off)

```python
J, K, SE0, SE1 = "J", "K", "SE0", "SE1"
PID = dict(OUT=0x1, IN=0x9, SOF=0x5, SETUP=0xD, DATA0=0x3, DATA1=0xB, DATA2=0x7, MDATA=0xF,
           ACK=0x2, NAK=0xA, STALL=0xE, NYET=0x6, PRE=0xC, SPLIT=0x8, PING=0x4, RES=0x0)

def pid_byte(name, bad_check=False):            # check nibble is ignored by pd (pd:193) but must be legal by default
    c = PID[name]
    return (c | (~c & 0xF) << 4) ^ (0x80 if bad_check else 0)

def crc5(v11):                                   # init 1F, poly 05, LSB-first input, inverted
    c = 0x1F
    for i in range(11):
        c = (c >> 1) ^ 0x14 if (c ^ (v11 >> i)) & 1 else c >> 1
    return ~c & 0x1F

def crc16(data):                                 # init FFFF, poly 8005 (reflected A001), inverted, low byte first
    c = 0xFFFF
    for b in data:
        for i in range(8):
            c = (c >> 1) ^ 0xA001 if (c ^ (b >> i)) & 1 else c >> 1
    return ~c & 0xFFFF

def token(name, addr, ep, crc_xor=0, bad_check=False):
    v = (addr & 0x7F) | (ep & 0xF) << 7
    return [pid_byte(name, bad_check), v & 0xFF, v >> 8 | (crc5(v) ^ crc_xor) << 3]

def sof(frame, crc_xor=0):
    v = frame & 0x7FF
    return [pid_byte("SOF"), v & 0xFF, v >> 8 | (crc5(v) ^ crc_xor) << 3]

def data(name, payload, crc_xor=0):
    c = crc16(payload) ^ crc_xor
    return [pid_byte(name)] + list(payload) + [c & 0xFF, c >> 8]

def encode(byts, e={}):
    """bytes (PID first) -> [(level, cycles)]; e: sync=6, sync_flip=m, flip_bit=i, extra_bits=[...],
       drop_bits=n, skip_stuff=n (omit the n-th stuff bit), se0_cycles, eop_j_cycles, no_eop"""
    sync = [0] * 5 + [1] if e.get("sync") == 6 else [0] * 7 + [1]
    if "sync_flip" in e: sync[e["sync_flip"]] ^= 1
    bits = sync + [(b >> i) & 1 for b in byts for i in range(8)]
    if "flip_bit" in e: bits[len(sync) + e["flip_bit"]] ^= 1        # corrupt after the CRC was computed
    bits = bits[:len(bits) - e.get("drop_bits", 0)] + e.get("extra_bits", [])
    wire, ones, nst = [], 0, 0
    for b in bits:                                                  # stuffing counts from SYNC's final 1
        wire.append(b); ones = ones + 1 if b else 0
        if ones == 6:                                               # incl. after the very last CRC bit
            nst += 1
            if nst != e.get("skip_stuff"): wire.append(0)
            ones = 0
    lv, out = J, []
    for b in wire:                                                  # NRZI from idle J: 0 toggles, 1 holds
        if b == 0: lv = K if lv == J else J
        out.append((lv, 4))
    if not e.get("no_eop"):
        out += [(SE0, e.get("se0_cycles", 8)), (J, e.get("eop_j_cycles", 4))]
    return out
```

Unit vectors (must pass before anything else) [phy 13, packet 6]: SETUP(0,0) = `2D 00 10`; DATA0
`80 06 00 01 00 00 40 00` -> CRC bytes `DD 94`; SOF 0x5A3 = `A5 A3 E5`; device data `11 22 33` -> `86 8F`; ZLP -> `00 00`.
**[MEAS]** The code blocks in 4.3 and 4.4, extracted from this file as written, pass all five vectors and 800
encode -> decode round trips (both phy_tx_modes, payloads rich in 0xFF/0x7F/0xFE) (`.../scratchpad/usbplan/plan_code.py`).
Not yet checked against the RTL receiver itself; that is bring-up step 7.2.

### 4.4 Device packet monitor

```python
def bus(dp, dn, mode):
    if mode: return {(1, 0): J, (0, 1): K, (0, 0): SE0}.get((dp, dn), SE1)
    return SE0 if dn else (J if dp else K)

def decode(trace):                    # one level per cycle while tx_oe = 0 ("X" if golden was X)
    if "X" in trace: return {"ok": False, "x": True}          # must never happen in the final stimulus (R2)
    s = next((i for i, l in enumerate(trace) if l == K), None)
    if s is None: return {"ok": False}
    lv = [trace[i] for i in range(s + 2, len(trace), 4)]       # device bits are exactly 4 cycles [phy 9.2]
    lv = lv[:lv.index(SE0)] if SE0 in lv else lv
    bits, prev = [], J
    for l in lv: bits.append(1 if l == prev else 0); prev = l
    out, ones = [], 0
    for b in bits:
        if ones == 6: ones = 0; continue                       # drop stuffed 0
        out.append(b); ones = ones + 1 if b else 0
    body = out[8:]                                             # strip SYNC 00000001
    byts = [sum(body[8 * k + i] << i for i in range(8)) for k in range(len(body) // 8)]
    return {"ok": bool(byts), "pid": byts[0] & 0xF if byts else None, "bytes": byts}
```

The device may omit its final stuff bit [phy 9.4]; the decoder does not care. Payload/CRC are kept for bookkeeping and
coverage only; the checker compares pins, not decoded bytes.

### 4.5 Transaction sequencer

Actions a host op can yield: `("drive", levels)`, `("idle", n)`, `("listen", limit)`. `listen` drives J/echo and returns
the decoded device packet, or `None` if tx_oe stayed 1 for `limit` cycles after the host's last EOP (`limit` = 40: the
device starts at about E+13 for handshakes and E+17 for data, E = first J cycle after the host SE0 [packet 8]).

```python
class Host:
    def main(self):
        yield from self.attach()                      # idle J 20-60, bus reset, idle
        yield from self.enumerate()                   # GET_DESC(dev, 8|18|64), SET_ADDRESS(rand 1..127),
                                                      # GET_DESC(cfg, 9), GET_DESC(cfg, 53|255), SET_CONFIGURATION(1)
        while True:
            if self.rx_suspect: yield from self.resync()          # SE0 64-100 cycles, then J
            op = self.pick()                                      # weights from diff.json, rotating phases (4.7)
            if op.ep0 and not self.ep0_clean: yield from self.bus_reset()
            yield from op.run(self)
            yield ("idle", self.gap())                            # 0-16 cycles, any phase; rare long gaps

    def send(self, byts, e={}):
        yield ("drive", self.timing(encode(byts, e)))
        if e.get("framing"): self.rx_suspect = True              # stuff/SYNC/EOP errors may leave RxActive stuck

    def bus_reset(self, n=None):                                 # n >= 140 sure; sweeps use 110-135
        yield ("drive", [(SE0, n or self.rng.randint(140, 220)), (J, self.rng.randint(8, 40))])
        self.addr, self.ep0_clean, self.rx_suspect = 0, True, False
        self.in_pid.clear(); self.out_pid.clear()                # device toggles back to DATA0

    def control(self, req, reads, err={}):           # req = 8 setup bytes; reads = request returns data
        yield from self.send(token("SETUP", self.addr, 0, **err.get("tok", {})))
        yield ("idle", self.rng.randint(4, 24))
        yield from self.send(data("DATA0", req, **err.get("data", {})))
        hs = yield ("listen", 40)                    # ACK, STALL (armed by an earlier unsupported request), NAK, none
        if hs is None or hs["pid"] not in (0x2, 0xE):            # not taken (or NAK: u10 full): EP0 now out of step
            self.ep0_clean = False; return                       # a retry would desync [ctrl 4.8]
        if reads:                                    # exactly one IN, then OUT ZLP, whatever wLength says [ctrl 4.1]
            yield ("idle", self.gap())
            yield from self.send(token("IN", self.addr, 0))
            pkt = yield ("listen", 40)
            if pkt and pkt["pid"] in (0x3, 0xB): yield from self.ack(pkt)
            yield ("idle", self.gap())
            yield from self.send(token("OUT", self.addr, 0))
            yield ("idle", self.rng.randint(4, 24))
            yield from self.send(data("DATA1", []))
            yield ("listen", 40)                     # ACK, or STALL for an unsupported read [ctrl 4.7]
        else:                                        # no-data: status IN, expect DATA1 ZLP
            yield ("idle", self.gap())
            yield from self.send(token("IN", self.addr, 0))
            pkt = yield ("listen", 40)
            if pkt and pkt["pid"] in (0x3, 0xB):
                yield from self.ack(pkt)
                if req[1] == 0x05: self.addr = req[2] & 0x7F           # commits at the IN token [ctrl 4.5]

    def data_in(self, ep):
        self.app.plan_in(ep, self)                   # how many bytes, and pushes timed around this token's EOP
        yield from self.send(token("IN", self.addr, ep))
        pkt = yield ("listen", 40)                   # DATA, ZLP, NAK (INT empty), or none
        if pkt and pkt["pid"] in (0x3, 0xB) and not self.iso(ep): yield from self.ack(pkt)

    def data_out(self, ep, n):
        pid = self.out_pid.get(ep, "DATA0")
        if self.rng.random() < 0.1: pid = self.rng.choice(["DATA0", "DATA1", "DATA2", "MDATA"])  # wrong toggle
        yield from self.send(token("OUT", self.addr, ep))
        if self.device_answers_token(ep):           # cfg says IN: device sends data to an OUT token [engine 4.1]
            pkt = yield ("listen", 40)
            if pkt: return
        yield ("idle", self.data_gap())             # 4-40; sweep around the tx_data timeout (4.6 boundary sweeps)
        yield from self.send(data(pid, self.app.out_payload(ep, n)))
        hs = yield ("listen", 40)                   # ACK / NAK (full at the decision cycle) / STALL / none
        if hs and hs["pid"] == 0x2: self.out_pid[ep] = "DATA1" if pid == "DATA0" else "DATA0"

    def ack(self, pkt):
        r = self.rng.random()
        if r < 0.85: yield ("idle", self.rng.randint(0, 40))
        elif r < 0.93: return                       # no ACK: device times out, toggle and data are lost [engine Q9]
        else: yield ("idle", self.rng.randint(55, 85))   # straddles the rx_ack timeout (SYNC start ~70) [engine 5.4]
        yield from self.send([pid_byte("ACK")])
```

Bookkeeping the host keeps: `addr`, `configured`, IN/OUT toggles per endpoint (host view), `ep0_clean`, `rx_suspect`,
`missed` (expected responses that did not come; at 3 in a row: bus reset and re-enumerate). The host never needs to be
right about the device: inputs depend only on golden outputs, so any golden behavior is a valid differential test. It
needs to be right often enough that the run keeps exercising real transactions; coverage counters (4.8) show that.

### 4.6 Scenario catalog (weights in diff.json)

| Op | What | Notes |
|---|---|---|
| control (clean) | GET_DESCRIPTOR dev/cfg with wLength in {0,1,8,9,17,18,52,53,64,127,128,130,255,256}; string (03xx, index 0-4) and other types (4,5,6,0x21); GET_STATUS recipient 0/1/2; GET_CONFIGURATION; GET_INTERFACE; SYNCH_FRAME after SOFs; SET_ADDRESS (incl. bit 7 set); SET_CONFIGURATION 0/1/n; SET_INTERFACE; CLEAR/SET_FEATURE; vendor GET_STATUS (0xC0 00); vendor 0x0F and vendor SET_FEATURE with random wValue/wIndex | [ctrl 3.4, 4.2-4.6, 8] |
| unsupported request | class/reserved types, std 0x02/0x04/0x0D+; then OUT to an OUT endpoint, or a NAK from an empty INT IN, or the next SETUP | STALL latch arming/consumption [engine 5.5, ctrl 4.7]. After a STALLed SETUP the host still runs that request's stages (the core executed it), which keeps EP0 in step. |
| data IN | every endpoint 1..7, app fill 0/1/2/max-1/max/max+1/random; pushes timed at E-4..E+6 around the IN token | NAK vs ZLP vs data sample points [engine 7.2] |
| data OUT | lengths 0..max+3 (max not enforced [engine Q11]); payloads with 0xFF/0x7F/0xFE runs; app OUT depth hitting exactly-full and drain-at-decision cases | [engine Q3] |
| ISO | ISO IN (no ACK), ISO OUT incl. DATA2/bad CRC | |
| SOF | random 11-bit frames, increasing runs, some bad CRC5; frames >= 1024 | ep_sel = frame[10:7] [packet 4.3] |
| foreign traffic | tokens and DATA to other addresses, endpoints 1..15 only | safe for EP0 |
| ep 8..15 | IN/OUT tokens to 8..15 after transactions on different endpoints | latch/transient rule [engine 4.2]; never the first token after power-up (R2) |
| stray data | DATA after IN token, after SOF with frame[6:0]=addr (frame[10:7] != 0 unless EP0-poisoning), after bad-CRC5 token | ungated writes [engine 0.1] |
| EP0-poisoning (D5, bus reset follows) | bad CRC16 SETUP data; bad CRC5 SETUP to us; duplicate SETUP; SETUP while busy; OUT data on EP0; SETUP data != 8 bytes; aborted GET_DESCRIPTOR; GET_STATUS without its IN; SETUP/IN/OUT to another address's EP0; SET_ADDRESS status IN to a foreign address | [ctrl 4.8, engine Q19] |
| framing errors (resync follows) | SYNC bit m flipped (1..7), 6-bit SYNC (legal), skipped stuff bit, 2-6 extra bits or 2-3 missing bits before EOP, 1-3 cycle SE0, no EOP, excess jitter | [phy 13.2, packet 13.2] |
| packet-content errors (safe) | bad PID check nibble, NAK/STALL/NYET/PRE/SPLIT/RES from host, PID-only packet, token missing byte 2, extra byte after token or ACK, DATA PID + 1 byte | [packet 4.2, 13.4] |
| boundary sweeps | ACK SYNC start 55-85 cycles after tx_oe rises (limit ~70 [engine 5.4]); DATA SYNC start 150-200 cycles after the token's SE0 start (limit 174 [engine 5.4]); bus-reset SE0 110-135 cycles with rx_d constant (threshold 120-124 [phy 8]); resync SE0 30-110 | timeout constants (pe:525-550, defs:136, 144) and reset counter (phy:169-176) are mutation targets |
| bus reset | 140-220 cycles, also in the middle of traffic (never while golden tx_oe = 0: the host does not drive then) | |

How the host stays off the bus while the device transmits:
1. Never start a packet while golden tx_oe = 0 ("now" feedback); echo instead.
2. After a packet that can be answered (token to us, DATA, IN, OUT/SETUP to an IN-configured endpoint), `listen` until the
   answer ends or 40 cycles pass. Short token-to-DATA gaps (< 24 cycles) only when the cfg says the device will not answer
   the token.
3. After tx_oe rises, the next packet may start after 0-16 cycles (0 works [phy 13, packet 8]).
4. If tx_oe falls while the host is mid-packet (only possible if the host mispredicted), abort and resync.

### 4.7 Run structure and budget

- Per run: profile, phy_tx_mode, SE0 rx_d convention, drift on/off, OUT FIFO depths and drain style are drawn once.
- Inside a run the op weights rotate through phases (like the APB/Wishbone "phases", drv:97-117, drv:211-217): enumerate -> control-heavy
  -> data-heavy -> errors+recovery -> sweeps, about 8-10k cycles each, repeated.
- Rough costs at 4 cycles/bit: clean control read about 2,000 cycles, enumeration 8-10k, 64-byte IN packet about 2,300,
  bus reset 150-250, timeout sweeps 200-400 each.
- Start with `cycles` 60,000 x `runs` 6 = 360k cycles per check: about 2-2.5 minutes at 2.5-3k cycles/s. Tune after the
  mutation calibration (7.4); the per-check timeout (diff.json `timeout`, meta `build.timeout`) 1200 s so load never turns
  a slow pass into a "hang".

### 4.8 Coverage counters

The driver counts: ops by kind, device answers (ACK/NAK/STALL/DATA0/DATA1/ZLP/none) per endpoint type, requests by
bRequest, errors injected and recoveries, sweep hits on each side of each boundary, `usb_rst` rises, trailing-stuff packets
sent and received, golden X seen on tx_dp/tx_dn while tx_oe=0 (must be 0). Written to a JSON file when env `USB_COV` is
set, because sim logs are cut to the last 3000 characters.

---

## 5. Application-side stimulus

### 5.1 Endpoint profiles (cfg constant per run; INT=0, ISO=0x1000, BULK=0x2000, CTRL=0x2800, IN=0x200, OUT=0x400)

| Profile (weight) | ep1 | ep2 | ep3 | ep4 | ep5 | ep6 | ep7 |
|---|---|---|---|---|---|---|---|
| rom (3): ep1-5 match the descriptor ROM [ctrl 5.2] | ISO IN 256 | ISO OUT 256 | BULK IN 64 | BULK OUT 64 | INT IN 64 | INT OUT 16 | BULK IN 8 |
| small (2): size cutoffs every few bytes | BULK IN 1 | BULK OUT 2 | INT IN 2 | INT OUT 1 | ISO IN 3 | ISO OUT 4 | INT IN 8 |
| mixed (1) | INT IN 8 | 0 (unconfigured) | CTRL 8 (user control ep) | BULK OUT 511 | BULK IN 511 | ISO IN 1 | BULK OUT 8 |

### 5.2 FIFO models (exact registered-read semantics, both directions for every endpoint)

```python
class App:
    def observe(self, prev):                       # prev = golden outputs settled in the previous cycle
        for n in range(1, 8):
            self.show[n] = None
            if prev and prev.get(f"ep{n}_re") == 1:            # pop happened at the last edge
                self.show[n] = self.inq[n].popleft()           # popped byte appears in the NEXT cycle
            if prev and prev.get(f"ep{n}_we") == 1 and prev.get(f"ep{n}_dout") is not None:
                self.outq[n].append(prev[f"ep{n}_dout"])
    def drive(self, events):
        out = {}
        for n in range(1, 8):
            self.policy(n, events)                 # pushes into inq, pops from outq (random, bursts, timed)
            out[f"ep{n}_empty"] = int(not self.inq[n])
            out[f"ep{n}_full"]  = int(len(self.outq[n]) >= self.depth[n])
            out[f"ep{n}_din"]   = self.show[n] if self.show[n] is not None else self.junk(n)
        return out
```

- `epN_re` can only be 1 when our `epN_empty` was 0 (core:607-613), so the pop never underflows.
- IN data: random bytes; 0xFF/0x7F/0xFE runs; and payloads **searched** so that the device's stuffed stream
  (PID + data + CRC16) ends needing a stuff bit, which hits the dropped-final-stuff-bit quirk (about 0.7% of random
  payloads [phy 9.4]). The host knows the PID the device will use from its toggle bookkeeping.
- Host-side OUT payloads searched the same way so the host's trailing stuff bit is exercised (RxActive falls one cycle
  later [phy 5]).
- `junk(n)`: a random byte every cycle except the cycle after a pop. Only after invariance check 7.3(b) passes;
  otherwise hold the last popped byte.
- OUT depth per endpoint per run from {1, 2, 3, 8, 16, 64, 1000}; drain styles: none, slow, fast, "drain at the handshake
  decision cycle" (D+1 [engine 5.2]).
- The app reacts to host events (the host tells it when its IN/OUT token EOP happens) so pushes and pops land on the
  empty-flag sample points (T, T+1, T+2, T+3) and on the full check (D+1).

---

## 6. Configuration

### 6.1 diff.json skeleton

```json
{
 "top": "usb1_core",
 "clock": {"name": "clk_i"},
 "reset": {"name": "rst_i", "active": 0, "cycles": 6, "random_rate": 1e-05},
 "rules": {"vendor_data": {"kind": "random"},
           "ep1_bf_en": {"kind": "random"}, "ep1_bf_size": {"kind": "random"}},
 "usb": {
  "phy_tx_mode": [0, 1], "se0_rxd": ["zero", "hold", "one"], "p_drift": 0.15,
  "profiles": [{"name": "rom", "weight": 3, "cfg": {"1": 4864, "2": 5376, "3": 8768, "4": 9280, "5": 576, "6": 1040, "7": 8712},
                "out_depths": [1, 2, 3, 8, 16, 64, 1000]}],
  "ops": {"control": 6, "unsupported": 1, "data_in": 4, "data_out": 4, "iso": 2, "sof": 3, "foreign": 1,
          "ep8_15": 0.5, "stray": 0.5, "ep0_poison": 0.5, "framing": 1, "content_err": 1, "sweep": 1.5, "bus_reset": 0.5},
  "phases": [{"cycles": 9000, "ops": {"control": 10, "unsupported": 2}}, {"cycles": 9000, "ops": {"data_in": 6, "data_out": 6}}]
 },
 "cycles": 60000, "runs": 6, "timeout": 1200
}
```
(Remaining `bf_*` rules for ep2..ep7 the same; cfg numbers above = ISO|IN|256, ISO|OUT|256, BULK|IN|64, BULK|OUT|64,
INT|IN|64, INT|OUT|16, BULK|IN|8.)

### 6.2 Compare settings

All outputs `always`. Golden X is skipped by dt already (dt:58-60). No masks needed with the 2.3 FIFO.

---

## 7. Validate the stimulus before writing the spec

7.1 **Unit tests** (no simulator): CRC/encoder vectors (4.3), encode -> decode round trip in both phy_tx_modes, with random
   payloads, stuffing-heavy payloads, drift timing.

7.2 **Golden bring-up** in a debug mode with driver-side assertions (not part of the checker): enumeration returns the ROM
   bytes [ctrl 5.2]; every clean control transfer completes; answers arrive inside the windows; no golden X on tx_* while
   tx_oe=0; app queues consistent; recoveries actually restore answers. Fix the driver until clean runs have zero
   unexpected outcomes.

7.3 **Invariance checks** (golden output traces must be identical between two stimulus variants with the same seed):
   (a) echo on vs J during device TX, on runs without framing errors; (b) junk vs held `epN_din` outside pop+1 cycles;
   (c) `bf_*` random vs 0. A difference means either a spec statement to add or a stimulus change. (b) matters because the
   core samples `epN_din` every cycle into `tx_data_st` (core:536-546) and idma writes the prefetch buffer 2 cycles after
   every internal read request, even when the core's empty gate suppressed `epN_re` (idma:356-363); the readers saw that
   garbage byte not being sent [engine 7.2], which must hold in every profile.

7.4 **Mutation calibration**: `inject.mutate` on the packaged file with `presample_per_op` 25, run dc on each, inspect
   survivors by module. Expected harmless survivors: the dead logic the readers listed (pd seq_err, pid_cks_err,
   token_valid_str2, pid_NACK..SPLIT; pl sof_time/hms; pe int_* outputs, nse_err, OUT2B, UPDATE2, tr_fr arms; idma rx_cnt;
   core ep_bf_* registers; FIFO tie-offs; OUT toggles of non-control endpoints [packet 11, engine 5.6, 7.3]). Any other
   survivor is a stimulus gap; add a scenario and repeat (2-3 passes, about 1-1.5 hours of compute each at 8 jobs).

---

## 8. Spec outline (`designs/oc_usb1/spec.md`)

Sections, and what each must state **exactly** (content source in brackets):

1. **Overview**: what the core is, file contents, top `usb1_core`, in-house FIFO, tests use top-level ports only.
2. **Ports**: all 83 (20 non-endpoint + 7 x 9 endpoint ports), direction, width, meaning; epN_din/epN_dout naming (core comment
   at core:120-126 is swapped [engine 2]).
3. **Conventions**: one clock; inputs change between rising edges; "cycle" numbering identical to the checker's (phy 0).
4. **Reset and power-up**: rst_i active low; PHY reset synchronous on rst_i (ifdef resolved); core reset = registered
   `rst_i & ~usb_rst` (core:344-345), asynchronous on that register, so it acts one edge late; EP0 FIFOs reset on rst_i and
   clear on usb_rst; 1-2 cycle mid-run pulses; **every observable register without reset** and what it holds: usb_rst
   (phy:175), ep_sel (token registers), epN_dout (data delay line), wValue/wIndex (hdr registers), ep0_size, ROM output
   register, prefetch buffer, timers, PHY filters/shift registers/strobe pipeline [phy 11, packet 10, engine 11, ctrl 4.9];
   what bus reset clears and what it does not (PHY, ep_sel, epN_dout, wValue/wIndex, ep0_size, ROM output) [ctrl 4.8].
5. **Line inputs**: J/K/SE0/SE1; rx_d carries data and drives the DPLL, rx_dp/rx_dn carry framing; exact synchronizer and
   filter equations (rxd hysteresis, rxdp/rxdn high-glitch filter that passes 1-cycle lows), LineState = unfiltered 2-flop
   copy [phy 2].
6. **Bit clock recovery**: 4-state DPLL table, `change` definition, lock enable = tx_oe delayed one cycle (phy:155,
   rx:141), strobe = state 1 delayed 3 cycles, behavior during reset (strobe every cycle) and after a 1-cycle reset pulse
   [phy 3].
7. **Receiver**: SYNC FSM (every arc, freezes on rx_active/se0/se0_s, 6-bit path, silent drop of a wrong 8th bit); NRZI,
   unstuffing, bit counter, byte strobe; RxActive set (`synced & rx_en`) and clear (`se0 & rx_valid_r`, rx:349-358); the
   three RxError sources; a worked note that SE0 outside the window does not end reception, how the line is decoded
   while stuck, and how it recovers [phy 4-7].
8. **Bus reset detector**: 5-bit count of strobes with LineState=00, cleared by any other LineState, output registered,
   no reset [phy 8].
9. **Transmitter**: FSM, SYNC byte, bit stuffing incl. the **dropped final stuff bit**, NRZI, EOP, tx_oe, output encoding
   in both phy_tx_modes incl. **mode-0 tx_dp during SE0** (re-read bit 0 of the last byte) [phy 9.1-9.4]; TX never looks
   at RX; rst_i mid-packet ends it at the next edge.
10. **Link registers (utmi)**: one-cycle registration of RX signals; TX byte load on TxReady/tx_first; TxValid hold rule
    [packet 3].
11. **Packet decoder**: PID latch (only in decoder idle, low nibble decoded, check nibble ignored, a byte after a token
    overwrites it); decoder FSM incl. ACK token_valid 2 cycles; token bytes -> ep_sel two-step update; CRC5 check;
    DATA delay line -> epN_dout (CRC bytes pass through it, never written); one write strobe per payload byte; CRC16
    residual 0x800D; crc16_err pulse at packet end and on every RxError cycle in DATA; rx_busy [packet 4].
12. **Protocol engine**: token match = any address, good CRC5, token PID (SOF included) and it aborts any transaction in
    progress; own-address match starts a transaction (SOF excluded); cfg bit meanings and supported encodings (D3);
    outcome table (IN: data/ZLP/NAK; OUT: ACK/NAK/STALL/none) with **the cycle each input is sampled** (empty at T, T+1,
    T+2, T+3; full at D+1); data toggles per type incl. control rules and the in/out/setup flags set by packets to any
    address; STALL latch set ~4 cycles after the SETUP handshake and consumed by the next OUT handshake on any endpoint or
    cleared by any handshake sent; both timeout counters exactly (8-bit, compare 200, clear conditions pe:525-550)
    [engine 5].
13. **IN data path**: read strobes (T+2, T+3, then one per transmitted byte), the `epN_din` sampling rule (the byte must
    be on epN_din in the cycle after epN_re; other cycles ignored, if 7.3(b) confirms), packet length = number of reads
    = min(available as read, max size), ZLP vs NAK, no retransmission [engine 7.2].
14. **OUT data path**: write strobe timing, `epN_dout` timing, writes gated only by "last token's address == device
    address", ep_sel and full, per byte; not by PE state, PID, toggle, CRC, direction or size [engine 7.1].
15. **Endpoint selection**: muxes for ep_sel 0..7; for 8..15 every selection keeps the last value it had, including the
    transient `{old token1[2:0], new ENDP[0]}` seen for one byte time during each token; no epN_re/epN_we [engine 4.2].
16. **Control endpoint**: both EP0 FIFOs (2.3 semantics); header capture incl. the backlog rule (pops every cycle, advances
    every other cycle) [ctrl 3.2]; request decode table (type and bRequest only) [ctrl 3.4]; FSM per request and the exact
    IN/OUT stage sequence it waits for; SETUP honored only in IDLE; responses (GET_STATUS `00 01` for recipient 0,
    GET_DESCRIPTOR length = min(size, wLength[6:0]), other descriptor types return nothing, string descriptors return the
    held ROM output, SET_CONFIGURATION(0) still configures); SET_ADDRESS commit on the next ctrl_in (any address) and its
    cycle; v_set_int/v_set_feature pulse cycle; vendor_data and frame number sampling edges; SYNCH_FRAME uses the last good
    SOF; ctrl_setup/in/out not qualified by address or CRC5; wValue/wIndex per-byte update during capture [ctrl 3-6].
17. **Descriptor ROM**: byte table 0x00-0x46; reads of 0x47-0x7F keep the previous output [ctrl 5].
18. **Status outputs**: usb_busy = rx part (any DATA packet on the bus, any address) | tx part (from T+1 of an IN data
    phase until shortly before the last data byte goes out; exact edges per packet length in [engine 9.1]); ep_sel; crc16_err; dropped_frame/misaligned_frame constant 0; epN_we/re/dout.
19. **Timing reference** (derived, each line checked against the spec model before release): receive event cycles
    relative to the first SYNC K; response turnaround; TX timeline f0+9 / f0+31 / f0+45+4i / f0+57+4B [phy 5, 9.3].

### 8.1 Behaviors that are hard to state (and the chosen treatment)

| # | Behavior | Treatment |
|---|---|---|
| H1 | Every tx_* and usb_rst timing depends on DPLL phase, which any rx_d edge moves while tx_oe was 1, incl. edges inside SE0 | State the DPLL exactly; give locked-case formulas as derived examples only |
| H2 | Stuck RxActive after a misaligned EOP; idle decoded as 0xFF bytes with stuff errors; recovery only via an SE0 hitting the window | Follows from the receiver rules (spec section 7); add an explicit worked note so "SE0 ends a packet" is never implied |
| H3 | SYNC FSM: 6-bit SYNC accepted, wrong 8th bit silently dropped, freezes | State the FSM table |
| H4 | TX dropped final stuff bit; mode-0 tx_dp during SE0 | State literally |
| H5 | ep_sel two-step update; 8..15 hold rule incl. transient | State as a register/latch rule |
| H6 | Ungated OUT writes (after IN, SOF, bad CRC, wrong toggle, unconfigured ep) | One rule, plus examples |
| H7 | Handshake decided from full at one cycle; exactly-full gives NAK with data stored | State the sample cycle |
| H8 | STALL latch global and deferred | Exact set/consume/clear cycles |
| H9 | Timeouts | Exact counter rule; wire windows as derived examples |
| H10 | EP0 raw byte queue, backlog skipping, IDLE-only SETUP, stage sequencing | Exact FSM and capture rules |
| H11 | wValue/wIndex during capture | Simple with 2.3 ("last byte read"); state per byte |
| H12 | String descriptors return the held ROM byte | State the ROM hold rule |
| H13 | usb_busy is not "endpoint busy" | State the composition |
| H14 | crc16_err several pulses per packet on RxError | State the rule |
| H15 | Registers without reset, carried across resets (and across checker runs, which share one simulator) | List them; "keeps its value" |
| H16 | epN_din sampled only in the cycle after epN_re | Depends on 7.3(b) |
| H17 | vendor_data and frame number sampled at two specific edges | State the edges |

### 8.2 Spec validation (house method for every new seed)

1. Spec check: a cycle model written **from spec.md alone by a fresh agent** (`scripts/spec_checks/test_oc_usb1_spec.py`),
   driven by the same UsbDriver, comparing every output every cycle; build it layer by layer (PHY pins first, then packet,
   engine, ctrl), using golden internal signals only as debugging aids. Run it with deliberately broken rules to show it
   can see errors. Check every derived prose sentence (spec section 19 and all summaries) against the model.
2. Independent-reader review workflow (8 reviewers, two per area: PHY, packet+engine, IN/OUT data paths, EP0/ROM; two
   adversarial verifiers per finding).
3. Survivor refutation workflow after build_tasks (agents try to build a legal distinguishing stimulus with dc and a
   custom diff.json).
4. Settle the readers' convention differences with the model: token_valid at S+7 [engine] vs E = S+8 [packet]; handshake
   tx_oe low at S+20 [engine] vs E+13 = S+21 [packet]; header byte final timing [ctrl] (different FIFO); bus reset
   minimum 120-124 [phy] vs "122-125" [ctrl].

---

## 9. Risks and mitigations

| # | Risk | Mitigation |
|---|---|---|
| R1 | Stuck receiver or poisoned EP0 wastes the rest of a run | Every framing error -> resync SE0 64-100 cycles; every EP0-poisoning op -> bus reset; 3 missed answers -> bus reset; coverage counters show time spent stuck |
| R2 | X sources: ep_sel until the first token, epN_dout until the 3rd payload byte of the first DATA packet, wValue/wIndex until the first SETUP, ep0_size until the first request, usb_rst cycles 0-1, v_set_* and epN_we cycles 1-2, prefetch buffer until first written [packet 10, engine 9.6, ctrl 4.9]. Golden X is not compared, which hides bugs in that window. A first token to ep 8..15 would leave `cfg` X (core:522-533 has no arm for it) and, by my reading, could drive the PE to X (not simulated) | Each run starts with bus reset + enumeration (first token SETUP to EP0); no max-size-0 configs; EP0 discipline (D5) so the stale-prefetch path is never reached; driver counts golden X on tx_* (must be 0) |
| R3 | Registers without reset carry over between runs (dt runs all runs in one simulator) | Deterministic for golden vs mutant; the spec says "no reset", so a mutant that adds a reset is a real bug |
| R4 | Simulation order | `#1` removed (pure NBA); inputs change on falling edges (dt:107, 156); outputs read at ReadOnly; blocking `ep_bf_*` unread after ifdef resolution; driver uses "now" only for registered outputs and `prev` for combinational ones |
| R5 | Stimulus outside the spec makes correct answers fail | Spec states sampling behavior, not contracts, for epN_din/empty/full/vendor_data; checker keeps cfg and phy_tx_mode constant per run, reset >= 6 cycles at start, only supported cfg encodings (D3) |
| R6 | Long latencies and slow checks | Measured 3.7k cycles/s harness-only; app fill levels mostly <= 70 bytes so 256/511-byte packets stay rare; the 'small' profile gives size cutoffs every few bytes; 360k cycles per check (~2-2.5 min); handle caching; timeouts 1200 s |
| R7 | Rare paths missed (trailing stuff ~0.7%, timeout and reset thresholds, 8..15 aliasing, STALL consumption order) | Payload search; explicit boundary sweeps; dedicated ops; survivors drive new ops |
| R8 | Driver waits forever or blocks | Every wait has a cycle limit; the driver never blocks dt (fixed cycle count); mutant behavior never reaches the driver (feedback is golden-only), so a mutant that transmits forever cannot hang the run |
| R9 | Changing drv/dt alters existing seeds' hidden checks | New code paths only; old drivers' RNG use unchanged; regression on all seeds (section 3) |
| R10 | Readers' stand-in FIFOs differ from 2.3 | All EP0 numbers re-derived by the spec model; NOTICE/spec say the FIFO is in-house |
| R11 | Spec ambiguity despite exactness | Fresh-agent model, 8 reviewers, boundary sweeps, then model-run failures audited as before |
| R12 | Size: RTL ~163 KB (~45k tokens) + spec ~50-70 KB | Fine for frontier models; trim CVS logs if needed; too big for local 7B context |
| R13 | Agent-mode visible check of 1,500 cycles tests nothing | `visible_cycles` (section 3) |
| R14 | Spec-only suites: models must write a USB host BFM; testgen limits (120 s per run, testgen.py:39; AST allowlist) | Write one reference suite ourselves and run it through testgen grading before any paid run |
| R15 | Upstream provenance unknown | Fetch and diff the upstream copies (needs your OK), or record "copies as received" in NOTICE |

---

## 10. Effort estimate (focused working days, one person with agents; per the project log, oc_ac97 took roughly a day)

| Step | Work | Days | What drives the range |
|---|---|---|---|
| 1 | Decisions D1-D7, packaging, NOTICE/meta, in-house FIFO, compile/golden checks | 0.5 | already prototyped in scratch [MEAS] |
| 2 | dt/dc changes + regression on all seeds | 0.5 | |
| 3 | Line, encoder, monitor, echo, app FIFOs + unit tests | 1-1.5 | |
| 4 | Sequencer, scenario catalog, bring-up on golden, coverage | 2-3 | getting every error op to recover cleanly; EP0 bookkeeping |
| 5 | Invariance checks + 2-3 mutation calibration passes | 1-1.5 | number of stimulus gaps found |
| 6 | spec.md | 2-3 | ~3x AC'97's size |
| 7 | Spec-check model from the spec (fresh agent) + spec fixes | 2-3 | it is a full cycle model of PHY + SIE + ctrl |
| 8 | Reviewer workflow + fixes | 0.5-1 | |
| 9 | build_tasks + survivor refutation | 0.5-1 | |
| | **Total** | **10.5-15** | roughly 5-8x AC'97; the driver and the spec model are the long poles |

Compute: one check ~2-2.5 min; build_tasks ~300-350 checks at 8 jobs ~1.5-2 h; each calibration pass ~1-1.5 h.
Paid model runs are not in this plan; rough size for later estimates: ~60-65k input tokens per one-shot task (RTL + spec).
Per the spend rules, estimate and cap before any run.

---

## 11. Order of work

1. Confirm D1-D7. 2. Package + FIFO + compile (step 1). 3. Harness changes (step 2). 4. Driver bottom-up with unit tests
(step 3). 5. Sequencer and golden bring-up (step 4). 6. Invariance and mutation calibration (step 5); freeze diff.json.
7. Write spec (step 6). 8. Spec model (step 7). 9. Reviews (step 8). 10. build_tasks and refutation (step 9).
11. Commit point (I will give the copy-paste block), then paid-run estimate.
