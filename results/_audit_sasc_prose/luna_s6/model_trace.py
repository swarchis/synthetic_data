"""Replay the stimulus of oc_sasc#6's two failing tests (up to their first failure) on the
verified cycle model (scripts/spec_checks/test_oc_sasc_spec.py, class Model), for several
div0/div1 settings, and report baud-generator activity and when rts_o first goes high.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/luna_s6/model_trace.py
"""
import sys

sys.path.insert(0, "scripts/spec_checks")
from test_oc_sasc_spec import Model  # noqa: E402


def run(test, div0, div1, reset_edges=8, limit=3000):
    m = Model()
    m.areset()
    i = dict(div0=div0, div1=div1, loop=1, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0)
    st = dict(rises=0, x4=0, sio_ce=0, loads=0, rx_writes=0, edges=0)

    def edge(r=1):
        rise = int(m.br_clr and not m.x4_r)
        load_e, rx_we = m.edge(r, i)
        if r:
            st["rises"] += rise
            st["x4"] += m.x4
            st["sio_ce"] += m.sio_ce
            st["loads"] += int(bool(load_e))
            st["rx_writes"] += int(bool(rx_we))
            st["edges"] += 1

    for _ in range(reset_edges):          # reset held low
        edge(r=0)
    edge()                                # initialize: release at falling edge, then one rising edge
    if test == "transmit_fifo_cts_and_loopback":
        i["cts_i"] = 1
        for v in (0x00, 0xA5, 0x3C, 0xFF):  # enqueue x4: one edge each with we_i=1
            i["din_i"], i["we_i"] = v, 1
            edge()
            i["we_i"] = 0
        assert m.outputs()["full_o"] == 1
        for _ in range(100):                 # ClockCycles(100) with cts_i=1
            edge()
        assert m.outputs()["txd_o"] == 1 and m.outputs()["full_o"] == 1
        i["cts_i"] = 0
    else:
        for v in (0x12, 0x80, 0x5A, 0xE7):
            i["din_i"], i["we_i"] = v, 1
            edge()
            i["we_i"] = 0
    pre = dict(st)
    for n in range(1, limit + 1):            # wait_for_receive_full
        edge()
        if m.outputs()["rts_o"]:
            return f"rts_o high after {n} wait cycles", pre, st
    return f"rts_o NEVER high in {limit} wait cycles", pre, st


for test in ("transmit_fifo_cts_and_loopback", "receive_fifo_full_drops_new_byte"):
    for d0, d1 in ((0, 0), (5, 0), (0, 1), (1, 1)):
        verdict, pre, st = run(test, d0, d1)
        print(f"{test:34} div0={d0} div1={d1}: {verdict}; after reset release: rises={st['rises']} "
              f"oversampling ticks={st['x4']} bit ticks={st['sio_ce']} frame starts={st['loads']} "
              f"rx FIFO writes={st['rx_writes']} (edges={st['edges']})")
