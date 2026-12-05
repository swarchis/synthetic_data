"""Generic differential test: the candidate (u_dut) and the golden design (u_ref)
get identical inputs every cycle, and every output must match.

Settings come from diff_run.json in the working directory (written by diffcheck.py
from a seed's diff.json). The golden design defines expected behavior, with two
exceptions: outputs can be compared only when a condition holds ("compare"; the condition
sees this cycle's inputs and golden outputs by name, and past(n, "input") for inputs n cycles ago;
a condition can also be {"when": ..., "mask": ...} to compare only some bits), and a
golden output that is X/Z (undefined) is not checked that cycle.

Sub-cycle reset pulses (diff.json "reset": {..., "subcycle_rate": p}, p > 0; off by default): in a cycle after
the first reset where no reset is active and the APB bus is idle (PSEL = 0), with probability p (own random
generator, so the normal stimulus is unchanged) the reset is driven active 1/8 period after the falling edge
and released at 3/8, before the next rising edge, both for the candidate and the golden. A register the spec
resets asynchronously ("while PRESETn = 0 every register holds its reset value") must take its reset value;
one reset only on a clock edge keeps its value, and the outputs differ. Needs a clock, a reset and an APB
design without wait states.
"""

import json
import os
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

from drivers import AhbLiteDriver, ApbDriver, ApbWaitDriver, InputGen, WishboneDriver, make_rng, update_inputs

CFG = json.loads(Path("diff_run.json").read_text())
PARAMS = json.loads(os.environ.get("RTL_PARAMS", "{}"))
INPUTS, OUTPUTS = CFG["inputs"], CFG["outputs"]
CLOCK, RESET = CFG.get("clock"), CFG.get("reset")
CYCLES = CFG.get("cycles", 2000)

# APB wait mode (diff.json "apb": {"max_waits": N}, N > 0; off by default). The candidate may hold PREADY low
# for up to N cycles per access. The golden's PENABLE comes from its own port (diffcheck.wrapper ref_own),
# which the testbench drives each cycle from one sample of the candidate's PREADY taken just after the inputs
# change: PENABLE & (!PSEL | PREADY == 1). So while the candidate waits the golden sees an extended setup, and
# its access cycle is the candidate's completing cycle; both commit on the same edge and every other output
# stays comparable every cycle. PREADY is not compared; PRDATA and PSLVERR only in completing cycles (combined
# with any diff.json rule). The driver (ApbWaitDriver, own random generator) holds the access, enforces the
# limit and a fixed wait count per address and direction; wait cycles do not count toward the run length.
APB_CFG = CFG.get("apb") or {}
WAITS = APB_CFG.get("max_waits", 0)
PULSE_RATE = (RESET or {}).get("subcycle_rate", 0.0)
if PULSE_RATE and not (CLOCK and RESET and CFG.get("apb") and not CFG.get("ahb") and not CFG.get("wishbone")
                       and not WAITS):
    raise AssertionError("harness: subcycle_rate needs a clock, a reset and an APB design without wait states")
if WAITS:
    APBN = {k: APB_CFG.get(k, k) for k in ("PSEL", "PENABLE", "PWRITE", "PREADY", "PRDATA", "PSLVERR")}
    _DONE = f"{APBN['PSEL']} == 1 and {APBN['PENABLE']} == 1 and dut_{APBN['PREADY']} == 1"

    def _at_completion(rule, extra=""):
        cond = f"{_DONE}{extra}"
        if isinstance(rule, dict):
            when = rule.get("when", "always")
            return {**rule, "when": cond if when == "always" else f"({cond}) and ({when})"} if when != "never" else rule
        return cond if rule in (None, "always") else rule if rule == "never" else f"({cond}) and ({rule})"

    CFG.setdefault("compare", {})
    CFG["compare"][APBN["PREADY"]] = "never"
    CFG["compare"][APBN["PRDATA"]] = _at_completion(CFG["compare"].get(APBN["PRDATA"]), f" and {APBN['PWRITE']} == 0")
    if APBN["PSLVERR"] in OUTPUTS:
        CFG["compare"][APBN["PSLVERR"]] = _at_completion(CFG["compare"].get(APBN["PSLVERR"]))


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
    if WAITS and CFG.get("apb") and not CFG.get("ahb"):    # wait mode: own generator, so waits never shift the stimulus
        apb = ApbWaitDriver(CFG["apb"], make_rng(f"{CFG['top']}-{json.dumps(PARAMS, sort_keys=True)}-{run}{salt}-apb"))
    bus = apb.signals if apb else set()
    gens = {n: InputGen(rules.get(n, CFG.get("default_input", {"kind": "random"})), len(getattr(dut, n)), rng)
            for n in INPUTS if n not in special | bus}
    phases = CFG.get("phases") or [{"cycles": CYCLES, "inputs": {}}]
    # Opt-in (diff.json "phase_offset": true; off by default): each run starts at a seeded point of the phase
    # schedule instead of at phase 0, so runs shorter than the schedule still sample all of it. The start has its
    # own generator and takes no draw from the stimulus generator.
    start = (make_rng(f"{CFG['top']}-{json.dumps(PARAMS, sort_keys=True)}-{run}{salt}-phase")
             .randrange(sum(p["cycles"] for p in phases)) if CFG.get("phase_offset") else 0)

    if CLOCK:
        cocotb.start_soon(Clock(getattr(dut, CLOCK["name"]), CLOCK.get("period_ns", 10), "ns").start())
    for xc in CFG.get("extra_clocks", []):
        cocotb.start_soon(_extra_clock(getattr(dut, xc["name"]), xc["period_ps"], xc.get("offset_ps", 0)))
    rst = getattr(dut, RESET["name"]) if RESET else None
    active = RESET.get("active", 1) if RESET else 1
    prng = make_rng(f"{CFG['top']}-{json.dumps(PARAMS, sort_keys=True)}-{run}{salt}-pulse") if PULSE_RATE else None
    period_ps, pulses = int(CLOCK.get("period_ns", 10) * 1000) if CLOCK else 0, 0
    reset_left = RESET.get("cycles", 2) if RESET else 0
    for n in INPUTS:
        if n not in special:
            getattr(dut, n).value = 0
    if CLOCK:
        await FallingEdge(getattr(dut, CLOCK["name"]))

    started = False          # compare only after the first reset has taken effect
    ready, reads_done = None, 0          # wait mode: the candidate's PREADY in the previous cycle; read completions
    for cycle in range(CYCLES * (WAITS + 2) if WAITS else CYCLES):
        if WAITS and cycle >= CYCLES + apb.total_waits:      # wait cycles do not count toward the run length
            break
        # Which phase are we in? Phases repeat.
        t, ph = (cycle + start) % sum(p["cycles"] for p in phases), None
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
        for n, v in update_inputs(gens, ph["inputs"]).items():
            getattr(dut, n).value = v
            env[n] = v
        if apb and WAITS:
            out = apb.idle() if in_reset else apb.step(ready)
            if apb.error:
                got, want, why = apb.error
                raise Mismatch(f"run {run} cycle {cycle - 1}: output {APBN['PREADY']} = {got}, expected {want}; {why}")
            for n, v in out.items():
                getattr(dut, n).value = v
                env[n] = v
            await Timer(1, "ps")             # the candidate's PREADY settles on this cycle's inputs; sample it once
            ready = value_of(getattr(dut, f"dut_{APBN['PREADY']}"))
            access = env[APBN["PSEL"]] == 1 and env[APBN["PENABLE"]] == 1
            if access and ready is None and started:
                raise Mismatch(f"run {run} cycle {cycle}: output {APBN['PREADY']} = X, expected 0 or 1 in an access cycle")
            getattr(dut, f"ref_in_{APBN['PENABLE']}").value = (
                env[APBN["PENABLE"]] if (env[APBN["PSEL"]] != 1 or ready == 1) else 0)
            env[f"dut_{APBN['PREADY']}"] = ready
            reads_done += access and ready == 1 and env[APBN["PWRITE"]] == 0
        elif apb:
            fb = {o: value_of(getattr(dut, f"ref_{o}")) for o in OUTPUTS} if getattr(apb, "wants_feedback", False) else None
            for n, v in (apb.step(fb) if fb is not None else apb.step()).items():
                getattr(dut, n).value = v
                env[n] = v
        if (prng is not None and started and not in_reset and env.get(APB_CFG.get("PSEL", "PSEL")) == 0
                and prng.random() < PULSE_RATE):
            await Timer(period_ps // 8, "ps")        # a reset pulse that starts and ends between two rising edges
            rst.value = active
            await Timer(period_ps // 4, "ps")
            rst.value = 1 - active
            apb.reset()
            pulses += 1
        if CLOCK:
            await ReadOnly()
        else:
            await Timer(1, "ns")
        for o in OUTPUTS:
            env[o] = value_of(getattr(dut, f"ref_{o}"))
        if WAITS:
            if value_of(getattr(dut, f"dut_{APBN['PREADY']}")) != ready:
                raise Mismatch(f"run {run} cycle {cycle}: output {APBN['PREADY']} changed within the cycle "
                               "with no input change")
            if (env[APBN["PSEL"]] == 1 and env[APBN["PENABLE"]] == 1 and ready == 1
                    and env.get(APBN["PREADY"]) not in (1, None)):
                raise AssertionError(f"harness: run {run} cycle {cycle}: the golden's PREADY is 0 in its access "
                                     "cycle; wait mode needs a golden without wait states")
        if started or rst is None:
            compare_now(dut, cycle, env, run, history)
        history.append({k: v for k, v in env.items() if k in INPUTS})
        del history[:-16]
        if CLOCK:
            await RisingEdge(getattr(dut, CLOCK["name"]))
            if in_reset:
                started = True
            await FallingEdge(getattr(dut, CLOCK["name"]))
    if WAITS and apb:
        _wait_summary(dut, run, apb, reads_done)
    if prng is not None:
        dut._log.info(f"sub-cycle reset pulses: run {run}: {pulses}")
        if pulses == 0:
            raise AssertionError(f"harness: run {run}: no sub-cycle reset pulse fired (bus never idle?)")


def _wait_summary(dut, run, apb, reads_done):
    dut._log.info(f"wait mode: run {run}: {apb.completed} transfers, {apb.total_waits} wait cycles, "
                  f"{reads_done} read completions")
    if reads_done == 0:
        raise AssertionError(f"harness: run {run}: no read completed in wait mode; PRDATA was never compared")


def _make(run):
    async def test(dut):
        await run_one(dut, run)
    test.__name__ = test.__qualname__ = f"diff_run_{run}"
    return cocotb.test()(test)


for _k in range(CFG.get("runs", 3)):
    globals()[f"diff_run_{_k}"] = _make(_k)
