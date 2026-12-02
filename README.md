# Local Model Benchmark

This benchmark evaluates how a local model works inside realistic project context. It is not intended to replace standardized model benchmarks or produce a universal capability score.

The runner connects to the OpenAI-compatible API exposed by LM Studio, gives the model a disposable copy of a repository, and lets it request bounded directory listings, read relevant text files, write an evidence-based assessment, and run a small allowlist of test/build commands. Each model starts from a fresh copy. Results include elapsed time, token usage when LM Studio reports it, tool turns, changed files, and rubric checks.

## Setup

1. Start the LM Studio local server on `http://localhost:1234` and load one of the models you want to test.
2. From this directory, list the model IDs visible to LM Studio:

```text
python benchmark.py models
```

3. Create the disposable project copies:

```text
python benchmark.py prepare
```

The default source locations are sibling directories: `../stellarLasers`, `../QuantumFirmware`, and `../openrepairhub`. Override a source if needed with `--source name=path`.

## Desktop GUI

For a visual workflow, launch the dependency-free Tkinter dashboard:

```text
python benchmark_gui.py
```

On Windows, `start_benchmark_gui.bat` can also be double-clicked. The dashboard discovers models from LM Studio, supports explicit multi-selecting models and missions, prepares copies, runs in a background thread, shows live turn telemetry, and saves the same JSON results as the CLI. After refreshing, the first model is selected; use Ctrl-click or the `ALL`/`NONE` buttons to choose the models to run. The `COMPARE MODELS` page contains a horizontally scrollable model filter shelf, including the total-processing-time chart toggle, plus a separate horizontal chart scrollbar. Model filters apply to both the table and the chart. Use `LOAD DATA` to explicitly add previous JSON runs to the current session; saved runs are not loaded automatically. The settings sidebar scrolls independently on smaller screens or with display scaling.

The run limits are real ceilings, not targets. `MAX TURNS / MISSION` limits the number of model/tool cycles for one repository task, while `MAX TOKENS / TURN` limits one LM Studio completion. The defaults are 16 turns and 2048 output tokens per turn. That is intentionally generous for these repository-navigation tasks: most successful runs should finish in roughly 5-10 turns, and each response is normally a compact JSON tool request. A model that spends a lot of reasoning tokens may need the full ceiling; increase it if the transcript ends mid-task. Your 35 GB model capacity affects whether a model fits and how fast it runs, but it does not change these API limits.

Use `QUICK SPEED TEST` for a non-judgmental throughput comparison. It first sends one unmeasured warm-up request per selected model so model loading is excluded from the samples. It then sends three deterministic prompts: medium, long, and a much larger text-only context built from the selected disposable repository copy. Through LM Studio's native REST API, it requests one shared context length for every selected model and records prompt-processing tokens/second separately from generation tokens/second. The comparison chart combines both rates into paired bars for every context size and model, with an optional total-processing-time bar using a seconds axis. The automatic shared target is the lower of 32,768 tokens and the selected models' reported maximum context; if native metadata is unavailable, it falls back to 32,768 and records that fallback. It also reports wall-clock latency and context size, but does not score response content. The main benchmark records start/end timestamps and generation token rate alongside its quality rubric.

The live response feed uses streaming deltas from LM Studio, so model output appears as it is generated rather than only after a turn completes. The native speed path also exposes the model's prompt-processing and generation statistics when LM Studio provides them.

## Run

Use the exact model ID shown by LM Studio. Run one model at a time for the clearest comparison:

```text
python benchmark.py run --model "model-id-from-lm-studio"
```

Run only one task while tuning a model:

```text
python benchmark.py run --model "model-id-from-lm-studio" --task web-server-context
```

The included tasks are:

- `java-maintenance-context` against `stellarLasers`
- `firmware-handoff-context` against `QuantumFirmware`
- `web-server-context` against `openrepairhub`

To compare several models in one invocation, repeat `--model`. LM Studio must be able to serve each requested ID:

```text
python benchmark.py run --model "qwen-model-id" --model "glm-model-id" --model "inkling-model-id"
```

Results are written to `benchmark_results/`. The disposable copies are under `benchmark_workspaces/`; both directories are ignored by Git. Preparing or running a task resets only its generated copy, never the original repository.

## Interpreting Results

Compare models on the same task and settings. Useful signals are:

- `rubric.passed`: the model produced the requested evidence artifact and included key facts.
- `turns_used`: how efficiently it navigated the repository.
- `elapsed_seconds` and `usage`: local latency and token cost.
- `changed_files`: whether it respected the instruction to avoid production changes.
- The saved turn transcripts: whether it gathered evidence or guessed.

The task definitions live in `benchmarks/tasks.json`. They are intentionally small and can be extended with additional project-specific maintenance tasks once you have a repeatable expected artifact or test command.

## Safety Boundaries

The copy step omits `.git`, environment files, local databases, dependency caches, generated build directories, and common binary release assets. The model cannot read or write those files through the runner. Command execution is limited to common test/build and Git inspection commands, with a two-minute timeout.
