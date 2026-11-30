# GATE 3: calibration

Verdict: **PASS**. 55 tasks over 12 designs (gen_r1_fable 6, gen_r1_opus 7, gen_r2_fable 3, gen_r2_opus 7, gen_r3_fable 6, gen_r3_opus 2, gen_r4_fable 1, gen_r4_opus 3, gen_r6_fable 1, gen_r6_opus 6, gen_r7_fable 3, gen_r7_opus 10) and 3 tiers (easy 30, hard 6, medium 19). Through the full grader on each task's own hidden seeds: reference passes 55/55, broken fails 55/55 (on timing only: 55/55). Grader versions: timing-grader 0.2 (24 gradings), timing-grader 0.2.1 (86 gradings).

Checks: 40 to 60 tasks yes; 4+ designs yes; 3 tiers yes; every generated task calibrated yes; every task graded on its current files yes; reference passes on its hidden seeds yes; broken fails yes; broken fails on timing only (every behavior check passes) yes; no hidden-seed set shared between tasks yes.

Rule: K = 5 hidden seeds, margin m = 0.10 (pass if median >= T and worst >= 0.9 T). T_hi = 5th percentile, over 20,000 random 5-seed sets from the reference's 100 seeds, of s = min(median, worst / 0.9): the reference passes >= 95% of hidden-seed sets for any T <= T_hi. T_lo = s of the best 5 of 20 seeds of the broken design and of every partial fix (each break alone, for multi-break tasks): no seed set of those passes for T > T_lo. T = T_lo + 0.6 (T_hi - T_lo). The target T is public (TASK.md and spec.md); the margin and the seeds are hidden. Hidden seeds: 5 per task from 10000-99999, drawn with secrets.SystemRandom (not reproducible from the code, no set shared between tasks) and redrawn until the reference passes on that exact set. A grading counts only if its result.json was made from the task's current task.json, seeds, target and file. Fmax in MHz; grading time in seconds (sum of both containers' stage times, measured with 3 gradings in parallel).

| Task | Design | Tier | Breaks | Ref median (100 seeds) | Broken median (20 seeds) | T_lo | T_hi | Target | Ref on hidden seeds (median / worst) | Broken on hidden seeds (median) | Broken passes behavior checks | Grading time ref / broken (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tm_uartf_easy_4bbc54db | gen_r1_fable | easy | 1 | 76.94 | 51.87 | 53.88 | 74.27 | 66.11 | 75.44 / 74.58 | 51.92 | yes | 329 / 337 |
| tm_uartf_easy_cf237023 | gen_r1_fable | easy | 1 | 76.94 | 52.40 | 54.06 | 74.27 | 66.18 | 76.41 / 72.64 | 53.15 | yes | 305 / 230 |
| tm_uartf_easy_f109981b | gen_r1_fable | easy | 1 | 76.94 | 60.21 | 61.48 | 74.27 | 69.15 | 72.87 / 72.79 | 60.11 | yes | 312 / 310 |
| tm_uartf_hard_6ef140df | gen_r1_fable | hard | 3 | 76.94 | 47.45 | 61.48 | 74.27 | 69.15 | 75.13 / 71.09 | 48.90 | yes | 323 / 315 |
| tm_uartf_medium_6cf4e2e9 | gen_r1_fable | medium | 2 | 76.94 | 51.45 | 54.06 | 74.27 | 66.18 | 76.74 / 71.73 | 50.70 | yes | 326 / 250 |
| tm_uartf_medium_cee97a4a | gen_r1_fable | medium | 2 | 76.94 | 47.46 | 61.48 | 74.27 | 69.15 | 76.74 / 75.72 | 46.86 | yes | 257 / 184 |
| tm_uart_easy_3c1f1bcd | gen_r1_opus | easy | 1 | 66.49 | 39.18 | 40.90 | 63.50 | 54.46 | 65.33 / 63.45 | 38.89 | yes | 127 / 119 |
| tm_uart_easy_4853d251 | gen_r1_opus | easy | 1 | 66.49 | 48.61 | 49.34 | 63.50 | 57.83 | 63.42 / 61.61 | 48.47 | yes | 121 / 116 |
| tm_uart_easy_786f280a | gen_r1_opus | easy | 1 | 66.49 | 37.30 | 37.72 | 63.50 | 53.19 | 68.33 / 65.30 | 37.77 | yes | 128 / 131 |
| tm_uart_hard_fe450216 | gen_r1_opus | hard | 3 | 66.49 | 35.76 | 49.34 | 63.50 | 57.83 | 68.01 / 64.92 | 35.83 | yes | 131 / 146 |
| tm_uart_medium_0565269b | gen_r1_opus | medium | 2 | 66.49 | 36.42 | 40.90 | 63.50 | 54.46 | 68.17 / 62.78 | 37.21 | yes | 117 / 205 |
| tm_uart_medium_498d3aa5 | gen_r1_opus | medium | 2 | 66.49 | 36.44 | 49.34 | 63.50 | 57.83 | 67.04 / 61.13 | 36.44 | yes | 125 / 216 |
| tm_uart_medium_ec4c723e | gen_r1_opus | medium | 2 | 66.49 | 40.14 | 49.34 | 63.50 | 57.83 | 67.29 / 63.13 | 40.58 | yes | 156 / 109 |
| tm_spif_easy_784f3511 | gen_r2_fable | easy | 1 | 73.22 | 49.54 | 50.94 | 71.37 | 63.2 | 74.93 / 73.12 | 48.40 | yes | 168 / 181 |
| tm_spif_easy_f242b4f8 | gen_r2_fable | easy | 1 | 73.22 | 55.43 | 56.43 | 71.37 | 65.39 | 73.84 / 70.01 | 54.55 | yes | 239 / 200 |
| tm_spif_medium_f53ff977 | gen_r2_fable | medium | 2 | 73.22 | 45.49 | 56.43 | 71.37 | 65.39 | 73.39 / 69.42 | 45.46 | yes | 163 / 233 |
| tm_spi_easy_3c75a93f | gen_r2_opus | easy | 1 | 71.48 | 52.89 | 54.60 | 69.63 | 63.62 | 71.19 / 67.15 | 52.90 | yes | 97 / 107 |
| tm_spi_easy_719d903f | gen_r2_opus | easy | 1 | 71.48 | 47.59 | 49.13 | 69.63 | 61.43 | 74.85 / 69.91 | 45.48 | yes | 97 / 111 |
| tm_spi_easy_e22d87c2 | gen_r2_opus | easy | 1 | 71.48 | 44.82 | 46.30 | 69.63 | 60.3 | 73.09 / 66.71 | 44.76 | yes | 93 / 139 |
| tm_spi_hard_8160b0d3 | gen_r2_opus | hard | 3 | 71.48 | 42.83 | 54.60 | 69.63 | 63.62 | 72.79 / 69.23 | 42.53 | yes | 92 / 141 |
| tm_spi_medium_020bf599 | gen_r2_opus | medium | 2 | 71.48 | 45.98 | 54.60 | 69.91 | 63.78 | 70.08 / 69.09 | 45.69 | yes | 109 / 109 |
| tm_spi_medium_0634873c | gen_r2_opus | medium | 2 | 71.48 | 45.42 | 54.60 | 69.63 | 63.62 | 72.28 / 69.33 | 46.52 | yes | 89 / 107 |
| tm_spi_medium_3df4daef | gen_r2_opus | medium | 2 | 71.48 | 42.68 | 49.13 | 69.91 | 61.59 | 74.27 / 69.91 | 42.67 | yes | 95 / 100 |
| tm_timerf_easy_57865f2b | gen_r3_fable | easy | 1 | 48.98 | 10.63 | 10.80 | 47.92 | 33.07 | 49.35 / 46.87 | 10.60 | yes | 594 / 406 |
| tm_timerf_easy_6d9cfee2 | gen_r3_fable | easy | 1 | 48.98 | 37.26 | 39.03 | 47.92 | 44.37 | 48.44 / 46.32 | 38.43 | yes | 656 / 621 |
| tm_timerf_easy_81034e70 | gen_r3_fable | easy | 1 | 48.98 | 32.65 | 33.52 | 47.92 | 42.16 | 49.60 / 47.81 | 32.58 | yes | 496 / 526 |
| tm_timerf_hard_694a2f6e | gen_r3_fable | hard | 3 | 48.98 | 10.53 | 39.03 | 47.92 | 44.37 | 48.24 / 47.27 | 10.51 | yes | 845 / 574 |
| tm_timerf_medium_bd7ebb93 | gen_r3_fable | medium | 2 | 48.98 | 10.58 | 33.10 | 47.92 | 41.99 | 47.67 / 47.16 | 10.68 | yes | 436 / 305 |
| tm_timerf_medium_f1198ae4 | gen_r3_fable | medium | 2 | 48.98 | 27.05 | 39.03 | 47.92 | 44.37 | 49.20 / 48.12 | 27.33 | yes | 869 / 514 |
| tm_timer_easy_50b3a6ef | gen_r3_opus | easy | 1 | 46.94 | 30.15 | 30.77 | 44.52 | 39.02 | 48.17 / 44.47 | 30.38 | yes | 89 / 127 |
| tm_timer_easy_9e9836b1 | gen_r3_opus | easy | 1 | 46.94 | 33.59 | 34.54 | 44.52 | 40.53 | 43.89 / 41.17 | 32.30 | yes | 104 / 102 |
| tm_canf_easy_96f557f6 | gen_r4_fable | easy | 1 | 47.34 | 34.40 | 35.19 | 46.48 | 41.96 | 48.09 / 45.92 | 34.41 | yes | 329 / 314 |
| tm_can_easy_073e511a | gen_r4_opus | easy | 1 | 59.00 | 39.76 | 40.73 | 57.89 | 51.03 | 58.96 / 57.44 | 39.71 | yes | 332 / 370 |
| tm_can_easy_b432412d | gen_r4_opus | easy | 1 | 59.00 | 39.16 | 40.26 | 57.89 | 50.84 | 58.84 / 57.29 | 39.07 | yes | 302 / 306 |
| tm_can_medium_7fddaa75 | gen_r4_opus | medium | 2 | 59.00 | 29.11 | 40.73 | 57.89 | 51.03 | 58.97 / 58.50 | 28.72 | yes | 325 / 361 |
| tm_rtcf_easy_97ed0114 | gen_r6_fable | easy | 1 | 49.78 | 27.14 | 27.49 | 48.12 | 39.87 | 49.64 / 47.26 | 26.99 | yes | 190 / 208 |
| tm_rtc_easy_505c5a9e | gen_r6_opus | easy | 1 | 39.71 | 26.82 | 27.67 | 38.78 | 34.33 | 38.79 / 38.18 | 26.36 | yes | 201 / 183 |
| tm_rtc_easy_b63f2723 | gen_r6_opus | easy | 1 | 39.71 | 27.62 | 28.27 | 38.78 | 34.57 | 39.12 / 37.21 | 27.49 | yes | 147 / 184 |
| tm_rtc_easy_c6f7ee03 | gen_r6_opus | easy | 1 | 39.71 | 23.24 | 23.62 | 38.78 | 32.71 | 39.86 / 38.65 | 23.52 | yes | 151 / 191 |
| tm_rtc_hard_b7f22163 | gen_r6_opus | hard | 3 | 39.71 | 23.31 | 28.27 | 38.78 | 34.57 | 39.37 / 37.75 | 22.81 | yes | 192 / 177 |
| tm_rtc_medium_66d82e08 | gen_r6_opus | medium | 2 | 39.71 | 24.25 | 28.27 | 38.78 | 34.57 | 40.04 / 39.79 | 23.91 | yes | 150 / 193 |
| tm_rtc_medium_f9f74b85 | gen_r6_opus | medium | 2 | 39.71 | 27.01 | 28.27 | 38.78 | 34.57 | 39.94 / 38.40 | 27.03 | yes | 146 / 181 |
| tm_onewiref_easy_5f602ef8 | gen_r7_fable | easy | 1 | 77.07 | 58.26 | 59.93 | 74.93 | 68.93 | 78.30 / 76.91 | 56.74 | yes | 351 / 280 |
| tm_onewiref_easy_a80d59dd | gen_r7_fable | easy | 1 | 77.07 | 59.25 | 61.06 | 74.93 | 69.38 | 77.07 / 74.62 | 59.26 | yes | 298 / 265 |
| tm_onewiref_medium_3f6e4496 | gen_r7_fable | medium | 2 | 77.07 | 42.81 | 61.06 | 74.93 | 69.38 | 74.93 / 73.20 | 43.03 | yes | 301 / 282 |
| tm_onewire_easy_1dc3bf0b | gen_r7_opus | easy | 1 | 74.42 | 52.65 | 54.10 | 71.00 | 64.24 | 75.48 / 69.57 | 51.38 | yes | 203 / 205 |
| tm_onewire_easy_2a08c2ea | gen_r7_opus | easy | 1 | 74.42 | 53.13 | 54.27 | 71.00 | 64.31 | 72.97 / 70.46 | 51.40 | yes | 208 / 211 |
| tm_onewire_easy_38620c57 | gen_r7_opus | easy | 1 | 74.42 | 52.52 | 55.06 | 71.00 | 64.63 | 74.73 / 70.60 | 50.27 | yes | 184 / 195 |
| tm_onewire_easy_9ef7d9d2 | gen_r7_opus | easy | 1 | 74.42 | 56.08 | 57.38 | 71.00 | 65.55 | 76.86 / 74.69 | 56.36 | yes | 215 / 215 |
| tm_onewire_easy_c373bc8e | gen_r7_opus | easy | 1 | 74.42 | 52.65 | 54.84 | 71.00 | 64.54 | 76.91 / 73.01 | 53.49 | yes | 191 / 192 |
| tm_onewire_hard_7a73e181 | gen_r7_opus | hard | 3 | 74.42 | 42.80 | 57.38 | 71.00 | 65.55 | 76.45 / 72.72 | 42.98 | yes | 212 / 215 |
| tm_onewire_medium_ab99e774 | gen_r7_opus | medium | 2 | 74.42 | 52.05 | 55.06 | 71.00 | 64.63 | 72.79 / 70.56 | 52.41 | yes | 181 / 184 |
| tm_onewire_medium_b70e7eef | gen_r7_opus | medium | 2 | 74.42 | 52.69 | 55.06 | 71.00 | 64.63 | 74.11 / 70.01 | 53.07 | yes | 181 / 203 |
| tm_onewire_medium_d18b736f | gen_r7_opus | medium | 2 | 74.42 | 52.36 | 54.84 | 71.00 | 64.54 | 74.07 / 68.33 | 51.40 | yes | 180 / 203 |
| tm_onewire_medium_e115d585 | gen_r7_opus | medium | 2 | 74.42 | 49.85 | 54.84 | 71.00 | 64.54 | 75.28 / 74.19 | 50.45 | yes | 185 / 199 |

Dropped after the task audits (not counted above):
- tm_uart_easy_043db0f1: audit realism 2: the uart_a break rewrites the whole gen_uart_baud module, contradicting the spec's baud generator description
- tm_uart_medium_9089e7d6: uses the uart_a break (realism 2)
- tm_uart_medium_ff4ab946: uses the uart_a break (realism 2)
- tm_uart_hard_c0ddea6c: uses the uart_a break (realism 2)
- tm_spif_easy_4498438d: round-2 audit realism 2 (verified): spif_a/b1 computes the spec-defined REMAIN register combinationally from a free-running byte counter, a snapshot and a clamped subtraction
- tm_uartf_easy_c4215a9d: round-2 audit realism 2 (verified): uartf_a/b1 replaces the spec's baud counter with a cycle counter, tick index and multiplier schedule (the round-1 uart_a idiom), leaving a dead div_wdata port
- tm_uartf_medium_f7e3ce68: uses the uartf_a/b1 break (realism 2)
- tm_rtcf_easy_c26f9460: round-2 audit realism 2 (verified): rtcf_a/b2 writes the spec's reload-at-0-else-decrement wakeup counter as (WKC + RL) % (RL + 1)
- tm_rtcf_medium_733f8386: uses the rtcf_a/b2 break (realism 2)
- tm_onewiref_easy_2b6cdb20: round-2 audit realism 2 (verified): onewiref_a b1-b3 rebuild PCLK-cycle counts as tcnt*(D+1)+pre+1 with 19-bit multipliers, evaluated only where tick is true, against a spec that counts all wire timing in ticks
- tm_onewiref_easy_2158f14e: round-2 audit realism 2 (verified): onewiref_a b1-b3 rebuild PCLK-cycle counts as tcnt*(D+1)+pre+1 with 19-bit multipliers, evaluated only where tick is true, against a spec that counts all wire timing in ticks
- tm_onewiref_easy_d1c97479: round-2 audit realism 2 (verified): onewiref_a b1-b3 rebuild PCLK-cycle counts as tcnt*(D+1)+pre+1 with 19-bit multipliers, evaluated only where tick is true, against a spec that counts all wire timing in ticks
- tm_onewiref_medium_7aa0983b: round-2 audit realism 2 (verified): onewiref_a b1-b3 rebuild PCLK-cycle counts as tcnt*(D+1)+pre+1 with 19-bit multipliers, evaluated only where tick is true, against a spec that counts all wire timing in ticks
- tm_onewiref_medium_8e9c7736: round-2 audit realism 2 (verified): onewiref_a b1-b3 rebuild PCLK-cycle counts as tcnt*(D+1)+pre+1 with 19-bit multipliers, evaluated only where tick is true, against a spec that counts all wire timing in ticks
- tm_onewiref_medium_0e908551: round-2 audit realism 2 (verified): onewiref_a b1-b3 rebuild PCLK-cycle counts as tcnt*(D+1)+pre+1 with 19-bit multipliers, evaluated only where tick is true, against a spec that counts all wire timing in ticks
- tm_onewiref_hard_5c6e4f00: round-2 audit realism 2 (verified): onewiref_a b1-b3 rebuild PCLK-cycle counts as tcnt*(D+1)+pre+1 with 19-bit multipliers, evaluated only where tick is true, against a spec that counts all wire timing in ticks

Grading time over 110 gradings: median 197 s, max 869 s.
