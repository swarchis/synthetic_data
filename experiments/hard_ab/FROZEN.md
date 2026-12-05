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
