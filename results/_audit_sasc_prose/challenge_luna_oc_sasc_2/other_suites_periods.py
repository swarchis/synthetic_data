"""Context only: bit periods that other suites of the same runs assumed (taken from their code/comments),
against the literal prose reading (= RTL) and the gated-clear reading. Reuses brg() from readings.py.
    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/challenge_luna_oc_sasc_2/other_suites_periods.py
"""
import contextlib, io, runpy
with contextlib.redirect_stdout(io.StringIO()):
    brg = runpy.run_path("results/_audit_sasc_prose/challenge_luna_oc_sasc_2/readings.py")["brg"]
cases = [  # (suite, div0, div1, bit period the suite assumed)
    ("luna  prose #2 (this suite)", 2, 2, 48), ("luna  prose #4", 2, 2, 48), ("luna  prose #0", 2, 1, 24),
    ("luna  prose #12", 1, 1, 16), ("terra prose #9", 2, 2, 32), ("terra prose #11", 4, 3, 72),
]
for name, d0, d1, assumed in cases:
    lit = brg(d0, d1, "late", "late", "none")[1]
    gat = brg(d0, d1, "late", "late", "clear")[1]
    print(f"{name:28} div0={d0} div1={d1}: assumed {assumed:3}  literal/RTL {lit}  gated-clear {gat}")
