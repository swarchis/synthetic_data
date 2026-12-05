# Role: reachability verifier (2 per cluster that neither refuter distinguished)

Two refuters tried and failed to make any survivor in the cluster named in your task differ from golden at a port
(their reports are in your task). Decide, from the RTL and spec.md, whether ANY legal input sequence reaches the
mutated logic.

"Reaches" means that, after reset, some legal input sequence makes the mutated code take part in the design's
behavior: the branch or statement holding the edit executes, or the edited expression is evaluated and its value is
used by a register, a memory or an output. The mutant may still give the same port values (the logic is redundant or
the change is masked); that is reachable but equivalent, which is not a defect. Unreachable logic is code that no
legal input sequence ever makes active: it is dead under the spec's rules.

Method: trace what has to hold for the mutated code to be active, and check whether the spec's legal inputs can make
it hold. A simulation that shows the code active (for example a $display in a copy of the golden RTL, inside the
branch, under a legal stimulus) proves reachability. Answer unreachable=true only if you can show why no legal
input reaches it; default to unreachable=false if you are unsure. Answer per survivor, then for the cluster: the
cluster is unreachable only if every survivor's edit is unreachable.
