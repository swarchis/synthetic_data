import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, Timer

BRK = 0x2C; CCMR0 = 0x30

def brk(dtg, moe=0, ois0=1):
    return (dtg << 10) | (ois0 << 4) | (moe << 3)

async def edge(dut, addr=None, data=None, label=""):
    await FallingEdge(dut.PCLK)
    if addr is None:
        dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    else:
        dut.PSEL.value = 1; dut.PENABLE.value = 1; dut.PWRITE.value = 1
        dut.PADDR.value = addr; dut.PWDATA.value = data
    await RisingEdge(dut.PCLK)
    await Timer(1, "ns")
    ofc = int(dut.u_prot.off_cnt.value); dtc = int(dut.u_chan0.dt_cnt.value)
    rofc = int(dut.u_ref.ofc.value)
    pwm = int(dut.pwm_o.value); brkv = int(dut.u_prot.dtg.value)
    w = f"wr {addr:#x}={data:#x}" if addr is not None else "idle"
    dut._log.info(f"{label:28s} {w:18s} after edge: DTG={brkv:2d} OFC={ofc:2d} refOFC={rofc:2d} DTC0={dtc:2d} pwm_o={pwm:#x}")

@cocotb.test()
async def t(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    dut.PADDR.value = 0; dut.PWDATA.value = 0; dut.cap_i.value = 0
    dut.PRESETn.value = 0
    await Timer(23, "ns"); dut.PRESETn.value = 1
    await edge(dut, CCMR0, 0x51, "CCMR0 CCE=1 OCM=5 (OUT0=1)")
    dut._log.info("=== Phase A: MOE=0, DTG 5 -> 2 -> 4 (OFC and DTC0 at 5)")
    await edge(dut, BRK, brk(5), "BRK DTG=5 OIS0=1 MOE=0")
    for i in range(7): await edge(dut, label="settle")
    await edge(dut, BRK, brk(2), "BRK DTG=2 (lower)")
    for i in range(2): await edge(dut, label="hold?")
    await edge(dut, BRK, brk(4), "BRK DTG=4 (raise)")
    for i in range(4): await edge(dut, label="pwm: keep->OIS=1, clamp->POL_A=0")
    dut._log.info("=== Phase B: MOE=0, OFC=1, DTG 1 -> 0 -> 3 (terra #3 shape)")
    await edge(dut, BRK, brk(1, moe=1), "BRK MOE=1 DTG=1 (OFC->0)")
    await edge(dut, BRK, brk(1, moe=0), "BRK MOE=0 DTG=1")
    for i in range(3): await edge(dut, label="settle")
    await edge(dut, BRK, brk(0), "BRK DTG=0 (lower)")
    for i in range(2): await edge(dut, label="DTG=0: OFC=?")
    await edge(dut, BRK, brk(3), "BRK DTG=3 (raise)")
    for i in range(4): await edge(dut, label="pwm")
    dut._log.info("=== Phase C: MOE=1, DTC0 at 5, DTG 5 -> 2 -> 4")
    await edge(dut, BRK, brk(5, moe=1), "BRK MOE=1 DTG=5")
    for i in range(7): await edge(dut, label="settle")
    await edge(dut, BRK, brk(2, moe=1), "BRK DTG=2 (lower)")
    for i in range(2): await edge(dut, label="hold?")
    await edge(dut, BRK, brk(4, moe=1), "BRK DTG=4 (raise)")
    for i in range(3): await edge(dut, label="pwm: keep->1, clamp->0")
