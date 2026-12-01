"""Time the real scan.driven_names (imported, not copied) on 'wire ' + '[wire [x] ' * k."""
import sys, time
sys.path.insert(0, "/Users/swarchisk./Downloads/rtl-env/suites/timing/grader")
import scan
for k in [int(x) for x in sys.argv[1].split(",")]:
    body = "wire " + "[wire [x] " * k
    src = "module m(input a);\n" + body + "\nendmodule\n"
    code = scan.lex(src)[0]
    t = time.time(); scan.driven_names(code); dt = time.time() - t
    t = time.time(); scan.features(src); df = time.time() - t
    print(f"{len(src):7d} bytes  driven_names {dt:7.2f} s  features {df:6.2f} s", flush=True)
