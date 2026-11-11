"""mkdbg.py SRC DST TEST 'start_anchor' 'sig1,sig2,...' [ncycles]
Copy suite SRC to DST and insert, right before the first line containing start_anchor inside TEST,
a tracer that logs (DBG) the listed signals at every rising edge where any of them changes."""
import sys, shutil, os, re
src, dst, test, anchor, sigs = sys.argv[1:6]
n = int(sys.argv[6]) if len(sys.argv) > 6 else 3000
shutil.rmtree(dst, ignore_errors=True); shutil.copytree(src, dst)
p = os.path.join(dst, 'test_dut.py'); lines = open(p).read().split('\n')
tracer = '''
import cocotb as _c
from cocotb.triggers import RisingEdge as _RE, ReadOnly as _RO
from cocotb.utils import get_sim_time as _gst
def _dbg_get(dut, name):
    h = dut
    for part in name.split('.'):
        h = getattr(h, part)
    return str(h.value)
async def _dbg_trace(dut, names, n):
    prev = None
    for _ in range(n):
        await _RE(dut.PCLK); await _RO()
        cur = tuple(_dbg_get(dut, x) for x in names)
        if cur != prev:
            dut._log.info("DBG edge@%s " % _gst('ns') + " ".join("%s=%s" % (a, b) for a, b in zip(names, cur)))
        prev = cur
'''
# find test def
ti = next(i for i, l in enumerate(lines) if re.match(r'async def %s\(' % re.escape(test), l))
ai = next(i for i in range(ti, len(lines)) if anchor in lines[i])
ind = re.match(r'\s*', lines[ai]).group(0)
lines.insert(ai, ind + '_c.start_soon(_dbg_trace(dut, %r, %d))' % (sigs.split(','), n))
lines.insert(0, tracer)
open(p, 'w').write('\n'.join(lines))
print('inserted before line', ai + 1, ':', lines[ai + 2 - 1 + 1].strip() if False else anchor)
