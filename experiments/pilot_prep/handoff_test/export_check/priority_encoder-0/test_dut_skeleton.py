import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout


async def settle():
    """Combinational design: let outputs settle after changing inputs."""
    await Timer(1, "ns")


@cocotb.test()
async def smoke(dut):
    """Replace or extend: check behavior from the specification."""
    dut.req.value = 0
    await settle()
