"""Cycle model of EF_TMR32_APB (32-bit timer with PWM, APB interface).

Derived only from spec.md, following MODEL_INTERFACE.md:
  eval(inp) -> outputs of the current cycle (applies the asynchronous reset first)
  edge(inp) -> state update at the rising PCLK edge that ends the cycle

Unknown values (power-up state, or anything computed from it) are kept as None.
Every next-state rule reads only the values from before the edge.
"""

M32 = 0xFFFFFFFF
DEADBEEF = 0xDEADBEEF
FC_ARM = 0xA539    # PWMFC value that sets the armed bit
FC_CLEAR = 0xA953  # PWMFC value that clears the fault latch (when armed)


def _bit(v, i):
    """Bit i of v, or None if v is unknown."""
    return None if v is None else (v >> i) & 1


def _and(*vals):
    """AND of 1-bit values; a known 0 decides the result even if others are unknown."""
    unknown = False
    for v in vals:
        if v is None:
            unknown = True
        elif v == 0:
            return 0
    return None if unknown else 1


def _not(v):
    return None if v is None else (v & 1) ^ 1


def _xor(a, b):
    return None if a is None or b is None else (a ^ b) & 1


def _eq(a, b):
    return None if a is None or b is None else int(a == b)


class Model:
    PRW = 16  # parameter PRW at its default value

    # Writable registers (access RW or W): offset -> (state name, width).
    _WRITE_MAP = {
        0x0004: ("RELOAD", 32),
        0x0008: ("PR", PRW),
        0x000C: ("CMPX", 32),
        0x0010: ("CMPY", 32),
        0x0014: ("CTRL", 7),
        0x0018: ("CFG", 3),
        0x001C: ("PWM0CFG", 12),
        0x0020: ("PWM1CFG", 16),
        0x0024: ("PWMDT", 8),
        0x0028: ("PWMFC", 16),
        0xFF00: ("IM", 3),
        0xFF0C: ("IC", 3),
        0xFF10: ("GCLK", 1),
    }

    # Registers that keep their value at every edge that does not write them.
    _HOLD_REGS = ("RELOAD", "PR", "CMPX", "CMPY", "CTRL", "CFG", "PWM0CFG",
                  "PWM1CFG", "PWMDT", "PWMFC", "IM", "GCLK")

    # Readable registers (access R or RW): offset -> state name ("MIS" is computed).
    # IC (access W) is absent, so it reads as 0xDEADBEEF like an unmapped offset.
    _READ_MAP = {
        0x0000: "TMR",
        0x0004: "RELOAD",
        0x0008: "PR",
        0x000C: "CMPX",
        0x0010: "CMPY",
        0x0014: "CTRL",
        0x0018: "CFG",
        0x001C: "PWM0CFG",
        0x0020: "PWM1CFG",
        0x0024: "PWMDT",
        0x0028: "PWMFC",
        0xFF00: "IM",
        0xFF04: "MIS",
        0xFF08: "RIS",
        0xFF10: "GCLK",
    }

    # Reset values of every piece of state that has one (all asynchronous).
    _RESET = {
        # registers
        "TMR": 0, "RELOAD": 0, "PR": 0, "CMPX": 0, "CMPY": 0, "CTRL": 0,
        "CFG": 0, "PWM0CFG": 0, "PWM1CFG": 0, "PWMDT": 0, "PWMFC": 0,
        "IM": 0, "RIS": 0, "IC": 0, "GCLK": 0,
        # internal state
        "presc": 1,     # prescale counter (PRW bits)
        "up": 1,        # count direction: 1 = up, 0 = down
        "running": 0,   # running flag
        "s0": 0,        # PWM0 state
        "s1": 0,        # PWM1 state
        "dt": 0,        # dead-time counter (8 bits)
        "d0": 0,        # delayed PWM0 state
        "os0": 0,       # output-stage bit 0
        "os1": 0,       # output-stage bit 1
        "fl": 0,        # fault latch
        "armed": 0,     # armed bit
    }

    def __init__(self):
        # Power-up: every value is undefined.
        for name in self._RESET:
            setattr(self, name, None)
        self.te_copy = None  # TE copy: no reset, undefined at power-up

    # ------------------------------------------------------------------ helpers
    def _apply_reset(self):
        for name, value in self._RESET.items():
            setattr(self, name, value)
        # self.te_copy is not affected by PRESETn.

    def _mis(self):
        ris, im = self.RIS, self.IM
        if ris is None or im is None:
            return 0 if (ris == 0 or im == 0) else None
        return ris & im

    def _read(self, addr):
        name = self._READ_MAP.get(addr)
        if name is None:
            return DEADBEEF
        if name == "MIS":
            return self._mis()
        return getattr(self, name)  # stored values are already width-masked

    # ------------------------------------------------------- next-state rules
    @staticmethod
    def _next_presc(TE, PR, presc):
        if TE is None:
            return None
        if TE == 0:
            return PR
        if presc is None:
            return None
        if presc == 0:
            return PR
        return presc - 1

    @staticmethod
    def _next_tmr(TE, start, tick, running, TS, DIR, P, up, TMR, RELOAD):
        # 1. TE = 0: hold.
        if TE is None:
            return None
        if TE == 0:
            return TMR
        # 2. Start cycle.
        if start is None:
            return None
        if start == 1:
            if DIR is None:
                return None
            return RELOAD if DIR == 1 else 0
        # 3. Not a tick, or running flag 0: hold.
        if tick == 0 or running == 0:
            return TMR
        if tick is None or running is None:
            return None
        # 4. / 5. Restart.
        if TS is None or DIR is None:
            return None
        if TS == 1 and DIR == 1:
            return RELOAD
        if TS == 1 and DIR in (2, 3):
            return 0
        # 6. Up/down.
        if DIR == 3:
            if up is None or TMR is None:
                return None
            return (TMR + 1) & M32 if up == 1 else (TMR - 1) & M32
        # 7. Down.
        if DIR == 1:
            if TMR is None:
                return None
            if TMR == 0:
                if P is None:
                    return None
                return RELOAD if P == 1 else TMR
            return (TMR - 1) & M32
        # 8. Up.
        if DIR == 2:
            if TMR is None or RELOAD is None:
                return None
            if TMR == RELOAD:
                if P is None:
                    return None
                return 0 if P == 1 else TMR
            return (TMR + 1) & M32
        # 9. DIR = 00: hold.
        return TMR

    @staticmethod
    def _next_up(start, tick, DIR, up, TMR, rl_m1):
        # 1. Start cycle.
        if start is None:
            return None
        if start == 1:
            if DIR is None:
                return None
            return 0 if DIR == 1 else 1
        # 2. Not a tick: hold.
        if tick is None:
            return None
        if tick == 0:
            return up
        if DIR is None:
            return None
        # 3. Up/down turnarounds.
        if DIR == 3:
            if up is None:
                return None
            if up == 0:
                if TMR is None:
                    return None
                return 1 if TMR == 1 else up
            if TMR is None or rl_m1 is None:
                return None
            return 0 if TMR == rl_m1 else up
        # 4. Down.
        if DIR == 1:
            return 0
        # 5. DIR = 10 or 00: up.
        return 1

    @staticmethod
    def _next_running(start, tick, P, DIR, TMR, up, rl_m1, running):
        # 1. Start cycle.
        if start is None:
            return None
        if start == 1:
            return 1
        # 2. Not a tick, or periodic: hold.
        if tick == 0 or P == 1:
            return running
        if tick is None or P is None:
            return None
        if DIR is None:
            return None
        # 3. DIR = 01 or 11, TMR = 1, counting down: 0.
        if DIR in (1, 3):
            cond = _and(_eq(TMR, 1), _not(up))
            if cond is None:
                return 0 if running == 0 else None
            return 0 if cond == 1 else running
        # 4. DIR = 10, TMR = RELOAD - 1, counting up: 1 (as written in the spec).
        if DIR == 2:
            cond = _and(_eq(TMR, rl_m1), up)
            if cond is None:
                return 1 if running == 1 else None
            return 1 if cond == 1 else running
        # 5. Hold.
        return running

    @staticmethod
    def _event(TMR, CMPX, CMPY, RELOAD, up):
        """Event index 0..5 whose condition holds, -1 if none, None if unknown."""
        if TMR is None or CMPX is None or CMPY is None or RELOAD is None:
            return None
        z = TMR == 0
        x = TMR == CMPX
        y = TMR == CMPY
        r = TMR == RELOAD
        if z and not x and not y and not r:
            return 0                       # E0 zero (either direction)
        if r and not z and not x and not y:
            return 3                       # E3 reload (either direction)
        only_x = x and not z and not y and not r
        only_y = y and not z and not x and not r
        if only_x or only_y:
            if up is None:
                return None
            if only_x:
                return 1 if up == 1 else 5  # E1 CMPX up / E5 CMPX down
            return 2 if up == 1 else 4      # E2 CMPY up / E4 CMPY down
        return -1

    @staticmethod
    def _next_pwm(tick, en, fault, ev, cfg, state):
        # Only edges that end a tick with the channel enabled change the state.
        if tick == 0 or en == 0:
            return state
        if tick is None or en is None:
            return None
        if fault == 1:
            return 0
        if ev is None:
            return None
        if ev == -1:
            return state
        if cfg is None:
            return None
        code = (cfg >> (2 * ev)) & 3
        if code == 0:
            return state       # keep
        if code == 1:
            return 0           # set to 0
        if code == 2:
            return 1           # set to 1
        return _not(state)     # invert

    # --------------------------------------------------------------- interface
    def eval(self, inp):
        # Asynchronous reset: takes effect as soon as PRESETn is 0.
        if (inp["PRESETn"] & 1) == 0:
            self._apply_reset()
        ctrl = self.CTRL
        p0e, p1e = _bit(ctrl, 2), _bit(ctrl, 3)
        pi0, pi1 = _bit(ctrl, 5), _bit(ctrl, 6)
        nfl = _not(self.fl)
        mis = self._mis()
        return {
            "PRDATA": self._read(inp["PADDR"] & 0xFFFF),
            "PREADY": 1,
            "IRQ": None if mis is None else int(mis != 0),
            "pwm0": _and(_xor(self.os0, pi0), nfl, p0e),
            "pwm1": _and(_xor(self.os1, pi1), nfl, p1e),
        }

    def edge(self, inp):
        if (inp["PRESETn"] & 1) == 0:
            # Resettable state is held at its reset value; no update rule runs.
            self._apply_reset()
            # The TE copy follows its rule during reset too: it takes TE, which
            # is CTRL[0] = 0 while reset is held.
            self.te_copy = _bit(self.CTRL, 0)
            return

        wr = (inp["PSEL"] & inp["PENABLE"] & inp["PWRITE"] & 1) == 1
        addr = inp["PADDR"] & 0xFFFF
        wdata = inp["PWDATA"] & M32
        fault = inp["pwm_fault"] & 1

        # ---- values before the edge
        ctrl, cfg = self.CTRL, self.CFG
        TE, TS = _bit(ctrl, 0), _bit(ctrl, 1)
        P0E, P1E, DTE = _bit(ctrl, 2), _bit(ctrl, 3), _bit(ctrl, 4)
        DIR = None if cfg is None else cfg & 3
        P = _bit(cfg, 2)
        TMR, RELOAD, CMPX, CMPY = self.TMR, self.RELOAD, self.CMPX, self.CMPY
        presc, up, running = self.presc, self.up, self.running
        s0, s1, dt, d0 = self.s0, self.s1, self.dt, self.d0
        PWMFC = self.PWMFC

        tick = None if presc is None else int(presc == 0)
        if TE == 0:
            start = 0
        elif TE is None or self.te_copy is None:
            start = None
        else:
            start = int(self.te_copy == 0)
        rl_m1 = None if RELOAD is None else (RELOAD - 1) & M32

        # Flags (combinational, from values before the edge).
        MX = _eq(TMR, CMPX)
        MY = _eq(TMR, CMPY)
        if up is None:
            TO = None
        elif up == 1:
            TO = _eq(TMR, RELOAD)
        else:
            TO = _eq(TMR, 0)

        # ---- prescaler and timer
        n_presc = self._next_presc(TE, self.PR, presc)
        n_tmr = self._next_tmr(TE, start, tick, running, TS, DIR, P, up, TMR, RELOAD)
        n_up = self._next_up(start, tick, DIR, up, TMR, rl_m1)
        n_running = self._next_running(start, tick, P, DIR, TMR, up, rl_m1, running)

        # ---- PWM channel states
        ev = self._event(TMR, CMPX, CMPY, RELOAD, up)
        n_s0 = self._next_pwm(tick, P0E, fault, ev, self.PWM0CFG, s0)
        n_s1 = self._next_pwm(tick, P1E, fault, ev, self.PWM1CFG, s1)

        # ---- dead-time counter and delayed PWM0 state (ticks only)
        if tick == 0:
            n_dt, n_d0 = dt, d0
        elif tick is None or dt is None:
            n_dt, n_d0 = None, None
        elif dt == 0:
            n_dt, n_d0 = self.PWMDT, s0
        else:
            n_dt, n_d0 = dt - 1, d0

        # ---- output stage (every edge)
        if DTE is None:
            n_os0 = n_os1 = None
        elif DTE == 1:
            n_os0 = _and(d0, s0)
            n_os1 = _and(_not(d0), _not(s0))
        else:
            n_os0, n_os1 = s0, s1

        # ---- fault latch and armed bit
        if fault == 1:
            n_fl = 1
        else:
            clr = _and(self.armed, _eq(PWMFC, FC_CLEAR))
            if clr is None:
                n_fl = 0 if self.fl == 0 else None
            elif clr == 1:
                n_fl = 0
            else:
                n_fl = self.fl
        if PWMFC is None:
            n_armed = None
        elif PWMFC == FC_ARM:
            n_armed = 1
        elif PWMFC == FC_CLEAR:
            n_armed = 0
        else:
            n_armed = self.armed

        # ---- raw interrupt status (IC value from before the edge)
        bits = []
        for i, flag in enumerate((TO, MX, MY)):
            icb, rb = _bit(self.IC, i), _bit(self.RIS, i)
            if icb is None:
                nb = None
            elif icb == 1:
                nb = 0
            elif flag == 1:
                nb = 1
            elif flag == 0:
                nb = rb
            else:
                nb = 1 if rb == 1 else None
            bits.append(nb)
        n_ris = None if None in bits else bits[0] | (bits[1] << 1) | (bits[2] << 2)

        # ---- APB register writes
        n_regs = {name: getattr(self, name) for name in self._HOLD_REGS}
        n_ic = 0  # IC becomes 0 at every edge that does not write it
        if wr and addr in self._WRITE_MAP:
            name, width = self._WRITE_MAP[addr]
            val = wdata & ((1 << width) - 1)
            if name == "IC":
                n_ic = val
            else:
                n_regs[name] = val

        # ---- commit
        for name, v in n_regs.items():
            setattr(self, name, v)
        self.IC = n_ic
        self.TMR = n_tmr
        self.presc = n_presc
        self.up = n_up
        self.running = n_running
        self.s0, self.s1 = n_s0, n_s1
        self.dt, self.d0 = n_dt, n_d0
        self.os0, self.os1 = n_os0, n_os1
        self.fl, self.armed = n_fl, n_armed
        self.RIS = n_ris
        self.te_copy = TE  # TE copy takes TE at every rising edge
