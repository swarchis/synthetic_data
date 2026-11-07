"""Audit aid for suite oc_sasc#0 (GPT-6.1 Terra, prose spec): run one of the suite's tests on the golden RTL,
exactly as the model wrote it (or with this audit's patches), while the three independent prose-reader models
(experiments/spec_style/models/prose{1,2,3}.py, written from oc_sasc_prose.md alone) follow the same inputs
cycle by cycle. Reports, per model, how many output values were compared and how many differ from the RTL,
and what each model predicts at the point where the test stops (the failing assertion, for an unpatched test).

Runs model-written code: only in the rtl-env container with --network none. Env: SHADOW_TEST=<test name>,
PATCHED=0|1 (1 applies this test's pairs from patches.json first).
"""
import importlib.util
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, Timer

ROOT = Path("/work")
RUN = ROOT / "results" / "testgen_openai-gpt-6.1-terra_20261107-0815"
UID = "oc_sasc#0"
PATCHES = ROOT / "results" / "_audit_sasc_prose" / "terra_oc_sasc_0" / "patches.json"
MODELS = ("prose1", "prose2", "prose3")
NAMES = ["div0", "div1", "loop", "rxd_i", "cts_i", "din_i", "we_i", "re_i"]
OUTS = ("txd_o", "rts_o", "full_o", "empty_o", "dout_o")


def load_suite(test, patched):
    code = None
    for line in (RUN / "answers.jsonl").read_text().splitlines():
        d = json.loads(line)
        if d["task_id"] == UID:
            code = d["code"]
    if patched:
        for old, new in json.loads(PATCHES.read_text()).get(f"{UID}|{test}", []):
            assert code.count(old) == 1, old
            code = code.replace(old, new)
    code = code.replace("@cocotb.test()\n", "")      # plain coroutine functions, not registered tests
    ns = {}
    exec(compile(code, "test_dut.py", "exec"), ns)
    return ns


def load_model(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "experiments" / "spec_style" / "models" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Model()


def rd(sig):
    v = sig.value
    return int(v) if v.is_resolvable else None


class Shadow:
    def __init__(self, dut, models):
        self.dut, self.models = dut, models
        self.stats = {n: {"compared": 0, "mism": 0} for n in models}
        self.first, self.last, self.cyc = [], None, 0

    def compare(self):
        rtl = {o: rd(getattr(self.dut, o)) for o in OUTS}
        rec = {"cycle": self.cyc, "rtl": rtl, "models": {}}
        for n, m in self.models.items():
            outs = m.outputs()
            rec["models"][n] = {o: outs.get(o) for o in OUTS}
            if self.cyc <= 16:                       # power-up, as in check_model_sasc.py
                continue
            for o in OUTS:
                want = outs.get(o)
                if want is None:
                    continue
                self.stats[n]["compared"] += 1
                if rtl[o] != want:
                    self.stats[n]["mism"] += 1
                    if len(self.first) < 20:
                        self.first.append(f"cycle {self.cyc}: {n} {o} rtl={rtl[o]} model={want}")
        self.last = rec

    async def run(self):
        dut = self.dut
        await Timer(1, unit="ns")                   # the test drives its first inputs at t=0
        if rd(dut.rst) == 0:
            for m in self.models.values():
                m.areset()
        self.compare()
        while True:
            await RisingEdge(dut.clk)
            rst = rd(dut.rst)
            inp = {k: rd(getattr(dut, k)) for k in NAMES}
            for m in self.models.values():
                m.edge(rst, dict(inp))
            self.cyc += 1
            await FallingEdge(dut.clk)
            await Timer(1, unit="ns")               # the suite changes inputs right at the falling edge
            if rd(dut.rst) == 0:
                for m in self.models.values():
                    m.areset()
            self.compare()


@cocotb.test()
async def shadow(dut):
    test, patched = os.environ["SHADOW_TEST"], os.environ.get("PATCHED", "0") == "1"
    ns = load_suite(test, patched)
    sh = Shadow(dut, {n: load_model(n) for n in MODELS})
    cocotb.start_soon(sh.run())
    err = None
    try:
        await ns[test](dut)
    except AssertionError as e:
        err = f"AssertionError: {e}"
    await Timer(2, unit="ns")                       # let the shadow finish this cycle's compare
    dut._log.info(f"SHADOW test={test} patched={patched} test_result={err or 'PASS'}")
    for line in sh.first:
        dut._log.info(f"SHADOW mismatch {line}")
    dut._log.info(f"SHADOW stats {sh.stats}")
    dut._log.info(f"SHADOW at stop: cycle {sh.last['cycle']} rtl={sh.last['rtl']}")
    for n, outs in sh.last["models"].items():
        dut._log.info(f"SHADOW at stop: {n} predicts {outs}")
