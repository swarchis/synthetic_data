"""Cycle model of EF_TMR32_APB (32-bit timer with PWM, APB interface), from spec.md.

State conventions
- self.s is None until the first reset is seen (power-up values are undefined).
  After that it is a dict holding every register / state bit that has a reset
  value, as plain ints.
- self.te_copy is the TE copy, which has no reset (None while unknown).

Timing conventions
- eval(inp): applies the asynchronous reset (PRESETn = 0 forces every resettable
  item to its reset value immediately), then returns the outputs of the cycle.
- edge(inp): computes every next value from the values in the cycle that the
  edge ends (pre-edge state + this cycle's inputs), then commits them together.
  Resettable state follows its rules only when PRESETn = 1 in that cycle; the TE
  copy follows its rule at every edge, during reset too.
"""

MASK32 = 0xFFFFFFFF
DEADBEEF = 0xDEADBEEF

# Register offsets (compared against PADDR[15:0])
OFF_TMR = 0x0000
OFF_RELOAD = 0x0004
OFF_PR = 0x0008
OFF_CMPX = 0x000C
OFF_CMPY = 0x0010
OFF_CTRL = 0x0014
OFF_CFG = 0x0018
OFF_PWM0CFG = 0x001C
OFF_PWM1CFG = 0x0020
OFF_PWMDT = 0x0024
OFF_PWMFC = 0x0028
OFF_IM = 0xFF00
OFF_MIS = 0xFF04
OFF_RIS = 0xFF08
OFF_IC = 0xFF0C
OFF_GCLK = 0xFF10

# PWMFC values used by the fault latch (see "Fault latch")
PWMFC_ARM = 0xA539
PWMFC_CLEAR = 0xA953

# Offsets of registers whose access is R or RW -> state key.
# IC (access W) is deliberately absent: reading it gives 0xDEADBEEF.
READ_MAP = {
    OFF_TMR: "tmr",
    OFF_RELOAD: "reload",
    OFF_PR: "pr",
    OFF_CMPX: "cmpx",
    OFF_CMPY: "cmpy",
    OFF_CTRL: "ctrl",
    OFF_CFG: "cfg",
    OFF_PWM0CFG: "pwm0cfg",
    OFF_PWM1CFG: "pwm1cfg",
    OFF_PWMDT: "pwmdt",
    OFF_PWMFC: "pwmfc",
    OFF_IM: "im",
    OFF_MIS: "mis",  # combinational: RIS AND IM
    OFF_RIS: "ris",
    OFF_GCLK: "gclk",
}

# Reset values of everything that has one.
RESET_VALUES = {
    # registers
    "tmr": 0,
    "reload": 0,
    "pr": 0,
    "cmpx": 0,
    "cmpy": 0,
    "ctrl": 0,
    "cfg": 0,
    "pwm0cfg": 0,
    "pwm1cfg": 0,
    "pwmdt": 0,
    "pwmfc": 0,
    "im": 0,
    "ris": 0,
    "ic": 0,
    "gclk": 0,
    # internal state
    "pscnt": 1,      # prescale counter, reset value 1
    "up": 1,         # count direction: 1 = up, 0 = down; reset value up
    "running": 0,    # running flag
    "pwm0": 0,       # PWM0 state
    "pwm1": 0,       # PWM1 state
    "dtcnt": 0,      # dead-time counter (8 bits)
    "pwm0_dly": 0,   # delayed PWM0 state
    "os0": 0,        # output-stage bit 0
    "os1": 0,        # output-stage bit 1
    "fault": 0,      # fault latch
    "armed": 0,      # armed bit
}


class Model:
    def __init__(self, prw=16):
        self.prw = prw
        # Registers that an APB write can change (access RW or W):
        # offset -> (state key, width in bits).
        self.write_map = {
            OFF_RELOAD: ("reload", 32),
            OFF_PR: ("pr", prw),
            OFF_CMPX: ("cmpx", 32),
            OFF_CMPY: ("cmpy", 32),
            OFF_CTRL: ("ctrl", 7),
            OFF_CFG: ("cfg", 3),
            OFF_PWM0CFG: ("pwm0cfg", 12),
            OFF_PWM1CFG: ("pwm1cfg", 16),
            OFF_PWMDT: ("pwmdt", 8),
            OFF_PWMFC: ("pwmfc", 16),
            OFF_IM: ("im", 3),
            OFF_IC: ("ic", 3),
            OFF_GCLK: ("gclk", 1),
        }
        self.s = None        # unknown until the first reset
        self.te_copy = None  # no reset; unknown at power-up

    # ------------------------------------------------------------------ API

    def eval(self, inp):
        if (inp["PRESETn"] & 1) == 0:
            # Asynchronous reset: takes effect as soon as PRESETn falls.
            self.s = dict(RESET_VALUES)
        return self._outputs(inp)

    def edge(self, inp):
        if (inp["PRESETn"] & 1) == 0:
            # Resettable state keeps its reset value while PRESETn is 0.
            # The TE copy still follows its rule: it takes TE, which reset
            # holds at 0.
            self.s = dict(RESET_VALUES)
            self.te_copy = self.s["ctrl"] & 1
            return

        s = self.s
        if s is None:
            # Before the first reset nothing is known, TE included, so the
            # TE copy stays unknown as well.
            self.te_copy = None
            return

        te = s["ctrl"] & 1
        if self.te_copy is None and te == 1:
            # Start-cycle status unknown (cannot happen after a reset that
            # lasted at least one edge). Evaluate both possibilities; keep the
            # result only if they agree, otherwise everything becomes unknown.
            a = self._next(s, 0, inp)
            b = self._next(s, 1, inp)
            ns = a if a == b else None
        else:
            # With TE = 0 the cycle is not a start cycle whatever the TE copy.
            tc = self.te_copy if self.te_copy is not None else 1
            ns = self._next(s, tc, inp)

        self.te_copy = te   # TE copy takes TE at every rising edge
        self.s = ns

    # ------------------------------------------------------------ outputs

    def _outputs(self, inp):
        out = {"PREADY": 1}  # always 1
        s = self.s
        addr = inp["PADDR"] & 0xFFFF

        # PRDATA: combinational, independent of PSEL/PENABLE/PWRITE.
        if addr in READ_MAP:
            if s is None:
                out["PRDATA"] = None
            else:
                key = READ_MAP[addr]
                if key == "mis":
                    out["PRDATA"] = s["ris"] & s["im"]
                else:
                    out["PRDATA"] = s[key]
        else:
            out["PRDATA"] = DEADBEEF

        if s is None:
            out["IRQ"] = None
            out["pwm0"] = None
            out["pwm1"] = None
            return out

        mis = s["ris"] & s["im"]
        out["IRQ"] = 1 if mis != 0 else 0

        ctrl = s["ctrl"]
        p0e = (ctrl >> 2) & 1
        p1e = (ctrl >> 3) & 1
        pi0 = (ctrl >> 5) & 1
        pi1 = (ctrl >> 6) & 1
        not_fault = 1 - s["fault"]
        out["pwm0"] = (s["os0"] ^ pi0) & not_fault & p0e
        out["pwm1"] = (s["os1"] ^ pi1) & not_fault & p1e
        return out

    # --------------------------------------------------------- next state

    @staticmethod
    def _event_field(tmr, cmpx, cmpy, reload, up):
        """Index (0..5) of the PWM event whose condition holds, or None."""
        z = tmr == 0
        x = tmr == cmpx
        y = tmr == cmpy
        r = tmr == reload
        if z and not x and not y and not r:
            return 0  # E0 zero (either direction)
        if up and x and not z and not y and not r:
            return 1  # E1 CMPX going up
        if up and y and not z and not x and not r:
            return 2  # E2 CMPY going up
        if r and not z and not x and not y:
            return 3  # E3 reload (either direction)
        if (not up) and y and not z and not x and not r:
            return 4  # E4 CMPY going down
        if (not up) and x and not z and not y and not r:
            return 5  # E5 CMPX going down
        return None

    @staticmethod
    def _pwm_next(state, tick, enable, fault_in, cfg, field):
        if not (tick and enable == 1):
            return state
        if fault_in == 1:
            return 0
        if field is None:
            return state
        code = (cfg >> (2 * field)) & 3
        if code == 0b00:      # keep
            return state
        if code == 0b01:      # set to 0
            return 0
        if code == 0b10:      # set to 1
            return 1
        return state ^ 1      # 11: invert

    def _next(self, s, te_copy, inp):
        ns = dict(s)

        # Inputs of the cycle the edge ends
        psel = inp["PSEL"] & 1
        penable = inp["PENABLE"] & 1
        pwrite = inp["PWRITE"] & 1
        addr = inp["PADDR"] & 0xFFFF
        wdata = inp["PWDATA"] & MASK32
        fault_in = inp["pwm_fault"] & 1

        # Pre-edge register fields
        ctrl = s["ctrl"]
        te = ctrl & 1
        ts = (ctrl >> 1) & 1
        p0e = (ctrl >> 2) & 1
        p1e = (ctrl >> 3) & 1
        dte = (ctrl >> 4) & 1
        cfg = s["cfg"]
        dirf = cfg & 3            # 10 up, 01 down, 11 up/down, 00 hold
        periodic = (cfg >> 2) & 1

        tmr = s["tmr"]
        reload = s["reload"]
        cmpx = s["cmpx"]
        cmpy = s["cmpy"]
        up = s["up"]
        running = s["running"]
        pscnt = s["pscnt"]

        tick = pscnt == 0                     # whatever the value of TE
        start = te == 1 and te_copy == 0
        reload_m1 = (reload - 1) & MASK32     # modulo 2^32

        # ---- Prescale counter
        if te == 0 or pscnt == 0:
            ns["pscnt"] = s["pr"]
        else:
            ns["pscnt"] = pscnt - 1

        # ---- TMR (first rule that applies)
        if te == 0:
            n_tmr = tmr
        elif start:
            n_tmr = reload if dirf == 0b01 else 0
        elif (not tick) or running == 0:
            n_tmr = tmr
        elif ts == 1 and dirf == 0b01:
            n_tmr = reload
        elif ts == 1 and dirf in (0b10, 0b11):
            n_tmr = 0
        elif dirf == 0b11:
            n_tmr = (tmr + 1) & MASK32 if up == 1 else (tmr - 1) & MASK32
        elif dirf == 0b01:
            if tmr == 0:
                n_tmr = reload if periodic == 1 else tmr
            else:
                n_tmr = (tmr - 1) & MASK32
        elif dirf == 0b10:
            if tmr == reload:
                n_tmr = 0 if periodic == 1 else tmr
            else:
                n_tmr = (tmr + 1) & MASK32
        else:  # DIR = 00
            n_tmr = tmr
        ns["tmr"] = n_tmr

        # ---- Count direction (first rule that applies)
        if start:
            n_up = 0 if dirf == 0b01 else 1
        elif not tick:
            n_up = up
        elif dirf == 0b11:
            if up == 0 and tmr == 1:
                n_up = 1
            elif up == 1 and tmr == reload_m1:
                n_up = 0
            else:
                n_up = up
        elif dirf == 0b01:
            n_up = 0
        else:  # DIR = 10 or 00
            n_up = 1
        ns["up"] = n_up

        # ---- Running flag (first rule that applies)
        if start:
            n_run = 1
        elif (not tick) or periodic == 1:
            n_run = running
        elif dirf in (0b01, 0b11) and tmr == 1 and up == 0:
            n_run = 0
        elif dirf == 0b10 and tmr == reload_m1 and up == 1:
            n_run = 1
        else:
            n_run = running
        ns["running"] = n_run

        # ---- Flags (combinational, pre-edge values)
        mx = 1 if tmr == cmpx else 0
        my = 1 if tmr == cmpy else 0
        to = 1 if ((up == 1 and tmr == reload) or (up == 0 and tmr == 0)) else 0

        # ---- PWM channel states
        field = self._event_field(tmr, cmpx, cmpy, reload, up == 1)
        ns["pwm0"] = self._pwm_next(s["pwm0"], tick, p0e, fault_in,
                                    s["pwm0cfg"], field)
        ns["pwm1"] = self._pwm_next(s["pwm1"], tick, p1e, fault_in,
                                    s["pwm1cfg"] & 0xFFF, field)

        # ---- Dead-time counter (ticks only)
        dtcnt = s["dtcnt"]
        if tick:
            ns["dtcnt"] = s["pwmdt"] if dtcnt == 0 else dtcnt - 1

        # ---- Delayed PWM0 state (ticks with dead-time counter 0)
        if tick and dtcnt == 0:
            ns["pwm0_dly"] = s["pwm0"]

        # ---- Output stage (every rising edge)
        if dte == 1:
            ns["os0"] = s["pwm0_dly"] & s["pwm0"]
            ns["os1"] = (1 - s["pwm0_dly"]) & (1 - s["pwm0"])
        else:
            ns["os0"] = s["pwm0"]
            ns["os1"] = s["pwm1"]

        # ---- Fault latch and armed bit (every rising edge)
        pwmfc = s["pwmfc"]
        if fault_in == 1:
            ns["fault"] = 1
        elif s["armed"] == 1 and pwmfc == PWMFC_CLEAR:
            ns["fault"] = 0
        if pwmfc == PWMFC_ARM:
            ns["armed"] = 1
        elif pwmfc == PWMFC_CLEAR:
            ns["armed"] = 0

        # ---- RIS: clear (pre-edge IC) beats set (flag), else hold
        flags = to | (mx << 1) | (my << 2)
        ic = s["ic"]
        ris = s["ris"]
        n_ris = 0
        for b in range(3):
            if (ic >> b) & 1:
                bit = 0
            elif (flags >> b) & 1:
                bit = 1
            else:
                bit = (ris >> b) & 1
            n_ris |= bit << b
        ns["ris"] = n_ris

        # ---- APB write. IC becomes 0 at every edge that does not write it.
        ns["ic"] = 0
        if psel == 1 and penable == 1 and pwrite == 1 and addr in self.write_map:
            key, width = self.write_map[addr]
            ns[key] = wdata & ((1 << width) - 1)

        return ns
