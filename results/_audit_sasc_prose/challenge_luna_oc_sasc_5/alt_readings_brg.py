"""Adversarial check for oc_sasc#5 (luna 0815): can ANY reading of the prose baud-generator rules
(experiments/spec_style/oc_sasc_prose.md, "Baud generator" + "Reset") give bit ticks, and in particular
the suite's assumed 16-clock bit period, with div0 = div1 = 0 held from an 8-cycle reset?

Pure Python, my own code (no model-written code). Options, combined exhaustively:
  cmp      prev  : flag(t) = (counter(t-1) == div)              [literal: "follow a cycle in which"]
           same  : flag(t) = (counter(t) == div), combinational [misreading]
  freset   none  : done flags not reset, keep working in reset  [literal: only the counters are "cleared by reset"]
           both / s1 / s2 : flag(s) cleared by reset edges      [misreading]
           frozen: flags (and other non-reset regs) hold during reset [misreading of "keeps working normally"]
  gate     none  : stage-2 clear and flag run every cycle; only the count-up needs stage-1 done [literal]
           clear : stage-2 clear also needs stage-1 done        [misreading]
           all   : stage-2 counter AND flag update only on stage-1-done cycles [misreading]
Power-up values of every register are enumerated (counters 0/1/7/200, bits 0/1, rise counter 0..3).
Reset: rst low for 8 cycles (edges ending cycles 0..7 reset), then 3000 cycles with rst high.
"""
import itertools


def step(s, div0, div1, cmp, freset, gate, reset):
    """One cycle: returns (outputs of this cycle, state after the edge that ends it)."""
    c1, f1, c2, f2, f2p, rc, z1, z2, r1, r2 = s
    if cmp == "same":
        f1 = int(c1 == div0)
        f2 = int(c2 == div1)
    rise = int(f2 and not f2p)
    os_tick = r2
    bit_tick = int(z1 and not z2)
    # stage 1
    n_c1 = 0 if reset else (0 if f1 else (c1 + 1) & 255)
    n_f1 = int(c1 == div0)
    # stage 2
    if gate == "none":
        n_c2 = 0 if f2 else ((c2 + 1) & 255 if f1 else c2)
        n_f2 = int(c2 == div1)
    elif gate == "clear":
        n_c2 = (0 if f2 else (c2 + 1) & 255) if f1 else c2
        n_f2 = int(c2 == div1)
    else:  # "all"
        if f1:
            n_c2 = 0 if f2 else (c2 + 1) & 255
            n_f2 = int(c2 == div1)
        else:
            n_c2, n_f2 = c2, f2
    if reset:
        n_c2 = 0
    n_f2p, n_r1, n_r2 = f2, rise, r1
    n_rc = 0 if reset else ((rc + 1) & 3 if rise else rc)
    n_z1, n_z2 = int(rc == 0), z1
    if reset and freset in ("both", "s1"):
        n_f1 = 0
    if reset and freset in ("both", "s2"):
        n_f2 = 0
    if reset and freset == "frozen":
        n_f1, n_f2, n_f2p, n_z1, n_z2, n_r1, n_r2 = f1, f2, f2p, z1, z2, r1, r2
    return (rise, os_tick, bit_tick), (n_c1, n_f1, n_c2, n_f2, n_f2p, n_rc, n_z1, n_z2, n_r1, n_r2)


def run_after_release(s, div0, div1, cmp, freset, gate, ncyc=3000):
    rises = os_ticks = 0
    bit_ticks = []
    for t in range(ncyc):
        (rise, os_tick, bit_tick), s = step(s, div0, div1, cmp, freset, gate, False)
        rises += rise
        os_ticks += os_tick
        if bit_tick:
            bit_ticks.append(t)
    gaps = tuple(sorted({b - a for a, b in zip(bit_ticks, bit_ticks[1:])}))
    return rises, os_ticks, len(bit_ticks), gaps


def main():
    cnts, bits = [0, 1, 7, 200], [0, 1]
    pus = list(itertools.product(cnts, bits, cnts, bits, bits, range(4), bits, bits, bits, bits))
    print(f"{len(pus)} power-up states per reading; counts are for the 3000 cycles after reset release\n")
    for div0, div1 in [(0, 0), (0, 2)]:
        print(f"=== div0={div0} div1={div1}")
        for cmp, freset, gate in itertools.product(["prev", "same"], ["none", "both", "s1", "s2", "frozen"],
                                                   ["none", "clear", "all"]):
            if cmp == "same" and freset in ("both", "s1", "s2"):
                continue  # a combinational flag has nothing to reset
            released = set()
            for s in pus:
                for _ in range(8):
                    _, s = step(s, div0, div1, cmp, freset, gate, True)
                released.add(s)
            outs = {run_after_release(s, div0, div1, cmp, freset, gate) for s in released}
            rs = sorted({o[0] for o in outs})
            bt = sorted({o[2] for o in outs})
            gaps = sorted({g for o in outs for g in o[3]})
            tag = "  <- literal reading" if (cmp, freset, gate) == ("prev", "none", "none") else ""
            print(f"  cmp={cmp:4} freset={freset:6} gate={gate:5}: release states={len(released):3} "
                  f"rises={rs[:3]}{'...' if len(rs) > 3 else ''} bit ticks={bt[:3]}{'...' if len(bt) > 3 else ''} "
                  f"bit-tick gaps={gaps[:6]}{tag}")


if __name__ == "__main__":
    main()
