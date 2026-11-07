"""Count baud ticks and transmitter loads in the verified cycle model (scripts/spec_checks/test_oc_sasc_spec.py,
class Model) after an 8-cycle reset, for the suite's divider setting (div0=div1=0) and controls.
One byte is pushed into the transmit FIFO right after reset, cts_i=0, loop=0."""
import sys

sys.path.insert(0, "/work/scripts/spec_checks")
import test_oc_sasc_spec as t  # noqa: E402


def run(div0, div1, n=5000):
    m = t.Model()
    i = dict(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0)
    m.areset()
    for _ in range(8):
        m.edge(0, i)
    x4 = ce = loads = txd_low = 0
    first_load = None
    for c in range(n):
        i["we_i"], i["din_i"] = (1, 0xA6) if c == 0 else (0, 0)
        x4 += m.x4
        ce += m.sio_ce
        txd_low += m.txd == 0
        le, _ = m.edge(1, i)
        if le and first_load is None:
            first_load = c
        loads += bool(le)
    print(f"model div0={div0} div1={div1} cycles={n}: oversampling ticks={x4} bit ticks={ce} "
          f"frame starts={loads} (first at cycle {first_load}) txd_o-low cycles={txd_low} "
          f"br_clr={m.br_clr} br_cnt={m.br_cnt} ps_clr={m.ps_clr} ps={m.ps}")


for d0, d1 in [(0, 0), (5, 0), (0, 2), (0, 1)]:
    run(d0, d1)
