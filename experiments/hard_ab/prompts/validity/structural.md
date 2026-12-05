# Role: structural checker (1 per design)

Check three things and report every issue you find, with evidence:

1. Register map. Every APB-accessible register in the RTL (each address the read mux or the write decode handles)
   is in spec.md's register map, and every register in the map exists in the RTL at that address, with the fields,
   widths, access types and reset values the spec gives.
2. State. Every state element (each register or memory the RTL keeps across clock edges) serves behavior that
   spec.md describes. Report a second implementation of the same function (two copies where one would do, one of
   which never matters), state that never affects any output, and logic that forces X (explicit x or z assignments,
   or state with no reset whose X can reach an output after reset).
3. Stimulus. diff.json drives only stimulus spec.md allows: compare its clocks, reset, input rules, phases and APB
   settings with the spec's input limits and protocol rules.

For each issue give: which check (1, 2 or 3), the RTL lines or diff.json keys, the spec text it disagrees with (or
the absence of one), a scenario or simulation that shows it where possible, and a suggested fix. Return no issues if
you find none. You may run simulations.
