"""Cycle model of EF_PSRAM_CTRL_AHBL, derived only from spec.md.

Interface (MODEL_INTERFACE.md):
  eval(inp) -> dict of outputs for the current cycle (applies async reset first)
  edge(inp) -> update state at the rising HCLK edge that ends the cycle

Every edge rule uses the values of the cycle the edge ends (current state + inp),
so edge() computes all next values from the current state before committing.

Unknown tracking:
  * Before the first reset every register is unknown; all outputs are None.
  * Registers with a reset value are always known after the first reset.
  * The write data register W and the four capture bytes have no reset; they are
    tracked as (value, known-mask) pairs, bit by bit. An output that depends on any
    unknown bit is reported as None.
"""

MASK32 = 0xFFFFFFFF

_OUTPUTS = ("HREADYOUT", "HRDATA", "sck", "ce_n", "dout", "douten")

_WIDTHS = {
    "HRESETn": 1,
    "HSEL": 1,
    "HADDR": 32,
    "HTRANS": 2,
    "HWRITE": 1,
    "HSIZE": 3,
    "HWDATA": 32,
    "HREADY": 1,
    "din": 4,
}


def _merge(v1, m1, v2, m2):
    """Merge two possible values (value, known-mask): a bit stays known only if
    it is known in both and equal."""
    m = m1 & m2 & ~(v1 ^ v2)
    return v1 & m, m


class Model:
    def __init__(self):
        self.was_reset = False
        # ---- registers with a reset value (None = unknown, before first reset) ----
        # AHB-Lite slave
        self.cap_hsel = None
        self.cap_haddr = None
        self.cap_hwrite = None
        self.cap_htrans = None
        self.cap_hsize = None
        self.acc = None        # acceptance flag
        self.dacc = None       # data-access flag
        self.rd = None         # read flag (1 = read, 0 = write)
        self.sstate = None     # slave state: 0 = idle, 1 = waiting
        self.hreadyout = None
        # configuration registers
        self.rd_cmd = None
        self.wr_cmd = None
        self.eqpi_cmd = None
        self.xqpi_cmd = None
        self.wait_states = None
        self.mode = None
        self.enter_qpi = None
        self.exit_qpi = None
        # serial engine
        self.estate = None     # engine state: 0 = idle, 1 = busy
        self.sck = None
        self.ce_n = None
        self.cnt = None        # step counter, 8 bits
        # ---- registers without reset: (value, known mask) ----
        self.w_val = 0
        self.w_mask = 0
        self.c_val = [0, 0, 0, 0]
        self.c_mask = [0, 0, 0, 0]

    # ------------------------------------------------------------------ reset
    def _reset(self):
        """Asynchronous reset: every register with a reset value takes it.
        W and the capture bytes have no reset and are left untouched."""
        self.cap_hsel = 0
        self.cap_haddr = 0
        self.cap_hwrite = 0
        self.cap_htrans = 0
        self.cap_hsize = 0
        self.acc = 0
        self.dacc = 0
        self.rd = 0
        self.sstate = 0
        self.hreadyout = 1
        self.rd_cmd = 0x03
        self.wr_cmd = 0x02
        self.eqpi_cmd = 0x35
        self.xqpi_cmd = 0xF5
        self.wait_states = 0
        self.mode = 0
        self.enter_qpi = 0
        self.exit_qpi = 0
        self.estate = 0
        self.sck = 0
        self.ce_n = 1
        self.cnt = 0
        self.was_reset = True

    # ----------------------------------------------------------------- inputs
    @staticmethod
    def _in(inp):
        x = {}
        for name, w in _WIDTHS.items():
            v = inp.get(name, 0)
            x[name] = (int(v) if v is not None else 0) & ((1 << w) - 1)
        return x

    @staticmethod
    def _accepted(x):
        # address phase accepted: HTRANS[1] = 1, HSEL = 1, HREADY = 1
        return ((x["HTRANS"] >> 1) & 1) == 1 and x["HSEL"] == 1 and x["HREADY"] == 1

    # ---------------------------------------------------------- combinational
    def _comb(self):
        size = self.cap_hsize
        if size == 0:
            length = 1
        elif size == 1:
            length = 2
        else:  # 2 gives 4, 3..7 give 4
            length = 4
        qspi = self.mode & 1
        qpi = (self.mode >> 1) & 1
        quad = 1 if (qspi or qpi) else 0
        short = 1 if (self.enter_qpi or self.exit_qpi) else 0
        if self.enter_qpi:
            cmd = self.eqpi_cmd
        elif self.exit_qpi:
            cmd = self.xqpi_cmd
        elif self.rd:
            cmd = self.rd_cmd
        else:
            cmd = self.wr_cmd
        # 8-bit counts
        ws = ((2 if qpi else 8) + (6 if quad else 24)) & 0xFF
        ds = (ws + (self.wait_states if self.rd == 1 else 0)) & 0xFF
        if short:
            end = 8
        else:
            end = (ds + (2 if quad else 8) * length) & 0xFF
        endc = self.cnt == end
        launch = self.acc == 1 and self.sstate == 0 and self.dacc == 1
        maddr = self.cap_haddr & 0x7FFFFF  # {0, captured address [22:0]}
        od, odm = self._outgoing()
        return {
            "length": length,
            "qspi": qspi,
            "qpi": qpi,
            "quad": quad,
            "short": short,
            "cmd": cmd,
            "ws": ws,
            "ds": ds,
            "end": end,
            "endc": endc,
            "launch": launch,
            "maddr": maddr,
            "od": od,
            "odm": odm,
        }

    def _outgoing(self):
        """Outgoing data (value, known mask) from the byte-lane table."""
        size = self.cap_hsize
        a = self.cap_haddr & 3
        W, M = self.w_val, self.w_mask
        if size == 2:
            return W & MASK32, M & MASK32
        if size == 1:
            sh = 16 if (a & 2) else 0
            return (W >> sh) & 0xFFFF, ((M >> sh) & 0xFFFF) | 0xFFFF0000
        sh = 8 * a if size == 0 else 24  # size 3..7 -> W[31:24]
        return (W >> sh) & 0xFF, ((M >> sh) & 0xFF) | 0xFFFFFF00

    def _hrdata(self):
        """HRDATA from the byte-lane table; None if any bit it uses is unknown."""
        size = self.cap_hsize
        a = self.cap_haddr & 3
        C = (self.c_val[3] << 24) | (self.c_val[2] << 16) | (self.c_val[1] << 8) | self.c_val[0]
        M = (self.c_mask[3] << 24) | (self.c_mask[2] << 16) | (self.c_mask[1] << 8) | self.c_mask[0]
        if size == 2:
            v, m = C, M
        elif size == 1:
            sh = 16 if (a & 2) else 0
            v = (C & 0xFFFF) << sh
            m = ((M & 0xFFFF) << sh) | (~(0xFFFF << sh) & MASK32)
        else:
            sh = 8 * a if size == 0 else 24  # size 3..7 -> {C[7:0], 24'b0}
            v = (C & 0xFF) << sh
            m = ((M & 0xFF) << sh) | (~(0xFF << sh) & MASK32)
        if (m & MASK32) != MASK32:
            return None
        return v & MASK32

    @staticmethod
    def _data_nibble(od, odm, idx):
        # order [7:4], [3:0], [15:12], [11:8], [23:20], [19:16], [31:28], [27:24]
        sh = 8 * (idx // 2) + (4 if idx % 2 == 0 else 0)
        if ((odm >> sh) & 0xF) != 0xF:
            return None
        return (od >> sh) & 0xF

    def _dout(self, k):
        c = self.cnt
        cmd = k["cmd"]
        maddr = k["maddr"]
        od, odm = k["od"], k["odm"]
        if (self.mode >> 1) & 1:  # QPI (MODE bit 1 = 1, whatever bit 0 is)
            if c == 0:
                return (cmd >> 4) & 0xF
            if c == 1:
                return cmd & 0xF
            if 2 <= c <= 7:
                return (maddr >> (4 * (7 - c))) & 0xF
            if 8 <= c <= 15:
                return self._data_nibble(od, odm, c - 8)
            return 0
        if self.mode == 1:  # QSPI
            if c <= 7:
                return (cmd >> (7 - c)) & 1
            if c <= 13:
                return (maddr >> (4 * (13 - c))) & 0xF
            if c <= 21:
                return self._data_nibble(od, odm, c - 14)
            return 0
        # SPI (MODE = 0): dout[3:1] = 0
        if c <= 7:
            return (cmd >> (7 - c)) & 1
        if c <= 31:
            return (maddr >> (31 - c)) & 1
        if c <= 39:
            kk = 39 - c
        elif c <= 47:
            kk = 55 - c
        elif c <= 55:
            kk = 71 - c
        elif c <= 63:
            kk = 87 - c
        else:
            kk = 0
        if not (odm >> kk) & 1:
            return None
        return (od >> kk) & 1

    def _douten(self, k):
        c = self.cnt
        wait_apply = self.wait_states != 0 and self.rd == 1
        if (self.mode >> 1) & 1:  # QPI
            if c < 8:
                return 0xF
            if c < k["ds"] and wait_apply:
                return 0x0
            if self.rd == 1:
                return 0x0
            return 0xF
        if self.mode == 1:  # QSPI
            if c < 8:
                return 0x1
            if c < 14:
                return 0xF
            if c < k["ds"] and wait_apply:
                return 0x0
            if self.rd == 1:
                return 0x0
            return 0xF
        return 0x1  # SPI

    # -------------------------------------------------------------------- eval
    def eval(self, inp):
        x = self._in(inp)
        if x["HRESETn"] == 0:
            # asynchronous: registers take their reset values immediately
            self._reset()
        if not self.was_reset:
            return {name: None for name in _OUTPUTS}
        k = self._comb()
        return {
            "HREADYOUT": self.hreadyout,
            "HRDATA": self._hrdata(),
            "sck": self.sck,
            "ce_n": self.ce_n,
            "dout": self._dout(k),
            "douten": self._douten(k),
        }

    # -------------------------------------------------------------------- edge
    def edge(self, inp):
        x = self._in(inp)
        if x["HRESETn"] == 0:
            # Registers with a reset value keep it. W loads only when the
            # acceptance flag is 1 (it is 0 in reset) and the capture bytes shift
            # only when sck is 1 (it is 0 in reset), so both hold.
            self._reset()
            return
        if not self.was_reset:
            self._edge_pre_reset(x)
            return
        self._edge_normal(x)

    def _edge_pre_reset(self, x):
        """Before the first reset only the acceptance flag (a function of the
        inputs alone) and the write data register can become known; every
        other register with a reset value is overwritten by the reset, and the
        capture bytes cannot become known while sck is unknown."""
        if self.acc is None:
            self.w_val, self.w_mask = _merge(self.w_val, self.w_mask, x["HWDATA"], MASK32)
        elif self.acc == 1:
            self.w_val, self.w_mask = x["HWDATA"], MASK32
        self.acc = 1 if self._accepted(x) else 0

    def _edge_normal(self, x):
        k = self._comb()
        accepted = self._accepted(x)
        endc = k["endc"]
        launch = k["launch"]
        a23 = (self.cap_haddr >> 23) & 1
        htrans1 = (x["HTRANS"] >> 1) & 1
        cap_htrans1 = (self.cap_htrans >> 1) & 1

        # ---- AHB-Lite slave ----
        if x["HREADY"] == 1:
            n_hsel, n_haddr = x["HSEL"], x["HADDR"]
            n_hwrite, n_htrans = x["HWRITE"], x["HTRANS"]
        else:
            n_hsel, n_haddr = self.cap_hsel, self.cap_haddr
            n_hwrite, n_htrans = self.cap_hwrite, self.cap_htrans

        if htrans1 == 1 and self.hreadyout == 1:
            n_hsize = x["HSIZE"]
        else:
            n_hsize = self.cap_hsize

        n_acc = 1 if accepted else 0

        if accepted:
            n_dacc = 0 if (x["HADDR"] >> 23) & 1 else 1
        else:
            n_dacc = self.dacc

        if self.acc == 1:
            n_wv, n_wm = x["HWDATA"], MASK32
        else:
            n_wv, n_wm = self.w_val, self.w_mask

        if cap_htrans1 == 1:
            n_rd = 1 if self.cap_hwrite == 0 else 0
        else:
            n_rd = self.rd

        done = endc and a23 == 0
        if self.sstate == 0:
            n_sstate = 1 if launch else 0
            n_hro = 0 if (self.acc == 1 or accepted) else 1
        else:
            n_sstate = 0 if done else 1
            n_hro = 1 if done else 0

        # ---- configuration registers ----
        n_rd_cmd, n_wr_cmd = self.rd_cmd, self.wr_cmd
        n_eqpi, n_xqpi = self.eqpi_cmd, self.xqpi_cmd
        n_wait, n_mode = self.wait_states, self.mode
        n_enter, n_exit = self.enter_qpi, self.exit_qpi
        if a23 == 1 and self.cap_hwrite == 1 and self.cap_hsel == 1 and cap_htrans1 == 1:
            A = self.cap_haddr
            D = x["HWDATA"]
            if (A >> 8) & 1:
                n_rd_cmd = D & 0xFF
            if (A >> 9) & 1:
                n_wr_cmd = D & 0xFF
            if (A >> 10) & 1:
                n_eqpi = D & 0xFF
            if (A >> 11) & 1:
                n_xqpi = D & 0xFF
            if (A >> 12) & 1:
                n_wait = D & 0xF
            if (A >> 13) & 1:
                n_mode = D & 0x3
            if (A >> 14) & 1:
                n_enter = D & 0x1
            if (A >> 15) & 1:
                n_exit = D & 0x1

        # ---- serial engine ----
        if self.estate == 0:
            n_estate = 1 if launch else 0
        else:
            n_estate = 0 if endc else 1

        if endc:
            n_sck = 0
        elif self.ce_n == 0:
            n_sck = self.sck ^ 1
        else:
            n_sck = self.sck

        if endc:
            n_ce_n = 1
        else:
            n_ce_n = 0 if self.estate == 1 else 1

        if self.sck == 1 and not endc:
            n_cnt = (self.cnt + 1) & 0xFF
        elif self.estate == 0:
            n_cnt = 0
        else:
            n_cnt = self.cnt

        # ---- capture bytes ----
        n_cv = list(self.c_val)
        n_cm = list(self.c_mask)
        if self.sck == 1 and k["ds"] <= self.cnt <= k["end"]:
            diff = (self.cnt - k["ds"]) & 0xFF
            i = diff >> (1 if k["quad"] else 3)
            if i <= 3:
                if k["quad"]:
                    n_cv[i] = ((self.c_val[i] << 4) | (x["din"] & 0xF)) & 0xFF
                    n_cm[i] = ((self.c_mask[i] << 4) | 0xF) & 0xFF
                else:
                    n_cv[i] = ((self.c_val[i] << 1) | ((x["din"] >> 1) & 1)) & 0xFF
                    n_cm[i] = ((self.c_mask[i] << 1) | 0x1) & 0xFF

        # ---- commit ----
        self.cap_hsel, self.cap_haddr = n_hsel, n_haddr
        self.cap_hwrite, self.cap_htrans = n_hwrite, n_htrans
        self.cap_hsize = n_hsize
        self.acc = n_acc
        self.dacc = n_dacc
        self.w_val, self.w_mask = n_wv & MASK32, n_wm & MASK32
        self.rd = n_rd
        self.sstate = n_sstate
        self.hreadyout = n_hro
        self.rd_cmd, self.wr_cmd = n_rd_cmd, n_wr_cmd
        self.eqpi_cmd, self.xqpi_cmd = n_eqpi, n_xqpi
        self.wait_states, self.mode = n_wait, n_mode
        self.enter_qpi, self.exit_qpi = n_enter, n_exit
        self.estate = n_estate
        self.sck = n_sck
        self.ce_n = n_ce_n
        self.cnt = n_cnt
        self.c_val = n_cv
        self.c_mask = n_cm
