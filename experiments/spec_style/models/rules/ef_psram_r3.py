"""Cycle model of EF_PSRAM_CTRL_AHBL, derived only from spec.md.

Interface (MODEL_INTERFACE.md): class Model with eval(inp) -> dict of outputs
for the current cycle, and edge(inp) -> state update at the rising HCLK edge.

Unknown state:
  * Before the first reset every register is unknown and all outputs are None.
  * The write data register W has no reset: None until it is loaded.
  * The four capture bytes have no reset: tracked as (value, known-bit mask);
    an output that needs an unknown bit is reported as None.
"""

M32 = 0xFFFFFFFF
IDLE = 0
WAITING = 1   # slave state
BUSY = 1      # engine state

OUTPUTS = ("HREADYOUT", "HRDATA", "sck", "ce_n", "dout", "douten")


class Model:
    def __init__(self):
        self.rst_seen = False
        # ---- registers that have a reset value (unknown until first reset)
        self.hsel_c = None      # captured HSEL (1)
        self.haddr_c = None     # captured HADDR (32)
        self.hwrite_c = None    # captured HWRITE (1)
        self.htrans_c = None    # captured HTRANS (2)
        self.hsize_c = None     # captured HSIZE (3)
        self.acc = None         # acceptance flag
        self.dacc = None        # data-access flag
        self.rd = None          # read flag (1 = read)
        self.sstate = None      # slave state: IDLE / WAITING
        self.hreadyout = None   # HREADYOUT register
        self.rd_cmd = None      # RD_CMD (8)
        self.wr_cmd = None      # WR_CMD (8)
        self.eqpi_cmd = None    # EQPI_CMD (8)
        self.xqpi_cmd = None    # XQPI_CMD (8)
        self.wait_states = None  # WAIT_STATES (4)
        self.mode = None        # MODE (2)
        self.enter_qpi = None   # ENTER_QPI (1)
        self.exit_qpi = None    # EXIT_QPI (1)
        self.estate = None      # engine state: IDLE / BUSY
        self.sck = None         # sck register
        self.ce_n = None        # ce_n register
        self.cnt = None         # step counter (8)
        # ---- registers without reset
        self.W = None                  # write data register (all 32 bits load together)
        self.cap_v = [0, 0, 0, 0]      # capture byte values
        self.cap_m = [0, 0, 0, 0]      # capture byte known-bit masks (1 = known)

    # ------------------------------------------------------------------ reset
    def _reset(self):
        self.hsel_c = 0
        self.haddr_c = 0
        self.hwrite_c = 0
        self.htrans_c = 0
        self.hsize_c = 0
        self.acc = 0
        self.dacc = 0
        self.rd = 0
        self.sstate = IDLE
        self.hreadyout = 1
        self.rd_cmd = 0x03
        self.wr_cmd = 0x02
        self.eqpi_cmd = 0x35
        self.xqpi_cmd = 0xF5
        self.wait_states = 0
        self.mode = 0
        self.enter_qpi = 0
        self.exit_qpi = 0
        self.estate = IDLE
        self.sck = 0
        self.ce_n = 1
        self.cnt = 0
        self.rst_seen = True
        # W and the capture bytes have no reset: they keep their values.

    # ------------------------------------------------------- combinational
    def _quad(self):
        return 1 if (self.mode & 3) != 0 else 0

    def _qpi(self):
        return (self.mode >> 1) & 1

    def _length(self):
        s = self.hsize_c
        if s == 0:
            return 1
        if s == 1:
            return 2
        return 4  # 2 gives 4, 3..7 give 4

    def _short(self):
        return 1 if (self.enter_qpi == 1 or self.exit_qpi == 1) else 0

    def _cmd(self):
        if self.enter_qpi == 1:
            return self.eqpi_cmd
        if self.exit_qpi == 1:
            return self.xqpi_cmd
        if self.rd == 1:
            return self.rd_cmd
        return self.wr_cmd

    def _wait_start(self):
        return ((2 if self._qpi() else 8) + (6 if self._quad() else 24)) & 0xFF

    def _data_start(self):
        return (self._wait_start() + (self.wait_states if self.rd == 1 else 0)) & 0xFF

    def _end_count(self):
        if self._short():
            return 8
        return (self._data_start() + (2 if self._quad() else 8) * self._length()) & 0xFF

    def _end(self):
        return 1 if self.cnt == self._end_count() else 0

    def _launch(self):
        return 1 if (self.acc == 1 and self.sstate == IDLE and self.dacc == 1) else 0

    def _mem_addr(self):
        return self.haddr_c & 0x7FFFFF  # {0, captured address[22:0]}

    def _outgoing(self):
        """Outgoing data as (value, known-mask), per the byte-lane table."""
        if self.W is None:
            wv, wm = 0, 0
        else:
            wv, wm = self.W, M32
        s = self.hsize_c
        a = self.haddr_c & 3
        if s == 2:
            return wv, wm
        if s == 1:
            sh = 16 if (a >> 1) & 1 else 0
            return (wv >> sh) & 0xFFFF, 0xFFFF0000 | ((wm >> sh) & 0xFFFF)
        sh = 8 * a if s == 0 else 24  # sizes 3..7 use W[31:24]
        return (wv >> sh) & 0xFF, 0xFFFFFF00 | ((wm >> sh) & 0xFF)

    def _hrdata(self):
        cv = 0
        cm = 0
        for i in range(4):
            cv |= (self.cap_v[i] & 0xFF) << (8 * i)
            cm |= (self.cap_m[i] & 0xFF) << (8 * i)
        s = self.hsize_c
        a = self.haddr_c & 3
        if s == 2:
            v, m = cv, cm
        elif s == 1:
            if (a >> 1) & 1:
                v = (cv & 0xFFFF) << 16
                m = ((cm & 0xFFFF) << 16) | 0x0000FFFF
            else:
                v = cv & 0xFFFF
                m = 0xFFFF0000 | (cm & 0xFFFF)
        else:
            sh = 8 * a if s == 0 else 24  # sizes 3..7 use lane 3
            v = (cv & 0xFF) << sh
            m = (M32 & ~(0xFF << sh)) | ((cm & 0xFF) << sh)
        return v if m == M32 else None

    def _dout(self):
        c = self.cnt
        mode = self.mode
        cmd = self._cmd()
        maddr = self._mem_addr()
        ov, om = self._outgoing()

        def out_nibble(j):
            # outgoing nibbles in QSPI order: [7:4],[3:0],[15:12],[11:8],...
            sh = 8 * (j >> 1) + (0 if (j & 1) else 4)
            return (ov >> sh) & 0xF, (om >> sh) & 0xF

        v, m = 0, 0xF
        if mode & 2:                       # QPI rules (MODE bit 1 = 1)
            if c == 0:
                v = (cmd >> 4) & 0xF
            elif c == 1:
                v = cmd & 0xF
            elif c <= 7:
                v = (maddr >> (20 - 4 * (c - 2))) & 0xF
            elif c <= 15:
                v, m = out_nibble(c - 8)
        elif mode == 1:                    # QSPI rules
            if c <= 7:
                v = (cmd >> (7 - c)) & 1
            elif c <= 13:
                v = (maddr >> (20 - 4 * (c - 8))) & 0xF
            elif c <= 21:
                v, m = out_nibble(c - 14)
        else:                              # SPI rules
            if c <= 7:
                v = (cmd >> (7 - c)) & 1
            elif c <= 31:
                v = (maddr >> (31 - c)) & 1
            else:
                if c <= 39:
                    k = 39 - c
                elif c <= 47:
                    k = 55 - c
                elif c <= 55:
                    k = 71 - c
                elif c <= 63:
                    k = 87 - c
                else:
                    k = 0
                v = (ov >> k) & 1
                m = 0xE | ((om >> k) & 1)
        return v if m == 0xF else None

    def _douten(self):
        c = self.cnt
        mode = self.mode
        rd = self.rd
        wait_apply = (self.wait_states != 0) and rd == 1
        ds = self._data_start()
        if mode & 2:                       # QPI
            if c < 8:
                return 0xF
        elif mode == 1:                    # QSPI
            if c < 8:
                return 0x1
            if c < 14:
                return 0xF
        else:                              # SPI
            return 0x1
        if c < ds and wait_apply:
            return 0x0
        if rd == 1:
            return 0x0
        return 0xF

    def _outputs(self):
        return {
            "HREADYOUT": self.hreadyout,
            "HRDATA": self._hrdata(),
            "sck": self.sck,
            "ce_n": self.ce_n,
            "dout": self._dout(),
            "douten": self._douten(),
        }

    # ------------------------------------------------------------ interface
    def eval(self, inp):
        if (inp["HRESETn"] & 1) == 0:
            self._reset()  # asynchronous reset takes effect immediately
        if not self.rst_seen:
            return {k: None for k in OUTPUTS}
        return self._outputs()

    def edge(self, inp):
        if (inp["HRESETn"] & 1) == 0:
            # Registers with a reset value keep it. W holds (acceptance flag
            # is 0) and the capture bytes hold (sck is 0).
            self._reset()
            return

        hsel = inp["HSEL"] & 1
        haddr = inp["HADDR"] & M32
        htrans = inp["HTRANS"] & 3
        hwrite = inp["HWRITE"] & 1
        hsize = inp["HSIZE"] & 7
        hwdata = inp["HWDATA"] & M32
        hready = inp["HREADY"] & 1
        din = inp["din"] & 0xF

        accepted = 1 if (((htrans >> 1) & 1) and hsel and hready) else 0

        if not self.rst_seen:
            # Before the first reset only the acceptance flag (a function of
            # inputs) and W (loaded when the flag is 1) can become known; all
            # other state is overwritten by the first reset.
            if self.acc is None:
                if self.W is not None and self.W != hwdata:
                    self.W = None
            elif self.acc == 1:
                self.W = hwdata
            self.acc = accepted
            return

        # ---- combinational values of the cycle this edge ends
        end = self._end()
        launch = self._launch()
        a23 = (self.haddr_c >> 23) & 1
        ht1 = (self.htrans_c >> 1) & 1

        # ---- AHB-Lite slave
        if hready:
            n_hsel, n_haddr, n_hwrite, n_htrans = hsel, haddr, hwrite, htrans
        else:
            n_hsel, n_haddr, n_hwrite, n_htrans = (
                self.hsel_c, self.haddr_c, self.hwrite_c, self.htrans_c)

        if ((htrans >> 1) & 1) and self.hreadyout == 1:
            n_hsize = hsize
        else:
            n_hsize = self.hsize_c

        n_acc = accepted

        if accepted:
            n_dacc = 0 if (haddr >> 23) & 1 else 1
        else:
            n_dacc = self.dacc

        n_W = hwdata if self.acc == 1 else self.W

        if ht1:
            n_rd = 0 if self.hwrite_c == 1 else 1
        else:
            n_rd = self.rd

        if self.sstate == IDLE:
            n_sstate = WAITING if launch else IDLE
            n_hro = 0 if (self.acc == 1 or accepted) else 1
        else:
            done = 1 if (end and a23 == 0) else 0
            n_sstate = IDLE if done else WAITING
            n_hro = 1 if done else 0

        # ---- configuration registers
        n_rd_cmd, n_wr_cmd = self.rd_cmd, self.wr_cmd
        n_eqpi, n_xqpi = self.eqpi_cmd, self.xqpi_cmd
        n_ws, n_mode = self.wait_states, self.mode
        n_eq, n_xq = self.enter_qpi, self.exit_qpi
        if a23 and self.hwrite_c == 1 and self.hsel_c == 1 and ht1:
            sel = self.haddr_c
            if (sel >> 8) & 1:
                n_rd_cmd = hwdata & 0xFF
            if (sel >> 9) & 1:
                n_wr_cmd = hwdata & 0xFF
            if (sel >> 10) & 1:
                n_eqpi = hwdata & 0xFF
            if (sel >> 11) & 1:
                n_xqpi = hwdata & 0xFF
            if (sel >> 12) & 1:
                n_ws = hwdata & 0xF
            if (sel >> 13) & 1:
                n_mode = hwdata & 0x3
            if (sel >> 14) & 1:
                n_eq = hwdata & 1
            if (sel >> 15) & 1:
                n_xq = hwdata & 1

        # ---- serial engine
        if self.estate == IDLE:
            n_estate = BUSY if launch else IDLE
        else:
            n_estate = IDLE if end else BUSY

        if end:
            n_sck = 0
        elif self.ce_n == 0:
            n_sck = 1 - self.sck
        else:
            n_sck = self.sck

        if end:
            n_ce = 1
        elif self.estate == BUSY:
            n_ce = 0
        else:
            n_ce = 1

        if self.sck == 1 and not end:
            n_cnt = (self.cnt + 1) & 0xFF
        elif self.estate == IDLE:
            n_cnt = 0
        else:
            n_cnt = self.cnt

        # ---- capture bytes
        n_cap_v = list(self.cap_v)
        n_cap_m = list(self.cap_m)
        if self.sck == 1:
            ds = self._data_start()
            ec = self._end_count()
            c = self.cnt
            if ds <= c <= ec:
                quad = self._quad()
                i = ((c - ds) & 0xFF) >> (1 if quad else 3)
                if i <= 3:
                    if quad:
                        n_cap_v[i] = ((self.cap_v[i] << 4) | din) & 0xFF
                        n_cap_m[i] = ((self.cap_m[i] << 4) | 0xF) & 0xFF
                    else:
                        n_cap_v[i] = ((self.cap_v[i] << 1) | ((din >> 1) & 1)) & 0xFF
                        n_cap_m[i] = ((self.cap_m[i] << 1) | 1) & 0xFF

        # ---- commit
        self.hsel_c, self.haddr_c, self.hwrite_c, self.htrans_c = (
            n_hsel, n_haddr, n_hwrite, n_htrans)
        self.hsize_c = n_hsize
        self.acc = n_acc
        self.dacc = n_dacc
        self.W = n_W
        self.rd = n_rd
        self.sstate = n_sstate
        self.hreadyout = n_hro
        self.rd_cmd, self.wr_cmd = n_rd_cmd, n_wr_cmd
        self.eqpi_cmd, self.xqpi_cmd = n_eqpi, n_xqpi
        self.wait_states, self.mode = n_ws, n_mode
        self.enter_qpi, self.exit_qpi = n_eq, n_xq
        self.estate = n_estate
        self.sck = n_sck
        self.ce_n = n_ce
        self.cnt = n_cnt
        self.cap_v = n_cap_v
        self.cap_m = n_cap_m
