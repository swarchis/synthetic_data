import cocotb
from cocotb.triggers import Timer
from random import Random


class Model:
    def __init__(self, dut):
        self.dut = dut
        self.inputs = {
            "rst": 0, "div0": 2, "div1": 4, "loop": 0,
            "rxd": 1, "cts": 1, "din": 0, "we": 0, "re": 0,
        }
        self.s = {
            "ps": 0, "ps_clr": 0, "br_cnt": 0, "br_clr": 0,
            "x4_r": 0, "x4_t": 0, "ce4": 0, "cnt": 0,
            "ce_r": 0, "ce": 0,
            "twp": 0, "trp": 0, "tgb": 0,
            "rwp": 0, "rrp": 0, "rgb": 0,
            "txempty_r": 1, "load": 0, "hold": 0,
            "txcnt": 9, "shift": 0, "shift_r": 0, "txd": 1,
            "d": [1, 1, 1, 1, 1, 1], "rxd_s": 1, "rxd_r": 1,
            "rxd_r1": 1, "change": 0, "state": 1,
            "ce_r1": 1, "ce_r2": 1, "rxce": 0,
            "rxcnt": 10, "rxgo": 0, "rxr": 0,
            "valid": 0, "valid_r": 0, "rts": 0,
        }
        self.txmem = [None, None, None, None]
        self.rxmem = [None, None, None, None]
        self.cycle = 0

    async def step(self, check=True, **changes):
        self.inputs.update(changes)
        i = self.inputs
        d = self.dut

        d.clk.value = 0
        d.rst.value = i["rst"]
        d.div0.value = i["div0"]
        d.div1.value = i["div1"]
        d.loop.value = i["loop"]
        d.rxd_i.value = i["rxd"]
        d.cts_i.value = i["cts"]
        d.din_i.value = i["din"]
        d.we_i.value = i["we"]
        d.re_i.value = i["re"]

        # These registers have asynchronous active-low reset.
        if not i["rst"]:
            self.s["twp"] = 0
            self.s["trp"] = 0
            self.s["rwp"] = 0
            self.s["rrp"] = 0
            self.s["state"] = 1

        await Timer(5, unit="ns")
        d.clk.value = 1

        s = self.s
        n = s.copy()
        reset = not i["rst"]
        txempty = int(s["twp"] == s["trp"] and not s["tgb"])
        txfull = int(s["twp"] == s["trp"] and s["tgb"])
        rxfull = int(s["rwp"] == s["rrp"] and s["rgb"])
        load_e = s["load"] and s["ce"]
        rxwe = s["valid"] and not s["valid_r"] and not rxfull
        serial = s["txd"] if i["loop"] else i["rxd"]

        # FIFO memories have no reset.
        if i["we"]:
            self.txmem[s["twp"]] = i["din"]
        if rxwe:
            self.rxmem[s["rwp"]] = (s["rxr"] >> 2) & 255

        if reset:
            n["twp"] = n["trp"] = n["tgb"] = 0
            n["rwp"] = n["rrp"] = n["rgb"] = 0
        else:
            if i["we"]:
                n["twp"] = (s["twp"] + 1) & 3
            if load_e:
                n["trp"] = (s["trp"] + 1) & 3
            if i["we"] and ((s["twp"] + 1) & 3) == s["trp"]:
                n["tgb"] = 1
            elif load_e:
                n["tgb"] = 0

            if rxwe:
                n["rwp"] = (s["rwp"] + 1) & 3
            if i["re"]:
                n["rrp"] = (s["rrp"] + 1) & 3
            if rxwe and ((s["rwp"] + 1) & 3) == s["rrp"]:
                n["rgb"] = 1
            elif i["re"]:
                n["rgb"] = 0

        # Baud generator.
        n["ps_clr"] = int(s["ps"] == i["div0"])
        n["br_clr"] = int(s["br_cnt"] == i["div1"])
        n["x4_r"] = s["br_clr"]
        n["x4_t"] = int(s["br_clr"] and not s["x4_r"])
        n["ce4"] = s["x4_t"]
        n["ce_r"] = int(s["cnt"] == 0)
        n["ce"] = int(s["cnt"] == 0 and not s["ce_r"])
        if reset:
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

        # Transmitter. Read the old FIFO head, before a simultaneous write.
        n["load"] = int(not s["txempty_r"] and not s["shift"] and not i["cts"])
        n["shift"] = int(s["txcnt"] != 9)
        if load_e:
            byte = self.txmem[s["trp"]]
            if byte is not None:
                n["hold"] = (1 << 9) | (byte << 1)
            else:
                n["hold"] = 0
        elif s["shift"] and s["ce"]:
            n["hold"] = (1 << 9) | (s["hold"] >> 1)

        if reset:
            n["txempty_r"] = 1
            n["txcnt"] = 9
            n["shift_r"] = 0
            n["txd"] = 1
        else:
            if s["ce"]:
                n["txempty_r"] = txempty
                n["shift_r"] = s["shift"]
                n["txd"] = (s["hold"] & 1) if (s["shift"] or s["shift_r"]) else 1
            if load_e:
                n["txcnt"] = 0
            elif s["shift"] and s["ce"]:
                n["txcnt"] = (s["txcnt"] + 1) & 15

        # Receiver input pipeline and DPLL.
        n["d"] = [serial] + s["d"][:5]
        n["rxd_s"] = s["d"][5]
        n["rxd_r"] = s["rxd_s"]
        if s["ce4"]:
            n["rxd_r1"] = s["rxd_s"]
        if reset:
            n["change"] = 0
            n["state"] = 1
        else:
            if s["d"][1] != s["rxd_r1"] or s["d"][1] != s["rxd_s"]:
                n["change"] = 1
            elif s["ce4"]:
                n["change"] = 0
            if s["ce4"]:
                if s["change"]:
                    n["state"] = [0, 3, 0, 0][s["state"]]
                else:
                    n["state"] = (s["state"] + 1) & 3
        n["ce_r1"] = int(s["state"] == 1)
        n["ce_r2"] = s["ce_r1"]
        n["rxce"] = int(s["ce_r1"] and not s["ce_r2"])

        start = s["rxd_r"] and not s["rxd_s"]
        n["rxgo"] = int(s["rxcnt"] != 10)
        n["valid"] = int(s["rxcnt"] == 9)
        n["valid_r"] = s["valid"]
        n["rts"] = rxfull
        if s["rxgo"] and s["rxce"]:
            n["rxr"] = (s["rxd_s"] << 9) | (s["rxr"] >> 1)
        if reset:
            n["rxcnt"] = 10
        elif not s["rxgo"] and start:
            n["rxcnt"] = 0
        elif s["rxgo"] and s["rxce"]:
            n["rxcnt"] = (s["rxcnt"] + 1) & 15

        self.s = n
        self.cycle += 1
        await Timer(5, unit="ns")

        if check:
            expected_full = int(n["twp"] == n["trp"] and n["tgb"])
            expected_empty = int(n["rwp"] == n["rrp"] and not n["rgb"])
            assert int(d.full_o.value) == expected_full, ("full", self.cycle)
            assert int(d.empty_o.value) == expected_empty, ("empty", self.cycle)
            assert int(d.rts_o.value) == n["rts"], ("rts", self.cycle)
            assert int(d.txd_o.value) == n["txd"], ("txd", self.cycle)
            byte = self.rxmem[n["rrp"]]
            if byte is not None:
                assert int(d.dout_o.value) == byte, ("dout", self.cycle, byte)


async def idle(m, cycles, **changes):
    for k in range(cycles):
        if k == 0:
            await m.step(**changes)
        else:
            await m.step()


async def send(m, byte, bit_cycles, stop=1):
    bits = [0]
    for k in range(8):
        bits.append((byte >> k) & 1)
    bits.append(stop)
    for bit in bits:
        await idle(m, bit_cycles, rxd=bit)
    await idle(m, bit_cycles * 2, rxd=1)


@cocotb.test()
async def exercise_controller(dut):
    m = Model(dut)
    rng = Random(73492)

    # Let all unreset pipeline registers settle before checking outputs.
    await idle(m, 100, rst=0)
    await idle(m, 200, rst=1)

    # Measure the steady four-times tick period from the reference table.
    ticks = []
    for k in range(400):
        await m.step()
        if m.s["ce4"]:
            ticks.append(k)
    bit_cycles = 4 * (ticks[-1] - ticks[-2])

    # Fill and deliberately overflow the unprotected transmit FIFO.
    for byte in [0x00, 0xff, 0x55, 0xa6, 0x39]:
        await m.step(we=1, din=byte, cts=1)
    await idle(m, bit_cycles * 3, we=0)
    await idle(m, bit_cycles * 55, cts=0, loop=1)

    # Drain receive entries, including reads when empty.
    for k in range(8):
        await m.step(re=1)
        await m.step(re=0)

    # External frames: fill RX, drop on full, drain, wrap pointers, and
    # include a low stop bit (which the receiver does not validate).
    await idle(m, bit_cycles * 3, loop=0, rxd=1, cts=1)
    for byte in [0x00, 0xff, 0x81, 0x7e, 0x35, 0xc2]:
        await send(m, byte, bit_cycles)
    for k in range(3):
        await m.step(re=1)
        await m.step(re=0)
    await send(m, 0x96, bit_cycles, stop=0)
    await send(m, 0x4b, bit_cycles)
    for k in range(7):
        await m.step(re=1)
        await m.step(re=0)

    # Queued transmit traffic, changing CTS during frames, and loopback.
    await idle(m, bit_cycles * 3, loop=1, cts=1)
    for byte in [0x12, 0x80, 0x01, 0xe7]:
        await m.step(we=1, din=byte)
    await m.step(we=0, cts=0)
    for k in range(bit_cycles * 48):
        changes = {}
        if k % (bit_cycles * 3) == 0:
            changes["cts"] = rng.randrange(2)
        if k % (bit_cycles * 5) == 0:
            changes["re"] = 1
        elif k % (bit_cycles * 5) == 1:
            changes["re"] = 0
        await m.step(**changes)

    # Dynamic divider changes, reset during operation, simultaneous FIFO
    # operations, short input glitches, and arbitrary flow-control changes.
    await idle(m, 100, rst=0, we=0, re=0, rxd=1, cts=1, loop=0)
    await idle(m, 100, rst=1)
    for k in range(18000):
        changes = {}
        if k % 311 == 0:
            changes["div0"] = rng.choice([0, 1, 2, 3, 7, 255])
            changes["div1"] = rng.choice([0, 1, 2, 4, 9, 255])
        if k % 127 == 0:
            changes["loop"] = rng.randrange(2)
        if k % 37 == 0:
            changes["cts"] = rng.randrange(2)
        if k % 53 == 0:
            changes["rxd"] = rng.randrange(2)
        changes["we"] = int(rng.randrange(23) == 0)
        changes["re"] = int(rng.randrange(31) == 0)
        if changes["we"]:
            changes["din"] = rng.randrange(256)
        if k in [3900, 9200, 14500]:
            changes["rst"] = 0
        if k in [3912, 9212, 14512]:
            changes["rst"] = 1
        await m.step(**changes)
