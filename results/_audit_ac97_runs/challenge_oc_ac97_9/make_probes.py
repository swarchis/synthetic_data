"""Generate probe patch files for the adversarial check of oc_ac97#9 (run on host; only writes JSON)."""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent
W = "/work/results/_audit_ac97_runs/challenge_oc_ac97_9/"
K1 = "oc_ac97#9|cold_reset_suspend_resume"
K3 = "oc_ac97#9|audio_fifo_frames"

# Probe A: per-edge view of the CSR cold-reset write (E1..E4 are the 4 ticks of write()).
probeA_write = (
    "    log = []\n"
    "    def snap(tag):\n"
    "        log.append('%s ack=%s rf_we=%s rst_force=%s ps=%d cnt=%d pad=%s' % (tag, dut.wb_ack_o.value, dut.u12.rf_we.value, dut.u13.ac97_rst_force.value, int(dut.u26.ps_cnt.value), int(dut.u26.cnt.value), dut.ac97_reset_pad_o_.value))\n"
    "    snap('before')\n"
    "    dut.wb_addr_i.value = 0\n"
    "    dut.wb_data_i.value = 1\n"
    "    dut.wb_sel_i.value = 15\n"
    "    dut.wb_we_i.value = 1\n"
    "    dut.wb_cyc_i.value = 1\n"
    "    dut.wb_stb_i.value = 1\n"
    "    for k in range(3):\n"
    "        await b.tick()\n"
    "        snap('E%d' % (k + 1))\n"
    "    dut.wb_cyc_i.value = 0\n"
    "    dut.wb_stb_i.value = 0\n"
    "    dut.wb_we_i.value = 0\n"
    "    await b.tick()\n"
    "    snap('E4 (write() returns here)')\n"
    "    for k in range(1, 205):\n"
    "        await b.tick()\n"
    "        if k <= 3 or k >= 196 or k % 50 in (49, 0, 1):\n"
    "            snap('E4+%d' % k)\n"
    "    open('" + W + "probeA.txt', 'w').write('\\n'.join(log) + '\\n')\n"
    "    return\n"
)
json.dump({K1: [["    await b.write(0, 1)\n", probeA_write]]}, open(OUT / "probeA.json", "w"), indent=1)

# Probe B: resume pulse end, with the cold-reset count fixed.
probeB_write = (
    "    log = []\n"
    "    await b.write(0, 2)\n"
    "    for k in range(0, 300):\n"
    "        if k:\n"
    "            await b.tick()\n"
    "        log.append('W4+%d sync_pad_o=%s sync_beat=%s sync_resume=%s res_cnt=%s ps=%d susp=%s bit_clk=%s cnt=%s' % (k, dut.sync_pad_o.value, dut.u2.sync_beat.value, dut.u2.sync_resume.value, dut.u2.res_cnt.value, int(dut.u26.ps_cnt.value), dut.suspended_o.value, dut.bit_clk_pad_i.value, dut.u2.cnt.value))\n"
    "    open('" + W + "probeB.txt', 'w').write('\\n'.join(log) + '\\n')\n"
    "    return\n"
)
json.dump({K1: [["    for unused in range(199):\n", "    for unused in range(200):\n"],
                ["    await b.write(0, 2)\n", probeB_write]]}, open(OUT / "probeB.json", "w"), indent=1)

# Probe C: same audio_fifo_frames test, different (spec-legal) bit clock periods, ORIGINAL assertion kept.
cond = "        if self.bit_running and self.cycles % 2 == 0:\n"
budget = "        for unused in range((count + 2) * 1100):\n"
def frame_log(name):
    return ("    with open('" + W + "frames_" + name + ".txt', 'w') as fh:\n"
            "        for k, frame in enumerate(frames):\n"
            "            fh.write('FRAME %d tag=%04x s3=%05x s4=%05x s6=%05x s7=%05x s8=%05x s9=%05x\\n' % (k, slot(frame, 0), slot(frame, 3), slot(frame, 4), slot(frame, 6), slot(frame, 7), slot(frame, 8), slot(frame, 9)))\n"
            "    slot_numbers = [3, 4, 6, 7, 8, 9]\n")
variants = {
    "p2": "        if self.bit_running:\n",                          # bit period 2 clk (1 high, 1 low)
    "p3": "        if self.bit_running and self.cycles % 3 != 1:\n",  # bit period 3 clk (2 high, 1 low)
    "p4": cond,                                                    # the model's own bench (2 high, 2 low)
    "p5": "        if self.bit_running and self.cycles % 5 in (0, 3):\n",  # bit period 5 clk (3 high, 2 low)
    "p6": "        if self.bit_running and self.cycles % 3 == 0:\n",  # bit period 6 clk (3 high, 3 low)
}
for name, new in variants.items():
    pairs = [[budget, "        for unused in range((count + 2) * 3300):\n"],
             ["    slot_numbers = [3, 4, 6, 7, 8, 9]\n", frame_log(name)]]
    if new != cond:
        pairs.insert(0, [cond, new])
    json.dump({K3: pairs}, open(OUT / ("probeC_" + name + ".json"), "w"), indent=1)
print("ok")
