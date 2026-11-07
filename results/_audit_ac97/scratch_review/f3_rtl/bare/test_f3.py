"""F3: rst_i rising at the same instant as a rising bit clock edge. Bare ac97_top, several drive styles."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


def v(sig):
    x = sig.value
    return int(x) if x.is_resolvable else None


def zero_inputs(dut, with_bclk=True):
    names = ["wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "wb_sel_i", "dma_ack_i", "sdata_pad_i"]
    if with_bclk:
        names.append("bit_clk_pad_i")
    for n in names:
        getattr(dut, n).value = 0


async def same_callback(dut, rel_cycle, half, order, ncyc=40):
    """Inputs written at clk_i falling edges in one callback, like diff_test.py.
    bit clock: toggles every `half` cycles, first toggle (to 1) in cycle 0."""
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    zero_inputs(dut)
    await FallingEdge(dut.clk_i)
    b, left, log = 0, 0, []
    for cyc in range(ncyc):
        left -= 1
        if left <= 0:
            b ^= 1
            left = half
        r = 0 if cyc < rel_cycle else 1
        if order == "rst_first":
            dut.rst_i.value = r
            dut.bit_clk_pad_i.value = b
        else:
            dut.bit_clk_pad_i.value = b
            dut.rst_i.value = r
        await ReadOnly()
        log.append((cyc, r, b, v(dut.u2.cnt), v(dut.sync_pad_o)))
        await RisingEdge(dut.clk_i)
        await FallingEdge(dut.clk_i)
    return log


def report(dut, tag, log, rel_cycle):
    rise = log[rel_cycle][2] == 1 and log[rel_cycle - 1][2] == 0
    after = log[rel_cycle][3]
    first = next((c for c, r, b, n, s in log if s == 1 and c >= rel_cycle), None)
    dut._log.info(f"[{tag}] release cycle {rel_cycle}, rising bit edge at release: {rise}, "
                  f"cnt right after release edge: {after}, sync_pad_o first high: cycle {first}")
    return after, first


@cocotb.test()
async def h1_rst_first(dut):
    log = await same_callback(dut, 4, 1, "rst_first")
    a, f = report(dut, "half=1 rst written first", log, 4)
    assert a == 0 and f == 6


@cocotb.test()
async def h1_bclk_first(dut):
    log = await same_callback(dut, 4, 1, "bclk_first")
    a, f = report(dut, "half=1 bclk written first", log, 4)
    assert a == 0 and f == 6


@cocotb.test()
async def h1_release_on_fall(dut):
    log = await same_callback(dut, 5, 1, "rst_first")
    a, f = report(dut, "half=1 release on falling bit edge (control)", log, 5)
    assert a == 255 and f == 8


@cocotb.test()
async def h2_release_on_rise(dut):
    # half=2: bit clock 1,1,0,0,1,1,... rises in cycles 0,4,8; release in cycle 4
    log = await same_callback(dut, 4, 2, "rst_first")
    a, f = report(dut, "half=2 release on rising edge", log, 4)
    dut._log.info(f"  reading B would put first sync at cycle {f + 4 if f is not None else None}")


@cocotb.test()
async def h2_release_one_cycle_off(dut):
    log = await same_callback(dut, 5, 2, "rst_first")
    report(dut, "half=2 release one clk_i cycle after the rising edge (control)", log, 5)


@cocotb.test()
async def separate_py_clock(dut):
    """bit clock from cocotb Clock (python impl, default here), rst_i from the test coroutine, same instant."""
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())     # rises 0,10,..., falls 5,15,...
    zero_inputs(dut)
    dut.rst_i.value = 0
    await Timer(5, "ns")
    clk = Clock(dut.bit_clk_pad_i, 20, "ns", impl="py")
    clk.start(start_high=True)                                 # rises 5,25,45,65,...
    await Timer(40, "ns")                                      # t = 45: bit clock rises here
    dut.rst_i.value = 1
    await ReadOnly()
    dut._log.info(f"[py Clock + coroutine rst] t=45ns bclk={v(dut.bit_clk_pad_i)} rst_i={v(dut.rst_i)} "
                  f"cnt after the edge = {v(dut.u2.cnt)}")
    clk.stop()


from cocotb.simtime import get_sim_time


async def gpi_case(dut, impl, wake):
    """bit clock from cocotb Clock(impl), rst_i released by the test coroutine at an instant where the
    bit clock rises; `wake` = how the coroutine reaches that instant (Timer or FallingEdge(clk_i))."""
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    zero_inputs(dut)
    dut.rst_i.value = 0
    await Timer(5, "ns")
    t0 = get_sim_time("ps")
    clk = Clock(dut.bit_clk_pad_i, 20, "ns", impl=impl)
    clk.start(start_high=True)                 # rises at t0 + 20k ns
    await Timer(39, "ns")
    await ReadOnly()
    before = (v(dut.bit_clk_pad_i), v(dut.u2.cnt))
    if wake == "timer":
        await Timer(1, "ns")
    else:
        while get_sim_time("ps") - t0 != 40000:
            await FallingEdge(dut.clk_i)
    assert get_sim_time("ps") - t0 == 40000
    dut.rst_i.value = 1
    await ReadOnly()
    at = (v(dut.bit_clk_pad_i), v(dut.rst_i), v(dut.u2.cnt))
    await Timer(20, "ns")                      # next rising bit clock edge
    await ReadOnly()
    nxt = v(dut.u2.cnt)
    dut._log.info(f"[{impl} Clock on bit_clk_pad_i, rst_i released via {wake}] 1 ns before: bclk={before[0]} "
                  f"cnt={before[1]}; at the release instant: bclk={at[0]} rst_i={at[1]} cnt after the edge={at[2]}; "
                  f"after the next rising edge cnt={nxt}")
    clk.stop()


@cocotb.test()
async def gpi_timer(dut):
    await gpi_case(dut, "gpi", "timer")


@cocotb.test()
async def gpi_fallingedge(dut):
    await gpi_case(dut, "gpi", "fallingedge")


@cocotb.test()
async def py_timer(dut):
    await gpi_case(dut, "py", "timer")


@cocotb.test()
async def py_fallingedge(dut):
    await gpi_case(dut, "py", "fallingedge")
