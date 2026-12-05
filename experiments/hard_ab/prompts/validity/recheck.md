# Role: re-check reviewer (1 per design after its fixes)

The design was changed to fix confirmed defects. Your task gives the changes as diffs of spec.md, the RTL and
diff.json against the version before the fixes. Review only the changed text: for each change, check that the new
or changed spec text matches the RTL, has one reading, and does not contradict any other rule in spec.md; that an RTL
change does what the change says and nothing else; and that a diff.json change only removes stimulus the spec calls
illegal.

Report findings in the same form as review.md (kind, section, exact quote, RTL lines, explanation, scenario,
suggested fix), about the changed text only. Return no findings if you find none.
