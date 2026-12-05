# Role: survivor refuter (2 per cluster: one reasoning-led, one search)

Your task names a cluster of survivors. Survivors are mutants of the RTL that the install build did not catch: its
checks, including the differential check with the design's diff.json, saw no difference from golden. A cluster is
the survivors whose edit lies in the same always block, continuous assignment, function or module instance.
survivors/ in your inputs folder has each mutant as <id>.v (the whole mutated RTL) and its change as <id>.diff, and
clusters.json lists each cluster's survivors.

Your job: build a LEGAL stimulus that makes the golden RTL and at least one survivor in your cluster differ at a
top-level port after reset.

- Use scripts/diffcheck.py with your own diff.json, in a folder inside your work folder, or your own cocotb or
  iverilog harness that runs both versions side by side (rename the mutant's modules so both can coexist). Never
  edit the design's diff.json.
- Legal means spec.md allows every input you drive. List the spec rules that constrain the inputs you use, and say
  how your stimulus obeys each one.

Your task names your approach:
- directed (reasoning-led): read the RTL around each mutation and everything that consumes the mutated signal, work
  out exactly what must happen for golden and mutant to differ at a port, then build a directed legal stimulus that
  makes it happen (for example a diff.json with scripted sequences or phases, or your own harness), and run it. If
  you conclude that no legal difference is possible, say exactly why, and still run at least one targeted simulation
  of the closest situation.
- search (broad targeted random search): write several diff.json variants that stress the logic around the
  mutations much harder than the design's diff.json does (more resets, rarer events made frequent, long idle or
  saturated phases, register writes while the function runs, extreme legal input timing, many runs with different
  seeds), and run golden against each mutant on each. Report what you ran and what happened.

Set distinguished=true only if you actually observed a mismatch in a legal simulation after reset. Give the survivor
id, the exact command, the path of the diff.json or harness in your work folder, and the mismatch line, so it can be
rerun. Default to false if you could not demonstrate one.
