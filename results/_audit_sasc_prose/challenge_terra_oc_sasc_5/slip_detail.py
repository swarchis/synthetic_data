"""Where the receiver samples each external frame of oc_sasc#5 receive_and_loopback when the suite drives
60-cycle bits (div0=3, div1=2), on the VERIFIED cycle model (scripts/spec_checks/test_oc_sasc_spec.py).
For each of the first four frames: the cycle offsets (from the frame's start) of the sample strobes that
shift a bit in, the sampled values, and the byte written. Repo code only (no model-written code).

    python3 results/_audit_sasc_prose/challenge_terra_oc_sasc_5/slip_detail.py [bit_len]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402


def main(bit):
    m = Model()
    v = dict(div0=3, div1=2, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
    cyc = [0]
    frame_start = [None]
    samples = []

    def cycle(rst, n=1):
        for _ in range(n):
            if not rst:
                m.areset()
            shifting = m.rx_go and m.rx_sio_ce
            if shifting and rst:
                samples.append((cyc[0] - frame_start[0], m.rxd_s))
            _, rw = m.edge(rst, dict(v))
            if rw:
                byte = m.R.mem[(m.R.wp - 1) % 4]
                print(f"  byte written {byte:#04x}; samples (offset from frame start, value): {samples}")
                samples.clear()
            cyc[0] += 1

    cycle(0, 49)
    cycle(1, 12)
    for value in [0x00, 0xFF, 0xA5, 0x3C]:
        sent = [0] + [(value >> k) & 1 for k in range(8)] + [1]
        print(f"frame {value:#04x}: sent start+b0..b7+stop = {sent}")
        frame_start[0] = cyc[0]
        v["rxd_i"] = 0; cycle(1, bit)
        for k in range(8):
            v["rxd_i"] = (value >> k) & 1; cycle(1, bit)
        v["rxd_i"] = 1; cycle(1, bit)
        v["rxd_i"] = 1; cycle(1, 90)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 60)
