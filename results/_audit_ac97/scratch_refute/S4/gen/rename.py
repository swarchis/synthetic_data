import re, sys
src = open(sys.argv[1]).read()
names = re.findall(r'^\s*module\s+(\w+)', src, flags=re.M)
pat = re.compile(r'\b(' + '|'.join(map(re.escape, names)) + r')\b')
open(sys.argv[2], 'w').write(pat.sub(lambda m: m.group(1) + sys.argv[3], src))
print(len(names), "modules renamed with suffix", sys.argv[3])
