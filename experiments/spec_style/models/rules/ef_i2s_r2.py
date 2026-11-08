"""Cycle model of EF_I2S_APB, derived only from spec.md.

Interface (MODEL_INTERFACE.md):
    m = Model()
    out = m.eval(inp)   # once per cycle, after the inputs change
    m.edge(inp)         # at the rising PCLK edge that ends the cycle

State that the spec leaves undefined is kept as None:
  - every register before the first reset,
  - every FIFO entry that has never been written (FIFO entries have no reset
    and keep their contents through a reset).
"""

MASK32 = 0xFFFFFFFF

# Register offsets (PADDR[15:0])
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

DEADBEEF = 0xDEADBEEF

# Writable registers: offset -> (state name, width). RXDATA, RX_LEVEL, MIS and
# RIS are read-only, so writes to them (and to unmapped offsets) are ignored.
WRITABLE = {
    OFF_PR: ("PR", 8),
    OFF_AVGT: ("AVGT", 32),
    OFF_ZCRT: ("ZCRT", 32),
    OFF_CTRL: ("CTRL", 4),
    OFF_CFG: ("CFG", 12),
    OFF_RX_THRESHOLD: ("RX_THRESHOLD", 4),
    OFF_RX_FLUSH: ("RX_FLUSH", 1),
    OFF_IM: ("IM", 6),
    OFF_IC: ("IC", 6),
    OFF_GCLK: ("GCLK", 1),
}

# Every register of the design with its reset value. FIFO entries are not here:
# they have no reset.
RESET_VALUES = {
    # software registers
    "PR": 0,
    "AVGT": 0,
    "ZCRT": 0,
    "CTRL": 0,
    "CFG": 0x201,
    "RX_THRESHOLD": 0,
    "RX_FLUSH": 0,
    "IM": 0,
    "RIS": 0,
    "IC": 0,
    "GCLK": 0,
    # input synchronizer
    "sync1": 0,
    "sync2": 0,  # the synchronized data
    # serial clock / word select generator
    "pcnt": 0,  # 8-bit prescale counter
    "sck": 0,
    "bitcnt": 0,  # 5-bit bit counter
    "ws": 1,
    # receiver
    "prev_sck": 0,
    "prev_ws": 1,
    "ws_chg": 0,  # ws-change flag
    "dly_stage": 0,  # delay stage
    "dly_ws": 0,  # delayed ws
    "prev_dly_ws": 0,  # previous-delayed-ws
    "dly_ws_chg": 0,  # delayed-ws-change flag
    "shift": 0,  # 32-bit shift register
    "sample": 0,  # 32-bit sample register
    "started": 0,
    "ready": 0,
    # FIFO control
    "wp": 0,
    "rp": 0,
    "level": 0,
    "empty": 1,
    "full": 0,
    # average detector
    "avg_cnt": 0,  # 6-bit sample counter
    "avg_sum": 0,  # 32-bit sum
    # zero-crossing detector
    "zcr_cnt": 0,  # 6-bit sample counter
    "prev_sign": 0,
    "zcr_count": 0,  # 32-bit crossing count
}


def process_sample(S, sample_size, sign_extend):
    """Processed value of sample register S.

    value = (S >> (32 - SAMPLE_SIZE)) | sign
    sign  = SIGN_EXTEND ? ({32{S[31]}} << SAMPLE_SIZE) : 0
    Logical shifts of 32-bit values; the right-shift amount is 32 - SAMPLE_SIZE
    taken modulo 2^32; a shift by 32 or more places gives 0.
    """
    S &= MASK32
    rsh = (32 - sample_size) & MASK32
    value = (S >> rsh) & MASK32 if rsh < 32 else 0
    sign = 0
    if sign_extend and (S >> 31) & 1:
        sign = (MASK32 << sample_size) & MASK32 if sample_size < 32 else 0
    return (value | sign) & MASK32


class Model:
    def __init__(self):
        # Unknown until the first reset.
        self.r = {k: None for k in RESET_VALUES}
        self.known = False
        # FIFO entries: None means never written (undefined).
        self.fifo = [None] * 16

    # ------------------------------------------------------------------ reset
    def _reset(self):
        # Asynchronous reset: every register takes its reset value. FIFO
        # entries are not registers with a reset and keep their contents.
        self.r = dict(RESET_VALUES)
        self.known = True

    # ---------------------------------------------------------- input access
    @staticmethod
    def _in(inp):
        return {
            "PRESETn": inp["PRESETn"] & 1,
            "PSEL": inp["PSEL"] & 1,
            "PENABLE": inp["PENABLE"] & 1,
            "PWRITE": inp["PWRITE"] & 1,
            "PADDR": inp["PADDR"] & MASK32,
            "PWDATA": inp["PWDATA"] & MASK32,
            "sdi": inp["sdi"] & 1,
        }

    # ---------------------------------------------------- combinational logic
    def _comb(self, i):
        """All combinational values of the current cycle, computed from the
        current register values, FIFO entries and inputs."""
        r = self.r
        c = {}
        ctrl = r["CTRL"]
        cfg = r["CFG"]
        c["EN"] = ctrl & 1
        c["FIFO_EN"] = (ctrl >> 1) & 1
        c["AVG_EN"] = (ctrl >> 2) & 1
        c["ZCR_EN"] = (ctrl >> 3) & 1
        c["CHANNELS"] = cfg & 3
        c["SIGN_EXTEND"] = (cfg >> 2) & 1
        c["LEFT_JUSTIFIED"] = (cfg >> 3) & 1
        c["SAMPLE_SIZE"] = (cfg >> 4) & 0x3F
        c["AVG_SEL"] = (cfg >> 10) & 1
        c["ZCR_SEL"] = (cfg >> 11) & 1

        # serial clock edges seen by the receiver
        c["sck_rise"] = int(r["sck"] == 1 and r["prev_sck"] == 0)
        c["sck_fall"] = int(r["sck"] == 0 and r["prev_sck"] == 1)

        # capture flag
        c["capture"] = r["ws_chg"] if c["LEFT_JUSTIFIED"] else r["dly_ws_chg"]

        # sample processing
        sample_cycle = r["ready"] == 1
        is_left = c["LEFT_JUSTIFIED"] == (r["ws"] ^ 1)
        chan_bit = (c["CHANNELS"] >> 1) & 1 if is_left else c["CHANNELS"] & 1
        c["sel_sample"] = int(sample_cycle and chan_bit == 1)
        proc = process_sample(r["sample"], c["SAMPLE_SIZE"], c["SIGN_EXTEND"])
        c["proc"] = proc
        c["proc_sign"] = (proc >> 31) & 1
        c["magnitude"] = (~proc) & MASK32 if c["proc_sign"] else proc

        # FIFO requests
        c["wr_req"] = int(c["sel_sample"] == 1 and c["FIFO_EN"] == 1)
        c["wr_acc"] = int(c["wr_req"] == 1 and r["full"] == 0)
        off = i["PADDR"] & 0xFFFF
        c["off"] = off
        read_cycle = i["PSEL"] == 1 and i["PENABLE"] == 1 and i["PWRITE"] == 0
        c["rd_req"] = int(read_cycle and off == OFF_RXDATA)
        c["apb_wr"] = int(i["PSEL"] == 1 and i["PENABLE"] == 1 and i["PWRITE"] == 1)
        c["level_above"] = int(r["level"] > r["RX_THRESHOLD"] or r["full"] == 1)

        # detectors
        avg_bits = (r["avg_sum"] >> 6) if c["AVG_SEL"] else (r["avg_sum"] >> 5)
        c["avg_flag"] = int(c["AVG_EN"] == 1 and avg_bits > r["AVGT"])
        c["zcr_flag"] = int(c["ZCR_EN"] == 1 and r["zcr_count"] > r["ZCRT"])
        c["voice_flag"] = int(c["avg_flag"] == 1 and c["zcr_flag"] == 1)

        # interrupts
        c["cond"] = (
            (r["empty"] & 1)
            | (c["level_above"] << 1)
            | ((r["full"] & 1) << 2)
            | (c["avg_flag"] << 3)
            | (c["zcr_flag"] << 4)
            | (c["voice_flag"] << 5)
        )
        c["MIS"] = r["RIS"] & r["IM"]
        c["IRQ"] = int(c["MIS"] != 0)

        # read data
        if off == OFF_RXDATA:
            prdata = self.fifo[r["rp"]]  # None if that entry was never written
        elif off == OFF_PR:
            prdata = r["PR"]
        elif off == OFF_AVGT:
            prdata = r["AVGT"]
        elif off == OFF_ZCRT:
            prdata = r["ZCRT"]
        elif off == OFF_CTRL:
            prdata = r["CTRL"]
        elif off == OFF_CFG:
            prdata = r["CFG"]
        elif off == OFF_RX_LEVEL:
            prdata = r["level"]
        elif off == OFF_RX_THRESHOLD:
            prdata = r["RX_THRESHOLD"]
        elif off == OFF_RX_FLUSH:
            prdata = r["RX_FLUSH"]
        elif off == OFF_IM:
            prdata = r["IM"]
        elif off == OFF_MIS:
            prdata = c["MIS"]
        elif off == OFF_RIS:
            prdata = r["RIS"]
        elif off == OFF_GCLK:
            prdata = r["GCLK"]
        else:
            # IC (write-only) and every offset not in the register table
            prdata = DEADBEEF
        c["PRDATA"] = prdata
        return c

    # ------------------------------------------------------------------- eval
    def eval(self, inp):
        i = self._in(inp)
        if i["PRESETn"] == 0:
            self._reset()  # asynchronous: applies as soon as PRESETn is 0
        if not self.known:
            return {"PRDATA": None, "PREADY": 1, "IRQ": None, "sck": None, "ws": None}
        c = self._comb(i)
        return {
            "PRDATA": c["PRDATA"],
            "PREADY": 1,
            "IRQ": c["IRQ"],
            "sck": self.r["sck"],
            "ws": self.r["ws"],
        }

    # ------------------------------------------------------------------- edge
    def edge(self, inp):
        i = self._in(inp)
        if i["PRESETn"] == 0:
            # Registers hold their reset values while PRESETn is 0. No FIFO
            # write can be accepted here (the ready flag is 0 in reset), so the
            # FIFO entries keep their contents.
            self._reset()
            return
        if not self.known:
            return  # unknown state stays unknown until the first reset

        r = self.r
        c = self._comb(i)
        n = dict(r)

        # ---------------- APB register writes
        n["RX_FLUSH"] = 0  # pulse registers: 0 on every edge without a write
        n["IC"] = 0
        if c["apb_wr"] and c["off"] in WRITABLE:
            name, width = WRITABLE[c["off"]]
            n[name] = i["PWDATA"] & ((1 << width) - 1)

        # ---------------- input synchronizer
        n["sync1"] = i["sdi"]
        n["sync2"] = r["sync1"]

        # ---------------- serial clock and word select
        if c["EN"]:
            if r["pcnt"] == 0:
                n["pcnt"] = r["PR"]
                n["sck"] = r["sck"] ^ 1
                if r["sck"] == 1:
                    n["bitcnt"] = (r["bitcnt"] + 1) & 31
                    if r["bitcnt"] == 0:
                        n["ws"] = r["ws"] ^ 1
            else:
                n["pcnt"] = (r["pcnt"] - 1) & 0xFF

        # ---------------- receiver (independent of EN)
        n["prev_sck"] = r["sck"]
        n["prev_ws"] = r["ws"]
        n["ws_chg"] = int(r["ws"] != r["prev_ws"])
        if c["sck_fall"]:
            n["dly_stage"] = r["ws"]
            n["dly_ws"] = r["dly_stage"]
        n["prev_dly_ws"] = r["dly_ws"]
        n["dly_ws_chg"] = int(r["dly_ws"] != r["prev_dly_ws"])
        if c["sck_rise"]:
            n["shift"] = ((r["shift"] << 1) | r["sync2"]) & MASK32
        if c["capture"]:
            n["sample"] = r["shift"]
        if r["ws_chg"] or r["dly_ws_chg"]:
            n["started"] = 1
        n["ready"] = int(c["capture"] == 1 and r["started"] == 1)

        # ---------------- FIFO
        if c["wr_acc"]:
            # written whatever RX_FLUSH and the read request are
            self.fifo[r["wp"]] = c["proc"]
        if r["RX_FLUSH"]:
            n["wp"] = 0
            n["rp"] = 0
            n["level"] = 0
            n["empty"] = 1
            n["full"] = 0
        elif c["wr_acc"] and c["rd_req"]:
            n["wp"] = (r["wp"] + 1) & 15
            n["rp"] = (r["rp"] + 1) & 15
        elif c["wr_acc"]:
            n["wp"] = (r["wp"] + 1) & 15
            n["level"] = (r["level"] + 1) & 15
            n["empty"] = 0
            if ((r["wp"] + 1) & 15) == r["rp"]:
                n["full"] = 1
        elif c["rd_req"] and r["empty"] == 0:
            n["rp"] = (r["rp"] + 1) & 15
            n["level"] = (r["level"] - 1) & 15
            n["full"] = 0
            if ((r["rp"] + 1) & 15) == r["wp"]:
                n["empty"] = 1
        # else: read request with empty FIFO, or nothing: no change

        # ---------------- detectors (independent of FIFO_EN)
        if c["sel_sample"]:
            # average detector
            n["avg_cnt"] = (r["avg_cnt"] + 1) & 63
            if c["AVG_SEL"]:
                avg_zero = r["avg_cnt"] == 0
            else:
                avg_zero = (r["avg_cnt"] & 31) == 0
            if avg_zero:
                n["avg_sum"] = c["magnitude"]
            elif c["AVG_EN"]:
                n["avg_sum"] = (r["avg_sum"] + c["magnitude"]) & MASK32
            # zero-crossing detector
            n["zcr_cnt"] = (r["zcr_cnt"] + 1) & 63
            n["prev_sign"] = c["proc_sign"]
            if c["ZCR_SEL"]:
                zcr_zero = r["zcr_cnt"] == 0
            else:
                zcr_zero = (r["zcr_cnt"] & 31) == 0
            if zcr_zero:
                n["zcr_count"] = 0
            elif c["ZCR_EN"]:
                n["zcr_count"] = (r["zcr_count"] + (r["prev_sign"] ^ c["proc_sign"])) & MASK32

        # ---------------- raw interrupt status
        n["RIS"] = (r["RIS"] | c["cond"]) & ~r["IC"] & 0x3F

        self.r = n
