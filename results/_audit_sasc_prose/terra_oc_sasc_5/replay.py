"""Replay the stimulus of oc_sasc#5 receive_and_loopback on the VERIFIED cycle model
(scripts/spec_checks/test_oc_sasc_spec.py, class Model; 0 mismatches vs golden on ~1M values).

Prints: bit-tick spacing for div0=3, div1=2, and what the model predicts at each explicit assert of the test,
for a given serial bit length (the suite used 60; the spec gives 40 for these dividers).

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/terra_oc_sasc_5/replay.py 60
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402


class Bench:
    def __init__(s):
        s.m = Model()
        s.v = dict(div0=3, div1=2, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
        s.rst = 0
        s.cyc = 0
        s.ticks = []
        s.writes = []

    def cycle(s, n=1):
        for _ in range(n):
            if not s.rst:
                s.m.areset()
            if s.m.sio_ce:
                s.ticks.append(s.cyc)
            le, rw = s.m.edge(s.rst, dict(s.v))
            if rw:
                s.writes.append((s.cyc, s.m.R.mem[(s.m.R.wp - 1) % 4]))
            s.cyc += 1

    def out(s):
        return s.m.outputs()

    def push(s, x):
        s.v["din_i"] = x; s.v["we_i"] = 1; s.cycle(); s.v["we_i"] = 0

    def pop(s):
        s.v["re_i"] = 1; s.cycle(); s.v["re_i"] = 0


def check(tag, got, want):
    print(f"  {'ok  ' if got == want else 'FAIL'} {tag}: model={got!r} test_expects={want!r}")


def main(bit):
    b = Bench()
    b.cycle(1 + 48)          # initialize(): first edge + 48 cycles in reset
    b.rst = 1
    b.cycle(12)

    def send_byte(value, stop=1):
        b.v["rxd_i"] = 0; b.cycle(bit)
        for k in range(8):
            b.v["rxd_i"] = (value >> k) & 1; b.cycle(bit)
        b.v["rxd_i"] = stop; b.cycle(bit)
        b.v["rxd_i"] = 1; b.cycle(90)

    expected = [0x00, 0xFF, 0xA5, 0x3C]
    for x in expected:
        send_byte(x)
    b.cycle(100)
    o = b.out()
    print(f"bit length {bit}: bit ticks at {b.ticks[:6]} ... spacing {sorted(set(y - x for x, y in zip(b.ticks, b.ticks[1:])))}")
    print("  rx FIFO writes so far (cycle, byte):", [(c, hex(x) if x is not None else None) for c, x in b.writes])
    check("empty_o after 4 frames", o["empty_o"], 0)
    check("rts_o after 4 frames", o["rts_o"], 1)
    send_byte(0x69)
    b.cycle(100)
    for x in expected:
        o = b.out()
        check("empty_o before pop", o["empty_o"], 0)
        check("dout_o", o["dout_o"], x)
        b.pop(); b.cycle(2)
    check("empty_o after 4 pops", b.out()["empty_o"], 1)
    b.v["loop"] = 1; b.v["cts_i"] = 0
    lb = [0x12, 0xE7, 0x80, 0x5A]
    for x in lb:
        b.push(x)
    b.cycle(3500)
    for x in lb:
        o = b.out()
        check("loop empty_o before pop", o["empty_o"], 0)
        check("loop dout_o", o["dout_o"], x)
        b.pop(); b.cycle(2)
    check("empty_o after loop pops", b.out()["empty_o"], 1)
    b.pop(); b.cycle(20)
    b.v["loop"] = 0
    send_byte(0xD2)
    b.cycle(100)
    print("  all rx FIFO writes (cycle, byte):", [(c, hex(x) if x is not None else None) for c, x in b.writes])
    print("  final outputs:", b.out())


if __name__ == "__main__":
    for a in sys.argv[1:] or ["60", "40"]:
        main(int(a))
