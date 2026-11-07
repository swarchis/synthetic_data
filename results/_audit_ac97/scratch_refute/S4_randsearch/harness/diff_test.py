"""Generic differential test: the candidate (u_dut) and the golden design (u_ref)
get identical inputs every cycle, and every output must match.

Settings come from diff_run.json in the working directory (written by diffcheck.py
from a seed's diff.json). The golden design defines expected behavior, with two
exceptions: outputs can be compared only when a condition holds ("compare"; the condition
sees this cycle's inputs and golden outputs by name, and past(n, "input") for inputs n cycles ago;
a condition can also be {"when": ..., "mask": ...} to compare only some bits), and a
golden output that is X/Z (undefined) is not checked that cycle.
"""

import json
import os
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

from drivers import AhbLiteDriver, ApbDriver, InputGen, WishboneDriver, make_rng

CFG = json.loads(Path("diff_run.json").read_text())
PARAMS = json.loads(os.environ.get("RTL_PARAMS", "{}"))
INPUTS, OUTPUTS = CFG["inputs"], CFG["outputs"]
CLOCK, RESET = CFG.get("clock"), CFG.get("reset")
CYCLES = CFG.get("cycles", 2000)


class Mismatch(AssertionError):
    pass


def value_of(sig):
    v = sig.value
    return int(v) if v.is_resolvable else None


_CODE = {}


def _code(expr):
    """Compile each compare expression once (they run on every output, every cycle)."""
    if expr not in _CODE:
        _CODE[expr] = compile(expr, "<compare>", "eval")
    return _CODE[expr]


def compare_now(dut, cycle, env, run, history=()):
    for o in OUTPUTS:
        cond = CFG.get("compare", {}).get(o, "always")
        past = lambda n, name: history[-n].get(name) if 0 < n <= len(history) else None   # inputs n cycles ago
        scope = {"past": past, **env}
        mask = None
        if isinstance(cond, dict):          # {"when": condition, "mask": expression giving the bits to compare}
            mask, cond = cond.get("mask"), cond.get("when", "always")
        if cond == "never" or (cond != "always" and not eval(_code(cond), scope)):
            continue
        ref = value_of(getattr(dut, f"ref_{o}"))
        if ref is None:          # golden output undefined here: don't care
            continue
        got = value_of(getattr(dut, f"dut_{o}"))
        if mask is not None and got is not None:        # evaluated only once the golden output is defined
            m = eval(_code(mask), scope)
            got, ref = got & m, ref & m
        if got != ref:
            shown = {k: v for k, v in env.items() if k in INPUTS}
            raise Mismatch(f"run {run} cycle {cycle}: output {o} = "
                           f"{'X' if got is None else hex(got)}, expected {hex(ref)}; inputs {shown}")


async def _extra_clock(sig, period_ps, offset_ps):
    """Another clock domain. Pick period/offset so its edges never coincide with the main clock's
    edges or sample points (e.g. half period sharing a factor with 5000 ps that the offset lacks)."""
    sig.value = 0
    if offset_ps:
        await Timer(offset_ps, "ps")
    cocotb.start_soon(Clock(sig, period_ps, "ps").start())


async def run_one(dut, run):
    salt = f"-{CFG['salt']}" if CFG.get("salt") else ""      # visible runs: different stimulus
    rng = make_rng(f"{CFG['top']}-{json.dumps(PARAMS, sort_keys=True)}-{run}{salt}")
    rules = CFG.get("inputs_rules", {})
    special = {RESET["name"]} if RESET else set()
    if CLOCK:
        special.add(CLOCK["name"])
    for xc in CFG.get("extra_clocks", []):          # free-running clocks of other domains
        special.add(xc["name"])
    apb = (AhbLiteDriver(CFG["ahb"], rng) if CFG.get("ahb") else ApbDriver(CFG["apb"], rng) if CFG.get("apb")          # the bus driver, if the design has a bus
           else WishboneDriver(CFG["wishbone"], rng) if CFG.get("wishbone") else None)
    bus = apb.signals if apb else set()
    gens = {n: InputGen(rules.get(n, CFG.get("default_input", {"kind": "random"})), len(getattr(dut, n)), rng)
            for n in INPUTS if n not in special | bus}
    phases = CFG.get("phases") or [{"cycles": CYCLES, "inputs": {}}]

    if CLOCK:
        cocotb.start_soon(Clock(getattr(dut, CLOCK["name"]), CLOCK.get("period_ns", 10), "ns").start())
    for xc in CFG.get("extra_clocks", []):
        cocotb.start_soon(_extra_clock(getattr(dut, xc["name"]), xc["period_ps"], xc.get("offset_ps", 0)))
    rst = getattr(dut, RESET["name"]) if RESET else None
    active = RESET.get("active", 1) if RESET else 1
    reset_left = RESET.get("cycles", 2) if RESET else 0
    for n in INPUTS:
        if n not in special:
            getattr(dut, n).value = 0
    if CLOCK:
        await FallingEdge(getattr(dut, CLOCK["name"]))

    started = False          # compare only after the first reset has taken effect
    # ---- S4 coverage probes (golden u12 = ac97_wb_if): how close does stimulus get to re & rf_we? ----
    cov = None
    if CFG.get("cov_out"):
        g_if = getattr(getattr(dut, CFG["ref_inst"]), "u12")
        m_if = getattr(getattr(dut, CFG["dut_inst"]), "u12")
        cov = {"name": CFG.get("cov_name"), "salt": CFG.get("salt"), "run": run, "cycles": 0,
               "reset_cycles": 0, "re": 0, "rf_we": 0, "trigger": 0, "trigger_prestart": 0,
               "re2_state_diff": 0, "x_re": 0, "x_rf_we": 0, "dist_rfwe_to_re": {},
               "re_first_after_reset": 0, "acks": 0, "status": "running"}
        last_rfwe, last_reset = None, None
    try:
        await _cycles(dut, run, rng, gens, apb, phases, rst, active, reset_left, started, cov,
                      g_if if cov is not None else None, m_if if cov is not None else None)
        if cov is not None:
            cov["status"] = "pass"
    except Mismatch:
        if cov is not None:
            cov["status"] = "mismatch"
        raise
    finally:
        if cov is not None:
            with open(CFG["cov_out"], "a") as f:
                f.write(json.dumps(cov) + "\n")


def _s(sig):
    return str(sig.value).upper()


async def _cycles(dut, run, rng, gens, apb, phases, rst, active, reset_left, started, cov, g_if, m_if):
    last_rfwe, last_reset = None, None
    for cycle in range(CYCLES):
        # Which phase are we in? Phases repeat.
        t, ph = cycle % sum(p["cycles"] for p in phases), None
        for p in phases:
            if t < p["cycles"]:
                ph = p
                break
            t -= p["cycles"]
        env = {}
        if cycle == 0:
            history = []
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
            fb = {o: value_of(getattr(dut, f"ref_{o}")) for o in OUTPUTS} if getattr(apb, "wants_feedback", False) else None
            for n, v in (apb.step(fb) if fb is not None else apb.step()).items():
                getattr(dut, n).value = v
                env[n] = v
        if CLOCK:
            await ReadOnly()
        else:
            await Timer(1, "ns")
        for o in OUTPUTS:
            env[o] = value_of(getattr(dut, f"ref_{o}"))
        if started or rst is None:
            compare_now(dut, cycle, env, run, history)
        if cov is not None:
            re_v, rfwe_v = _s(g_if.re), _s(g_if.rf_we)
            trig = (re_v == "1" and rfwe_v != "0") or (re_v not in ("0", "1") and rfwe_v == "1")
            if not started:
                cov["trigger_prestart"] += int(trig)
            else:
                cov["cycles"] += 1
                cov["reset_cycles"] += int(in_reset)
                cov["trigger"] += int(trig)
                cov["re2_state_diff"] += int(_s(g_if.re2) != _s(m_if.re2))
                cov["x_re"] += int(re_v not in ("0", "1"))
                cov["x_rf_we"] += int(rfwe_v not in ("0", "1"))
                cov["acks"] += int(_s(g_if.wb_ack_o) == "1")
                if in_reset:
                    last_reset = cycle
                if rfwe_v == "1":
                    cov["rf_we"] += 1
                    last_rfwe = cycle
                if re_v == "1":
                    cov["re"] += 1
                    if last_rfwe is not None:
                        d = str(min(cycle - last_rfwe, 20))
                        cov["dist_rfwe_to_re"][d] = cov["dist_rfwe_to_re"].get(d, 0) + 1
                    if last_reset is not None and cycle - last_reset <= 4:
                        cov["re_first_after_reset"] += 1
        history.append({k: v for k, v in env.items() if k in INPUTS})
        del history[:-16]
        if CLOCK:
            await RisingEdge(getattr(dut, CLOCK["name"]))
            if in_reset:
                started = True
            await FallingEdge(getattr(dut, CLOCK["name"]))


def _make(run):
    async def test(dut):
        await run_one(dut, run)
    test.__name__ = test.__qualname__ = f"diff_run_{run}"
    return cocotb.test()(test)


for _k in range(CFG.get("runs", 3)):
    globals()[f"diff_run_{_k}"] = _make(_k)
