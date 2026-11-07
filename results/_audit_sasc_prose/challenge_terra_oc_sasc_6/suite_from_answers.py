import cocotb
from cocotb.triggers import Timer
from random import Random


def new_model():
    return {
        "c0": 0, "c1": 0, "d0": 0, "d1": 0,
        "d1prev": 0, "rise1": 0, "rise2": 0,
        "baud": 0, "baudprev": 0, "baudprev2": 0,
        "phase": 1, "phase1": 1, "phase2": 1, "phase3": 1,
        "change": 0, "remembered": 1,
        "input_history": [1] * 8,
        "tw": 0, "tr": 0, "twrap": 0, "tmem": [None] * 4,
        "rw": 0, "rr": 0, "rwrap": 0, "rmem": [None] * 4,
        "snapshot": 1, "request": 0,
        "tcount": 9, "busy": 0, "busy_tick": 0,
        "frame": None, "txd": 1,
        "rcount": 10, "rcount1": 10, "rcount2": 10,
        "receiving": 0, "rshift": 0, "rvalid": 0,
        "rts": 0,
    }


def fifo_empty(w, r, wrapped):
    return int(w == r and not wrapped)


def fifo_full(w, r, wrapped):
    return int(w == r and wrapped)


def fifo_edge(w, r, wrapped, write, read):
    new_w = (w + 1) & 3 if write else w
    new_r = (r + 1) & 3 if read else r
    if write and new_w == r:
        new_wrapped = 1
    elif read:
        new_wrapped = 0
    else:
        new_wrapped = wrapped
    return new_w, new_r, new_wrapped


def model_edge(m, inputs, actual_tx):
    rst, div0, div1, loop, rxd, cts, din, we, re = inputs

    # These registers respond asynchronously to active-low reset.
    if not rst:
        m["tw"] = 0
        m["tr"] = 0
        m["twrap"] = 0
        m["rw"] = 0
        m["rr"] = 0
        m["rwrap"] = 0
        m["phase"] = 1

    s = m.copy()
    tmem = s["tmem"].copy()
    rmem = s["rmem"].copy()

    tempty = fifo_empty(s["tw"], s["tr"], s["twrap"])
    rfull = fifo_full(s["rw"], s["rr"], s["rwrap"])

    rise = int(s["d1"] and not s["d1prev"])
    oversample = s["rise2"]
    bit_tick = int(s["baudprev"] == 0 and s["baudprev2"] != 0)
    sample = int(s["phase2"] == 1 and s["phase3"] != 1)

    history = s["input_history"]
    early = history[1]
    line = history[6]
    previous_line = history[7]

    start = int(s["request"] and bit_tick)
    rx_write = int(s["rcount1"] == 9 and s["rcount2"] != 9 and not rfull)

    # FIFO memory writes are independent of pointer reset.
    if we:
        tmem[s["tw"]] = din
    if rx_write:
        if (s["rvalid"] & 0x3FC) == 0x3FC:
            rmem[s["rw"]] = (s["rshift"] >> 2) & 0xFF
        else:
            rmem[s["rw"]] = None

    tw, tr, twrap = fifo_edge(s["tw"], s["tr"], s["twrap"], we, start)
    rw, rr, rwrap = fifo_edge(s["rw"], s["rr"], s["rwrap"], rx_write, re)
    if not rst:
        tw = tr = twrap = 0
        rw = rr = rwrap = 0
    m["tw"], m["tr"], m["twrap"], m["tmem"] = tw, tr, twrap, tmem
    m["rw"], m["rr"], m["rwrap"], m["rmem"] = rw, rr, rwrap, rmem
    m["rts"] = rfull

    # Baud generator.
    m["d0"] = int(s["c0"] == div0)
    m["d1"] = int(s["c1"] == div1)
    m["d1prev"] = s["d1"]
    m["rise1"] = rise
    m["rise2"] = s["rise1"]
    m["baudprev"] = s["baud"]
    m["baudprev2"] = s["baudprev"]
    if not rst:
        m["c0"] = 0
        m["c1"] = 0
        m["baud"] = 0
    else:
        m["c0"] = 0 if s["d0"] else (s["c0"] + 1) & 255
        if s["d1"]:
            m["c1"] = 0
        elif s["d0"]:
            m["c1"] = (s["c1"] + 1) & 255
        if rise:
            m["baud"] = (s["baud"] + 1) & 3

    # Transmitter. The delayed busy and request signals are evaluated
    # from the state before this edge.
    m["busy"] = int(s["tcount"] != 9)
    m["request"] = int(not s["snapshot"] and not s["busy"] and not cts)
    if not rst:
        m["snapshot"] = 1
        m["tcount"] = 9
        m["busy_tick"] = 0
        m["txd"] = 1
    else:
        if bit_tick:
            m["snapshot"] = tempty
            m["busy_tick"] = s["busy"]
            if s["busy"] or s["busy_tick"]:
                m["txd"] = None if s["frame"] is None else s["frame"] & 1
            else:
                m["txd"] = 1
        if start:
            m["tcount"] = 0
        elif bit_tick and s["busy"]:
            m["tcount"] = (s["tcount"] + 1) & 15

    # The frame register itself is not specified as reset.
    if start:
        byte = s["tmem"][s["tr"]]
        m["frame"] = None if byte is None else (0x200 | (byte << 1))
    elif bit_tick and s["busy"]:
        m["frame"] = None if s["frame"] is None else ((s["frame"] >> 1) | 0x200)

    # Input synchronizer and PLL.
    selected_input = actual_tx if loop else rxd
    m["input_history"] = [selected_input] + history[:7]
    m["phase1"] = s["phase"]
    m["phase2"] = s["phase1"]
    m["phase3"] = s["phase2"]
    if oversample:
        m["remembered"] = line
    if not rst:
        m["phase"] = 1
        m["change"] = 0
    else:
        if early != line or early != s["remembered"]:
            m["change"] = 1
        elif oversample:
            m["change"] = 0
        if oversample:
            if s["change"]:
                m["phase"] = 3 if s["phase"] == 1 else 0
            else:
                m["phase"] = (s["phase"] + 1) & 3

    # Receiver.
    m["receiving"] = int(s["rcount"] != 10)
    m["rcount1"] = s["rcount"]
    m["rcount2"] = s["rcount1"]
    if not rst:
        m["rcount"] = 10
    elif not s["receiving"] and line == 0 and previous_line == 1:
        m["rcount"] = 0
    elif s["receiving"] and sample:
        m["rcount"] = (s["rcount"] + 1) & 15

    if s["receiving"] and sample:
        m["rshift"] = (s["rshift"] >> 1) | (line << 9)
        m["rvalid"] = (s["rvalid"] >> 1) | 0x200

    return {
        "txd": m["txd"],
        "full": fifo_full(m["tw"], m["tr"], m["twrap"]),
        "empty": fifo_empty(m["rw"], m["rr"], m["rwrap"]),
        "rts": m["rts"],
        "dout": m["rmem"][m["rr"]],
    }


class Bench:
    def setup(self, dut):
        self.dut = dut
        self.model = new_model()
        self.cycle = 0
        self.rst = 0
        self.div0 = 3
        self.div1 = 3
        self.loop = 0
        self.rxd = 1
        self.cts = 1
        self.din = 0
        self.we = 0
        self.re = 0
        dut.clk.value = 0

    async def step(self, check=True):
        d = self.dut
        d.rst.value = self.rst
        d.div0.value = self.div0
        d.div1.value = self.div1
        d.loop.value = self.loop
        d.rxd_i.value = self.rxd
        d.cts_i.value = self.cts
        d.din_i.value = self.din
        d.we_i.value = self.we
        d.re_i.value = self.re

        await Timer(5, unit="ns")
        try:
            actual_tx = int(d.txd_o.value)
        except ValueError:
            actual_tx = 1

        inputs = (
            self.rst, self.div0, self.div1, self.loop, self.rxd,
            self.cts, self.din, self.we, self.re,
        )
        expected = model_edge(self.model, inputs, actual_tx)
        d.clk.value = 1
        await Timer(5, unit="ns")
        self.cycle += 1

        if check:
            ports = (
                ("txd", d.txd_o),
                ("full", d.full_o),
                ("empty", d.empty_o),
                ("rts", d.rts_o),
                ("dout", d.dout_o),
            )
            for name, port in ports:
                want = expected[name]
                if want is not None:
                    try:
                        got = int(port.value)
                    except ValueError:
                        assert False, "cycle %d: %s is unresolved, expected %d" % (
                            self.cycle, name, want
                        )
                    assert got == want, (
                        "cycle %d: %s got %d expected %d; inputs %s"
                        % (self.cycle, name, got, want, inputs)
                    )
        d.clk.value = 0

    async def run(self, cycles, check=True):
        for unused in range(cycles):
            await self.step(check)

    async def push(self, byte):
        self.din = byte
        self.we = 1
        await self.step()
        self.we = 0

    async def send(self, byte, period, stop=1):
        self.rxd = 0
        await self.run(period)
        for bit in range(8):
            self.rxd = (byte >> bit) & 1
            await self.run(period)
        self.rxd = stop
        await self.run(period)
        self.rxd = 1
        await self.run(period)


@cocotb.test()
async def serial_and_fifo_model(dut):
    b = Bench()
    b.setup(dut)
    rng = Random(918247)

    # Establish known reset state and flush the unreset synchronizers.
    await b.run(24, check=False)
    b.rst = 1
    await b.run(100)

    # Fill the transmitter while CTS prevents a start. Exercise full,
    # overwrite, and wrapping behavior before allowing transmission.
    for byte in (0x00, 0xFF, 0x81, 0x42, 0xA5, 0x3C):
        await b.push(byte)
        await b.run(3)
    b.loop = 1
    b.cts = 0
    await b.run(3000)

    # Intermittent pushes and receive reads, including reads while empty.
    for cycle in range(4500):
        b.we = int(rng.randrange(100) < 2)
        b.din = rng.randrange(256)
        b.re = int(rng.randrange(100) < 3)
        if cycle % 137 == 0:
            b.cts = rng.randrange(2)
        await b.step()
    b.we = 0
    b.re = 0
    b.cts = 0
    await b.run(1800)

    # Reset after activity; FIFO storage is deliberately not assumed reset.
    b.cts = 1
    b.loop = 0
    b.rxd = 1
    b.rst = 0
    await b.run(24)
    b.rst = 1
    await b.run(100)

    # External serial frames. For these settings the oversampling period is
    # 15 clocks and a bit lasts 60 clocks.
    for byte in (0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x69, 0x96):
        await b.send(byte, 60)
    # Drain and wrap the receive FIFO, then send more patterns.
    b.re = 1
    await b.run(4)
    b.re = 0
    await b.run(30)
    for byte in (0x37, 0xC8, 0xF0, 0x0F):
        await b.send(byte, 60)
        b.re = 1
        await b.step()
        b.re = 0
        await b.run(20)

    # Invalid stop bits and short line disturbances are still governed by the
    # specified receiver state machine; it does not validate frame bits.
    await b.send(0xA6, 60, stop=0)
    await b.run(180)
    for width in (1, 3, 7, 15, 30):
        b.rxd = 0
        await b.run(width)
        b.rxd = 1
        await b.run(700)

    # Change divider settings and loop selection while traffic is in flight.
    # The reference uses the current values, including counter wraparound.
    b.cts = 0
    for cycle in range(5000):
        if cycle % 311 == 0:
            b.div0 = rng.choice((1, 2, 3, 5, 9))
            b.div1 = rng.choice((1, 2, 3, 4, 7))
        if cycle % 173 == 0:
            b.loop = rng.randrange(2)
        if cycle % 89 == 0:
            b.rxd = rng.randrange(2)
        if cycle % 127 == 0:
            b.cts = rng.randrange(2)
        b.we = int(rng.randrange(100) < 2)
        b.din = rng.randrange(256)
        b.re = int(rng.randrange(100) < 4)
        await b.step()
    b.we = 0
    b.re = 0
    b.rxd = 1
    await b.run(200)
