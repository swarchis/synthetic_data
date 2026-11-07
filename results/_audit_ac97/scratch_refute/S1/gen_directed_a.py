import json, sys
base = json.load(open(sys.argv[1]))
cfg = json.loads(json.dumps(base))
# more frequent async resets (1-2 cycles) at random points in the 200-cycle cold-reset window
cfg["reset"]["random_rate"] = 0.004
wb = cfg["wishbone"]
# offsets around every prescaler tick (50-cycle period) and the counter's 4th tick (~200 cycles)
ds = sorted(set([1,2,3,4,5,8,13,20,30,40,45,46,47,48,49,50,51,52,53,60,75,90,95,96,97,98,99,100,101,102,
                 103,110,125,140,145,146,147,148,149,150,151,152,153,160,175,190,193,194,195,196,197,198,
                 199,200,201,202,203,204,205,206,210,220,250,260,300]))
seqs = []
for d in ds:
    # cold reset request (CSR bit0) then wait d cycles then read CSR
    seqs.append({"weight": 2, "steps": [[0, 1], ["idle", d], ["read", 0]]})
    # two cold reset requests d cycles apart (restart the count mid-way)
    seqs.append({"weight": 2, "steps": [[0, 1], ["idle", d], [0, 1], ["idle", 230]]})
    # cold reset + resume request together, then again
    seqs.append({"weight": 1, "steps": [[0, 3], ["idle", d], [0, 1]]})
    # back-to-back requests then gap
    seqs.append({"weight": 1, "steps": [[0, 1], [0, 1], ["idle", d], [0, 2], ["idle", 210]]})
wb["sequences"] = seqs
wb["p_sequence"] = 0.5
cfg["cycles"] = 40000
cfg["runs"] = 4
cfg["timeout"] = 1500
json.dump(cfg, open(sys.argv[2], "w"), indent=1)
print(len(seqs), "sequences")
