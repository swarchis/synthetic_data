"""Build challenge patches for oc_sasc#7 serial_fifo_loopback (div0=0, div1=0 kept as the model wrote).

baseline : no deposits. Monitor from the first post-reset cycle (auditor's monitor started 20 cycles late).
           Proves: in the first cycle after reset br_clr=1, br_cnt=0, ps_clr=1, and no x4/bit ticks ever.
scenA    : misreading "both done flags start low after reset": deposit ps_clr=0 and br_clr=0 at release.
           Claim: exactly one rise -> one x4 tick, zero bit ticks, line-62 full_o still 0.
scenB    : misreading "only the stage-2 done flag starts low": deposit br_clr=0 at release.
           Claim: stage 2 falls out of phase and oscillates, giving ticks; line-62 full_o == 1 (model's value).
scenB_rx : same deposit as scenB; checks what the rest of the model's test sees (5 frames sent, 2 bytes received).
"""
import json
from pathlib import Path

OUT = Path(__file__).parent
KEY = "oc_sasc#7|serial_fifo_loopback"

REL_OLD = "    dut.rst.value = 1\n    await settle(dut, 20)\n"
L62_OLD = "    await settle(dut, 4)\n    assert int(dut.full_o.value) == 1\n"


def rel_new(deposits):
    dep = "".join(f"    dut.brg.{n}.value = 0\n" for n in deposits)
    return (
        "    dut.rst.value = 1\n"
        + dep
        + "    _d = {'cyc': 0, 'x4': 0, 'ce': 0, 'first_x4': None, 'first_ce': None, 'r0': None}\n"
        "    async def _mon():\n"
        "        while True:\n"
        "            await RisingEdge(dut.clk)\n"
        "            _d['cyc'] += 1\n"
        "            if _d['r0'] is None:\n"
        "                _d['r0'] = (int(dut.brg.ps.value), int(dut.brg.ps_clr.value), int(dut.brg.br_cnt.value), int(dut.brg.br_clr.value), int(dut.brg.cnt.value))\n"
        "            if int(dut.brg.sio_ce_x4.value):\n"
        "                _d['x4'] += 1\n"
        "                if _d['first_x4'] is None: _d['first_x4'] = _d['cyc']\n"
        "            if int(dut.brg.sio_ce.value):\n"
        "                _d['ce'] += 1\n"
        "                if _d['first_ce'] is None: _d['first_ce'] = _d['cyc']\n"
        "    cocotb.start_soon(_mon())\n"
        "    await settle(dut, 20)\n"
    )


def l62_new(check, stop):
    return (
        "    await settle(dut, 4)\n"
        "    dut._log.info('CHALLENGE %s full_o=%s', _d, dut.full_o.value)\n"
        f"    assert {check}, str((_d, str(dut.full_o.value)))\n"
        + ("    return\n" if stop else "")
    )


patches = {
    "baseline": [
        (REL_OLD, rel_new([])),
        (L62_OLD, l62_new("_d['r0'] == (0, 1, 0, 1, 0) and _d['x4'] == 0 and _d['ce'] == 0 and _d['cyc'] >= 1240 and int(dut.full_o.value) == 0", True)),
    ],
    "scenA": [
        (REL_OLD, rel_new(["ps_clr", "br_clr"])),
        (L62_OLD, l62_new("_d['r0'] == (0, 0, 0, 0, 0) and _d['x4'] == 1 and _d['first_x4'] == 4 and _d['ce'] == 0 and int(dut.full_o.value) == 0", True)),
    ],
    "scenB": [
        (REL_OLD, rel_new(["br_clr"])),
        (L62_OLD, l62_new("_d['r0'] == (0, 1, 0, 0, 0) and _d['x4'] > 100 and _d['ce'] > 25 and int(dut.full_o.value) == 1", True)),
    ],
    # scenB_rx: same deposit as scenB, model's test otherwise unchanged up to its line-69 checks; proves the
    # rest of the model's test still fails under scenB: 5 frames sent but only 2 bytes received (0x00, 0x39).
    "scenB_rx": [
        (REL_OLD, rel_new(["br_clr"]).replace(
            "    cocotb.start_soon(_mon())\n",
            "    cocotb.start_soon(_mon())\n"
            "    _rx = []\n"
            "    _ld = [0]\n"
            "    async def _mon2():\n"
            "        while True:\n"
            "            await RisingEdge(dut.clk)\n"
            "            if str(dut.u0.rx_we.value) == '1': _rx.append(str(dut.u0.rxr.value))\n"
            "            if str(dut.u0.load_e.value) == '1': _ld[0] += 1\n"
            "    cocotb.start_soon(_mon2())\n")),
        ("    assert int(dut.empty_o.value) == 0\n    assert int(dut.full_o.value) == 0\n    assert int(dut.rts_o.value) == 1\n",
         "    assert _ld[0] == 5, _ld\n"
         "    assert len(_rx) == 2 and _rx[0][:8] == '00000000' and _rx[1][:8] == '00111001', _rx\n"
         "    assert str(dut.empty_o.value) == '0' and str(dut.rts_o.value) == '0' and str(dut.full_o.value) == '0'\n"
         "    assert int(dut.u0.rx_fifo.wp.value) == 2 and int(dut.u0.rx_fifo.rp.value) == 0 and int(dut.u0.rx_fifo.gb.value) == 0\n"
         "    return\n"),
    ],
}

for name, pairs in patches.items():
    (OUT / f"patch_{name}.json").write_text(json.dumps({KEY: [list(p) for p in pairs]}, indent=1))
    print("wrote", OUT / f"patch_{name}.json")
