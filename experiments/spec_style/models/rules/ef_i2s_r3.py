"""Cycle model of EF_I2S_APB (I2S microphone receiver, FIFO, voice-activity
detectors, APB slave), written only from spec.md.

Interface (MODEL_INTERFACE.md):
    m = Model()
    out = m.eval(inp)   # outputs of the current cycle; applies the async reset
    m.edge(inp)         # the rising PCLK edge that ends the cycle

All edge rules use the values of the cycle the edge ends (pre-edge values):
every next-state value below is computed from the current state and `inp`
before anything is assigned.
"""

MASK32 = 0xFFFFFFFF
DEADBEEF = 0xDEADBEEF

# Register offsets (PADDR[15:0]).
OFF_RXDATA = 0x0000
OFF_PR = 0x0004
OFF_AVGT = 0x0008
OFF_ZCRT = 0x000C
OFF_CTRL = 0x0010
OFF_CFG = 0x0014
OFF_RX_LEVEL = 0xFE00
OFF_RX_THRESHOLD = 0xFE04
OFF_RX_FLUSH = 0xFE08
OFF_IM = 0xFF00
OFF_MIS = 0xFF04
OFF_RIS = 0xFF08
OFF_IC = 0xFF0C
OFF_GCLK = 0xFF10

# Writable registers: offset -> (attribute, mask of the register width).
# RXDATA, RX_LEVEL, MIS and RIS are read-only, so writes to them are ignored.
WRITABLE = {
    OFF_PR: ('PR', 0xFF),
    OFF_AVGT: ('AVGT', MASK32),
    OFF_ZCRT: ('ZCRT', MASK32),
    OFF_CTRL: ('CTRL', 0xF),
    OFF_CFG: ('CFG', 0xFFF),
    OFF_RX_THRESHOLD: ('RX_THRESHOLD', 0xF),
    OFF_RX_FLUSH: ('RX_FLUSH', 0x1),
    OFF_IM: ('IM', 0x3F),
    OFF_IC: ('IC', 0x3F),
    OFF_GCLK: ('GCLK', 0x1),
}

OUTPUTS = ('PRDATA', 'PREADY', 'IRQ', 'sck', 'ws')


def _get(inp, name, mask):
    v = inp.get(name, 0)
    if v is None:
        v = 0
    return int(v) & mask


def _shl32(x, n):
    """Logical left shift of a 32-bit value; a shift by 32 or more gives 0."""
    return ((x & MASK32) << n) & MASK32 if n < 32 else 0


def _shr32(x, n):
    """Logical right shift of a 32-bit value; a shift by 32 or more gives 0."""
    return (x & MASK32) >> n if n < 32 else 0


def processed_value(S, sample_size, sign_extend):
    """value = (S >> (32 - SAMPLE_SIZE)) | sign,
    sign = SIGN_EXTEND ? ({32{S[31]}} << SAMPLE_SIZE) : 0.
    32 - SAMPLE_SIZE is an unsigned 32-bit number (mod 2^32)."""
    rsh = (32 - sample_size) & MASK32
    value = _shr32(S, rsh)
    if sign_extend:
        ones = MASK32 if (S >> 31) & 1 else 0
        sign = _shl32(ones, sample_size)
    else:
        sign = 0
    return (value | sign) & MASK32


def magnitude(value):
    """Processed value if bit 31 is 0, its bitwise inversion if bit 31 is 1."""
    return value if not (value >> 31) & 1 else (~value) & MASK32


class Model:
    def __init__(self):
        # Every register is unknown until the first reset.
        self.known = False
        # FIFO entries have no reset; None = never written (undefined value).
        self.fifo = [None] * 16

    # ------------------------------------------------------------------ reset
    def _reset(self):
        """Every register takes its reset value. FIFO entries are untouched."""
        self.known = True
        # APB registers
        self.PR = 0
        self.AVGT = 0
        self.ZCRT = 0
        self.CTRL = 0
        self.CFG = 0x201
        self.RX_THRESHOLD = 0
        self.RX_FLUSH = 0
        self.IM = 0
        self.RIS = 0
        self.IC = 0
        self.GCLK = 0
        # Input synchronizer
        self.sync1 = 0
        self.sync2 = 0          # synchronized data
        # Clock generator
        self.presc = 0          # 8-bit prescale counter
        self.sck = 0
        self.bitcnt = 0         # 5-bit bit counter
        self.ws = 1
        # Receiver
        self.prev_sck = 0
        self.prev_ws = 1
        self.ws_chg = 0
        self.dly_stage = 0
        self.dly_ws = 0
        self.prev_dly_ws = 0
        self.dly_ws_chg = 0
        self.shift = 0
        self.sample = 0
        self.started = 0
        self.ready = 0
        # FIFO control
        self.wptr = 0
        self.rptr = 0
        self.level = 0
        self.empty = 1
        self.full = 0
        # Average detector
        self.avg_cnt = 0        # 6-bit
        self.avg_sum = 0        # 32-bit
        # Zero-crossing detector
        self.zcr_cnt = 0        # 6-bit
        self.prev_sign = 0
        self.zcr_count = 0      # 32-bit

    # ---------------------------------------------------------- combinational
    def _comb(self, inp):
        """All combinational values of the current cycle."""
        c = {}
        psel = _get(inp, 'PSEL', 1)
        penable = _get(inp, 'PENABLE', 1)
        pwrite = _get(inp, 'PWRITE', 1)
        off = _get(inp, 'PADDR', MASK32) & 0xFFFF
        c['off'] = off
        c['wr'] = psel & penable & pwrite
        read_cycle = psel & penable & (1 - pwrite)
        c['rd_req'] = read_cycle if off == OFF_RXDATA else 0

        ctrl = self.CTRL
        cfg = self.CFG
        c['en'] = ctrl & 1
        c['fifo_en'] = (ctrl >> 1) & 1
        c['avg_en'] = (ctrl >> 2) & 1
        c['zcr_en'] = (ctrl >> 3) & 1
        channels = cfg & 3
        sign_ext = (cfg >> 2) & 1
        lj = (cfg >> 3) & 1
        sample_size = (cfg >> 4) & 0x3F
        c['avg_sel'] = (cfg >> 10) & 1
        c['zcr_sel'] = (cfg >> 11) & 1

        # Serial clock edges seen by the receiver.
        c['sck_rise'] = 1 if (self.sck == 1 and self.prev_sck == 0) else 0
        c['sck_fall'] = 1 if (self.sck == 0 and self.prev_sck == 1) else 0
        # Capture flag.
        c['capture'] = self.ws_chg if lj else self.dly_ws_chg

        # Sample processing: channel is left if LEFT_JUSTIFIED == NOT ws.
        is_left = 1 if lj == (1 - self.ws) else 0
        chan_sel = (channels >> 1) & 1 if is_left else channels & 1
        c['selected'] = self.ready & chan_sel     # sample cycle and selected
        value = processed_value(self.sample, sample_size, sign_ext)
        c['value'] = value
        wreq = c['selected'] & c['fifo_en']
        c['accepted'] = wreq & (1 - self.full)

        # Flags for RIS.
        level_above = 1 if (self.level > self.RX_THRESHOLD or self.full) else 0
        avg_field = (self.avg_sum >> 6) if c['avg_sel'] else (self.avg_sum >> 5)
        avg_flag = 1 if (c['avg_en'] and avg_field > self.AVGT) else 0
        zcr_flag = 1 if (c['zcr_en'] and self.zcr_count > self.ZCRT) else 0
        voice = avg_flag & zcr_flag
        c['cond'] = (self.empty
                     | (level_above << 1)
                     | (self.full << 2)
                     | (avg_flag << 3)
                     | (zcr_flag << 4)
                     | (voice << 5))
        return c

    def _prdata(self, off):
        if off == OFF_RXDATA:
            return self.fifo[self.rptr]     # None if never written
        if off == OFF_PR:
            return self.PR
        if off == OFF_AVGT:
            return self.AVGT
        if off == OFF_ZCRT:
            return self.ZCRT
        if off == OFF_CTRL:
            return self.CTRL
        if off == OFF_CFG:
            return self.CFG
        if off == OFF_RX_LEVEL:
            return self.level
        if off == OFF_RX_THRESHOLD:
            return self.RX_THRESHOLD
        if off == OFF_RX_FLUSH:
            return self.RX_FLUSH
        if off == OFF_IM:
            return self.IM
        if off == OFF_MIS:
            return self.RIS & self.IM
        if off == OFF_RIS:
            return self.RIS
        if off == OFF_GCLK:
            return self.GCLK
        # IC (write-only) and every offset not in the register table.
        return DEADBEEF

    # ------------------------------------------------------------------- eval
    def eval(self, inp):
        if _get(inp, 'PRESETn', 1) == 0:
            # Asynchronous reset: takes effect as soon as PRESETn is 0.
            self._reset()
        off = _get(inp, 'PADDR', MASK32) & 0xFFFF
        if not self.known:
            # Only the constant read value (IC / unmapped offsets) is known.
            known_const = off == OFF_IC or (off not in WRITABLE and off not in (
                OFF_RXDATA, OFF_RX_LEVEL, OFF_MIS, OFF_RIS))
            return {'PRDATA': DEADBEEF if known_const else None, 'PREADY': 1,
                    'IRQ': None, 'sck': None, 'ws': None}
        return {
            'PRDATA': self._prdata(off),
            'PREADY': 1,
            'IRQ': 1 if (self.RIS & self.IM) else 0,
            'sck': self.sck,
            'ws': self.ws,
        }

    # ------------------------------------------------------------------- edge
    def edge(self, inp):
        if _get(inp, 'PRESETn', 1) == 0:
            # Registers hold their reset values while PRESETn is 0. No FIFO
            # entry can be written: the ready flag is held at 0.
            self._reset()
            return
        if not self.known:
            # State unknown before the first reset; FIFO entries are all
            # unknown (None) already.
            return

        c = self._comb(inp)
        sdi = _get(inp, 'sdi', 1)
        pwdata = _get(inp, 'PWDATA', MASK32)

        # ---- input synchronizer
        n_sync1 = sdi
        n_sync2 = self.sync1

        # ---- clock generator (frozen when EN is 0)
        n_presc, n_sck, n_bitcnt, n_ws = self.presc, self.sck, self.bitcnt, self.ws
        if c['en']:
            if self.presc == 0:
                n_presc = self.PR
                n_sck = 1 - self.sck
                if self.sck == 1:
                    n_bitcnt = (self.bitcnt + 1) & 0x1F
                    if self.bitcnt == 0:
                        n_ws = 1 - self.ws
            else:
                n_presc = (self.presc - 1) & 0xFF

        # ---- receiver (whatever EN is)
        n_prev_sck = self.sck
        n_prev_ws = self.ws
        n_ws_chg = 1 if self.ws != self.prev_ws else 0
        if c['sck_fall']:
            n_dly_stage = self.ws
            n_dly_ws = self.dly_stage
        else:
            n_dly_stage = self.dly_stage
            n_dly_ws = self.dly_ws
        n_prev_dly_ws = self.dly_ws
        n_dly_ws_chg = 1 if self.dly_ws != self.prev_dly_ws else 0
        if c['sck_rise']:
            n_shift = ((self.shift << 1) | self.sync2) & MASK32
        else:
            n_shift = self.shift
        n_sample = self.shift if c['capture'] else self.sample
        n_started = 1 if (self.ws_chg or self.dly_ws_chg) else self.started
        n_ready = 1 if (c['capture'] and self.started) else 0

        # ---- FIFO
        fifo_write = c['accepted']
        fifo_wdata = c['value']
        fifo_waddr = self.wptr
        n_wptr, n_rptr, n_level = self.wptr, self.rptr, self.level
        n_empty, n_full = self.empty, self.full
        if self.RX_FLUSH:
            n_wptr, n_rptr, n_level = 0, 0, 0
            n_empty, n_full = 1, 0
        else:
            acc = c['accepted']
            rd = c['rd_req']
            if acc and rd:
                n_wptr = (self.wptr + 1) & 0xF
                n_rptr = (self.rptr + 1) & 0xF
            elif acc:
                n_wptr = (self.wptr + 1) & 0xF
                n_level = (self.level + 1) & 0xF
                n_empty = 0
                if ((self.wptr + 1) & 0xF) == self.rptr:
                    n_full = 1
            elif rd and not self.empty:
                n_rptr = (self.rptr + 1) & 0xF
                n_level = (self.level - 1) & 0xF
                n_full = 0
                if ((self.rptr + 1) & 0xF) == self.wptr:
                    n_empty = 1
            # read request with empty flag 1, or neither: nothing changes

        # ---- average and zero-crossing detectors
        n_avg_cnt, n_avg_sum = self.avg_cnt, self.avg_sum
        n_zcr_cnt, n_prev_sign, n_zcr_count = self.zcr_cnt, self.prev_sign, self.zcr_count
        if c['selected']:
            value = c['value']
            vsign = (value >> 31) & 1
            # average detector
            n_avg_cnt = (self.avg_cnt + 1) & 0x3F
            if c['avg_sel']:
                avg_zero = self.avg_cnt == 0
            else:
                avg_zero = (self.avg_cnt & 0x1F) == 0
            mag = magnitude(value)
            if avg_zero:
                n_avg_sum = mag
            elif c['avg_en']:
                n_avg_sum = (self.avg_sum + mag) & MASK32
            # zero-crossing detector
            n_zcr_cnt = (self.zcr_cnt + 1) & 0x3F
            n_prev_sign = vsign
            if c['zcr_sel']:
                zcr_zero = self.zcr_cnt == 0
            else:
                zcr_zero = (self.zcr_cnt & 0x1F) == 0
            if zcr_zero:
                n_zcr_count = 0
            elif c['zcr_en']:
                n_zcr_count = (self.zcr_count + (self.prev_sign ^ vsign)) & MASK32

        # ---- interrupts
        n_RIS = (self.RIS | c['cond']) & ~self.IC & 0x3F

        # ---- APB writes (RX_FLUSH and IC become 0 unless written)
        n_regs = {
            'PR': self.PR, 'AVGT': self.AVGT, 'ZCRT': self.ZCRT,
            'CTRL': self.CTRL, 'CFG': self.CFG,
            'RX_THRESHOLD': self.RX_THRESHOLD, 'RX_FLUSH': 0,
            'IM': self.IM, 'IC': 0, 'GCLK': self.GCLK,
        }
        if c['wr'] and c['off'] in WRITABLE:
            name, mask = WRITABLE[c['off']]
            n_regs[name] = pwdata & mask

        # ---------------------------------------------------- commit
        if fifo_write:
            self.fifo[fifo_waddr] = fifo_wdata

        self.sync1, self.sync2 = n_sync1, n_sync2
        self.presc, self.sck, self.bitcnt, self.ws = n_presc, n_sck, n_bitcnt, n_ws
        self.prev_sck = n_prev_sck
        self.prev_ws = n_prev_ws
        self.ws_chg = n_ws_chg
        self.dly_stage, self.dly_ws = n_dly_stage, n_dly_ws
        self.prev_dly_ws = n_prev_dly_ws
        self.dly_ws_chg = n_dly_ws_chg
        self.shift = n_shift
        self.sample = n_sample
        self.started = n_started
        self.ready = n_ready
        self.wptr, self.rptr, self.level = n_wptr, n_rptr, n_level
        self.empty, self.full = n_empty, n_full
        self.avg_cnt, self.avg_sum = n_avg_cnt, n_avg_sum
        self.zcr_cnt, self.prev_sign, self.zcr_count = n_zcr_cnt, n_prev_sign, n_zcr_count
        self.RIS = n_RIS
        for name, val in n_regs.items():
            setattr(self, name, val)
