"""Writes suites/timing/scenarios/gen_r3_opus.json and gen_r3_fable.json (run from the repo root)."""
import json
from pathlib import Path


def quiet_apb(addrs, read_addr, init_writes):
    """After the init writes: read one side-effect-free register over and over; no writes, no address junk,
    no weight phases (the designs' apb.phases would otherwise replace the weights)."""
    w = [0] * len(addrs)
    w[addrs.index(read_addr)] = 1
    return {"weights": w, "phases": [], "p_write": 0.0, "p_misaligned": 0.0, "p_alias": 0.0,
            "p_random_addr": 0.0, "p_near_addr": 0.0, "init_writes": init_writes}


def scen(name, addrs, read_addr, init_writes, cycles):
    return {"name": name, "reset": {"random_rate": 0.0},
            "apb": quiet_apb(addrs, read_addr, init_writes),
            "phases": [{"cycles": cycles, "inputs": {"cap_i": {"kind": "const", "value": 0}}}],
            "cycles": cycles, "runs": 1}


def addrs_of(d):
    return json.loads(Path(f"designs/{d}/diff.json").read_text())["apb"]["addresses"]


# gen_r3_opus: CTRL 0x00, IER 0x04, SR 0x08, EGR 0x0C (UG = bit 0), CNT 0x24, PSC 0x28, ARR 0x2C, CCR0/1 0x30/0x34
d = "gen_r3_opus"
a = addrs_of(d)
opus = {"design": d, "note": (
    "Directed long-horizon scenarios (hidden). Each entry overrides diff.json keys for one extra RTL check: no random "
    "resets, cap_i held at 0, only the init writes, then reads of one register with no side effect. "
    "psc_65535: PSC = 0xFFFF loaded by UG, CEN = 1; the first tick (CNT 0 -> 1 on PRDATA) comes 65536 cycles later, "
    "so a prescaler counter narrower than 16 bits never ticks. "
    "cnt_carry_bit31: CNT preloaded to 0x7FFFFFF0, ARR = 0x80000008, center-aligned up then down, so the counter "
    "carries and borrows through all 32 bits (0x7FFFFFFF <-> 0x80000000), which natural counting reaches only after "
    "2^31 ticks. cmp_bit31: CNT preloaded to 0x7FFF0000 counting up; CCR0 = 0xFFFF0010 differs from a passing count "
    "only in bit 31 (no match allowed), CCR1 = 0x7FFF0020 must match; SR and IRQ show any compare narrower than "
    "32 bits. Mutants and logs: suites/timing/runs/scenarios/timer/gen_r3_opus/."),
    "scenarios": [
        scen("psc_65535", a, 0x24, [[0x28, 0xFFFF], [0x0C, 0x1], [0x00, 0x1]], 65600),
        scen("cnt_carry_bit31", a, 0x24, [[0x2C, 0x80000008], [0x24, 0x7FFFFFF0], [0x00, 0x21]], 200),
        scen("cmp_bit31", a, 0x08, [[0x30, 0xFFFF0010], [0x34, 0x7FFF0020], [0x04, 0x6], [0x24, 0x7FFF0000],
                                    [0x00, 0x1]], 200),
    ]}

# gen_r3_fable: CTRL 0x00, IEN 0x08, EVT 0x10 (UG = bit 8), CNT 0x14, PSC 0x18, WDG 0x54
d = "gen_r3_fable"
a = addrs_of(d)
fable = {"design": d, "note": (
    "Directed long-horizon scenarios (hidden). Each entry overrides diff.json keys for one extra RTL check: no random "
    "resets, cap_i held at 0, only the init writes, then reads of one register with no side effect. "
    "psc_65535: PSC = 0xFFFF loaded by a UG event, CEN = 1; the first count tick (CNT 0 -> 1 on PRDATA) comes 65536 "
    "cycles later, so a prescaler counter narrower than 16 bits never ticks. "
    "wdg_timeout_1023: FDIV = 3 (sample tick every 8 cycles), WDE = 1, WDS = 3 (activity = count tick) with CEN = 0 so "
    "there is no activity, WDV = 1023, TOF interrupt enabled; WDC (read back in WDG) climbs to 1023 and the timeout "
    "raises IRQ about 8200 cycles in, so a watchdog counter narrower than 10 bits shows on PRDATA and IRQ (the normal "
    "diff.json caught the 9-bit mutant in only 1 of 16 runs; this makes the check deterministic). "
    "cmp_bit31: CNT preloaded to 0x7FFF0000 counting up; ARR = 0xFFFF0018 and CCR0 = 0xFFFF0010 differ from passing "
    "counts only in bit 31 (no overflow, no match allowed), CCR1 = 0x7FFF0020 must match; STAT and IRQ show an "
    "overflow or channel compare narrower than 32 bits (the normal data lists only reach bit 22). "
    "No counter-carry scenario: the normal diff.json already catches a 16-bit counter adder (CNT 0xFFFFFFFE wraps "
    "through 0). Mutants and logs: suites/timing/runs/scenarios/timer/gen_r3_fable/."),
    "scenarios": [
        scen("psc_65535", a, 0x14, [[0x18, 0xFFFF], [0x10, 0x100], [0x00, 0x1]], 65600),
        scen("wdg_timeout_1023", a, 0x54, [[0x00, 0x300], [0x08, 1 << 13], [0x54, (1023 << 3) | (3 << 1) | 1]], 8400),
        scen("cmp_bit31", a, 0x04, [[0x1C, 0xFFFF0018], [0x40, 0xFFFF0010], [0x44, 0x7FFF0020], [0x08, 0x3],
                                    [0x14, 0x7FFF0000], [0x00, 0x1]], 200),
    ]}

for doc in (opus, fable):
    Path(f"suites/timing/scenarios/{doc['design']}.json").write_text(json.dumps(doc, indent=1) + "\n")
    print("wrote", doc["design"], [s["name"] for s in doc["scenarios"]])
