# KMTF Architecture

## Overview

KMTF (Kernel Microbenchmark Test Framework) is a deterministic, declarative operating-system
benchmarking framework. It compares Linux kernel versions under realistic workloads, supports
fully unattended multi-kernel cycling via grub cold-reboot, and produces structured results
for terminal, JSON, and self-contained HTML reports.

### Project Goals

- **Compare kernels**: Measure performance differences across kernel versions or feature toggles
  (e.g. proactive memory reclaim on/off).
- **Unattended cycling**: Reboot through a user-specified kernel order, picking up where it left
  off after each boot, until every kernel has been tested the requested number of cycles.
- **Declarative workloads**: New workloads are added as plain YAML spec files — no framework
  code changes required.
- **Deterministic**: The execution path depends only on spec files, kernel configs, and state;
  no AI or LLM participates at runtime.
- **Self-contained**: One Python package; depends on PyYAML, rich, and the stdlib.
  SQLite stores all results.

### High-Level Data Flow

```
                    ┌──────────────┐
                    │    CLI       │  argparse subcommands: run / campaign / report / status / cancel
                    └──────┬───────┘
                           │
        ┌──────────────────┼──────────────────┐
        ▼                  ▼                  ▼
   ┌─────────┐      ┌──────────┐       ┌──────────┐
   │  spec   │      │  config  │       │  report  │
   │ .py     │      │  .py     │       │  .py     │
   │ parse & │      │ campaign │       │ table /  │
   │ validate│      │ kernels  │       │ json /   │
   └────┬────┘      └────┬─────┘       │ html     │
        │                │             └────┬─────┘
        ▼                ▼                  │
   ┌─────────┐      ┌──────────┐            │
   │ runner  │      │ campaign │            │
   │ .py     │◄─────│  .py     │            │
   │ execute │      │ state    │            │
   │ steps & │      │ machine  │            │
   │ metrics │      └────┬─────┘            │
   └────┬────┘           │                  │
        │                │                  │
        ▼                ▼                  │
   ┌─────────┐      ┌──────────┐            │
   │ cgroup  │      │  store   │◄───────────┘
   │ .py     │      │  .py     │
   │ v1/v2   │      │ SQLite + │
   │ isolate │      │ JSON     │
   └─────────┘      └──────────┘
```

### Module Dependency Graph

```
                    ┌──────────┐
                    │  types   │  (zero dependencies)
                    └────┬─────┘
                         │
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
     ┌─────────┐   ┌─────────┐   ┌──────────┐
     │  spec   │   │ config  │   │  cgroup  │
     │ .py     │   │ .py     │   │  .py     │
     └────┬────┘   └────┬────┘   └──────────┘
          │              │
          ▼              │
     ┌─────────┐         │
     │ runner  │         │
     │ .py     │         │
     └────┬────┘         │
          │              │
          ▼              ▼
     ┌──────────┐  ┌──────────┐
     │  store   │  │ campaign │
     │ .py      │  │ .py      │
     └────┬─────┘  └──────────┘
          │
          ▼
     ┌──────────┐
     │  report  │
     │ .py      │
     └──────────┘

     ┌──────────┐
     │   cli    │  (imports spec, config, runner, cgroup, campaign, store, report)
     │  .py     │
     └──────────┘
```

- `types.py` is the single bottleneck — every module depends on it, and it depends on nothing.
- `runner.py` depends on `spec.py` (for `resolve_params`, `substitute_params`).
- `campaign.py` depends on `config.py`, `runner.py`, `store.py`, and `cgroup.py`.
- `cli.py` orchestrates everything; it is the only module that imports all others.

---

## Module Design

### types.py — Data Model

**Purpose**: Defines every dataclass, enum, and exception used across the framework.

**Exports**:

| Symbol | Kind | Notes |
|---|---|---|
| `KMTFError` | Base exception | All framework errors inherit from this |
| `SpecError` | Exception | Spec parse/validation failure |
| `ConfigError` | Exception | Campaign config parse/validation failure |
| `StepError` | Exception | Step execution failure |
| `CgroupError` | Exception | Cgroup operation failure |
| `CampaignError` | Exception | Campaign fatal error |
| `StepType` | Enum | `PREPARE`, `WARMUP`, `WORKLOAD`, `TEARDOWN` |
| `RunStatus` | Enum | `COMPLETED`, `FAILED`, `SKIPPED`, `TIMEOUT` |
| `CgroupVersion` | Enum | `V1`, `V2`, `NONE` |
| `ParamDef` | Dataclass | `type`, `default`, `description` |
| `StepDef` | Dataclass | `id`, `run`, `label`, `timeout` |
| `MetricDef` | Dataclass | `name`, `step`, `pattern`, `group`, `transform`, `unit`, `aggregation` |
| `CgroupDef` | Dataclass | `memory_max`, `memory_high` |
| `Spec` | Dataclass | Full workload spec (params, cgroup, phases, iterations, metrics, timeout) |
| `KernelConfig` | Dataclass | `name`, `label`, `kernel_path` |
| `CampaignConfig` | Dataclass | `kernels`, `order`, `cycles` |
| `StepResult` | Dataclass | Per-step result (exit code, duration, log paths, status) |
| `IterationResult` | Dataclass | Per-iteration result (steps, duration, metrics) |
| `RunResult` | Dataclass | Full run result (kernel, workload, iterations, environment, params) |
| `WorkloadProgress` | Dataclass | Step-level progress during campaign (workload_name, phase, step_index, iteration_index) |
| `CampaignState` | Dataclass | Serialised campaign progress (cycle, kernel_index, completed_kernels, retry_count, workload_progress) |

**Design decisions**:

- Dataclasses with `from __future__ import annotations` — clean forward references, no runtime cost.
- Enums use string values (`"prepare"`, `"completed"` etc.) so they serialise directly into JSON.
- `list` fields default to empty via `field(default_factory=list)` to avoid the mutable-default pitfall.
- Result types (`StepResult`, `IterationResult`, `RunResult`) are immutable by convention (no mutation after construction); the runner rebuilds them when overriding `step_type`.

**Edge cases handled**:

- `RunStatus.SKIPPED` is defined but not currently emitted by the runner — reserved for future use
  (e.g. skipping a step when a dependency fails).
- `CgroupVersion.NONE` makes cgroup operations unconditional no-ops without special-case checks
  at every call site.

---

### spec.py — Spec Loading

**Purpose**: Load, validate, and parameter-substitute YAML workload spec files.

**Key functions**:

| Function | Signature | Notes |
|---|---|---|
| `load_spec` | `(path: str) -> Spec` | Full parse + validate; raises `SpecError` on any failure |
| `resolve_params` | `(spec: Spec) -> dict[str, object]` | Flatten params to `{name: default}` |
| `substitute_params` | `(template: str, params: dict[str, object]) -> str` | Replace `{param}` placeholders |

**Design decisions**:

- Single-pass validation: `load_spec` reads the YAML, validates every field in strict order, and
  returns a fully-populated `Spec`. No two-phase "parse then validate" — every check is done
  during construction so there is no invalid `Spec` object possible.
- Custom `_SafeFormatter` (subclass of `string.Formatter`) raises `SpecError` instead of
  `KeyError` when a template references an unknown parameter — better error messages.
- Step id uniqueness is enforced across ALL phases (prepare + run.steps + teardown), not per-phase.
- Metric `step` references are validated against `run.steps` ids only — metrics cannot reference
  prepare or teardown steps.

**Error handling**:

- Every validation failure raises `SpecError` with a path-like message (e.g.
  `"metrics[2].step 'fillseq' not found in run.steps"`), pointing to the exact field.
- File-not-found and YAML parse errors are wrapped in `SpecError`.
- Empty spec files (YAML `null`) are rejected explicitly.

**Edge cases**:

- Spec with no `params` section → empty dict, no error.
- Spec with no `cgroup` section → `cgroup=None`.
- Spec with no `prepare` / `teardown` → empty list.
- `group: 0` is accepted but warns at metric extraction time (group numbers below 1 are unusual).
- `timeout: None` on a `StepDef` means "inherit global timeout" — resolved at execution time.

---

### config.py — Campaign Configuration

**Purpose**: Load/validate campaign YAML (`kernels.yaml`) and persist/restore campaign state
(`state.json`).

**Key functions**:

| Function | Signature | Notes |
|---|---|---|
| `load_campaign` | `(path: str) -> CampaignConfig` | Parse + validate kernels.yaml |
| `load_state` | `(path: str = DEFAULT) -> CampaignState \| None` | Load state.json; `None` if missing |
| `save_state` | `(state: CampaignState, path: str = DEFAULT) -> None` | Atomic write of state.json |

**Design decisions**:

- `load_state` returns `None` for missing files (first boot) rather than raising — the caller
  (campaign.py) initialises a fresh state. Corrupt JSON still raises.
- `load_state` handles older state files missing `retry_count` by defaulting it to 0.
- `save_state` writes to a `.tmp` file, `fsync`s, then atomically renames — crash-safe even if
  power is lost mid-write. The worst case is losing the latest increment (redo on next boot).

**Error handling**:

- All validation failures raise `ConfigError` with field-precise messages.
- `retry_count` backward-compatibility: `data.setdefault("retry_count", 0)` before constructing
  `CampaignState`.

**Edge cases**:

- Empty kernels list → `ConfigError`.
- Duplicate kernel labels → `ConfigError`.
- `campaign.order` referencing a label not in kernels → `ConfigError`.
- `cycles < 1` → `ConfigError`.

---

### cgroup.py — Cgroup Management

**Purpose**: Detect cgroup version, create/destroy the `kmtf` cgroup, apply memory limits, and
move the current process in/out.

**Key functions**:

| Function | Signature | Notes |
|---|---|---|
| `detect_version` | `() -> CgroupVersion` | Check `/sys/fs/cgroup` filesystem |
| `create` | `(cgroup_def: CgroupDef \| None) -> CgroupVersion` | Create cgroup dir, apply limits |
| `enter` | `(ver: CgroupVersion) -> None` | Move current PID into kmtf cgroup |
| `leave` | `(ver: CgroupVersion) -> None` | Move current PID back to root cgroup |
| `destroy` | `(ver: CgroupVersion) -> None` | Remove kmtf cgroup directory |

**Design decisions**:

- All functions take `CgroupVersion` explicitly rather than calling `detect_version` internally.
  This avoids repeated filesystem probes and makes the no-op path (`CgroupVersion.NONE`) trivial.
- `create` is idempotent (uses `exist_ok=True`) — safe to call multiple times across reboots.
- Memory limit parse failures are logged as warnings, not raised — a spec with a typo in
  `memory.max` should not abort the entire campaign.
- `memory.high` is silently ignored on cgroup v1 (no equivalent interface).
- `enter`/`leave` failures are logged as warnings — the benchmark still runs, just without
  resource isolation.

**Key algorithm — memory value parsing**:

```
_parse_memory_bytes("4G")  → 4 * 1024³  = 4294967296
_parse_memory_bytes("512M") → 512 * 1024² = 536870912
_parse_memory_bytes("1024") → 1024
```

**Edge cases**:

- No cgroups available → `CgroupVersion.NONE`; all operations become no-ops.
- Permission denied creating cgroup dir → logged, returns `NONE`.
- `destroy` when directory is non-empty (child processes alive) → logged warning, not fatal.
- `destroy` when directory already gone → no-op (catches `FileNotFoundError`).

---

### runner.py — Step Execution & Metric Extraction

**Purpose**: Execute workload steps via subprocess, capture stdout/stderr, extract metrics with
regex, and produce structured `RunResult` objects.

**Key functions**:

| Function | Signature | Notes |
|---|---|---|
| `execute_step` | `(step: StepDef, params: dict, timeout: int, log_dir: str) -> StepResult` | Single subprocess execution |
| `extract_metrics` | `(stdout_path: str, metric_defs: list[MetricDef]) -> dict[str, float \| None \| list[float]]` | Regex + transform + aggregation |
| `run_workload` | `(spec: Spec, kernel_label: str, result_dir: str, cgroup_ver: CgroupVersion, state: CampaignState \| None, state_path: str \| None) -> RunResult` | Full prepare→warmup→workload→teardown |
| `_get_environment` | `(cgroup_ver: CgroupVersion, cgroup_def: CgroupDef \| None) -> dict` | Collect machine info + cgroup details |
| `_flush_progress` | `(state, state_path, phase, step_index, iteration_index) -> None` | Persist step-level progress during campaign |

**Design decisions**:

- `execute_step` does NOT know about the step's phase — it returns a `StepResult` with a dummy
  `step_type`; the caller (`run_workload`) overrides it with the correct `StepType`. This
  separation keeps `execute_step` purely about subprocess mechanics.
- Warmup and workload iterations use identical execution logic; the only difference is
  `StepType` tagging. This DRY's the core loop.
- Prepare failure aborts the entire run (status = `FAILED`, skip warmup + workload, still
  execute teardown).
- Workload iteration step failure aborts _that iteration only_ — the next iteration starts fresh.
- Teardown failures are warnings only; they never affect the run status.
- Environment collection happens after teardown so it reflects the state during the run.

**Key algorithm — metric extraction**:

```
1. Read entire stdout file
2. For each MetricDef:
   a. re.findall(pattern, text) → list of matches
   b. No matches → log warning, metric = None
   c. Extract group N from each match (1-indexed → 0-indexed)
   d. Convert strings to float (log warning + skip on ValueError)
   e. Apply transform: eval(transform, {"__builtins__": {}}, {"value": v, "abs": abs, ...})
   f. Aggregate: first | last | mean | median | all
```

**Key algorithm — metric transform safety**:

The `transform` field is evaluated with `__builtins__` disabled and only five safe functions
exposed (`abs`, `round`, `min`, `max`, plus the `value` variable). This prevents arbitrary
code execution from a YAML spec file while supporting common transforms like
`"1 / value * 1_000_000"` or `"round(value, 2)"`.

**Edge cases**:

- `extract_metrics` stdout file missing → returns `{}` (empty dict).
- Regex pattern with no capture groups → `re.findall` returns strings; treated as single-group match.
- Regex pattern with groups → `re.findall` returns tuples; group index resolved from tuple.
- Group index out of range → logged warning, match skipped.
- Float conversion failure → logged warning, value skipped.
- Transform eval failure → logged warning, original value kept.
- Zero warmup iterations → warmup loop skipped cleanly.
- All iterations fail → `RunResult.status = FAILED` with `error_message` set to prepare failure reason.

---

### store.py — SQLite Persistence

**Purpose**: Store `RunResult` objects in SQLite and optionally to disk as JSON; query results
with filters; aggregate metrics across kernels.

**Key functions**:

| Function | Signature | Notes |
|---|---|---|
| `insert` | `(result: RunResult, db_path: str, disk_dir: str \| None) -> int` | Persist to SQLite + optional JSON file |
| `query` | `(kernel, workload, since, until, db_path) -> list[RunResult]` | Filtered query, timestamp-descending |
| `get_all_kernels` | `(db_path: str) -> list[str]` | Distinct kernel labels |
| `get_all_workloads` | `(db_path: str) -> list[str]` | Distinct workload names |
| `aggregate` | `(workload: str, metric: str, db_path: str) -> dict[str, tuple[float, float]]` | `{kernel_label: (mean, stddev)}` |

**Design decisions**:

- Dual persistence: SQLite for queryability, JSON on disk for human inspection and portability.
  The JSON file is a full serialisation of the same `result_json` column.
- `result_json` stores the complete `RunResult` as JSON — no normalisation of iterations or
  steps into separate tables. Simplicity over normal-form purity; the data volume is small
  (hundreds of runs, not millions).
- WAL mode for SQLite — concurrent reads during writes are safe.
- `_KMTFEncoder` serialises `Enum` members as their `.value` string for clean JSON output.
- `_deserialize_run` reconstructs full `RunResult` objects, including `StepType` and `RunStatus`
  enum reconstruction from string values.

**Error handling**:

- `insert` opens and closes a connection per call — no connection-pool complexity, acceptable
  for the expected throughput (tens of inserts per campaign run).
- `aggregate` only considers `status = 'completed'` runs and `step_type = 'workload'` iterations.
- Single data point → `stddev = 0.0`.

**Edge cases**:

- Database directory missing → `_get_conn` creates it with `os.makedirs`.
- Empty result set from `query` → `[]`.
- `disk_dir=None` → skip disk write entirely.

---

### report.py — Report Generation

**Purpose**: Query stored results and render comparison reports in terminal (rich table), JSON,
or self-contained HTML formats.

**Key functions**:

| Function | Signature | Notes |
|---|---|---|
| `generate_report` | `(store_path, baseline_label, fmt, output, workload=None) -> None` | Main entry point |
| `_render_table` | `(runs, baseline, metrics) -> str` | Rich terminal table |
| `_render_json` | `(runs, baseline, metrics) -> str` | JSON array |
| `_render_html` | `(runs, baseline, metrics) -> str` | Self-contained HTML |
| `_compute_stats` | `(values: list[float]) -> dict` | Mean + stddev + CV + outlier_indices |

**Design decisions**:

- Single query fetches all runs upfront; then local grouping by workload × metric.
  This avoids N+1 queries and keeps the reporting logic database-agnostic.
- Baseline label is validated _before_ rendering — if the requested baseline doesn't exist in
  results, `ValueError` is raised with available kernel labels.
- **CV (Coefficient of Variation)** = `(stddev / mean) * 100%`, returned by `_compute_stats`
  and displayed in table and HTML formats as an indicator of result consistency.
- **Outlier detection**: values more than 2 standard deviations from the mean are flagged.
  `outlier_indices` (0-based) are returned by `_compute_stats`; `outlier_count` is shown
  in JSON and HTML reports.
- HTML is truly self-contained: all CSS is inline in a `<style>` block, no external fonts or
  JS libraries. CSS flexbox bar charts with colour-coded bars (green = better, red = worse,
  blue = baseline).
- Terminal table uses `rich.Console` with capture so it can be rendered to a string and either
  printed or written to file.

**Edge cases**:

- No completed runs → renders "No completed runs found." (table), `"[]"` (JSON), or a minimal
  HTML document.
- Single data point → `stddev = None`, displayed as `"mean"` without `±`.
- Baseline kernel has zero values for a metric → percentage change is `"N/A"`.
- Unknown format → `ValueError`.

---

### campaign.py — Campaign State Machine

**Purpose**: Drive the multi-kernel campaign lifecycle: state management, kernel verification,
grub-based reboot cycling, systemd unit installation.

**Key functions**:

| Function | Signature | Notes |
|---|---|---|
| `run_campaign` | `(config, specs, state_path, result_base) -> None` | One tick of the state machine |
| `grub_set_default` | `(kernel_path: str) -> None` | Set default kernel via `grubby --set-default` |
| `install_systemd_unit` | `(exec_path, config_path, specs_dir) -> None` | Install + enable kmtf-controller.service |
| `_reboot` | `() -> None` | Reboot the system (terminal) |

**Key algorithm — state machine**:

```
1. load_state → if None: initialise CampaignState (cycle=1, kernel_index=0, retry_count=0)
2. if _all_kernels_complete → write sentinel, disable unit, return
3. Identify current kernel from config.order[state.kernel_index]
4. Verify uname -r matches target kernel name:
   - Mismatch → retry_count++, grubby --set-default + reboot (max 2 retries)
   - Match → retry_count=0, proceed
5. For each Spec:
   - cgroup.create → cgroup.enter → run_workload → store.insert
   - cgroup.leave → cgroup.destroy (always in finally)
   - Individual workload failure does not abort the campaign
6. Advance: completed_kernels[label]++, kernel_index = (index+1) % len(order)
   - kernel_index wraps to 0 → cycle++
7. save_state
8. If _all_kernels_complete → write sentinel, disable unit, return
9. grubby --set-default for next kernel, save_state, reboot
```

**Key algorithm — atomic state persistence**:

`config.save_state` writes `state.json.tmp`, calls `fsync()`, then `os.rename`. If power is
lost mid-write, the `.tmp` file is incomplete/damaged but the real `state.json` (from the
previous successful save) is intact. On next boot, the campaign resumes from the last
checkpointed state.

**Design decisions**:

- `run_campaign` is designed to be called once per boot — it processes exactly one kernel.
  The systemd `Type=oneshot` unit calls it, and the `_reboot()` at the end triggers the next
  boot.
- Kernel mismatch retry: `retry_count >= 2` raises `CampaignError` rather than looping
  indefinitely — this prevents an infinite reboot cycle if grub configuration is broken.
- Individual workload exceptions are caught and logged; the campaign continues to the next
  workload. This implements NFR-1 (single test failure doesn't affect others).
- Cgroup enter/leave/destroy are wrapped in try/finally per workload, not per campaign — a
  fresh cgroup is set up for each workload.

**Edge cases**:

- `state.json` missing → fresh campaign initialisation.
- `kernel_index` out of range → `CampaignError` (should not happen with validated config).
- `grubby` not on PATH → `CampaignError`.
- `systemctl disable` fails at completion → logged warning, not fatal.
- `reboot` command returns (somehow) → `CampaignError`.

---

### cli.py — CLI Entry Point

**Purpose**: Parse CLI args, dispatch to subcommand handlers, handle top-level error formatting
and exit codes.

**Subcommands**:

| Command | Handler | Description |
|---|---|---|
| `kmtf run` | `cmd_run` | Single workload execution |
| `kmtf campaign` | `cmd_campaign` | Multi-kernel campaign |
| `kmtf report` | `cmd_report` | Comparison report |
| `kmtf query` | `cmd_query` | Query historical results |
| `kmtf status` | `cmd_status` | Campaign progress |
| `kmtf cancel` | `cmd_cancel` | Cancel campaign |

**Design decisions**:

- `main()` is the single entry point; it configures logging, parses args, and dispatches.
- Top-level exception handling translates domain exceptions to exit codes:
  - `SpecError` / `ConfigError` → exit 1
  - `CampaignError` → exit 2
  - `KeyboardInterrupt` → exit 130
- `cmd_run` creates its own timestamp-based result directory under `args.result_dir`.
- `cmd_campaign` prompts for confirmation if a campaign is already in progress.
- `cmd_cancel` handles three states: active (remove state + disable unit), unit-only (no
  state file), and nothing (no-op).
- `cmd_query` supports three modes: `--list-kernels`/`--list-workloads` (list), `--aggregate` (stats), and filtered query (optional `--kernel`, `--workload`, `--since`, `--until`).

**Edge cases**:

- `kmtf campaign` with no spec files in `--specs-dir` → exit 1 with message.
- `kmtf report` with non-existent database → exit 1 with error message.
- `--verbose` flag toggles between `INFO` and `DEBUG` log level.

---

## Data Flow Diagrams

### Run Flow

```
CLI (kmtf run --spec leveldb.yaml)
  │
  ▼
spec.load_spec("leveldb.yaml")           → Spec object
  │
  ▼
cgroup.create(spec.cgroup)               → CgroupVersion
  │
  ▼
cgroup.enter(ver)                        → pid in kmtf cgroup
  │
  ▼
runner.run_workload(spec, kernel, dir)   → RunResult
  │   ├── resolve_params(spec)
  │   ├── prepare steps (serial, fail-fast)
  │   ├── warmup iterations (N× run_steps)
  │   ├── workload iterations (M× run_steps + extract_metrics)
  │   └── teardown steps (serial, best-effort)
  │
  ▼
cgroup.leave(ver)                        → pid back to root
  │
  ▼
cgroup.destroy(ver)                      → remove kmtf dir
  │
  ▼
store.insert(result, disk_dir=...)       → SQLite row + JSON file
  │
  ▼
_print_run_summary(result)               → stdout
```

### Campaign Flow

```
CLI (kmtf campaign --config kernels.yaml --specs-dir specs/)
  │
  ▼
config.load_campaign("kernels.yaml")     → CampaignConfig
  │
  ▼
install_systemd_unit()                   → kmtf-controller.service
  │
  ▼
campaign.run_campaign(config, specs)
  │
  ▼
[REBOOT → systemd starts kmtf-controller]
  │
  ▼
run_campaign(config, specs)   [called once per boot]
  │
  ├── load_state → CampaignState (or init fresh)
  ├── Check completion → if done: sentinel + disable
  ├── Verify uname -r → mismatch: retry/reboot
  ├── For each spec: cgroup + run_workload + store
  ├── Advance state: cycle++, kernel_index++
  ├── save_state
  └── grubby --set-default + reboot → [REBOOT]
```

### Report Flow

```
CLI (kmtf report --baseline baseline --format html --output report.html)
  │
  ▼
store.query()                            → list[RunResult]
  │
  ▼
_discover_workload_metrics(runs)         → {workload: {metric_names}}
  │
  ▼
_collect_run_metric_values() per pair    → {kernel_label: [values]}
  │
  ▼
_compute_stats per kernel                → {kernel_label: (mean, stddev)}
  │
  ▼
_render_{table|json|html}()              → formatted string
  │
  ▼
stdout or output file
```

---

## Key Algorithms

### Metric Extraction

The metric engine supports five aggregation modes, safe transforms, and robust error handling
at every stage. Matches that cannot be parsed to float are skipped individually; no single bad
match poisons the entire metric. Transforms are sandboxed via `eval` with `{"__builtins__": {}}`.

### Campaign State Machine

The campaign is a finite state machine persisted to `state.json`. Each boot processes one
kernel; state advances at the end. The kernel ordering is a ring: after the last kernel in
`campaign.order`, `kernel_index` wraps to 0 and `cycle` increments. Completion is checked
before and after each kernel's work.

### Atomic State Persistence

`save_state` uses the tmp-file + fsync + rename pattern. The file is never truncated in place.
A crash during write leaves the previous valid checkpoint intact.

### Cgroup Version Detection

Detection order is V2 first (checking for `cgroup.controllers`), then V1 (checking for
`/sys/fs/cgroup/memory/`). V2 is the modern default and takes priority; V1 detection is a
fallback for older systems.

### Safe Eval for Metric Transforms

The `transform` expression is evaluated with an empty `__builtins__` dict and a limited
namespace: `{"value": v, "abs": abs, "round": round, "min": min, "max": max}`. This prevents
arbitrary code execution while supporting the common arithmetic transforms needed for unit
conversion and normalisation.
