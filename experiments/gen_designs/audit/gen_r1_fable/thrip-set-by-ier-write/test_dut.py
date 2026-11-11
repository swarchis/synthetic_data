import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

async def edge(dut):
    await RisingEdge(dut.PCLK); await Timer(1, "ns")

async def write(dut, a, v):
    dut.PSEL.value=1; dut.PENABLE.value=0; dut.PWRITE.value=1; dut.PADDR.value=a; dut.PWDATA.value=v
    await edge(dut); dut.PENABLE.value=1; await edge(dut)
    dut.PSEL.value=0; dut.PENABLE.value=0; dut.PWRITE.value=0

async def peek(dut, a):
    # setup phase only: PRDATA valid, no read edge -> no side effects
    dut.PSEL.value=1; dut.PENABLE.value=0; dut.PWRITE.value=0; dut.PADDR.value=a
    await Timer(1, "ns"); v=int(dut.PRDATA.value)
    dut.PSEL.value=0; await Timer(1,"ns"); return v

@cocotb.test()
async def thrip_ier(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PSEL.value=0; dut.PENABLE.value=0; dut.PWRITE.value=0; dut.PADDR.value=0; dut.PWDATA.value=0; dut.rxd_i.value=1
    dut.PRESETn.value=0
    for _ in range(3): await edge(dut)
    dut.PRESETn.value=1; await edge(dut)
    print("after reset: FSR=0x%x IIR=0x%x LSR=0x%x IER=0x%x" % (await peek(dut,0x28), await peek(dut,8), await peek(dut,0x14), await peek(dut,4)))
    await write(dut, 4, 0xFFFFFFFF)
    print("after IER=0xFFFFFFFF: FSR=0x%x IIR=0x%x IER=0x%x IRQ=%d" % (await peek(dut,0x28), await peek(dut,8), await peek(dut,4), int(dut.IRQ.value)))
    await write(dut, 4, 0)
    print("after IER=0: FSR=0x%x IIR=0x%x IER=0x%x IRQ=%d" % (await peek(dut,0x28), await peek(dut,8), await peek(dut,4), int(dut.IRQ.value)))
    for _ in range(5): await edge(dut)
    print("5 idle cycles later: FSR=0x%x" % (await peek(dut,0x28)))
    # control: IER write with bit1=0 does not set THRIP after fresh reset
    dut.PRESETn.value=0; await edge(dut); dut.PRESETn.value=1; await edge(dut)
    await write(dut, 4, 0xFFFFFFFD); await write(dut, 4, 0)
    print("control (IER=0xFFFFFFFD then 0): FSR=0x%x" % (await peek(dut,0x28)))
