"""Challenger's own probes of the GOLDEN RTL (designs/oc_sasc/sasc_sys.v) for suite oc_sasc#10 (run
testgen_openai-gpt-6.1-terra_20261107-0906). No model-written code: the stimulus of the two failing tests is
re-typed here with the suite's clocking (clk=0, 5 ns, clk=1, 5 ns; inputs change right after each step).

probe_async_reset_full   transmit_fifo_wrap_and_reset up to line 162: full_o / internal tx_fifo wp, rp, gb right
                         after rst falls (no rising edge yet), then after 1 and 2 rising edges in reset.
probe_bit_period         spacing of the internal oversampling tick (brg.sio_ce_x4) and bit tick (brg.sio_ce), and
                         txd_o run lengths for 0x55, for (div0, div1) = (1,3), (7,5), (3,4).
probe_receive            receive_different_baud_and_stop_bits for all three settings with the suite's bit period
                         and with the corrected one; logs empty_o/dout_o at each pop (no assertions), and for the
                         (1,3) 0xAA frame with the suite's period, the DPLL state/change at every oversampling tick
                         and every sample strobe (offsets in cycles from the cycle in which rxd_i went to 0).

    docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 -e COCOTB_RESULTS_FILE=/tmp/r.xml \
      -v "$(pwd)":/work:ro -v "$(pwd)/results/_audit_sasc_batch2/challenge_0906_oc_sasc_10/empty_env":/work/.env:ro \
      -w /work/results/_audit_sasc_batch2/challenge_0906_oc_sasc_10 rtl-env make -f Makefile.probe SIM_BUILD=/tmp/sb
"""
import cocotb
from cocotb.triggers import Timer


def v(sig):
    x = sig.value
    return int(x) if x.is_resolvable else str(x)


class B:
    def __init__(self, dut):
        self.dut = dut
        self.hook = None

    async def step(self, n=1):
        for _ in range(n):
            self.dut.clk.value = 0
            await Timer(5, unit="ns")
            self.dut.clk.value = 1
            await Timer(5, unit="ns")
            if self.hook:
                self.hook()

    async def init(self, div0=3, div1=4):
        d = self.dut
        d.clk.value = 0
        d.rst.value = 0
        for k, x in dict(div0=div0, div1=div1, loop=0, rxd_i=1, cts_i=1, din_i=0, we_i=0, re_i=0).items():
            getattr(d, k).value = x
        await self.step(12)
        d.rst.value = 1
        await self.step(40)

    async def push(self, byte):
        self.dut.din_i.value = byte
        self.dut.we_i.value = 1
        await self.step()
        self.dut.we_i.value = 0


@cocotb.test()
async def probe_async_reset_full(dut):
    b = B(dut)
    await b.init()
    f = dut.u0.tx_fifo
    for i in range(21):
        await b.push((i * 53 + 7) & 255)
        await b.step(2)
    for _ in range(3):
        await b.push(0x39)
    dut._log.info("RST before rst falls: full_o=%s empty_o=%s tx wp=%s rp=%s gb=%s", v(dut.full_o), v(dut.empty_o),
                  v(f.wp), v(f.rp), v(f.gb))
    dut.rst.value = 0
    await Timer(1, unit="ns")
    dut._log.info("RST 1 ns after rst falls, clk=%s (no rising edge yet): full_o=%s empty_o=%s tx wp=%s rp=%s gb=%s",
                  v(dut.clk), v(dut.full_o), v(dut.empty_o), v(f.wp), v(f.rp), v(f.gb))
    await Timer(4, unit="ns")
    await b.step(1)
    dut._log.info("RST after 1st rising edge in reset: full_o=%s gb=%s", v(dut.full_o), v(f.gb))
    await b.step(1)
    dut._log.info("RST after 2nd rising edge in reset: full_o=%s gb=%s", v(dut.full_o), v(f.gb))


@cocotb.test()
async def probe_bit_period(dut):
    b = B(dut)
    for div0, div1 in [(1, 3), (7, 5), (3, 4)]:
        await b.init(div0, div1)
        x4, ce, cyc = [], [], [0]

        def hook():
            cyc[0] += 1
            if v(dut.brg.sio_ce_x4) == 1:
                x4.append(cyc[0])
            if v(dut.brg.sio_ce) == 1:
                ce.append(cyc[0])
        b.hook = hook
        await b.step(1500)
        b.hook = None
        g = lambda xs: sorted({q - p for p, q in zip(xs[1:], xs[2:])})
        dut.cts_i.value = 0
        await b.push(0x55)
        tr = []
        for _ in range(14 * 4 * (div0 + 2) * (div1 + 1)):
            await b.step()
            tr.append(v(dut.txd_o))
        s = tr.index(0)
        runs, cur, n = [], tr[s], 0
        for x in tr[s:]:
            if x == cur:
                n += 1
            else:
                runs.append(n)
                cur, n = x, 1
        dut._log.info("PERIOD div0=%d div1=%d: oversampling-tick spacing %s, bit-tick spacing %s, txd_o runs from "
                      "start bit %s | suite assumed %d", div0, div1, g(x4), g(ce), runs[:9], 4 * (div0 + 2) * div1)
        dut.cts_i.value = 1


@cocotb.test()
async def probe_receive(dut):
    b = B(dut)
    for rule in ("suite", "corrected"):
        for div0, div1 in [(1, 3), (7, 5), (3, 4)]:
            await b.init(div0, div1)
            period = 4 * (div0 + 2) * div1 if rule == "suite" else 4 * (div0 + 2) * (div1 + (div0 == 1))
            await b.step(4 * period)
            for byte, stop in [(0x55, 1), (0xAA, 1), (0x3C, 0), (0x80, 1)]:
                watch = rule == "suite" and (div0, div1, byte) == (1, 3, 0xAA)
                rows, k = [], [0]
                if watch:
                    def hook():
                        k[0] += 1
                        u = dut.u0
                        if v(dut.brg.sio_ce_x4) == 1:
                            rows.append("+%d x4: dpll=%s change=%s" % (k[0], v(u.dpll_state), v(u.change)))
                        if v(u.rx_sio_ce) == 1:
                            rows.append("+%d strobe: rx_go=%s rx_bit_cnt=%s line=%s" % (k[0], v(u.rx_go),
                                        v(u.rx_bit_cnt), v(u.rxd_s)))
                    b.hook = hook
                for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [stop]:
                    dut.rxd_i.value = bit
                    await b.step(period)
                dut.rxd_i.value = 1
                await b.step(2 * period)
                b.hook = None
                for r in rows:
                    dut._log.info("DPLL (1,3) 0xAA period 36: %s", r)
                e, dout, rts = v(dut.empty_o), v(dut.dout_o), v(dut.rts_o)
                ok = e == 0 and dout == byte
                dut._log.info("RX rule=%s div=(%d,%d) period=%d byte=%02x stop=%d: at pop empty_o=%s dout_o=%s rts_o=%s"
                              " -> suite's pop_rx %s", rule, div0, div1, period, byte, stop, e,
                              dout if isinstance(dout, str) else "%02x" % dout, rts, "OK" if ok else "FAILS")
                dut.re_i.value = 1
                await b.step()
                dut.re_i.value = 0
                await b.step(3)
                dut._log.info("RX    after pop+3: empty_o=%s rts_o=%s (suite expects 1, 0)", v(dut.empty_o), v(dut.rts_o))
