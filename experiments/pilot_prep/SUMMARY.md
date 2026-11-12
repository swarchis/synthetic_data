# Pilot prep: morning summary (night of 11 to 12 November)

Running log with times: `LOG.md`. No paid API calls; Claude ran on the subscription (6 Opus suites, 2 Haiku sandbox
probes, and a 10-agent code review). Nothing was committed, pushed or sent anywhere.

## Read these two first

1. **Is the GitHub repository private?** All 13 held-out designs (RTL and hidden checks, including apb_intc and
   the 6 AI-written ones) are pushed to github.com/swarchis/synthetic_data. A note from 9 November says the
   repository was public then. I could not check it from here. If it is still public, the held-out set is public.
2. **I fixed a real hole in our grader.** The review found that a crafted suite could slip past the code check in
   `scripts/testgen.py` (dunder names hidden in a `match` pattern and a method name), read the hidden designs, and
   score 100% strict without testing anything. Fixed. The reviewer's three cheat suites are now refused, and all
   1,117 past answers in `results/` keep exactly the verdict they had. Still open: graded suites run as root inside
   the grading container, with the task files readable, so the code check is the only barrier. Running each
   suite in its own locked-down container would close that (not done).

## What got done, and how it was checked

| Step | Output | Checked by |
|---|---|---|
| 1. Split | `SPLIT.md`, `split.json`: 15 practice, 13 held-out | Script: every design covered once. Scores recomputed from the runs; reviewer recomputed them too |
| 2. Licenses | `LICENSES.md` | meta.json, LICENSE, NOTICE.md and source headers. All 629 practice buggy and incomplete files keep their notices. No GPL anywhere |
| 3. Handoff | `scripts/handoff.py` (export, check-leaks, grade) | Grading through it equals the existing grader, field for field, on 2 known UART suites and 1 AI-written-design suite, with the same 40 hidden bugs. The leak check caught 5 kinds of planted leak. Edge cases tested: BOM, symlink, tampered request and manifest, malformed run_info, a cheat suite, missing and extra folders. It refuses to grade outside an offline container. All 13 held-out designs export clean |
| 4. Claude stand-in | `run_claude_agent.py`, `step4/` | 6 of 6 answered by Opus 5.5 (modelUsage checked). Sandbox probe saved (`sandbox_probe.json`): reads outside the folder were denied |
| 5. Practice package | `build_practice.py` builds `dist/practice/` (gitignored, 53 MB, 1,189 tasks) | Leak check clean, and it caught 5 planted leaks. README commands run exactly as written: the example scores 100%, the empty requests give 15 no-answers, exporting more attempts works. `BUILD_INFO.json` records what was shipped |
| 6. Report | `scripts/report.py`, `sample_report.md` / `.html` | A reviewer recomputed every number. Tested on 5 graded folders. HTML checked in a browser |
| Review | 10 agents | 45 findings; skeptics upheld 41. The code findings are fixed and retested, except per-suite container isolation and the leak checks' known limits (both below). The rest are decisions, listed below |

## Step 4: Claude Opus 5.5 as an outside agent, next to our baselines

Strict score (number of suites in brackets):

| Design | Claude Opus 5.5, agent | GPT-6.1 Terra | GPT-6 Luna | GPT-6 Astra |
|---|---|---|---|---|
| ef_uart | 87.5% (2) | 12.1% (13)* | 11.5% (13)* | 70.0% (5) |
| oc_i2c | 43.8% (2) | 40.0% (13) | 15.8% (13) | 53.5% (5) |
| oc_ac97 | 47.5% (2) | 11.5% (13) | 1.9% (13) | 0.0% (3) |
| Average | **59.6%** | 21.2% | 9.7% | 41.2% |

- Partial 90.4%; 4 of 6 suites pass on the correct design.
- Each suite took 14 to 21 minutes and 92k to 131k output tokens. Claude Code estimates $3.17 per suite at API
  prices; we paid $0 (subscription).
- Two checks failed on the correct design. They are recorded but not audited:
  - oc_ac97#0, `test_codec_register_access`: expected 0x12340 in slot 2 and read X.
  - oc_i2c#1, `test_combined_model`: expected RXR 0xFF and got 0x7F.
- Caveats:
  - Only 2 suites per design, so the numbers are rough.
  - Claude worked as an agent (read the files, several turns, no simulator); the baselines answered in one reply.
  - \* marks baselines made with the previous prompt revision.
  - Opus may have seen these public designs in training.

## Not done or not verified

- **`docker build` of the practice package was not run.** The base image (ubuntu:24.04) is not on this Mac, so
  the build would download it and the packages. I ran the other README commands with our existing image, which
  was built from the same Dockerfile.
- **Bug-fix mode handoff was not built** (suite mode first, as asked).
- **The step 4 failures were not audited** (as asked).
- **The step 4 export predates two INSTRUCTIONS fixes.** One is the sentence about hangs: a hang on a buggy version
  does not count as a catch. The other is the "work from this folder only" section. Exports made now have both.
- **Leak checks have limits.** They match runs of 3 lines, and file hashes. A one-line quote, a reworded quote or
  an archive would pass. That's fine for our generated exports, but rerun them after editing any spec.
- **A self-check is broken:** `scripts/check_grader.py` crashes on the AI-written designs, because their tasks live
  in `tasks_gen/`. This was already the case before tonight and is not fixed.
- **The practice README has a placeholder:** "TERMS OF USE: to be added before this package is shared".

## Changes to existing files (backward compatible)

- `scripts/testgen.py`: the code check now also refuses names containing `__`, as the rules already say (the only
  exception is safe method names in a `def`), and checks `match` class-pattern keywords like attributes. Past
  answers: 0 of 1,117 change verdict. `check_testgen.py`: ALL OK.
- `scripts/sim.py`: keeps only the last 64K characters of simulator output while a run is going. It only ever used
  the last 3,000. A test that prints without end now stays at 40 MB; the old code was killed at 2 GB. Regrading UART,
  the AI-written design and step 4 gives identical results.
- `.gitignore`: `dist/`.
- `handoff.py` works with both the committed and the uncommitted (Gemini) versions of `run_testgen.py` and `llm.py`
  (tested).

## Needs your decision

1. **Repository visibility** (above).
2. **The split.** Confirm it, and decide on these (details in `SPLIT.md`):
   - 6 held-out designs have public originals, and their specs name them. INSTRUCTIONS now says to work offline,
     but ask ChipNexus too.
   - ef_uart and ef_tmr32 share Efabless library code with practice designs: 9 and 13 of their 40 hidden bugs are
     in it, and 4 and 7 are the same edits as buggy files in the practice package. Rescore them without those
     bugs, or move ef_gpio8 and ef_i2s to held-out.
   - gen_r3_fable hides a second implementation: 16 of its 40 hidden bugs show only as X outputs. Keep it or drop it.
   - Optional: add the 18 single-area tasks (held-out designs only).
3. **Licenses** (`LICENSES.md`):
   - Terms for our own material in the practice package.
   - Apache "changed file" notices for buggy copies; ef_i2s's buggy copies even say the logic is unchanged.
   - ef_i2s is missing the EF_IP_UTIL header.
   - The AI-written designs have inconsistent license labels.
4. **The report.** Show the correct design's values in failure examples, or use `--hide-values` for held-out
   designs (values leak a little behavior over repeated rounds)?
5. **Questions for ChipNexus:**
   - Does NEX use web access, and can it run offline for the pilot?
   - How many suites per design? With 2, gaps under about 20 points are noise; 5 or more is better.
   - Can NEX run cocotb 2.1 with Icarus 12 locally (to check its own file; it never gets the RTL)?
   - Are they fine with our rules (allowed imports, banned names), and with returning the folder tree with
     `tests/test_dut.py`?
   - Will they report time and cost per suite (`run_info.json`)?
   - One-shot or agent runs, and which designs or bus types matter most to them?

## Git commands

These add only tonight's files and fixes. The working tree also holds earlier uncommitted Gemini work
(`scripts/llm.py`, `run_testgen.py`, `run_model.py`, `cvdp_infer.py`, `brief.html`, `results/gen/gemini*`,
`experiments/gen_designs/*gemini*`); the commands below leave it out.

```bash
git add .gitignore scripts/handoff.py scripts/report.py scripts/testgen.py scripts/sim.py experiments/pilot_prep
git commit -m "Pilot prep: practice/held-out split, license notes, suite handoff (export, leak check, grade), Claude stand-in run, practice package builder, customer report; harden the suite code check and bound simulator output"
git push
```
