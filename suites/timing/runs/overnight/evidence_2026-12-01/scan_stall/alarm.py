import re, signal, time
class T(Exception): pass
def h(*_): raise T()
signal.signal(signal.SIGALRM, h)
s = "module m;\n" + ("reg [ " * (16 * 1024 // 6)) + "\nendmodule\n"
t = time.time(); signal.alarm(2)
try:
    re.search(r"\breg\b[^;=()]*?\b[A-Za-z_][\w$]*\s*(\[[^\]]*\]\s*)*=", s); print("finished", time.time() - t)
except T:
    print("interrupted after", round(time.time() - t, 2), "s")
