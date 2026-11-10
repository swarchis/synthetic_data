# Overnight experiment: AI-generated designs (2026-11-09)

The run is specified in `RUN_OVERNIGHT.md`; the generator prompt is `generate_prompt.md`. Not run yet.

- 3 rounds (UART, SPI flash controller, timer), one design each from Opus 5.5 and Fable 5.2: 6 designs.
- Gates: compile, lint, synthesize, self-check, at least 40 caught bugs. Up to 3 repair attempts.
- Hardness loop: 4 Terra probe suites; spec disputes go back once; mean strict 75% or more goes back as too easy,
  up to 2 times. Probe suites never count.
- Final: 8 fresh suites each from Opus, Fable and Terra; 40 hidden bugs per design.
- Cost: Terra about $8 expected, hard cap $15 (measured $0.069 per suite). Claude on the Ultra plan, no bill.
- Before launch: start Docker Desktop, keep the Mac plugged in with the lid open.
- Limits: results are unaudited; designs made on the consumer plan stay internal.
