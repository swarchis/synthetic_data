"""Challenger script (not model code): start-bit spacing of back-to-back frames under the prose
"Transmitter" rules and some misreadings. Bit tick fixed every BT cycles (16 at div0=2, div1=1).
The suite assumed 11 bit times between start bits. Literal transcription is checked against the
verified Model (frame-start spacing) with the suite's own stimulus.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/challenge_luna_oc_sasc_0/tx_spacing_readings.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402

BT = 16


def tx(busy_same=False, req_same=False, txd_new=False, busy_incl_stop=False, nframes=4, ncyc=1200):
    fifo = list(range(nframes))            # frame ids queued, cts_i = 0 throughout
    snap = 1                               # reset: "empty"
    bitcnt, frame, txd, wasbusy = 9, [None] * 10, 1, 0
    prev = dict(snap=1, busy=0, bitcnt=9)
    start_bit_times = []
    for c in range(ncyc):
        bt = (c % BT == BT - 1)
        busy = int(bitcnt != 9) if busy_same else int(prev["bitcnt"] != 9)
        busy_r = int(busy or wasbusy) if busy_incl_stop else busy
        if req_same:
            req = (not snap) and not busy_r
        else:
            req = (not prev["snap"]) and not prev["busy"]
        start = req and bt and fifo
        # next state from this cycle's values
        n_snap = int(not fifo) if bt else snap
        n_frame, n_bitcnt = frame, bitcnt
        if start:
            k = fifo.pop(0)
            n_frame = [("S", k)] + [(f"D{j}", k) for j in range(8)] + [("P", k)]
            n_bitcnt = 0
        elif bt and busy:
            n_frame = frame[1:] + [1]
            n_bitcnt = (bitcnt + 1) & 15
        if bt:
            src = n_frame if (txd_new and start) else frame
            n_txd = src[0] if (busy or wasbusy) else 1
            if isinstance(n_txd, tuple) and n_txd[0] == "S":
                start_bit_times.append(c)
        else:
            n_txd = txd
        n_wasbusy = busy if bt else wasbusy
        prev = dict(snap=snap, busy=busy_r, bitcnt=bitcnt)
        snap, frame, bitcnt, txd, wasbusy = n_snap, n_frame, n_bitcnt, n_txd, n_wasbusy
    return [(b - a) / BT for a, b in zip(start_bit_times, start_bit_times[1:])]


def model_frame_starts():
    m = Model(); m.areset()
    i = dict(div0=2, div1=1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
    for _ in range(8):
        m.edge(0, i)
    m.edge(1, i)
    for v in [0x35, 0xA6, 0x00, 0xF1]:
        i["din_i"], i["we_i"] = v, 1
        m.edge(1, i)
        i["we_i"] = 0
    for _ in range(123):
        m.edge(1, i)
    i["cts_i"] = 0
    starts = []
    for n in range(1400):
        le, _ = m.edge(1, i)
        if le:
            starts.append(n)
    return [(b - a) / BT for a, b in zip(starts, starts[1:])]


if __name__ == "__main__":
    print(f"verified Model, suite stimulus: frame-start spacing in bit times {model_frame_starts()}")
    print("start-bit spacing on txd_o (bit times); suite assumed 11")
    for name, kw in [("LITERAL PROSE", {}),
                     ("busy from this cycle's counter", dict(busy_same=True)),
                     ("request from this cycle's values", dict(req_same=True)),
                     ("both of the above", dict(busy_same=True, req_same=True)),
                     ("txd_o takes new frame's low bit on a start edge", dict(txd_new=True)),
                     ("'busy' also covers the stop bit (contradicts the busy definition)",
                      dict(busy_incl_stop=True))]:
        print(f"   {name:66s} {tx(**kw)}")
