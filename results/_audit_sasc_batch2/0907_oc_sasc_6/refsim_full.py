"""Drive the verified spec Model (scripts/spec_checks/test_oc_sasc_spec.py, written from spec.md alone)
with the full input sequence of oc_sasc#6 exercise_controller (original stimulus, which no patch changes)
and print what the spec predicts at every directed assertion, plus the sample timing of each serial frame.
Pure Python, no simulator, no model-written code.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/0907_oc_sasc_6/refsim_full.py
"""
import sys
from random import Random

sys.path.insert(0, "scripts/spec_checks")
from test_oc_sasc_spec import Model  # noqa: E402

m = Model()
inp = {"rst": 0, "div0": 3, "div1": 2, "loop": 0, "rxd_i": 1, "cts_i": 1, "din_i": 0, "we_i": 0, "re_i": 0}
KEY = {"rst": "rst", "div0": "div0", "div1": "div1", "loop": "loop", "rxd": "rxd_i", "cts": "cts_i",
       "din": "din_i", "we": "we_i", "re": "re_i"}
cyc = 0
samples = []      # (cycle, rxd_s sampled, rx_bit_cnt)
sio_ce = []


def step(n=1, **ch):
    global cyc
    inp.update({KEY[k]: v for k, v in ch.items()})
    for _ in range(n):
        r = inp["rst"]
        if not r:
            m.areset()
        if m.sio_ce:
            sio_ce.append(cyc)
        if m.rx_sio_ce and m.rx_go:
            samples.append((cyc, m.rxd_s, m.rx_bit_cnt))
        m.edge(r, dict(inp))
        cyc += 1


def out():
    o = m.outputs()
    return {k: (hex(v) if k == "dout_o" and v is not None else v) for k, v in o.items()}


def check(label, name, want):
    got = m.outputs()[name]
    flag = "ok " if got == want else "FAIL"
    g = hex(got) if (name == "dout_o" and got is not None) else got
    w = hex(want) if name == "dout_o" else want
    print(f"{flag} cyc {cyc:6} {label:38} {name} spec={g} test_expects={w}")


def reset():
    step(40, rst=0, div0=3, div1=2, loop=0, rxd=1, cts=1, we=0, re=0)
    step(100, rst=1)


def send_rx(byte, stop=1, show=False):
    t0 = cyc
    n0 = len(samples)
    step(60, rxd=0)
    for b in range(8):
        step(60, rxd=(byte >> b) & 1)
    step(60, rxd=stop)
    step(120, rxd=1)
    if show:
        sent = [0] + [(byte >> k) & 1 for k in range(8)] + [stop]
        print(f"   frame 0x{byte:02x} stop={stop} from cyc {t0}, 60 cycles/bit on rxd_i:")
        for c, v, k in samples[n0:]:
            off = c - 7 - t0
            b = off // 60
            print(f"     sample {k}: cyc {c} rxd_i offset {off} = bit {b} pos {off % 60}/60, "
                  f"sampled {v}, sent {sent[b] if b < 10 else 1}")


def pop_rx(label, expected):
    check(label, "empty_o", 0)
    check(label, "dout_o", expected)
    step(re=1)
    step(re=0)


step(50)
step(100, rst=1)
for byte in [0x11, 0x22, 0x33, 0x44]:
    step(din=byte, we=1)
check("tx fifo after 4 writes", "full_o", 1)
step(din=0x55, we=1)
check("tx fifo after 5th write", "full_o", 0)
step(we=0, n=100)
reset()
received = [0x00, 0xFF, 0x96, 0x35]
for byte in received:
    send_rx(byte)
print(f"   sio_ce spacing with div0=3 div1=2: {sorted(set(b - a for a, b in zip(sio_ce[-20:], sio_ce[-19:])))}")
check("after 4 rx frames", "rts_o", 1)
send_rx(0xA7)
for byte in received:
    pop_rx(f"pop expecting 0x{byte:02x}", byte)
check("after draining", "empty_o", 1)
send_rx(0x69, stop=0, show=True)
pop_rx("pop expecting 0x69 (stop=0 frame)", 0x69)
step(5, re=1)
step(re=0, n=10)
reset()
step(loop=1, cts=1)
for byte in [0x01, 0x80, 0x5A, 0xE3]:
    step(we=1, din=byte)
step(250, we=0)
check("loopback, cts=1 after 250", "full_o", 1)
check("loopback, cts=1 after 250", "txd_o", 1)
step(4500, cts=0)
check("loopback after 4500 cts=0", "rts_o", 1)
for byte in [0x01, 0x80, 0x5A, 0xE3]:
    pop_rx(f"loopback pop expecting 0x{byte:02x}", byte)
check("loopback after draining", "empty_o", 1)
reset()
rng = Random(381927)
for c in range(12000):
    ch = {"we": int(rng.randrange(30) == 0), "re": int(rng.randrange(47) == 0)}
    if ch["we"]:
        ch["din"] = rng.randrange(256)
    if c % 89 == 0:
        ch["cts"] = rng.randrange(2)
    if c % 53 == 0:
        ch["rxd"] = rng.randrange(2)
    if c % 1200 == 0:
        ch["loop"] = rng.randrange(2)
    if c % 1500 == 0:
        choices = [(3, 2), (1, 3), (0, 1), (5, 4), (2, 0), (7, 1), (1, 2), (3, 3)]
        ch["div0"], ch["div1"] = choices[(c // 1500) % len(choices)]
    step(**ch)
step(300, we=0, re=0, cts=1, rxd=1, loop=0)
print("end cycle", cyc)
