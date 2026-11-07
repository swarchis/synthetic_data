"""Challenge of the 0906 oc_sasc#0 audit, receiver side: with golden's baud rate unchanged, does ANY alternative
reading that the independent prose readers flagged (experiments/spec_style/models/_prose1_alt_readings.py PROBE=...,
_prose2_alt_readings.py PROSE2_ALT=...) make the suite's 80-cycle external frames come out as the suite expects?

My own replay of the suite's exact stimulus for external_receive_fifo_and_framing (same Bench.tick order: inputs,
async reset if rst low, edge; outputs read after the edge), from power-up. No model-written code is executed.
For each reading it reports how many of the suite's checks hold and the bytes popped at lines 239/250/257.

    cd /Users/swarchisk./Downloads/rtl-env && docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 -B results/_audit_sasc_batch2/challenge_0906_oc_sasc_0/alt_receiver_readings.py [period]
"""
import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MD = ROOT / "experiments" / "spec_style" / "models"
sys.path.insert(0, str(MD))
PERIOD = int(sys.argv[1]) if len(sys.argv) > 1 else 80
_n = [0]


def load(path, env):
    """Fresh module per reading (the alt files read their switches from the environment at import)."""
    saved = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        _n[0] += 1
        spec = importlib.util.spec_from_file_location(f"alt_{_n[0]}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.Model()
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def replay(m, period):
    v = {"div0": 3, "div1": 3, "loop": 0, "rxd_i": 1, "cts_i": 1, "din_i": 0, "we_i": 0, "re_i": 0}
    st = {"rst": 0}
    checks = []

    def tick():
        if not st["rst"]:
            m.areset()
        m.edge(st["rst"], dict(v))

    def ticks(k):
        for _ in range(k):
            tick()

    def chk(line, sig, want):
        checks.append((line, sig, m.outputs()[sig], want))

    def send(value, stop=1):
        v["rxd_i"] = 0
        ticks(period)
        for bit in range(8):
            v["rxd_i"] = (value >> bit) & 1
            ticks(period)
        v["rxd_i"] = stop
        ticks(period)
        v["rxd_i"] = 1
        ticks(240)

    def pop(line, value):
        chk(line, "empty_o", 0)
        chk(line, "dout_o", value)
        v["re_i"] = 1
        tick()
        v["re_i"] = 0

    ticks(12)                 # Bench.reset(): 12 cycles with rst = 0, rxd = 1
    st["rst"] = 1
    ticks(400)
    chk(225, "empty_o", 1)
    chk(226, "rts_o", 0)
    values = (0x00, 0xA5, 0x81, 0x7E)
    for value in values:
        send(value)
        chk(231, "empty_o", 0)
    ticks(4)
    chk(233, "rts_o", 1)
    send(0x53)
    chk(237, "rts_o", 1)
    pop(239, values[0])
    chk(241, "rts_o", 1)
    tick()
    chk(243, "rts_o", 0)
    send(0xC3)
    ticks(4)
    chk(248, "rts_o", 1)
    for value in (values[1], values[2], values[3], 0xC3):
        pop(250, value)
    tick()
    chk(252, "empty_o", 1)
    chk(253, "rts_o", 0)
    send(0xD2, stop=0)
    pop(257, 0xD2)
    tick()
    chk(259, "empty_o", 1)
    return checks


P1 = ["width5", "txw5", "rxw5", "resetvals", "rv_c1", "rv_c2", "rv_rc", "rv_snap", "rv_tx_bc", "rv_txd", "rv_wasbusy",
      "rv_chg", "rv_rx_bc", "rv_tx_wf", "rv_rx_wf", "resetvals_out", "txd_async", "wf_async", "wf_postread", "rem_new",
      "chg_new", "rem_new,chg_new", "mux_after", "func_wins", "wasbusy_tick", "rx_full_re", "no_mem_write_in_reset"]
P2 = ["wrap_async", "txd_async", "txd_noreset", "wbp_noreset", "chg_line_rem", "phase_new_chg", "cnt_unbounded",
      "flags_reset", "pop_makes_room", "rem_new", "txd_new_frame", "chg_line_rem,phase_new_chg", "rem_new,phase_new_chg"]
readings = [("verified", ROOT / "scripts/spec_checks/test_oc_sasc_spec.py", {})]
readings += [(f"prose{k}", MD / f"prose{k}.py", {}) for k in (1, 2, 3)]
readings += [(f"prose1+{p}", MD / "_prose1_alt_readings.py", {"PROBE": p}) for p in P1]
readings += [(f"prose2+{p}", MD / "_prose2_alt_readings.py", {"PROSE2_ALT": p}) for p in P2]

print(f"external bit = {PERIOD} cycles; golden baud unchanged (div0 = div1 = 3)")
print(f"{'reading':34} checks_ok  popped bytes (line 239, 250 x4, 257)   suite expects 00 a5 81 7e c3 d2")
any_all = []
for name, path, env in readings:
    try:
        ch = replay(load(path, env), PERIOD)
    except Exception as e:  # noqa: BLE001
        print(f"{name:34} error: {type(e).__name__}: {e}")
        continue
    ok = sum(got == want for _, _, got, want in ch)
    pops = " ".join("--" if got is None else f"{got:02x}" for line, sig, got, _ in ch if sig == "dout_o")
    flag = "   <- every check holds" if ok == len(ch) else ""
    if ok == len(ch):
        any_all.append(name)
    print(f"{name:34} {ok:3}/{len(ch):<3}    {pops}{flag}")
print(f"\nreadings under which every check of the test holds at {PERIOD}: {any_all or 'none'}")
