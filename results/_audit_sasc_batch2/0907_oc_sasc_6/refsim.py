"""Drive the verified spec Model (scripts/spec_checks/test_oc_sasc_spec.py, written from spec.md alone)
with the exact input sequence of oc_sasc#6 exercise_controller up to its first failure, and report what
the spec predicts. Pure Python, no simulator.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/0907_oc_sasc_6/refsim.py
"""
import sys
sys.path.insert(0, "scripts/spec_checks")
from test_oc_sasc_spec import Model  # noqa: E402

m = Model()
inp = {"rst": 0, "div0": 3, "div1": 2, "loop": 0, "rxd_i": 1, "cts_i": 1, "din_i": 0, "we_i": 0, "re_i": 0}
cyc = 0
log = []          # (cycle, event, data)
sio_ce_cycles = []
x4_cycles = []


def step(n=1, **ch):
    global cyc
    inp.update(ch)
    for _ in range(n):
        r = inp["rst"]
        if not r:
            m.areset()
        # events visible in the cycle before this edge
        if m.sio_ce:
            sio_ce_cycles.append(cyc)
        if m.x4:
            x4_cycles.append(cyc)
        if m.rx_sio_ce and m.rx_go:
            log.append((cyc, "sample", m.rxd_s, m.rx_bit_cnt, m.dpll))
        le, rw = m.edge(r, dict(inp))
        if rw:
            bits = m.R.mem[(m.R.wp - 1) % 4]
            log.append((cyc, "rx_we", bits))
        cyc += 1


def reset():
    step(40, rst=0, div0=3, div1=2, loop=0, rxd_i=1, cts_i=1, we_i=0, re_i=0)
    step(100, rst=1)


frame_bits = {}


def send_rx(byte, stop=1):
    t0 = cyc
    frame_bits[t0] = byte
    step(60, rxd_i=0)
    for b in range(8):
        step(60, rxd_i=(byte >> b) & 1)
    step(60, rxd_i=stop)
    step(120, rxd_i=1)
    return t0


step(50)                       # initial reset, check=False in the suite
step(100, rst=1)
for b in [0x11, 0x22, 0x33, 0x44]:
    step(din_i=b, we_i=1)
step(din_i=0x55, we_i=1)
step(100, we_i=0)
reset()

starts = []
for b in [0x00, 0xFF, 0x96, 0x35]:
    starts.append(send_rx(b))
print("rts_o after 4 frames:", m.rts)
starts.append(send_rx(0xA7))
print("RX FIFO mem:", [None if v is None else hex(v) for v in m.R.mem], "rp", m.R.rp, "wp", m.R.wp, "full", m.R.full)
print("dout_o (head):", hex(m.R.head))

d = [b - a for a, b in zip(sio_ce_cycles, sio_ce_cycles[1:])]
print("sio_ce spacing (last 10):", d[-10:])
dx = [b - a for a, b in zip(x4_cycles, x4_cycles[1:])]
print("sio_ce_x4 spacing (last 12):", dx[-12:])

# For each frame, show every sample: cycle, offset into frame (rxd_i timeline), which bit that offset is in,
# and the sampled value (rxd_s = rxd_i delayed 7 cycles).
for t0, byte in zip(starts, [0x00, 0xFF, 0x96, 0x35, 0xA7]):
    print(f"\nframe 0x{byte:02x} sent from cycle {t0} (bit k on rxd_i during cycles t0+60k .. t0+60k+59)")
    sent = [0] + [(byte >> k) & 1 for k in range(8)] + [1]
    for e in log:
        if e[1] == "sample" and t0 <= e[0] < t0 + 60 * 10 + 120:
            off = e[0] - 7 - t0          # rxd_s at cycle c is rxd_i of cycle c-7
            k = off // 60
            print(f"  cyc {e[0]:5}  rx_bit_cnt {e[3]:2}  rxd_i offset {off:4} -> bit {k} (pos {off % 60:2}/60)"
                  f"  sampled {e[2]}  sent {sent[k] if 0 <= k < 10 else 1}")
        if e[1] == "rx_we" and t0 <= e[0] < t0 + 720:
            print(f"  cyc {e[0]:5}  rx_we data 0x{e[2]:02x}")
