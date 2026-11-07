"""Bit period for div0 = 3, div1 = 3 (the suite's Bench defaults), three ways:
  (a) a sentence-by-sentence transcription of the prose spec's "Baud generator" section,
  (b) the suite's own TxModel class (extracted from the model's code, run unchanged),
  (c) the suite's send_external constant (period = 80).
Run in the rtl-env container (executes model-written code):
    cd /Users/swarchisk./Downloads/rtl-env && docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/0906_oc_sasc_0/bit_period.py
"""
import ast
from pathlib import Path

HERE = Path(__file__).resolve().parent


def prose_brg(div0, div1, ncyc=3000):
    """Prose spec, "Baud generator", from reset. Returns cycles with an oversampling tick / a bit tick."""
    ps = br = cnt = 0          # "an 8-bit counter, cleared by reset" (both stages); "a 2-bit counter that is cleared by reset"
    f1 = f2 = 0                # done flags: high in cycles that follow a cycle in which the counter equaled div0/div1
    f2_prev = 0
    hist = [0, 0]              # the 2-bit counter one and two cycles earlier
    rises, x4, bit = [], [], []
    for t in range(ncyc):
        rise = f2 and not f2_prev                    # "stage 2 done flag is high but was low in the previous cycle"
        if rise:
            rises.append(t)
        if t - 2 in rises:
            x4.append(t)                             # "a one-cycle pulse two cycles after the rise"
        if hist[0] == 0 and hist[1] != 0:
            bit.append(t)                            # "read 0 in the previous cycle and did not read 0 in the cycle before"
        n_f1 = int(ps == div0)
        n_ps = 0 if f1 else (ps + 1) & 255           # "cleared if the flag is high in that cycle, and otherwise counts up"
        n_f2 = int(br == div1)
        n_br = 0 if f2 else ((br + 1) & 255 if f1 else br)   # "cleared if its own flag is high, and otherwise counts up
                                                             #  by one when the stage 1 done flag is high"
        n_cnt = (cnt + 1) & 3 if rise else cnt       # "steps on the edge that ends each rise"
        hist = [cnt, hist[0]]
        f2_prev = f2
        ps, f1, br, f2, cnt = n_ps, n_f1, n_br, n_f2, n_cnt
    return x4, bit


def suite_txmodel_ticks(div0, div1, ncyc=3000):
    src = (HERE / "suite_original.py").read_text()
    cls = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "TxModel")
    ns = {}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "suite_TxModel", "exec"), ns)
    m = ns["TxModel"]()
    bit = []
    for t in range(ncyc):
        tick, _, _ = m.step(div0, div1, 1, 0, 0)    # cts = 1, no writes: only the baud generator matters
        if tick:
            bit.append(t)
    return bit


def spacing(ts):
    return sorted({b - a for a, b in zip(ts[3:], ts[4:])})


x4, bit = prose_brg(3, 3)
print(f"(a) prose transcription, div0=3 div1=3: oversampling tick spacing {spacing(x4)}, bit tick spacing {spacing(bit)}")
print(f"(b) suite's own TxModel,  div0=3 div1=3: bit tick spacing {spacing(suite_txmodel_ticks(3, 3))}")
print("(c) suite's send_external: period = 80 cycles per bit")
print(f"    4*(div0+2)*div1 = {4 * 5 * 3};  4*(div0+2)*(div1+1) = {4 * 5 * 4}")
