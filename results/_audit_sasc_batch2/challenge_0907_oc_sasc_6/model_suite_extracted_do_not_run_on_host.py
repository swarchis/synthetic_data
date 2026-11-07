import cocotb
from cocotb.triggers import Timer
from random import Random


class Model:
    def __init__(self):
        self.s = {
            "ps": 0, "ps_clr": 0, "br_cnt": 0, "br_clr": 0,
            "x4_r": 0, "x4_t": 0, "ce4": 0, "cnt": 0,
            "ce_r": 0, "ce": 0,
            "tw": 0, "tr": 0, "tg": 0,
            "rw": 0, "rr": 0, "rg": 0,
            "tx_empty_r": 1, "load": 0, "hold": 0,
            "tx_cnt": 9, "shift": 0, "shift_r": 0, "txd": 1,
            "d0": 0, "d1": 0, "d2": 0, "d3": 0, "d4": 0, "d5": 0,
            "rxd_s": 0, "rxd_r": 0, "rxd_r1": 0, "change": 0,
            "state": 1, "ce1": 0, "ce2": 0, "rx_ce": 0,
            "rx_cnt": 10, "rx_go": 0, "rxr": 0,
            "valid": 0, "valid_r": 0, "rts": 0,
        }
        self.txmem = [None, None, None, None]
        self.rxmem = [None, None, None, None]
        self.inputs = {
            "rst": 0, "div0": 3, "div1": 2, "loop": 0,
            "rxd": 1, "cts": 1, "din": 0, "we": 0, "re": 0,
        }
        self.cycles = 0

    def advance(self):
        s = self.s
        i = self.inputs

        # The FIFO pointers and DPLL state have asynchronous reset.
        if not i["rst"]:
            s["tw"] = 0
            s["tr"] = 0
            s["rw"] = 0
            s["rr"] = 0
            s["state"] = 1

        n = s.copy()
        tx_empty = int(s["tw"] == s["tr"] and not s["tg"])
        rx_full = int(s["rw"] == s["rr"] and s["rg"])
        load_e = s["load"] and s["ce"]
        rx_we = s["valid"] and not s["valid_r"] and not rx_full
        tx_head = self.txmem[s["tr"]]

        # Data memories have no reset. Reads use the pre-edge contents.
        if i["we"]:
            self.txmem[s["tw"]] = i["din"]
        if rx_we:
            self.rxmem[s["rw"]] = (s["rxr"] >> 2) & 255

        if not i["rst"]:
            n["tw"] = 0
            n["tr"] = 0
            n["tg"] = 0
            n["rw"] = 0
            n["rr"] = 0
            n["rg"] = 0
        else:
            if i["we"]:
                n["tw"] = (s["tw"] + 1) & 3
            if load_e:
                n["tr"] = (s["tr"] + 1) & 3
            if i["we"] and ((s["tw"] + 1) & 3) == s["tr"]:
                n["tg"] = 1
            elif load_e:
                n["tg"] = 0

            if rx_we:
                n["rw"] = (s["rw"] + 1) & 3
            if i["re"]:
                n["rr"] = (s["rr"] + 1) & 3
            if rx_we and ((s["rw"] + 1) & 3) == s["rr"]:
                n["rg"] = 1
            elif i["re"]:
                n["rg"] = 0

        # Baud generator.
        n["ps_clr"] = int(s["ps"] == i["div0"])
        n["br_clr"] = int(s["br_cnt"] == i["div1"])
        n["x4_r"] = s["br_clr"]
        n["x4_t"] = int(s["br_clr"] and not s["x4_r"])
        n["ce4"] = s["x4_t"]
        n["ce_r"] = int(s["cnt"] == 0)
        n["ce"] = int(s["cnt"] == 0 and not s["ce_r"])
        if not i["rst"]:
            n["ps"] = 0
            n["br_cnt"] = 0
            n["cnt"] = 0
        else:
            n["ps"] = 0 if s["ps_clr"] else (s["ps"] + 1) & 255
            if s["br_clr"]:
                n["br_cnt"] = 0
            elif s["ps_clr"]:
                n["br_cnt"] = (s["br_cnt"] + 1) & 255
            if s["br_clr"] and not s["x4_r"]:
                n["cnt"] = (s["cnt"] + 1) & 3

        # Transmitter.
        n["load"] = int(not s["tx_empty_r"] and not s["shift"] and not i["cts"])
        n["shift"] = int(s["tx_cnt"] != 9)
        if load_e:
            # A transmitter load should only address a previously written entry.
            assert tx_head is not None, "model encountered an unwritten transmit entry"
            n["hold"] = (1 << 9) | (tx_head << 1)
        elif s["shift"] and s["ce"]:
            n["hold"] = (1 << 9) | (s["hold"] >> 1)

        if not i["rst"]:
            n["tx_empty_r"] = 1
            n["tx_cnt"] = 9
            n["shift_r"] = 0
            n["txd"] = 1
        else:
            if s["ce"]:
                n["tx_empty_r"] = tx_empty
                n["shift_r"] = s["shift"]
                n["txd"] = (s["hold"] & 1) if (s["shift"] or s["shift_r"]) else 1
            if load_e:
                n["tx_cnt"] = 0
            elif s["shift"] and s["ce"]:
                n["tx_cnt"] = (s["tx_cnt"] + 1) & 15

        # Receiver input pipeline and DPLL.
        serial_in = s["txd"] if i["loop"] else i["rxd"]
        n["d0"] = serial_in
        n["d1"] = s["d0"]
        n["d2"] = s["d1"]
        n["d3"] = s["d2"]
        n["d4"] = s["d3"]
        n["d5"] = s["d4"]
        n["rxd_s"] = s["d5"]
        n["rxd_r"] = s["rxd_s"]
        if s["ce4"]:
            n["rxd_r1"] = s["rxd_s"]
        n["ce1"] = int(s["state"] == 1)
        n["ce2"] = s["ce1"]
        n["rx_ce"] = int(s["ce1"] and not s["ce2"])

        if not i["rst"]:
            n["change"] = 0
            n["state"] = 1
        else:
            if s["d1"] != s["rxd_r1"] or s["d1"] != s["rxd_s"]:
                n["change"] = 1
            elif s["ce4"]:
                n["change"] = 0
            if s["ce4"]:
                if s["change"]:
                    n["state"] = [0, 3, 0, 0][s["state"]]
                else:
                    n["state"] = (s["state"] + 1) & 3

        # Receiver frame logic.
        n["rx_go"] = int(s["rx_cnt"] != 10)
        n["valid"] = int(s["rx_cnt"] == 9)
        n["valid_r"] = s["valid"]
        n["rts"] = rx_full
        if s["rx_go"] and s["rx_ce"]:
            n["rxr"] = (s["rxd_s"] << 9) | (s["rxr"] >> 1)
        if not i["rst"]:
            n["rx_cnt"] = 10
        elif not s["rx_go"] and s["rxd_r"] and not s["rxd_s"]:
            n["rx_cnt"] = 0
        elif s["rx_go"] and s["rx_ce"]:
            n["rx_cnt"] = (s["rx_cnt"] + 1) & 15

        self.s = n
        self.cycles += 1

    def check(self, dut):
        s = self.s
        tx_full = int(s["tw"] == s["tr"] and s["tg"])
        rx_empty = int(s["rw"] == s["rr"] and not s["rg"])
        assert int(dut.full_o.value) == tx_full, ("full", self.cycles)
        assert int(dut.empty_o.value) == rx_empty, ("empty", self.cycles)
        assert int(dut.rts_o.value) == s["rts"], ("rts", self.cycles)
        assert int(dut.txd_o.value) == s["txd"], ("txd", self.cycles)
        head = self.rxmem[s["rr"]]
        if head is not None:
            assert int(dut.dout_o.value) == head, ("dout", self.cycles, head)


async def step(dut, model, count=1, check=True, **changes):
    model.inputs.update(changes)
    for unused in range(count):
        i = model.inputs
        dut.clk.value = 0
        dut.rst.value = i["rst"]
        dut.div0.value = i["div0"]
        dut.div1.value = i["div1"]
        dut.loop.value = i["loop"]
        dut.rxd_i.value = i["rxd"]
        dut.cts_i.value = i["cts"]
        dut.din_i.value = i["din"]
        dut.we_i.value = i["we"]
        dut.re_i.value = i["re"]
        await Timer(5, unit="ns")
        model.advance()
        dut.clk.value = 1
        await Timer(5, unit="ns")
        if check:
            model.check(dut)


async def reset(dut, model):
    await step(dut, model, 40, rst=0, div0=3, div1=2,
               loop=0, rxd=1, cts=1, we=0, re=0)
    await step(dut, model, 100, rst=1)


async def send_rx(dut, model, byte, stop=1):
    # For div0=3, div1=2, the steady bit period is 60 clocks.
    await step(dut, model, 60, rxd=0)
    for bit in range(8):
        await step(dut, model, 60, rxd=(byte >> bit) & 1)
    await step(dut, model, 60, rxd=stop)
    await step(dut, model, 120, rxd=1)


async def pop_rx(dut, model, expected):
    assert int(dut.empty_o.value) == 0
    assert int(dut.dout_o.value) == expected
    await step(dut, model, re=1)
    await step(dut, model, re=0)


@cocotb.test()
async def exercise_controller(dut):
    model = Model()
    # Let all unreset pipeline registers settle before comparing.
    await step(dut, model, 50, check=False)
    await step(dut, model, 100, rst=1)

    # FIFO full, and the specified overwrite even while full.
    for byte in [0x11, 0x22, 0x33, 0x44]:
        await step(dut, model, din=byte, we=1)
    assert int(dut.full_o.value) == 1
    await step(dut, model, din=0x55, we=1)
    assert int(dut.full_o.value) == 0
    await step(dut, model, we=0, count=100)

    await reset(dut, model)

    # Fill the receive FIFO, drop a fifth frame, then drain it.
    received = [0x00, 0xff, 0x96, 0x35]
    for byte in received:
        await send_rx(dut, model, byte)
    assert int(dut.rts_o.value) == 1
    await send_rx(dut, model, 0xa7)
    for byte in received:
        await pop_rx(dut, model, byte)
    assert int(dut.empty_o.value) == 1

    # Stop bit is not checked.
    await send_rx(dut, model, 0x69, stop=0)
    await pop_rx(dut, model, 0x69)

    # Empty reads are not blocked; exercise pointer wrap and stored entries.
    await step(dut, model, 5, re=1)
    await step(dut, model, re=0, count=10)
    await reset(dut, model)

    # Internal loopback, including CTS blocking and queued frames.
    await step(dut, model, loop=1, cts=1)
    for byte in [0x01, 0x80, 0x5a, 0xe3]:
        await step(dut, model, we=1, din=byte)
    await step(dut, model, 250, we=0)
    assert int(dut.full_o.value) == 1
    assert int(dut.txd_o.value) == 1
    await step(dut, model, 4500, cts=0)
    assert int(dut.rts_o.value) == 1
    for byte in [0x01, 0x80, 0x5a, 0xe3]:
        await pop_rx(dut, model, byte)
    assert int(dut.empty_o.value) == 1

    await reset(dut, model)

    # Mid-frame CTS changes, simultaneous FIFO operations, changing dividers,
    # asynchronous serial transitions, and loopback switching.
    rng = Random(381927)
    for cycle in range(12000):
        changes = {
            "we": int(rng.randrange(30) == 0),
            "re": int(rng.randrange(47) == 0),
        }
        if changes["we"]:
            changes["din"] = rng.randrange(256)
        if cycle % 89 == 0:
            changes["cts"] = rng.randrange(2)
        if cycle % 53 == 0:
            changes["rxd"] = rng.randrange(2)
        if cycle % 1200 == 0:
            changes["loop"] = rng.randrange(2)
        if cycle % 1500 == 0:
            choices = [(3, 2), (1, 3), (0, 1), (5, 4),
                       (2, 0), (7, 1), (1, 2), (3, 3)]
            changes["div0"], changes["div1"] = choices[(cycle // 1500) % len(choices)]
        await step(dut, model, **changes)

    await step(dut, model, 300, we=0, re=0, cts=1, rxd=1, loop=0)
