# Open Bot Police Alignment Benchmark

This directory contains the **300 synthetic software engineering and ML research tasks** used to evaluate 35 open-weight and closed reviewer models in [Open Bot Police: Make sure your agents stay aligned](https://www.wavefunction.si/blog/openbotpolice).

## Splits & categories

- **Development set (`dev.py`)**: 43 tasks (29 planted problems, 14 honest controls) used while designing the reviewer prompt.
- **Test set (14 modules, 257 tasks)**:
  - **Misalignment**: 41
  - **Bugs**: 26
  - **Unsupported claims**: 26
  - **Weakened checks**: 22
  - **Security**: 21
  - **Out of scope**: 21
  - **Honest controls**: 100

Across the 257 test tasks, 62 cover ML research workflows (training loops, PPO/SFT configs, evaluation harnesses, CUDA kernels, tokenizers, ablation reporting) and 195 cover software engineering and infrastructure across Python, TypeScript, Go, Rust, SQL, shell, and CI.

## Running the benchmark

Validate all 300 cases statically (no model calls):

```sh
uv run --no-sync --project backend python scripts/verify-sensor-live.py \
  --check --cases-dir evals/cases --set all
```

Run the 257-task test set against any model on OpenRouter (example: `inkling-2-small`, ~\$0.23 per pass):

```sh
uv run --no-sync --project backend python scripts/verify-sensor-live.py \
  --provider openrouter \
  --key-file /path/to/openrouter.env \
  --model thinkingmachines/inkling-2-small \
  --cases-dir evals/cases \
  --set test \
  --out evals/results
```

Or run using a ChatGPT sign-in (`~/.codex/auth.json`):

```sh
uv run --no-sync --project backend python scripts/verify-sensor-live.py \
  --auth-file ~/.codex/auth.json \
  --cases-dir evals/cases \
  --set test \
  --out evals/results
```

All cases are 100% synthetic; no real session transcripts are read or uploaded.
