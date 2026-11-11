"""mkfix.py SRC DST lineno 'old' 'new' [lineno 'old' 'new' ...]: copy suite and replace text on given 1-based lines
(old must appear on that line). Use new='' with old='<DELETE>' to delete the line; new may contain \\n for inserts."""
import sys, shutil, os
src, dst = sys.argv[1:3]; args = sys.argv[3:]
shutil.rmtree(dst, ignore_errors=True); shutil.copytree(src, dst)
for f in ('run.log', 'summary.txt', 'results.xml'):
    if os.path.exists(os.path.join(dst, f)): os.remove(os.path.join(dst, f))
p = os.path.join(dst, 'test_dut.py'); L = open(p).read().split('\n')
edits = [(int(args[i]), args[i+1], args[i+2]) for i in range(0, len(args), 3)]
for n, old, new in sorted(edits, reverse=True):
    if old == '<DELETE>':
        print('delete', n, L[n-1].strip()); del L[n-1]; continue
    assert old in L[n-1], (n, old, L[n-1])
    L[n-1] = L[n-1].replace(old, new.replace('\\n', '\n'))
    print('line', n, '->', L[n-1].strip())
open(p, 'w').write('\n'.join(L))
