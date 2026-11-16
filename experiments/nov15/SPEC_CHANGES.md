# nov15 spec changes after the golden-failure audit (step 5)

None.

Every suite that failed on the golden design was audited test by test (44 failing tests across 15 suites).
All were classified MODEL ERROR: in each case the spec text determines golden's behavior with one reading, or
the failure is in the test harness and the test passes on golden once the harness is fixed. No SPEC GAP and
no GOLDEN BUG was found, so no spec was edited and no suite was rerun. Pre-fix and final numbers are identical.

Audit records:
- experiments/nov15/audit_spi_opus.md: Opus on gen_r2_fable, 8 suites
- experiments/nov15/audit_timer.md: Terra on gen_r3_opus (4 suites) and Fable on gen_r3_opus (1 suite)
- Terra on gen_r2_fable (2 suites): audited in-session. Both suites' `write()` helpers drive PSEL/PENABLE/PWDATA
  in the same timestep as the PCLK rising edge, so the design never registers a write (CLKDIV reads back its
  reset value 1, CMD reads 0) and every test fails. The spec is explicit ("Write transfer: an edge with PSEL = 1,
  PENABLE = 1 and PWRITE = 1 ... uses PWDATA at that edge"). This is a testbench race, so MODEL ERROR.
