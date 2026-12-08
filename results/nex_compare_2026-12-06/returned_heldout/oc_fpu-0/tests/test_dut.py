import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from random import Random


def bits_integer(value):
    if value == 0:
        return 0
    sign = 0x80000000 if value < 0 else 0
    value = abs(value)
    exponent = value.bit_length() - 1
    return sign | ((exponent + 127) << 23) | ((value << (23 - exponent)) & 0x7fffff)


def expected_integer(op, mode, a, b):
    if op == 0:
        result = a + b
        negative_zero = result == 0 and mode == 3 and (a != 0 or b != 0)
    elif op == 1:
        result = a - b
        negative_zero = result == 0 and mode == 3
    elif op == 2:
        result = a * b
        negative_zero = result == 0 and ((a < 0) != (b < 0))
    else:
        result = abs(a) // abs(b)
        if (a < 0) != (b < 0):
            result = -result
        negative_zero = result == 0 and ((a < 0) != (b < 0))
    out = bits_integer(result) | (0x80000000 if negative_zero else 0)
    return (out, 0, 0, 0, 0, 0, 0, int(result == 0), 0)


@cocotb.test()
async def pipelined_exact_arithmetic(dut):
    """Check different operations and rounding modes in consecutive cycles."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    rng = Random(9827)
    vectors = []
    for mode in range(4):
        for a in range(-9, 10):
            for op in range(4):
                b = rng.randint(-9, 9)
                if op == 3:
                    b = rng.choice([-3, -2, -1, 1, 2, 3])
                    a = b * rng.randint(-8, 8)
                vectors.append((op, mode, bits_integer(a), bits_integer(b), expected_integer(op, mode, a, b)))
    # Exact halfway case: 1 + 2^-24; the inexact flag must accompany it.
    for mode, result in enumerate((0x3f800000, 0x3f800000, 0x3f800001, 0x3f800000)):
        vectors.append((0, mode, 0x3f800000, 0x33800000, (result, 0, 0, 0, 1, 0, 0, 0, 0)))
    # Single-NaN sign and canonical payload are specified.
    vectors.extend([
        (0, 0, 0xffc12345, 0x3f800000, (0xffc00001, 0, 0, 1, 0, 0, 0, 0, 0)),
        (2, 0, 0x3f800000, 0x7fc01234, (0x7fc00001, 0, 0, 1, 0, 0, 0, 0, 0)),
        (3, 0, 0x3f800000, 0x00000000, (0x7f800000, 1, 0, 0, 0, 0, 0, 0, 1)),
    ])
    queue = []
    for op, mode, a, b, expected in vectors + [(0, 0, 0, 0, expected_integer(0, 0, 0, 0))] * 3:
        await FallingEdge(dut.clk)
        dut.fpu_op.value = op
        dut.rmode.value = mode
        dut.opa.value = a
        dut.opb.value = b
        queue.append(expected)
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if len(queue) >= 4:
            want = queue.pop(0)
            got = (int(dut.out.value), int(dut.inf.value), int(dut.snan.value),
                   int(dut.qnan.value), int(dut.ine.value), int(dut.overflow.value),
                   int(dut.underflow.value), int(dut.zero.value), int(dut.div_by_zero.value))
            assert got == want, f"pipeline result {got} expected {want}"


@cocotb.test()
async def special_values_and_rounding(dut):
    """Directed boundary cases, with unspecified invalid-NaN sign masked."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    vectors = []
    for mode in range(4):
        neg = 0x80000000 if mode == 3 else 0
        vectors.extend([
            (0, mode, 0x00800000, 0x807fffff, 1, 0, (0, 0, 0, 0, 0, 0, 0, 0)),
            (1, mode, 0x00800000, 1, 0x007fffff, 0, (0, 0, 0, 0, 0, 0, 0, 0)),
            (1, mode, 0x40400000, 0x40400000, neg, 0, (0, 0, 0, 0, 0, 0, 1, 0)),
            (2, mode, 0x80000000, 0x40000000, 0x80000000, 0, (0, 0, 0, 0, 0, 0, 1, 0)),
            (3, mode, 0xbf800000, 0, 0xff800000, 0, (1, 0, 0, 0, 0, 0, 0, 1)),
            (3, mode, 0x3f800000, 0xff800000, 0x80000000, 0, (0, 0, 0, 0, 0, 0, 1, 0)),
            (0, mode, 0x7f800000, 0x3f800000, 0x7f800000, 0, (1, 0, 0, 0, 0, 0, 0, 0)),
            (0, mode, 0xff800001, 0x3f800000, 0xffc00001, 0, (0, 1, 1, 0, 0, 0, 0, 0)),
            (2, mode, 0, 0x7f800000, 0x7fc00001, 1, (0, 0, 1, 0, 0, 0, 0, 0)),
        ])
        rounded = 0x7f800000 if mode in (0, 2) else 0x7f7fffff
        vectors.append((0, mode, 0x7f7fffff, 0x7f7fffff, rounded, 0,
                        (int(rounded == 0x7f800000), 0, 0, 1, 1, 0, 0, 0)))
        rounded = 0xbf800001 if mode == 3 else 0xbf800000
        vectors.append((0, mode, 0xbf800000, 0xb3800000, rounded, 0,
                        (0, 0, 0, 1, 0, 0, 0, 0)))
    # Normal-range inexact results and IEEE ties with an odd low bit.
    for mode in range(4):
        one_third = 0x3eaaaaab if mode in (0, 2) else 0x3eaaaaaa
        neg_third = 0xbeaaaaab if mode in (0, 3) else 0xbeaaaaaa
        product = 0x3f800003 if mode == 2 else 0x3f800002
        tie = 0x3f800002 if mode in (0, 2) else 0x3f800001
        inexact = (0, 0, 0, 1, 0, 0, 0, 0)
        vectors.extend([
            (3, mode, 0x3f800000, 0x40400000, one_third, 0, inexact),
            (3, mode, 0xbf800000, 0x40400000, neg_third, 0, inexact),
            (2, mode, 0x3f800001, 0x3f800001, product, 0, inexact),
            (0, mode, 0x3f800001, 0x33800000, tie, 0, inexact),
            (3, mode, 0, 0x80000000, 0x7fc00001, 1, (0, 0, 1, 0, 0, 0, 0, 0)),
            (2, mode, 0xff800000, 0, 0x7fc00001, 1, (0, 0, 1, 0, 0, 0, 0, 0)),
            (1, mode, 0x3f800000, 0xff800001, 0xffc00001, 0, (0, 1, 1, 0, 0, 0, 0, 0)),
            (3, mode, 0x7fc00002, 0xff800001, 0x7fc00001, 1, (0, 1, 1, 0, 0, 0, 0, 0)),
            (2, mode, 0xbf800000, 0x7f800000, 0xff800000, 0, (1, 0, 0, 0, 0, 0, 0, 0)),
        ])
    queue = []
    padding = (0, 0, 0, 0, 0, 0, (0, 0, 0, 0, 0, 0, 1, 0))
    for op, mode, a, b, result, mask_sign, flags in vectors + [padding] * 3:
        await FallingEdge(dut.clk)
        dut.fpu_op.value = op
        dut.rmode.value = mode
        dut.opa.value = a
        dut.opb.value = b
        queue.append((result, mask_sign, flags, op, mode, a, b))
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        if len(queue) >= 4:
            expected, mask, expected_flags, operation, rounding, x, y = queue.pop(0)
            actual = int(dut.out.value)
            if mask:
                actual &= 0x7fffffff
            got_flags = (int(dut.inf.value), int(dut.snan.value), int(dut.qnan.value),
                         int(dut.ine.value), int(dut.overflow.value), int(dut.underflow.value),
                         int(dut.zero.value), int(dut.div_by_zero.value))
            assert actual == expected and got_flags == expected_flags, (
                f"op={operation} mode={rounding} a={x:#x} b={y:#x}: "
                f"got {actual:#x} {got_flags}, expected {expected:#x} {expected_flags}")
