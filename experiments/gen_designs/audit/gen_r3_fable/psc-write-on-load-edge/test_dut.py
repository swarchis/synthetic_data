import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, ReadOnly

async def idle(dut):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    dut.PADDR.value = 0x14; dut.PWDATA.value = 0

async def wr(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1; dut.PENABLE.value = 1; dut.PWRITE.value = 1
    dut.PADDR.value = addr; dut.PWDATA.value = data

async def show(dut, tag):
    await RisingEdge(dut.PCLK); await ReadOnly()
    b = dut.u_base
    dut._log.info(f"{tag:28s} after edge: CNT={int(b.cnt.value):#010x} PCNT={int(b.psc_cnt.value)} "
                  f"PSC={int(b.psc.value)} PSC_A={int(b.psc_act.value)} load={int(b.load.value)}")

@cocotb.test()
async def psc_write_on_load_edge(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    dut.PADDR.value = 0; dut.PWDATA.value = 0; dut.cap_i.value = 0
    dut.PRESETn.value = 0
    await FallingEdge(dut.PCLK); await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    # Edge A: CTRL = CEN|DIR (CMS=0, UDIS=0, LDM=0). CNT=0, PCNT=PSC_A=0.
    await wr(dut, 0x00, 0x05); await show(dut, "edgeA write CTRL=0x05")
    # Edge B: CEN=1, D=1, CNT=0, PCNT=0=PSC_A -> underflow, period end, update, load. Also write PSC=4.
    await wr(dut, 0x18, 4)
    # sample load just before edge B (combinational, pre-edge)
    await ReadOnly()
    dut._log.info(f"pre-edgeB: load={int(dut.u_base.load.value)} upd={int(dut.u_base.upd.value)} CNT={int(dut.u_base.cnt.value)}")
    await show(dut, "edgeB write PSC=4 (load)")
    for i in range(8):
        await idle(dut); await show(dut, f"idle {i}")
    # Control: next load (software update via EVT bit 8) transfers PSC=4
    await wr(dut, 0x10, 0x100); await show(dut, "EVT UG (load, no PSC write)")
    for i in range(8):
        await idle(dut); await show(dut, f"idle2 {i}")
