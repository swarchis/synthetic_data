"""Exhaustive 4-state (0/1/X) reachability of ac97_wb_if's handshake flops, golden vs mutant S4.

State: re1, re2, we1, we2, ack, rf_we (everything else in ac97_wb_if is a function of these plus
inputs, and does not feed back). Both copies start all-X (power-up), share inputs, and step with
every combination of CYC, STB, WE, selected, word<8 (2-valued; the first step may also be X/Z
inputs, as at time 0 before the harness drives anything). Verilog 1-bit semantics: 0&x=0, 1&x=x,
!x=x, 1|x=1, 0|x=x. Reports any reachable (state, input) where the two copies' outputs or next
states differ.
"""
from itertools import product

X = "X"


def AND(*a):
    if any(v == 0 for v in a):
        return 0
    return 1 if all(v == 1 for v in a) else X


def OR(*a):
    if any(v == 1 for v in a):
        return 1
    return 0 if all(v == 0 for v in a) else X


def NOT(v):
    return {0: 1, 1: 0}.get(v, X)


def step(s, i, mutant):
    re1, re2, we1, we2, ack, rf_we = s
    cyc, stb, wei, sel, lt8 = i
    re = AND(re1, NOT(re2), cyc, stb, NOT(wei))
    we = AND(we1, NOT(we2), cyc, stb, wei)
    outs = (re, we, ack, rf_we, AND(re, lt8))          # comb./reg outputs seen this cycle
    n_re1 = AND(NOT(re2), cyc, stb, NOT(wei), sel)
    n_re2 = AND(re, cyc, stb, NOT(rf_we)) if mutant else AND(re, cyc, stb, NOT(wei))
    n_we1 = AND(NOT(we), cyc, stb, wei, sel)
    n_we2 = AND(we1, cyc, stb, wei)
    n_ack = AND(OR(re, we), cyc, stb, NOT(ack))
    n_rf_we = AND(we, lt8)
    return outs, (n_re1, n_re2, n_we1, n_we2, n_ack, n_rf_we)


def explore(first_inputs_x):
    init = ((X,) * 6, (X,) * 6)
    seen, frontier, diffs, depth = {init}, [init], [], 0
    while frontier:
        nxt = []
        vals = (0, 1, X) if (depth == 0 and first_inputs_x) else (0, 1)
        for g, m in frontier:
            for i in product(vals, repeat=5):
                go, gn = step(g, i, False)
                mo, mn = step(m, i, True)
                if go != mo or gn != mn:
                    diffs.append((depth, g, m, i, go, mo, gn, mn))
                p = (gn, mn)
                if p not in seen:
                    seen.add(p)
                    nxt.append(p)
        frontier, depth = nxt, depth + 1
    return seen, diffs, depth


if __name__ == "__main__":
    for fx in (False, True):
        seen, diffs, depth = explore(fx)
        xs = sum(1 for g, m in seen if X in g)
        print(f"X inputs allowed at step 0: {fx}: reachable product states {len(seen)} "
              f"(with X: {xs}), fixpoint after {depth} steps, differing (state,input) pairs: {len(diffs)}")
        for d in diffs[:5]:
            print("  DIFF", d)
    # sanity: the same search with a deliberately broken mutant (re2 <= 0) must find differences
    def step_bad(s, i, mutant, _orig=step):
        outs, n = _orig(s, i, False)
        return outs, (n[0], 0) + n[2:] if mutant else n
    import types
    step_orig = step
    globals()["step"] = lambda s, i, mutant: step_bad(s, i, mutant, step_orig)
    seen, diffs, depth = explore(False)
    print(f"control (re2 <= 0): differing (state,input) pairs: {len(diffs)}")
