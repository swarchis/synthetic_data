"""Independent transcription of designs/oc_sasc/spec.md (baud generator, receiver, receive FIFO only),
written from the spec tables by the challenge auditor, NOT from the suite's Model, the repo's verified
Model, or the RTL. Drives the exact rxd_i / re_i / rst sequence of oc_sasc#6 exercise_controller
(loop = 0 throughout the RX section, so the transmitter is irrelevant) and reports:
  - sio_ce and sio_ce_x4 spacing for div0=3, div1=2,
  - the receive FIFO contents and each pop's dout_o,
  - per-frame sample positions (frame-bit index = (t - t_start) // bit_period),
under several bit periods and several initial values for the unreset registers.

    python3 indep_spec_sim.py
"""
import random
import sys


class Spec:
    def __init__(self, init):
        # registers with no reset get an arbitrary initial value (init: 0, 1 or "rand")
        r = random.Random(7)
        v = (lambda: r.randrange(2)) if init == "rand" else (lambda: init)
        self.ps = 0; self.ps_clr = v(); self.br_cnt = 0; self.br_clr = v()
        self.x4_r = v(); self.x4_t = v(); self.sio_ce_x4 = v(); self.cnt = 0
        self.sio_ce_r = v(); self.sio_ce = v()
        self.d = [v() for _ in range(6)]; self.rxd_s = v(); self.rxd_r = v()
        self.rxd_r1 = v(); self.change = 0; self.dpll = 1
        self.ce_r1 = v(); self.ce_r2 = v(); self.rx_sio_ce = v()
        self.rx_bit_cnt = 10; self.rx_go = v(); self.rxr = r.randrange(1024) if init == "rand" else (1023 * init)
        self.rx_valid = v(); self.rx_valid_r = v(); self.rts = v()
        self.mem = [None] * 4; self.wp = 0; self.rp = 0; self.gb = 0
        self.samples = []   # (cycle, rxd_s) for each shift into rxr
        self.writes = []    # (cycle, byte)

    def full(self):
        return int(self.wp == self.rp and self.gb == 1)

    def empty(self):
        return int(self.wp == self.rp and self.gb == 0)

    def cycle(self, cyc, rst, div0, div1, rxd, re):
        if not rst:                      # asynchronous: FIFO pointers and DPLL state
            self.wp = 0; self.rp = 0; self.dpll = 1
        o = dict(self.__dict__)          # pre-edge values
        o["d"] = list(self.d)
        start = int(o["rxd_r"] == 1 and o["rxd_s"] == 0)
        rx_we = int(o["rx_valid"] and not o["rx_valid_r"] and not self.full())
        # baud generator
        self.ps_clr = int(o["ps"] == div0)
        self.br_clr = int(o["br_cnt"] == div1)
        self.x4_r = o["br_clr"]
        self.x4_t = int(o["br_clr"] and not o["x4_r"])
        self.sio_ce_x4 = o["x4_t"]
        self.sio_ce_r = int(o["cnt"] == 0)
        self.sio_ce = int(o["cnt"] == 0 and not o["sio_ce_r"])
        if not rst:
            self.ps = 0; self.br_cnt = 0; self.cnt = 0
        else:
            self.ps = 0 if o["ps_clr"] else (o["ps"] + 1) % 256
            if o["br_clr"]:
                self.br_cnt = 0
            elif o["ps_clr"]:
                self.br_cnt = (o["br_cnt"] + 1) % 256
            if o["br_clr"] and not o["x4_r"]:
                self.cnt = (o["cnt"] + 1) % 4
        # input pipeline (loop = 0: rxd = rxd_i)
        self.d = [rxd] + o["d"][:5]
        self.rxd_s = o["d"][5]
        self.rxd_r = o["rxd_s"]
        # DPLL
        if o["sio_ce_x4"]:
            self.rxd_r1 = o["rxd_s"]
        if not rst:
            self.change = 0
        elif o["d"][1] != o["rxd_r1"] or o["d"][1] != o["rxd_s"]:
            self.change = 1
        elif o["sio_ce_x4"]:
            self.change = 0
        if rst and o["sio_ce_x4"]:
            nxt = {0: (1, 0), 1: (2, 3), 2: (3, 0), 3: (0, 0)}[o["dpll"]]
            self.dpll = nxt[o["change"]]
        self.ce_r1 = int(o["dpll"] == 1)
        self.ce_r2 = o["ce_r1"]
        self.rx_sio_ce = int(o["ce_r1"] and not o["ce_r2"])
        # frame receiver
        if not rst:
            self.rx_bit_cnt = 10
        elif not o["rx_go"] and start:
            self.rx_bit_cnt = 0
        elif o["rx_go"] and o["rx_sio_ce"]:
            self.rx_bit_cnt = (o["rx_bit_cnt"] + 1) % 16
        self.rx_go = int(o["rx_bit_cnt"] != 10)
        if o["rx_go"] and o["rx_sio_ce"]:
            self.rxr = (o["rxd_s"] << 9) | (o["rxr"] >> 1)
            self.samples.append((cyc, o["rxd_s"]))
        self.rx_valid = int(o["rx_bit_cnt"] == 9)
        self.rx_valid_r = o["rx_valid"]
        self.rts = int(o["wp"] == o["rp"] and o["gb"] == 1)
        # receive FIFO
        if rx_we:
            self.mem[o["wp"]] = (o["rxr"] >> 2) & 0xFF
            self.writes.append((cyc, (o["rxr"] >> 2) & 0xFF))
        if not rst:
            self.gb = 0
        else:
            if rx_we:
                self.wp = (o["wp"] + 1) % 4
            if re:
                self.rp = (o["rp"] + 1) % 4
            if rx_we and (o["wp"] + 1) % 4 == o["rp"]:
                self.gb = 1
            elif re:
                self.gb = 0


def run(period, init, verbose):
    m = Spec(init)
    inp = {"rst": 0, "div0": 3, "div1": 2, "rxd": 1, "re": 0}
    st = {"cyc": 0, "ce": [], "x4": []}
    pops = []
    frames = []

    def step(n=1, **ch):
        inp.update(ch)
        for _ in range(n):
            m.cycle(st["cyc"], inp["rst"], inp["div0"], inp["div1"], inp["rxd"], inp["re"])
            st["cyc"] += 1
            if m.sio_ce:
                st["ce"].append(st["cyc"])
            if m.sio_ce_x4:
                st["x4"].append(st["cyc"])

    def reset():
        step(40, rst=0, div0=3, div1=2, rxd=1, re=0)
        step(100, rst=1)

    def send_rx(byte, stop=1):
        t0 = st["cyc"]
        frames.append((t0, byte, stop))
        step(period, rxd=0)
        for b in range(8):
            step(period, rxd=(byte >> b) & 1)
        step(period, rxd=stop)
        step(120, rxd=1)

    def pop(label):
        pops.append((label, m.empty(), m.mem[m.rp]))
        step(re=1)
        step(re=0)

    step(50)                           # suite: 50 cycles of reset (rst=0), unchecked
    step(100, rst=1)
    step(5)                            # 5 transmit-FIFO writes (do not touch the RX path)
    step(100)
    reset()
    for b in [0x00, 0xFF, 0x96, 0x35]:
        send_rx(b)
    rts_after4 = m.rts
    send_rx(0xA7)
    for b in [0x00, 0xFF, 0x96, 0x35]:
        pop(hex(b))
    empty_after = m.empty()
    send_rx(0x69, stop=0)
    pop("0x69/stop0")
    out = {"rts_after_4": rts_after4, "pops": [(l, e, None if v is None else hex(v)) for l, e, v in pops],
           "empty_after_drain": empty_after}
    if verbose:
        ce = st["ce"]; x4 = st["x4"]
        print("sio_ce spacing (sample of 12):", sorted(set(b - a for a, b in zip(ce[20:200], ce[21:201]))))
        print("sio_ce_x4 spacing (sample):", sorted(set(b - a for a, b in zip(x4[20:800], x4[21:801]))))
        for t0, byte, stop in frames:
            sm = [(c, v) for c, v in m.samples if t0 <= c < t0 + 11 * period + 120]
            pos = [(c - t0) // period for c, v in sm]
            names = ["S", "d0", "d1", "d2", "d3", "d4", "d5", "d6", "d7", "P", "idle", "idle", "idle"]
            print(f"  frame {byte:#04x} stop={stop}: sample offsets {[c - t0 for c, v in sm]}"
                  f" -> frame bits {[names[p] if p < len(names) else p for p in pos]}")
        print("  writes:", [(c, hex(v)) for c, v in m.writes])
    return out


if __name__ == "__main__":
    for period in (60, 40):
        print(f"=== bit period {period}, unreset regs init 0")
        print(run(period, 0, True))
        for init in (1, "rand"):
            print(f"--- bit period {period}, unreset regs init {init}:", run(period, init, False))
