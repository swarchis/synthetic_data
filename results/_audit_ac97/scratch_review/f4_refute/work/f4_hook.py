"""Hook for the patched diff_test.py: forces ONE reset at the falling edge inside the ACK cycle of a chosen write
(F4_TARGET = csr: CSR write with bit 0 = 1; crac: any CRAC write), F4_RLEN cycles long.
F4_MODE = switch: exactly what diff_test.py does at a reset (driver.reset() then step(): the bus jumps to the
first init write mid-ACK-cycle).  F4_MODE = hold: control; the driver keeps holding the write through its ACK
cycle and is reset one cycle later (so the init writes still follow).
Compares golden (u_ref) and variant (u_dut) outputs every cycle without stopping, and logs internals."""
import os


def val(sig):
    v = sig.value
    return int(v) if v.is_resolvable else None


class Hook:
    def __init__(self, dut, outputs):
        self.dut, self.outputs = dut, outputs
        self.mode = os.environ.get("F4_MODE", "switch")
        self.target = os.environ.get("F4_TARGET", "csr")
        self.rlen = int(os.environ.get("F4_RLEN", "1"))
        self.after = int(os.environ.get("F4_AFTER", "1000"))
        self.forced_at = None
        self.xfer = None
        self.pending = False
        self.mism = []
        self.count = {}
        self.trace = []
        self.prev_pad = {"ref": None, "dut": None}
        self.rise = {"ref": None, "dut": None}

    def want(self, apb, cycle):
        if self.mode == "monitor" or self.forced_at is not None or cycle < self.after:
            return False
        if val(self.dut.ref_wb_ack_o) != 1:
            return False
        if not (apb.active and apb.cur and apb.cur["WE"] == 1):
            return False
        a, d = apb.cur["ADR"], apb.cur["DAT"]
        word = (a >> 2) & 31
        ok = (word == 0 and (d & 1)) if self.target == "csr" else (word == 4)
        if ok:
            self.forced_at, self.xfer = cycle, (a, d)
        return bool(ok)

    def skip_driver_reset(self, cycle):
        if self.mode == "hold" and cycle == self.forced_at:
            self.pending = True
            return True
        return False

    def deferred_reset(self, apb, cycle):
        if self.pending and cycle > self.forced_at:
            apb.reset()
            self.pending = False

    def compare(self, cycle, env):
        d = self.dut
        if self.mode == "monitor":
            prev = getattr(self, "prev_env", None)
            if prev is not None and prev.get("rst_i") == 1 and env.get("rst_i") == 0:
                pa, pw, pd = prev.get("wb_addr_i"), prev.get("wb_we_i"), prev.get("wb_data_i")
                self.trace.append(f"reset starts cycle {cycle}: ack in this cycle={val(d.ref_wb_ack_o)}; bus in the "
                                  f"cycle before: cyc/stb/we={prev.get('wb_cyc_i')}{prev.get('wb_stb_i')}{pw} "
                                  f"adr={pa:#x} word={(pa >> 2) & 31} dat={pd:#x}")
            self.prev_env = dict(env)
        if self.forced_at is not None and cycle <= self.forced_at + 4:
            r13, x13 = d.u_ref.u13, d.u_dut.u13
            self.trace.append(
                f"cyc {cycle - self.forced_at:+d} rst_i={env.get('rst_i')} cyc/stb/we={env.get('wb_cyc_i')}"
                f"{env.get('wb_stb_i')}{env.get('wb_we_i')} adr={env.get('wb_addr_i'):#x} dat={env.get('wb_data_i'):#x}"
                f" ack={val(d.ref_wb_ack_o)} | ref: rf_we={val(r13.rf_we)} adr={val(r13.adr)} rst_force={val(r13.ac97_rst_force)}"
                f" crac_we_r={val(d.u_ref.u15.crac_we_r)} crac_wr={val(d.u_ref.u15.crac_wr)}"
                f" crac_dout_r={val(r13.crac_dout_r)}"
                f" | var: rst_force={val(x13.ac97_rst_force)} crac_we_r={val(d.u_dut.u15.crac_we_r)}"
                f" crac_wr={val(d.u_dut.u15.crac_wr)} crac_dout_r={val(x13.crac_dout_r)}")
        if self.forced_at is not None and self.forced_at < cycle <= self.forced_at + 400:
            rf, vf = val(d.u_ref.u13.ac97_rst_force), val(d.u_dut.u13.ac97_rst_force)
            if rf or vf:
                self.trace.append(f"cyc {cycle - self.forced_at:+d} rst_force golden={rf} variant={vf} "
                                  f"(bus now adr={env.get('wb_addr_i'):#x} we={env.get('wb_we_i')})")
            if (cycle - self.forced_at) in (2, 3, 50, 100):
                self.trace.append(f"cyc {cycle - self.forced_at:+d} prescaler golden={val(d.u_ref.u26.ps_cnt)} "
                                  f"variant={val(d.u_dut.u26.ps_cnt)}")
        for side in ("ref", "dut"):
            p = val(getattr(d, f"{side}_ac97_reset_pad_o_"))
            if (self.forced_at is not None and cycle > self.forced_at and self.rise[side] is None
                    and self.prev_pad[side] == 0 and p == 1):
                self.rise[side] = cycle - self.forced_at
            self.prev_pad[side] = p
        for o in self.outputs:
            ref = val(getattr(d, f"ref_{o}"))
            if ref is None:
                continue
            got = val(getattr(d, f"dut_{o}"))
            if got != ref:
                self.count[o] = self.count.get(o, 0) + 1
                if len(self.mism) < 12:
                    rel = cycle - self.forced_at if self.forced_at is not None else None
                    self.mism.append(f"cycle {cycle} (forced{rel:+d}) {o}: golden={ref:#x} variant="
                                     f"{'X' if got is None else hex(got)}" if rel is not None else
                                     f"cycle {cycle} {o}: golden={ref:#x} variant={got}")

    def report(self):
        print(f"F4RESULT mode={self.mode} target={self.target} rlen={self.rlen} forced_at={self.forced_at} "
              f"xfer=(adr={self.xfer[0]:#x}, dat={self.xfer[1]:#x})" if self.xfer else
              f"F4RESULT mode={self.mode} target={self.target}: no qualifying write found")
        for t in self.trace:
            print("F4TRACE", t)
        print(f"F4PAD ac97_reset_pad_o_ first rise after the forced reset: golden +{self.rise['ref']}  "
              f"variant +{self.rise['dut']} cycles")
        print(f"F4MISM counts={self.count}")
        for m in self.mism:
            print("F4MISM", m)
