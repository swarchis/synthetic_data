"""HELPER, not a reader model. table1.py with one baud-generator prose sentence of designs/oc_sasc/spec.md applied
literally instead of the register table, to measure what that sentence would cost a reader who trusted it.
Pick the reading with TABLE1_ALT (unset = table1 unchanged):

  prose_div1   "With div1 = 0, br_cnt stays 0 and br_clr stays high"  ->  br_cnt = 0, br_clr = 1 whenever div1 = 0
  prose_div0   "with div0 = 0 it [ps_clr] stays high every cycle"     ->  ps = 0, ps_clr = 1 whenever div0 = 0

Result on 2026-11-07, check_model_sasc.py seed 77, 200,000 cycles: unset 0 mismatches; prose_div1 52,586;
prose_div0 269,786. The RTL follows the table (see _table1_directed.py, S1 and S2).

  cd <repo> && docker run --rm --network none -e TABLE1_ALT=prose_div1 \\
      -e MODEL_FILE=/work/experiments/spec_style/models/_table1_prose_readings.py -e PYTHONDONTWRITEBYTECODE=1 \\
      -v "$(pwd)":/work:ro -w /work/experiments/spec_style rtl-env make -f Makefile.check_sasc \\
      SIM_BUILD=/tmp/sb_t1alt COCOTB_RESULTS_FILE=/tmp/r.xml
"""
import os

_ALT = os.environ.get("TABLE1_ALT", "")
_PATCHES = {
    "prose_div1": ("    n['br_clr'] = _eq(br_cnt, div1)\n",
                   "    if div1 == 0:\n        n['br_cnt'], n['br_clr'] = 0, 1\n"),
    "prose_div0": ("    n['ps_clr'] = _eq(ps, div0)\n",
                   "    if div0 == 0:\n        n['ps'], n['ps_clr'] = 0, 1\n"),
}
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "table1.py")) as _f:
    _src = _f.read()
if _ALT:
    _anchor, _extra = _PATCHES[_ALT]
    assert _src.count(_anchor) == 1, _ALT
    _src = _src.replace(_anchor, _anchor + _extra)
exec(compile(_src, f"table1.py[{_ALT or 'unchanged'}]", "exec"), globals())
