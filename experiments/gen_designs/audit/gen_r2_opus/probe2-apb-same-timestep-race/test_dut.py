import cocotb
from cocotb.triggers import Timer

async def tick(d):
    d.PCLK.value = 1
    await Timer(2, unit="ns")
    d.PCLK.value = 0
    await Timer(2, unit="ns")

def bus(d, sel, en, wr, addr=0, data=0):
    d.PSEL.value = sel; d.PENABLE.value = en; d.PWRITE.value = wr
    d.PADDR.value = addr; d.PWDATA.value = data

async def peek(d, addr):
    d.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(d.PRDATA.value)

@cocotb.test()
async def race(dut):
    d = dut
    d.PCLK.value = 0; d.PRESETn.value = 0; d.miso_i.value = 0
    bus(d, 0, 0, 0)
    await Timer(1, unit="ns"); await tick(d); await tick(d)
    d.PRESETn.value = 1
    await Timer(1, unit="ns")
    # A: probe#2 style: bus set in same timestep as PCLK=1, deasserted after the tick, no further edge
    bus(d, 1, 1, 1, 0x12345003, 0xFFFFF8FD)
    await tick(d)
    bus(d, 0, 0, 0)
    print("A same-timestep drive, no later edge: CTRL =", hex(await peek(d, 0x0)))
    # A2: same as A, then one more idle edge (PSEL=0 at that edge)
    await tick(d)
    print("A2 after one more idle edge: CTRL =", hex(await peek(d, 0x0)))
    # B: same-timestep drive, but keep bus asserted through a second edge
    bus(d, 1, 1, 1, 0x0, 0x3)
    await tick(d)
    print("B after 1st edge (same timestep): CTRL =", hex(await peek(d, 0x0)))
    bus(d, 1, 1, 1, 0x0, 0x3)
    await tick(d)
    bus(d, 0, 0, 0)
    print("B after 2nd edge (bus held whole cycle): CTRL =", hex(await peek(d, 0x0)))
    # C: drive 1 ns before the edge
    bus(d, 1, 1, 1, 0x0, 0x5)
    await Timer(1, unit="ns")
    await tick(d)
    bus(d, 0, 0, 0)
    print("C bus driven 1ns before edge: CTRL =", hex(await peek(d, 0x0)))
