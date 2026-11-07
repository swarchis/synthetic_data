# USB 1.1 function core: mapped, not built (2026-11-07)

Candidate next design: Rudolf Usselmann's OpenCores USB 1.1 function core (`usb1_funct`, commit bc57a9b) with his
PHY (`usb_phy`, commit 7df8e0f), copied here read-only from github.com/freecores. Same permissive notice as the
SASC and AC'97 cores (use and distribution without restriction, notice kept). CVDP check: no Usselmann or `usb1_`
code in CVDP; its only USB design is an unrelated MIT core (ulixxe/usb_cdc).

Four agents mapped the core (notes/phy.md, packet.md, engine.md, ctrl.md; claims cite file:line, many checked in
simulation) and a fifth wrote a build plan (notes/PLAN.md). Headlines:

- **It does not build as shipped:** the EP0 FIFO module `generic_fifo_sc_a` is in a different OpenCores project.
  The plan recommends an in-house replacement with the same ports (decision D1) instead of downloading it.
- **The original logic has many quirks and bugs** that a fair spec must state: the control endpoint desyncs after
  any corrupted or foreign control transfer until a bus reset; STALL is sent on the *next* handshake of any
  endpoint; GET_STATUS returns its bytes reversed; tokens to endpoints 8-15 reuse stale state; a mistimed end of
  packet leaves the receiver stuck until a long SE0.
- **The checker needs a reactive USB host driver** (bit-exact NRZI, stuffing, CRC5/16, EOP; transaction sequencer;
  application FIFO models) and a small harness change (previous-cycle feedback).

**Effort: 10.5 to 15 focused days** (about 5 to 8 times the AC'97), mainly the host driver and the spec-check model.
Seven decisions (D1-D7, table at the top of notes/PLAN.md) need the founders before starting.

Compared with tonight's spec-style result (experiments/spec_style/README.md: the same chip becomes much harder when
the spec states rules but not their consequences), a cheaper route to hard tasks may be rules-only specs for
existing designs, validated by independent readers. That is a decision for the founders.
