"""Which readings of the prose's baud-generator sentences would let oc_sasc#10 pass as written (div0 = div1 = 0
from power-up)? Each reading replaces only the baud generator of the verified reference model
(scripts/spec_checks/test_oc_sasc_spec.py Model); transmitter, receiver and FIFOs are unchanged. The suite's
two tests are replayed with the exact input sequence (replay_reader_models.py).

R0 literal: counters cleared by reset; done flags = (counter == div) one cycle late, not reset (Reset section:
   "Anything not described as reset keeps working normally during reset"); rise = flag high and low before.
R1 "cleared by reset" read as covering each whole stage: both done flags also cleared by reset.
R2 only the stage-2 done flag cleared by reset (stage 1 as written).
R3 rise read as "stage 2 done flag high" (ignoring "but was low in the previous cycle").
R4 div1 = 0 read as the largest setting (a common hardware convention: compare with 255 instead of 0).
R5 done flags read as same-cycle (combinational) compares instead of "cycles that follow".
R6 "equaled" read as an event: flag high in cycles that follow a cycle in which the counter became equal.

Run in the container:
  docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
      python3 results/_audit_sasc_prose/challenge_luna_oc_sasc_10/alt_readings.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import replay_reader_models as rp          # noqa: E402
import test_oc_sasc_spec as ref            # noqa: E402  (path set up by replay_reader_models)


def make(reading):
    class Alt(ref.Model):
        def __init__(s):
            super().__init__()
            s.eq_prev = 0
            s.rises = s.x4_ticks = s.bit_ticks = 0

        def edge(s, r, i):
            p = dict(ps=s.ps, ps_clr=s.ps_clr, br_cnt=s.br_cnt, br_clr=s.br_clr, x4_r=s.x4_r, x4_t=s.x4_t,
                     cnt=s.cnt, sio_ce_r=s.sio_ce_r, eq_prev=s.eq_prev)
            res = super().edge(r, i)            # literal everything; the brg part is overwritten below
            d0, d1 = i["div0"], i["div1"]
            if reading == "R4" and d1 == 0:
                d1 = 255
            if reading == "R5":                 # same-cycle compares drive the clears
                f1 = int(p["ps"] == d0); f2 = int(p["br_cnt"] == d1)
                ps = 0 if not r else 0 if f1 else (p["ps"] + 1) & 255
                br = 0 if not r else 0 if f2 else (p["br_cnt"] + 1) & 255 if f1 else p["br_cnt"]
                rise = int(f2 and not p["x4_r"])
                s.ps, s.br_cnt, s.ps_clr, s.br_clr, s.x4_r = ps, br, f1, f2, f2
            else:
                s.ps = 0 if not r else 0 if p["ps_clr"] else (p["ps"] + 1) & 255
                s.br_cnt = 0 if not r else 0 if p["br_clr"] else (p["br_cnt"] + 1) & 255 if p["ps_clr"] else p["br_cnt"]
                s.ps_clr = int(p["ps"] == d0)
                eq = int(p["br_cnt"] == d1)
                s.br_clr = int(eq and not p["eq_prev"]) if reading == "R6" else eq
                s.eq_prev = eq
                if reading == "R1" and not r:
                    s.ps_clr = 0; s.br_clr = 0
                if reading == "R2" and not r:
                    s.br_clr = 0
                rise = int(p["br_clr"]) if reading == "R3" else int(p["br_clr"] and not p["x4_r"])
                s.x4_r = p["br_clr"]
            s.x4_t = rise
            s.x4 = p["x4_t"]
            s.cnt = 0 if not r else (p["cnt"] + 1) & 3 if rise else p["cnt"]
            s.sio_ce_r = int(p["cnt"] == 0)
            s.sio_ce = int(p["cnt"] == 0 and not p["sio_ce_r"])
            if r:
                s.rises += rise; s.x4_ticks += s.x4; s.bit_ticks += s.sio_ce
            return res
    return Alt


def ticks(M, n=3000):
    s = rp.start(M, 0, 0, 1)
    s.m.rises = s.m.x4_ticks = s.m.bit_ticks = 0
    for _ in range(n):
        s.fall()
    return f"rises={s.m.rises} x4={s.m.x4_ticks} bit_ticks={s.m.bit_ticks} in {n} cycles after release"


if __name__ == "__main__":
    for reading in ("R0", "R1", "R2", "R3", "R4", "R5", "R6"):
        M = make(reading)
        print(f"{reading}: div0=0 div1=0 from power-up: {ticks(M)}")
        print(f"    transmit_fifo_cts_and_loopback: {rp.run(M, rp.test1, 0, 0)}")
        print(f"    receive_fifo_full_drop_and_external_input: {rp.run(M, rp.test2, 0, 0)}")
    M = make("R0")
    print(f"R0 sanity, div1=1: transmit {rp.run(M, rp.test1, 0, 1)}; receive {rp.run(M, rp.test2, 0, 1)}")
