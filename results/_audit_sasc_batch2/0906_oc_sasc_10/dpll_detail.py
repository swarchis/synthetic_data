"""For oc_sasc#10 receive_different_baud_and_stop_bits at div0=1 div1=3 with the suite's 36-cycle bits: print the
receiver PLL phase and change flag at every oversampling tick during the 0xAA frame (the one that is lost), on
the VERIFIED cycle model. Reuses rx_trace.Replay (same stimulus). My own code, no model-written code.

    docker run --rm --network none -v "$(pwd)":/work:ro \
        -v "$(pwd)/results/_audit_sasc_batch2/0906_oc_sasc_10/empty_env":/work/.env:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/0906_oc_sasc_10/dpll_detail.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rx_trace import Replay  # noqa: E402


def main():
    r = Replay()
    v = r.v
    period = 36
    r.rst = 0
    v.update(div0=1, div1=3)
    r.step(12)
    r.rst = 1
    r.step(40 + 4 * period)

    def frame(byte, stop, watch):
        t0 = r.cyc
        bits = [0] + [(byte >> i) & 1 for i in range(8)] + [stop]
        seq = [b for b in bits for _ in range(period)] + [1] * (2 * period)
        rows = []
        for b in seq:
            v["rxd_i"] = b
            m = r.m
            if watch and m.x4:
                rows.append(f"+{r.cyc - t0:3d} phase={m.dpll} change={m.change} -> next phase "
                            f"{ {0: (1, 0), 1: (2, 3), 2: (3, 0), 3: (0, 0)}[m.dpll][m.change] }")
            r.step()
        return rows

    frame(0x55, 1, False)
    v["re_i"] = 1; r.step(); v["re_i"] = 0; r.step(3)
    for row in frame(0xAA, 1, True):
        print(row)


if __name__ == "__main__":
    main()
