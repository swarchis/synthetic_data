import sys, re, xml.etree.ElementTree as ET
d = sys.argv[1]
code = open(f"{d}/test_dut.py").read().splitlines()
for c in ET.parse(f"{d}/results.xml").iter("testcase"):
    b = c.find("failure") if c.find("failure") is not None else c.find("error")
    if b is None: continue
    txt = (b.get("message") or "") + "\n" + (b.text or "")
    lines = [int(x) for x in re.findall(r'test_dut\.py", line (\d+)', txt)]
    print("##", c.get("name"), "lines", lines[-3:])
    print("  ", (b.get("message") or "")[:300])
    if lines:
        L = lines[-1]
        for k in range(max(1, L-3), L+1): print("    %5d %s" % (k, code[k-1][:150]))
