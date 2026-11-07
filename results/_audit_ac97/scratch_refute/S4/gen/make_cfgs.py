import json, copy, sys
from pathlib import Path
S4 = Path(sys.argv[1])
base = json.loads(Path(sys.argv[2]).read_text())

# Writes to words 0..7 pulse rf_we in the ACK cycle; each is followed at once by a read
# (register, INTS read-clear, input FIFO pops), and alternating chains of the same.
W = {0: 0, 4: 84214017, 8: 2313, 12: 591105, 16: 2154968700, 20: 536870911, 24: "R", 28: "R"}
reads = [0, 4, 8, 12, 16, 20, 24, 28, 56, 60, 64, 32, 68, 124]
seqs = []
for a, d in W.items():
    for r in reads:
        seqs.append({"weight": 1, "steps": [[a, d], ["read", r]]})
chain = []
for i, (a, d) in enumerate(W.items()):
    chain += [[a, d], ["read", reads[i % len(reads)]], ["read", 24]]
seqs.append({"weight": 6, "steps": chain})
seqs.append({"weight": 4, "steps": [[20, 536870911], ["read", 24], [4, 84214017], ["read", 56], [8, 2313], ["read", 60],
                                     [12, 591105], ["read", 64], [16, 2154968700], ["read", 16], [24, 0], ["read", 24]]})
seqs.append({"weight": 3, "steps": [["read", 24], [28, "R"], ["read", 24], [0, 0], ["read", 0], ["read", 56]]})
# keep output FIFOs fed and give the codec side time to fill input FIFOs
seqs.append({"weight": 4, "steps": [[32, "R"], [36, "R"], [40, "R"], [44, "R"], [48, "R"], [52, "R"]]})
seqs.append({"weight": 2, "steps": [["idle", 40]]})
seqs.append({"weight": 2, "steps": [["idle", 1], [4, 84214017], ["read", 24], ["idle", 1], [20, 536870911], ["read", 56]]})

def cfg(p_seq, ack=True, cycles=40000, runs=3):
    c = copy.deepcopy(base)
    wb = c["wishbone"]
    wb["sequences"] = seqs
    wb["p_sequence"] = p_seq
    if not ack:
        wb.pop("ack", None)
    c["cycles"], c["runs"], c["timeout"] = cycles, runs, 1500
    return c

out = {
    "dir_legal_seq": cfg(1.0),                 # legal: hold until ACK, every transfer from the scripts
    "dir_legal_mix": cfg(0.5),                 # legal: scripts mixed with the hidden config's random traffic
    "dir_illegal_fixed2": cfg(1.0, ack=False), # ILLEGAL on purpose: drops the bus in the ACK cycle (1-cycle gap)
}
for name, c in out.items():
    (S4 / name).mkdir(exist_ok=True)
    (S4 / name / "diff.json").write_text(json.dumps(c, indent=1))
    print(name, "sequences:", len(c["wishbone"]["sequences"]), "ack" in c["wishbone"], c["cycles"], c["runs"])
