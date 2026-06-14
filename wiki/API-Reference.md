# KMTF API Reference

## Public API (`kmtf.__init__`)

Every symbol re-exported by `kmtf` is defined in `kmtf.types`. The package exports:

```python
from kmtf import (
    # Exceptions (6)
    KMTFError, SpecError, ConfigError, StepError, CgroupError, CampaignError,
    # Enums (3)
    StepType, RunStatus, CgroupVersion,
    # Spec data (5)
    ParamDef, StepDef, MetricDef, CgroupDef, Spec,
    # Campaign data (4)
    KernelConfig, CampaignConfig, CampaignState, WorkloadProgress,
    # Result data (3)
    StepResult, IterationResult, RunResult,
)
```

Internal module functions (e.g. `kmtf.runner.run_workload`, `kmtf.store.query`) are accessed
through their module paths — they are not re-exported from `__init__.py`.

---

## Exception Hierarchy

```
Exception
 └── KMTFError                Base class for all framework errors. Never raised directly.
      ├── SpecError           Spec YAML parse/validation failure.
      ├── ConfigError         Campaign config (kernels.yaml / state.json) parse/validation failure.
      ├── StepError           Step execution failure. Defined but NOT currently raised —
      │                       step failures are captured in StepResult.status instead.
      ├── CgroupError         Cgroup filesystem write failure. Caught internally by
      │                       cgroup.create and downgraded to a warning.
      └── CampaignError       Fatal campaign-level failure.
```

### When each exception is raised

**`SpecError`** — raised by `kmtf.spec.load_spec` and `kmtf.spec.substitute_params`:
- Spec file not found or unreadable.
- YAML syntax error.
- Missing required top-level fields (`name`, `description`, `version`, `run`).
- Unsupported `version` (only `1` is supported).
- Invalid param type (must be `int`, `float`, `path`, or `str`).
- Duplicate step `id` across prepare, run.steps, or teardown.
- Metric `step` references a step id not in `run.steps`.
- Unknown `{param}` placeholder in a template string.
- Invalid `aggregation` value.
- Type mismatch on any field (e.g. string where int expected).

**`ConfigError`** — raised by `kmtf.config.load_campaign` and `kmtf.config.load_state`:
- Campaign config file not found.
- YAML syntax error in kernels.yaml.
- Missing `kernels` or `campaign` section.
- Empty kernels list.
- Duplicate kernel labels.
- `campaign.order` referencing a label not in kernels.
- `campaign.cycles < 1`.
- Corrupt or truncated state.json.

**`StepError`** — defined but NOT raised. Step failures are captured in `StepResult.status`
(`FAILED` or `TIMEOUT`) rather than thrown.

**`CgroupError`** — raised by `_write_file` when a cgroup filesystem write fails (permission
denied, invalid path). Caught internally by `cgroup.create` and downgraded to a warning.

**`CampaignError`** — raised by `campaign.py`:
- `grub-set-default` exits non-zero or is not found on PATH.
- Kernel mismatch after 2 retry attempts.
- `kernel_index` out of range (corrupt state).
- `reboot` command returns unexpectedly.
- `systemctl daemon-reload` or `systemctl enable` fails (in `install_systemd_unit`).

---

## Enum Tables

### `StepType`

| Variant | Value | Meaning |
|---|---|---|
| `PREPARE` | `"prepare"` | One-time setup step before all iterations |
| `WARMUP` | `"warmup"` | Warmup iteration (metrics logged but excluded from stats) |
| `WORKLOAD` | `"workload"` | Measured iteration (metrics contribute to stats and reports) |
| `TEARDOWN` | `"teardown"` | One-time cleanup step after all iterations |

### `RunStatus`

| Variant | Value | Meaning |
|---|---|---|
| `COMPLETED` | `"completed"` | All steps finished successfully (exit code 0) |
| `FAILED` | `"failed"` | At least one step exited non-zero or raised an exception |
| `SKIPPED` | `"skipped"` | Defined but not currently emitted by the runner (reserved) |
| `TIMEOUT` | `"timeout"` | A step exceeded its timeout |

### `CgroupVersion`

| Variant | Value | Meaning |
|---|---|---|
| `V1` | `"v1"` | Legacy cgroup v1 hierarchy detected (`/sys/fs/cgroup/memory` exists) |
| `V2` | `"v2"` | Unified cgroup v2 hierarchy detected (`/sys/fs/cgroup/cgroup.controllers` exists) |
| `NONE` | `"none"` | No cgroup support available — all cgroup operations are no-ops |

---

## Dataclass Field Tables

### Spec Model (5 dataclasses)

#### `ParamDef`

Defines a single workload parameter.

| Field | Type | Default | Description |
|---|---|---|---|
| `type` | `str` | *(required)* | One of `"int"`, `"float"`, `"path"`, `"str"` |
| `default` | `object` | *(required)* | Default value (used as-is; no type coercion) |
| `description` | `str` | `""` | Human-readable description |

#### `StepDef`

Defines a single execution step.

| Field | Type | Default | Description |
|---|---|---|---|
| `id` | `str` | *(required)* | Unique step identifier (referenced by metrics) |
| `run` | `str` | *(required)* | Shell command with optional `{param}` placeholders |
| `label` | `str` | `""` | Human-readable label for reports |
| `timeout` | `int \| None` | `None` | Per-step timeout in seconds; `None` inherits global |

#### `MetricDef`

Defines a metric to extract from step stdout.

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | *(required)* | Metric name (appears in results and reports) |
| `step` | `str` | *(required)* | Step `id` whose stdout is parsed |
| `pattern` | `str` | *(required)* | Python regex with at least one capture group |
| `group` | `int` | `1` | 1-indexed capture group number |
| `transform` | `str \| None` | `None` | Python expression; `value` is the matched float. Sandboxed — see [Safe Eval](#safe-eval-for-transforms). |
| `unit` | `str` | `""` | Human-readable unit label |
| `aggregation` | `str` | `"first"` | One of `"first"`, `"mean"`, `"median"`, `"last"`, `"all"` |

#### `CgroupDef`

Defines cgroup resource limits.

| Field | Type | Default | Description |
|---|---|---|---|
| `memory_max` | `str \| None` | `None` | Hard memory limit (e.g. `"4G"`, `"512M"`, `"1024"`) |
| `memory_high` | `str \| None` | `None` | Soft memory throttle (cgroup v2 only; silently ignored on v1) |

#### `Spec`

Complete workload specification.

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | *(required)* | Unique workload identifier |
| `description` | `str` | *(required)* | Human-readable description |
| `version` | `int` | *(required)* | Spec format version (must be `1`) |
| `params` | `dict[str, ParamDef]` | `{}` | Parameterisable variables |
| `cgroup` | `CgroupDef \| None` | `None` | Optional cgroup resource limits |
| `prepare` | `list[StepDef]` | `[]` | One-time setup steps (executed once before all iterations) |
| `run_steps` | `list[StepDef]` | `[]` | Steps executed in each iteration |
| `iterations` | `int` | `1` | Number of measured iterations |
| `warmup_iterations` | `int` | `0` | Number of warmup iterations (metrics logged but excluded from stats) |
| `metrics` | `list[MetricDef]` | `[]` | Metrics to extract from run step output |
| `teardown` | `list[StepDef]` | `[]` | One-time cleanup steps (executed once after all iterations) |
| `timeout` | `int` | `600` | Global timeout in seconds (overridable per-step via `StepDef.timeout`) |

---

### Campaign Model (4 dataclasses)

#### `KernelConfig`

A single kernel entry in `kernels.yaml`.

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | *(required)* | Kernel release string (checked against `uname -r` via substring match) |
| `label` | `str` | *(required)* | Short label for reports, CLI, and `campaign.order` references |
| `grub_entry` | `str` | *(required)* | Grub menu entry name for `grub-set-default` |

#### `CampaignConfig`

Complete campaign configuration (parsed `kernels.yaml`).

| Field | Type | Default | Description |
|---|---|---|---|
| `kernels` | `list[KernelConfig]` | `[]` | All available kernels |
| `order` | `list[str]` | `[]` | Kernel labels in testing order (may repeat or omit entries) |
| `cycles` | `int` | `1` | Number of full cycles through the order |

#### `CampaignState`

Serialised campaign progress (contents of `state.json`).

| Field | Type | Default | Description |
|---|---|---|---|
| `campaign_file` | `str` | *(required)* | Path to the campaign config file (set by caller; may be `""`) |
| `cycle` | `int` | *(required)* | Current cycle number (1-indexed) |
| `kernel_index` | `int` | *(required)* | Index into `config.order` for the current kernel |
| `completed_kernels` | `dict[str, int]` | `{}` | `{kernel_label: completed_cycles}` tracking per-kernel progress |
| `timestamp` | `str` | `""` | ISO 8601 last-update timestamp |
| `retry_count` | `int` | `0` | Kernel mismatch retry counter (max 2 before fatal error) |
| `workload_progress` | `WorkloadProgress` | `WorkloadProgress()` | Step-level progress for crash recovery (NFR-2) |

---

### Result Model (3 dataclasses)

#### `StepResult`

Result of executing a single step.

| Field | Type | Default | Description |
|---|---|---|---|
| `step_id` | `str` | *(required)* | Step identifier from `StepDef.id` |
| `label` | `str` | *(required)* | Step label from `StepDef.label` |
| `step_type` | `StepType` | *(required)* | Phase this step belonged to (set by caller, not `execute_step`) |
| `exit_code` | `int` | *(required)* | Process exit code (`-1` on timeout or exception) |
| `duration_sec` | `float` | *(required)* | Wall-clock duration in seconds (from `time.perf_counter`) |
| `stdout_path` | `str` | *(required)* | Filesystem path to captured stdout log |
| `stderr_path` | `str` | *(required)* | Filesystem path to captured stderr log |
| `status` | `RunStatus` | *(required)* | `COMPLETED`, `FAILED`, or `TIMEOUT` |
| `error_message` | `str` | `""` | Human-readable error description when status is not COMPLETED |

#### `IterationResult`

Result of a single iteration (all run_steps executed once).

| Field | Type | Default | Description |
|---|---|---|---|
| `index` | `int` | *(required)* | 1-indexed iteration number (warmup + workload combined) |
| `step_type` | `StepType` | *(required)* | `WARMUP` or `WORKLOAD` |
| `steps` | `list[StepResult]` | `[]` | Individual step results in execution order |
| `duration_sec` | `float` | `0.0` | Total iteration wall-clock time |
| `metrics` | `dict[str, float]` | `{}` | Extracted metric name → aggregated value |

#### `RunResult`

Result of a complete run (one workload on one kernel).

| Field | Type | Default | Description |
|---|---|---|---|
| `kernel` | `str` | *(required)* | `uname -r` release string |
| `kernel_label` | `str` | *(required)* | Kernel label (from campaign config, or release string for `kmtf run`) |
| `workload` | `str` | *(required)* | Workload name from `spec.name` |
| `timestamp` | `str` | *(required)* | ISO 8601 run start timestamp (UTC) |
| `duration_sec` | `float` | *(required)* | Total wall-clock time including all phases |
| `status` | `RunStatus` | *(required)* | Overall run status (`COMPLETED`, `FAILED`, or `TIMEOUT`) |
| `iterations` | `list[IterationResult]` | `[]` | All iterations (warmup first, then workload) |
| `environment` | `dict[str, object]` | `{}` | Machine info: `kernel_release`, `hostname`, `machine`, `cpu_model`, `memory_gb`, `disk`, `kernel_version`, `cgroup_version`, `cgroup` |
| `params` | `dict[str, object]` | `{}` | Resolved parameter values used for this run |
| `error_message` | `str` | `""` | Human-readable error description when status is not COMPLETED |

---

## Module Function Reference

### `kmtf.spec`

#### `load_spec(path: str) -> Spec`

Load and validate a workload spec YAML file.

| Parameter | Type | Description |
|---|---|---|
| `path` | `str` | Filesystem path to a `.yaml` spec file |

**Returns**: `Spec` — fully validated workload specification.

**Raises**:

| Exception | Condition |
|---|---|
| `SpecError` | File not found, YAML parse error, or any validation failure. Message includes the precise field path. |

---

#### `resolve_params(spec: Spec) -> dict[str, object]`

Flatten `spec.params` into a `{name: default_value}` dict.

| Parameter | Type | Description |
|---|---|---|
| `spec` | `Spec` | A parsed workload `Spec` |

**Returns**: `dict[str, object]` — flat parameter dictionary. Empty dict if spec has no params.
Values are taken from the spec as-is — no type conversion is performed.

---

#### `substitute_params(template: str, params: dict[str, object]) -> str`

Replace `{param_name}` placeholders in a template string with values from `params`.

| Parameter | Type | Description |
|---|---|---|
| `template` | `str` | String with `{name}` placeholders |
| `params` | `dict[str, object]` | Dictionary of parameter name → value |

**Returns**: `str` — substituted string.

**Raises**:

| Exception | Condition |
|---|---|
| `SpecError` | A placeholder references a key not in `params` (e.g. `"Unknown parameter '{num_rows}' in template"`) |

---

### `kmtf.config`

#### `load_campaign(path: str) -> CampaignConfig`

Load and validate a campaign YAML configuration file (`kernels.yaml`).

| Parameter | Type | Description |
|---|---|---|
| `path` | `str` | Filesystem path to `kernels.yaml` |

**Returns**: `CampaignConfig` — fully validated campaign configuration.

**Raises**:

| Exception | Condition |
|---|---|
| `ConfigError` | File not found, YAML parse error, missing `kernels`/`campaign` sections, empty kernels list, duplicate labels, unknown labels in order, invalid cycles value, or any type mismatch |

---

#### `load_state(path: str = "/var/lib/kmtf/state.json") -> CampaignState | None`

Load campaign state from a JSON file.

| Parameter | Type | Description |
|---|---|---|
| `path` | `str` | Filesystem path to `state.json` (default: `/var/lib/kmtf/state.json`) |

**Returns**: `CampaignState` if the file exists and is valid JSON; `None` if the file does not
exist (first boot).

**Raises**:

| Exception | Condition |
|---|---|
| `ConfigError` | Corrupt JSON (decode error) or invalid field types |

**Note**: Older state files missing `retry_count` are handled via `data.setdefault("retry_count", 0)`.

---

#### `save_state(state: CampaignState, path: str = "/var/lib/kmtf/state.json") -> None`

Atomically persist campaign state to a JSON file.

| Parameter | Type | Description |
|---|---|---|
| `state` | `CampaignState` | Current campaign progress |
| `path` | `str` | Filesystem path to `state.json` (default: `/var/lib/kmtf/state.json`) |

**Returns**: `None`.

Uses tmpfile + fsync + atomic rename — crash-safe. Creates parent directories if needed.

---

### `kmtf.runner`

#### `execute_step(step: StepDef, params: dict[str, object], timeout: int, log_dir: str) -> StepResult`

Execute a single step as a subprocess with parameter substitution.

| Parameter | Type | Description |
|---|---|---|
| `step` | `StepDef` | Step definition (id, shell command, label, timeout) |
| `params` | `dict[str, object]` | Resolved parameter values for `{param}` substitution |
| `timeout` | `int` | Global timeout in seconds (used if step.timeout is None) |
| `log_dir` | `str` | Directory for stdout/stderr log files |

**Returns**: `StepResult` — includes exit code, duration, log paths, status, error message.
The returned `step_type` is always `StepType.WORKLOAD` (a placeholder); the caller must rebuild
the result with the correct `StepType`.

**Note**: This function never raises — all failures are captured in `StepResult.status`.

---

#### `extract_metrics(stdout_path: str, metric_defs: list[MetricDef]) -> dict[str, float | None | list[float]]`

Extract metric values from a step's stdout log file.

| Parameter | Type | Description |
|---|---|---|
| `stdout_path` | `str` | Path to the captured stdout log file |
| `metric_defs` | `list[MetricDef]` | Metric extraction definitions |

**Returns**: `dict[str, float | None | list[float]]` — mapping of metric name to its extracted
value. `None` indicates extraction failure (no match, conversion error). A list is returned when
`aggregation: "all"`.

**Note**: This function never raises — individual metric failures are logged as warnings.

---

#### `run_workload(spec: Spec, kernel_label: str, result_dir: str, cgroup_ver: CgroupVersion = CgroupVersion.NONE, state: CampaignState | None = None, state_path: str | None = None) -> RunResult`

Execute a full workload run: prepare → warmup iterations → workload iterations → teardown.

| Parameter | Type | Description |
|---|---|---|
| `spec` | `Spec` | Workload specification |
| `kernel_label` | `str` | Human-readable kernel label for the result |
| `result_dir` | `str` | Base directory for result artifacts (logs, result.json) |
| `cgroup_ver` | `CgroupVersion` | Cgroup version for environment collection (default: NONE) |
| `state` | `CampaignState \| None` | Campaign state for step-level progress persistence (campaign mode only) |
| `state_path` | `str \| None` | Path to state.json for progress persistence (campaign mode only) |

**Returns**: `RunResult` — complete run result with all iterations, metrics, environment info
(including `cgroup_version` and `cgroup` details), timing, and status.

**Flow**:
1. Resolve params, create log directory
2. Execute prepare steps — abort run on failure
3. Execute warmup iterations — step failure aborts iteration only
4. Execute workload iterations — step failure aborts iteration only
5. Execute teardown steps — failures are warnings only
6. Collect environment info (uname, CPU, memory, disk, cgroup_version, cgroup)
7. Return `RunResult`

**Note**: When `state` and `state_path` are provided (campaign mode), step-level progress
is persisted after each step via `_flush_progress()` for crash recovery (NFR-2).

---

### `kmtf.store`

#### `insert(result: RunResult, db_path: str = "/var/lib/kmtf/results.db", disk_dir: str | None = None) -> int`

Persist a `RunResult` to SQLite and optionally to disk as JSON.

| Parameter | Type | Description |
|---|---|---|
| `result` | `RunResult` | The completed run result to store |
| `db_path` | `str` | Path to the SQLite database file |
| `disk_dir` | `str \| None` | If given, also write a JSON file to `{disk_dir}/{kernel_label}/{workload}/{timestamp}/result.json` |

**Returns**: `int` — the auto-incremented row id of the inserted record.

---

#### `query(kernel: str | None = None, workload: str | None = None, since: str | None = None, until: str | None = None, db_path: str = "/var/lib/kmtf/results.db") -> list[RunResult]`

Query stored `RunResult` objects with optional filters.

| Parameter | Type | Description |
|---|---|---|
| `kernel` | `str \| None` | Filter by `kernel_label` (exact match) |
| `workload` | `str \| None` | Filter by workload name (exact match) |
| `since` | `str \| None` | ISO 8601 lower bound on timestamp (inclusive) |
| `until` | `str \| None` | ISO 8601 upper bound on timestamp (inclusive) |
| `db_path` | `str` | Path to the SQLite database file |

**Returns**: `list[RunResult]` — matching results, ordered by timestamp descending.

---

#### `aggregate(workload: str, metric: str, db_path: str = "/var/lib/kmtf/results.db") -> dict[str, tuple[float, float]]`

Aggregate a single metric across kernels for a given workload.

| Parameter | Type | Description |
|---|---|---|
| `workload` | `str` | Workload name to filter on |
| `metric` | `str` | Metric name to extract from each iteration |
| `db_path` | `str` | Path to the SQLite database file |

**Returns**: `dict[str, tuple[float, float]]` — mapping of `{kernel_label: (mean, stddev)}`.
Only completed runs and WORKLOAD-type iterations are considered. If a kernel has only a single
data point, stddev is `0.0`.

---

#### `get_all_kernels(db_path: str = "/var/lib/kmtf/results.db") -> list[str]`

Return distinct kernel labels present in the database.

| Parameter | Type | Description |
|---|---|---|
| `db_path` | `str` | Path to the SQLite database file |

**Returns**: `list[str]` — distinct kernel labels, sorted alphabetically.

---

#### `get_all_workloads(db_path: str = "/var/lib/kmtf/results.db") -> list[str]`

Return distinct workload names present in the database.

| Parameter | Type | Description |
|---|---|---|
| `db_path` | `str` | Path to the SQLite database file |

**Returns**: `list[str]` — distinct workload names, sorted alphabetically.

---

### `kmtf.cgroup`

#### `detect_version() -> CgroupVersion`

Detect the active cgroup version on the system.

**Returns**: `CgroupVersion.V2` if the unified hierarchy is present (`/sys/fs/cgroup/cgroup.controllers`),
`CgroupVersion.V1` if the legacy memory controller is present (`/sys/fs/cgroup/memory`),
`CgroupVersion.NONE` if neither is available.

---

#### `create(cgroup_def: CgroupDef | None = None) -> CgroupVersion`

Create the `kmtf` cgroup and apply resource limits.

| Parameter | Type | Description |
|---|---|---|
| `cgroup_def` | `CgroupDef \| None` | Optional resource limits. When `None`, only the cgroup directory is created with no limits applied. |

**Returns**: `CgroupVersion` — the detected cgroup version. Returns `CgroupVersion.NONE` when
cgroups are unavailable or inaccessible (permission denied).

**Note**: Idempotent — `os.makedirs(..., exist_ok=True)`. Failures are downgraded to warnings;
the function never raises.

---

#### `enter(ver: CgroupVersion) -> None`

Move the current process into the `kmtf` cgroup.

| Parameter | Type | Description |
|---|---|---|
| `ver` | `CgroupVersion` | Active cgroup version |

**Returns**: `None`. No-op when `ver` is `CgroupVersion.NONE`. Children of this process
automatically inherit the cgroup.

---

#### `leave(ver: CgroupVersion) -> None`

Move the current process back to the root cgroup.

| Parameter | Type | Description |
|---|---|---|
| `ver` | `CgroupVersion` | Active cgroup version |

**Returns**: `None`. No-op when `ver` is `CgroupVersion.NONE`.

---

#### `destroy(ver: CgroupVersion) -> None`

Remove the `kmtf` cgroup directory.

| Parameter | Type | Description |
|---|---|---|
| `ver` | `CgroupVersion` | Active cgroup version |

**Returns**: `None`. No-op when `ver` is `CgroupVersion.NONE`. Non-empty directory errors are
logged as warnings. Missing directory is logged at DEBUG.

---

### `kmtf.campaign`

#### `run_campaign(config: CampaignConfig, specs: list[Spec], state_path: str = "/var/lib/kmtf/state.json", result_base: str = "/var/lib/kmtf/results") -> None`

Run one iteration of the campaign state machine. Designed to be called once per boot by the
`kmtf-controller` systemd unit.

| Parameter | Type | Description |
|---|---|---|
| `config` | `CampaignConfig` | Parsed campaign configuration |
| `specs` | `list[Spec]` | List of parsed workload Spec objects to run on each kernel |
| `state_path` | `str` | Path to the JSON state file for persistence across reboots |
| `result_base` | `str` | Base directory for per-run result artifacts |

**Returns**: `None`. Either reboots the system (unreachable return) or signals campaign
completion.

**Raises**:

| Exception | Condition |
|---|---|
| `CampaignError` | `grub-set-default` failure, kernel mismatch after 2 retries, corrupt state (`kernel_index` out of range), `reboot` returning unexpectedly |

---

#### `grub_set_default(entry: str) -> None`

Set the default grub boot entry.

| Parameter | Type | Description |
|---|---|---|
| `entry` | `str` | Grub menu entry name (passed to `grub-set-default`) |

**Returns**: `None`.

**Raises**:

| Exception | Condition |
|---|---|
| `CampaignError` | `grub-set-default` not found on PATH, or exits non-zero |

---

#### `install_systemd_unit(python_bin: str, controller_script: str, state_path: str, config_path: str, specs_dir: str) -> None`

Install and enable the `kmtf-controller` systemd oneshot unit.

| Parameter | Type | Description |
|---|---|---|
| `python_bin` | `str` | Path to the Python interpreter |
| `controller_script` | `str` | Path to the controller entry-point script |
| `state_path` | `str` | Path to state.json (passed to the service) |
| `config_path` | `str` | Path to kernels.yaml (passed to the service) |
| `specs_dir` | `str` | Path to specs directory (passed to the service) |

**Returns**: `None`.

**Raises**:

| Exception | Condition |
|---|---|
| `CampaignError` | `systemctl daemon-reload`, `enable`, or unit file write fails |

---

### `kmtf.report`

#### `generate_report(store_path: str = "/var/lib/kmtf/results.db", baseline_label: str = "", fmt: str = "table", output: str | None = None) -> None`

Generate a comparison report across kernels.

| Parameter | Type | Description |
|---|---|---|
| `store_path` | `str` | Path to the SQLite results database |
| `baseline_label` | `str` | Kernel label to use as the baseline for percentage-change comparisons |
| `fmt` | `str` | Output format: `"table"` (rich terminal table with mean±std and % change rows), `"json"` (machine-readable JSON), or `"html"` (self-contained HTML with CSS bar charts) |
| `output` | `str \| None` | File path to write the report to; prints to stdout if `None` |

**Returns**: `None`.

**Raises**:

| Exception | Condition |
|---|---|
| `ValueError` | Unknown format, or `baseline_label` is empty |
| `FileNotFoundError` | Store database does not exist at `store_path` |

---

## Store Schema

```sql
-- Table: runs
-- Stores one row per completed or failed run. The full RunResult is stored as JSON
-- in result_json; denormalised columns support indexed queries.
CREATE TABLE IF NOT EXISTS runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kernel          TEXT NOT NULL,              -- uname -r release string
    kernel_label    TEXT NOT NULL,              -- human-readable kernel label
    workload        TEXT NOT NULL,              -- workload name from spec.name
    timestamp       TEXT NOT NULL,              -- ISO 8601 run start timestamp
    duration_sec    REAL NOT NULL,              -- total wall-clock duration
    status          TEXT NOT NULL,              -- RunStatus value: "completed", "failed", "timeout"
    result_json     TEXT NOT NULL,              -- full RunResult serialised as JSON
    created_at      TEXT DEFAULT (datetime('now'))
);

-- Indexes for common query patterns
CREATE INDEX IF NOT EXISTS idx_kernel    ON runs(kernel);
CREATE INDEX IF NOT EXISTS idx_workload  ON runs(workload);
CREATE INDEX IF NOT EXISTS idx_timestamp ON runs(timestamp);
```

**Design notes**:

- SQLite with WAL journal mode — allows concurrent readers without blocking.
- `result_json` contains the complete `RunResult` object serialised via `dataclasses.asdict` +
  `json.dumps`. The `_KMTFEncoder` ensures `Enum` members are written as their `.value` strings.
- Denormalised columns enable efficient filtered queries (`WHERE kernel_label = ?`, etc.)
  without parsing JSON.
- No foreign keys, no triggers, no views — keep it simple.
- `created_at` defaults to the SQLite `datetime('now')` for audit trail.

---

## CLI Contract

### Exit Codes

| Exit Code | Meaning |
|---|---|
| `0` | Success |
| `1` | `SpecError`, `ConfigError`, or generic `KMTFError` (validation/parse failures) |
| `2` | `CampaignError` (fatal campaign failure: grub failure, kernel mismatch after retry) |
| `130` | `KeyboardInterrupt` (SIGINT) |

### Subcommands

| Command | Args | Description |
|---|---|---|
| `kmtf run` | `--spec PATH [--result-dir DIR]` | Run a single workload on the current kernel |
| `kmtf campaign` | `--config PATH [--specs-dir DIR]` | Start a multi-kernel campaign |
| `kmtf report` | `--baseline LABEL [--format table\|json\|html] [--output PATH] [--db PATH]` | Generate a comparison report |
| `kmtf query` | `[--kernel LABEL] [--workload NAME] [--since ISO] [--until ISO] [--aggregate W/M] [--list-kernels] [--list-workloads] [--db PATH]` | Query historical results from the database |
| `kmtf status` | *(none)* | Show campaign progress from `state.json` |
| `kmtf cancel` | *(none)* | Cancel a running campaign (remove state + systemd unit) |
| `kmtf --verbose` | *(global flag)* | Enable DEBUG-level logging |

### stdout / stderr Conventions

- **Normal output** (run summaries, report tables, status) goes to **stdout**.
- **Error messages** go to **stderr** in the format: `Error: <message>` or `Campaign error: <message>`.
- **Log output** (INFO, WARNING, DEBUG, ERROR) goes to **stderr** via `logging.basicConfig`
  with the format `%(asctime)s [%(levelname)s] %(message)s`.
- **Report generation** with `--output` writes to a file; without `--output` prints to stdout.
- **Interrupt** prints `"Interrupted."` to stderr.

### Logging

- Default level: `INFO`.
- `--verbose` / `-v`: `DEBUG`.
- Log format: `2026-06-13 10:00:00,123 [INFO] Running workload 'leveldb' on kernel '6.6.0'`.
- Each module uses `logger = logging.getLogger(__name__)` — log messages include the module path
  in the logger name.
