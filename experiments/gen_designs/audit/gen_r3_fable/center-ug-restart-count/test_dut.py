import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

CTRL, EVT, CNT, ARR = 0x00, 0x10, 0x14, 0x1C

@cocotb.test()
async def ug_center(dut):
    d = dut
    cocotb.start_soon(Clock(d.PCLK, 10, "ns").start())
    d.PSEL.value = 0; d.PENABLE.value = 0; d.PWRITE.value = 0
    d.PADDR.value = 0; d.PWDATA.value = 0; d.cap_i.value = 0
    d.PRESETn.value = 0
    await ClockCycles(d.PCLK, 2); await FallingEdge(d.PCLK)
    d.PRESETn.value = 1
    # each edge: drive, rising edge, then on falling edge read PRDATA (=value of PADDR reg before edge)
    async def edge(label, write=None, addr=CNT):
        if write is not None:
            d.PSEL.value = 1; d.PENABLE.value = 1; d.PWRITE.value = 1
            d.PADDR.value = write[0]; d.PWDATA.value = write[1]
        else:
            d.PSEL.value = 0; d.PENABLE.value = 0; d.PWRITE.value = 0
            d.PADDR.value = addr
        await RisingEdge(d.PCLK); await FallingEdge(d.PCLK)
        d.PSEL.value = 0; d.PENABLE.value = 0; d.PWRITE.value = 0
        # peek next edge's pre-value: probe CNT and CTRL via a non-access read of CNT on following edge is complex; read internal via PRDATA chain
        return int(d.PRDATA.value)
    await edge("wr ARR", (ARR, 3))
    await edge("wr CTRL", (CTRL, 0x09))
    # read CNT and CTRL alternately is lossy; instead use PRDATA of CNT on each idle edge (=CNT before that edge)
    seq = []
    for i in range(5):
        seq.append(await edge(f"tick{i}", addr=CNT))
    print("PRDATA(CNT) on tick edges 1..5 (CNT before each edge):", seq)
    # PRDATA on UG edge with PADDR=EVT gives 0; use read of CNT on the edge right after UG
    p = await edge("UG", (EVT, 0x100))
    a = await edge("after UG, PADDR=CNT", addr=CNT)
    print("CNT before the edge following UG (i.e. CNT right after UG edge):", a)
    b = await edge("next", addr=CTRL)
    print("CTRL right after UG edge+1:", hex(b))
    t = [await edge("t", addr=CNT) for _ in range(4)]
    print("PRDATA(CNT) next 4 edges:", t)

@cocotb.test()
async def opus_replay(dut):
    d = dut
    cocotb.start_soon(Clock(d.PCLK, 10, "ns").start())
    d.PSEL.value = 0; d.PENABLE.value = 0; d.PWRITE.value = 0
    d.PADDR.value = 0; d.PWDATA.value = 0; d.cap_i.value = 0
    d.PRESETn.value = 0
    await ClockCycles(d.PCLK, 2); await FallingEdge(d.PCLK)
    d.PRESETn.value = 1
    core = None
    def snap():
        try:
            return int(d.u_base.cnt.value), int(d.u_base.dir_r.value)
        except Exception:
            return None
    async def tick(lbl, w=None, rd=None):
        if w: d.PSEL.value=1; d.PENABLE.value=1; d.PWRITE.value=1; d.PADDR.value=w[0]; d.PWDATA.value=w[1]
        if rd is not None: d.PSEL.value=1; d.PENABLE.value=1; d.PWRITE.value=0; d.PADDR.value=rd
        await RisingEdge(d.PCLK); await FallingEdge(d.PCLK)
        print(f"{lbl:12s} PRDATA={int(d.PRDATA.value):#x} cnt/dir={snap()}")
        d.PSEL.value=0; d.PENABLE.value=0; d.PWRITE.value=0
    await tick("wr ARR", (ARR,3)); await tick("wr CTRL", (CTRL,9))
    for i in range(5): await tick(f"tick{i+1}")
    await tick("wr EVT UG", (EVT,0x100)); await tick("rd CTRL", rd=CTRL)
    d.PADDR.value = CNT
    for i in range(4): await tick(f"trace{i}")
