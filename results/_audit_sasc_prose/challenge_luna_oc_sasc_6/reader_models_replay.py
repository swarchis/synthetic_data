"""Challenger check: replay the stimulus of oc_sasc#6's two failing tests (up to the failing wait) on four
cycle models: the verified Model (scripts/spec_checks/test_oc_sasc_spec.py) and the three independent
prose readers' models (experiments/spec_style/models/prose{1,2,3}.py, written from the prose spec alone).
Reports, for several div0/div1 settings, whether rts_o ever goes high within the suite's 3000-cycle wait,
how often txd_o changes, and full_o at the end.

    docker run --rm --network none -v "$(pwd)/scripts":/work/scripts:ro \
        -v "$(pwd)/experiments":/work/experiments:ro -v "$(pwd)/results":/work/results:ro -w /work rtl-env \
        python3 -I results/_audit_sasc_prose/challenge_luna_oc_sasc_6/reader_models_replay.py
"""
import importlib.util
import sys

sys.path.insert(0, "/work/scripts/spec_checks")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Model


MODELS = {
    "verified": load("/work/scripts/spec_checks/test_oc_sasc_spec.py", "verified"),
    "prose1": load("/work/experiments/spec_style/models/prose1.py", "prose1"),
    "prose2": load("/work/experiments/spec_style/models/prose2.py", "prose2"),
    "prose3": load("/work/experiments/spec_style/models/prose3.py", "prose3"),
}


def replay(Model, test, div0, div1, reset_edges=8, limit=3000):
    m = Model()
    i = dict(div0=div0, div1=div1, loop=1, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0)
    st = dict(txd_changes=0, last_txd=None)

    def edge(r=1):
        if not r:
            m.areset()
        m.edge(r, dict(i))
        o = m.outputs()
        if r:
            t = o["txd_o"]
            if st["last_txd"] is not None and t is not None and t != st["last_txd"]:
                st["txd_changes"] += 1
            st["last_txd"] = t
        return o

    for _ in range(reset_edges):
        edge(0)
    edge()                                   # initialize(): release, then one rising edge
    if test == "T1":
        i["cts_i"] = 1
        for v in (0x00, 0xA5, 0x3C, 0xFF):
            i["din_i"], i["we_i"] = v, 1
            edge()
            i["we_i"] = 0
        for _ in range(100):
            o = edge()
        i["cts_i"] = 0
    else:
        for v in (0x12, 0x80, 0x5A, 0xE7):
            i["din_i"], i["we_i"] = v, 1
            o = edge()
            i["we_i"] = 0
    for n in range(1, limit + 1):
        o = edge()
        if o["rts_o"] == 1:
            return f"rts_o=1 after {n:4d} wait cycles (txd_o changes so far {st['txd_changes']})"
    return (f"rts_o never 1 in {limit} wait cycles; txd_o changes={st['txd_changes']} "
            f"full_o at end={o['full_o']} rts_o at end={o['rts_o']}")


for test in ("T1", "T2"):
    for d0, d1 in ((0, 0), (5, 0), (1, 0), (0, 1), (1, 1)):
        for name, Model in MODELS.items():
            print(f"{test} div0={d0} div1={d1} {name:8}: {replay(Model, test, d0, d1)}")
        print()
