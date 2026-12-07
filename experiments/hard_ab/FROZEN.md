# hard_ab: frozen inputs

Written only by `experiments/hard_ab/freeze.py`, one section per freeze, appended in order. A path's git state says whether the hashed bytes are in a commit.


## Step 1: pre-registration and generation inputs (before any generator call)

- Frozen at 2026-12-04T14:43:56-08:00, branch `hard-ab`, HEAD `3d5b7dd8c3f11ec8ff9de6e4a412011ea1f179e9`.
- PREREG.md as approved by the user on 2026-12-04 (all five listed deviations accepted). Runner and RUN_OVERNIGHT.md are hashed after the approved diffs were applied. Scripts are hashed as they stand; later sections hash them again where they are used.
- 25 files.

| File | sha256 | Bytes | Git state |
|---|---|---|---|
| `experiments/hard_ab/PREREG.md` | `c1f342e1ddee05a1ff619aabe473114a207991dffd3bcbb74d6be4b581da2290` | 34955 | untracked |
| `experiments/hard_ab/briefs.json` | `5270f105c088104373fbff7881567e25c333c13a2d9bd03209507aed5ea31aef` | 9563 | untracked |
| `experiments/hard_ab/make_briefs.py` | `96095e19756994c07cd86c366126a06a79ec8470d6302264e5f57e7d6d426604` | 3188 | untracked |
| `experiments/hard_ab/freeze.py` | `30566a7cc45f17d30ab013dbfe599c1d1eb69c9c4b182fe4aa8ce6d7b941aeba` | 2940 | untracked |
| `experiments/hard_ab/step4.sh` | `79ea741ec68c40618acc0acd4762dfb8276c540e7c595cb8300be75687b27e5c` | 952 | untracked |
| `experiments/hard_ab/step4_summary.py` | `4be8b46c56ac6c946d2d271a7f7ad043acd87682d20b4c7669897e9ad9545058` | 3356 | untracked |
| `reports/Hard design AB test build prompt.md` | `0ba5b45481c69d4a1fce86515044b49aa115ac3d557ba925190deb9a1c79df8b` | 11300 | untracked |
| `reports/Hard design generator prompt draft.md` | `7a00472490c12bf47d85d08debe60eed6a4d7942262fbc94bfd2482984b1e3c9` | 26190 | untracked |
| `reports/Design difficulty levers.md` | `dc2c229ae81981a7fd6191ba5695860e857f74b52d9f044f9de2cd32c80d8857` | 54505 | untracked |
| `experiments/gen_designs/generate_prompt.md` | `e9958d9a1973da2acbb7158483228a2a45ed828ce861c5ee339ee7073a654a2d` | 8567 | clean |
| `experiments/gen_designs/prompts/hard_v2.md` | `c8b7ed186cbcec9a26e0adfd77ab73ff36caf1df7db9c69e11a9f44820bd6414` | 15896 | untracked |
| `experiments/gen_designs/runner.py` | `9d7163aec47bd67bebc20c20cab7b517d9685b141bac28088dd7587ea74d9f21` | 102350 | modified (M) |
| `experiments/gen_designs/RUN_OVERNIGHT.md` | `e3c1d4814f47afc0ad2277ac8f94c0a4e306872ed28ee8d935d193448c85821a` | 21256 | modified (M) |
| `experiments/gen_designs/check_design.sh` | `ded07e6a5def74c61afa6992f761321121be21dbde4037c57f51ea29304f08a4` | 1800 | clean |
| `experiments/gen_designs/check_inner.py` | `b5b499354df7e5af348cf5b64e192942d3f247d31c37d4dcc0332bcfec54e3f7` | 22287 | clean |
| `scripts/grade.py` | `95e8a84782268469108b825d0945beb370db0da567d665cf85bffa5735e4e3d1` | 12344 | clean |
| `scripts/inject.py` | `b7e23660f6821605cf7e66707f37bfa3a0abc0dba3113f7ba5cdc31c01d112fb` | 21012 | clean |
| `scripts/inject_subtle.py` | `d29a7780408189a2e9669f3317a42ec505ecccd1649e4e9f688ce55f671fdc47` | 11903 | clean |
| `scripts/diffcheck.py` | `6a3bce142265b877bad5efb0580974712b0f1823e188d913136148b7af2b017f` | 8128 | clean |
| `scripts/diff_test.py` | `a2f012e257db9c51a3c5c474dba40c3ac1309f1893b7e3cf96c15188bafa05b0` | 13208 | clean |
| `scripts/drivers.py` | `0b281fd02d4445f89200081bfa02456bbd370747c06a8fe47879a355cc7e55e9` | 24388 | clean |
| `scripts/build_tasks.py` | `b0ffd22eec6f8d2dedb7800713eafebdb35675f1192c58fe1f990ba83d98b2b8` | 13356 | clean |
| `scripts/testgen.py` | `5d1de144e19298ef3674eb09145f000389f65defa5c6c4134963136d2069b655` | 21220 | clean |
| `scripts/run_testgen.py` | `0614629ad3fe07282a601c8e5749343b21da0586ed9e316b3562f678b5f47870` | 28571 | modified (M) |
| `scripts/llm.py` | `b551b1cd43861553b2453dea6f7cae3d82128bb40afe66e6a05bad59e2d331d3` | 13581 | modified (M) |

## Step 5: validity-gate role prompts, tools, workflow scripts and design order (before the first step 5 agent)

- Frozen at 2026-12-05T02:52:13-08:00, branch `main`, HEAD `9094c613dc4540a7c3b365c55260f5152245a4b9`.
- Role prompts (each the same for both arms), the scripts that prepare inputs, route agents, collect and screen results, record fixes and reinstall, the design order, and the shared tools the agents and the reinstall run. DEVIATIONS.md entry 8 says how PREREG's step 5 text is applied. The workflow scripts run as the Workflow tool's saved copies, each checked to be byte-identical to the repository file before use.
- 29 files.

| File | sha256 | Bytes | Git state |
|---|---|---|---|
| `experiments/hard_ab/prompts/validity/common.md` | `e8836d73e9aee7ed4c19f110b13f6ccf3d675ac80a58b7dcd19dbe6c73342e4b` | 3097 | untracked |
| `experiments/hard_ab/prompts/validity/fix.md` | `2c4ba4038f62e9b9aca6cb193b50516304814dcf57505150fc1dcc4f51911d1b` | 1294 | untracked |
| `experiments/hard_ab/prompts/validity/reach.md` | `3bb2a18a013c88870de22a2823c8162788cadd9535666282b1099e0bf2069bfb` | 1381 | untracked |
| `experiments/hard_ab/prompts/validity/recheck.md` | `59a2db588d47634795606aaa78f014f77dba1ddcb48a269dba7662ce08923348` | 717 | untracked |
| `experiments/hard_ab/prompts/validity/refute.md` | `5ead156be15438d8f0534bd68021de5d04d714e9a95dec042002c2c9c693b368` | 2364 | untracked |
| `experiments/hard_ab/prompts/validity/review.md` | `1b6578125db8b757d24ea5daa2c61943e68ff0c55e325a3aa483663638d353a4` | 2314 | untracked |
| `experiments/hard_ab/prompts/validity/structural.md` | `e0af5446956819350388c0a33a07a35ff5f2a8ea40d337babff21f0e19544c60` | 1253 | untracked |
| `experiments/hard_ab/prompts/validity/verify_reader.md` | `4cb3cc577e5987014e7ac6a27ed24d1c8a58b0449d8fc0c49f7d984db0abb921` | 1372 | untracked |
| `experiments/hard_ab/prompts/validity/verify_sim.md` | `01c9c0f50957a297854649e79e48ce566ed9ff88e99b961d0a0c6098e7186603` | 1396 | untracked |
| `experiments/hard_ab/step5_design.workflow.js` | `3544bb26de61d7064621026734ff41abf42ba8f8c62455daaf2108dee6c1e52e` | 8980 | untracked |
| `experiments/hard_ab/step5_fix.workflow.js` | `aa1392c2a9205fd162e97b63d9e46e7e5d0c5915b845a414e4655e639eb2a817` | 2205 | untracked |
| `experiments/hard_ab/survivors.py` | `1ebdf5edb2c2c185f026c0c3e413b068807545c89ab3e70d177d85ec2cda6a93` | 11804 | untracked |
| `experiments/hard_ab/step5_prep.py` | `b96850be8636afadfe2dd0b8bf655122b74b2cf1773df46a1fcfe5b2991af84a` | 4088 | untracked |
| `experiments/hard_ab/step5_collect.py` | `111b574a77a5a27c7db0312602d3a1c4c113da07359fb9bf7bef956688f537ba` | 5991 | untracked |
| `experiments/hard_ab/step5_access.py` | `3e0ab527c1b74f4d6f3de095fcc27f666750af58159ecac2386a52011777e82f` | 9406 | untracked |
| `experiments/hard_ab/step5_defects.py` | `c37798e0015453b93e6dd9db7c18737237a0ea6b471cdee39aa5f9b09caaf54a` | 2421 | untracked |
| `experiments/hard_ab/step5_fixdiff.py` | `0041f1f910bfb5b6b4b6e8b59bd12b31ac91131e834c8437ae9ab9de498e46c8` | 4900 | untracked |
| `experiments/hard_ab/step5_install.py` | `51a2598bb4ef29b6036d019d02740de11cda2add9d52f716066deb8bdc6c614e` | 8290 | untracked |
| `experiments/hard_ab/step5_order.json` | `5d50f659ed5900a72f646c572f90b080fdb82a43ab50a4a21bccdc2d4f59506e` | 1728 | untracked |
| `experiments/hard_ab/test_survivors.py` | `9c1a096b307b00b88942db13cb39362e04d9cf1b32d5ee57032aea70bc28636d` | 7868 | untracked |
| `experiments/hard_ab/test_step5_access.py` | `4cf851b80ce333f66f7af82bc7b64731fc53f2d6bf85502357310dc79dcc83e4` | 6910 | untracked |
| `experiments/gen_designs/check_design.sh` | `ded07e6a5def74c61afa6992f761321121be21dbde4037c57f51ea29304f08a4` | 1800 | clean |
| `experiments/gen_designs/check_inner.py` | `b5b499354df7e5af348cf5b64e192942d3f247d31c37d4dcc0332bcfec54e3f7` | 22287 | clean |
| `scripts/build_tasks.py` | `b0ffd22eec6f8d2dedb7800713eafebdb35675f1192c58fe1f990ba83d98b2b8` | 13356 | clean |
| `scripts/inject.py` | `b7e23660f6821605cf7e66707f37bfa3a0abc0dba3113f7ba5cdc31c01d112fb` | 21012 | clean |
| `scripts/holes.py` | `af17cd88fe3749348d7d3afaba3e5a059fdca25d8a945fe437f40cc96ea2a317` | 9167 | clean |
| `scripts/diffcheck.py` | `6a3bce142265b877bad5efb0580974712b0f1823e188d913136148b7af2b017f` | 8128 | clean |
| `scripts/diff_test.py` | `406da031a10823e738a7683cc4881fb43aa888aa35c9354959eb324adaaabe22` | 13696 | modified (M) |
| `scripts/drivers.py` | `0b281fd02d4445f89200081bfa02456bbd370747c06a8fe47879a355cc7e55e9` | 24388 | clean |

## Tooling freeze: after GATE 1, before the paid dry run

- Frozen at 2026-12-05T11:08:45-08:00, branch `main`, HEAD `5a8da6ce3d5a196bea7dbd37f24ebb84d5751701`.
- DEVIATIONS entries 1 to 7 and Open approved at GATE 1 on 2026-12-05 (the user's yes, on Claude's recommendation; DEVIATIONS.md is hashed in this section). Equivalence screen (entry 2): -seq 5, 300 s per round, at most 25 rounds per proof (50 per candidate), its three rules. Every blocking_assign candidate is dropped from the tiered sets (entry 3: tier_bugs.py queue --drop-op blocking_assign).
- 28 files.

| File | sha256 | Bytes | Git state |
|---|---|---|---|
| `experiments/hard_ab/freeze.py` | `ca121f7aa54a217dd6b3ba6c0b5874a2d85c0451edd4c2718e5964cea7c19c9f` | 4173 | clean |
| `experiments/hard_ab/audit.py` | `2760f56c2d43b9781510fdd63559a380dd9743705691fe0012cd1c666d501bf4` | 46587 | clean |
| `experiments/hard_ab/certify.py` | `5390a538e1d786ece85e7d746c6cc2150ad0dd0d8aaedbe2d6949555c2db70a0` | 30391 | clean |
| `experiments/hard_ab/dryrun.sh` | `44f75c64c0a45079f92665a7ec88dd40113787b17c08412ce7ff33272396b033` | 6659 | clean |
| `experiments/hard_ab/equiv_screen.py` | `9aa03a39d291a6495bdf7995d4101cddf856d1ebb23ac74a1ec8a1b28b75f56f` | 13990 | clean |
| `experiments/hard_ab/bugs.py` | `c3a97e48407cfb66f30d3f85b24a5bf0a6f21a4c34fdc9783c1f435874df4b11` | 12333 | clean |
| `experiments/hard_ab/tier_bugs.py` | `5f1c1e1c5172eb87a2a0018cd15ac8ab6f64d509d1e8d9268ef8026d7370f584` | 8227 | clean |
| `experiments/hard_ab/gate1_report.py` | `bd42d589eb16a8b695ef37a5e5fef8fce4e6da1a7b4ebbd3ece8a13626b6ccf8` | 24419 | clean |
| `experiments/hard_ab/make_dryrun_bugs.py` | `9b6c0cc31515a3f065f96dbe18c4ba052f5a696784532c6abc2fe6f4dba22212` | 5357 | clean |
| `experiments/hard_ab/dryrun_estimate.py` | `0d50e425625dd1ac2a9e34c3c00fdd22c38de7ad16471f8be2f2c1cb24c87a5e` | 18276 | clean |
| `experiments/hard_ab/witness.py` | `4f45dcd7f022e1c51f25e0739cec9a7077978549924a5989b181986267861dcd` | 8785 | clean |
| `experiments/hard_ab/gate1_regen.sh` | `b6743b1845f40a7267d6069f3716326fe0a14487c6109b1dc2e2daeabbc0dd7e` | 1735 | clean |
| `experiments/hard_ab/dryrun_eta.py` | `ca857777db3196949aa614c9849f9e09f0e09143e3f5ef635ecdf079e3e02390` | 2951 | clean |
| `experiments/hard_ab/keep_limits.py` | `46ef664eecf02288aecf9e0bc0273e2962313d2535811a651192a006e3797de0` | 1670 | clean |
| `experiments/hard_ab/gate1_fix4_tests.sh` | `93961ab3b0712968c4aa9584cd7422fe0432854b66949b9f97534484e71e56a4` | 6286 | clean |
| `experiments/hard_ab/test_audit.py` | `d8ccebdadffd982f765a6f6ba2d01d97323cde4dad8230314dd1e1190831fb9a` | 59693 | clean |
| `experiments/hard_ab/test_certify_check.py` | `5f0d640430b5a7695b7ee23b66c5382298d83436e2a7a7590795b499df0a64ca` | 37385 | clean |
| `experiments/hard_ab/test_reports.py` | `cc4fc97f9f01f963a84a81cfc9a5d2b9275cf99be3a83127acf45a23c565623f` | 45829 | clean |
| `experiments/hard_ab/test_screen.py` | `ca6ceef9bea7de215e726469787d8deba06c49f70c1df2ff18fb507e45538a23` | 33766 | clean |
| `experiments/hard_ab/test_spend_guard.py` | `e9b93b1fbc74d5e3cf010876ed96f4bf8bcc4af41e766eb0a1cef9665ec1640c` | 34026 | clean |
| `scripts/diff_test.py` | `406da031a10823e738a7683cc4881fb43aa888aa35c9354959eb324adaaabe22` | 13696 | clean |
| `scripts/diffcheck.py` | `6a3bce142265b877bad5efb0580974712b0f1823e188d913136148b7af2b017f` | 8128 | clean |
| `experiments/hard_ab/audit_check.py` | `45dcd3f52656e846f9cd162f8bd1c1f1f1c5113032596774cacaf9d2f6aa82a9` | 8429 | clean |
| `experiments/hard_ab/prompts/audit.md` | `80cd10d271b4790cdbbb246ed8dba97aec833e46307657e3af9e1e16a5571065` | 3936 | clean |
| `experiments/hard_ab/prompts/certify.md` | `66f6ae714a9adfb264c4055afcc0ad79386dc9b62e2f8afc3a183f65a2908471` | 814 | clean |
| `scripts/sim.py` | `31d74e3f628acb01afcd81ad265a1a4df3324f9249622ede7d9bf0483908ccce` | 7134 | clean |
| `scripts/check_agent_spend.py` | `cc55182b0dd884328b6ff3c8d1a43ecd7ec58093e504a8f5e031e242a8380ef7` | 10142 | clean |
| `experiments/hard_ab/DEVIATIONS.md` | `be7ca21e9cc828306a3b6e4191c57b6bd94f1768cb5c91d442c9e24b1732ae4f` | 48047 | clean |

## Step 6: before the first hard_ab bug set is built (after GATE 2)

- Frozen at 2026-12-05T12:40:47-08:00, branch `main`, HEAD `6349cf2573137d25e7b50b53263f85e2585745ee`.
- GATE 2 approved on 2026-12-05 at 11:45 PST (the user's yes to all 4 items, on Claude's recommendation; DEVIATIONS entries 8 and 9, commit 6349cf2). Certifier (entry 9): gpt-6-luna alone (openai:gpt-6-luna, guard prices 0.20 in and 1.00 out per million tokens, 2x list), for the medium and hard tiers; easy bugs need no certificate. Settings as in the dry run (results/hard_ab/gate1/certify_dryrun/config.json): prompts/certify.md, max output 24,000, effort medium, 4 jobs, at most 2 attempts per bug and 2 requests per attempt; a bug that fails both attempts is dropped and the queue continues. Kill rates (PREREG item 4): tier_bugs.py killrate --s6 --phase-offset with its defaults (salt hard_ab-killrate, 200 runs x 1,500 cycles, PREREG item 4's time limit, one retry at 4x), started by step6_killrates.py, 4 designs at a time with 2 jobs each (speed only). Queue (item 6): tier_bugs.py queue --drop-op blocking_assign; easy is kill_runs 21 or more, medium 2 to 20, hard 0 or 1; quotas 13, 13 and 14. Screen (item 7): equiv_screen.py --queue-tier hard, -seq 5, 300 s per round, at most 25 rounds per proof, as in the tooling freeze. Audit (item 8): audit.py, claude-opus-5-5 at effort high, batch 4, parallel 2, at most 2 retries. Current sets (PREREG, Bug sets): tier_bugs.py current, run_testgen.pick_mutants with 40 bugs, computed at 12:36 PST from tasks_gen/<seed> (every task folder's golden.v and spec.md checked equal to designs_dec04), before any tiered task folder exists: results/hard_ab/step6/current/. Outputs go to results/hard_ab/step6/<seed>/. The 18 tool and script files below other than DEVIATIONS.md and step6_killrates.py match their hashes in this file's latest earlier section that lists them.
- 102 files.

| File | sha256 | Bytes | Git state |
|---|---|---|---|
| `experiments/hard_ab/DEVIATIONS.md` | `44f42de2c6dbd86b4a4b9ba36343bb92ee0cab9161b475032c68fcf7cf0ef34c` | 51883 | clean |
| `experiments/hard_ab/step6_killrates.py` | `bec634cf0b5f839227efa400c2b35179d29d317af87dcb9b6dcd4765a164d958` | 11633 | untracked |
| `experiments/hard_ab/tier_bugs.py` | `5f1c1e1c5172eb87a2a0018cd15ac8ab6f64d509d1e8d9268ef8026d7370f584` | 8227 | clean |
| `experiments/hard_ab/bugs.py` | `c3a97e48407cfb66f30d3f85b24a5bf0a6f21a4c34fdc9783c1f435874df4b11` | 12333 | clean |
| `experiments/hard_ab/equiv_screen.py` | `9aa03a39d291a6495bdf7995d4101cddf856d1ebb23ac74a1ec8a1b28b75f56f` | 13990 | clean |
| `experiments/hard_ab/audit.py` | `2760f56c2d43b9781510fdd63559a380dd9743705691fe0012cd1c666d501bf4` | 46587 | clean |
| `experiments/hard_ab/audit_check.py` | `45dcd3f52656e846f9cd162f8bd1c1f1f1c5113032596774cacaf9d2f6aa82a9` | 8429 | clean |
| `experiments/hard_ab/witness.py` | `4f45dcd7f022e1c51f25e0739cec9a7077978549924a5989b181986267861dcd` | 8785 | clean |
| `experiments/hard_ab/prompts/audit.md` | `80cd10d271b4790cdbbb246ed8dba97aec833e46307657e3af9e1e16a5571065` | 3936 | clean |
| `experiments/hard_ab/certify.py` | `5390a538e1d786ece85e7d746c6cc2150ad0dd0d8aaedbe2d6949555c2db70a0` | 30391 | clean |
| `experiments/hard_ab/prompts/certify.md` | `66f6ae714a9adfb264c4055afcc0ad79386dc9b62e2f8afc3a183f65a2908471` | 814 | clean |
| `experiments/hard_ab/freeze.py` | `ca121f7aa54a217dd6b3ba6c0b5874a2d85c0451edd4c2718e5964cea7c19c9f` | 4173 | clean |
| `scripts/diffcheck.py` | `6a3bce142265b877bad5efb0580974712b0f1823e188d913136148b7af2b017f` | 8128 | clean |
| `scripts/diff_test.py` | `406da031a10823e738a7683cc4881fb43aa888aa35c9354959eb324adaaabe22` | 13696 | clean |
| `scripts/sim.py` | `31d74e3f628acb01afcd81ad265a1a4df3324f9249622ede7d9bf0483908ccce` | 7134 | clean |
| `scripts/inject.py` | `b7e23660f6821605cf7e66707f37bfa3a0abc0dba3113f7ba5cdc31c01d112fb` | 21012 | clean |
| `scripts/inject_subtle.py` | `d29a7780408189a2e9669f3317a42ec505ecccd1649e4e9f688ce55f671fdc47` | 11903 | clean |
| `scripts/testgen.py` | `5d1de144e19298ef3674eb09145f000389f65defa5c6c4134963136d2069b655` | 21220 | clean |
| `scripts/run_testgen.py` | `0614629ad3fe07282a601c8e5749343b21da0586ed9e316b3562f678b5f47870` | 28571 | modified (M) |
| `scripts/check_agent_spend.py` | `cc55182b0dd884328b6ff3c8d1a43ecd7ec58093e504a8f5e031e242a8380ef7` | 10142 | clean |
| `results/hard_ab/gate1/certify_dryrun/config.json` | `ceb4420abfa33590d0764938326624c478224b199d48209464a431e748fcc2bb` | 10777 | clean |
| `results/hard_ab/gate1/certify_dryrun/report.json` | `70d00115e3eeb587398c191d8b8e72f3cbe1adb4f4c3426a6623524c381bf51d` | 8349 | clean |
| `results/hard_ab/step6/current/gen_r10_fable.json` | `a900e8e631ba70e196a4a5ae838d07a58b40bf4cd7de33a0f91bfdc98dd5a147` | 746 | untracked |
| `results/hard_ab/step6/current/gen_r10_opus.json` | `1d3e6bbb73bc8f8d128c45527d7ab4a1ac28a007953ab80083096c1ead732d83` | 745 | untracked |
| `results/hard_ab/step6/current/gen_r11_fable.json` | `9c65f178b7574f4884964ccb7f62c948079e78681d2cb0f16a98601e2f60403c` | 746 | untracked |
| `results/hard_ab/step6/current/gen_r11_opus.json` | `a9d76bf711fe9b7f77f6c293c003f9017988b89d0db28942ce04fc0bcaf28a12` | 745 | untracked |
| `results/hard_ab/step6/current/gen_r12_fable.json` | `e30fd9da7b20d318a137daa710c4575014d21e4c94be30bcdcd465ba4b959b3e` | 746 | untracked |
| `results/hard_ab/step6/current/gen_r12_opus.json` | `c8dce3936e20b02c8c3ced2d2f647bbe4799028f9d790ef422cd288aa31bfa1d` | 745 | untracked |
| `results/hard_ab/step6/current/gen_r13_fable.json` | `fd37d4ec47bbe070d44a447003fb987033b85eda1a35a41dc7e9c333d0c6160c` | 746 | untracked |
| `results/hard_ab/step6/current/gen_r13_opus.json` | `5176af6837e1a5f1675e31e3933852c9dd4dfd232dd5db9a9b364f6315ae9824` | 745 | untracked |
| `results/hard_ab/step6/current/gen_r14_fable.json` | `0f28af9da46b13cfe984b117f0412441ba90842474d56d0bc21a1b8cdcde064f` | 746 | untracked |
| `results/hard_ab/step6/current/gen_r14_opus.json` | `b469fd8589d4cc6e6dbb1b5e3ae62a070e8a97a9f301bf51974156ac732cc0d8` | 745 | untracked |
| `results/hard_ab/step6/current/gen_r15_fable.json` | `c28070dffb844798b1480138e0357aafd3834b65e35d17e4edb2563311712c6a` | 746 | untracked |
| `results/hard_ab/step6/current/gen_r15_opus.json` | `0936af6a4672544f646fb5c29d579bf9a0e0173f8aa23cca596f4ba78003f615` | 745 | untracked |
| `results/hard_ab/step6/current/gen_r8_fable.json` | `fdef764c68ef24f408482825c903bc2fde213d0136cc2f9fb8bacd49482f40b3` | 745 | untracked |
| `results/hard_ab/step6/current/gen_r8_opus.json` | `ee8c033f4af605a2a558df33f2e31f168659807da76172fcaa622cf51bdd5024` | 744 | untracked |
| `results/hard_ab/step6/current/gen_r9_fable.json` | `9d3542cfe34c1de04bf185e9941828dfb19a97cbde7bfd6bf6e0589119a1837e` | 745 | untracked |
| `results/hard_ab/step6/current/gen_r9_opus.json` | `b5abe6c89d57a3859d6dd50b78e744c3cb346e8e50c021c3a36bec38a97c70e5` | 744 | untracked |
| `designs_dec04/gen_r10_fable/diff.json` | `fb63e6d184769005d03c3da95e20b5bad19004baa8448d0fd56a4a193b480b9f` | 33208 | clean |
| `designs_dec04/gen_r10_fable/gen_lin.v` | `76cb52326c3704807fb702f49a6cb37709730876183b671f70801372635b258a` | 51317 | clean |
| `designs_dec04/gen_r10_fable/meta.json` | `c4d9c26caf94450056083ccc669f2e8cb2cbcea172c39cf34377ff82c0b728c5` | 949 | clean |
| `designs_dec04/gen_r10_fable/spec.md` | `1d4b99838aaf73019939081d52ab72d3a092239a4dd3997b9dd1fdfcb8cdf965` | 25716 | clean |
| `designs_dec04/gen_r10_opus/diff.json` | `f834acaaf24b2843b40c19908c470060d88bae00095cf90d19dbf8301374747c` | 47384 | clean |
| `designs_dec04/gen_r10_opus/gen_lin.v` | `1606c7776f0fecfa24a2373154b0477ac1c9c40c72f300e07ec91b043b884a94` | 35719 | clean |
| `designs_dec04/gen_r10_opus/meta.json` | `df07d66e3486e1f0f370f08d3dc85138d9d49cabb9856ccd71db35142578d159` | 818 | clean |
| `designs_dec04/gen_r10_opus/spec.md` | `a328f1232de0399c911e784ac6cf4d78e64edbaea9c4d676e67c625f60c0e124` | 23568 | clean |
| `designs_dec04/gen_r11_fable/diff.json` | `fedf6deb6d191e49769cc3f639272277d9a7fa416c578c2600fd2fa945dd9783` | 46763 | clean |
| `designs_dec04/gen_r11_fable/gen_lin.v` | `00933a24910bb75cb97d2522bdfca88922575f52a884269967903f1e5083a8cb` | 45904 | clean |
| `designs_dec04/gen_r11_fable/meta.json` | `20bdab02ef1c289a80419ab4de8e255f50770570de371f13701eb830a104aa11` | 828 | clean |
| `designs_dec04/gen_r11_fable/spec.md` | `757f6414c9f14cd00974b02ea0fe581c74da0057112447cc156c775321272a27` | 27447 | clean |
| `designs_dec04/gen_r11_opus/diff.json` | `2018c70fd4427e93c28c76f43de42c0a3c8f58ff75ff7a38da3111cca8b84774` | 31781 | clean |
| `designs_dec04/gen_r11_opus/gen_lin.v` | `539baa94d927d2e4afbc3860cc0f01d377f8e9cd0be5b1460d9324d9b5722b10` | 44001 | clean |
| `designs_dec04/gen_r11_opus/meta.json` | `3a1b94e5b1c6c760aabd2b970466d553ff860ee89d476f9348a03d5bd0444303` | 811 | clean |
| `designs_dec04/gen_r11_opus/spec.md` | `795b96789273576de0eed9ec31180b122e1492fdce10c3229fcd168bb9dcba1b` | 26395 | clean |
| `designs_dec04/gen_r12_fable/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | clean |
| `designs_dec04/gen_r12_fable/gen_wdt.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | clean |
| `designs_dec04/gen_r12_fable/meta.json` | `fa9b7e30e173efe4da13c3fef88081a89a178c68cfa59acbd78a0d52aa2500a4` | 891 | clean |
| `designs_dec04/gen_r12_fable/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | clean |
| `designs_dec04/gen_r12_opus/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | clean |
| `designs_dec04/gen_r12_opus/gen_wdt.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | clean |
| `designs_dec04/gen_r12_opus/meta.json` | `72f78105cb7ed067a3f95413aeb60d049c019fdbbd6645c3a03180d84e5e3d08` | 675 | clean |
| `designs_dec04/gen_r12_opus/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | clean |
| `designs_dec04/gen_r13_fable/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | clean |
| `designs_dec04/gen_r13_fable/gen_wdt.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | clean |
| `designs_dec04/gen_r13_fable/meta.json` | `d7e2a6052a4a1c510149d07e78d0bcca21d098946a0232b584eb2052f3c33b75` | 748 | clean |
| `designs_dec04/gen_r13_fable/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | clean |
| `designs_dec04/gen_r13_opus/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | clean |
| `designs_dec04/gen_r13_opus/gen_wdt.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | clean |
| `designs_dec04/gen_r13_opus/meta.json` | `8ab44f080878923ebc00faa53397f4c1f4f18197a585c2feb9003ceb6a2a7723` | 786 | clean |
| `designs_dec04/gen_r13_opus/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | clean |
| `designs_dec04/gen_r14_fable/diff.json` | `de7517c50fdbe786c6aa438d920ef8a112376dc2e84dfbdb9c6888fab3e00ffb` | 3845 | clean |
| `designs_dec04/gen_r14_fable/gen_timer.v` | `32629335cd1dbdc6ba22a298ccea52fe8baecb3b9391f70feb2b2200ccdadce3` | 26499 | clean |
| `designs_dec04/gen_r14_fable/meta.json` | `f175eaa55076a4205801503d1cd333954ad9014098ce0767eb92b08c41b61ffa` | 780 | clean |
| `designs_dec04/gen_r14_fable/spec.md` | `3796ed0eb24aae6681c05f9766f181c9e3c06034e057a122dac544517d620a90` | 16933 | clean |
| `designs_dec04/gen_r14_opus/diff.json` | `4d51d1c84b365478aa103b95c8863202939e80f96888ccc5e869783db39cb607` | 2628 | clean |
| `designs_dec04/gen_r14_opus/gen_timer.v` | `34b5482b71e38a21209d3779c079b292bfaec9f35c0d86bee6f49aaa0d4e3fc4` | 30040 | clean |
| `designs_dec04/gen_r14_opus/meta.json` | `3b50cb604e548c83142c290ba00eba2cbf9126b27b9151ff5afad1045edd4115` | 911 | clean |
| `designs_dec04/gen_r14_opus/spec.md` | `a1353d4a13b12fcde8f4e3bce54e698aaa6c6a46c19f8076e8e46053409a0087` | 20792 | clean |
| `designs_dec04/gen_r15_fable/diff.json` | `9fd76ac6bcb239cbfe74753050bbbe3ca69fd691d873479eb3edcc8d8831c289` | 6400 | clean |
| `designs_dec04/gen_r15_fable/gen_timer.v` | `4fe33d87b27d5c8f15abd587f57911e582234ce4bb0a1a475e1032da8e5d4441` | 40105 | clean |
| `designs_dec04/gen_r15_fable/meta.json` | `fe508505724d4f53d4bf99d5b6043003967e804fa2733c4eac6872a968f96943` | 822 | clean |
| `designs_dec04/gen_r15_fable/spec.md` | `59f7da9f8ae0e45dfe9870cbe422dcc802b0632db06289e169467f9cd69ca47c` | 21762 | clean |
| `designs_dec04/gen_r15_opus/diff.json` | `d4e3b89fcb0ff15fd1f2c0dab7382e6110cff71910ccbdd3f609368628f24b53` | 3329 | clean |
| `designs_dec04/gen_r15_opus/gen_timer.v` | `f753d5968c3f494b4c889d316a097d508e60005d153cc2af5086c62516c5b61e` | 33552 | clean |
| `designs_dec04/gen_r15_opus/meta.json` | `df869f3f5bbe6d34f9b2c53088798c43d904b2a1d6696c640e3626e209d79e6e` | 820 | clean |
| `designs_dec04/gen_r15_opus/spec.md` | `b4435cf0a26fa7688477503b5d127189be886117a175a48f33bf91b9064e66b8` | 20898 | clean |
| `designs_dec04/gen_r8_fable/diff.json` | `67f094a861a2d5e5584455310dade6debd697687c434590c5b3608eadb5ba760` | 6948 | clean |
| `designs_dec04/gen_r8_fable/gen_spi_tgt.v` | `1d40c234d51bb25e671f1a4972ea4929ece461f4253f8932af8020d86342d753` | 39909 | clean |
| `designs_dec04/gen_r8_fable/meta.json` | `069f19f4d0792f59abef0dcb1fcc10a027114df1058d6da9a0cb8bea3ca130a3` | 775 | clean |
| `designs_dec04/gen_r8_fable/spec.md` | `04d6fd55a628307488a0d5dbbf41df3662beadeadd95723e4d0164709148a5fb` | 20377 | clean |
| `designs_dec04/gen_r8_opus/diff.json` | `fc3f1cb8ae0c3019988add33e63a016f3dc39f225bc2ab7d0596e78d3d9fca1b` | 2796 | clean |
| `designs_dec04/gen_r8_opus/gen_spi_tgt.v` | `1c0e2a099f366323715317339292a99ca4da84bc51adf153551397606e7985c3` | 26903 | clean |
| `designs_dec04/gen_r8_opus/meta.json` | `5f6a78a2d59e9d562bab15edd6be295277f08fedf4f63951437d70c335243a75` | 759 | clean |
| `designs_dec04/gen_r8_opus/spec.md` | `67af05e3d13ccf6d82745d1c3648ba412e2cdbda58ceb246222bb3cdbdb02baf` | 19664 | clean |
| `designs_dec04/gen_r9_fable/diff.json` | `46198482e7a17308eee4c42137c8d819751b5199c39d7c78f57e6eaa3ff8ef6e` | 4759 | clean |
| `designs_dec04/gen_r9_fable/gen_spi_tgt.v` | `4b8c32f2e667d14d3b5b4c3e0f3e2ffa823f229712985f855b82825cc98c0259` | 34455 | clean |
| `designs_dec04/gen_r9_fable/meta.json` | `e58d8c3f367295ecfe5472543cc6a30c0aaccacab9c26ff8a13deba67281f7a8` | 779 | clean |
| `designs_dec04/gen_r9_fable/spec.md` | `1bc691fbc26ddc3f805e1527c86b8d934ff3bed88696cb5f1d8b03faf7f0a8b0` | 25860 | clean |
| `designs_dec04/gen_r9_opus/diff.json` | `7cc5e41e7670a17bd8b99371be077996dfe03f0ab48d01014ddb73807d04b5d2` | 4342 | clean |
| `designs_dec04/gen_r9_opus/gen_spi_tgt.v` | `ad6dfd87ea56628a9125741b40eddae003b7ce1522e613db65e1d98fd188f649` | 25421 | clean |
| `designs_dec04/gen_r9_opus/meta.json` | `72aa87a3602557f4aae80a79138ad9e1a669ef1052f85aa0eb4645b2fd748001` | 785 | clean |
| `designs_dec04/gen_r9_opus/spec.md` | `4562d7d5315c770313f9c7ea4458de12886e9834aa301186d695bb254a86930c` | 20777 | clean |

## Step 6, part 2: audit, keep rule, certificates and task folders (before the first audit or certificate)

- Frozen at 2026-12-05T13:39:02-08:00, branch `main`, HEAD `6349cf2573137d25e7b50b53263f85e2585745ee`.
- Glue over the tools the Step 6 section froze, with their frozen settings; nothing here changes them. step6_select.py (PREREG items 8 and 9, Certificates): per design, once step6_killrates.py has written its queue.json and screen.json, audit.py once per tier in queue order (the hard tier with --screen), then per tier the first 13/13/14 candidates in queue order that the audit kept and, in the medium and hard tiers, whose gpt-6-luna certificate did not fail both attempts. Certificates are asked only for picked candidates, one certify.py round dir at a time with the dry run's sequence (dryrun.sh). A failed certificate or a dropped candidate leaves the tier short; audit.py --only then audits the next 4 unaudited candidates of that tier in queue order (a refill, its list also kept in audit_<tier>_refill<k>.only). A short tier is never filled from another. Audit tries count across a tier's audit runs (item 8: one audit, at most 2 retries; audit.py counts per run): an audit a refill finishes after more than 3 tries in all counts as no valid audit. A candidate a finished run left received (harness check failed) stops that design. An audit.py run that stops is resumed at most twice, 20 minutes apart (a wait for an audit .lock another audit.py holds is not counted). A certificate never answered and checked stops that design (reported, not dropped). All certificate work stops if an ask gets failed requests and no answer, if a bug due at an attempt has no answer after its two asks, if both asks fail, if a request stays in flight, if a check fails, or if a round ends incomplete; a rerun finishes an unreported round. One --yes run at a time (results/hard_ab/step6/.select.lock). A first SIGINT or SIGTERM starts nothing new and is passed on (audit.py SIGTERM, a certificate ask SIGINT); a second kills; a third exits. Spend: certificates of steps 6 and 7 share $7.28 in guard dollars (DEVIATIONS entry 9); each step 6 round's budget is $7.28 minus every other round's ledger, so step 7's cross-family survivor certificates get what step 6 leaves. Before this freeze an independent review (3 reviewers, 10 verifiers) confirmed 7 defects in an earlier draft; all are fixed here. test_step6_select.py's 27 offline tests cover them, and an end-to-end run on a temp tree checked the one-run lock and the stop on SIGTERM. step6_current_killrates.py: the current set's kill rates by tier_bugs.py killrate's procedure, on the current set's buggy.v files; it does not change the current set (smoke run on 2 bugs before this freeze). step6_tasks.py: results/hard_ab/tasks_tiered/<seed>/, a byte-identical copy of the suite-mode prompt task plus one task folder per selected bug, and the per-design bug lists (build and check tested on a temp copy). step6_finish.py: per design, once selected and measured, step6_tasks.py build and check, then that design's FROZEN.md section (before its first solver call); at the end the GATE 3 report. gate3_report.py: the GATE 3 tables, from step 6's files. test_step6_select.py: offline tests of the selection logic. The 23 files below other than these six match their hashes in this file's latest earlier section that lists them (scripts/llm.py, which certify.py imports, in the Step 1 section; checked before this freeze).
- 29 files.

| File | sha256 | Bytes | Git state |
|---|---|---|---|
| `experiments/hard_ab/step6_select.py` | `e90963fe589b6bc95b1adff9c32a111c6258179fc802659d4325ad76dfa36ced` | 41199 | untracked |
| `experiments/hard_ab/test_step6_select.py` | `5cd68e151bc18e5ed4af78fb05216f6616b26b4a1b6221c4920ef65852ccd89e` | 26045 | untracked |
| `experiments/hard_ab/step6_current_killrates.py` | `d7bcea07e36cf346054fe7e9fc64cb70b06dc0c78fb8718218beca7710178cc6` | 9319 | untracked |
| `experiments/hard_ab/step6_tasks.py` | `e9f4ba9274b6603ab89273f4f85890210ee3b258a5e1aa183e0590b1aacf4608` | 11606 | untracked |
| `experiments/hard_ab/gate3_report.py` | `20182ffd9874ef6b979ae76304c28f4f580bcabcfe61f971caa5ee55bb602757` | 8366 | untracked |
| `experiments/hard_ab/step6_finish.py` | `0593febedf98622a1fb7a9cd3d32402bb9690292f9a96b8fdf33345627ae96d4` | 6018 | untracked |
| `experiments/hard_ab/DEVIATIONS.md` | `44f42de2c6dbd86b4a4b9ba36343bb92ee0cab9161b475032c68fcf7cf0ef34c` | 51883 | clean |
| `experiments/hard_ab/step6_killrates.py` | `bec634cf0b5f839227efa400c2b35179d29d317af87dcb9b6dcd4765a164d958` | 11633 | untracked |
| `experiments/hard_ab/tier_bugs.py` | `5f1c1e1c5172eb87a2a0018cd15ac8ab6f64d509d1e8d9268ef8026d7370f584` | 8227 | clean |
| `experiments/hard_ab/bugs.py` | `c3a97e48407cfb66f30d3f85b24a5bf0a6f21a4c34fdc9783c1f435874df4b11` | 12333 | clean |
| `experiments/hard_ab/equiv_screen.py` | `9aa03a39d291a6495bdf7995d4101cddf856d1ebb23ac74a1ec8a1b28b75f56f` | 13990 | clean |
| `experiments/hard_ab/audit.py` | `2760f56c2d43b9781510fdd63559a380dd9743705691fe0012cd1c666d501bf4` | 46587 | clean |
| `experiments/hard_ab/audit_check.py` | `45dcd3f52656e846f9cd162f8bd1c1f1f1c5113032596774cacaf9d2f6aa82a9` | 8429 | clean |
| `experiments/hard_ab/witness.py` | `4f45dcd7f022e1c51f25e0739cec9a7077978549924a5989b181986267861dcd` | 8785 | clean |
| `experiments/hard_ab/prompts/audit.md` | `80cd10d271b4790cdbbb246ed8dba97aec833e46307657e3af9e1e16a5571065` | 3936 | clean |
| `experiments/hard_ab/certify.py` | `5390a538e1d786ece85e7d746c6cc2150ad0dd0d8aaedbe2d6949555c2db70a0` | 30391 | clean |
| `experiments/hard_ab/prompts/certify.md` | `66f6ae714a9adfb264c4055afcc0ad79386dc9b62e2f8afc3a183f65a2908471` | 814 | clean |
| `experiments/hard_ab/freeze.py` | `ca121f7aa54a217dd6b3ba6c0b5874a2d85c0451edd4c2718e5964cea7c19c9f` | 4173 | clean |
| `scripts/diffcheck.py` | `6a3bce142265b877bad5efb0580974712b0f1823e188d913136148b7af2b017f` | 8128 | clean |
| `scripts/diff_test.py` | `406da031a10823e738a7683cc4881fb43aa888aa35c9354959eb324adaaabe22` | 13696 | clean |
| `scripts/sim.py` | `31d74e3f628acb01afcd81ad265a1a4df3324f9249622ede7d9bf0483908ccce` | 7134 | clean |
| `scripts/inject.py` | `b7e23660f6821605cf7e66707f37bfa3a0abc0dba3113f7ba5cdc31c01d112fb` | 21012 | clean |
| `scripts/inject_subtle.py` | `d29a7780408189a2e9669f3317a42ec505ecccd1649e4e9f688ce55f671fdc47` | 11903 | clean |
| `scripts/testgen.py` | `5d1de144e19298ef3674eb09145f000389f65defa5c6c4134963136d2069b655` | 21220 | clean |
| `scripts/run_testgen.py` | `0614629ad3fe07282a601c8e5749343b21da0586ed9e316b3562f678b5f47870` | 28571 | modified (M) |
| `scripts/check_agent_spend.py` | `cc55182b0dd884328b6ff3c8d1a43ecd7ec58093e504a8f5e031e242a8380ef7` | 10142 | clean |
| `scripts/llm.py` | `b551b1cd43861553b2453dea6f7cae3d82128bb40afe66e6a05bad59e2d331d3` | 13581 | modified (M) |
| `results/hard_ab/gate1/certify_dryrun/config.json` | `ceb4420abfa33590d0764938326624c478224b199d48209464a431e748fcc2bb` | 10777 | clean |
| `results/hard_ab/gate1/certify_dryrun/report.json` | `70d00115e3eeb587398c191d8b8e72f3cbe1adb4f4c3426a6623524c381bf51d` | 8349 | clean |

## Step 6: gen_r12_opus's bug sets (before its first solver call)

- Frozen at 2026-12-05T19:05:38-08:00, branch `main`, HEAD `6349cf2573137d25e7b50b53263f85e2585745ee`.
- step6_tasks.py check passed at 2026-12-05T19:05:36-08:00: spec.md and golden.v of the prompt task (t_0112b4428d, byte-identical in both task folders), of the current set's 40 task folders and of the tiered set's 18 equal designs_dec04/gen_r12_opus/spec.md (sha256 5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627) and gen_wdt.v (sha256 5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca); every buggy.v has the sha256 frozen_bugs.json lists. Current set: easy 40, medium 0, hard 0, untiered 0. Tiered set: easy 13, medium 2, hard 3 (quotas 13, 13, 14).
- 113 files.

| File | sha256 | Bytes | Git state |
|---|---|---|---|
| `results/hard_ab/step6/gen_r12_opus/candidates.json` | `2ebd6b12ff62d5461f0324c727887c7f280226d8895de1253c42d5e7bbb20922` | 225723 | untracked |
| `results/hard_ab/step6/gen_r12_opus/queue.json` | `2a88582aed7e20750972bf7ecff022f5bbc0b3272d677c8e6ff46f5e1f06acda` | 14810 | untracked |
| `results/hard_ab/step6/gen_r12_opus/screen.json` | `62a4d3bc939ff383440a9c91d57883bda17b5d4fb46ba90327fc7d171b026064` | 20653 | untracked |
| `results/hard_ab/step6/gen_r12_opus/selected.json` | `73e568a68d95921d606c6cfd1ee2df6bef24573928ce0506a33d30096a08911b` | 20798 | untracked |
| `results/hard_ab/step6/gen_r12_opus/drops.json` | `8d839b183c75a897fd05471e65af4fd992224d5474ba5c3d04a7ca723b457a07` | 2400 | untracked |
| `results/hard_ab/step6/gen_r12_opus/mutants_tiered.json` | `536273b79ab79557df1144ea5d05fb156ebb6bef271ca9278ba0236cb6864e0b` | 349 | untracked |
| `results/hard_ab/step6/gen_r12_opus/frozen_bugs.json` | `2958f7523c1cf45ea284ea49747b2e3adfd948b86cdca46d8749c41482ba8516` | 31126 | untracked |
| `results/hard_ab/step6/current/gen_r12_opus.json` | `c8dce3936e20b02c8c3ced2d2f647bbe4799028f9d790ef422cd288aa31bfa1d` | 745 | untracked |
| `results/hard_ab/step6/current_kr/gen_r12_opus/killrates.json` | `f8ff2a695ea520604676f8ffa3325cdb9dd3f7bda4de5e38191d33793a5b15d6` | 166398 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_0112b4428d/buggy.v` | `4aa3c81b4efca32b21628989b4bee8ff1e87167f3061eebcabef9736f2d69c50` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_0112b4428d/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_0112b4428d/meta.json` | `2e99942735dbb7428f8ee8d962b9a6c7c035462be7e5171ed42552b38a4425c0` | 989 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_0112b4428d/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_0112b4428d/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_08b7aac401/buggy.v` | `0b9ef06f7db78e23d476a6b59aaf7b13eb8d2312331fd814d58a817cdc8a8ca8` | 23315 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_08b7aac401/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_08b7aac401/meta.json` | `e08ff1fb437491d443541c693624034acf1745589134b72cc2e9051b3337677b` | 774 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_08b7aac401/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_08b7aac401/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_147172fdfb/buggy.v` | `3fe8681cba29d3c22f0d9d0b64c40dc4a8b690610ec6083db9738beb27211dca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_147172fdfb/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_147172fdfb/meta.json` | `4a1981ba11a84845c38803f03575055ed42feba095462a1d941b9e2dee34d372` | 770 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_147172fdfb/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_147172fdfb/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_2c34d6cf80/buggy.v` | `613395f6bd7d17a97a09577529dc00256e953ca017f6f309233a05e822c19a88` | 23323 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_2c34d6cf80/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_2c34d6cf80/meta.json` | `a0bd6e8bf7d6df5ee7c0fd91a22a5614dddacc2fb2c5b2fad30ea749726b640a` | 845 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_2c34d6cf80/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_2c34d6cf80/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_39cea24207/buggy.v` | `2a4caff94993b9ecaa857c9ab41324d7072739208a29ed501ee606faa7ee3288` | 23323 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_39cea24207/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_39cea24207/meta.json` | `010ebfb0793e29fec1c335f6e40300e86e9b32e4193e709fec5073a6f6d0eb71` | 686 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_39cea24207/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_39cea24207/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_3d7f3fb0c3/buggy.v` | `dba4b583aafd99b57033f32d77585b2a2da6afa145120f31a4ee36cbb4612da0` | 23323 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_3d7f3fb0c3/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_3d7f3fb0c3/meta.json` | `07ff235aa3113c9e0a811ca5f6676242381e9854d732346ee850770520328137` | 569 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_3d7f3fb0c3/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_3d7f3fb0c3/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_76e6c8b6be/buggy.v` | `60fa5429c51bd6cc4f6f765bfe2f9fe3457376a11bcb6479681a7c0db924113a` | 23323 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_76e6c8b6be/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_76e6c8b6be/meta.json` | `9d6a8924d89611692199982e987748c5c42e4d1fba8ce46a367812f1b983f432` | 1024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_76e6c8b6be/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_76e6c8b6be/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83cfa4bf3f/buggy.v` | `30b517e57eec1c36217820d2b8e34f12d5b6608a8824b78c034359f227687056` | 23306 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83cfa4bf3f/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83cfa4bf3f/meta.json` | `d65f151b4274e4a0b0bb781e3f331a2e9754b42c0b25cf373d5b6f5b0a497f37` | 681 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83cfa4bf3f/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83cfa4bf3f/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83d49d9619/buggy.v` | `a69e0a6d5039e8acf6aee03fdd8d3110e17cafd2be9c280058e01d1656ce039e` | 23319 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83d49d9619/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83d49d9619/meta.json` | `de3c9cdf75d23052481b261281ca26a2313dce278a0475d7fc97b3ad133ed7da` | 681 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83d49d9619/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_83d49d9619/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_89023ba748/buggy.v` | `5796525c2cb2023e334c447c8283ce88c9a4499ef5270a383de609eca4de0e14` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_89023ba748/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_89023ba748/meta.json` | `4562044000a9f06c436eb8de84deeb93a29bd2ec30b0212928e900b56fa6e116` | 690 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_89023ba748/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_89023ba748/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_bb58bffc12/buggy.v` | `0b9ab5312c0da6d9451eb3fc0ea2c211d319c84e669dc8e2cfefa23f5cf0d4ab` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_bb58bffc12/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_bb58bffc12/meta.json` | `599351a2d688021c9cf63b53d3d3b02ffcd75fc04236dbfaa41311b382ed3187` | 822 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_bb58bffc12/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_bb58bffc12/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c24c404dc0/buggy.v` | `74a2cd830ba453d5c2535911333b1ad06847d51a1e35f031e4edce51313600ed` | 23323 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c24c404dc0/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c24c404dc0/meta.json` | `b10e0820819ae2e30c3528f822e9344740efcad88fe9ef9cd15c2631bc912975` | 826 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c24c404dc0/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c24c404dc0/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c67efdd21e/buggy.v` | `c50ce8b41a210dbe07b07240acc08d4ffed9bdd248cc3cf690f97ec701a5db41` | 23301 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c67efdd21e/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c67efdd21e/meta.json` | `92a0a326cc1f5e7435fe883a3be0e1360625e6e9ae3e990d6cf037d634265f85` | 882 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c67efdd21e/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_c67efdd21e/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cb2ec6d4a9/buggy.v` | `de655bbef42f297cd689a48cd6ded8695fbf36d0bea9aaea035232e0667ca41f` | 23323 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cb2ec6d4a9/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cb2ec6d4a9/meta.json` | `b59c0d56c9fda017c591a62e11f467075f044ecadad8d078452787b0f0f21fae` | 749 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cb2ec6d4a9/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cb2ec6d4a9/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cfe26d2636/buggy.v` | `50e5180578859a4c38d72ce020c5e99f9579ae7a3eeb4647030cbd2bc891ad85` | 23323 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cfe26d2636/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cfe26d2636/meta.json` | `b158ae158a5fccd932453971f5dca7ff15960dda3e383982f3d342918773d7b6` | 804 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cfe26d2636/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_cfe26d2636/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_d38dc64d59/buggy.v` | `dc17e6241a9117758b9158924580f2b9f1de82d1972bd602d1dc7353f7b9a91d` | 23308 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_d38dc64d59/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_d38dc64d59/meta.json` | `104d276277df6a8758fd186d6dc043d80e0ae2d8bdd43080037ffa86fb499fdb` | 782 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_d38dc64d59/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_d38dc64d59/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_dcd878ca1e/buggy.v` | `4caff400c0263c49da2c2343c331aff20bb4dc823a22886f9af42d184cf61a4a` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_dcd878ca1e/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_dcd878ca1e/meta.json` | `cb0694128763f6577c207567a394a95061214be2a3e0eda59040a6998a98f00a` | 642 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_dcd878ca1e/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_dcd878ca1e/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_e46228fa21/buggy.v` | `7a8599bde5d7c09dcaee0cfe7f627cf9262da0e9b69124a36d8a8a48df5cf257` | 23310 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_e46228fa21/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_e46228fa21/meta.json` | `9d4906eacabe000d38bc61e94cd002f9aec4eb1c960b63d728d4dd2a2795faf1` | 908 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_e46228fa21/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_e46228fa21/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_ff57ae641e/buggy.v` | `5ea56753c5f948df77f635f067ea2a3338e08d9ec13a0b7c080be4d8511644e9` | 23305 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_ff57ae641e/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_ff57ae641e/meta.json` | `edc330b6f19d4e2c575441bf30769ce492ec3614819a752a2f851bf309665896` | 704 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_ff57ae641e/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_opus/t_ff57ae641e/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | untracked |
| `tasks_gen/gen_r12_opus/t_0112b4428d/buggy.v` | `4aa3c81b4efca32b21628989b4bee8ff1e87167f3061eebcabef9736f2d69c50` | 23317 | ignored (not in git) |
| `tasks_gen/gen_r12_opus/t_0112b4428d/golden.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | ignored (not in git) |
| `tasks_gen/gen_r12_opus/t_0112b4428d/meta.json` | `2e99942735dbb7428f8ee8d962b9a6c7c035462be7e5171ed42552b38a4425c0` | 989 | ignored (not in git) |
| `tasks_gen/gen_r12_opus/t_0112b4428d/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | ignored (not in git) |
| `tasks_gen/gen_r12_opus/t_0112b4428d/tests/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | ignored (not in git) |
| `designs_dec04/gen_r12_opus/diff.json` | `d974a46fd05da42f799b4824af6d19ebda7f8c5838b1a82466231f4ddff60234` | 3405 | clean |
| `designs_dec04/gen_r12_opus/gen_wdt.v` | `5fb17508f89cd0c49eb2ba68d8e14b2d51bcb36a01a04e23a1dfa1861ce2d7ca` | 23317 | clean |
| `designs_dec04/gen_r12_opus/meta.json` | `72f78105cb7ed067a3f95413aeb60d049c019fdbbd6645c3a03180d84e5e3d08` | 675 | clean |
| `designs_dec04/gen_r12_opus/spec.md` | `5a28fe21b1fa988df6df8d3bf0b8e8c8357240cd45210ca5285ef52307dbb627` | 16181 | clean |

## Step 6: gen_r13_fable's bug sets (before its first solver call)

- Frozen at 2026-12-05T19:06:40-08:00, branch `main`, HEAD `6349cf2573137d25e7b50b53263f85e2585745ee`.
- step6_tasks.py check passed at 2026-12-05T19:06:38-08:00: spec.md and golden.v of the prompt task (t_060b63d73a, byte-identical in both task folders), of the current set's 40 task folders and of the tiered set's 21 equal designs_dec04/gen_r13_fable/spec.md (sha256 27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e) and gen_wdt.v (sha256 88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7); every buggy.v has the sha256 frozen_bugs.json lists. Current set: easy 39, medium 1, hard 0, untiered 0. Tiered set: easy 13, medium 5, hard 3 (quotas 13, 13, 14).
- 128 files.

| File | sha256 | Bytes | Git state |
|---|---|---|---|
| `results/hard_ab/step6/gen_r13_fable/candidates.json` | `7255f536ecabcabe14910b6ca502fe9247984d764f815edf23834543740b5736` | 249562 | untracked |
| `results/hard_ab/step6/gen_r13_fable/queue.json` | `a5ef0ac961e074666bdb2e3e485b32e72043a2e73134a2ea284deedb3369aa8b` | 14271 | untracked |
| `results/hard_ab/step6/gen_r13_fable/screen.json` | `e5d04befa60fb721967a143f5c75caf8d48400874267ada57d5bf2c8cc2616ea` | 2184 | untracked |
| `results/hard_ab/step6/gen_r13_fable/selected.json` | `ba68f73b33d423231855d859d983ebf7f163e0a42e357387552e53c5dd6c1435` | 23996 | untracked |
| `results/hard_ab/step6/gen_r13_fable/drops.json` | `f4368f98746cc7016548c52a3abdd67f84700dc813380b64d78c6388b4d9ea57` | 1533 | untracked |
| `results/hard_ab/step6/gen_r13_fable/mutants_tiered.json` | `855226403d993e1724ba7f95998cf8a30cee856c1e309d0bb507426e7f3c86dd` | 404 | untracked |
| `results/hard_ab/step6/gen_r13_fable/frozen_bugs.json` | `1342d01a8762b25b119c7908bba6537c3f3db3c04d9b590485d3ddd4313cec67` | 30998 | untracked |
| `results/hard_ab/step6/current/gen_r13_fable.json` | `fd37d4ec47bbe070d44a447003fb987033b85eda1a35a41dc7e9c333d0c6160c` | 746 | untracked |
| `results/hard_ab/step6/current_kr/gen_r13_fable/killrates.json` | `6b1ec027f1cc09fbfb4d6aae44dff6608f418270061be5604a6eaf12010b75c7` | 161566 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_040119bf90/buggy.v` | `5b87c11bd4f3012cf0784ea071e457108b1b3f4081320524992786f2092e6340` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_040119bf90/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_040119bf90/meta.json` | `49328eb6c1107f19929edd58a5aa0c03c4262a73788384a9da5d5e6d85711c7c` | 811 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_040119bf90/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_040119bf90/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_060b63d73a/buggy.v` | `b297d46b2f5bb31dba9fb157a2c2157bd0485f809a5e9af7002c5eec61071384` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_060b63d73a/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_060b63d73a/meta.json` | `62c02a0953025542516c31a4600cbb0c641437e3f3f235da020726d2584c25c4` | 756 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_060b63d73a/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_060b63d73a/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_14c1af4e2f/buggy.v` | `9f7161bc3a17838c943e4c04001cf23b06dce4cfcc3acd4656a14dd6916c5bc5` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_14c1af4e2f/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_14c1af4e2f/meta.json` | `bda03ad7ece06c1fce0e0cb2916283a7092b7f31cbb4697a3b8fa710f379429b` | 877 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_14c1af4e2f/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_14c1af4e2f/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_189b74b01e/buggy.v` | `f41a57d3cedb7e7be7b3f6e96b68f7e37b5b7c73ffea79de094108bd944bfb24` | 37484 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_189b74b01e/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_189b74b01e/meta.json` | `ab9f6746537f40cf3342daec964b99a16cce2b027a6750c280a9d378b709c988` | 818 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_189b74b01e/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_189b74b01e/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_1c27f26554/buggy.v` | `354ae5f2f85b3897980a982573194f34201aa3c1af63a33f76ebe5df3e8d3329` | 37484 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_1c27f26554/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_1c27f26554/meta.json` | `5141971493a2b7d6789afcaa356890de70d0e77fbcaac5e7c9c44e8589a0c939` | 818 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_1c27f26554/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_1c27f26554/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_22c65e42be/buggy.v` | `c6f123c8a34c49ad7a54b2d17b2bd108adcaf265f0e6f9a35b322b9c2db990f9` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_22c65e42be/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_22c65e42be/meta.json` | `d552d2be1030e1c05b6e52dddaf32afee0c329396edc4c2a49336050e9383be7` | 875 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_22c65e42be/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_22c65e42be/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_2f840024af/buggy.v` | `331935fe441cd758fc92107920faf4cc9f5f5a9f530942d583f0766650d36db2` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_2f840024af/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_2f840024af/meta.json` | `55f5a5e0eb319d71738231620eb5060829b122554d2d84ffba5531f9b869929a` | 764 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_2f840024af/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_2f840024af/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_338f50e792/buggy.v` | `2eece7461e6d99eb20b2fa0a20c0e16d6b63396a1c9927334e3eaeb3e3c29b63` | 37460 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_338f50e792/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_338f50e792/meta.json` | `6be4e2e624300b4e65de771576ff455d06ff55429f33ddb70f0f2e659b933a6e` | 778 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_338f50e792/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_338f50e792/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_348042bd60/buggy.v` | `658d395d56179adbaf2b38dc23df032a6e4d95d4e3253d0708f0077bccd665f6` | 37474 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_348042bd60/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_348042bd60/meta.json` | `9467062e07c3d2bdb9aebd86aa3405a4ba47a7e724c9989d5627dfce72ded5e7` | 716 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_348042bd60/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_348042bd60/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_3832945e97/buggy.v` | `623c628b65a1978b3544a7956d1908ffd5237b895d7561a92048177c784d49b9` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_3832945e97/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_3832945e97/meta.json` | `14c7ed4ec6ba92ab70c4b9ec2bb364b9efe79553f3e7414bc2d81e95cd564758` | 765 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_3832945e97/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_3832945e97/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_4164c2caf9/buggy.v` | `616cdd3ce1010bf390181ecb75642ab50270dd3ac84f3860a27b795f71b424d5` | 37472 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_4164c2caf9/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_4164c2caf9/meta.json` | `5773ef2c801aa59aa86580afceb1c1313a3b2802da61c7874e27474c74e596ba` | 753 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_4164c2caf9/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_4164c2caf9/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_42f8839778/buggy.v` | `75840231aeb6c312f4cad5bef7fa9a7376effed12fa96ac0e9e659025d29a07f` | 37484 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_42f8839778/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_42f8839778/meta.json` | `766f2518d9a7dfaee1ab56beef04c9319ddd28064c30e35ae9ab1d917a8add95` | 814 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_42f8839778/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_42f8839778/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_59b14ce80f/buggy.v` | `326f752eea7b9d223c9f8e2b160bb7712648f7c6394bad23cd37e220950f08c8` | 37466 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_59b14ce80f/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_59b14ce80f/meta.json` | `873bd20f6c50e8a46c18226e70f8aa4eb3b000025e9fd6b50b87db6acfeb7d8a` | 761 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_59b14ce80f/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_59b14ce80f/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_6f3158bbe3/buggy.v` | `cab0ded07da4f1905ad20fa51b9a7d1868e3219d50b5297540b05a24244aa7be` | 37460 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_6f3158bbe3/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_6f3158bbe3/meta.json` | `0d5c622089553e0ea60ecb915931154999178da5b0968eab2964475295213344` | 780 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_6f3158bbe3/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_6f3158bbe3/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_7752710f84/buggy.v` | `b33776d44a275cef6c26a25f875f306d41a2dfa1ff01c3feb6811c1279e456ad` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_7752710f84/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_7752710f84/meta.json` | `c2406a6d6663a7226650c6b5bbc8499383b705a42fa61d717af543439a091164` | 819 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_7752710f84/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_7752710f84/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_85c597e03f/buggy.v` | `85771dae85922a24f1bef901672f4d138c637fb37dcae4af3e6a63070f830ed4` | 37484 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_85c597e03f/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_85c597e03f/meta.json` | `fbc9c352d72735a9062fa47d5058ceb17841aaa4be6eef9bd2e4d158f898715d` | 713 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_85c597e03f/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_85c597e03f/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_97fbb19600/buggy.v` | `d4c4180853d7e38b211b9c6da01bad1b917492603f66ffb58bdc4cb8b0f310bf` | 37484 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_97fbb19600/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_97fbb19600/meta.json` | `e1a25d5798dfba16552861290cb16baa3a0449d6f6c73916ec78eb2851385fe6` | 804 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_97fbb19600/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_97fbb19600/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9c297b1dcf/buggy.v` | `59bf5b02483937d702b43deb00e69b8eba596a32b172802a5ea0d42324f5b00f` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9c297b1dcf/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9c297b1dcf/meta.json` | `342c3fa4e6a27e5c5613a8c0223e13306978a122a90e2c75301faeb9b4854464` | 853 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9c297b1dcf/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9c297b1dcf/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9ea3f2a97f/buggy.v` | `1b1758dffeba081b781640c9cd7d54d592c7b795fd2a094151884d1204a9e7a1` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9ea3f2a97f/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9ea3f2a97f/meta.json` | `6419ccdfec58c3da014b34b048b6894eb2764aa12d569e7d58f7c45a1d5a5fee` | 764 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9ea3f2a97f/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_9ea3f2a97f/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_cfd0a35ce8/buggy.v` | `b3b649db9041751627054e368702b3cecabffa3af7e63ebe5c748846454e28a0` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_cfd0a35ce8/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_cfd0a35ce8/meta.json` | `64d815e9fd839b10bd6294d21960bbd9beb1f0c2f344d92da824de74d704f609` | 825 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_cfd0a35ce8/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_cfd0a35ce8/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_ebfa95c141/buggy.v` | `a44309ab2f317766aa193aa81f9eb21f6b5974a2e322cf00daf1ac030e1f8edf` | 37482 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_ebfa95c141/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_ebfa95c141/meta.json` | `2ab9c4fe319a7374ce053d329c0a1f0fd2f0c5fe5dd8267cbca23757cfa2f3ad` | 648 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_ebfa95c141/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_ebfa95c141/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_f2a2619907/buggy.v` | `7250266793cc275979327431dab37af465dd43667047ca794ef381918b773353` | 37467 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_f2a2619907/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_f2a2619907/meta.json` | `bbda80d7e6daee3887e2866366a349557aa625cd867dc19d42a485fa599e8439` | 695 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_f2a2619907/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_fable/t_f2a2619907/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | untracked |
| `tasks_gen/gen_r13_fable/t_060b63d73a/buggy.v` | `b297d46b2f5bb31dba9fb157a2c2157bd0485f809a5e9af7002c5eec61071384` | 37478 | ignored (not in git) |
| `tasks_gen/gen_r13_fable/t_060b63d73a/golden.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | ignored (not in git) |
| `tasks_gen/gen_r13_fable/t_060b63d73a/meta.json` | `62c02a0953025542516c31a4600cbb0c641437e3f3f235da020726d2584c25c4` | 756 | ignored (not in git) |
| `tasks_gen/gen_r13_fable/t_060b63d73a/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | ignored (not in git) |
| `tasks_gen/gen_r13_fable/t_060b63d73a/tests/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | ignored (not in git) |
| `designs_dec04/gen_r13_fable/diff.json` | `b9b03dbad555b9d6a5451de5372224183ab003df41c4f4f15e075133c618fb00` | 2987 | clean |
| `designs_dec04/gen_r13_fable/gen_wdt.v` | `88e2962dc8482c19f9d6b817083fb8eaad5e7b16b8884792ceccafff6f5f68d7` | 37478 | clean |
| `designs_dec04/gen_r13_fable/meta.json` | `d7e2a6052a4a1c510149d07e78d0bcca21d098946a0232b584eb2052f3c33b75` | 748 | clean |
| `designs_dec04/gen_r13_fable/spec.md` | `27a06b8d410efd129b6e068d9874d9cdfb61c638ecb496d4acb32f1bc38a050e` | 20983 | clean |

## Step 6: gen_r13_opus's bug sets (before its first solver call)

- Frozen at 2026-12-05T19:06:41-08:00, branch `main`, HEAD `6349cf2573137d25e7b50b53263f85e2585745ee`.
- step6_tasks.py check passed at 2026-12-05T19:06:40-08:00: spec.md and golden.v of the prompt task (t_005c908e02, byte-identical in both task folders), of the current set's 40 task folders and of the tiered set's 18 equal designs_dec04/gen_r13_opus/spec.md (sha256 37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e) and gen_wdt.v (sha256 cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12); every buggy.v has the sha256 frozen_bugs.json lists. Current set: easy 40, medium 0, hard 0, untiered 0. Tiered set: easy 13, medium 1, hard 4 (quotas 13, 13, 14).
- 113 files.

| File | sha256 | Bytes | Git state |
|---|---|---|---|
| `results/hard_ab/step6/gen_r13_opus/candidates.json` | `decdb1d3c871d3f649b0aaa699f8864326ac01e73f2ed5e447a6d4d6ab362f2b` | 528630 | untracked |
| `results/hard_ab/step6/gen_r13_opus/queue.json` | `6c8bbd61d7e6e611f34a71b6467596e443cdbc3cbb10921a47041bd15d5e4a53` | 30663 | untracked |
| `results/hard_ab/step6/gen_r13_opus/screen.json` | `5c8f168879b77c7909069975471409f95c80bae868408314b332b797afbcae54` | 13314 | untracked |
| `results/hard_ab/step6/gen_r13_opus/selected.json` | `8ddb444eefebae4267c4dae2b8f99c5964ead78d40bedeb154d9246f0922184c` | 21241 | untracked |
| `results/hard_ab/step6/gen_r13_opus/drops.json` | `ab62b4a2ebeaf160afa2ea3c8411dba08f625cdb0e4c238ac3e5f2a6cbe721fe` | 2110 | untracked |
| `results/hard_ab/step6/gen_r13_opus/mutants_tiered.json` | `c3f823a67bd9003c609c754c46fd62a36c0e61516095c071a29c7534ba0d9a99` | 349 | untracked |
| `results/hard_ab/step6/gen_r13_opus/frozen_bugs.json` | `cbb38b2842796402ad7c377f3813deaadb71255103bdc6a1e5ea3c92843fc10d` | 30311 | untracked |
| `results/hard_ab/step6/current/gen_r13_opus.json` | `5176af6837e1a5f1675e31e3933852c9dd4dfd232dd5db9a9b364f6315ae9824` | 745 | untracked |
| `results/hard_ab/step6/current_kr/gen_r13_opus/killrates.json` | `aa932f19a1fafef22fb9b80e4bf2f1317e1e96c9b846d2465b8960c356a6dc52` | 160121 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_005c908e02/buggy.v` | `e2dcc7464ef09203c42427b251f5a694f4717598fbc1df13c21eb4a328dee87e` | 38026 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_005c908e02/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_005c908e02/meta.json` | `194c89c70ebada471c28a74187972eb091ba46cb1222a864028b7b79cf5c81d2` | 1190 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_005c908e02/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_005c908e02/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0621868f58/buggy.v` | `0a77107c166556a3d46448f84014e30bab00e69c3ab1545a904ad32a5a9e2f6f` | 38030 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0621868f58/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0621868f58/meta.json` | `23998fdc3dba4b202023dab739a6c3ea4bd4259d495f12d69ffea890b843ba22` | 891 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0621868f58/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0621868f58/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0a163059e3/buggy.v` | `0b8feb64d5b3f04cae4f4a40958f974ab3753ede0215a91f08274b35e88dd478` | 38030 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0a163059e3/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0a163059e3/meta.json` | `cd6029f10091094852e51dfa938488445698f44c2ec9ada7b4b5bd1a5fb3e217` | 816 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0a163059e3/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_0a163059e3/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_19801ea019/buggy.v` | `7bec8a0a4a0f536c68cdc5f787ed39bc6b769ff728d9446c36c289924b89471d` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_19801ea019/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_19801ea019/meta.json` | `8e58e53b25fe7f53b34c3137fcd1207320c0dd2d5e86ea670653658503671382` | 661 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_19801ea019/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_19801ea019/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_2d3f0a9842/buggy.v` | `e757d1901b5a25cbd6494089134786dabc23d2758eec54bac187b4109c9cc76f` | 38015 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_2d3f0a9842/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_2d3f0a9842/meta.json` | `0c47b45b40d866e256030af9aeb13d9a1fed0933d67331bcb79d807f87aabceb` | 879 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_2d3f0a9842/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_2d3f0a9842/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_424f9137b0/buggy.v` | `5640fffc0569fcb989404e5486a694a51d0291799cc97282e519bf5d5e459e10` | 38019 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_424f9137b0/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_424f9137b0/meta.json` | `a3ee36caf955fdf47588d0faa27e3d57a8f0dd4d1a03451fe7b8a304c7d212b5` | 783 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_424f9137b0/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_424f9137b0/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_48ce7c39a2/buggy.v` | `d465ed3d22827aafe6fb38be1a204d166d14ddd6fa7ddf1f91cc2adaee81333b` | 38030 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_48ce7c39a2/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_48ce7c39a2/meta.json` | `61f4b4c47a96e9da052c5fc9024f87d8c407d9c91666706bcbd76cceecc021d6` | 845 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_48ce7c39a2/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_48ce7c39a2/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_66b61cc95f/buggy.v` | `6751912dc9016828b0de4128ff1ca97b20c098a881924da314316c12f1dd7d14` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_66b61cc95f/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_66b61cc95f/meta.json` | `c73d3f2ace8eeb3e26997cfd3369a662f254c82bd65e4cf726ee0818e66aaee8` | 702 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_66b61cc95f/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_66b61cc95f/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_67100e6207/buggy.v` | `b0d050e033093dd88f401e8474274ae5572a2af6dacfa8391fa37d2508b05886` | 38030 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_67100e6207/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_67100e6207/meta.json` | `8558da4d68c29676c4962a10adfdfe2b74c47653e08b91dfb1b9bf0596c74486` | 763 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_67100e6207/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_67100e6207/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_83bbd442a9/buggy.v` | `b1dfb19f476af2eaf93f4e6f8da917b511e99712206cae7a1476d9472ad903c8` | 38005 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_83bbd442a9/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_83bbd442a9/meta.json` | `f3bfba171059c855d69145eab18b71fcea6351738bbf9e671dc070858836fcea` | 719 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_83bbd442a9/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_83bbd442a9/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_85dd6474f2/buggy.v` | `2777779fe9dc7536de2382cbfac0ef8450f1578c2ddfe3ad55333821e7e76577` | 38028 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_85dd6474f2/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_85dd6474f2/meta.json` | `20fb57d265d0187693cd96c708af7f27ee445f75f84d8f115b5b40ffda3ab019` | 721 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_85dd6474f2/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_85dd6474f2/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_b84f1d3cbb/buggy.v` | `c9ea46b5d22ed0fca70fe114862643355dbf575f2fab5864f89c7411be80ac8a` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_b84f1d3cbb/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_b84f1d3cbb/meta.json` | `3a1389de86e58db2614867c21863b31f99a80fe6d99cb28a577e0fee283e9c13` | 729 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_b84f1d3cbb/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_b84f1d3cbb/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ba909559f1/buggy.v` | `eb55a234610acee2a01e9a89f99429c0c10034b53707350611c198e1af91d706` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ba909559f1/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ba909559f1/meta.json` | `f1cde9cd8c68fd1ae408b0d5a1ccf76cdc30df4b56cad836efee4d0afc43e887` | 692 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ba909559f1/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ba909559f1/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bea2da53ec/buggy.v` | `c9acf36641d397e57edf7b7a32d1db90207caa3d7dd197eda9b2a9f63b6aafe8` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bea2da53ec/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bea2da53ec/meta.json` | `b342cf1db52620092c11ce70ebc0a7dac1794ff718e7a975ea44f423bb5cc1d8` | 836 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bea2da53ec/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bea2da53ec/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bf886d0520/buggy.v` | `fb578c95d1551ec826b53fa593ad82f2f26d8c878f22b6d23a7a739271ac6e37` | 38015 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bf886d0520/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bf886d0520/meta.json` | `04f7a26b912cfb2e251c9ac94a69c4ddcd5023ece8d85274cd638fe97f71de66` | 738 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bf886d0520/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_bf886d0520/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_c7e93d62c9/buggy.v` | `54f767bde0ce67f13e6d457a2509ceacf503d673d5fd116cd66cdcdb9bd7b244` | 38017 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_c7e93d62c9/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_c7e93d62c9/meta.json` | `cce9d495be814847db260e1ffe49fe1a1e088d9fcb888a2e27481b4e36f7687c` | 915 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_c7e93d62c9/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_c7e93d62c9/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ebd1ab5f28/buggy.v` | `8bb1b433bc1a135c32541e343a68abd4ac761de9fadcfab4db1bc41097f91de4` | 38030 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ebd1ab5f28/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ebd1ab5f28/meta.json` | `d77337d8f46d617b36712bd12c1942e09186390718d3a1972e62e36bb0967ee4` | 766 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ebd1ab5f28/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ebd1ab5f28/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ee7f0411b3/buggy.v` | `a4020478346151ad4b48598cb12dafca2bb024b072c0ec4fa304da17d48002a4` | 38018 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ee7f0411b3/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ee7f0411b3/meta.json` | `4c920b37c5d118e658909a4b56004903d84bff31ab78a4553944d905da57114e` | 742 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ee7f0411b3/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ee7f0411b3/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ff2717f0b7/buggy.v` | `0841007d917a015d80a36e26b37dbaa51786282532555610f31645bb5661f459` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ff2717f0b7/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ff2717f0b7/meta.json` | `9f6cbcd6316f1bbc320037bb82d92945465e574b1e01c6653b257ec7b77071af` | 881 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ff2717f0b7/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | untracked |
| `results/hard_ab/tasks_tiered/gen_r13_opus/t_ff2717f0b7/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | untracked |
| `tasks_gen/gen_r13_opus/t_005c908e02/buggy.v` | `e2dcc7464ef09203c42427b251f5a694f4717598fbc1df13c21eb4a328dee87e` | 38026 | ignored (not in git) |
| `tasks_gen/gen_r13_opus/t_005c908e02/golden.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | ignored (not in git) |
| `tasks_gen/gen_r13_opus/t_005c908e02/meta.json` | `194c89c70ebada471c28a74187972eb091ba46cb1222a864028b7b79cf5c81d2` | 1190 | ignored (not in git) |
| `tasks_gen/gen_r13_opus/t_005c908e02/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | ignored (not in git) |
| `tasks_gen/gen_r13_opus/t_005c908e02/tests/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | ignored (not in git) |
| `designs_dec04/gen_r13_opus/diff.json` | `56d30b780806caeaab55db83fd2ad359a6e46095698141375501c01e989fe6af` | 4270 | clean |
| `designs_dec04/gen_r13_opus/gen_wdt.v` | `cc530aa7dc3b7502ce88a83e5e4abeacda58d2680f59793a82f4cb4be4497f12` | 38024 | clean |
| `designs_dec04/gen_r13_opus/meta.json` | `8ab44f080878923ebc00faa53397f4c1f4f18197a585c2feb9003ceb6a2a7723` | 786 | clean |
| `designs_dec04/gen_r13_opus/spec.md` | `37fe2110e874fd2d8ac70f3b214ad4bc510a0a02d53d58bedd0a0c3295b5d89e` | 18654 | clean |

## Step 6: gen_r12_fable's bug sets (before its first solver call)

- Frozen at 2026-12-05T19:06:42-08:00, branch `main`, HEAD `6349cf2573137d25e7b50b53263f85e2585745ee`.
- step6_tasks.py check passed at 2026-12-05T19:06:41-08:00: spec.md and golden.v of the prompt task (t_01f3bf65d0, byte-identical in both task folders), of the current set's 40 task folders and of the tiered set's 15 equal designs_dec04/gen_r12_fable/spec.md (sha256 6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a) and gen_wdt.v (sha256 ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091); every buggy.v has the sha256 frozen_bugs.json lists. Current set: easy 39, medium 1, hard 0, untiered 0. Tiered set: easy 13, medium 2, hard 0 (quotas 13, 13, 14).
- 98 files.

| File | sha256 | Bytes | Git state |
|---|---|---|---|
| `results/hard_ab/step6/gen_r12_fable/candidates.json` | `44084463fab3d14cfa516d7e454c58f210c3cb7120dca9727671072701bfecd8` | 265164 | untracked |
| `results/hard_ab/step6/gen_r12_fable/queue.json` | `57558e58fa45ba2c74cf2f58e6d285aee8aa561b0afbdff5f4ce6ec4db7853bc` | 16513 | untracked |
| `results/hard_ab/step6/gen_r12_fable/screen.json` | `d66ad61c030c3ff147511ad737d148168ed2a4f42fa6bbe4d0c24a0b57130ff2` | 4323 | untracked |
| `results/hard_ab/step6/gen_r12_fable/selected.json` | `67e21ead29c1d6703000436fc695729c0ec8cf344efd7ccb5f2dbd25522e1418` | 17139 | untracked |
| `results/hard_ab/step6/gen_r12_fable/drops.json` | `221ef94b834723a217d26a949a76acfdf919381fb96bdc043ae46cef78c41ca1` | 1966 | untracked |
| `results/hard_ab/step6/gen_r12_fable/mutants_tiered.json` | `0e0892a3b28a79c75e125138c0b3b101f66b7832bf1628bac89a062935c5069a` | 296 | untracked |
| `results/hard_ab/step6/gen_r12_fable/frozen_bugs.json` | `6ffdb015776e68b99c052d2d3af84fedf4f509df721e9d9e5bfa429fe5537458` | 29861 | untracked |
| `results/hard_ab/step6/current/gen_r12_fable.json` | `e30fd9da7b20d318a137daa710c4575014d21e4c94be30bcdcd465ba4b959b3e` | 746 | untracked |
| `results/hard_ab/step6/current_kr/gen_r12_fable/killrates.json` | `dc17ef2537c1c9523c4d8c4dcf81ec32893acb3feb48fbfcef85ecd8609c3721` | 159105 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_01f3bf65d0/buggy.v` | `6563d984e1d5d361b60aa9bc07a9702a5c02e63a42bfabd82a0f53ea04bf685a` | 30240 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_01f3bf65d0/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_01f3bf65d0/meta.json` | `fc2546b841d47898eccdd4a8f5206b08570be18defe3b41f58288ff409683734` | 827 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_01f3bf65d0/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_01f3bf65d0/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_05eba53c17/buggy.v` | `924f0d1faf4e21667e01afa93c9f4c806a9ac114e2818904de640574c31d059d` | 30244 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_05eba53c17/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_05eba53c17/meta.json` | `36ffcbe916e51d0ef957779dcc5cad12ab008fc83be1a82582bcea45e4bf2adf` | 900 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_05eba53c17/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_05eba53c17/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_1a4bc0570e/buggy.v` | `aa41f912dde5a85e9f22396934ccc51cf2db9d567cc5312b26a8541fce67623e` | 30244 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_1a4bc0570e/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_1a4bc0570e/meta.json` | `d00ba00e0542c9f772f1eaebe078c1c783347691da32b90783e17996c93e55fd` | 818 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_1a4bc0570e/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_1a4bc0570e/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_2a9111a326/buggy.v` | `8cdedbdcfd32710fd18e39f43b0003b56a85c2a51bed14c4f66b85d71f3258c4` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_2a9111a326/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_2a9111a326/meta.json` | `c1a33a7919fe2a9bdb64105757ff7bfdcadb536a3f93e2b988b0c35619d4becc` | 804 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_2a9111a326/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_2a9111a326/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_453798028c/buggy.v` | `25bf421c66b0eb96e5557a09c8cd259b4fa91e40cf5ed1ee7021a1d2de97fda4` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_453798028c/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_453798028c/meta.json` | `cd8fe5c3f42bff25106496f1b58517eb03658b4409ee0c8a20ba78507bc7c35e` | 787 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_453798028c/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_453798028c/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_531ad596cc/buggy.v` | `cd3457a97e644eb252506bec6b08772b8ab0b9313eea14bff1494378e62802ee` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_531ad596cc/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_531ad596cc/meta.json` | `dc19657ef2020aa26e2c1a12d07bebdb9a440c6543d43a35b81971ad6642f9f5` | 666 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_531ad596cc/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_531ad596cc/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_63cfd70b3f/buggy.v` | `dc5a0e320fd7ede4dd538aa22af92b2fd49a8c998c620cd8867ce308d7e249e4` | 30244 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_63cfd70b3f/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_63cfd70b3f/meta.json` | `cc513d973fc162598dc46bc247b2971ad2e9677124823adf2fb2f8c8d80c71c2` | 675 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_63cfd70b3f/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_63cfd70b3f/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_6aaba67e6e/buggy.v` | `2ebd720cd31cc25c8227da48dfa30e60a0e5ff86eb4714315d868ab7683c02c2` | 30228 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_6aaba67e6e/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_6aaba67e6e/meta.json` | `1e6a5683a2c4ef38935e0bc765703a3bc30d74d73fbf83f471b7003a07a73888` | 746 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_6aaba67e6e/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_6aaba67e6e/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_81f6dc8fd1/buggy.v` | `0d93b91ae6147f71da0a26e440d09b3a90801b24f6ee592118123b140fab9921` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_81f6dc8fd1/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_81f6dc8fd1/meta.json` | `a601e846b81ef6397d579f98149f14e9445ea059a937a2405cc031d97eb6b41f` | 742 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_81f6dc8fd1/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_81f6dc8fd1/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_89e82f4086/buggy.v` | `ef06535951a663ed14f43389a3b8582acf0c4edaa852a50dd42464d7f2429abb` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_89e82f4086/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_89e82f4086/meta.json` | `d4fede0abfdcfa9f8c60c27466a4186bab5a4f17fc1fc602e7acca7aac453a2f` | 841 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_89e82f4086/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_89e82f4086/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_91b4812cd6/buggy.v` | `e1e4caaa1e5d70582de36f489963b57b1c43cf33b65e780223e9a086becdecf7` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_91b4812cd6/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_91b4812cd6/meta.json` | `2b51b8d60522b520079a80eb7ed2556ceee8d5e768cc6e3285d8ed137c7b353c` | 857 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_91b4812cd6/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_91b4812cd6/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94acd413cf/buggy.v` | `ec0d2a4ea422348f98064f3b4d049a8a8df24bef7d1b22533557b93cb8646590` | 30231 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94acd413cf/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94acd413cf/meta.json` | `c1a84687e962e15010efb9cc644d3e453f95f5114a6f854393218e64e8ebddb2` | 697 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94acd413cf/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94acd413cf/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94bdd322fe/buggy.v` | `9db1d43167e646bc65ee7530bc6c596dc2c368c13ad7db4393b219078e9a7e06` | 30244 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94bdd322fe/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94bdd322fe/meta.json` | `82b4ba9c97e02e806bb0cc5b599241620df9b80e0536a679bf349f622cde3852` | 684 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94bdd322fe/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_94bdd322fe/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_a6f3968b88/buggy.v` | `a2e572c86776686b222af016535806f7f84ccacfa2cf778912d14d683fa5df91` | 30233 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_a6f3968b88/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_a6f3968b88/meta.json` | `28f299d41c883576c60e674a1e1faeac58c1d89d01498123441470dea99bd7d4` | 764 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_a6f3968b88/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_a6f3968b88/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_d38a89642e/buggy.v` | `338358226ab437bfdd83a84ce8499be0e3de7c222a6c606718491b544b69a314` | 30229 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_d38a89642e/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_d38a89642e/meta.json` | `9ce058b1d2778fb590b4380846a436c8a397305ae8f987572b80d7c4e157cd30` | 788 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_d38a89642e/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_d38a89642e/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_f30a13189c/buggy.v` | `5eced10603999f45bf1d5b48355df91e914bc5a103b23572c98032718a9944fd` | 30239 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_f30a13189c/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_f30a13189c/meta.json` | `6e7eea2bbf1644b308c74fa05a71be8e44d7a81734a799fefef564d7f91533b0` | 726 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_f30a13189c/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | untracked |
| `results/hard_ab/tasks_tiered/gen_r12_fable/t_f30a13189c/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | untracked |
| `tasks_gen/gen_r12_fable/t_01f3bf65d0/buggy.v` | `6563d984e1d5d361b60aa9bc07a9702a5c02e63a42bfabd82a0f53ea04bf685a` | 30240 | ignored (not in git) |
| `tasks_gen/gen_r12_fable/t_01f3bf65d0/golden.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | ignored (not in git) |
| `tasks_gen/gen_r12_fable/t_01f3bf65d0/meta.json` | `fc2546b841d47898eccdd4a8f5206b08570be18defe3b41f58288ff409683734` | 827 | ignored (not in git) |
| `tasks_gen/gen_r12_fable/t_01f3bf65d0/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | ignored (not in git) |
| `tasks_gen/gen_r12_fable/t_01f3bf65d0/tests/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | ignored (not in git) |
| `designs_dec04/gen_r12_fable/diff.json` | `d0acbfe4aa4426447d554e9d18f5748f893e1a6689dafa9415f285a1fee983db` | 3143 | clean |
| `designs_dec04/gen_r12_fable/gen_wdt.v` | `ec429f7841417a0c3f17eca3b7ef5a45b9fbbc938a7db30d3d766317c1cc2091` | 30238 | clean |
| `designs_dec04/gen_r12_fable/meta.json` | `fa9b7e30e173efe4da13c3fef88081a89a178c68cfa59acbd78a0d52aa2500a4` | 891 | clean |
| `designs_dec04/gen_r12_fable/spec.md` | `6584abaecd9cc22595e97673185f315b125ecbbe9043cb6cbed150e776b3549a` | 17800 | clean |
