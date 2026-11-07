"""Challenge of the oc_sasc#2 audit (run testgen_openai-gpt-6-luna_20261107-0815).

Which readings of the prose "Baud generator" section (experiments/spec_style/oc_sasc_prose.md, lines 58-76)
give the suite's BIT_CYCLES = 48 at div0 = div1 = 2?  My own code; no model-written code.

Axes (literal reading first in each):
  s1   late : stage 1 done flag high in the cycle AFTER counter == div0   ("follow a cycle in which")
       comb : flag high in the same cycle as counter == div0               (misreading)
  s2   late / comb : the same for the stage 2 done flag
  gate none : stage-2 clear on its own flag every edge; count-up only when stage 1 done is high   (literal)
       clear: stage-2 clear ALSO needs stage 1 done (trailing "when ..." clause scoping over both branches)
       all  : stage-2 counter and its flag only update on stage-1-done edges (stage 2 "clocked" by stage 1)
The bit tick is the literal rule (2-bit rise counter, "read 0 in the previous cycle and not before").
Also prints the verified RTL cycle model (scripts/spec_checks/test_oc_sasc_spec.py Model) for the literal row.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/challenge_luna_oc_sasc_2/readings.py
"""
import itertools
import sys

sys.path.insert(0, "scripts/spec_checks")


def brg(div0, div1, s1, s2, gate, n=4000):
    c1 = f1 = c2 = f2 = f2p = rc = 0
    z1 = z2 = 0                       # rc == 0 one / two cycles earlier
    rises, bits = [], []
    for t in range(n):
        f1_now = int(c1 == div0) if s1 == "comb" else f1
        f2_now = int(c2 == div1) if s2 == "comb" else f2
        rise = int(f2_now and not f2p)
        if rise:
            rises.append(t)
        if z1 and not z2:
            bits.append(t)
        # edge that ends cycle t
        n_f1 = int(c1 == div0)
        n_c1 = 0 if f1_now else (c1 + 1) & 255
        if gate == "none":
            n_c2 = 0 if f2_now else ((c2 + 1) & 255 if f1_now else c2)
            n_f2 = int(c2 == div1)
        elif gate == "clear":
            n_c2 = (0 if f2_now else (c2 + 1) & 255) if f1_now else c2
            n_f2 = int(c2 == div1)
        else:  # all
            n_c2 = (0 if f2_now else (c2 + 1) & 255) if f1_now else c2
            n_f2 = int(c2 == div1) if f1_now else f2
        n_rc = (rc + 1) & 3 if rise else rc
        z1, z2 = int(rc == 0), z1
        f2p = f2_now
        c1, f1, c2, f2, rc = n_c1, n_f1, n_c2, n_f2, n_rc
    gaps = lambda xs: sorted({b - a for a, b in zip(xs[10:], xs[11:])})
    return gaps(rises), gaps(bits)


def rtl_model(div0, div1, n=4000):
    from test_oc_sasc_spec import Model
    m = Model()
    i = dict(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
    for _ in range(8):
        m.areset()
        m.edge(0, i)
    bits = []
    for t in range(n):
        if m.sio_ce:
            bits.append(t)
        m.edge(1, i)
    return sorted({b - a for a, b in zip(bits[10:], bits[11:])})


print("div0=2 div1=2 (the suite's settings); the suite assumes a 48-cycle bit\n")
for s1, s2, gate in itertools.product(["late", "comb"], ["late", "comb"], ["none", "clear", "all"]):
    r, b = brg(2, 2, s1, s2, gate)
    tag = "   <- literal reading" if (s1, s2, gate) == ("late", "late", "none") else ""
    tag += "   <- gives the suite's 48" if b == [48] else ""
    print(f"  s1={s1:4} s2={s2:4} gate={gate:5}: rise spacing {r}, bit-tick spacing {b}{tag}")
print(f"\n  verified RTL Model: bit-tick spacing {rtl_model(2, 2)}")

print("\nSame readings at div0=2 div1=3 (used by patch_div1_3.json):")
for gate in ["none", "clear"]:
    print(f"  s1=late s2=late gate={gate:5}: bit-tick spacing {brg(2, 3, 'late', 'late', gate)[1]}")
print(f"  verified RTL Model: bit-tick spacing {rtl_model(2, 3)}")

print("\nWhere literal and gate=clear differ, over div0 in 0..6, div1 in 1..6 (bit-tick spacing literal/gated):")
for d0 in range(7):
    row = []
    for d1 in range(1, 7):
        a = brg(d0, d1, "late", "late", "none")[1]
        g = brg(d0, d1, "late", "late", "clear")[1]
        row.append(f"{d1}:{'/'.join(map(str, a))}|{'/'.join(map(str, g))}")
    print(f"  div0={d0}  " + "  ".join(row))
