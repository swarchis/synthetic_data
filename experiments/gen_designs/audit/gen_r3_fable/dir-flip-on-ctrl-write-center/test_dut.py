import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, Timer

CTRL, CNT, ARR = 0x00, 0x14, 0x1C

async def edge(dut, write=None, addr=0):
    # drive on falling edge, take one rising edge, return PRDATA after it
    await FallingEdge(dut.PCLK)
    if write is not None:
        a, d = write
        dut.PSEL.value = 1; dut.PENABLE.value = 1; dut.PWRITE.value = 1
        dut.PADDR.value = a; dut.PWDATA.value = d
    else:
        dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
        dut.PADDR.value = addr; dut.PWDATA.value = 0
    await RisingEdge(dut.PCLK)
    await Timer(1, "ns")
    return int(dut.PRDATA.value)

async def rd(dut, addr):
    # PRDATA after an edge = value of addr before that edge
    v = await edge(dut, None, addr)
    return v

async def setup(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    dut.PADDR.value = 0; dut.PWDATA.value = 0; dut.cap_i.value = 0
    dut.PRESETn.value = 0
    await Timer(23, "ns")
    dut.PRESETn.value = 1

async def scenario(dut, name, cnt0, ctrl_pre, ctrl_wr):
    await edge(dut, (CTRL, 0))          # stop counter, CMS=0
    await edge(dut, (ARR, 3))           # ARPE=0 -> ARR_A=3
    await edge(dut, (CNT, cnt0))
    await edge(dut, (CTRL, ctrl_pre))   # CEN=0 before this edge -> no tick here
    pre = await rd(dut, CTRL)           # this edge has a tick: let it happen once; read CTRL before it
    # after that edge CNT moved by one; redo deterministic: we instead use the following
    return pre

@cocotb.test()
async def dir_on_ctrl_write_at_wrap(dut):
    await setup(dut)
    # Case A: CMS=1, DIR=0, CNT=ARR_A=3 before the edge, CEN=1 -> overflow; same edge write CTRL 0x09 (DIR bit 0)
    await edge(dut, (ARR, 3))
    await edge(dut, (CNT, 3))
    await edge(dut, (CTRL, 0x08))       # CMS=1, CEN=0, DIR ignored
    await edge(dut, (CTRL, 0x09))       # CEN 0->1 (no tick on this edge: CEN was 0)
    # now before the next edge: CEN=1, CMS=1, DIR=0, CNT=3=ARR_A, PCNT=0=PSC_A -> overflow on next edge
    pre_ctrl = await edge(dut, (CTRL, 0x09))  # write CTRL with DIR=0 on the overflow edge; PRDATA here = CTRL addr? (PADDR=0) before edge
    a = await rd(dut, CTRL)
    dut._log.info(f"CaseA overflow edge, CMS=1: CTRL before=0x{pre_ctrl:x}, written 0x09 -> CTRL after=0x{a:x} DIR={(a>>2)&1}")
    # Case A2: CNT read after
    # Case B: underflow. stop, set CMS=1, DIR currently? Force: CNT=0 and wait for DIR=1 via natural turnaround
    await edge(dut, (CTRL, 0x08))       # stop (CEN=0), CMS=1 (DIR unchanged since CMS!=0 before)
    c = await rd(dut, CTRL)
    dut._log.info(f"CaseB setup CTRL=0x{c:x} DIR={(c>>2)&1}")
    await edge(dut, (CNT, 0))
    await edge(dut, (CTRL, 0x09))       # CEN 0->1, no tick this edge
    # before next edge: CEN=1, CMS=1, DIR=1 (if setup DIR=1), CNT=0 -> underflow
    await edge(dut, (CTRL, 0x0D))       # write DIR=1 on the underflow edge
    b = await rd(dut, CTRL)
    dut._log.info(f"CaseB underflow edge, CMS=1: written 0x0D -> CTRL after=0x{b:x} DIR={(b>>2)&1}")
    # Case C (control): CMS=0 before the edge -> rule 1 applies
    await edge(dut, (CTRL, 0x00))
    await edge(dut, (CTRL, 0x04))
    cc = await rd(dut, CTRL)
    dut._log.info(f"CaseC CMS=0 write 0x04 -> CTRL=0x{cc:x} DIR={(cc>>2)&1}")
    # Case D: CMS!=0 before, write with no wrap: DIR held
    await edge(dut, (CTRL, 0x08))
    await edge(dut, (CTRL, 0x08))  # write DIR=0 while CMS=1 already, no tick (CEN=0)
    d = await rd(dut, CTRL)
    dut._log.info(f"CaseD CMS=1 no wrap write 0x08 -> CTRL=0x{d:x} DIR={(d>>2)&1}")
