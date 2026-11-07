"""Replay the exact stimulus of oc_sasc#10 receive_different_baud_and_stop_bits on the VERIFIED cycle model
(scripts/spec_checks/test_oc_sasc_spec.py, class Model; 0 mismatches vs golden over 998,557 values) and show,
for every frame, when the receiver starts, which line values its sample strobes shift in, and what is written
to the receive FIFO. Also prints the spacing of oversampling ticks and bit ticks for each divider setting.
My own code (no model-written code). Bench timing reproduced: inputs change between rising edges; init holds
rst low for 12 edges, then 40 edges; the test then waits 4*period, and each frame is start + 8 data + stop of
`period` cycles, then 2*period idle; pop = check outputs, one cycle of re_i, then 3 cycles.

    docker run --rm --network none -v "$(pwd)":/work:ro \
        -v "$(pwd)/results/_audit_sasc_batch2/0906_oc_sasc_10/empty_env":/work/.env:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/0906_oc_sasc_10/rx_trace.py [period_rule]

period_rule: "model" = the suite's 4*(div0+2)*div1 (default), "spec" = 4*(div0+2)*(div1+(div0==1)).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402


class Replay:
    def __init__(self):
        self.m = Model()
        self.v = dict(div0=0, div1=0, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
        self.cyc = 0
        self.rst = 0
        self.frame_t0 = None
        self.log = []
        self.x4, self.ce = [], []

    def step(self, n=1):
        m = self.m
        for _ in range(n):
            if not self.rst:
                m.areset()
            if self.rst and m.x4:
                self.x4.append(self.cyc)
            if self.rst and m.sio_ce:
                self.ce.append(self.cyc)
            if self.rst and self.frame_t0 is not None:
                off = self.cyc - self.frame_t0
                if not m.rx_go and m.rxd_r == 1 and m.rxd_s == 0:
                    self.log.append(f"start seen at +{off}")
                if m.rx_go and m.rx_sio_ce:
                    self.log.append(f"sample #{m.rx_bit_cnt + 1} at +{off} line={m.rxd_s}")
            _, rx_we = m.edge(self.rst, dict(self.v))
            if rx_we:
                byte = m.R.mem[(m.R.wp - 1) % 4]
                off = self.cyc - self.frame_t0 if self.frame_t0 is not None else None
                self.log.append(f"WRITE {byte:#04x} at +{off}" if byte is not None else f"WRITE <unknown> at +{off}")
            self.cyc += 1


def main(rule):
    r = Replay()
    for div0, div1 in [(1, 3), (7, 5), (3, 4)]:
        v = r.v
        # Bench.init
        r.rst = 0
        v.update(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
        r.step(12)
        r.rst = 1
        r.x4, r.ce = [], []
        r.step(40)
        period = 4 * (div0 + 2) * div1 if rule == "model" else 4 * (div0 + 2) * (div1 + (div0 == 1))
        r.step(4 * period)
        gaps = lambda xs: sorted(set(b - a for a, b in zip(xs[1:], xs[2:])))
        print(f"=== div0={div0} div1={div1}: suite period {period}; oversampling-tick spacing {gaps(r.x4)}, "
              f"bit-tick spacing {gaps(r.ce)} (cycles)")
        for byte, stop in [(0x55, 1), (0xAA, 1), (0x3C, 0), (0x80, 1)]:
            r.log = []
            r.frame_t0 = r.cyc
            bits = [0] + [(byte >> i) & 1 for i in range(8)] + [stop]
            for bit in bits:
                v["rxd_i"] = bit
                r.step(period)
            v["rxd_i"] = 1
            r.step(period * 2)
            out = r.m.outputs()
            print(f"frame {byte:#04x} stop={stop}: sent bits {bits}, each {period} cycles; line is rxd_i delayed 7 cycles")
            for line in r.log:
                print("   ", line)
            dout = out["dout_o"]
            print(f"  at pop: empty_o={out['empty_o']} dout_o={'None' if dout is None else hex(dout)} rts_o={out['rts_o']}"
                  f" -> suite expects empty_o=0, dout_o={byte:#04x}")
            if out["empty_o"]:
                print("  SUITE FAILS HERE (RX FIFO unexpectedly empty)")
                return
            if dout != byte:
                print("  SUITE FAILS HERE (data mismatch)")
                return
            v["re_i"] = 1
            r.step()
            v["re_i"] = 0
            r.step(3)
            out = r.m.outputs()
            if out["empty_o"] != 1 or out["rts_o"] != 0:
                print(f"  SUITE FAILS HERE (after pop empty_o={out['empty_o']} rts_o={out['rts_o']})")
                return
    print("all frames received as the suite expects")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "model")
