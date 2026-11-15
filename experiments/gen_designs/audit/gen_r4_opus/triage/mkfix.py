"""mkfix.py SRC DST 'old' 'new' ['old' 'new' ...]: copy a suite dir and apply exact replacements (each must match)."""
import sys, shutil, os
src, dst, *pairs = sys.argv[1:]
os.makedirs(dst, exist_ok=True)
for f in ("Makefile", "design.v"): shutil.copy(f"{src}/{f}", f"{dst}/{f}")
s = open(f"{src}/test_dut.py").read()
for o, n in zip(pairs[::2], pairs[1::2]):
    c = s.count(o); assert c >= 1, ("no match", o)
    s = s.replace(o, n)
open(f"{dst}/test_dut.py", "w").write(s)
