# Step 1 of the training proof: the model learns from its own verified fixes

Goal (the 8-week plan's kill check, around 1 December 2026): show that training an open model on our tasks makes it
better on tasks and designs it never trained on, and on CVDP. Step 1 builds and tests the data side of the loop on
the Mac, with no GPU and no paid model; training and the before/after evaluation will run on a rented GPU machine
later (decided 2026-11-07: no training on the Mac):

1. **Attempts:** Qwen2.5-Coder 7B (local, through Ollama) answers each training task several times at
   temperature 0.7 (top-p 0.8, top-k 20, Qwen's recommended sampling), with a fixed random seed per answer.
2. **Grading:** our simulator grades every answer (the same grader as every other run), in the rtl-env container
   without network.
3. **Training data:** answers that pass become chat examples (system prompt, task prompt, the model's own passing
   answer); at most 2 distinct passing answers per task; 10% of tasks (by id hash) held back for validation loss.
4. **Training (later, on a GPU machine):** fine-tune Qwen2.5-Coder-7B-Instruct (Hugging Face weights, Apache 2.0)
   on `data/train.jsonl`; the chat format is the one standard trainers (e.g. Hugging Face TRL) read. Later rounds
   re-sample from the current model there (vLLM), which is how the loop becomes RL.
5. **Evaluation:** base and fine-tuned model served the same way (e.g. vLLM, so precision does not differ), on the
   held-out designs and on CVDP. `rft.py ask --api openai --ollama-url <server>` already talks to any
   OpenAI-compatible server (tested against Ollama's).

Only the model's own answers are used (no GPT answers: training on OpenAI output is likely against OpenAI's terms).
CVDP is never used for training.

## Split (`split.json`, written by `python3 scripts/rft.py split`)

Only the ten small designs fit the local 8k-token context (prompts of 270 to 1,056 tokens; the realistic designs
need 4k to 31k). Whole designs are held out:

| Set | Designs | Tasks |
|---|---|---|
| training | alu, counter, edge_detector, priority_encoder, pwm, shift_reg, uart_tx | 339 (182 bugfix, 124 multibug, 26 complete, 7 module) |
| held out | fifo, traffic_light, rr_arbiter | 221 (140 bugfix, 60 multibug, 18 complete, 3 module) |

The held-out designs are where Qwen is weakest among those with many tasks (greedy bug-fix pass rates from
results/qwen2.5-coder-7b_think-off_20261008-1813: fifo 12/42, traffic_light 24/63, rr_arbiter 20/35), so a gain is
measurable.

## Commands

    python3 scripts/rft.py ask --run experiments/rft/runs/r1_train_k4 --samples 4          # host, local Ollama
    docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env \
        python3 scripts/rft.py grade --run experiments/rft/runs/r1_train_k4                 # no network
    python3 scripts/rft.py dataset --run experiments/rft/runs/r1_train_k4                  # -> data/{train,valid}.jsonl
    python3 scripts/rft.py summary --run experiments/rft/runs/r1_train_k4

Prompts are exactly those of `scripts/run_model.py`, so evaluation with it measures the same task.

## Measured so far (2026-11-07)

- Smoke test: 3 tasks x 2 answers through every step (ask, grade, dataset, summary): works.
- Speed on the M5 (16 GB): about 9 to 11 s per answer for these designs (about 230 to 270 output tokens). Parallel
  requests do not help (4 at once: 11.2 s per answer overall; 1 at a time: 9.2 s), so runs use one at a time.
- Round 1 attempts were started (339 training tasks x 4 answers) and stopped after 69 answers once training moved to
  a GPU machine, where vLLM samples all of them in minutes from the exact weights being trained (Ollama runs a
  4-bit copy). What they show (`runs/r1_train_k4/summary.txt`; 18 tasks, a small sample): 52% of answers pass;
  of the 17 tasks with all 4 answers graded, 11 have mixed outcomes (sometimes pass, sometimes fail), 3 always pass
  and 3 never pass. Mixed tasks are the ones a model can learn from with this reward, so the training designs give a
  usable signal.

## Evaluation plan (when training is approved)

- Same engine and precision for both models (base and fine-tuned, e.g. both in vLLM). The Ollama numbers here are
  only a reference (Ollama runs a 4-bit version).
- Held-out designs: all 221 tasks, greedy pass@1, compared task by task (McNemar test); also the training designs
  as a sanity check.
- CVDP (non-agentic, no-commercial subset, 302 problems; baseline 39/302 with Ollama): first the debugging and code
  modification categories (cid016, cid004), then all of it.
