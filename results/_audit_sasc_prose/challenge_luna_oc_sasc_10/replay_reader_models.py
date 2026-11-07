"""Replay oc_sasc#10's two tests, cycle by cycle, against independently written cycle models.

Models: the three prose-only readers (experiments/spec_style/models/prose{1,2,3}.py), the two table-only
readers (table{1,2}.py) and the verified reference (scripts/spec_checks/test_oc_sasc_spec.py Model).
The input sequence mirrors the suite: start() sets div0, div1 (and every other input) at time 0 with
rst = 0, 8 reset edges, release at the falling edge; inputs change only just after falling edges, and
outputs are read there (state after the last rising edge). Interface per experiments/spec_style/README.md.

Run in the container (read-only mount is enough):
  docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
      python3 results/_audit_sasc_prose/challenge_luna_oc_sasc_10/replay_reader_models.py
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "spec_checks"))


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Model


MODELS = {
    "prose1": ROOT / "experiments/spec_style/models/prose1.py",
    "prose2": ROOT / "experiments/spec_style/models/prose2.py",
    "prose3": ROOT / "experiments/spec_style/models/prose3.py",
    "table1": ROOT / "experiments/spec_style/models/table1.py",
    "table2": ROOT / "experiments/spec_style/models/table2.py",
    "ref":    ROOT / "scripts/spec_checks/test_oc_sasc_spec.py",
}


class Fail(Exception):
    pass


class Sim:
    def __init__(self, M, inputs):
        self.m = M()
        self.i = dict(inputs)
        self.rst = 0
        self.m.areset()
        self.cyc = 0
        self.txd_changes = 0
        self.last_txd = None
        self.skip_next_fall = False

    def set(self, **kw):                       # just after a falling edge
        if "rst" in kw:
            self.rst = kw.pop("rst")
        self.i.update(kw)
        if self.rst == 0:
            self.m.areset()

    def out(self):
        return self.m.outputs()

    def fall(self, echo=False):                # rising edge ends this cycle, then the next falling edge
        if self.skip_next_fall:                # cocotb: an await FallingEdge issued just after a rising edge
            self.skip_next_fall = False
            o = self.out()
            if echo:
                self.set(rxd_i=o["txd_o"])
            return o
        self.m.edge(self.rst, dict(self.i))
        self.cyc += 1
        if self.rst == 0:
            self.m.areset()
        o = self.out()
        if self.rst == 1 and o["txd_o"] is not None:
            if self.last_txd is not None and o["txd_o"] != self.last_txd:
                self.txd_changes += 1
            self.last_txd = o["txd_o"]
        if echo:
            self.set(rxd_i=o["txd_o"])
        return o


def check(cond, where):
    if not cond:
        raise Fail(where)


SWITCH = {"on": False}   # True: div1 = 1 through reset, then ClockCycles(100) and div1 = 0 (running regime)


def start(M, div0, div1, loop):
    s = Sim(M, dict(div0=div0, div1=(1 if SWITCH["on"] else div1), loop=loop, rxd_i=1, cts_i=0, din_i=0,
                    we_i=0, re_i=0))
    for _ in range(8):
        s.fall()
    s.set(rst=1)
    if SWITCH["on"]:
        for _ in range(100):
            s.fall()
        s.set(div1=div1)
        s.skip_next_fall = True                 # the next await FallingEdge returns half a cycle later
    return s


def write_byte(s, v, echo=False):
    s.fall(echo); s.set(din_i=v, we_i=1)
    s.fall(echo); s.set(we_i=0)


def pop_byte(s, echo=False):
    v = s.out()["dout_o"]
    s.fall(echo); s.set(re_i=1)
    s.fall(echo); s.set(re_i=0)
    return v


def wait_for_data(s, echo=False, limit=2500):
    for _ in range(limit):
        o = s.fall(echo)
        if o["empty_o"] == 0:
            return
    raise Fail("line 49 (wait_for_data timeout, called from line 90)")


def test1(M, div0, div1):
    s = start(M, div0, div1, 1)
    o = s.out()
    check(o["empty_o"] == 1, "line 70"); check(o["full_o"] == 0, "line 71"); check(o["txd_o"] == 1, "line 72")
    s.set(cts_i=1)
    sent = [0x00, 0xA5, 0x3C, 0xFF]
    for v in sent:
        write_byte(s, v)
    check(s.out()["full_o"] == 1, "line 79")
    for _ in range(300):
        o = s.fall()
        check(o["txd_o"] == 1, "line 83")
    check(s.out()["full_o"] == 1, "line 84")
    s.fall(); s.set(cts_i=0)
    for v in sent:
        wait_for_data(s)
        check(s.out()["dout_o"] == v, f"line 91 (want {v:#x}, model {s.out()['dout_o']})")
        pop_byte(s)
    for _ in range(100):
        s.fall()
    o = s.out()
    check(o["empty_o"] == 1, "line 96"); check(o["full_o"] == 0, "line 97")
    return s


def test2(M, div0, div1):
    s = start(M, div0, div1, 0)
    sent = [0x96, 0x00, 0xE1, 0x5A, 0xC3]
    for v in sent:
        write_byte(s, v, echo=True)
        for _ in range(800):
            s.fall(echo=True)
    for _ in range(50):
        s.fall(echo=True)
    o = s.out()
    check(o["rts_o"] == 1, f"line 116 (rts_o model={o['rts_o']})"); check(o["empty_o"] == 0, "line 117")
    for v in sent[:4]:
        check(s.out()["dout_o"] == v, f"line 120 (want {v:#x}, model {s.out()['dout_o']})")
        pop_byte(s, echo=True)
    for _ in range(100):
        s.fall(echo=True)
    o = s.out()
    check(o["empty_o"] == 1, "line 125"); check(o["rts_o"] == 0, "line 126")
    return s


def run(M, test, div0, div1):
    try:
        s = test(M, div0, div1)
        return f"PASS  (txd_o changes after reset: {s.txd_changes})"
    except Fail as e:
        return f"FAIL at {e}"


if __name__ == "__main__":
    if "--running" in sys.argv:
        SWITCH["on"] = True
        print("REGIME: div1 = 1 through reset; 100 cycles after release div1 := 0 (cocotb patch equivalent)")
        for name, path in MODELS.items():
            M = load(path, "m_" + name)
            print(f"{name:7s} transmit_fifo_cts_and_loopback: {run(M, test1, 0, 0)}")
            print(f"{name:7s} receive_fifo_full_drop_and_external_input: {run(M, test2, 0, 0)}")
        sys.exit(0)
    for name, path in MODELS.items():
        M = load(path, "m_" + name)
        for div1 in (0, 1):
            r1 = run(M, test1, 0, div1)
            r2 = run(M, test2, 0, div1)
            print(f"{name:7s} div0=0 div1={div1}  transmit_fifo_cts_and_loopback: {r1}")
            print(f"{name:7s} div0=0 div1={div1}  receive_fifo_full_drop_and_external_input: {r2}")
