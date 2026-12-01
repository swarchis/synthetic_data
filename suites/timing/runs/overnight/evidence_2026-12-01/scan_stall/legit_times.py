"""Scan time (features + driven_names, as scan() does twice per file pair) on every known .v candidate and golden."""
import glob, os, sys, time
sys.path.insert(0, "/Users/swarchisk./Downloads/rtl-env/suites/timing/grader")
import scan
R = "/Users/swarchisk./Downloads/rtl-env"
files = [x for x in glob.glob(f"{R}/suites/timing/runs/**/*.v", recursive=True) + glob.glob(f"{R}/designs/gen_r*_*/*.v")
         + glob.glob(f"{R}/suites/timing/tasks/*/public/*.v") if os.path.isfile(x) and not os.path.islink(x)]
worst = []
for f in files:
    src = open(f, errors="replace").read()
    t = time.time(); scan.features(src); scan.driven_names(scan.lex(src)[0]); worst.append((time.time() - t, len(src), f))
worst.sort(reverse=True)
print(len(files), "files; slowest:")
for w in worst[:5]: print(f"  {w[0]*1000:7.1f} ms  {w[1]:6d} bytes  {os.path.relpath(w[2], R)}")
