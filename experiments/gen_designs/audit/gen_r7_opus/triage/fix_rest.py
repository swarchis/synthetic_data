"""Fixed copies for the other causes, and combined fixes for suites hit by several causes."""
import os
AU = 'experiments/gen_designs/audit/gen_r7_opus/'
SRC = AU + 'triage/src/'
OD = "  # FIX(od-short): DIV_OD=0 tick=1 cycle, the short check (G+H+SI=293) sees the master's own pulldown through the 3-edge input latency (spec 224-242, 336)"
CF = "  # FIX(cfg-0x0f): 0x0F has PWDATA[7:4]=0x0 = ~0xF, a valid complement-checked word (spec 100-101), so it is accepted"

def apply(name, edits, outdir, src=None):
    s = open(src or (SRC + name + '.py')).read()
    for old, new, n in edits:
        c = s.count(old)
        assert c == n, (name, old, c)
        s = s.replace(old, new)
    os.makedirs(outdir, exist_ok=True)
    open(outdir + '/' + name + '.py', 'w').write(s)

# ---- cfg-0x0f-is-a-valid-cfg-word
C = AU + 'cfg-0x0f-is-a-valid-cfg-word/fixed'
apply('p13', [("        assert await b.peek(0x04) == value\n        assert (await b.peek(0x14)) & 0x80\n        await b.write(0x14, 0x80)\n",
               "        assert await b.peek(0x04) == value\n        assert bool((await b.peek(0x14)) & 0x80) == (value != 15)" + CF + "\n        await b.write(0x14, 0x80)\n", 1)], C)
apply('terra1', [("        assert await peek(dut, 0x04) == value\n        assert await peek(dut, 0x14) & 0x80\n        await wr(dut, 0x14, 0x80)\n",
                  "        assert await peek(dut, 0x04) == value\n        assert bool(await peek(dut, 0x14) & 0x80) == (value != 15)" + CF + "\n        await wr(dut, 0x14, 0x80)\n", 1)], C)
apply('opus3', [("    await env.write(A_CFG, 0x0F)\n", "    await env.write(A_CFG, 0x1F)" + CF + "; 0x1F is not\n", 1)], C)
P07CF = [("        assert await read(dut, CFG) == value\n        assert (await read(dut, INTF)) & 0x80\n        await write(dut, INTF, 0x80)\n",
          "        assert await read(dut, CFG) == value\n        assert bool((await read(dut, INTF)) & 0x80) == (value != 15)" + CF + "\n        await write(dut, INTF, 0x80)\n", 1)]
apply('p07', P07CF, C + '_cfg_only')
apply('p07', P07CF, AU + 'cfg-0x0f-is-a-valid-cfg-word/fixed_all', src=AU + 'od-short-check-sees-own-pulldown/fixed_reset_only/p07.py')
T6CF = [("        assert await read_reg(dut, CFG) == value\n        assert (await read_reg(dut, INTF)) & 0x80\n        await write_reg(dut, INTF, 0x80)\n",
         "        assert await read_reg(dut, CFG) == value\n        assert bool((await read_reg(dut, INTF)) & 0x80) == (value != 15)" + CF + "\n        await write_reg(dut, INTF, 0x80)\n", 1)]
apply('terra6', T6CF, C + '_cfg_only')

# ---- rxdata-read-sets-rxuf
apply('p12', [("        assert await b.read(addr) == expected[addr]\n    assert await b.read(0x14) == 0x800\n",
               "        assert await b.read(addr) == expected[addr]\n    assert await b.read(0x14) == 0xA00  # FIX: the read transfer to RXDATA (0x20) above hit an empty RX FIFO, so RXUF (bit 9) set (spec 138-140, 477)\n", 1),
               ("    for addr in (0x34, 0x38, 0x3C, 0x40, 0x10008):\n",
                "    for addr in (0x34, 0x38, 0x3C, 0x40, 0x10048):  # FIX(2nd): 0x10008 is DIV (PADDR[31:16] ignored, spec 47; the suite itself reads DIV at 0xFFFF000B); 0x10048 is a high-bit alias that is really unmapped\n", 1)],
      AU + 'rxdata-reset-read-sets-rxuf/fixed')

# ---- reset-tick0-consumed-by-observation (terra3, terra6): the cycle after the CMD access edge is tick 0
OB = "  # FIX(tick0): the edge after the CMD access edge is the command start edge, tick 0 (spec 270, 207-210); the original observed it with the CFG peek and then called the NEXT edge tick 0"
T3 = [
    ("            assert await peek(dut, CFG) == (od | 4)\n", "", 1),
    ("                status = await cycle(dut, wire=wire)\n                if tick < lead:",
     "                if tick == 0:" + OB + "\n                    assert await peek(dut, CFG) == (od | 4)\n                    status = None\n                else:\n                    status = await cycle(dut, wire=wire)\n                if tick < lead:", 1),
    ("                assert bool(status & 1) == (tick < end)\n                if tick >= short:",
     "                if status is None:\n                    continue\n                assert bool(status & 1) == (tick < end)\n                if tick >= short:", 1),
]
T3OD = [
    ("            if mode == 2:\n                end = short\n",
     "            emode = 2 if od else mode" + OD + "\n            if emode == 2:\n                end = short\n", 1),
    ("                    assert bool(status & 4) == (mode == 2)\n", "                    assert bool(status & 4) == (emode == 2)\n", 1),
    ("                if mode != 2 and tick >= presence:\n                    assert bool(status & 2) == (mode == 1)\n",
     "                if emode != 2 and tick >= presence:\n                    assert bool(status & 2) == (emode == 1)\n", 1),
    ("            if mode == 1:\n                assert flags & 2\n            if mode == 2:\n                assert flags & 4\n",
     "            if emode == 1:\n                assert flags & 2\n            if emode == 2:\n                assert flags & 4\n", 1),
]
R = AU + 'reset-tick0-consumed-by-observation/'
apply('terra3', T3, R + 'fixed_tick0_only')
apply('terra3', T3 + T3OD, R + 'fixed_all')
T6 = [
    ("        assert await step(dut, addr=CFG) == (od | (apu << 2))\n", "", 1),
    ("            status = await step(dut, wire=wire)\n            if tick < g:",
     "            if tick == 0:" + OB + "\n                assert await step(dut, addr=CFG, wire=wire) == (od | (apu << 2))\n                status = None\n            else:\n                status = await step(dut, wire=wire)\n            if tick < g:", 1),
    ("            assert drive(dut) == expected\n            assert (status & 1) == (0 if tick == end else 1)",
     "            assert drive(dut) == expected\n            if status is None:\n                continue\n            assert (status & 1) == (0 if tick == end else 1)", 1),
]
T6OD = [
    ("        if outcome == \"short\":\n            end = g + h + si\n",
     "        eout = \"short\" if od else outcome" + OD + "\n        if eout == \"short\":\n            end = g + h + si\n", 1),
    ("assert ((status >> 2) & 1) == (outcome == \"short\")", "assert ((status >> 2) & 1) == (eout == \"short\")", 1),
    ("if tick >= presence_tick and outcome != \"short\":\n                assert ((status >> 1) & 1) == (outcome == \"presence\")",
     "if tick >= presence_tick and eout != \"short\":\n                assert ((status >> 1) & 1) == (eout == \"presence\")", 1),
    ("        assert bool(flags & 2) == (outcome == \"presence\")\n        assert bool(flags & 4) == (outcome == \"short\")\n",
     "        assert bool(flags & 2) == (eout == \"presence\")\n        assert bool(flags & 4) == (eout == \"short\")\n", 1),
]
apply('terra6', T6, R + 'fixed_tick0_only')
apply('terra6', T6 + T6OD + T6CF, R + 'fixed_all')

# ---- p16 write slot: next slot starts on the previous slot's end edge
W = AU + 'write-slot-next-slot-starts-on-end-edge/'
P16W = [("            if tick == end:\n                slot += 1\n                tick = 0\n            else:\n                tick += 1\n",
         "            if tick == end:\n                slot += 1\n                tick = 1  # FIX: the end edge of a slot is check 0 / start edge (tick 0) of the next slot when the line is 1 (spec 279, 305-312); the next edge is its tick 1\n            else:\n                tick += 1\n", 1)]
apply('p16', P16W, W + 'fixed_write_only')
apply('p16', P16W, W + 'fixed_all', src=AU + 'od-short-check-sees-own-pulldown/fixed_reset_only/p16.py')
