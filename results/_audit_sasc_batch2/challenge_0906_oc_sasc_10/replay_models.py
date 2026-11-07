"""Replay the exact stimulus of the two failing tests of suite oc_sasc#10 (run testgen_openai-gpt-6.1-terra_20261107-0906)
on cycle models and report, at every check the suite makes, the suite's expected value and each model's prediction.
Models: the verified model (scripts/spec_checks/test_oc_sasc_spec.py, 0 mismatches vs golden) and the three
independent prose-reader models (experiments/spec_style/models/prose{1,2,3}.py, written from oc_sasc_prose.md
alone, never having seen the RTL). If the prose readers predict golden's values where the suite fails, the
prose spec determines those values (for careful readers). Stimulus re-typed by me; no model-written code runs.

Timing follows the suite's Bench: inputs change right after a rising edge; a check after a step sees the
post-edge state; rst = 0 applies the asynchronous resets at once (areset), and again at the start of every
cycle with rst = 0 (as in experiments/spec_style/check_model_sasc.py).

    docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 -v "$(pwd)":/work:ro \
      -v "$(pwd)/results/_audit_sasc_batch2/challenge_0906_oc_sasc_10/empty_env":/work/.env:ro -w /work rtl-env \
      python3 results/_audit_sasc_batch2/challenge_0906_oc_sasc_10/replay_models.py
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model as Verified  # noqa: E402


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "experiments" / "spec_style" / "models" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Model


MODELS = {"verified": Verified, "prose1": load("prose1"), "prose2": load("prose2"), "prose3": load("prose3")}


class Rep:
    def __init__(self, m):
        self.m = m
        self.inp = dict(div0=0, div1=0, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
        self.rst = 0
        self.checks = []          # (label, output, suite expects, model predicts)

    def set(self, **kw):
        for k, x in kw.items():
            if k == "rst":
                self.rst = x
                if x == 0:
                    self.m.areset()
            else:
                self.inp[k] = x

    def step(self, n=1):
        for _ in range(n):
            if self.rst == 0:
                self.m.areset()
            self.m.edge(self.rst, dict(self.inp))
            if self.rst == 0:
                self.m.areset()

    def check(self, label, out, want):
        got = self.m.outputs()[out]
        self.checks.append((label, out, want, got))


def init(r, div0=3, div1=4):
    r.set(rst=0, div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0)
    r.step(12)
    r.set(rst=1)
    r.step(40)
    r.check("init", "full_o", 0)
    r.check("init", "empty_o", 1)


def push(r, byte):
    r.set(din_i=byte, we_i=1)
    r.step()
    r.set(we_i=0)


def test_wrap(r):
    init(r)
    wp = rp = wrapped = 0
    for i in range(21):
        push(r, (i * 53 + 7) & 255)
        wp = (wp + 1) & 3
        if wp == rp:
            wrapped = 1
        ef = int(wp == rp and wrapped == 1)
        r.check(f"line148 push {i}", "full_o", ef)
        r.check(f"line149 push {i}", "txd_o", 1)
        r.step(2)
        r.check(f"line151 push {i}", "full_o", ef)
    while wp != rp:
        push(r, 0x39)
        wp = (wp + 1) & 3
        if wp == rp:
            wrapped = 1
    r.check("line159 full before reset", "full_o", 1)
    r.set(rst=0)
    r.check("line162 1 ns after rst falls", "full_o", 0)
    r.check("line163 1 ns after rst falls", "empty_o", 1)
    r.step(10)
    r.check("line165", "txd_o", 1)
    r.set(rst=1)
    r.step(100)
    for c in range(100):
        r.check(f"idle {c}", "txd_o", 1)
        r.step()


def test_baud(r, rule):
    for div0, div1 in [(1, 3), (7, 5), (3, 4)]:
        init(r, div0, div1)
        period = 4 * (div0 + 2) * div1 if rule == "suite" else 4 * (div0 + 2) * (div1 + (div0 == 1))
        r.step(4 * period)
        for byte, stop in [(0x55, 1), (0xAA, 1), (0x3C, 0), (0x80, 1)]:
            for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [stop]:
                r.set(rxd_i=bit)
                r.step(period)
            r.set(rxd_i=1)
            r.step(2 * period)
            tag = f"({div0},{div1}) period {period} byte {byte:02x}"
            r.check(f"line43 pop {tag}", "empty_o", 0)
            r.check(f"line46 pop {tag}", "dout_o", byte)
            r.set(re_i=1)
            r.step()
            r.set(re_i=0)
            r.step(3)
            r.check(f"line218 {tag}", "empty_o", 1)
            r.check(f"line219 {tag}", "rts_o", 0)


def report(name, fn, *args):
    print(f"=== {name}")
    for mname, M in MODELS.items():
        r = Rep(M())
        fn(r, *args)
        first = next(((l, o, w, g) for l, o, w, g in r.checks if g != w), None)
        unknown = sum(g is None for _, _, _, g in r.checks)
        if first is None:
            print(f"  {mname:8}: all {len(r.checks)} suite checks agree with this model ({unknown} unknown)")
        else:
            l, o, w, g = first
            print(f"  {mname:8}: first disagreement at {l}: {o} suite expects {w}, model predicts {g}"
                  f"  ({len(r.checks)} checks, {unknown} unknown)")


report("transmit_fifo_wrap_and_reset (suite as written)", test_wrap)
report("receive_different_baud_and_stop_bits, suite period 4*(div0+2)*div1", test_baud, "suite")
report("receive_different_baud_and_stop_bits, corrected period 4*(div0+2)*(div1+(div0==1))", test_baud, "fixed")
