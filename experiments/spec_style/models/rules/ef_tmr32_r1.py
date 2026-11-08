"""Cycle-accurate model of EF_TMR32_APB, derived only from spec.md.

Conventions
-----------
* eval(inp): applies the asynchronous reset (PRESETn = 0) to every piece of
  state that has a reset value, then returns the combinational outputs of the
  current cycle.
* edge(inp): the rising edge that ends the cycle. Every rule reads the values
  of the cycle the edge ends (pre-edge state, inputs in `inp`) and all results
  are committed together.
  - In a cycle with PRESETn = 0, all reset-valued state keeps its reset value;
    only the TE copy (no reset) follows its rule (it takes TE, which is CTRL
    bit 0 = 0 during reset).
* Unknown state is None. Before the first reset everything is None. A rule
  that needs an unknown value produces None (conservative, never a guess).
"""

MASK32 = 0xFFFFFFFF
DEADBEEF = 0xDEADBEEF

FAULT_ARM_KEY = 0xA539    # PWMFC value that sets the armed bit
FAULT_CLEAR_KEY = 0xA953  # PWMFC value that clears the armed bit (and the fault latch when armed)


class _Unknown(Exception):
    """A rule needed a value that is not known (None)."""


def _k(v):
    """Return v, or raise _Unknown when it is None."""
    if v is None:
        raise _Unknown()
    return v


def _try(fn):
    """Evaluate fn(); None if it needed an unknown value."""
    try:
        return fn()
    except _Unknown:
        return None


class Model:
    def __init__(self, PRW=16):
        self.PRW = PRW
        self._prmask = (1 << PRW) - 1

        # Writable registers (access RW or W): offset -> (state name, width).
        self._wr = {
            0x0004: ('RELOAD', 32),
            0x0008: ('PR', PRW),
            0x000C: ('CMPX', 32),
            0x0010: ('CMPY', 32),
            0x0014: ('CTRL', 7),
            0x0018: ('CFG', 3),
            0x001C: ('PWM0CFG', 12),
            0x0020: ('PWM1CFG', 16),
            0x0024: ('PWMDT', 8),
            0x0028: ('PWMFC', 16),
            0xFF00: ('IM', 3),
            0xFF0C: ('IC', 3),
            0xFF10: ('GCLK', 1),
        }
        # Readable registers (access R or RW): offset -> state name.
        # IC (0xFF0C) is W only, so it reads as 0xDEADBEEF.
        self._rd = {
            0x0000: 'TMR',
            0x0004: 'RELOAD',
            0x0008: 'PR',
            0x000C: 'CMPX',
            0x0010: 'CMPY',
            0x0014: 'CTRL',
            0x0018: 'CFG',
            0x001C: 'PWM0CFG',
            0x0020: 'PWM1CFG',
            0x0024: 'PWMDT',
            0x0028: 'PWMFC',
            0xFF00: 'IM',
            0xFF04: 'MIS',
            0xFF08: 'RIS',
            0xFF10: 'GCLK',
        }
        # Every piece of state that has a reset value, with that value.
        self._reset_values = {
            # registers
            'TMR': 0, 'RELOAD': 0, 'PR': 0, 'CMPX': 0, 'CMPY': 0,
            'CTRL': 0, 'CFG': 0, 'PWM0CFG': 0, 'PWM1CFG': 0, 'PWMDT': 0,
            'PWMFC': 0, 'IM': 0, 'RIS': 0, 'IC': 0, 'GCLK': 0,
            # internal state
            'PC': 1,      # prescale counter (PRW bits)
            'UP': 1,      # count direction: 1 = up, 0 = down
            'RUN': 0,     # running flag
            'PWM0S': 0,   # PWM0 state
            'PWM1S': 0,   # PWM1 state
            'DTC': 0,     # dead-time counter (8 bits)
            'DLY': 0,     # delayed PWM0 state
            'OS0': 0,     # output-stage bit 0
            'OS1': 0,     # output-stage bit 1
            'FL': 0,      # fault latch
            'ARMED': 0,   # armed bit
        }
        # Power-up: everything undefined. TECOPY (the TE copy) has no reset.
        self.s = {name: None for name in self._reset_values}
        self.s['TECOPY'] = None

    # ------------------------------------------------------------------ reset
    def _apply_reset(self):
        for name, val in self._reset_values.items():
            self.s[name] = val

    # ------------------------------------------------------------ combinational
    def _mis(self, s):
        return _try(lambda: _k(s['RIS']) & _k(s['IM']) & 7)

    def _pwm_out(self, s, os_name, pi_bit, en_bit):
        # pwmN = (output-stage bit N XOR PIN) AND NOT fault latch AND PNE
        def full():
            ctrl = _k(s['CTRL'])
            pi = (ctrl >> pi_bit) & 1
            en = (ctrl >> en_bit) & 1
            return ((_k(s[os_name]) ^ pi) & (1 - _k(s['FL'])) & en) & 1
        v = _try(full)
        if v is not None:
            return v
        # A known 0 operand of the AND still determines the result.
        if s['CTRL'] is not None and ((s['CTRL'] >> en_bit) & 1) == 0:
            return 0
        if s['FL'] == 1:
            return 0
        return None

    def eval(self, inp):
        if inp['PRESETn'] == 0:
            # Asynchronous reset: takes effect as soon as PRESETn is 0.
            self._apply_reset()
        s = self.s
        out = {'PREADY': 1}

        addr = inp['PADDR'] & 0xFFFF
        name = self._rd.get(addr)
        if name is None:
            out['PRDATA'] = DEADBEEF
        elif name == 'MIS':
            out['PRDATA'] = self._mis(s)
        else:
            out['PRDATA'] = s[name]

        mis = self._mis(s)
        out['IRQ'] = None if mis is None else (1 if mis != 0 else 0)
        out['pwm0'] = self._pwm_out(s, 'OS0', 5, 2)
        out['pwm1'] = self._pwm_out(s, 'OS1', 6, 3)
        return out

    # ------------------------------------------------------------ rising edge
    def edge(self, inp):
        s = self.s
        if inp['PRESETn'] == 0:
            # Reset-valued state keeps its reset value at this edge.
            self._apply_reset()
            # The TE copy follows its rule even during reset: it takes TE,
            # i.e. CTRL bit 0, which is held at its reset value 0.
            s['TECOPY'] = s['CTRL'] & 1
            return

        if s['TECOPY'] is None:
            # Whether this is a start cycle may be unknown: evaluate both
            # possibilities and keep only the values they agree on.
            a = self._next(dict(s, TECOPY=0), inp)
            b = self._next(dict(s, TECOPY=1), inp)
            self.s = {k: (a[k] if a[k] == b[k] else None) for k in a}
        else:
            self.s = self._next(s, inp)

    def _next(self, s, inp):
        """Next state from pre-edge state s and the cycle's inputs (PRESETn = 1)."""
        fault = inp['pwm_fault'] & 1

        # ---- pre-edge values (raise _Unknown when needed but unknown)
        def CTRL():
            return _k(s['CTRL'])

        def TE():
            return CTRL() & 1

        def TS():
            return (CTRL() >> 1) & 1

        def P0E():
            return (CTRL() >> 2) & 1

        def P1E():
            return (CTRL() >> 3) & 1

        def DTE():
            return (CTRL() >> 4) & 1

        def DIR():
            return _k(s['CFG']) & 3          # 2 up, 1 down, 3 up/down, 0 hold

        def P():
            return (_k(s['CFG']) >> 2) & 1   # 1 periodic, 0 one-shot

        def TMR():
            return _k(s['TMR'])

        def RELOAD():
            return _k(s['RELOAD'])

        def RELOAD_M1():
            return (RELOAD() - 1) & MASK32

        def UP():
            return _k(s['UP'])

        def RUN():
            return _k(s['RUN'])

        def TICK():
            return _k(s['PC']) == 0

        def START():
            return TE() == 1 and _k(s['TECOPY']) == 0

        # ---- prescale counter
        def n_pc():
            if TE() == 0:
                return _k(s['PR']) & self._prmask
            pc = _k(s['PC'])
            if pc == 0:
                return _k(s['PR']) & self._prmask
            return pc - 1

        # ---- TMR (first rule that applies)
        def n_tmr():
            if TE() == 0:                                   # 1
                return TMR()
            if START():                                     # 2
                return RELOAD() if DIR() == 1 else 0
            if (not TICK()) or RUN() == 0:                  # 3
                return TMR()
            d = DIR()
            if TS() == 1 and d == 1:                        # 4
                return RELOAD()
            if TS() == 1 and d in (2, 3):                   # 5
                return 0
            t = TMR()
            if d == 3:                                      # 6
                return (t + 1) & MASK32 if UP() == 1 else (t - 1) & MASK32
            if d == 1:                                      # 7
                if t == 0:
                    return RELOAD() if P() == 1 else t
                return (t - 1) & MASK32
            if d == 2:                                      # 8
                if t == RELOAD():
                    return 0 if P() == 1 else t
                return (t + 1) & MASK32
            return t                                        # 9 (DIR = 00)

        # ---- count direction (first rule that applies)
        def n_up():
            if START():                                     # 1
                return 0 if DIR() == 1 else 1
            if not TICK():                                  # 2
                return UP()
            d = DIR()
            if d == 3:                                      # 3
                u = UP()
                t = TMR()
                if u == 0 and t == 1:
                    return 1
                if u == 1 and t == RELOAD_M1():
                    return 0
                return u
            if d == 1:                                      # 4
                return 0
            return 1                                        # 5 (DIR = 10 or 00)

        # ---- running flag (first rule that applies)
        def n_run():
            if START():                                     # 1
                return 1
            if (not TICK()) or P() == 1:                    # 2
                return RUN()
            d = DIR()
            if d in (1, 3) and TMR() == 1 and UP() == 0:    # 3
                return 0
            if d == 2 and TMR() == RELOAD_M1() and UP() == 1:  # 4
                return 1
            return RUN()                                    # 5

        # ---- flags (combinational, pre-edge)
        def MX():
            return 1 if TMR() == _k(s['CMPX']) else 0

        def MY():
            return 1 if TMR() == _k(s['CMPY']) else 0

        def TO():
            u = UP()
            t = TMR()
            return 1 if ((u == 1 and t == RELOAD()) or (u == 0 and t == 0)) else 0

        # ---- PWM event (None = no event's condition holds)
        def event():
            t = TMR()
            up = UP() == 1
            z = t == 0
            x = t == _k(s['CMPX'])
            y = t == _k(s['CMPY'])
            r = t == RELOAD()
            if z and not x and not y and not r:
                return 0                                    # E0 zero
            if up and x and not z and not y and not r:
                return 1                                    # E1 CMPX going up
            if up and y and not z and not x and not r:
                return 2                                    # E2 CMPY going up
            if r and not z and not x and not y:
                return 3                                    # E3 reload
            if (not up) and y and not z and not x and not r:
                return 4                                    # E4 CMPY going down
            if (not up) and x and not z and not y and not r:
                return 5                                    # E5 CMPX going down
            return None

        def make_n_pwm(state_name, enable, cfg_name):
            def fn():
                if (not TICK()) or enable() == 0:
                    return _k(s[state_name])
                if fault == 1:
                    return 0
                ev = event()
                if ev is None:
                    return _k(s[state_name])
                code = (_k(s[cfg_name]) >> (2 * ev)) & 3
                if code == 0:
                    return _k(s[state_name])    # keep
                if code == 1:
                    return 0                    # set to 0
                if code == 2:
                    return 1                    # set to 1
                return _k(s[state_name]) ^ 1    # invert
            return fn

        # ---- dead-time counter
        def n_dtc():
            dtc = _k(s['DTC'])
            if not TICK():
                return dtc
            if dtc == 0:
                return _k(s['PWMDT']) & 0xFF
            return dtc - 1

        # ---- delayed PWM0 state
        def n_dly():
            if TICK() and _k(s['DTC']) == 0:
                return _k(s['PWM0S'])
            return _k(s['DLY'])

        # ---- output stage
        def n_os0():
            if DTE() == 1:
                return _k(s['DLY']) & _k(s['PWM0S'])
            return _k(s['PWM0S'])

        def n_os1():
            if DTE() == 1:
                return (1 - _k(s['DLY'])) & (1 - _k(s['PWM0S']))
            return _k(s['PWM1S'])

        # ---- fault latch and armed bit
        def n_fl():
            if fault == 1:
                return 1
            if _k(s['ARMED']) == 1 and _k(s['PWMFC']) == FAULT_CLEAR_KEY:
                return 0
            return _k(s['FL'])

        def n_armed():
            fc = _k(s['PWMFC'])
            if fc == FAULT_ARM_KEY:
                return 1
            if fc == FAULT_CLEAR_KEY:
                return 0
            return _k(s['ARMED'])

        # ---- RIS: bit 0 TO, bit 1 MX, bit 2 MY; clear (IC) beats set (flag)
        def n_ris():
            ic = _k(s['IC'])
            flags = TO() | (MX() << 1) | (MY() << 2)
            return (_k(s['RIS']) | flags) & (~ic) & 7

        n = dict(s)
        n['PC'] = _try(n_pc)
        n['TMR'] = _try(n_tmr)
        n['UP'] = _try(n_up)
        n['RUN'] = _try(n_run)
        n['TECOPY'] = _try(TE)
        n['PWM0S'] = _try(make_n_pwm('PWM0S', P0E, 'PWM0CFG'))
        n['PWM1S'] = _try(make_n_pwm('PWM1S', P1E, 'PWM1CFG'))
        n['DTC'] = _try(n_dtc)
        n['DLY'] = _try(n_dly)
        n['OS0'] = _try(n_os0)
        n['OS1'] = _try(n_os1)
        n['FL'] = _try(n_fl)
        n['ARMED'] = _try(n_armed)
        n['RIS'] = _try(n_ris)
        n['IC'] = 0      # IC becomes 0 at every edge that does not write it

        # ---- APB write (registers not written keep their values: n = dict(s))
        if (inp['PSEL'] & 1) and (inp['PENABLE'] & 1) and (inp['PWRITE'] & 1):
            w = self._wr.get(inp['PADDR'] & 0xFFFF)
            if w is not None:
                reg, width = w
                n[reg] = inp['PWDATA'] & ((1 << width) - 1)
        return n
