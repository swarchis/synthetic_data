"""Auditor script (not model code), suite oc_sasc#12: bit-tick spacing at div0=1, div1=1 under the prose
"Baud generator" rules as written and under single misreadings, to see which reading yields the suite's 16.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/luna0815_oc_sasc_12/misreadings.py
"""


def brg(div0, div1, late1=True, late2=True, clear_first=True, ncyc=3000):
    c1 = c2 = 0; f1 = f2 = 0; f2p = 0; rc = 0; h = [0, 0]; bit = []
    for t in range(ncyc):
        g1 = f1 if late1 else int(c1 == div0)     # late: flag high in the cycle AFTER counter == div (prose)
        g2 = f2 if late2 else int(c2 == div1)
        rise = int(g2 and not f2p)
        if h[0] == 0 and h[1] != 0:
            bit.append(t)
        n_f1 = int(c1 == div0); n_c1 = 0 if g1 else (c1 + 1) & 255
        n_f2 = int(c2 == div1)
        if clear_first:   # prose: "cleared if its own flag is high, and otherwise counts up"
            n_c2 = 0 if g2 else ((c2 + 1) & 255 if g1 else c2)
        else:
            n_c2 = (c2 + 1) & 255 if g1 else (0 if g2 else c2)
        n_rc = (rc + 1) & 3 if rise else rc
        h = [rc, h[0]]; f2p = g2
        c1, f1, c2, f2, rc = n_c1, n_f1, n_c2, n_f2, n_rc
    return sorted({b - a for a, b in zip(bit[5:], bit[6:])})


if __name__ == "__main__":
    print("prose as written (late flags, clear before count)       :", brg(1, 1))
    print("misread: stage-1 flag in the same cycle as counter==div0 :", brg(1, 1, late1=False))
    print("misread: both flags in the same cycle as counter==div    :", brg(1, 1, late1=False, late2=False))
    print("misread: stage-2 counting takes precedence over clearing :", brg(1, 1, clear_first=False))
    print("misread: stage-2 flag same cycle, stage 1 as written     :", brg(1, 1, late2=False))
