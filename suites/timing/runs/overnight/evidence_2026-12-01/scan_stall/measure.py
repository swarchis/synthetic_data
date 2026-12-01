"""Time scan.features + driven_names on hostile inputs of growing size (current scan.py, read-only import)."""
import sys, time
sys.path.insert(0, "/Users/swarchisk./Downloads/rtl-env/suites/timing/grader")
import scan
cases = {"reg [": "reg [ ", "(*": "(* ", "assign": "assign ", "wire [": "wire [ ", "wire": "wire "}
which = sys.argv[1]; sizes = [int(x) for x in sys.argv[2].split(",")]
for kb in sizes:
    unit = cases[which]
    body = unit * (kb * 1024 // len(unit))
    # keep lines short (the text check flags long lines but does not stop the regexes): newline every ~100 chars
    lines, cur = [], ""
    for tok in body.split(" "):
        cur += tok + " "
        if len(cur) > 100: lines.append(cur); cur = ""
    src = "module m(input a);\n" + "\n".join(lines) + "\nendmodule\n"
    t = time.time(); scan.features(src); code = scan.lex(src)[0]; t1 = time.time(); scan.driven_names(code); t2 = time.time()
    print(f"{which!r:10} {kb:4d} KB  features {t1-t:7.2f}s  driven_names {t2-t1:7.2f}s", flush=True)
