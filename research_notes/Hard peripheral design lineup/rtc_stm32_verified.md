# STM32 RTC rules checked against ST sources

Checked 2026-11-15 for the RTC generator prompt (M3-a).

Sources:
- **RM0401** (STM32F410 reference manual), RTC chapter 21, read through the unofficial auto-converted mirror
  https://docs.dirba.io/rm0401-stm32f410/21-real-time-clock-rtc/ . Section numbers below are RM0401's. The mirror is
  not the official PDF; st.com was not fetched for the RM.
- **AN4759** smooth calibration page,
  https://www.st.com/content/st_com/en/technical-documents/an4759-introduction-to-using-the-hardware-realtime-clock-rtc-and-the-tamper-management-unit-tamp-for-stm32-mcus-stmicroelectronics_asset/chunk-005-topic-an4759-smooth-dig-calibration.html .
  A direct fetch timed out; the formula, range and resolution were confirmed from the search-result text of this page
  and match RM0401 21.3.11 word for word in substance.
- Not re-checked this session: STM32L0x3 RM p.664 and RM0456. RM0401 carries the same "within three ck_apre" wording,
  so the L0 page was not needed.

Paraphrased, not quoted.

## Verified

| Rule | RM0401 section |
|---|---|
| Smooth calibration runs on a 20-bit counter `cal_cnt` clocked by RTCCLK; one cycle is 2^20 RTCCLK (32 s at 32.768 kHz). | 21.3.11 |
| CALM[0] masks one pulse at cal_cnt = 0x80000; CALM[1] masks two, at 0x40000 and 0xC0000; CALM[2] masks four, at 0x20000, 0x60000, 0xA0000, 0xE0000; and so on up to CALM[8], which masks 256 pulses at cal_cnt = 0xXX800. So CALM[k] masks when the low (20-k) bits of cal_cnt equal 1 << (19-k). | 21.3.11 |
| CALP = 1 inserts one extra RTCCLK pulse every 2^11 RTCCLK, which is 512 per 32 s cycle. | 21.3.11 |
| Net correction per cycle is 512 x CALP - CALM, range -511 to +512 pulses; F_CAL = F_RTCCLK x [1 + (CALP x 512 - CALM) / (2^20 + CALM - CALP x 512)]; about -487.1 to +488.5 ppm, about 0.954 ppm resolution. | 21.3.11; AN4759 |
| CALW16 selects a 16 s cycle and CALM[0] is stuck at 0. CALW8 selects an 8 s cycle and CALM[1:0] are stuck at 00. CALW16 must not be set while CALW8 = 1. (This closes a gap left open in m3_reconfiguration.md.) | 21.3.11, 21.6.16 |
| CALP cannot be set to 1 when PREDIV_A < 3. If CALP is already 1 and PREDIV_A is then set below 3, CALP is ignored and calibration acts as if CALP = 0. | 21.3.11 |
| RECALPF sets automatically when software writes the calibration register and clears when the new settings are in effect. New settings take effect within three ck_apre cycles of the write. | 21.3.11, 21.6.4 |
| On-the-fly recalibration is allowed while INITF = 0: poll RECALPF, write when it reads 0. | 21.3.11 |
| The calendar is copied into the shadow registers every two RTCCLK periods, and RSF sets at each copy. | 21.3.2, 21.6.4 |
| Hardware clears RSF in initialization mode, while a shift is pending (SHPF = 1), and while BYPSHAD = 1. Software can clear it. | 21.6.4 |
| Reading the subsecond register or the time register locks the higher-order shadow values until the date register is read. | 21.3.6 |
| With BYPSHAD = 1, reads come straight from the counters and may be incoherent across registers; a read takes one extra APB cycle. | 21.3.6 |
| Software must wait for RSF after system reset, after leaving initialization, and after a shift. Writing SUBFS clears RSF. | 21.3.6, 21.6.12 |
| Setting INIT stops the calendar so it can be loaded; INITF sets 1 to 2 RTCCLK later. Time, date and prescaler registers are writable only in initialization mode. | 21.3.5, 21.6.1, 21.6.2, 21.6.5 |
| The prescaler register needs two separate writes (synchronous field first, then asynchronous), even if one field changes. | 21.3.5, 21.6.5 |
| After INIT is cleared, the counter loads the new value and counting restarts after 4 RTCCLK cycles. | 21.3.5 |
| Write protection: after domain reset all RTC registers are protected; writing key 0xCA then 0x53 unlocks; a wrong key re-locks. The upper status/flag bits are not covered. | 21.3.5, 21.6.10 |
| Subseconds: SS is a down counter clocked by ck_apre and reloaded from PREDIV_S when it reaches 0; second fraction = (PREDIV_S - SS) / (PREDIV_S + 1). | 21.3.1, 21.6.11 |
| Alarm: clear the enable, wait for ALRAWF (about 1 to 2 RTCCLK), then write the alarm registers; they are writable only when ALRAWF = 1 or in initialization mode. ALRAWF is cleared by hardware in initialization mode. | 21.3.5, 21.6.4 |
| Alarm masks: MSK1 seconds, MSK2 minutes, MSK3 hours, MSK4 date/weekday; mask = 1 means don't care. WDSEL = 1 makes the day field a weekday. | 21.6.8 |
| Subsecond alarm mask MASKSS: 0 means no subsecond compare (alarm can fire when the seconds unit increments); n in 1..14 compares SS[n-1:0] only; 15 compares SS[14:0]. SS[15] is never compared. | 21.6.18 |
| Wakeup timer: change WUT/WUCKSEL only when WUTE = 0 and WUTWF = 1; WUTWF sets up to 2 RTCCLK after WUTE is cleared; after disabling, wait for WUTWF = 1 before enabling again. | 21.6.3, 21.6.4 |
| WUCKSEL: 000 RTCCLK/16, 001 /8, 010 /4, 011 /2, 10x ck_spre, 11x ck_spre with 2^16 added to the count. WUT = 0 with RTCCLK/2 is forbidden. | 21.6.3, 21.6.6 |
| The wakeup counter reloads from WUT at 0 and sets WUTF; WUTF is set every WUT + 1 ck_wut cycles, the first one WUT + 1 cycles after WUTE is set. | 21.3.4, 21.6.6 |
| Shift: ADD1S adds one second, SUBFS is added to the subsecond counter (delays the clock by SUBFS / (PREDIV_S + 1) s). Writes to the shift register have no effect while SHPF = 1. SHPF sets when the write starts a shift and clears when it completes. Check SS[15] = 0 before a shift. | 21.3.8, 21.6.12 |
| After a shift, SS can be larger than PREDIV_S; the true time is then one second less than the calendar shows. | 21.6.11 |
| ADD1H / SUB1H add or subtract one hour outside initialization mode; they read as 0; SUB1H has no effect when the current hour is 0; the change is effective in the next second. BKP is a plain software flag. | 21.6.3 |

## New detail the earlier notes lacked or stated loosely

- **PREDIV_A < 6 belongs to coarse calibration, not smooth calibration.** m3_reconfiguration.md attached it to smooth
  calibration; RM0401 states it in 21.3.10 and the DCE bit. For smooth calibration only the PREDIV_A < 3 CALP rule
  applies.
- **ALRAWF is cleared in initialization mode,** yet alarm registers are writable in INIT. Two separate permissions.
- **Alarm seconds compare needs PREDIV_S >= 3** (21.3.3 caution). Our design must state its own rule or allow all values.
- **WUTF must be cleared at least 1.5 RTCCLK before it would set again** (21.6.4). A software rule; our spec must say
  what a set and a clear in the same cycle do.
- **ST text contradictions to avoid copying:** MASKSS prose ("bits 0 up to MASKSS-1") does not match its own table;
  21.3.5 says WUTWF clears after WUTE is cleared while 21.6.4 says it clears after WUTE is set. Our spec must state one
  rule.
- **ST advises against changing the hour during the hour increment**, since it can mask the increment. Our spec must
  make ADD1H/SUB1H at a rollover deterministic.
- **The CALM position rule generalizes cleanly to a shorter window:** with cal_cnt[11:0] over 2^12 ticks, CALM[k]
  masks when cal_cnt[11-k:0] == 1 << (11-k). CALM[0] masks once (at 0x800), CALM[8] masks 256 times. Shortening the
  window further (CALW analogues) leaves the positions of CALM[k >= 1] unchanged, matching how CALW8/CALW16 make the
  low CALM bits stuck. This is a design inference, not an ST statement.

## Still open (the spec must decide)

- A calibration-register write while RECALPF = 1 (ignored, or overwrites the pending value). ST only says the register
  is "blocked".
- Whether `cal_cnt` restarts on a calibration write, and whether it runs in initialization mode.
- When a calibration write in initialization mode applies (ck_apre is stopped there, so "3 ck_apre" never arrives).
- Readback of CALP when the PREDIV_A < 3 clamp applies, and readback of the stuck CALM bits under the window selects.
- How an inserted pulse reaches the async prescaler (two counts in one tick, or an extra count on a later tick), and
  what a tick that is both a mask point and an insert point does.
- The exact INITF delay, ALRAWF delay, WUTWF set and clear delays, and the exact calibration apply tick (ST gives
  ranges or "within").
- Whether the async and sync prescalers reset on INIT entry or exit, and what SS holds during INIT.
- Which shadow fields a lock freezes, whether shadow copies of unlocked fields continue, and what RSF does while locked.
- Shift completion time (ST gives none), shift writes in initialization mode, ADD1S with SUBFS ordering against a
  seconds rollover in the same tick.
- ADD1H at hour 23 (wrap without date carry, or full date carry). Not found in any ST source checked.
- Whether SUB1H's "hour is 0" test uses the hour at the write or at the next second; ADD1H/SUB1H written in INIT;
  a second ADD1H/SUB1H before the first applies.
- Invalid BCD values written in INIT (ST does not define counting from them).
- Alarm match semantics: edge (fires once when the compare becomes true) or level, and what happens when SS > PREDIV_S.
- Re-enabling the wakeup timer before WUTWF = 1; the forbidden WUT = 0 at /2; the phase of the /16 to /2 dividers
  when WUTE is set.
- Which registers write protection covers, and the key values (do not reuse 0xCA / 0x53).
