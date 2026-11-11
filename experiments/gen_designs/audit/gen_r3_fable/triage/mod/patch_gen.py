# usage: patch_gen.py src dst "<anchor line after which DUT has stepped>" idx_expr model_expr fields
import sys
A='experiments/gen_designs/audit/gen_r3_fable/triage'
sys.path.insert(0, A+'/mod')
from dutstate import DUTSTATE
src, dst, anchor, idx, model, fields = sys.argv[1:7]
fields = fields.split(',')
s=open(A+'/src/'+src).read()
assert s.count(anchor) >= 1, anchor
ind = anchor[:len(anchor)-len(anchor.lstrip())]
code = ind + "_d = dut_state(dut); _m = MODEL\n".replace('MODEL', model)
code += ind + "_mv = {k: copy.deepcopy(getattr(_m, k)) for k in FIELDS}\n".replace('FIELDS', repr(fields))
code += ind + "HIST.append((IDX, hex(addr), hex(data), sel, enable, write, _mv, {k: _d[k] for k in FIELDS}))\n".replace('IDX', idx).replace('FIELDS', repr(fields))
code += ind + "if len(HIST) > 6: HIST.pop(0)\n"
code += ind + "if any(_mv[k] != _d[k] for k in _mv) and not FLAG:\n"
code += ind + "    FLAG.append(1); print('FIRSTDIV', [k for k in _mv if _mv[k] != _d[k]])\n"
code += ind + "    [print('H', h) for h in HIST]\n"
s=s.replace(anchor, anchor+"\n"+code.rstrip('\n'), 1)
s = "import copy\nHIST=[]\nFLAG=[]\n" + DUTSTATE + s
open(A+'/mod/'+dst,'w').write(s)
