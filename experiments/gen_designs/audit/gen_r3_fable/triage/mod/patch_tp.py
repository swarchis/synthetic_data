import sys
A='experiments/gen_designs/audit/gen_r3_fable/triage'
src, dst, step_line, idx = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
s=open(A+'/src/'+src).read()
assert step_line in s
s=s.replace(step_line, step_line+"""
        _m = model
        HIST.append((IDX, hex(addr), hex(data), sel, enable, write, 'm', hex(_m.ctrl), _m.cnt, hex(_m.stat), _m.pcnt, _m.psca, _m.arra, _m.rcnt, 'dut', hex(int(dut.u_base.ctrl_q.value)), int(dut.u_base.cnt_q.value), hex(int(dut.u_flags.stat_q.value)), int(dut.u_base.psc_cnt.value), int(dut.u_base.psc_act.value), int(dut.u_base.arr_act.value), int(dut.u_base.rep.value)))
        if len(HIST) > 10: HIST.pop(0)
        if (_m.ctrl, _m.cnt, _m.stat) != (int(dut.u_base.ctrl_q.value), int(dut.u_base.cnt_q.value), int(dut.u_flags.stat_q.value)) and not FLAG:
            FLAG.append(1)
            print("FIRSTDIV")
            for h in HIST: print("H", h)
""".replace('IDX', idx), 1)
s = "HIST=[]\nFLAG=[]\n" + s
open(A+'/mod/'+dst,'w').write(s)
