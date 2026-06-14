# KMTF Architecture

## Project Goals

KMTF (Kernel Microbenchmark Test Framework) is a **deterministic, declarative** operating-system
benchmarking framework built to:

- **Compare Linux kernels** — measure performance differences across kernel versions or feature
  toggles (e.g. proactive memory reclaim on/off) under realistic workloads.
- **Run unattended campaigns** — reboot through a user-specified kernel order via grub cold-reboot,
  picking up where it left off after each boot, until every kernel has been tested the requested
  number of cycles.
- **Be declarative** — new workloads are added as plain YAML spec files; no framework code changes
  required.
- **Be deterministic** — the execution path depends only on spec files, kernel configs, and
  persisted state. No AI or LLM participates at runtime.
- **Be self-contained** — one Python package depending only on PyYAML, rich, and the stdlib. SQLite
  stores all results.

### Explicit Non-Goals

- No AI/LLM runtime participation.
- No kernel feature toggle control — users set kernel config at build/grub time.
- No pre-baked benchmark suite — workloads are entirely spec-defined.
- No kexec — grub cold-reboot guarantees clean hardware state for reproducible benchmarks.

---

## High-Level Data Flow

```
                                   ┌────────────────┐
       specs/*.yaml ──────────────▶│                │
       kernels.yaml ──────────────▶│      CLI       │────▶ stdout / stderr
                                   │   (cli.py)     │────▶ exit codes
                                   │                │
                                   └───────┬────────┘
                                           │
          ┌────────────────────────────────┼─────────────────────────────┐
          │                                │                             │
          ▼                                ▼                             ▼
   ┌────────────┐                  ┌────────────┐                ┌────────────┐
   │  spec.py   │                  │ config.py  │                │ report.py  │
   │            │                  │            │                │            │
   │ Parse YAML │                  │ Load       │                │ Query      │
   │ Validate   │                  │ kernels/   │                │ store,     │
   │ Resolve    │                  │ state      │                │ compute    │
   │ params     │                  │ Persist    │                │ stats,     │
   └─────┬──────┘                  └─────┬──────┘                │ render     │
         │                               │                       └─────┬──────┘
         │ spec objects                  │ state                       │
         ▼                               ▼                             │
   ┌────────────┐                  ┌────────────┐                      │
   │ runner.py  │◄─────────────────│campaign.py │                      │
   │            │  run_workload()  │            │                      │
   │ Execute    │                  │ State      │                      │
   │ steps      │                  │ machine    │                      │
   │ Extract    │                  │ Grub ops   │                      │
   │ metrics    │                  │ Reboot     │                      │
   └─────┬──────┘                  └─────┬──────┘                      │
         │                               │                             │
         │ stdout/stderr logs            │ RunResult                   │
         ▼                               ▼                             │
   ┌────────────┐                  ┌────────────┐                      │
   │ cgroup.py  │                  │  store.py  │◄─────────────────────┘
   │            │                  │            │
   │ v1/v2      │                  │ SQLite +   │
   │ detection  │                  │ JSON disk  │
   │ create/    │                  │ Query/     │
   │ enter/     │                  │ Aggregate  │
   │ leave/     │                  │            │
   │ destroy    │                  └────────────┘
   └────────────┘
```

**Flow explanation**:

1. **CLI** parses subcommands (`run`, `campaign`, `report`, `status`, `cancel`).
2. **spec.py** loads and validates YAML workload specs into `Spec` objects.
3. **config.py** loads `kernels.yaml` into `CampaignConfig` and persists `CampaignState`.
4. **runner.py** executes steps via subprocess, extracts metrics with regex, and produces
   `RunResult` objects.
5. **campaign.py** orchestrates the multi-kernel cycle: validate kernel, run all workloads,
   advance state, switch grub entry, reboot.
6. **cgroup.py** manages v1/v2 cgroup detection, creation, enter/leave, and memory limits.
7. **store.py** persists `RunResult` objects to SQLite and optional JSON disk files; provides
   query and aggregate APIs.
8. **report.py** queries the store, computes per-kernel statistics, and renders reports in
   table/JSON/HTML format.

---

## Module Dependency Graph

```
                          ┌──────────┐
                          │  types   │  (zero dependencies)
                          └────┬─────┘
                               │
               ┌───────────────┼───────────────┐
               ▼               ▼               ▼
          ┌─────────┐    ┌─────────┐    ┌──────────┐
          │  spec   │    │ config  │    │  cgroup  │
          │ .py     │    │ .py     │    │  .py     │
          └────┬────┘    └────┬────┘    └──────────┘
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
          │   cli    │  (imports everything except types indirectly)
          │  .py     │
          └──────────┘
```

**Key dependency rules**:

- **`types.py`** is the single bottleneck — every module depends on it; it depends on nothing.
- **`spec.py`** depends only on `types.py`.
- **`config.py`** depends only on `types.py`.
- **`cgroup.py`** depends only on `types.py`.
- **`runner.py`** depends on `types.py` and `spec.py` (for `resolve_params`, `substitute_params`).
- **`store.py`** depends on `types.py` (late-imported inside `_deserialize_run` to avoid circular
  dependency at module level).
- **`campaign.py`** depends on `types.py`, `config.py`, `runner.py`, `store.py`, and `cgroup.py`.
- **`report.py`** depends on `types.py` and `store.py`.
- **`cli.py`** imports directly from every module — it is the only module that touches all others.

---

## Per-Module Deep Dive

### types.py — Data Model

**Purpose**: Defines every dataclass, enum, and exception used across the framework — the single
source of truth for all structured data.

**Key exports**:

| Symbol | Kind | Notes |
|---|---|---|
| `KMTFError` | Base exception | All framework errors inherit from this |
| `SpecError(KMTFError)` | Exception | Spec parse/validation failure |
| `ConfigError(KMTFError)` | Exception | Campaign config parse/validation failure |
| `StepError(KMTFError)` | Exception | Step execution failure (defined, not currently raised) |
| `CgroupError(KMTFError)` | Exception | Cgroup filesystem operation failure |
| `CampaignError(KMTFError)` | Exception | Campaign fatal error |
| `StepType` | Enum | `PREPARE`, `WARMUP`, `WORKLOAD`, `TEARDOWN` — string-valued for JSON serialisation |
| `RunStatus` | Enum | `COMPLETED`, `FAILED`, `SKIPPED`, `TIMEOUT` — string-valued |
| `CgroupVersion` | Enum | `V1`, `V2`, `NONE` — string-valued |
| `ParamDef` | Dataclass | Spec parameter: `type`, `default`, `description` |
| `StepDef` | Dataclass | Execution step: `id`, `run`, `label`, `timeout` |
| `MetricDef` | Dataclass | Metric extraction: `name`, `step`, `pattern`, `group`, `transform`, `unit`, `aggregation` |
| `CgroupDef` | Dataclass | Cgroup limits: `memory_max`, `memory_high` |
| `Spec` | Dataclass | Full workload spec |
| `KernelConfig` | Dataclass | Single kernel entry: `name`, `label`, `grub_entry` |
| `CampaignConfig` | Dataclass | Campaign config: `kernels`, `order`, `cycles` |
| `StepResult` | Dataclass | Per-step result |
| `IterationResult` | Dataclass | Per-iteration result |
| `RunResult` | Dataclass | Full run result |
| `CampaignState` | Dataclass | Serialised campaign progress |
| `WorkloadProgress` | Dataclass | Step-level progress (workload_name, phase, step_index, iteration_index) |

**Design decisions**:

- Dataclasses with `from __future__ import annotations` — clean forward references, no runtime cost.
- Enums use string values (`"prepare"`, `"completed"`) so they serialise directly into JSON
  via `json.dumps` without custom encoders (except for `Enum` member identity, handled by
  `_KMTFEncoder` in `store.py`).
- Mutable fields (`list`, `dict`) use `field(default_factory=list)` / `field(default_factory=dict)`
  to avoid the shared-mutable-default pitfall.
- Result types (`StepResult`, `IterationResult`, `RunResult`) are immutable by convention — the
  runner rebuilds them with corrected `step_type` rather than mutating in place.
- Only `types.py` symbols are re-exported from `kmtf.__init__`. Internal module functions are
  accessed through their module path (e.g. `kmtf.runner.run_workload`).

**Error handling strategy**: Exceptions form a shallow hierarchy under `KMTFError`. Each
domain gets one exception class. Non-fatal errors are logged, not raised (this is a caller
convention, not enforced in `types.py` itself).

**Edge cases handled**:

- `RunStatus.SKIPPED` is defined but not emitted — reserved for future use.
- `CgroupVersion.NONE` makes cgroup operations no-ops without per-callsite version checks.
- `StepType.WARMUP` vs `WORKLOAD` — distinct enum values so reports can filter warmup results.

---

### spec.py — Spec Loading

**Purpose**: Load, validate, and parameter-substitute YAML workload spec files.

**Key exports**:

| Function | Signature | Notes |
|---|---|---|
| `load_spec` | `(path: str) -> Spec` | Full parse + validate; raises `SpecError` |
| `resolve_params` | `(spec: Spec) -> dict[str, object]` | Flatten params to `{name: default}` |
| `substitute_params` | `(template: str, params: dict[str, object]) -> str` | Replace `{param}` placeholders |

**Internals**:

- `_SafeFormatter(string.Formatter)` — overrides `get_field` to raise `SpecError` instead of
  `KeyError` on unknown template parameters.
- `_ensure_str`, `_ensure_int`, `_ensure_dict` — type guards that raise `SpecError` with
  field-precise path messages.
- `_optional_int` — reads optional int fields with defaults, rejects `bool` (since `bool` is a
  subclass of `int` in Python).
- `_parse_param`, `_parse_step`, `_parse_cgroup`, `_parse_metric` — per-section parsers.

**Design decisions**:

- Single-pass validation: `load_spec` reads the YAML, validates every field in order, and returns
  a fully-populated `Spec`. No two-phase "parse then validate" — every check is done during
  construction so no invalid `Spec` object can exist.
- Step id uniqueness is enforced across ALL phases (prepare + run.steps + teardown), not per-phase.
- Metric `step` references are validated against `run.steps` ids only — metrics cannot reference
  prepare or teardown steps, since those run once rather than per-iteration.
- Param types are constrained to `int`, `float`, `path`, `str` via a `frozenset`.
- Only spec version `1` is supported — any other version raises `SpecError` immediately.

**Error handling strategy**:

- Every validation failure raises `SpecError` with a path-like message (e.g.
  `"metrics[2].step 'fillseq' not found in run.steps"`), pointing to the exact field.
- File-not-found and YAML parse errors are wrapped in `SpecError`.
- Empty spec files (YAML `null`) are rejected explicitly.
- `bool` values passed where `int` is expected are rejected (explicit `isinstance(raw, bool)`
  guard).

**Edge cases**:

- Spec with no `params` section → empty dict, no error.
- Spec with no `cgroup` section → `cgroup=None`.
- Spec with no `prepare` / `teardown` → empty list.
- `timeout: None` on a `StepDef` means "inherit global timeout" — resolved at execution time.
- `prepare` / `teardown` with explicit `null` (vs absent) → treated as absent (empty list).

---

### config.py — Campaign Configuration

**Purpose**: Load/validate campaign YAML (`kernels.yaml`) and persist/restore campaign state
(`state.json`).

**Key exports**:

| Function | Signature | Notes |
|---|---|---|
| `load_campaign` | `(path: str) -> CampaignConfig` | Parse + validate kernels.yaml |
| `load_state` | `(path: str = DEFAULT) -> CampaignState \| None` | Load state.json; `None` if missing |
| `save_state` | `(state: CampaignState, path: str = DEFAULT) -> None` | Atomic write of state.json |

**Design decisions**:

- `load_state` returns `None` for missing state files (first boot) rather than raising — the caller
  (`campaign.py`) initialises a fresh `CampaignState`. Corrupt JSON still raises `ConfigError`.
- `load_state` handles older state files missing `retry_count` by defaulting to `0`
  (`data.setdefault("retry_count", 0)`).
- `save_state` writes to a `.tmp` file, `fsync`s the file descriptor, then atomically renames —
  crash-safe even if power is lost mid-write. The worst case is losing the latest increment
  (which will be redone on the next boot).
- Kernel labels must be unique — duplicate detection during `load_campaign`.
- `campaign.order` entries must reference labels defined in `kernels`.
- `bool` values are explicitly rejected when `int` is expected (`isinstance(raw, bool)` guard).

**Error handling strategy**:

- All validation failures raise `ConfigError` with field-precise messages (e.g.
  `"campaign.order[2]: label 'memreclaim' not found in kernels"`).
- Missing file → `ConfigError`.
- YAML parse error → `ConfigError`.
- Missing or empty required sections → `ConfigError`.
- Backward-compatible field handling via `setdefault` avoids raising on newer state files read by
  older code.

**Edge cases**:

- Empty kernels list → `ConfigError("'kernels' list must not be empty")`.
- Duplicate kernel labels → `ConfigError("duplicate label '...'")`.
- `campaign.order` referencing unknown label → `ConfigError`.
- `cycles < 1` → `ConfigError`.
- `cycles` as `bool` → `ConfigError` (Python `bool` is `int` subclass).

---

### cgroup.py — Cgroup Management

**Purpose**: Detect cgroup version, create/destroy the `kmtf` cgroup, apply memory limits, and
move the current process in/out.

**Key exports**:

| Function | Signature | Notes |
|---|---|---|
| `detect_version` | `() -> CgroupVersion` | Check `/sys/fs/cgroup` filesystem |
| `create` | `(cgroup_def: CgroupDef \| None) -> CgroupVersion` | Create cgroup dir, apply limits |
| `enter` | `(ver: CgroupVersion) -> None` | Move current PID into kmtf cgroup |
| `leave` | `(ver: CgroupVersion) -> None` | Move current PID back to root cgroup |
| `destroy` | `(ver: CgroupVersion) -> None` | Remove kmtf cgroup directory |

**Design decisions**:

- All lifecycle functions take `CgroupVersion` explicitly rather than calling `detect_version`
  internally. This avoids repeated filesystem probes and makes the no-op path
  (`CgroupVersion.NONE`) trivial — every function returns immediately.
- `create` is idempotent (`os.makedirs(..., exist_ok=True)`) — safe to call multiple times
  across reboots.
- Memory limit parse failures are logged as warnings, not raised — a spec with a typo in
  `memory.max` should not abort the entire campaign.
- `memory.high` is silently ignored on cgroup v1 (logged at INFO).
- `enter`/`leave` failures are logged as warnings — the benchmark still runs, just without
  resource isolation.
- `destroy` is best-effort: non-empty directories (child processes alive) are logged as warnings,
  already-gone directories are logged at DEBUG.
- The cgroup directory name is hardcoded as `"kmtf"` — one global cgroup per system.

**Error handling strategy**:

- Non-fatal errors are logged as warnings; the only raised exception is `CgroupError` from
  `_write_file`, caught and downgraded by `create`.
- Permission denied creating the cgroup directory → logged, returns `CgroupVersion.NONE`.
- `OSError` on `enter`/`leave` → logged, not raised.

**Edge cases**:

- No cgroups available → `CgroupVersion.NONE`; all operations become no-ops.
- Permission denied creating cgroup dir → logged, returns `NONE`.
- `destroy` when directory is non-empty → logged warning, not fatal.
- `destroy` when directory already gone → `FileNotFoundError` caught, logged at DEBUG.
- `create` with `cgroup_def=None` → creates empty cgroup dir, returns version.

---

### runner.py — Step Execution & Metric Extraction

**Purpose**: Execute workload steps via subprocess, capture stdout/stderr, extract metrics with
regex, and produce structured `RunResult` objects.

**Key exports**:

| Function | Signature | Notes |
|---|---|---|
| `execute_step` | `(step: StepDef, params: dict, timeout: int, log_dir: str) -> StepResult` | Single subprocess execution |
| `extract_metrics` | `(stdout_path: str, metric_defs: list[MetricDef]) -> dict[str, float \| None \| list[float]]` | Regex + transform + aggregation |
| `run_workload` | `(spec: Spec, kernel_label: str, result_dir: str, cgroup_ver: CgroupVersion, state: CampaignState \| None, state_path: str \| None) -> RunResult` | Full prepare → warmup → workload → teardown |

**Design decisions**:

- `execute_step` does NOT know about the step's phase — it returns a `StepResult` with
  `StepType.WORKLOAD` as a placeholder. The caller (`run_workload`) rebuilds the `StepResult`
  with the correct `StepType`. This keeps `execute_step` purely about subprocess mechanics.
- Warmup and workload iterations use identical execution logic; the only difference is
  `StepType` tagging. This DRY's the core loop.
- Prepare failure aborts the entire run (status = `FAILED`, skip warmup + workload, still
  execute teardown).
- Workload step failure aborts _that iteration only_ — the next iteration starts fresh.
- Teardown failures are warnings only; they never affect the run status.
- Environment collection (`_get_environment`) happens after teardown so it reflects the state
  during the run. Now accepts `cgroup_ver` and `cgroup_def` parameters to include
  `cgroup_version` and `cgroup` details in the environment dict.
- Per-step log files are written as `{step_id}.stdout` and `{step_id}.stderr` under
  `{result_dir}/logs/`. Logs are overwritten per iteration (last iteration's output is what
  metric extraction reads).
- `_flush_progress` persists step-level progress to `state.json` after each step during
  campaign mode, enabling crash recovery at step granularity (NFR-2).

**Error handling strategy**:

- `subprocess.TimeoutExpired` → `RunStatus.TIMEOUT`.
- Non-zero exit code → `RunStatus.FAILED`.
- Generic `Exception` in subprocess → `RunStatus.FAILED`.
- Metric extraction failures (no match, conversion error, transform error) → logged as warnings,
  metric set to `None` or original value preserved.
- Missing stdout log file → empty metrics dict.
- All errors are captured in return values — `execute_step` never raises.

**Edge cases**:

- Zero warmup iterations → warmup loop body skipped entirely.
- Single iteration → still produces normal result.
- Step with no timeout → inherits global spec timeout.
- Regex with no capture groups → `re.findall` returns whole match strings; `group_idx` logic
  handles this via the `isinstance(m, tuple)` branch.
- Transform expression fails → value preserved as-is, warning logged.
- Unknown aggregation mode → falls back to `"first"`, warning logged.
- `group` index out of range for a match → match skipped, warning logged.

---

### store.py — Result Storage

**Purpose**: Persist `RunResult` objects to SQLite and optional JSON disk files; provide query
and aggregate APIs for report generation.

**Key exports**:

| Function | Signature | Notes |
|---|---|---|
| `insert` | `(result: RunResult, db_path: str, disk_dir: str \| None) -> int` | Persist to SQLite + optional disk JSON |
| `query` | `(kernel, workload, since, until, db_path) -> list[RunResult]` | Filtered query returning deserialised results |
| `get_all_kernels` | `(db_path: str) -> list[str]` | Distinct kernel labels |
| `get_all_workloads` | `(db_path: str) -> list[str]` | Distinct workload names |
| `aggregate` | `(workload: str, metric: str, db_path: str) -> dict[str, tuple[float, float]]` | Per-kernel (mean, stddev) |
| `DEFAULT_DB_PATH` | `str` | `"/var/lib/kmtf/results.db"` |

**Internals**:

- `_KMTFEncoder(json.JSONEncoder)` — serialises `Enum` members as their `.value` string.
- `_get_conn(db_path)` — opens SQLite connection with WAL mode, `Row` factory, and auto-creates
  the schema.
- `_deserialize_run(data)` — reconstructs a `RunResult` from a JSON-round-tripped dict. Uses a
  local import of `types` to avoid circular dependency at module level.

**Design decisions**:

- SQLite with WAL journal mode — allows concurrent readers without blocking.
- Full `RunResult` objects are stored as JSON in a single `result_json` TEXT column, with
  denormalised columns (`kernel`, `kernel_label`, `workload`, `timestamp`, `duration_sec`,
  `status`) for indexed queries.
- `insert` optionally writes a JSON copy to disk at
  `{disk_dir}/{kernel_label}/{workload}/{timestamp}/result.json` for human inspection.
- `aggregate` re-parses JSON from SQLite to extract per-iteration metric values, filters to
  `WORKLOAD` iterations only.
- `query` dynamically builds WHERE clauses from optional filters, orders by timestamp descending.

**Error handling strategy**:

- SQLite errors propagate — callers are responsible for catching them.
- JSON decode errors on stored data would propagate — there is no corruption recovery.

**Edge cases**:

- Empty database → `query` returns `[]`, `aggregate` returns `{}`.
- Kernel with single data point → `aggregate` returns `stddev=0.0`.
- `disk_dir=None` → no disk JSON written.
- `_KMTFEncoder` handles `Enum` → `.value` conversion; `datetime` is serialised via
  `dataclasses.asdict` which preserves ISO format strings.

---

### campaign.py — Campaign State Machine

**Purpose**: Manage the lifecycle of a multi-kernel benchmarking campaign — grub operations,
systemd unit installation, kernel verification, workload execution loop, state advancement, and
reboot orchestration.

**Key exports**:

| Function | Signature | Notes |
|---|---|---|
| `run_campaign` | `(config, specs, state_path, result_base) -> None` | One boot's worth of campaign work |
| `grub_set_default` | `(entry: str) -> None` | Set default grub boot entry |
| `install_systemd_unit` | `(python_bin, controller_script, state_path, config_path, specs_dir) -> None` | Install kmtf-controller service |
| `SENTINEL_PATH` | `str` | `"/var/lib/kmtf/campaign_complete"` |

**Design decisions**:

- `run_campaign` is designed to be called once per boot by the `kmtf-controller` systemd unit.
- State is loaded from disk at the start of each invocation — the framework is stateless between
  boots except for the JSON state file.
- Kernel verification uses substring matching (`target_kernel.name in current_release`) rather
  than exact match, since `uname -r` may include distro suffixes.
- On kernel mismatch: increment `retry_count`, rewrite grub, save state, reboot. On second
  mismatch (retry_count ≥ 2): raise `CampaignError` and stop — no infinite reboot loops.
- Workload failures are caught per-workload — a failing workload does not abort the campaign.
- Cgroup lifecycle is per-workload: create → enter → run → leave → destroy, in a try/finally
  block. Failures in leave/destroy are logged, not raised.
- State is saved both before reboot (to preserve progress) and after each kernel's workloads.
- Campaign completion writes a sentinel file AND runs `systemctl disable kmtf-controller`.

**Error handling strategy**:

- `CampaignError` for fatal errors: grub-set-default failure, kernel mismatch after retry,
  corrupt state (`kernel_index` out of range), reboot returning unexpectedly.
- Workload-level exceptions are caught, logged, and do not abort the campaign.
- Store insert failures are logged, not raised.
- `systemctl disable` failure at end of campaign is logged as a warning.
- `_reboot()` raises `CampaignError` if the `reboot` command returns — this is unreachable in
  normal operation.

**Edge cases**:

- First boot (no state file) → initialises fresh `CampaignState` with cycle=1, kernel_index=0.
- Campaign already complete → writes sentinel, returns.
- `kernel_index` out of range (corrupt state) → `CampaignError`.
- Kernel mismatch after 2 retries → `CampaignError`, campaign stops.
- Last kernel in the last cycle → write sentinel, disable systemd unit, no reboot.

---

### report.py — Report Generation

**Purpose**: Query the store, compute per-kernel statistics, and render comparison reports in
table (rich terminal), JSON, or self-contained HTML format.

**Key exports**:

| Function | Signature | Notes |
|---|---|---|
| `generate_report` | `(store_path, baseline_label, fmt, output) -> None` | Query + compute + render |
| `_render_table` | `(runs, baseline_label, workload_metrics) -> str` | Rich table with mean±std and % change |
| `_render_json` | `(runs, baseline_label, workload_metrics) -> str` | Machine-readable JSON |
| `_render_html` | `(runs, baseline_label, workload_metrics) -> str` | Self-contained HTML with CSS bar charts |
| `_compute_stats` | `(values: list[float]) -> dict` | Mean, stddev, CV, outlier_indices |

**Design decisions**:

- Report generation is a pure read operation — it queries the store and renders, never mutates.
- Three renderers share the same data-pipeline: query runs → discover workload+metric pairs →
  collect per-kernel metric values → compute stats → render.
- `_compute_stats` returns `stddev=None` for single-element lists (Python's `statistics.stdev`
  requires at least 2 values). It also returns `cv` (Coefficient of Variation = stddev/mean*100%)
  and `outlier_indices` (0-based indices of values > 2σ from the mean).
- `_render_table` uses `rich.table.Table` with a `force_terminal=True` Console to produce
  plain-text output suitable for piping.
- `_render_html` produces self-contained HTML with inline CSS bar charts — no external
  dependencies. Includes CV and outlier count columns.
- `_render_json` includes `cv` and `outlier_count` fields for each kernel entry.
- Baseline kernel is validated against available kernels — `ValueError` if not found.
- Percentage change rows only appear when there are non-baseline kernels with data.

**Error handling strategy**:

- `ValueError` for unknown format or missing baseline.
- `FileNotFoundError` if the store database doesn't exist.
- Empty result set → format-appropriate empty output (`"No completed runs found."` for table,
  `"[]"` for JSON, empty HTML doc).

**Edge cases**:

- No completed runs → empty output per format.
- Baseline kernel not in results → `ValueError` with available kernels listed.
- Single data point → stddev shown as `± 0.0`.
- Warmup iterations are excluded from report data (filtered by `step_type.value == "warmup"`).
- Non-COMPLETED runs are excluded entirely.

---

### cli.py — CLI Entry Point

**Purpose**: Parse command-line arguments and dispatch to subcommand handlers for `run`,
`campaign`, `report`, `query`, `status`, and `cancel`.

**Key exports**:

| Function | Signature | Notes |
|---|---|---|
| `main` | `() -> None` | Entry point, wired as `kmtf` console script |
| `cmd_run` | `(args) -> None` | `kmtf run` handler |
| `cmd_campaign` | `(args) -> None` | `kmtf campaign` handler |
| `cmd_report` | `(args) -> None` | `kmtf report` handler |
| `cmd_query` | `(args) -> None` | `kmtf query` handler |
| `cmd_status` | `(args) -> None` | `kmtf status` handler |
| `cmd_cancel` | `(args) -> None` | `kmtf cancel` handler |

**Design decisions**:

- `argparse` with subparsers — one subcommand per operation.
- `--verbose` / `-v` flag at the top level enables DEBUG logging; default is INFO.
- Logging is configured in `main()` via `logging.basicConfig` before any handler runs.
- Subcommand handlers catch framework exceptions internally where appropriate (e.g. `cmd_run`
  catches `KMTFError` for the run, but lets it propagate from the try block).
- Exit codes: `1` for `SpecError`/`ConfigError`/generic `KMTFError`, `2` for `CampaignError`,
  `130` for `KeyboardInterrupt`.

**Error handling strategy**:

- `main()` wraps all subcommand dispatch in a try/except cascade:
  - `SpecError`, `ConfigError` → log + stderr + exit 1.
  - `CampaignError` → log + stderr + exit 2.
  - `KMTFError` → log + stderr + exit 1.
  - `KeyboardInterrupt` → stderr + exit 130.
- `cmd_run` uses try/finally for cgroup leave+destroy, re-raising `KMTFError`.
- `cmd_campaign` catches exceptions during spec loading and config loading individually.

**Edge cases**:

- Unknown subcommand → `argparse` prints help, exit 1.
- `--verbose` flag enables DEBUG level for all loggers.
- `--result-dir` defaults to `./results`; created on demand by `os.makedirs`.
- `cmd_cancel` handles the case where no campaign is running → informational message.

---

## Key Algorithms

### 1. Metric Extraction (regex → group → transform → aggregate)

```
Input: stdout_path, list[MetricDef]
Output: dict[name → float | None | list[float]]

For each MetricDef:
  1. Read entire stdout file into a string
  2. re.findall(pattern, text) → list of matches
     - If pattern has capture groups: each match is a tuple
     - If pattern has no groups: each match is a string
  3. If no matches → log warning, metric = None, continue
  4. Extract group_idx (group - 1) from each match:
     - Tuple match: take match[group_idx]; skip if out of range
     - String match: take the whole string
  5. Convert each extracted string to float
     - ValueError → skip that match, log warning
  6. If no values after conversion → metric = None
  7. Apply transform (if present):
     - Build namespace: {abs, round, min, max, value: <float>}
     - eval(transform, {"__builtins__": {}}, namespace)
     - eval() failure → preserve original value, log warning
  8. Aggregate matches:
     - "first" → values[0]
     - "last" → values[-1]
     - "mean" → statistics.mean(values)
     - "median" → statistics.median(values)
     - "all" → values (as list)
     - unknown → values[0] + log warning
```

**Safety**: The `eval()` for transforms uses `{"__builtins__": {}}` — no builtins are available.
Only `abs`, `round`, `min`, `max`, and the current `value` are in scope. This makes transforms
safe against arbitrary code execution.

### 2. Campaign State Machine (cycle advance, kernel switching, reboot loop)

```
run_campaign(config, specs):
  1. Load state from state.json (or initialise fresh)
  2. If all kernels complete → write sentinel, return
  3. Identify target kernel from config.order[state.kernel_index]
  4. Validate running kernel (uname -r):
     - Match: reset retry_count, proceed
     - Mismatch: increment retry_count
       - retry_count < 2: rewrite grub, save state, reboot
       - retry_count >= 2: raise CampaignError (stop)
  5. For each workload spec:
     a. Create cgroup, enter
     b. run_workload(spec, kernel_label, result_base)
     c. Insert result into store
     d. Leave cgroup, destroy (in finally — always)
  6. Advance state:
     - completed_kernels[kernel_label] += 1
     - kernel_index = (kernel_index + 1) % len(order)
     - If kernel_index wraps to 0 → cycle += 1
     - Update timestamp
  7. Save state
  8. If all kernels complete:
     - Write sentinel
     - systemctl disable kmtf-controller
     - Return (no reboot)
  9. Get next kernel from order[kernel_index]
  10. grub-set-default next_kernel.grub_entry
  11. Save state (critical: save BEFORE reboot)
  12. Reboot
```

The state machine is resumable: every reboot restarts from step 1, loads the saved state,
and continues where it left off.

### 3. Atomic State Persistence (tmp + fsync + rename)

```
save_state(state, path):
  1. Create parent directory if needed (makedirs)
  2. tmp_path = path + ".tmp"
  3. Write JSON to tmp_path:
     - json.dump(data, f, indent=2)
     - f.flush()
     - os.fsync(f.fileno())
  4. os.rename(tmp_path, path)  # atomic on same filesystem
```

**Why this works**: The rename is atomic — observers see either the old file (complete) or the
new file (complete). There is no window where a partial file is visible. If power fails before
the rename, the `.tmp` file is orphaned (harmless). If power fails after the rename, the new
file is intact. The worst case is losing the latest state update, which is re-done on next boot.

### 4. Cgroup Version Detection and Byte Conversion

**Version detection**:
```
detect_version():
  if /sys/fs/cgroup/cgroup.controllers exists → V2
  elif /sys/fs/cgroup/memory exists → V1
  else → NONE
```

**Memory byte conversion**:
```
_parse_memory_bytes("4G") → 4 × 1024³  = 4,294,967,296
_parse_memory_bytes("512M") → 512 × 1024² = 536,870,912
_parse_memory_bytes("128K") → 128 × 1024 = 131,072
_parse_memory_bytes("1024") → 1024

Algorithm:
  1. Strip surrounding whitespace
  2. Try direct int conversion
  3. If suffix present (G, M, K), strip suffix, multiply by factor
  4. Validate result is non-negative
  5. Raise CgroupError on any parse failure
```

**v1 vs v2 interface mapping**:

| Spec field | v2 path | v1 path |
|---|---|---|
| `memory.max` | `memory.max` | `memory.limit_in_bytes` |
| `memory.high` | `memory.high` | *(ignored)* |

### 5. Safe Eval for Transforms

```
transform = "1 / value * 1_000_000"

safe_namespace = {"abs": abs, "round": round, "min": min, "max": max}
local_ns = {**safe_namespace, "value": <float>}
new_val = eval(transform, {"__builtins__": {}}, local_ns)
```

**Safety properties**:

- `__builtins__` is an empty dict — no `open`, `exec`, `__import__`, `eval`, `compile`, etc.
- Only four safe functions are exposed: `abs`, `round`, `min`, `max`.
- Only one variable is exposed: `value` (the matched float).
- The expression must produce a value convertible to `float` — on failure, the original value
  is preserved and a warning is logged.
- This approach supports expressions like `"1 / value * 1_000_000"` for unit conversion
  (e.g. micros/op → ops/sec) but blocks arbitrary code execution.

### Environment Collection

```
_get_environment(cgroup_ver, cgroup_def):
  os.uname() → kernel_release, hostname, machine
  /proc/cpuinfo → cpu_model (first "model name" line)
  /proc/meminfo → memory_gb (MemTotal kB / 1024²)
  /proc/version → kernel_version
  lsblk or /sys/block → disk (model of first non-loop block device)
  cgroup_ver.value → cgroup_version ("v1"/"v2"/"none")
  cgroup_def → cgroup info (name, memory_max, memory_high)
```

This runs after teardown so it captures the environment as it was during the workload.
