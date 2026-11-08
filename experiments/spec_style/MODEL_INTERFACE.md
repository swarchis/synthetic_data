# Cycle-model interface

Write one Python 3 file (standard library only) that defines `class Model` with these methods:

```python
class Model:
    def __init__(self): ...
    def eval(self, inp): ...   # returns a dict
    def edge(self, inp): ...
```

The design has one clock; everything happens on its rising edge unless the spec says otherwise. A harness
simulates the design cycle by cycle and calls your model like this:

1. Shortly after a falling clock edge, new values are applied to every input port except the clock. They stay
   constant until the next falling edge.
2. The harness calls `eval(inp)`. `inp` is a dict `{input port name: int}` with every input port except the
   clock, the reset input included. Multi-bit values are unsigned ints (bit i of the port is bit i of the int).
   Return a dict `{output port name: value}` giving the value of every output port in this cycle, that is, after
   the new inputs have been applied and before the next rising edge. Outputs that depend combinationally on
   inputs must use `inp`. If the spec describes anything that happens asynchronously, as soon as an input
   changes (for example an asynchronous reset), apply it to your state here: the inputs in `inp` were just
   applied. Use `None` for an output whose value the spec leaves undefined or that you cannot know (for example
   before the first reset, or when it depends on storage that was never written).
3. At the rising edge that ends the cycle, the harness calls `edge(inp)` with the same dict. Update your state
   exactly as the design does on that edge.

`eval` is called exactly once before each `edge`. The simulation starts with every register in an unknown
state; your model is first told about a reset through `inp`. Outputs are compared only after the first reset.
Keep unknown state as `None` (or otherwise track it) so that you never report a value the spec does not
determine.

Write only the model file. Do not look for or read any other file than the spec you were given and this note.
