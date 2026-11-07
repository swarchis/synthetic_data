"""Drive the verified cycle model (scripts/spec_checks/test_oc_sasc_spec.py, classes Fifo and Model; no RTL)
through the exact procedure of four_entry_tx_and_rx_fifos, closed loop (polling empty_o like the test does),
and print the RX FIFO state and rts_o where the test's line 111 reads it.

The two classes are pulled out with ast so cocotb is not needed. Repo code only; no model-written code runs.
    python3 -I results/_audit_sasc_prose/challenge_luna_oc_sasc_3/spec_model_closed_loop.py [reset_edges]
"""
import ast
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "scripts/spec_checks/test_oc_sasc_spec.py"
tree = ast.parse(SRC.read_text())
keep = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name in ("Fifo", "Model")]
ns = {"BREAK": "", "COV": {}}
exec(compile(ast.Module(body=keep, type_ignores=[]), str(SRC), "exec"), ns)
Model = ns["Model"]

RESET_EDGES = int(sys.argv[1]) if len(sys.argv) > 1 else 8
m = Model()
inp = dict(div0=2, div1=1, loop=1, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0)
log = {"edges": 0, "rx_writes": [], "re": []}


def edge(r=1):
    if not r:
        m.areset()
    _, rw = m.edge(r, dict(inp))
    log["edges"] += 1
    if rw:
        log["rx_writes"].append(log["edges"])
    if inp["re_i"]:
        log["re"].append(log["edges"])


def out(name):
    return m.outputs()[name]


# start(): reset held for RESET_EDGES edges, released at a falling edge, then 2 edges
for _ in range(RESET_EDGES):
    edge(0)
for _ in range(2):
    edge()
values = [0x00, 0x5A, 0xC3, 0xFF]
inp["cts_i"] = 1
for v in values:                       # enqueue()
    inp["din_i"], inp["we_i"] = v, 1
    edge()
    inp["we_i"] = 0
    edge()
assert out("full_o") == 1
for _ in range(80):
    edge()
assert out("txd_o") == 1
inp["cts_i"] = 0


def wait_for_rx_byte():
    for _ in range(6000):
        if out("empty_o") == 0:
            return
        edge()
    raise AssertionError("timeout")


def pop():
    v = out("dout_o")
    inp["re_i"] = 1
    edge()
    inp["re_i"] = 0
    edge()
    return v


for v in values[:3]:
    wait_for_rx_byte()
    assert out("dout_o") == v, (out("dout_o"), v)
    assert pop() == v
wait_for_rx_byte()
assert out("dout_o") == values[3]
for _ in range(3):
    edge()
R = m.R
print(f"reset_edges={RESET_EDGES} line111: R.wp={R.wp} R.rp={R.rp} R.gb={R.gb} R.full={R.full} R.empty={R.empty} "
      f"rts_o={out('rts_o')} dout_o={out('dout_o'):#04x} rx_writes_at={log['rx_writes']} re_at={log['re']}")
assert pop() == values[3]
for _ in range(3):
    edge()
print(f"  after line 113-114: empty_o={out('empty_o')} rts_o={out('rts_o')}")
