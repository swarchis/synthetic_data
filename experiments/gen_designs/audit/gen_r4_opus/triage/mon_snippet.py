
# ---- AUDIT monitor (not part of the suite) ----
import cocotb as _ac
from cocotb.triggers import RisingEdge as _RE, ReadOnly as _RO
async def _audit_mon(dut, ch, ncycles, tag=""):
    u = dut.u_ch0 if ch == 0 else dut.u_ch1
    from cocotb.utils import get_sim_time as _gst
    line = []
    for _ in range(ncycles):
        await _RE(dut.PCLK)
        if int(u.sp.value):
            s = "%d:%d%s%s" % (int(u.state.value), int(u.b.value), "T" if int(u.role_tx.value) else "", ("E%d" % int(u.etype.value)) if int(u.ev_err.value) else "")
            line.append(s)
            if len(line) == 40:
                _ac.log.info("MON%s ch%d t=%d %s" % (tag, ch, _gst("ns"), " ".join(line))); line = []
    _ac.log.info("MON%s ch%d end %s" % (tag, ch, " ".join(line)))
