"""Builds the fixed copies for the reset causes. Each edit is an exact, counted string replacement."""
import os, sys
AU = 'experiments/gen_designs/audit/gen_r7_opus/'
SRC = AU + 'triage/src/'
OD = "  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)"

def apply(name, edits, outdir):
    s = open(SRC + name + '.py').read()
    for old, new, n in edits:
        c = s.count(old)
        assert c == n, (name, old, c)
        s = s.replace(old, new)
    os.makedirs(outdir, exist_ok=True)
    open(outdir + '/' + name + '.py', 'w').write(s)

C1 = AU + 'od-short-check-sees-own-pulldown/fixed'
apply('p01', [
    ("        end = short_tick if mode == 2 else sample_tick + j\n",
     "        emode = 2 if od else mode" + OD + "\n        end = short_tick if emode == 2 else sample_tick + j\n", 1),
    ("assert ((status >> 2) & 1) == (mode == 2)", "assert ((status >> 2) & 1) == (emode == 2)", 1),
    ("if mode != 2 and tick >= sample_tick:\n                assert ((status >> 1) & 1) == (mode == 1)",
     "if emode != 2 and tick >= sample_tick:\n                assert ((status >> 1) & 1) == (emode == 1)", 1),
    ("        assert bool(flags & 2) == (mode == 1)\n        assert bool(flags & 4) == (mode == 2)\n\n\n@cocotb.test()\nasync def recovery",
     "        assert bool(flags & 2) == (emode == 1)\n        assert bool(flags & 4) == (emode == 2)\n\n\n@cocotb.test()\nasync def recovery", 1),
], C1)
apply('p04', [
    ("        if mode == \"short\":\n            end = release + si\n",
     "        emode = \"short\" if od else mode" + OD + "\n        if emode == \"short\":\n            end = release + si\n", 1),
    ("assert ((status >> 2) & 1) == (mode == \"short\")", "assert ((status >> 2) & 1) == (emode == \"short\")", 1),
    ("if mode != \"short\" and tick >= release + presence:\n                assert ((status >> 1) & 1) == (mode == \"presence\")",
     "if emode != \"short\" and tick >= release + presence:\n                assert ((status >> 1) & 1) == (emode == \"presence\")", 1),
    ("        assert bool(flags & 2) == (mode == \"presence\")\n        assert bool(flags & 4) == (mode == \"short\")\n        assert await read(dut, CFG) == (od | (apu << 2))",
     "        assert bool(flags & 2) == (emode == \"presence\")\n        assert bool(flags & 4) == (emode == \"short\")\n        assert await read(dut, CFG) == (od | (apu << 2))", 1),
], C1)
apply('p07', [
    ("        if mode == \"short\":\n            end = short_check\n",
     "        emode = \"short\" if speed else mode" + OD + "\n        if emode == \"short\":\n            end = short_check\n", 1),
    ("assert bool(status & 4) == (mode == \"short\")", "assert bool(status & 4) == (emode == \"short\")", 1),
    ("if tick >= presence_check and mode != \"short\":\n                assert bool(status & 2) == (mode == \"presence\")",
     "if tick >= presence_check and emode != \"short\":\n                assert bool(status & 2) == (emode == \"presence\")", 1),
    ("        assert bool(flags & 2) == (mode == \"presence\")\n        assert bool(flags & 4) == (mode == \"short\")\n\n\n@cocotb.test()",
     "        assert bool(flags & 2) == (emode == \"presence\")\n        assert bool(flags & 4) == (emode == \"short\")\n\n\n@cocotb.test()", 1),
], C1 + '_reset_only')
apply('p11', [
    ("            final_tick = short_tick if mode == \"short\" else end_tick\n",
     "            emode = \"short\" if od else mode" + OD + "\n            final_tick = short_tick if emode == \"short\" else end_tick\n", 1),
    ("assert bool(status & 4) == (mode == \"short\")", "assert bool(status & 4) == (emode == \"short\")", 1),
    ("if mode != \"short\" and tick == g + h + presence:\n                    assert bool(status & 2) == (mode == \"presence\")",
     "if emode != \"short\" and tick == g + h + presence:\n                    assert bool(status & 2) == (emode == \"presence\")", 1),
    ("            assert bool(flags & 2) == (mode == \"presence\")\n            assert bool(flags & 4) == (mode == \"short\")\n            for _ in range(6):",
     "            assert bool(flags & 2) == (emode == \"presence\")\n            assert bool(flags & 4) == (emode == \"short\")\n            for _ in range(6):", 1),
], C1)
apply('p15', [
    ("        low_end = g + h + presence + 3\n",
     "        low_end = g + h + presence + 3\n        if od:" + OD + "\n            end = g + h + si\n", 1),
    ("            if tick >= g + h + si:\n                assert not (status & 4)\n",
     "            if tick >= g + h + si:\n                assert bool(status & 4) == bool(od)\n", 1),
    ("        assert flags & 3 == 3\n        assert not (flags & 4)\n",
     "        assert flags & 3 == (1 if od else 3)\n        assert bool(flags & 4) == bool(od)\n", 1),
], C1)
apply('p16', [
    ("        last = short_tick if mode == 2 else end\n",
     "        emode = 2 if od else mode" + OD + "\n        last = short_tick if emode == 2 else end\n", 1),
    ("assert ((status >> 2) & 1) == (1 if mode == 2 else 0)", "assert ((status >> 2) & 1) == (1 if emode == 2 else 0)", 1),
    ("if mode != 2 and tick >= sample_tick:\n                    assert ((status >> 1) & 1) == (1 if mode == 1 else 0)",
     "if emode != 2 and tick >= sample_tick:\n                    assert ((status >> 1) & 1) == (1 if emode == 1 else 0)", 1),
    ("        assert bool(flags & 2) == (mode == 1)\n        assert bool(flags & 4) == (mode == 2)\n        for _ in range(8):\n            await step(dut)",
     "        assert bool(flags & 2) == (emode == 1)\n        assert bool(flags & 4) == (emode == 2)\n        for _ in range(8):\n            await step(dut)", 1),
], C1 + '_reset_only')
apply('terra2', [
    ("        if mode == 2:\n            end_tick = short_tick\n",
     "        emode = 2 if od else mode" + OD + "\n        if emode == 2:\n            end_tick = short_tick\n", 1),
    ("                assert bool(status & 4) == (mode == 2)", "                assert bool(status & 4) == (emode == 2)", 1),
    ("                assert bool(status & 2) == (mode == 1)\n        flags", "                assert bool(status & 2) == (emode == 1)\n        flags", 1),
    ("        assert bool(flags & 2) == (mode == 1)\n        assert bool(flags & 4) == (mode == 2)\n        for _ in range(8):\n            await edge(dut, wire=1)",
     "        assert bool(flags & 2) == (emode == 1)\n        assert bool(flags & 4) == (emode == 2)\n        for _ in range(8):\n            await edge(dut, wire=1)", 1),
], C1)
apply('terra7', [
    ("        last = check if mode == \"short\" else end\n",
     "        emode = \"short\" if od else mode" + OD + "\n        last = check if emode == \"short\" else end\n", 1),
    ("(1 if mode == \"short\" and tick >= check else 0)", "(1 if emode == \"short\" and tick >= check else 0)", 1),
    ("(1 if mode == \"presence\" and tick >= sample else 0)", "(1 if emode == \"presence\" and tick >= sample else 0)", 1),
    ("        assert bool(flags & 2) == (mode == \"presence\")\n        assert bool(flags & 4) == (mode == \"short\")\n        assert not ((await rd(dut, 0x04)) & 2)",
     "        assert bool(flags & 2) == (emode == \"presence\")\n        assert bool(flags & 4) == (emode == \"short\")\n        assert not ((await rd(dut, 0x04)) & 2)", 1),
], C1)
