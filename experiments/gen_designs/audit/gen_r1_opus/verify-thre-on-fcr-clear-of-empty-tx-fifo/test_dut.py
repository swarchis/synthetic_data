import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, Timer

THR, IER, FCR, IIR, TFL = 0x00, 0x04, 0x08, 0x08, 0x20

async def xfer(dut, addr, wr, data=0):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1; dut.PENABLE.value = 0; dut.PWRITE.value = wr
    dut.PADDR.value = addr; dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    v = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await Timer(1, "ns")
    dut.PSEL.value = 0; dut.PENABLE.value = 0
    return v

async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)

async def state(dut, tag):
    iir = await peek(dut, IIR); tfl = await peek(dut, TFL)
    dut._log.info(f"{tag}: IIR(peek)=0x{iir:02x} TFL={tfl} thre_ip={int(dut.thre_ip.value)}")
    return iir, tfl

async def reset(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    dut.PADDR.value = 0; dut.PWDATA.value = 0; dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    await Timer(25, "ns"); dut.PRESETn.value = 1
    for _ in range(2): await RisingEdge(dut.PCLK)

@cocotb.test()
async def fifoe_1to0_already_empty(dut):
    """Case A: FIFOE 1->0 with TX FIFO already empty (the disputed point)."""
    await reset(dut)
    await xfer(dut, IER, 1, 0x02)
    await xfer(dut, THR, 1, 0x11)          # D=0, FIFOE=0: TFL 1, flag cleared
    await state(dut, "A after THR")
    await xfer(dut, FCR, 1, 0x01)          # FIFOE 0->1, empties non-empty TX FIFO
    await state(dut, "A after FCR=0x01 (non-empty -> empty)")
    v = await xfer(dut, IIR, 0)            # IIR read clears flag
    dut._log.info(f"A IIR read returned 0x{v:02x}")
    await state(dut, "A after IIR read")
    await xfer(dut, FCR, 1, 0x00)          # FIFOE 1->0, TX FIFO already empty
    iir, tfl = await state(dut, "A after FCR=0x00 (already empty)")
    dut._log.info(f"RESULT_A flag_set={int(dut.thre_ip.value)} IIR=0x{iir:02x}")

@cocotb.test()
async def txclr_already_empty(dut):
    """Case B: TXCLR with FIFOE already 1, TX FIFO already empty (the passing suites' case)."""
    await reset(dut)
    await xfer(dut, FCR, 1, 0x01)
    await xfer(dut, IER, 1, 0x02)
    v = await xfer(dut, IIR, 0)
    await state(dut, "B after IIR read")
    await xfer(dut, FCR, 1, 0x05)
    iir, _ = await state(dut, "B after FCR=0x05 (already empty)")
    dut._log.info(f"RESULT_B flag_set={int(dut.thre_ip.value)} IIR=0x{iir:02x}")

@cocotb.test()
async def fifoe_1to0_nonempty(dut):
    """Case C: FIFOE 1->0 with TX FIFO non-empty (control)."""
    await reset(dut)
    await xfer(dut, FCR, 1, 0x01)
    await xfer(dut, IER, 1, 0x02)
    await xfer(dut, THR, 1, 0x22)
    await state(dut, "C after THR")
    await xfer(dut, FCR, 1, 0x00)
    iir, _ = await state(dut, "C after FCR=0x00 (non-empty)")
    dut._log.info(f"RESULT_C flag_set={int(dut.thre_ip.value)} IIR=0x{iir:02x}")
