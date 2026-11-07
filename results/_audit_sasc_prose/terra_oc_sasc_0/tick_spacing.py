"""Bit-tick and oversampling-tick spacing for the (div0, div1) settings used by suite oc_sasc#0,
computed two ways: (a) a direct transcription of the prose spec's "Baud generator" section, and
(b) the verified cycle model (scripts/spec_checks/test_oc_sasc_spec.py, class Model).
Run in the rtl-env container (the verified model imports cocotb):
    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/terra_oc_sasc_0/tick_spacing.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402


def prose_brg(div0, div1, ncyc=4000):
    """Prose spec, sentence by sentence. Returns cycles (index) with an x4 tick and with a bit tick."""
    ps = br = cnt = 0          # counters, cleared by reset (we start right after reset)
    f1 = f2 = 0                # stage 1 / stage 2 done flags (registered compares)
    f2_prev = 0                # stage 2 flag in the previous cycle (for "rise")
    cnt_hist = [0, 0]          # value of the 2-bit counter one and two cycles earlier
    rises = []
    x4, bit = [], []
    for t in range(ncyc):
        # values in cycle t
        rise = f2 and not f2_prev
        if rise:
            rises.append(t)
        if t - 2 in rises:
            x4.append(t)                       # "a one-cycle pulse two cycles after the rise"
        if cnt_hist[0] == 0 and cnt_hist[1] != 0:
            bit.append(t)                      # counter read 0 in previous cycle, not 0 the cycle before
        # edge at end of cycle t
        n_f1 = int(ps == div0)
        n_ps = 0 if f1 else (ps + 1) & 255
        n_f2 = int(br == div1)
        n_br = 0 if f2 else ((br + 1) & 255 if f1 else br)
        n_cnt = (cnt + 1) & 3 if rise else cnt
        cnt_hist = [cnt, cnt_hist[0]]
        f2_prev = f2
        ps, f1, br, f2, cnt = n_ps, n_f1, n_br, n_f2, n_cnt
    return x4, bit


def model_brg(div0, div1, ncyc=4000):
    m = Model()
    i = {"div0": div0, "div1": div1, "loop": 0, "rxd_i": 1, "cts_i": 1, "din_i": 0, "we_i": 0, "re_i": 0}
    x4, bit = [], []
    for t in range(ncyc):
        if m.x4:
            x4.append(t)
        if m.sio_ce:
            bit.append(t)
        m.edge(1, i)
    return x4, bit


def spacing(ts):
    d = sorted({b - a for a, b in zip(ts[20:], ts[21:])})
    return d


for div0, div1 in [(3, 4), (1, 3), (5, 3)]:
    px, pb = prose_brg(div0, div1)
    mx, mb = model_brg(div0, div1)
    print(f"div0={div0} div1={div1}: prose x4 spacing {spacing(px)} bit spacing {spacing(pb)} | "
          f"verified model x4 {spacing(mx)} bit {spacing(mb)} | suite's formula 4*(div0+2)*div1 = {4 * (div0 + 2) * div1}"
          f" | patched formula 4*(div0+2)*(div1+(div0<2)) = {4 * (div0 + 2) * (div1 + (div0 < 2))}")
