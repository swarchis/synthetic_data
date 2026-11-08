"""Cycle model of EF_I2S_APB (I2S microphone receiver, FIFO, VAD, APB slave).

Derived only from spec.md, following MODEL_INTERFACE.md:
  eval(inp)  -> outputs of the current cycle (applies the asynchronous reset first)
  edge(inp)  -> state update at the rising PCLK edge that ends the cycle

Every edge rule uses the values of the cycle the edge ends (pre-edge values).
Everything with a reset value is a register; everything else (except the FIFO
entries) is combinational from the cycle's registers, FIFO entries and inputs.
"""

MASK32 = 0xFFFFFFFF
DEADBEEF = 0xDEADBEEF

# APB offsets (PADDR[15:0])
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

# Writable registers: offset -> (state name, width mask).
# RXDATA, RX_LEVEL, MIS, RIS are read-only: writes to them are ignored.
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

# Every register and its reset value.
RESET_VALUES = {
    # APB registers
    'PR': 0, 'AVGT': 0, 'ZCRT': 0, 'CTRL': 0, 'CFG': 0x201,
    'RX_THRESHOLD': 0, 'RX_FLUSH': 0, 'IM': 0, 'RIS': 0, 'IC': 0, 'GCLK': 0,
    # input synchronizer (sync2 = synchronized data)
    'sync1': 0, 'sync2': 0,
    # clock generator
    'presc': 0, 'sck': 0, 'bitcnt': 0, 'ws': 1,
    # receiver
    'prev_sck': 0, 'prev_ws': 1, 'ws_chg': 0,
    'dly': 0, 'dws': 0, 'prev_dws': 0, 'dws_chg': 0,
    'shift': 0, 'sample': 0, 'started': 0, 'ready': 0,
    # FIFO control (entries have no reset)
    'wp': 0, 'rp': 0, 'level': 0, 'empty': 1, 'full': 0,
    # average detector
    'avg_cnt': 0, 'avg_sum': 0,
    # zero-crossing detector
    'zcr_cnt': 0, 'prev_sign': 0, 'zcr_count': 0,
}


def processed_value(S, sample_size, sign_extend):
    """value = (S >> (32 - SAMPLE_SIZE)) | sign
    sign  = SIGN_EXTEND ? ({32{S[31]}} << SAMPLE_SIZE) : 0
    Logical 32-bit shifts; right-shift amount is (32 - SAMPLE_SIZE) mod 2^32;
    a shift by 32 or more places gives 0."""
    S &= MASK32
    rsh = (32 - sample_size) & MASK32
    value = (S >> rsh) & MASK32 if rsh < 32 else 0
    if sign_extend:
        ones = MASK32 if (S >> 31) & 1 else 0
        sign = (ones << sample_size) & MASK32 if sample_size < 32 else 0
    else:
        sign = 0
    return (value | sign) & MASK32


class Model:
    def __init__(self):
        # Simulation starts with every register unknown.
        self.r = {k: None for k in RESET_VALUES}
        self.known = False
        # 16 x 32-bit FIFO entries, no reset; None = never written (undefined).
        self.mem = [None] * 16

    # ------------------------------------------------------------------ reset
    def _reset(self):
        self.r = dict(RESET_VALUES)
        self.known = True
        # FIFO entries are not touched by the reset.

    # ---------------------------------------------------------- combinational
    def _comb(self, inp):
        """All combinational values of the current cycle (registers known)."""
        r = self.r
        c = {}
        psel = int(inp.get('PSEL', 0)) & 1
        penable = int(inp.get('PENABLE', 0)) & 1
        pwrite = int(inp.get('PWRITE', 0)) & 1
        c['addr'] = int(inp.get('PADDR', 0)) & 0xFFFF
        c['wdata'] = int(inp.get('PWDATA', 0)) & MASK32
        c['sdi'] = int(inp.get('sdi', 0)) & 1
        c['apb_write'] = psel and penable and pwrite
        c['apb_read'] = psel and penable and (not pwrite)
        c['fifo_rd_req'] = 1 if (c['apb_read'] and c['addr'] == OFF_RXDATA) else 0

        ctrl = r['CTRL']
        cfg = r['CFG']
        c['EN'] = ctrl & 1
        c['FIFO_EN'] = (ctrl >> 1) & 1
        c['AVG_EN'] = (ctrl >> 2) & 1
        c['ZCR_EN'] = (ctrl >> 3) & 1
        c['CHANNELS'] = cfg & 0x3
        c['SIGN_EXTEND'] = (cfg >> 2) & 1
        c['LJ'] = (cfg >> 3) & 1
        c['SAMPLE_SIZE'] = (cfg >> 4) & 0x3F
        c['AVG_SEL'] = (cfg >> 10) & 1
        c['ZCR_SEL'] = (cfg >> 11) & 1

        # Receiver
        c['sck_rise'] = 1 if (r['sck'] == 1 and r['prev_sck'] == 0) else 0
        c['sck_fall'] = 1 if (r['sck'] == 0 and r['prev_sck'] == 1) else 0
        c['capture'] = r['ws_chg'] if c['LJ'] else r['dws_chg']

        # Sample processing
        c['sample_cycle'] = 1 if r['ready'] == 1 else 0
        is_left = (c['LJ'] == (1 - r['ws']))          # LEFT_JUSTIFIED == NOT ws
        if is_left:
            chan_sel = (c['CHANNELS'] >> 1) & 1        # 10 / 11 select left
        else:
            chan_sel = c['CHANNELS'] & 1               # 01 / 11 select right
        c['selected'] = 1 if (c['sample_cycle'] and chan_sel) else 0
        pv = processed_value(r['sample'], c['SAMPLE_SIZE'], c['SIGN_EXTEND'])
        c['pv'] = pv
        c['pv31'] = (pv >> 31) & 1

        # FIFO write request / acceptance
        c['fifo_wr_req'] = 1 if (c['selected'] and c['FIFO_EN']) else 0
        c['accepted'] = 1 if (c['fifo_wr_req'] and r['full'] == 0) else 0

        # FIFO level-above flag
        c['level_above'] = 1 if (r['level'] > r['RX_THRESHOLD'] or r['full'] == 1) else 0

        # Average detector
        c['magnitude'] = pv if c['pv31'] == 0 else ((~pv) & MASK32)
        if c['AVG_SEL']:
            c['avg_at_zero'] = 1 if r['avg_cnt'] == 0 else 0
            avg_part = r['avg_sum'] >> 6               # bits 31:6
        else:
            c['avg_at_zero'] = 1 if (r['avg_cnt'] & 0x1F) == 0 else 0
            avg_part = r['avg_sum'] >> 5               # bits 31:5
        c['avg_flag'] = 1 if (c['AVG_EN'] and avg_part > r['AVGT']) else 0

        # Zero-crossing detector
        if c['ZCR_SEL']:
            c['zcr_at_zero'] = 1 if r['zcr_cnt'] == 0 else 0
        else:
            c['zcr_at_zero'] = 1 if (r['zcr_cnt'] & 0x1F) == 0 else 0
        c['zcr_flag'] = 1 if (c['ZCR_EN'] and r['zcr_count'] > r['ZCRT']) else 0
        c['voice_flag'] = 1 if (c['avg_flag'] and c['zcr_flag']) else 0

        # Interrupts
        c['MIS'] = r['RIS'] & r['IM']
        c['IRQ'] = 1 if c['MIS'] != 0 else 0
        return c

    def _prdata(self, addr):
        r = self.r
        if addr == OFF_RXDATA:
            return self.mem[r['rp']]                   # None if never written
        if addr == OFF_PR:
            return r['PR']
        if addr == OFF_AVGT:
            return r['AVGT']
        if addr == OFF_ZCRT:
            return r['ZCRT']
        if addr == OFF_CTRL:
            return r['CTRL']
        if addr == OFF_CFG:
            return r['CFG']
        if addr == OFF_RX_LEVEL:
            return r['level']
        if addr == OFF_RX_THRESHOLD:
            return r['RX_THRESHOLD']
        if addr == OFF_RX_FLUSH:
            return r['RX_FLUSH']
        if addr == OFF_IM:
            return r['IM']
        if addr == OFF_MIS:
            return r['RIS'] & r['IM']
        if addr == OFF_RIS:
            return r['RIS']
        if addr == OFF_GCLK:
            return r['GCLK']
        return DEADBEEF                                # IC and unmapped offsets

    # ------------------------------------------------------------------- eval
    def eval(self, inp):
        if (int(inp.get('PRESETn', 1)) & 1) == 0:
            # Asynchronous reset: registers take reset values as soon as PRESETn falls.
            self._reset()
        if not self.known:
            addr = int(inp.get('PADDR', 0)) & 0xFFFF
            readable = addr in (OFF_RXDATA, OFF_PR, OFF_AVGT, OFF_ZCRT, OFF_CTRL,
                                OFF_CFG, OFF_RX_LEVEL, OFF_RX_THRESHOLD,
                                OFF_RX_FLUSH, OFF_IM, OFF_MIS, OFF_RIS, OFF_GCLK)
            return {
                'PRDATA': None if readable else DEADBEEF,
                'PREADY': 1,
                'IRQ': None,
                'sck': None,
                'ws': None,
            }
        c = self._comb(inp)
        return {
            'PRDATA': self._prdata(c['addr']),
            'PREADY': 1,
            'IRQ': c['IRQ'],
            'sck': self.r['sck'],
            'ws': self.r['ws'],
        }

    # ------------------------------------------------------------------- edge
    def edge(self, inp):
        if (int(inp.get('PRESETn', 1)) & 1) == 0:
            # Registers keep their reset values while PRESETn is 0. The ready
            # flag is 0, so there is no FIFO write request: entries unchanged.
            self._reset()
            return
        if not self.known:
            # Before the first reset everything stays unknown.
            return

        r = self.r
        c = self._comb(inp)
        n = dict(r)  # next-state; unchanged unless a rule says otherwise

        # ---- APB register writes
        addr = c['addr']
        wdata = c['wdata']
        if c['apb_write'] and addr in WRITABLE:
            name, mask = WRITABLE[addr]
            n[name] = wdata & mask
        # RX_FLUSH and IC become 0 on every edge without a write to them.
        if not (c['apb_write'] and addr == OFF_RX_FLUSH):
            n['RX_FLUSH'] = 0
        if not (c['apb_write'] and addr == OFF_IC):
            n['IC'] = 0

        # ---- Input synchronizer
        n['sync1'] = c['sdi']
        n['sync2'] = r['sync1']

        # ---- Serial clock and word select (only when EN = 1)
        if c['EN']:
            p0 = (r['presc'] == 0)
            n['presc'] = r['PR'] if p0 else ((r['presc'] - 1) & 0xFF)
            if p0:
                n['sck'] = 1 - r['sck']
            if p0 and r['sck'] == 1:
                n['bitcnt'] = (r['bitcnt'] + 1) & 0x1F
            if p0 and r['sck'] == 1 and r['bitcnt'] == 0:
                n['ws'] = 1 - r['ws']

        # ---- Receiver (every edge, whatever EN is)
        n['prev_sck'] = r['sck']
        n['prev_ws'] = r['ws']
        n['ws_chg'] = 1 if r['ws'] != r['prev_ws'] else 0
        if c['sck_fall']:
            n['dly'] = r['ws']
            n['dws'] = r['dly']
        n['prev_dws'] = r['dws']
        n['dws_chg'] = 1 if r['dws'] != r['prev_dws'] else 0
        if c['sck_rise']:
            n['shift'] = ((r['shift'] << 1) | r['sync2']) & MASK32
        if c['capture']:
            n['sample'] = r['shift']
        if r['ws_chg'] or r['dws_chg']:
            n['started'] = 1
        n['ready'] = 1 if (c['capture'] and r['started']) else 0

        # ---- FIFO
        if c['accepted']:
            # Entry write happens whatever RX_FLUSH and the read request are.
            self.mem[r['wp']] = c['pv']
        if r['RX_FLUSH'] == 1:
            n['wp'] = 0
            n['rp'] = 0
            n['level'] = 0
            n['empty'] = 1
            n['full'] = 0
        else:
            acc = c['accepted']
            rd = c['fifo_rd_req']
            if acc and rd:
                n['wp'] = (r['wp'] + 1) & 0xF
                n['rp'] = (r['rp'] + 1) & 0xF
            elif acc:
                n['wp'] = (r['wp'] + 1) & 0xF
                n['level'] = (r['level'] + 1) & 0xF
                n['empty'] = 0
                if ((r['wp'] + 1) & 0xF) == r['rp']:
                    n['full'] = 1
            elif rd and r['empty'] == 0:
                n['rp'] = (r['rp'] + 1) & 0xF
                n['level'] = (r['level'] - 1) & 0xF
                n['full'] = 0
                if ((r['rp'] + 1) & 0xF) == r['wp']:
                    n['empty'] = 1
            # read only with empty = 1, or neither: nothing changes

        # ---- Average and zero-crossing detectors (selected sample cycles only)
        if c['selected']:
            n['avg_cnt'] = (r['avg_cnt'] + 1) & 0x3F
            if c['avg_at_zero']:
                n['avg_sum'] = c['magnitude']
            elif c['AVG_EN']:
                n['avg_sum'] = (r['avg_sum'] + c['magnitude']) & MASK32

            n['zcr_cnt'] = (r['zcr_cnt'] + 1) & 0x3F
            n['prev_sign'] = c['pv31']
            if c['zcr_at_zero']:
                n['zcr_count'] = 0
            elif c['ZCR_EN']:
                n['zcr_count'] = (r['zcr_count'] + (r['prev_sign'] ^ c['pv31'])) & MASK32

        # ---- Raw interrupt status
        cond = [r['empty'], c['level_above'], r['full'],
                c['avg_flag'], c['zcr_flag'], c['voice_flag']]
        ris = r['RIS']
        new_ris = 0
        for i in range(6):
            if (r['IC'] >> i) & 1:
                bit = 0
            elif cond[i]:
                bit = 1
            else:
                bit = (ris >> i) & 1
            new_ris |= bit << i
        n['RIS'] = new_ris

        self.r = n
