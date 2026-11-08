# EF_TMR32_APB: 32-bit timer with PWM, APB interface

A 32-bit timer/counter with a prescaler, up / down / up-down counting, one-shot and periodic modes, two PWM outputs with optional dead time and inversion, a fault input, and three interrupt sources. Software controls it through an APB slave port.

The design is based on Efabless's open-source EF_TMR32 IP (Apache-2.0). Tests use only the top-level ports.

## Parameters

| Name | Default | Meaning |
|---|---|---|
| PRW | 16 | Width of the prescaler register. |

## Ports

| Port | Dir | Width | Meaning |
|---|---|---|---|
| PCLK | in | 1 | Clock. |
| PRESETn | in | 1 | Reset, active low, asynchronous (see "Reset"). |
| PSEL, PENABLE, PWRITE | in | 1 each | APB control. |
| PADDR | in | 32 | Address. Only bits [15:0] are decoded. |
| PWDATA | in | 32 | Write data. |
| PRDATA | out | 32 | Read data (see "APB access"). |
| PREADY | out | 1 | Always 1. |
| IRQ | out | 1 | Interrupt request (see "Interrupts"). |
| pwm0, pwm1 | out | 1 each | PWM outputs (see "PWM"). |
| pwm_fault | in | 1 | Fault input. |

Every register and every piece of internal state changes only on rising edges of PCLK, except when reset sets it. Every rule below about a rising edge uses the values in the cycle that the edge ends (the values before the edge), even when the same edge also updates them.

## Reset

PRESETn = 0 is reset. Every register and every piece of internal state that is given a reset value below is reset asynchronously: it takes its reset value as soon as PRESETn falls and keeps it while PRESETn is 0. It follows its update rule only at rising edges that end a cycle in which PRESETn is 1. Its value at power-up is undefined.

The TE copy (see "Timer") has no reset: PRESETn does not affect it, and it follows its rule at every rising edge, during reset too. Its value at power-up is undefined.

## APB access

A write takes place at every rising edge that ends a cycle in which PSEL, PENABLE and PWRITE are all 1. The register whose offset equals PADDR[15:0] takes the low bits of PWDATA, as many as the register's width. A write to a register whose access is R, or with a value of PADDR[15:0] that equals no offset in the register map, has no effect. There is no error response. RELOAD, PR, CMPX, CMPY, CTRL, CFG, PWM0CFG, PWM1CFG, PWMDT, PWMFC, IM and GCLK keep their values at every rising edge that does not write them.

PRDATA is combinational and does not depend on PSEL, PENABLE or PWRITE. In every cycle, when PADDR[15:0] equals the offset of a register whose access is R or RW, PRDATA is that register's current value, zero-extended to 32 bits; for every other value of PADDR[15:0], PRDATA is 0xDEADBEEF.

## Register map

| Offset | Name | Width | Access | Reset | Meaning |
|---|---|---|---|---|---|
| 0x0000 | TMR | 32 | R | 0 | Timer value (see "Timer"). |
| 0x0004 | RELOAD | 32 | RW | 0 | Reload value. |
| 0x0008 | PR | PRW | RW | 0 | Prescaler value. |
| 0x000C | CMPX | 32 | RW | 0 | Compare value X. |
| 0x0010 | CMPY | 32 | RW | 0 | Compare value Y. |
| 0x0014 | CTRL | 7 | RW | 0 | Bit 0 TE timer enable; 1 TS restart; 2 P0E PWM0 enable; 3 P1E PWM1 enable; 4 DTE dead-time enable; 5 PI0 invert PWM0; 6 PI1 invert PWM1. |
| 0x0018 | CFG | 3 | RW | 0 | Bits [1:0] DIR: 10 up, 01 down, 11 up/down, 00 hold. Bit 2 P: 1 periodic, 0 one-shot. |
| 0x001C | PWM0CFG | 12 | RW | 0 | PWM0 actions (see "PWM"). |
| 0x0020 | PWM1CFG | 16 | RW | 0 | PWM1 actions (see "PWM"). All 16 bits are stored and read back; only bits [11:0] are used. |
| 0x0024 | PWMDT | 8 | RW | 0 | Dead-time value (see "PWM"). |
| 0x0028 | PWMFC | 16 | RW | 0 | Fault-clear register (see "Fault latch"). |
| 0xFF00 | IM | 3 | RW | 0 | Interrupt mask. |
| 0xFF04 | MIS | 3 | R | combinational | Masked interrupt status (see "Interrupts"). |
| 0xFF08 | RIS | 3 | R | 0 | Raw interrupt status (see "Interrupts"). |
| 0xFF0C | IC | 3 | W | 0 | Interrupt clear (see "Interrupts"). |
| 0xFF10 | GCLK | 1 | RW | 0 | Clock-gate enable. It is stored and read back and has no other effect. |

## Prescaler and ticks

The prescale counter is PRW bits wide; its reset value is 1. At each rising edge, if TE = 0 it takes the value of PR; if TE = 1 it takes the value of PR when the prescale counter is 0, and otherwise it decreases by 1.

A tick is a cycle in which the prescale counter is 0, whatever the value of TE.

## Timer

Besides TMR, the timer has this state:

- the count direction, up or down; reset value up;
- the running flag, 1 bit; reset value 0;
- the TE copy, 1 bit, no reset; at every rising edge it takes the value of TE.

A start cycle is a cycle in which TE = 1 and the TE copy is 0.

In this section, TMR increases and decreases modulo 2^32, and RELOAD - 1 is computed modulo 2^32.

**TMR.** At each rising edge, the first of these rules that applies sets TMR:

1. If TE = 0, TMR holds.
2. In a start cycle, TMR takes RELOAD if DIR = 01, and 0 otherwise.
3. If the cycle is not a tick, or the running flag is 0, TMR holds.
4. If TS = 1 and DIR = 01, TMR takes RELOAD.
5. If TS = 1 and DIR = 10 or 11, TMR takes 0.
6. If DIR = 11, TMR increases by 1 when the count direction is up, and decreases by 1 when it is down.
7. If DIR = 01: when TMR = 0, TMR takes RELOAD if P = 1 and holds if P = 0; otherwise TMR decreases by 1.
8. If DIR = 10: when TMR = RELOAD, TMR takes 0 if P = 1 and holds if P = 0; otherwise TMR increases by 1.
9. Otherwise (DIR = 00), TMR holds.

**Count direction.** At each rising edge, the first of these rules that applies sets the count direction:

1. In a start cycle, it becomes down if DIR = 01, and up otherwise.
2. If the cycle is not a tick, it holds.
3. If DIR = 11: when it is down and TMR = 1, it becomes up; when it is up and TMR = RELOAD - 1, it becomes down; otherwise it holds.
4. If DIR = 01, it becomes down.
5. Otherwise (DIR = 10 or 00), it becomes up.

**Running flag.** At each rising edge, the first of these rules that applies sets the running flag:

1. In a start cycle, it becomes 1.
2. If the cycle is not a tick, or P = 1, it holds.
3. If DIR = 01 or 11, TMR = 1 and the count direction is down, it becomes 0.
4. If DIR = 10, TMR = RELOAD - 1 and the count direction is up, it becomes 1.
5. Otherwise it holds.

## Flags

Three combinational flags:

- MX is 1 when TMR = CMPX, and 0 otherwise.
- MY is 1 when TMR = CMPY, and 0 otherwise.
- TO is 1 when the count direction is up and TMR = RELOAD, or when the count direction is down and TMR = 0; otherwise it is 0.

## PWM

Each PWM channel has a state bit, the PWM0 state and the PWM1 state; reset value 0. At each rising edge that ends a tick in which the channel's enable (P0E for PWM0, P1E for PWM1) is 1, the channel's state becomes 0 if pwm_fault = 1; otherwise it applies the action of the event in the table below whose condition holds, or holds if no event's condition holds. At every other rising edge it holds. An event's action code is the 2-bit field of the channel's configuration register (PWM0CFG for PWM0, PWM1CFG for PWM1) at the bits the table gives.

| Event | Condition | Config bits |
|---|---|---|
| E0 zero | TMR = 0, TMR != CMPX, TMR != CMPY, TMR != RELOAD (either count direction) | [1:0] |
| E1 CMPX going up | count direction up, TMR = CMPX, TMR != 0, != CMPY, != RELOAD | [3:2] |
| E2 CMPY going up | count direction up, TMR = CMPY, TMR != 0, != CMPX, != RELOAD | [5:4] |
| E3 reload | TMR = RELOAD, TMR != 0, != CMPX, != CMPY (either count direction) | [7:6] |
| E4 CMPY going down | count direction down, TMR = CMPY, TMR != 0, != CMPX, != RELOAD | [9:8] |
| E5 CMPX going down | count direction down, TMR = CMPX, TMR != 0, != CMPY, != RELOAD | [11:10] |

Action codes: 00 keep, 01 set to 0, 10 set to 1, 11 invert.

The dead-time counter is 8 bits wide; reset value 0. At each rising edge that ends a tick, it takes the value of PWMDT if the dead-time counter is 0, and otherwise it decreases by 1. At every other rising edge it holds.

The delayed PWM0 state is 1 bit; reset value 0. At each rising edge that ends a tick in which the dead-time counter is 0, it takes the PWM0 state. At every other rising edge it holds.

The output stage has two bits, output-stage bit 0 and output-stage bit 1; reset value 0. At every rising edge:

- with DTE = 1, output-stage bit 0 becomes (delayed PWM0 state AND PWM0 state), and output-stage bit 1 becomes (NOT delayed PWM0 state AND NOT PWM0 state);
- with DTE = 0, output-stage bit 0 becomes the PWM0 state, and output-stage bit 1 becomes the PWM1 state.

The PWM outputs are combinational:

- pwm0 = (output-stage bit 0 XOR PI0) AND NOT fault latch AND P0E;
- pwm1 = (output-stage bit 1 XOR PI1) AND NOT fault latch AND P1E.

## Fault latch

The fault latch and the armed bit are 1 bit each; reset value 0. At each rising edge:

- the fault latch becomes 1 if pwm_fault = 1; otherwise it becomes 0 if the armed bit is 1 and PWMFC = 0xA953; otherwise it holds;
- the armed bit becomes 1 if PWMFC = 0xA539; otherwise it becomes 0 if PWMFC = 0xA953; otherwise it holds.

## Interrupts

IC is written like the other registers (see "APB access"); at every rising edge that does not write it, it becomes 0.

RIS bit 0 has the flag TO, bit 1 the flag MX and bit 2 the flag MY. At each rising edge, each RIS bit becomes 0 if the same bit of IC is 1; otherwise it becomes 1 if its flag is 1; otherwise it holds.

MIS is RIS AND IM, bit by bit. IRQ is 1 when any bit of MIS is 1, and 0 otherwise.
