DUTSTATE = '''
def dut_state(dut):
    ch = [getattr(dut, "u_chan%d" % n) for n in range(4)]
    return dict(
        ctrl=int(dut.u_base.ctrl_q.value), cnt=int(dut.u_base.cnt_q.value), stat=int(dut.u_flags.stat_q.value),
        pcnt=int(dut.u_base.psc_cnt.value), psca=int(dut.u_base.psc_act.value), arra=int(dut.u_base.arr_act.value), rcnt=int(dut.u_base.rep.value),
        brk=int(dut.brk_q.value), smc=int(dut.smc_q.value),
        ref=[int(c.oref.value) for c in ch], ocma=[int(c.ocm_act.value) for c in ch], pola=[int(c.pol_act.value) for c in ch],
        ccra=[int(c.ccr_act.value) for c in ch], dtc=[int(c.dt_cnt.value) for c in ch], pwm=int(dut.pwm_o.value), irq=int(dut.IRQ.value), ofc=int(dut.u_prot.off_cnt.value), wdc=int(dut.u_wdg.wdc.value), ocl=[int(c.ocl.value) for c in ch], ccmr=[int(c.ccmr_q.value) for c in ch])
'''
