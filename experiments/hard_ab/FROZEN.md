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
