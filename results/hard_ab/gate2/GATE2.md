# hard_ab GATE 2 (step 5): designs, defects per arm, estimate

Made by `experiments/hard_ab/gate2_report.py`; see its docstring for every source and rule.

## Per design

| Seed | Arm | Generator | Product | Lines (step 4 / now) | Caught bugs (step 4 / now) | Pool (step 4 / now) | Gate retries | Generator minutes (calls) | Step 5 | Defects found and fixed | Fix rounds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `gen_r8_opus` | A | opus | SPI target | 827 / 824 | 173 / 175 | 110 / 110 | 0 | 46 (1 call) | passed after 1 fix round | 2 | 1 |
| `gen_r9_opus` | B | opus | SPI target | 828 / 828 | 177 / 177 | 110 / 110 | 0 | 87 (1 call) | passed with no fix | 0 | 0 |
| `gen_r8_fable` | A | fable | SPI target | 1234 / 1232 | 172 / 171 | 108 / 108 | 0 | 62 (1 call) | passed after 1 fix round | 1 | 1 |
| `gen_r9_fable` | B | fable | SPI target | 1091 / 1091 | 175 / 175 | 110 / 110 | 0 | 80 (1 call) | passed after 2 fix rounds | 3 | 2 |
| `gen_r10_opus` | A | opus | LIN responder | 904 / 900 | 172 / 174 | 110 / 110 | 0 | 120 (1 call, 1 timed out) | passed after 1 fix round | 1 | 1 |
| `gen_r11_opus` | B | opus | LIN responder | 1225 / 1225 | 133 / 133 | 110 / 110 | 0 | 173 (2 calls, 1 failed and retried) | passed with no fix | 0 | 0 |
| `gen_r10_fable` | A | fable | LIN responder | 1460 / 1460 | 193 / 193 | 110 / 110 | 0 | 120 (1 call, 1 timed out) | passed with no fix | 0 | 0 |
| `gen_r11_fable` | B | fable | LIN responder | 1390 / 1390 | 182 / 182 | 110 / 110 | 0 | 120 (1 call, 1 timed out) | passed after 2 fix rounds | 2 | 2 |
| `gen_r12_opus` | A | opus | windowed watchdog | 694 / 691 | 159 / 158 | 104 / 104 | 0 | 24 (1 call) | passed after 1 fix round | 1 | 1 |
| `gen_r13_opus` | B | opus | windowed watchdog | 1075 / 1075 | 166 / 166 | 102 / 102 | 0 | 43 (2 calls, 1 failed and retried) | passed after 1 fix round | 1 | 1 |
| `gen_r12_fable` | A | fable | windowed watchdog | 896 / 896 | 163 / 163 | 103 / 103 | 0 | 45 (1 call) | passed with no fix | 0 | 0 |
| `gen_r13_fable` | B | fable | windowed watchdog | 1138 / 1138 | 176 / 176 | 104 / 104 | 0 | 45 (1 call) | passed with no fix | 0 | 0 |
| `gen_r14_opus` | A | opus | general-purpose timer | 896 / 895 | 176 / 177 | 108 / 108 | 0 | 23 (2 calls, 1 failed and retried) | passed after 1 fix round | 1 | 1 |
| `gen_r15_opus` | B | opus | general-purpose timer | 917 / 917 | 176 / 176 | 104 / 104 | 0 | 33 (1 call) | passed after 1 fix round | 1 | 1 |
| `gen_r14_fable` | A | fable | general-purpose timer | 881 / 878 | 174 / 177 | 107 / 107 | 0 | 110 (2 calls, 1 failed and retried) | passed after 1 fix round | 1 | 1 |
| `gen_r15_fable` | B | fable | general-purpose timer | 1155 / 1155 | 177 / 177 | 107 / 107 | 0 | 45 (1 call) | passed after 1 fix round | 1 | 1 |

Not settled until GATE 2: every step 5 result above follows DEVIATIONS entry 8, which needs the user's OK at GATE 2. 4 arm B passes rest on a fix that entry 8 says needs that OK: `gen_r9_fable`, `gen_r15_opus` and `gen_r15_fable` relaxed a spec rule on legal input timing, and `gen_r13_opus` changed diff.json beyond removing illegal stimulus, which entry 8 reads as beyond what fix.md and PREREG allow. A no reopens that defect: `gen_r15_opus`, `gen_r15_fable` and `gen_r13_opus` each have a fix round left; `gen_r9_fable` has none, so it would be "cannot pass" and left out of the analysis, its defects still counted for the stop rule (PREREG Counting), unless a third fix round is allowed. For `gen_r15_opus`, entry 8 names an alternative to the relaxation: keep the spec and drive cap_i with a schedule of const phases. It changes diff.json beyond removing illegal stimulus, so it needs its own OK, and with no fix round left after it a finding confirmed in round 3 would make the design "cannot pass". Entry 8 also counts a structural issue only if both verifiers uphold it, which left 7 split structural issues uncounted: 5 in arm B (`gen_r9_opus`, `gen_r11_opus`, `gen_r11_fable` (3)) and 2 in arm A (`gen_r8_opus`, `gen_r10_fable`). A no leaves PREREG's text, which does not settle these. If each issue then counted as a defect, arm B would gain 5 (4 with `gen_r11_fable`'s round 2 issue, which repeats its two round 1 issues, merged) and arm A 2; `gen_r9_opus`, `gen_r11_opus` and `gen_r10_fable` would need a first fix round and `gen_r8_opus` its second, and `gen_r11_fable`, with both fix rounds used, would be "cannot pass" unless a third is allowed. This report counts all of these designs as passed and none of the split issues as a defect.

## Defects per arm (step 5 part of the stop rule's spec-defect rate)

- Arm A: 8 of 8 designs reached step 5; 8 passed, 0 cannot pass; 7 defects, 0.88 per design that reached step 5.
- Arm B: 8 of 8 designs reached step 5; 8 passed, 0 cannot pass; 8 defects, 1.00 per design that reached step 5.
- Designs with a second fix round: `gen_r9_fable` (arm B), `gen_r11_fable` (arm B). step5_summary.py adds up each fix round's defects, and each of these fix round 2s has 1 (SPEC_CHANGES.md); whether a fix round 2 defect is a root cause apart from fix round 1's (PREREG Counting: one defect per distinct root cause per design) is the user's choice, made by GATE 2 at the latest and to be written in DEVIATIONS entry 8. Arm A has no fix round 2, so it is 7 defects (0.875 per design) either way. Arm B is 8 (1.00) as counted, 7 (0.875) with either one merged into its fix round 1 root cause, and 6 (0.75) with both. PREREG's early warning compares the point values, so of these readings arm B is above arm A only as counted.
- Spec length (PREREG's Known limits: reported alongside the rate; the rate stays per design), mean per design of `designs_dec04/<seed>/spec.md`: at step 4 (commit 9094c61, the text step 5's first round reviewed) arm A 3,958 words and 266 lines, arm B 4,632 words and 276 lines (B 17% more words, 4% more lines); now A 3,964 and 266, B 4,689 and 276.

## Estimate under the $30 cap (guard dollars, twice list price): the parts that do not need the dry run

- Prices: Terra $2 in and $10 out per million tokens; at most 24,000 output tokens per request (runner.py); prompt `ts3`.
- Calibration from run3's final step (16 answered Terra suites): tokens per prompt character gen_r6_fable 0.300 (33,548 characters), gen_r7_opus 0.288 (36,207 characters); using 0.300.
- Output tokens per suite, three points: run3's final suites, mean 7,466 and max 8,442; all 96 run3 Terra suites (16 final, 80 probe, same settings), max 9,442 (mean 7,146). The money lines below give the three in that order.
- Per suite: prompt 6,594 to 9,964 tokens; likely $0.088 to $0.095 at the final mean, worst case per request $0.262 to $0.273.
- 128 Terra suites (8 per design): $11.66, $12.91 and $14.19.
- Up to 64 re-measures (8 suites for each of up to 8 designs, priced as the 8 dearest): $5.93, $6.55 and $7.19.
- Left of the $30 cap after the dry run's $3 cap, the suites and the re-measures, for certificates and cross-family survivor certificates: $9.42, $7.54 and $5.62.
- PREREG (Spend) sets the step 7 and step 8 Terra estimate aside before any certificate is bought. This report does not choose the figure: the final max sets aside $1.87 more than the final mean, the all-run3 max $3.79 more, and the final mean keeps no margin for the costs below.
- Each 1,000 more output tokens per suite adds $1.28 over the 128 suites and $0.64 over the 64 re-measures.
- Not counted, though the guard counts them against the cap: failed requests (run_testgen.py books each at its worst case, $0.262 to $0.273; PREREG asks a failed Terra request at most 2 more times); the guard's send rule (a request goes only if spent, reserved and its own worst case fit, so the last suite under each guard budget needs $0.174 to $0.179 more than its likely cost); and certificates bought again if a later tool fix or a step 8 RTL fix rebuilds the tiered sets.
- Certification at the step 3 rate: waits for the dry run.

| Seed | Arm | Prompt tokens | At the final mean | At the final max | At the all-run3 max | Worst case per request |
|---|---|---|---|---|---|---|
| `gen_r8_opus` | A | 7,692 | $0.090 | $0.100 | $0.110 | $0.266 |
| `gen_r9_opus` | B | 7,996 | $0.091 | $0.100 | $0.110 | $0.267 |
| `gen_r8_fable` | A | 7,922 | $0.091 | $0.100 | $0.110 | $0.267 |
| `gen_r9_fable` | B | 9,584 | $0.094 | $0.104 | $0.114 | $0.272 |
| `gen_r10_opus` | A | 8,792 | $0.092 | $0.102 | $0.112 | $0.270 |
| `gen_r11_opus` | B | 9,651 | $0.094 | $0.104 | $0.114 | $0.272 |
| `gen_r10_fable` | A | 9,462 | $0.094 | $0.103 | $0.113 | $0.272 |
| `gen_r11_fable` | B | 9,964 | $0.095 | $0.104 | $0.114 | $0.273 |
| `gen_r12_opus` | A | 6,594 | $0.088 | $0.098 | $0.108 | $0.262 |
| `gen_r13_opus` | B | 7,360 | $0.089 | $0.099 | $0.109 | $0.265 |
| `gen_r12_fable` | A | 7,134 | $0.089 | $0.099 | $0.109 | $0.264 |
| `gen_r13_fable` | B | 8,037 | $0.091 | $0.100 | $0.110 | $0.267 |
| `gen_r14_opus` | A | 7,974 | $0.091 | $0.100 | $0.110 | $0.267 |
| `gen_r15_opus` | B | 8,029 | $0.091 | $0.100 | $0.110 | $0.267 |
| `gen_r14_fable` | A | 6,839 | $0.088 | $0.098 | $0.108 | $0.263 |
| `gen_r15_fable` | B | 8,265 | $0.091 | $0.101 | $0.111 | $0.268 |
