"""Auditor script (not model code) for suite oc_sasc#0 of run testgen_openai-gpt-6-luna_20261107-0815.

1. Bit-tick / oversampling-tick spacing at the suite's div0=2, div1=1, computed two ways:
   (a) a line-by-line transcription of the prose spec's "Baud generator" section,
   (b) the verified cycle model (scripts/spec_checks/test_oc_sasc_spec.py, class Model).
2. Replay of the stimulus of the two failing tests (up to their first failing assertion) on the
   verified model, with the suite's BIT_CYCLES = 24 and with 16, to show what the prose predicts.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/luna0815_oc_sasc_0/model_replay.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402

DIV0, DIV1 = 2, 1


def prose_brg(div0, div1, ncyc=2000):
    """Prose 'Baud generator' section, sentence by sentence; returns cycles with a bit tick / x4 tick."""
    ps = br = cnt = 0          # stage counters and the 2-bit rise counter, cleared by reset
    f1 = f2 = 0                # stage 1 / stage 2 done flags: high in cycles AFTER counter == div
    f2_prev = 0
    cnt_hist = [0, 0]          # 2-bit counter one and two cycles earlier
    rises, x4, bit = [], [], []
    for t in range(ncyc):
        rise = f2 and not f2_prev                      # "high but was low in the previous cycle"
        if rise:
            rises.append(t)
        if t - 2 in rises:
            x4.append(t)                               # "a one-cycle pulse two cycles after the rise"
        if cnt_hist[0] == 0 and cnt_hist[1] != 0:
            bit.append(t)                              # "read 0 in the previous cycle and did not read 0 before"
        n_f1 = int(ps == div0)
        n_ps = 0 if f1 else (ps + 1) & 255             # "cleared if the flag is high in that cycle, otherwise +1"
        n_f2 = int(br == div1)
        n_br = 0 if f2 else ((br + 1) & 255 if f1 else br)
        n_cnt = (cnt + 1) & 3 if rise else cnt         # "steps on the edge that ends each rise"
        cnt_hist = [cnt, cnt_hist[0]]
        f2_prev = f2
        ps, f1, br, f2, cnt = n_ps, n_f1, n_br, n_f2, n_cnt
    return x4, bit


def model_brg(div0, div1, ncyc=2000):
    m = Model()
    i = dict(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
    x4, bit = [], []
    for t in range(ncyc):
        if m.x4:
            x4.append(t)
        if m.sio_ce:
            bit.append(t)
        m.edge(1, i)
    return x4, bit


def gaps(ts):
    return sorted({b - a for a, b in zip(ts[10:], ts[11:])})


def fresh():
    m = Model()
    m.areset()
    i = dict(div0=DIV0, div1=DIV1, loop=0, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0)
    for _ in range(8):          # start(): rst low for 8 rising edges
        m.edge(0, i)
    m.edge(1, i)                # rst released at a falling edge, then one rising edge
    return m, i


def replay_transmit(bit_cycles):
    m, i = fresh()
    i["cts_i"] = 1
    expected = [0x35, 0xA6, 0x00, 0xF1]
    for v in expected:          # write_tx_byte: one edge with we_i=1
        i["din_i"], i["we_i"] = v, 1
        m.edge(1, i)
        i["we_i"] = 0
    for _ in range(3 + 120):    # cycles(3), cycles(120), cts_i still 1
        m.edge(1, i)
    assert m.outputs()["full_o"] == 1 and m.outputs()["txd_o"] == 1
    i["cts_i"] = 0
    samples, starts, n = [], [], 0
    for _ in range(1400):
        le, _ = m.edge(1, i)
        if le:
            starts.append(n)
        samples.append(m.outputs()["txd_o"])
        n += 1
    first_fall = next(k for k, v in enumerate(samples) if v == 0 and (k == 0 or samples[k - 1] == 1))
    falls = [k for k in range(1, len(samples)) if samples[k - 1] == 1 and samples[k] == 0]
    # txd_o as a run-length list for frame 0 (value, cycles)
    runs, cur, length = [], samples[first_fall], 0
    for v in samples[first_fall:first_fall + 170]:
        if v == cur:
            length += 1
        else:
            runs.append((cur, length)); cur, length = v, 1
    runs.append((cur, length))
    print(f"\n[transmit_fifo_and_cts, BIT_CYCLES={bit_cycles}] first_fall index={first_fall}; "
          f"frame-start edges at sample indices {starts}; spacing {[b - a for a, b in zip(starts, starts[1:])]}")
    print(f"   txd_o runs from first_fall (value, cycles): {runs}")
    start_index = first_fall
    byte = expected[0]
    got = samples[start_index + bit_cycles // 2]
    print(f"   start bit sample @+{bit_cycles // 2}: {got} (suite expects 0)")
    for b in range(8):
        k = start_index + (b + 1) * bit_cycles + bit_cycles // 2
        frame_bit = (k - start_index) // 16          # true 16-cycle bit slot of that sample
        want = (byte >> b) & 1
        print(f"   data bit {b}: sample @+{k - start_index} -> {samples[k]} (suite expects {want}); "
              f"that sample lies in true bit slot {frame_bit} "
              f"({'start' if frame_bit == 0 else 'stop' if frame_bit == 9 else f'data bit {frame_bit - 1}'})")
        if samples[k] != want:
            print("   -> first mismatch here (the suite's first failure)")
            break


def replay_receive(bit_cycles):
    m, i = fresh()
    for _ in range(100):
        m.edge(1, i)
    assert m.outputs()["empty_o"] == 1
    byte = 0xA5
    strobes = []
    n = 0

    def drive(v, d):
        nonlocal n
        i["rxd_i"] = v
        for _ in range(d):
            if m.rx_sio_ce and m.rx_go:
                strobes.append(n)
            m.edge(1, i)
            n += 1

    drive(0, bit_cycles)
    for b in range(8):
        drive((byte >> b) & 1, bit_cycles)
    drive(1, bit_cycles)
    drive(1, 100)
    o = m.outputs()
    print(f"\n[receive_uart_bytes, BIT_CYCLES={bit_cycles}] empty_o={o['empty_o']} "
          f"dout_o={o['dout_o']} (0x{o['dout_o']:02X}); suite expects 165 (0xA5)")
    print(f"   receiver sample-strobe cycles (relative to start of start bit on rxd_i): {strobes[:10]}")


if __name__ == "__main__":
    px, pb = prose_brg(DIV0, DIV1)
    mx, mb = model_brg(DIV0, DIV1)
    print(f"div0={DIV0} div1={DIV1}: prose transcription: oversampling-tick spacing {gaps(px)}, "
          f"bit-tick spacing {gaps(pb)} | verified model: {gaps(mx)}, {gaps(mb)} | "
          f"suite assumed BIT_CYCLES=24 = 4*(div0+1)*(div1+1)")
    for bc in (24, 16):
        replay_transmit(bc)
    for bc in (24, 16):
        replay_receive(bc)
