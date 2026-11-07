"""Replay the exact stimulus of oc_sasc#0 (run 0906) :: external_receive_fifo_and_framing through
spec-derived cycle models and list the values the test checks, next to the golden RTL's values
(from probe/probe_<period>.json, produced by probe/run_probe.sh).

Models: the verified model (scripts/spec_checks/test_oc_sasc_spec.py) and the three independent
prose-spec readers' models (experiments/spec_style/models/prose{1,2,3}.py, written from
experiments/spec_style/oc_sasc_prose.md alone). If every prose model predicts golden's values,
the prose spec determines golden's behavior under this stimulus.

    cd /Users/swarchisk./Downloads/rtl-env && docker run --rm --network none -v "$(pwd)":/work:ro -w /work \
        rtl-env python3 results/_audit_sasc_batch2/0906_oc_sasc_0/replay_models.py 80 60
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(Path(path).parent))
    spec.loader.exec_module(mod)
    return mod.Model


MODELS = {"verified": ROOT / "scripts/spec_checks/test_oc_sasc_spec.py"}
for k in (1, 2, 3):
    MODELS[f"prose{k}"] = ROOT / f"experiments/spec_style/models/prose{k}.py"


class Bench:
    """Same input sequence as the suite's Bench; outputs read after each edge, as the suite does."""

    def __init__(self, model):
        self.m = model
        self.v = {"div0": 3, "div1": 3, "loop": 0, "rxd_i": 1, "cts_i": 1, "din_i": 0, "we_i": 0, "re_i": 0}
        self.rst = 0
        self.cyc = 0

    def tick(self):
        if not self.rst:
            self.m.areset()
        self.m.edge(self.rst, dict(self.v))
        self.cyc += 1

    def ticks(self, n):
        for _ in range(n):
            self.tick()

    def out(self, name):
        return self.m.outputs()[name]


def run(model, period):
    b = Bench(model)
    checks = []

    def chk(line, name, want):
        got = b.out(name)
        checks.append({"line": line, "cyc": b.cyc, "sig": name, "got": got, "want": want})

    def send(value, stop=1):
        b.v["rxd_i"] = 0
        b.ticks(period)
        for bit in range(8):
            b.v["rxd_i"] = (value >> bit) & 1
            b.ticks(period)
        b.v["rxd_i"] = stop
        b.ticks(period)
        b.v["rxd_i"] = 1
        b.ticks(240)

    def pop(line, value):
        chk(line, "empty_o", 0)
        chk(line, "dout_o", value)
        b.v["re_i"] = 1
        b.tick()
        b.v["re_i"] = 0

    # reset(): 12 cycles with rst = 0, rxd = 1
    b.rst = 0
    b.ticks(12)
    b.rst = 1
    b.ticks(400)
    chk(225, "empty_o", 1)
    chk(226, "rts_o", 0)
    values = (0x00, 0xA5, 0x81, 0x7E)
    for value in values:
        send(value)
        chk(231, "empty_o", 0)
    b.ticks(4)
    chk(233, "rts_o", 1)
    send(0x53)
    chk(237, "rts_o", 1)
    pop(239, values[0])
    chk(241, "rts_o", 1)
    b.tick()
    chk(243, "rts_o", 0)
    send(0xC3)
    b.ticks(4)
    chk(248, "rts_o", 1)
    for value in (values[1], values[2], values[3], 0xC3):
        pop(250, value)
    b.tick()
    chk(252, "empty_o", 1)
    chk(253, "rts_o", 0)
    send(0xD2, stop=0)
    pop(257, 0xD2)
    b.tick()
    chk(259, "empty_o", 1)
    return checks


def main():
    for period in [int(a) for a in sys.argv[1:]] or [80, 60]:
        rtl = json.loads((HERE / "probe" / f"probe_{period}.json").read_text())["checks"]
        cols = {name: run(load(path, f"m_{name}")(), period) for name, path in MODELS.items()}
        print(f"=== period {period} cycles per bit: checked value per model vs golden RTL")
        print(f"{'line':>4} {'cyc':>5} {'sig':8} {'suite_wants':>11} {'rtl':>5} " + " ".join(f"{n:>8}" for n in cols))
        disagree = 0
        for i, r in enumerate(rtl):
            row = [cols[n][i]["got"] for n in cols]
            assert all(cols[n][i]["cyc"] == r["cyc"] and cols[n][i]["sig"] == r["sig"] for n in cols)
            disagree += any(x != r["got"] for x in row)
            mark = "  <- suite expects otherwise" if r["want"] != r["got"] else ""
            print(f"{r['line']:>4} {r['cyc']:>5} {r['sig']:8} {r['want']:>11} {r['got']!s:>5} "
                  + " ".join(f"{x!s:>8}" for x in row) + mark)
        print(f"model/RTL disagreements at checked points: {disagree}\n")


if __name__ == "__main__":
    main()
