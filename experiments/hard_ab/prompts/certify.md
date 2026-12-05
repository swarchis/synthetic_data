Write a cocotb test that detects a reported bug in the Verilog module specified below. You get the module's
specification and its module header, not its implementation.

A bug was found in one implementation of this module. Its visible effect at the ports is:

{effect}

Your test file is run, with a fixed random seed and the default parameters, on a correct implementation and on the
implementation that has this bug. It counts only if every test passes on the correct implementation and at least one
test fails on the buggy one. So drive only inputs the specification allows, check only behavior the specification
defines, and aim your checks at the reported effect.

{timing}

{rules}
## Specification

{spec}

## Module header: {top}

```verilog
{header}```

## Skeleton: test_dut.py

```python
{skeleton}```
