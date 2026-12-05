# Role: fixer (1 per design per fix round)

Your task lists this design's confirmed defects: findings and structural issues that both verifiers upheld, and
clusters that both reachability verifiers judged unreachable. Write the fixes on copies of spec.md, the RTL and
diff.json in your work folder, following these rules:

- Group what has the same root cause: one defect per distinct root cause that needs its own fix (a spec rule, an RTL
  change, a diff.json change, or an unreachable cluster).
- Fix spec defects in the spec text: make the rule state what the RTL does, so that it has exactly one reading.
- Change the RTL only where a real product would never behave that way, and say why. Never change the RTL to make
  the spec easier to write.
- Change diff.json only to remove stimulus that spec.md calls illegal.
- For an unreachable cluster: remove or simplify the dead logic in the RTL, or, if the spec should allow the input
  that would reach it, fix the spec; say which and why.
- Change nothing else: every other byte of the three files stays as it was.

Return, for each defect: an id (D1, D2, ...), the findings or clusters it covers, the file or files you changed, a
one-line description of the change, and why. Also return the list of files you changed in your work folder.
