# Suite request ef_psram-0: a cocotb test suite for `EF_PSRAM_CTRL_AHBL`

Write a cocotb test suite for the Verilog module specified in `spec.md`. You get its specification (`spec.md`) and its module header (`module_header.v`), not its implementation.

The suite is run, with a fixed random seed and the default parameters, on a correct
implementation and on many hidden versions that each contain one or more bugs (wrong
operators, constants, conditions, timing, resets, and similar). Your score is the share of
buggy versions in which at least one test fails, but only if every test passes on the correct
implementation; otherwise the score is 0. So check as much of the specified behavior as
precisely as you can, corner cases included, and never check behavior the specification
leaves undefined.

## Files in this folder

| File | What it is |
|---|---|
| `spec.md` | the specification |
| `module_header.v` | the top module's header: its ports and parameters |
| `test_dut_skeleton.py` | a starting test file: clock, reset, input defaults (and bus helpers where the design has one) |
| `tests/` | your answer goes here |

## What to return

Save the complete suite as **`tests/test_dut.py`** (one file). Only that file is graded; any other file in `tests/` is
ignored. Do not change the other files in this folder.

## Work from this folder only

Write the suite from the files in this folder. Do not search for, download, read or run any implementation of this
design, including any open-source original its specification mentions, and do not look for one online. The task
measures how well a suite can be written from the specification alone.

## Rules (the same rules our API models get)

```text
Rules:
- cocotb 2.1 with Icarus Verilog. The top-level module is `EF_PSRAM_CTRL_AHBL`; use its ports as `dut.<port>`.
  Internal signal names are not part of the specification: use top-level ports only.
- Allowed imports, and the only names you may use from each (anything else is refused):
    cocotb: create_task, log, parametrize, pass_test, skipif, start, start_soon, test, top,
    xfail
    cocotb.clock: Clock
    cocotb.triggers: ClockCycles, Combine, Edge, Event, FallingEdge, First, Lock, NextTimeStep,
    NullTrigger, ReadOnly, ReadWrite, RisingEdge, SimTimeoutError, Timer, Trigger, ValueChange,
    gather, select, wait, with_timeout
    cocotb.types: Array, Bit, Logic, LogicArray, Range
    cocotb.handle: Deposit, Force, Freeze, Immediate, Release
    cocotb.utils: get_sim_steps, get_sim_time
    cocotb.queue: LifoQueue, PriorityQueue, Queue, QueueEmpty, QueueFull
    cocotb.task: Task
    random: Random, choice, choices, getrandbits, randint, random, randrange, sample, seed,
    shuffle, uniform
    math: ceil, comb, e, exp, fabs, factorial, floor, gcd, inf, isclose, isqrt, lcm, log, log10,
    log2, perm, pi, pow, prod, sqrt, trunc
    itertools: accumulate, batched, chain, combinations, combinations_with_replacement,
    compress, count, cycle, dropwhile, filterfalse, groupby, islice, pairwise, permutations,
    product, repeat, starmap, takewhile, tee, zip_longest
    collections: ChainMap, Counter, OrderedDict, defaultdict, deque
    functools: cache, cmp_to_key, lru_cache, partial, reduce, total_ordering, wraps
  Banned builtins:
    breakpoint, compile, delattr, eval, exec, exit, format, getattr, globals, hasattr, help,
    input, locals, memoryview, object, open, quit, setattr, type, vars
  Banned attributes on any object:
    ag_code, ag_frame, cr_await, cr_code, cr_frame, f_back, f_builtins, f_code, f_globals,
    f_locals, format, format_map, func_globals, gi_code, gi_frame, gi_yieldfrom, mro, tb_frame,
    tb_next
  Also banned: names or strings containing "__", attributes starting with "_" (except dut._log
  and your own self._x), and any file, OS, or network access. Files that break these rules score 0.
- Each run must finish within 120 seconds of wall-clock time (keep each test to tens of
  thousands of clock cycles). Use with_timeout or cycle limits so a hang fails a test instead.
- Start from the skeleton in `test_dut_skeleton.py`; keep, change, or replace its helpers.
- Save the complete test file as `tests/test_dut.py`.
```

## How it is graded

- Environment: Icarus Verilog 12.0, cocotb 2.1.0, Python 3.12 (Ubuntu 24.04 Docker image).
- Your file runs as `test_dut.py` with this Makefile, once on a correct implementation and once on each of
  the hidden buggy versions (40 for this design), with the design's default parameters and
  `COCOTB_RANDOM_SEED=12345`:

```make
SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES = $(PWD)/design.v
COCOTB_TOPLEVEL = EF_PSRAM_CTRL_AHBL
COCOTB_TEST_MODULES = test_dut
include $(shell cocotb-config --makefiles)/Makefile.sim
```

- Each run gets 120 seconds of wall-clock time. A run that does not finish fails on the correct
  implementation, and does not count as catching a buggy version, so make a hang fail a test instead.
- Strict score: the share of the buggy versions in which at least one test fails, and 0 if any test
  fails on the correct implementation. Partial score: the same share, counting only the tests that pass on the
  correct implementation.
- A file that breaks the rules above is refused and scores 0.
