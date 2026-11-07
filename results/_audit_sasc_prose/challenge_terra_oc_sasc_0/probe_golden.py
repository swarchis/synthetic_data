"""Challenger's direct probes of the golden RTL (designs/oc_sasc/sasc_sys.v), written by the challenger,
independent of the auditor's models. Same clocking style as suite oc_sasc#0 (clk toggled by hand, 10 ns).

probe_tx_bit_period: for each (div0, div1), transmit 0x55 (frame 0,1,0,1,0,1,0,1,0,1: a transition at every
    bit boundary) and print the run lengths of txd_o from the start bit on, i.e. the real bit period.
probe_async_reset_full: fill the TX FIFO, drop rst right after a falling clock edge (as the suite does),
    print full_o 1 ns later (before any rising edge), then after the first and second rising edges.

Run (repo mounted read-only, all writes in the container's /tmp):
  docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 -e COCOTB_RESULTS_FILE=/tmp/r.xml \
    -v "$(pwd)":/work:ro -w /work/results/_audit_sasc_prose/challenge_terra_oc_sasc_0 rtl-env \
    make -f Makefile.probe SIM_BUILD=/tmp/sb_probe
"""
import cocotb
from cocotb.triggers import Timer


async def cycle(dut):
    await Timer(5, unit="ns")
    dut.clk.value = 1
    await Timer(5, unit="ns")
    dut.clk.value = 0


async def cycles(dut, n):
    for _ in range(n):
        await cycle(dut)


async def reset(dut, div0, div1, cts=1):
    dut.clk.value = 0
    dut.rst.value = 0
    dut.div0.value = div0
    dut.div1.value = div1
    dut.loop.value = 0
    dut.rxd_i.value = 1
    dut.cts_i.value = cts
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    await cycles(dut, 12)
    dut.rst.value = 1
    await cycles(dut, 100)


@cocotb.test()
async def probe_tx_bit_period(dut):
    for div0, div1 in [(3, 4), (1, 3), (5, 3), (2, 3), (1, 1), (1, 5), (2, 2), (4, 2)]:
        await reset(dut, div0, div1, cts=1)
        dut.din_i.value = 0x55
        dut.we_i.value = 1
        await cycle(dut)
        dut.we_i.value = 0
        dut.cts_i.value = 0
        trace = []
        for _ in range(40 * 4 * (div0 + 2) * (div1 + 1)):
            await cycle(dut)
            trace.append(int(dut.txd_o.value))
        first0 = trace.index(0)
        runs, cur, n = [], trace[first0], 0
        for v in trace[first0:]:
            if v == cur:
                n += 1
            else:
                runs.append((cur, n))
                cur, n = v, 1
        runs.append((cur, n))
        lens = [n for _, n in runs[:9]]          # start + 8 data bits (stop merges with idle)
        dut._log.info("PERIOD div0=%d div1=%d: txd_o run lengths %s | suite formula 4*(div0+2)*div1 = %d",
                      div0, div1, lens, 4 * (div0 + 2) * div1)


@cocotb.test()
async def probe_async_reset_full(dut):
    await reset(dut, 3, 4, cts=1)
    for v in (1, 2, 3, 4):
        dut.din_i.value = v
        dut.we_i.value = 1
        await cycle(dut)
    dut.we_i.value = 0
    dut._log.info("RESET before rst falls: full_o=%s empty_o=%s", dut.full_o.value, dut.empty_o.value)
    dut.rst.value = 0
    await Timer(1, unit="ns")
    dut._log.info("RESET 1 ns after rst falls (no rising edge yet): full_o=%s empty_o=%s",
                  dut.full_o.value, dut.empty_o.value)
    await Timer(4, unit="ns")
    dut.clk.value = 1
    await Timer(1, unit="ns")
    dut._log.info("RESET 1 ns after first rising edge in reset: full_o=%s", dut.full_o.value)
    await Timer(4, unit="ns")
    dut.clk.value = 0
    await cycle(dut)
    dut._log.info("RESET after second rising edge in reset: full_o=%s", dut.full_o.value)
    await cycles(dut, 12)
    dut.rst.value = 1
    await cycles(dut, 10)
    dut._log.info("RESET after release: full_o=%s txd_o=%s", dut.full_o.value, dut.txd_o.value)
