"""Write suites/timing/scenarios/<design>.json for the two CAN designs and, for each scenario, a config folder
(cfg_<name>/diff.json) built exactly as grade_timing.py builds it: dict values are merged into the design's
diff.json dict of the same key, other values replace it. Local salt: "local-<name>" (the grader uses its own)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
HERE = Path(__file__).resolve().parent
SALT = sys.argv[1] if len(sys.argv) > 1 else "local"


def weights(design, reads):
    addrs = json.loads((ROOT / f"designs/{design}/diff.json").read_text())["apb"]["addresses"]
    w = [0] * len(addrs)
    for a, x in reads.items():
        w[addrs.index(a)] = x
    return w


def apb(design, reads, init):
    # reads only after the init writes: nothing can restart the behavior; weight phases off so these weights apply
    return {"weights": weights(design, reads), "phases": [], "p_write": 0.0, "p_misaligned": 0.0, "p_alias": 0.0,
            "p_random_addr": 0.0, "p_near_addr": 0.0, "init_writes": init}


def quiet_bus(cycles):
    return [{"cycles": cycles, "inputs": {"can_rx_i": {"kind": "const", "value": 1}}}]


SCEN = {
    "gen_r4_opus": {
        "note": ("Directed long-horizon scenario (hidden). Overrides diff.json keys for one extra RTL check: no random "
                 "resets, all writes are init writes, then reads only, can_rx_i held recessive. prescaler_brp63: both "
                 "channels at BRP = 63 (64-cycle quantum, 320-cycle bit); channel 0 integrates (RECOV.RUN counts each "
                 "sample point) and sends a 1-byte frame that channel 1 receives (RXI raises IRQ at cycle 20373). The normal random "
                 "runs never apply BRP >= 32 (a 5-bit prescaler passes them). Bus-off recovery is not listed: the "
                 "normal random runs already reach RECOV.RUNS >= 112 (run 3), so narrowed RUNS counters fail them."),
        "scenarios": [
            {"name": "busoff_recovery_128x11", "keep": False,   # dropped: the normal stimulus already covers it (run 3)
             "reset": {"random_rate": 0.0},
             "apb": lambda d: apb(d, {8: 2, 16: 2, 28: 3, 32: 1}, [
                 [12, 4096],          # ch0 BTR: BRP 0, PROP_SEG 1, PHASE_SEG1 1, PHASE_SEG2 2: 5-cycle bit
                 [48, 76283904],      # ch0 TXID: standard data frame, id 0x123
                 [52, 2],             # ch0 TXDLC
                 [56, 305419896],     # ch0 TXDATA0
                 [36, 256],           # ch0 IRQEN: BOI only
                 [16, 256],           # ch0 ERRCNT: TEC = 256 (bus off), REC = 0
                 [32, 1023],          # ch0 IRQST: clear (BOI/EWI from the ERRCNT write)
                 [0, 0],              # ch0 leaves reset mode bus off: recovery from RUN = RUNS = 0
                 [4, 1]]),            # ch0 TXREQ (allowed while bus off): the frame goes out after recovery
             "phases": quiet_bus(9000), "cycles": 9000, "runs": 1},
            {"name": "prescaler_brp63",
             "reset": {"random_rate": 0.0},
             "apb": lambda d: apb(d, {8: 2, 28: 2, 264: 1, 284: 1, 320: 1}, [
                 [12, 4159],          # ch0 BTR: BRP 63 (64-cycle quantum), 5 quanta per bit
                 [268, 4159],         # ch1 BTR: same
                 [48, 76283904],      # ch0 TXID: standard data frame, id 0x123
                 [52, 1],             # ch0 TXDLC = 1
                 [56, 165],           # ch0 TXDATA0 = 0xA5
                 [300, 4294967295],   # ch1 AMASK: accept every frame
                 [36, 2],             # ch0 IRQEN: TXI
                 [292, 1],            # ch1 IRQEN: RXI
                 [0, 0],              # ch0 leaves reset mode (bus integration)
                 [256, 0],            # ch1 leaves reset mode
                 [4, 1]]),            # ch0 TXREQ
             "phases": quiet_bus(23000), "cycles": 23000, "runs": 1},
        ],
    },
    "gen_r4_fable": {
        "note": ("Directed long-horizon scenarios (hidden). Each entry overrides diff.json keys for one extra RTL check: "
                 "no random resets, all writes are init writes, then reads only, can_rx_i held recessive. "
                 "busoff_recovery_128x11: channel 0 is put bus off (TEC = 256, 4-cycle bits) and recovers after 128 "
                 "runs of 11 recessive bits (ERRCNT.RCVCNT reaches 127; recovery at cycle 5642, IRQ at 5644): TEC, REC, BOFF and FSTATE "
                 "change and BOI, the only enabled interrupt, raises IRQ. The normal random runs never get RCVCNT to 64 "
                 "(a 6-bit RCVCNT passes them). The prescaler is not listed: random BTR writes reach BRP >= 128."),
        "scenarios": [
            {"name": "busoff_recovery_128x11",
             "reset": {"random_rate": 0.0},
             "apb": lambda d: apb(d, {8: 2, 16: 3, 24: 1}, [
                 [12, 0],             # ch0 BTR: BRP 0, PROP_SEG 1, PHASE_SEG1 1, PHASE_SEG2 1: 4-cycle bit
                 [16, 256],           # ch0 ERRCNT: TEC = 256 (bus off), REC = 0
                 [24, 1023],          # ch0 INTF: clear (BOI/EWI set by the ERRCNT write)
                 [28, 128],           # ch0 INTE: BOI only, after the clear, so IRQ stays 0 until recovery
                 [0, 0]]),            # ch0 leaves reset mode bus off: recovery from RCVCNT = 0
             "phases": quiet_bus(7000), "cycles": 7000, "runs": 1},
        ],
    },
}

TMO_SIM = 1800      # grade_timing.py default timeouts["sim"]
for design, spec in SCEN.items():
    scen = []
    for sc in spec["scenarios"]:
        s = {k: (v(design) if callable(v) else v) for k, v in sc.items() if k != "keep"}
        scen.append((s, sc.get("keep", True)))
    (ROOT / f"suites/timing/scenarios/{design}.json").write_text(
        json.dumps({"design": design, "note": spec["note"], "scenarios": [x for x, keep in scen if keep]}, indent=1) + "\n")
    base = json.loads((ROOT / f"designs/{design}/diff.json").read_text())
    for sc, _ in scen:                               # the grader's merge (grade_timing.py, "scenarios")
        c = json.loads(json.dumps(base))
        for k, v in sc.items():
            if k == "name":
                continue
            c[k] = {**c.get(k, {}), **v} if isinstance(v, dict) and isinstance(c.get(k), dict) else v
        c["salt"] = SALT + "-" + sc["name"]
        c["timeout"] = max(c.get("timeout", 0), TMO_SIM) * max(1, c.get("cycles", 2000) // max(1, base.get("cycles", 2000)))
        d = HERE / design / (f"cfg_{sc['name']}" + ("" if SALT == "local" else f"_{SALT}"))
        d.mkdir(parents=True, exist_ok=True)
        (d / "diff.json").write_text(json.dumps(c, indent=1) + "\n")
        print("wrote", d.relative_to(ROOT))
