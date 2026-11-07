# oc_ac97 pre-release checks (2026-11-07)

Evidence from two multi-agent checks, run before any model saw the design. Copies of the RTL were dropped;
every mutant is the one-line change named below, applied to designs/oc_ac97/ac97_top.v.

## Spec review (scratch_review/)

Eight independent reviewers read spec.md against the RTL (two per area: bus/registers, FIFOs/handshake,
AC-link/clock domains, codec access/interrupts/reset), then each merged finding went to two adversarial
verifiers (a spec-reading lens and an RTL/simulation lens). 19 raw findings, 5 distinct; 4 confirmed by
both verifiers, 1 split; all fixed in spec.md:

- F1 (7 reviewers): the CRAC write data [15:0] has no reset, but the spec said every register resets to 0.
  It keeps its value through reset and is sent in slot 2 of every frame. Our own spec check missed this
  because its model (written by the spec's author) already treated the field as unreset.
- F2 (5): two prose summaries of the Wishbone handshake were wrong for a write that follows an
  *unselected* write accepted through the back-to-back exception (the flag rules themselves were right).
- F3 (5): reset release at the same moment as a rising bit clock edge was not defined (the edge is
  already outside reset).
- F4 (1): which cycle's address chooses the written register when the address changes during the ACK
  cycle (the checker's master abandons a transfer when a reset starts) was not stated.
- F5 (1, split): input FIFO writes still store while EN = 0. One verifier showed this follows from the
  rules; a clarifying sentence was added anyway, matching the existing output-FIFO sentence.

## Survivor refutation (scratch_refute/)

Two agents per non-trivial surviving mutant tried to build a legal stimulus that distinguishes it from
golden (one reasoning-led, one broad search; several also ran formal proofs):

- S1 `cnt <= cnt - 1` (cold reset counter): equivalent (state map k -> -k mod 8; formal proof).
- S2 `ints_r[25] <= 1'b0` (i4 overrun interrupt): **distinguished by both agents**. Popping an empty input
  FIFO moves its pointers (allowed), so the wrap-around full compare can read "full" with no data; a pop
  in the one-edge window just before the gate rises makes the handshake write while full. The behavior
  follows from the spec's stated rules (no spec change). The stimulus gained a pop-flood phase and a
  faster bit clock; the hidden checker now catches this mutant and the i6 one in some runs but still
  misses the i3 one in 5 runs, so input-overrun interrupt bugs are only partly covered (documented gap).
- S3 `if(!so_ld) slt10_r <= 0` (slot 10): equivalent (slot 10 only ever holds 0).
- S4 `re2 <= ... & !rf_we`: equivalent (re and rf_we are never both high; formal proof).
- S5 `rdd1` reset moved to `crac_wr`: equivalent (rdd1 is cleared on the first edge after reset, before
  anything reads it; formal proof).
- `csr_r` (three mutants) and `u8 .rst` are trivially equivalent: `csr_r` is never read, and the output
  FIFO's `rst` port is unused.
