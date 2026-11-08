"""cocotb side of model_check.py: drive the golden RTL with the hidden checker's stimulus (the seed's diff.json
drivers and random seeds, the same loop as scripts/diff_test.py) and compare a reader's cycle model with it.

Settings come from model_run.json (written by model_check.py); MODEL_FILE names the model. Results go to
model_result.json. The model is one instance for the whole simulation, like the RTL (registers without a reset
keep their values from one run to the next in both).
"""

import importlib.util
import json
import os
import traceback
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from drivers import AhbLiteDriver, ApbDriver, InputGen, WishboneDriver, make_rng

CFG = json.loads(Path("model_run.json").read_text())
INPUTS, OUTPUTS = CFG["inputs"], CFG["outputs"]
CLOCK, RESET = CFG.get("clock"), CFG.get("reset")
CYCLES = CFG.get("cycles", 2000)
TRACE = CFG.get("trace")            # {"run": r, "from": c0, "to": c1}: dump every cycle in that window
MODEL = None
STATS = {"compared": 0, "mismatches": 0, "by_output": {}, "unknown": {}, "first": [], "windows": [],
         "trace": [], "cycles": 0, "runs_done": 0, "error": None}


def value_of(sig):
    v = sig.value
    return int(v) if v.is_resolvable else None


def model():
    global MODEL
    if MODEL is None:
        spec = importlib.util.spec_from_file_location("reader_model", os.environ["MODEL_FILE"])
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        MODEL = mod.Model()
    return MODEL


def save():
    Path("model_result.json").write_text(json.dumps(STATS))


_CODE = {}


def _code(expr):
    if expr not in _CODE:
        _CODE[expr] = compile(expr, "<compare>", "eval")
    return _CODE[expr]


def fmt(d):
    return {k: (None if v is None else hex(v)) for k, v in d.items()}


def compare(cycle, run, env, history, mo, window):
    bad = []
    for o in OUTPUTS:
        cond = CFG.get("compare", {}).get(o, "always")
        past = lambda n, name: history[-n].get(name) if 0 < n <= len(history) else None
        scope = {"past": past, **env}
        mask = None
        if isinstance(cond, dict):
            mask, cond = cond.get("mask"), cond.get("when", "always")
        if cond == "never" or (cond != "always" and not eval(_code(cond), scope)):
            continue
        ref = env[o]
        if ref is None:                      # golden output undefined: not compared (the hidden checker skips it too)
            continue
        want = mo.get(o)
        if want is None:
            STATS["unknown"][o] = STATS["unknown"].get(o, 0) + 1
            continue
        want = int(want)
        if mask is not None:
            m = eval(_code(mask), scope)
            want, ref = want & m, ref & m
        STATS["compared"] += 1
        if want != ref:
            STATS["mismatches"] += 1
            STATS["by_output"][o] = STATS["by_output"].get(o, 0) + 1
            bad.append(o)
            if len(STATS["first"]) < 40:
                STATS["first"].append(f"run {run} cycle {cycle}: {o} rtl={hex(ref)} model={hex(want)}")
    if bad and len(STATS["windows"]) < 4 and not any(w["run"] == run for w in STATS["windows"]):
        STATS["windows"].append({"run": run, "cycle": cycle, "outputs": bad, "last_cycles": list(window)})


async def run_one(dut, run):
    salt = f"-{CFG['salt']}" if CFG.get("salt") else ""
    rng = make_rng(f"{CFG['top']}-{json.dumps(CFG.get('params', {}), sort_keys=True)}-{run}{salt}")
    rules = CFG.get("inputs_rules", {})
    special = {RESET["name"]} if RESET else set()
    if CLOCK:
        special.add(CLOCK["name"])
    apb = (AhbLiteDriver(CFG["ahb"], rng) if CFG.get("ahb") else ApbDriver(CFG["apb"], rng) if CFG.get("apb")
           else WishboneDriver(CFG["wishbone"], rng) if CFG.get("wishbone") else None)
    bus = apb.signals if apb else set()
    gens = {n: InputGen(rules.get(n, CFG.get("default_input", {"kind": "random"})), len(getattr(dut, n)), rng)
            for n in INPUTS if n not in special | bus}
    phases = CFG.get("phases") or [{"cycles": CYCLES, "inputs": {}}]

    if CLOCK:
        cocotb.start_soon(Clock(getattr(dut, CLOCK["name"]), CLOCK.get("period_ns", 10), "ns").start())
    rst = getattr(dut, RESET["name"]) if RESET else None
    active = RESET.get("active", 1) if RESET else 1
    reset_left = RESET.get("cycles", 2) if RESET else 0
    for n in INPUTS:
        if n not in special:
            getattr(dut, n).value = 0
    m = model()
    if CLOCK:
        await FallingEdge(getattr(dut, CLOCK["name"]))
        # The new clock starts high, so the RTL saw one rising edge before cycle 0, with every input other than
        # the clock and the reset at 0 and the reset input as the previous run left it (scripts/diff_test.py does
        # the same, for golden and candidate alike). From the second run on, the model gets that edge too; in the
        # first run nothing is known yet.
        if run > 0:
            pre = {n: 0 for n in INPUTS if n not in special}
            if RESET:
                pre[RESET["name"]] = value_of(rst)
            if None not in pre.values():
                try:
                    m.edge(dict(pre))
                except Exception:
                    STATS["error"] = f"edge() raised at the start of run {run}:\n" + traceback.format_exc()
                    save()
                    raise
    started = False
    history, window = [], []
    for cycle in range(CYCLES):
        t, ph = cycle % sum(p["cycles"] for p in phases), None
        for p in phases:
            if t < p["cycles"]:
                ph = p
                break
            t -= p["cycles"]
        env = {}
        if rst is not None:
            if reset_left == 0 and started and rng.random() < RESET.get("random_rate", 0.0):
                reset_left = rng.randrange(1, 3)
            in_reset = reset_left > 0
            rst.value = active if in_reset else 1 - active
            env[RESET["name"]] = active if in_reset else 1 - active
            if in_reset:
                reset_left -= 1
                if apb:
                    apb.reset()
        else:
            in_reset = False
        for n, g in gens.items():
            v = g.update(ph["inputs"].get(n))
            getattr(dut, n).value = v
            env[n] = v
        if apb:
            fb = {o: value_of(getattr(dut, o)) for o in OUTPUTS} if getattr(apb, "wants_feedback", False) else None
            for n, v in (apb.step(fb) if fb is not None else apb.step()).items():
                getattr(dut, n).value = v
                env[n] = v
        if CLOCK:
            await ReadOnly()
        else:
            await Timer(1, "ns")
        for o in OUTPUTS:
            env[o] = value_of(getattr(dut, o))
        inp = {n: env[n] for n in INPUTS if n in env}
        try:
            mo = m.eval(dict(inp)) or {}
        except Exception:
            STATS["error"] = f"eval() raised at run {run} cycle {cycle}:\n" + traceback.format_exc()
            save()
            raise
        window.append({"cycle": cycle, "in": fmt(inp), "rtl": fmt({o: env[o] for o in OUTPUTS}),
                       "model": fmt({o: (None if mo.get(o) is None else int(mo.get(o))) for o in OUTPUTS})})
        del window[:-12]
        if TRACE and TRACE["run"] == run and TRACE["from"] <= cycle <= TRACE["to"]:
            STATS["trace"].append(window[-1])
        if started or rst is None:
            compare(cycle, run, env, history, mo, window)
        STATS["cycles"] += 1
        history.append({k: v for k, v in env.items() if k in INPUTS})
        del history[:-16]
        if CLOCK:
            await RisingEdge(getattr(dut, CLOCK["name"]))
            try:
                m.edge(dict(inp))
            except Exception:
                STATS["error"] = f"edge() raised at run {run} cycle {cycle}:\n" + traceback.format_exc()
                save()
                raise
            if in_reset:
                started = True
            await FallingEdge(getattr(dut, CLOCK["name"]))
    STATS["runs_done"] += 1
    save()


def _make(run):
    async def test(dut):
        await run_one(dut, run)
    test.__name__ = test.__qualname__ = f"model_run_{run}"
    return cocotb.test()(test)


for _k in range(CFG.get("runs", 3)):
    globals()[f"model_run_{_k}"] = _make(_k)
