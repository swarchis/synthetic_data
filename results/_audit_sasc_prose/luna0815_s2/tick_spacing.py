"""Bit-tick spacing for div0=2, div1=2 (the suite's settings), three ways:
  prose_A : the prose rules for the baud generator, read literally (stage-2 clear NOT gated by stage-1 flag)
  prose_B : the misreading where the stage-1 done flag also gates the stage-2 clear
  rtl_model: scripts/spec_checks/test_oc_sasc_spec.py Model (0 mismatches vs golden RTL), sio_ce spacing
Run in the rtl-env container (the Model module imports cocotb):
  docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
      python3 results/_audit_sasc_prose/luna0815_s2/tick_spacing.py
"""
import sys

sys.path.insert(0, "scripts/spec_checks")


def prose(div0, div1, n, gate_clear_with_s1):
    c1 = f1 = c2 = f2 = f2_prev = cnt = 0
    cnt_hist = [0, 0]  # counter reading in previous cycle, and the one before
    bit_ticks, os_ticks, pending = [], [], []
    for t in range(n):
        # values in cycle t (before the edge that ends it)
        rise = f2 and not f2_prev
        if rise:
            pending.append(t + 2)
        if t in pending:
            os_ticks.append(t)
        bit = cnt_hist[0] == 0 and cnt_hist[1] != 0
        if bit:
            bit_ticks.append(t)
        # edge ending cycle t
        n_f1 = int(c1 == div0)
        n_c1 = 0 if f1 else (c1 + 1) & 255
        n_f2 = int(c2 == div1)
        if gate_clear_with_s1:
            n_c2 = (0 if f2 else (c2 + 1) & 255) if f1 else c2
        else:
            n_c2 = 0 if f2 else ((c2 + 1) & 255 if f1 else c2)
        n_cnt = (cnt + 1) & 3 if rise else cnt
        cnt_hist = [cnt, cnt_hist[0]]  # in cycle t+1: previous cycle read cnt (cycle t), before that cycle t-1
        f2_prev = f2
        c1, f1, c2, f2, cnt = n_c1, n_f1, n_c2, n_f2, n_cnt
    return bit_ticks, os_ticks


def rtl_model(div0, div1, n):
    from test_oc_sasc_spec import Model
    m = Model()
    i = {"div0": div0, "div1": div1, "loop": 0, "rxd_i": 1, "cts_i": 0, "din_i": 0, "we_i": 0, "re_i": 0}
    ticks, x4 = [], []
    for t in range(n):
        if m.sio_ce:
            ticks.append(t)
        if m.x4:
            x4.append(t)
        m.edge(1, i)
    return ticks, x4


def gaps(xs):
    return sorted(set(b - a for a, b in zip(xs[5:], xs[6:])))


for name, (bt, ot) in {
    "prose_A (literal)": prose(2, 2, 2000, False),
    "prose_B (s1 gates clear)": prose(2, 2, 2000, True),
    "rtl_model": rtl_model(2, 2, 2000),
}.items():
    print(f"{name:26} bit-tick spacing {gaps(bt)}  oversampling-tick spacing {gaps(ot)}")
