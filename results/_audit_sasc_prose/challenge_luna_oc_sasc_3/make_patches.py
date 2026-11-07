"""Build the challenge's patch files for oc_sasc#3 :: four_entry_tx_and_rx_fifos.

Run on the host (only reads answers.jsonl as JSON; never executes model code):
    python3 -I results/_audit_sasc_prose/challenge_luna_oc_sasc_3/make_patches.py

diag_line111.json      auditor's fix (rts_o == 0 at line 111) plus instrumentation: an internal monitor of the
                       RX FIFO (we/re events, cycles with rts_o == 1 or X), and a snapshot of wp/rp/gb/full
                       at line 111. Logs one DIAG line at the end of the test.
intended_scenario.json what the model's comment says it wanted: pop nothing until all four looped-back bytes
                       have landed, then check rts_o == 1 exactly one cycle after the FIFO becomes full, pop all
                       four in order, and check rts_o drops.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN = HERE.parents[1] / "testgen_openai-gpt-6-luna_20261107-0815"
KEY = "oc_sasc#3|four_entry_tx_and_rx_fifos"

code = next(json.loads(l)["code"] for l in (RUN / "answers.jsonl").read_text().splitlines()
            if json.loads(l)["task_id"] == "oc_sasc#3")

IMPORT_OLD = "from cocotb.triggers import ClockCycles, FallingEdge, Timer"
IMPORT_NEW = "from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer"

VALUES = "    values = [0x00, 0x5A, 0xC3, 0xFF]\n"
MONITOR = '''    diag = {"cyc": 0, "W": [], "R": [], "rts1": [], "rtsx": 0, "full1": 0}

    async def diag_mon():
        f = dut.u0.rx_fifo
        while True:
            await RisingEdge(dut.clk)
            diag["cyc"] += 1
            c = diag["cyc"]
            if f.we.value.is_resolvable and int(f.we.value):
                diag["W"].append(c)
            if f.re.value.is_resolvable and int(f.re.value):
                diag["R"].append(c)
            if not dut.rts_o.value.is_resolvable:
                diag["rtsx"] += 1
            elif int(dut.rts_o.value):
                diag["rts1"].append(c)
            if f.full.value.is_resolvable and int(f.full.value):
                diag["full1"] += 1

    cocotb.start_soon(diag_mon())
'''

L111 = '    assert int(dut.rts_o.value) == 1, "RTS did not assert for a full RX FIFO"'
L111_DIAG = '''    f = dut.u0.rx_fifo
    diag["at111"] = dict(wp=int(f.wp.value), rp=int(f.rp.value), gb=int(f.gb.value), full=int(f.full.value),
                         rts_o=str(dut.rts_o.value), empty_o=int(dut.empty_o.value), dout_o=hex(int(dut.dout_o.value)),
                         cyc=diag["cyc"], nW=len(diag["W"]), nR=len(diag["R"]))
    assert int(dut.rts_o.value) == 0, "RTS did not assert for a full RX FIFO"'''

END = '    assert int(dut.full_o.value) == 0, "TX FIFO remained full after transmission"'
END_DIAG = END + '''
    dut._log.info(f"DIAG at111={diag['at111']} W={diag['W']} R={diag['R']} rts1_cycles={diag['rts1']} "
                  f"rtsx={diag['rtsx']} full1={diag['full1']} cyc={diag['cyc']}")'''

for old in (IMPORT_OLD, VALUES, L111, END):
    assert code.count(old) == 1, old

start = code.index("    # Read the first three bytes as they arrive, checking FIFO order.\n")
stop_line = '    assert int(dut.rts_o.value) == 0, "RTS did not deassert after RX FIFO space became available"\n'
stop = code.index(stop_line) + len(stop_line)
BLOCK = code[start:stop]
assert code.count(BLOCK) == 1
INTENDED = '''    # CHALLENGE (intended scenario): pop nothing until all four looped-back bytes have landed.
    f = dut.u0.rx_fifo
    hist = []
    for _ in range(6000):
        await cycles(dut)
        hist.append((int(f.full.value), int(dut.rts_o.value), int(dut.empty_o.value)))
        if hist[-1][1] == 1:
            break
    assert hist[-1][1] == 1, "DIAG rts_o never rose with 4 unread bytes"
    k_full = next(i for i, h in enumerate(hist) if h[0] == 1)
    k_rts = len(hist) - 1
    snap = dict(k_full=k_full, k_rts=k_rts, tail=hist[-3:], wp=int(f.wp.value), rp=int(f.rp.value),
                gb=int(f.gb.value), first_rts1_after_full=k_rts - k_full)
    assert k_rts == k_full + 1, f"DIAG rts_o not exactly one cycle after full: {snap}"
    assert int(dut.empty_o.value) == 0
    after = []
    for expected in values:
        got = await pop_rx_byte(dut)
        assert got == expected, f"DIAG order {got:#x} != {expected:#x}"
        after.append((hex(got), int(dut.rts_o.value), int(dut.empty_o.value)))
    assert int(dut.empty_o.value) == 1
    assert int(dut.rts_o.value) == 0
    dut._log.info(f"DIAG intended snap={snap} after_pops(byte,rts_o,empty_o)={after}")
'''

(HERE / "diag_line111.json").write_text(json.dumps(
    {KEY: [[IMPORT_OLD, IMPORT_NEW], [VALUES, MONITOR + VALUES], [L111, L111_DIAG], [END, END_DIAG]]}, indent=1))
(HERE / "intended_scenario.json").write_text(json.dumps({KEY: [[BLOCK, INTENDED]]}, indent=1))
print("wrote diag_line111.json and intended_scenario.json")
