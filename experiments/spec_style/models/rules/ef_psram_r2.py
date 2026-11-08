"""Cycle model of EF_PSRAM_CTRL_AHBL, derived only from spec.md.

Interface (MODEL_INTERFACE.md):
  eval(inp) -> dict of outputs for the current cycle (applies async reset first)
  edge(inp) -> state update at the rising HCLK edge, using pre-edge values

Unknown state:
  * Before the first reset every register is unknown (None) and every output is None.
  * The write data register W has no reset: None until it is loaded.
  * The four capture bytes have no reset: each is tracked as (value, known_mask),
    so partially shifted bytes are known only in the bits that were shifted in.
  * An output that depends on any unknown bit is reported as None.
"""

M32 = 0xFFFFFFFF
OUTPUTS = ('HREADYOUT', 'HRDATA', 'sck', 'ce_n', 'dout', 'douten')

# Registers that have a reset value: name -> reset value.
RESET_VALUES = (
    ('cap_hsel', 0),      # captured HSEL (1 bit)
    ('cap_addr', 0),      # captured HADDR (32 bits)
    ('cap_hwrite', 0),    # captured HWRITE (1 bit)
    ('cap_htrans', 0),    # captured HTRANS (2 bits)
    ('cap_size', 0),      # captured HSIZE (3 bits)
    ('acc', 0),           # acceptance flag
    ('dacc', 0),          # data-access flag
    ('rd', 0),            # read flag (1 = read)
    ('slave_wait', 0),    # slave state: 0 = idle, 1 = waiting
    ('hready_out', 1),    # HREADYOUT register
    ('rd_cmd', 0x03),     # RD_CMD (8)
    ('wr_cmd', 0x02),     # WR_CMD (8)
    ('eqpi_cmd', 0x35),   # EQPI_CMD (8)
    ('xqpi_cmd', 0xF5),   # XQPI_CMD (8)
    ('wait_states', 0),   # WAIT_STATES (4)
    ('mode', 0),          # MODE (2): bit0 QSPI, bit1 QPI
    ('enter_qpi', 0),     # ENTER_QPI (1)
    ('exit_qpi', 0),      # EXIT_QPI (1)
    ('eng_busy', 0),      # engine state: 0 = idle, 1 = busy
    ('sck', 0),           # sck register
    ('ce_n', 1),          # ce_n register
    ('cnt', 0),           # step counter (8 bits)
)

# Configuration registers: (attribute, select bit of captured address, width).
CFG_REGS = (
    ('rd_cmd', 8, 8),
    ('wr_cmd', 9, 8),
    ('eqpi_cmd', 10, 8),
    ('xqpi_cmd', 11, 8),
    ('wait_states', 12, 4),
    ('mode', 13, 2),
    ('enter_qpi', 14, 1),
    ('exit_qpi', 15, 1),
)

# Nibble order of the outgoing data in QSPI/QPI: [7:4],[3:0],[15:12],[11:8],
# [23:20],[19:16],[31:28],[27:24] -> right-shift amounts.
DATA_NIB_SHIFTS = (4, 0, 12, 8, 20, 16, 28, 24)
# Memory address nibbles [23:20] .. [3:0] -> right-shift amounts.
ADDR_NIB_SHIFTS = (20, 16, 12, 8, 4, 0)


class Model:
    def __init__(self):
        self.known = False  # becomes True at the first reset
        for name, _ in RESET_VALUES:
            setattr(self, name, None)
        self.W = None  # write data register, no reset
        # capture bytes 0..3, no reset: (value, known_mask), mask bit 1 = known
        self.C = [(0, 0), (0, 0), (0, 0), (0, 0)]

    # ------------------------------------------------------------------ reset
    def _reset(self):
        self.known = True
        for name, val in RESET_VALUES:
            setattr(self, name, val)
        # W and the capture bytes have no reset: they keep their values.

    # ------------------------------------------------------- combinational
    def _qpi(self):
        return (self.mode >> 1) & 1

    def _quad(self):
        return 1 if (self.mode & 3) != 0 else 0

    def _short(self):
        return 1 if (self.enter_qpi or self.exit_qpi) else 0

    def _cmd_byte(self):
        if self.enter_qpi:
            return self.eqpi_cmd
        if self.exit_qpi:
            return self.xqpi_cmd
        if self.rd:
            return self.rd_cmd
        return self.wr_cmd

    def _length(self):
        s = self.cap_size
        if s == 0:
            return 1
        if s == 1:
            return 2
        return 4  # 2 and 3..7

    def _mem_addr(self):
        return self.cap_addr & 0x7FFFFF  # {0, captured address[22:0]}

    def _wait_start(self):
        return ((2 if self._qpi() else 8) + (6 if self._quad() else 24)) & 0xFF

    def _data_start(self):
        return (self._wait_start() + (self.wait_states if self.rd else 0)) & 0xFF

    def _end_count(self):
        if self._short():
            return 8
        return (self._data_start() + (2 if self._quad() else 8) * self._length()) & 0xFF

    def _end_cond(self):
        return self.cnt == self._end_count()

    def _launch(self):
        return self.acc == 1 and self.slave_wait == 0 and self.dacc == 1

    def _outgoing(self):
        """Outgoing data as (value, known_mask)."""
        if self.W is None:
            wv, wm = 0, 0
        else:
            wv, wm = self.W & M32, M32
        sz = self.cap_size
        a = self.cap_addr & 3
        if sz == 2:
            return wv, wm
        if sz == 1:
            sh = 16 if (a & 2) else 0
            return (wv >> sh) & 0xFFFF, ((wm >> sh) & 0xFFFF) | 0xFFFF0000
        if sz == 0:
            sh = 8 * a
            return (wv >> sh) & 0xFF, ((wm >> sh) & 0xFF) | 0xFFFFFF00
        # 3..7
        return (wv >> 24) & 0xFF, ((wm >> 24) & 0xFF) | 0xFFFFFF00

    def _capture_word(self):
        v = 0
        m = 0
        for i in range(4):
            bv, bm = self.C[i]
            v |= (bv & bm & 0xFF) << (8 * i)
            m |= (bm & 0xFF) << (8 * i)
        return v, m

    def _hrdata(self):
        cv, cm = self._capture_word()
        sz = self.cap_size
        a = self.cap_addr & 3
        if sz == 2:
            v, m = cv, cm
        elif sz == 1:
            if a & 2:
                v = (cv & 0xFFFF) << 16
                m = ((cm & 0xFFFF) << 16) | 0x0000FFFF
            else:
                v = cv & 0xFFFF
                m = (cm & 0xFFFF) | 0xFFFF0000
        elif sz == 0:
            sh = 8 * a
            v = (cv & 0xFF) << sh
            m = ((cm & 0xFF) << sh) | (M32 & ~(0xFF << sh))
        else:  # 3..7
            v = (cv & 0xFF) << 24
            m = ((cm & 0xFF) << 24) | 0x00FFFFFF
        if (m & M32) != M32:
            return None
        return v & M32

    def _dout(self):
        c = self.cnt
        cmd = self._cmd_byte()
        maddr = self._mem_addr()
        mode = self.mode & 3
        if mode & 2:  # QPI rules (whatever bit 0 is)
            if c == 0:
                return (cmd >> 4) & 0xF
            if c == 1:
                return cmd & 0xF
            if 2 <= c <= 7:
                return (maddr >> ADDR_NIB_SHIFTS[c - 2]) & 0xF
            if 8 <= c <= 15:
                ov, om = self._outgoing()
                sh = DATA_NIB_SHIFTS[c - 8]
                if ((om >> sh) & 0xF) != 0xF:
                    return None
                return (ov >> sh) & 0xF
            return 0
        if mode == 1:  # QSPI rules
            if c <= 7:
                return (cmd >> (7 - c)) & 1
            if 8 <= c <= 13:
                return (maddr >> ADDR_NIB_SHIFTS[c - 8]) & 0xF
            if 14 <= c <= 21:
                ov, om = self._outgoing()
                sh = DATA_NIB_SHIFTS[c - 14]
                if ((om >> sh) & 0xF) != 0xF:
                    return None
                return (ov >> sh) & 0xF
            return 0
        # SPI rules (MODE = 0): dout[3:1] = 0
        if c <= 7:
            return (cmd >> (7 - c)) & 1
        if c <= 31:
            return (maddr >> (31 - c)) & 1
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
        ov, om = self._outgoing()
        if ((om >> k) & 1) == 0:
            return None
        return (ov >> k) & 1

    def _douten(self):
        c = self.cnt
        mode = self.mode & 3
        ds = self._data_start()
        wait_apply = (self.wait_states != 0) and (self.rd == 1)
        if mode & 2:  # QPI
            if c < 8:
                return 0b1111
            if c < ds and wait_apply:
                return 0b0000
            if self.rd == 1:
                return 0b0000
            return 0b1111
        if mode == 1:  # QSPI
            if c < 8:
                return 0b0001
            if c < 14:
                return 0b1111
            if c < ds and wait_apply:
                return 0b0000
            if self.rd == 1:
                return 0b0000
            return 0b1111
        return 0b0001  # SPI

    # ------------------------------------------------------------- interface
    def eval(self, inp):
        if (inp['HRESETn'] & 1) == 0:
            self._reset()  # asynchronous reset: takes effect immediately
        if not self.known:
            return {k: None for k in OUTPUTS}
        return {
            'HREADYOUT': self.hready_out,
            'HRDATA': self._hrdata(),
            'sck': self.sck,
            'ce_n': self.ce_n,
            'dout': self._dout(),
            'douten': self._douten(),
        }

    def edge(self, inp):
        if (inp['HRESETn'] & 1) == 0:
            # Registers with a reset value stay at it. W holds (acceptance flag
            # is 0) and the capture bytes hold (sck is 0).
            self._reset()
            return
        if not self.known:
            return  # nothing is known before the first reset

        hsel = inp['HSEL'] & 1
        haddr = inp['HADDR'] & M32
        htrans = inp['HTRANS'] & 3
        hwrite = inp['HWRITE'] & 1
        hsize = inp['HSIZE'] & 7
        hwdata = inp['HWDATA'] & M32
        hready = inp['HREADY'] & 1
        din = inp['din'] & 0xF

        # ---- pre-edge combinational values
        htrans1 = (htrans >> 1) & 1
        accepted = 1 if (htrans1 and hsel and hready) else 0
        end_cond = self._end_cond()
        launch = self._launch()
        ds = self._data_start()
        ec = self._end_count()
        quad = self._quad()
        cap_a23 = (self.cap_addr >> 23) & 1
        cap_htrans1 = (self.cap_htrans >> 1) & 1
        slave_done = end_cond and cap_a23 == 0

        # ---- AHB-Lite slave
        if hready:
            n_cap_hsel, n_cap_addr = hsel, haddr
            n_cap_hwrite, n_cap_htrans = hwrite, htrans
        else:
            n_cap_hsel, n_cap_addr = self.cap_hsel, self.cap_addr
            n_cap_hwrite, n_cap_htrans = self.cap_hwrite, self.cap_htrans

        n_cap_size = hsize if (htrans1 and self.hready_out == 1) else self.cap_size
        n_acc = accepted
        n_dacc = (1 - ((haddr >> 23) & 1)) if accepted else self.dacc
        n_W = hwdata if self.acc == 1 else self.W
        n_rd = (1 - self.cap_hwrite) if cap_htrans1 else self.rd

        if self.slave_wait == 0:
            n_slave_wait = 1 if launch else 0
            n_hready_out = 0 if (self.acc == 1 or accepted) else 1
        else:
            n_slave_wait = 0 if slave_done else 1
            n_hready_out = 1 if slave_done else 0

        # ---- configuration registers (load low bits of the HWDATA input)
        cfg_new = {}
        cfg_we = (cap_a23 == 1 and self.cap_hwrite == 1 and self.cap_hsel == 1
                  and cap_htrans1 == 1)
        for name, sel, width in CFG_REGS:
            if cfg_we and ((self.cap_addr >> sel) & 1):
                cfg_new[name] = hwdata & ((1 << width) - 1)
            else:
                cfg_new[name] = getattr(self, name)

        # ---- serial engine
        if self.eng_busy == 0:
            n_busy = 1 if launch else 0
        else:
            n_busy = 0 if end_cond else 1

        if end_cond:
            n_sck = 0
        elif self.ce_n == 0:
            n_sck = 1 - self.sck
        else:
            n_sck = self.sck

        if end_cond:
            n_ce_n = 1
        else:
            n_ce_n = 0 if self.eng_busy == 1 else 1

        if self.sck == 1 and not end_cond:
            n_cnt = (self.cnt + 1) & 0xFF
        elif self.eng_busy == 0:
            n_cnt = 0
        else:
            n_cnt = self.cnt

        # ---- capture bytes (no reset)
        n_C = list(self.C)
        if self.sck == 1 and ds <= self.cnt <= ec:
            i = (self.cnt - ds) >> (1 if quad else 3)
            if i <= 3:
                bv, bm = self.C[i]
                if quad:
                    nv = ((bv & 0xF) << 4) | din
                    nm = ((bm & 0xF) << 4) | 0xF
                else:
                    nv = ((bv & 0x7F) << 1) | ((din >> 1) & 1)
                    nm = ((bm & 0x7F) << 1) | 1
                n_C[i] = (nv & nm & 0xFF, nm & 0xFF)

        # ---- commit (all updates used pre-edge values)
        self.cap_hsel, self.cap_addr = n_cap_hsel, n_cap_addr
        self.cap_hwrite, self.cap_htrans = n_cap_hwrite, n_cap_htrans
        self.cap_size = n_cap_size
        self.acc = n_acc
        self.dacc = n_dacc
        self.W = n_W
        self.rd = n_rd
        self.slave_wait = n_slave_wait
        self.hready_out = n_hready_out
        for name, val in cfg_new.items():
            setattr(self, name, val)
        self.eng_busy = n_busy
        self.sck = n_sck
        self.ce_n = n_ce_n
        self.cnt = n_cnt
        self.C = n_C
