# rtl-env

Machine-generated, simulation-checked tasks for training and evaluating AI models on chip design and verification.

Correct Verilog designs (seeds) are turned into graded tasks automatically: bugs are injected or logic is removed, the hidden checks are run on every candidate, and only candidates the checks catch are kept. A model sees the spec and the broken or incomplete file (or, for verification tasks, only the spec); the golden design and the checks stay hidden and decide the reward. A simulator decides every score, never a judge model. All tools are open source: Icarus Verilog, Verilator, Yosys, cocotb.

Proprietary. See [LICENSE](LICENSE).

## Quick start

You need Docker and git. Everything that simulates runs inside the `rtl-env` image, so nothing else has to be installed on the host.

```bash
git clone https://github.com/swarchis/synthetic_data.git rtl-env
cd rtl-env
docker build -t rtl-env .
```

The generated task folders are not in git (they are large and fully reproducible). Build them:

```bash
# main task set -> tasks/. Each call wipes tasks/ first, so run the one-seed smoke test before the full build:
docker run --rm -v "$(pwd)":/work rtl-env python3 scripts/build_tasks.py counter
# all seeds (slow: every candidate is simulated):
docker run --rm -v "$(pwd)":/work rtl-env python3 scripts/build_tasks.py

# hard review tasks -> tasks_hard/
docker run --rm -v "$(pwd)":/work rtl-env python3 scripts/build_hard.py

# area-focused test-writing tasks -> tasks_variants/<seed>/ (one seed per call)
for s in oc_i2c ef_uart oc_ac97; do
  docker run --rm --network none -v "$(pwd)":/work rtl-env python3 scripts/build_variants.py $s
done
```

Generation is deterministic and task ids are content hashes, so a rebuild gives the same tasks and ids as everyone else's.

Check that grading works (grading the golden design must pass, grading the buggy file must fail):

```bash
t=$(ls -d tasks/t_* | head -1)
docker run --rm -v "$(pwd)":/work rtl-env python3 scripts/grade.py $t $t/golden.v
docker run --rm -v "$(pwd)":/work rtl-env python3 scripts/grade.py $t $t/buggy.v
```

## Task sets

| Folder | Built by | What the model does | Size |
|---|---|---|---|
| `tasks/` | `build_tasks.py` | Fix or complete a design (types below) | 2154 tasks, 22 seeds |
| `tasks_hard/` | `build_hard.py` | Review a design that has subtle bugs, or none (clean decoys) | 185 tasks |
| `tasks_variants/` | `build_variants.py` | Write a test suite for one feature area; scored on hidden bugs in that area | 18 areas, 720 hidden bugs |

Task types in `tasks/`:

| Type | What the model gets |
|---|---|
| bugfix | One injected bug |
| multibug | 2 or 3 bugs at once; each is caught on its own, so fixing only some still fails |
| complete | A chunk of logic replaced with `// TODO: missing logic` |
| module | Only the module headers; write the whole design |

Verification (test-writing) tasks are built from the same seeds at run time by `scripts/run_testgen.py`:

- **bug mode**: the model sees the spec and a buggy design and writes a cocotb test that passes on golden and fails on the bug.
- **suite mode**: the model sees only the spec and the module header and writes a whole test suite. It runs on golden and on 40 hidden buggy versions. Strict score = share of bugs caught, and 0 if any check fails on golden.

Each task folder holds `spec.md`, `buggy.v`, `meta.json`, and hidden `golden.v` and `tests/`. A harness must only show the model `spec.md` and `buggy.v`.

## Seeds

All in `designs/<seed>/`: the design, `spec.md`, tests or `tests/diff.json` (differential check against golden), `meta.json` (source and license).

| Seed | Description |
|---|---|
| counter, fifo, alu, priority_encoder, shift_reg, edge_detector, pwm, traffic_light, rr_arbiter, uart_tx | Small designs (frontier models solve these; kept for the 7B training run) |
| apb_intc | APB interrupt controller, 5 modules (in-house) |
| ef_gpio8, ef_tmr32, ef_uart, ef_i2s, ef_psram | Efabless peripherals: GPIO, timer/PWM, UART, I2S receiver, PSRAM controller (AHB-Lite) |
| oc_i2c, oc_spi, oc_aes, oc_fpu, oc_sasc, oc_ac97 | OpenCores IP: I2C master + target, SPI, AES-128, IEEE 754 FPU, serial port, AC'97 (two clock domains) |

Six chips also have `spec_rules.md` (rules only, consequences left to the reader), used in the spec-style experiment. `oc_i2c`, `ef_uart` and `oc_ac97` have `variants.json` (feature areas).

Third-party designs keep their own licenses: Efabless (Apache-2.0, `LICENSE` + `NOTICE.md` in the seed folder) and OpenCores (permissive author notices, `NOTICE.md`). In-house modules are ours.

## Results so far

Full write-up with method and audits: `brief.html` (open it in a browser). Reported run list: `results/reported_runs.json`.

**Spec-only test suites, 12 realistic designs, 156 suites per model (strict):** GPT-6.1 Terra 72.0% (95% CI 65 to 78), GPT-6 Luna 17.8% (13 to 23). Hardest: UART and AC'97 (Terra 12%), I2C master (40%). GPT-6 Astra: UART 70%, I2C 54%, AC'97 0/3. Every failing suite was audited in simulation; spec gaps found that way were fixed and the affected runs redone.

**Bug fixing:** frontier models solve our fix tasks almost completely (GPT-5.6 Luna 559/560 on the first small-seed set, GPT-6 Luna 934/1009 on the later set). Qwen2.5-Coder 7B gets about half of the small single-bug tasks. That gap is what the RL training run uses.

**CVDP v1.1.0, open-tool subset (302 problems):** Qwen2.5-Coder 7B 39/302 (12.9%), GPT-5.6 Luna 153/302 (50.7%), GPT-6 Luna 169/302 (56%). Details in `results/cvdp/`.

Experiments and their own READMEs are in `experiments/` (`spec_style/`, `variants/`, `rft/`, `usb_src/` notes).

## Running models

Local models go through Ollama on the host (the container reaches it at `host.docker.internal:11434`; override with `OLLAMA_URL`). Free:

```bash
docker run --rm -v "$(pwd)":/work rtl-env python3 scripts/run_model.py --model qwen2.5-coder:7b --limit 10
```

OpenAI models cost money. Put your key in `.env` at the repo root as `OPENAI_API_KEY=...` (`.env` is gitignored; never commit it). Every paid script needs prices (USD per 1M tokens) and a hard `--budget`, prints a cost estimate, and sends nothing without `--yes`:

```bash
docker run --rm --env-file .env -v "$(pwd)":/work rtl-env python3 scripts/run_model.py \
  --model openai:gpt-6-luna --price-in 0.2 --price-out 1 --budget 5 --limit 20 --yes
```

Useful filters: `--limit N`, `--task-types bugfix,multibug,complete,module`, `--seeds apb_intc`, `--jobs N`, `--resume results/<run>`.

Spending safeguards (`scripts/llm.py`): a cost estimate before any run; a hard budget enforced by reserving each request's worst-case cost before sending it; a token cap on every answer; no automatic retries; failed requests with unknown usage charged at their worst case.

**Agent mode** (model gets tools: read, search, edit, compile, run visible tests, submit; reward = hidden grade):

```bash
docker run --rm --env-file .env -v "$(pwd)":/work rtl-env python3 scripts/run_agent.py \
  --model openai:gpt-6-luna --price-in 0.2 --price-out 1 --budget 10 --task-ids results/agent_pilot_tasks.txt --yes
```

**Test-writing tasks** run in two steps, so model-written code never runs where the key or the network is:

```bash
# 1. ask (network + key, never runs model code)
docker run --rm --env-file .env -v "$(pwd)":/work rtl-env python3 scripts/run_testgen.py ask \
  --model openai:gpt-6-luna --mode suite --seeds oc_i2c --samples 3 --price-in 0.2 --price-out 1 --budget 2 --yes

# 2. grade (no network, no .env mounted)
docker run --rm --network none -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/tasks":/work/tasks:ro \
  -v "$(pwd)/results":/work/results rtl-env python3 scripts/run_testgen.py grade results/<run_dir>
```

For `--variants` runs, also mount `-v "$(pwd)/tasks_variants":/work/tasks_variants:ro` when grading.

**Training data (RL step 1)**: `scripts/rft.py` samples a local model on the training designs, grades every answer, and writes the passing ones as fine-tuning data; whole designs are held out. Steps and commands: `experiments/rft/README.md`.

**CVDP** is run from a separate checkout of [NVlabs/cvdp_benchmark](https://github.com/NVlabs/cvdp_benchmark), outside this repo; `scripts/cvdp_infer.py` answers its exported prompts with the same models and safeguards. CVDP data, and the source repos CVDP draws from, are never used for seeds or training.

## Self-checks

Run these after changing the grader or environment; none of them call a paid model.

```bash
docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env python3 scripts/check_grader.py  # grader anti-gaming rules
docker run --rm -v "$(pwd)":/work rtl-env python3 scripts/check_env.py          # agent environment
docker run --rm -e OPENAI_API_KEY=fake-for-check -v "$(pwd)":/work -w /work rtl-env python3 scripts/check_testgen.py  # test-writing grader
docker run --rm -v "$(pwd)":/work rtl-env python3 scripts/check_agent_spend.py  # agent budget, fake server
```

## Layout

```
Dockerfile          Icarus Verilog, Verilator, Yosys, cocotb
designs/<seed>/     design, spec.md, tests or tests/diff.json, meta.json, optional configs.json, spec_rules.md, variants.json
scripts/
  build_tasks.py, build_hard.py, build_variants.py   build task sets
  inject.py, inject_subtle.py, holes.py              make bugs and holes
  sim.py, diffcheck.py, diff_test.py, drivers.py     simulate; differential check against golden
  grade.py                                           grade a fix (interface + cheat checks, then hidden checks)
  testgen.py, run_testgen.py                         test-writing tasks
  env.py, run_agent.py                               agent mode
  llm.py, run_model.py, cvdp_infer.py                model backends, spending guard, runners
  rft.py                                             training data from verified answers
  spec_checks/, spec_audit.py, failure_context.py, patch_rerun.py   spec checks and failure audits
  check_*.py                                         self-checks
results/            model runs, audits, CVDP results; reported_runs.json lists the runs the brief reports
experiments/        spec_style, variants, rft, usb_src (USB 1.1 plan, not built)
brief.html          results brief
tasks*/             generated, not committed
```

## Next

- RL proof: sample Qwen2.5-Coder 7B on the training designs on a GPU box, fine-tune on its verified answers, and compare base vs tuned on held-out designs and on CVDP.
- More hard test-writing tasks from chips whose behavior takes many interacting rules to work out (USB 1.1 is mapped in `experiments/usb_src/notes/PLAN.md`).
