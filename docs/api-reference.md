# KMTF API Reference

## Public API (`kmtf.__init__`)

Every symbol re-exported by `kmtf` is defined in `kmtf.types`. The package exports:

```python
from kmtf import (
    # Exceptions
    KMTFError, SpecError, ConfigError, StepError, CgroupError, CampaignError,
    # Enums
    StepType, RunStatus, CgroupVersion,
    # Spec data
    ParamDef, StepDef, MetricDef, CgroupDef, Spec,
    # Campaign data
    KernelConfig, CampaignConfig, CampaignState, WorkloadProgress,
    # Result data
    StepResult, IterationResult, RunResult,
)
```

---

## Exceptions

### `KMTFError(Exception)`

Base class for all KMTF exceptions. Never raised directly — catch this to handle any framework
error.

### `SpecError(KMTFError)`

Raised when a workload spec YAML file fails to parse or fails validation.

**When raised**:
- Spec file not found or unreadable
- YAML syntax error
- Missing required top-level fields (`name`, `description`, `version`, `run`)
- Unsupported `version` (only `1` is supported)
- Invalid param type (must be `int`, `float`, `path`, or `str`)
- Duplicate step `id` across prepare, run.steps, or teardown
- Metric `step` references a step id not in `run.steps`
- Unknown `{param}` placeholder in a template string
- Invalid `aggregation` value
- Type mismatch on any field

### `ConfigError(KMTFError)`

Raised when `kernels.yaml` or `state.json` fails to parse or fails validation.

**When raised**:
- Campaign config file not found
- YAML syntax error in kernels.yaml
- Missing `kernels` or `campaign` section
- Empty kernels list
- Duplicate kernel labels
- `campaign.order` references a label not in kernels
- `campaign.cycles < 1`
- Corrupt or truncated state.json

### `StepError(KMTFError)`

Reserved for step execution failures. Currently defined but not raised by the runner — step
failures are captured in `StepResult.status` rather than thrown.

### `CgroupError(KMTFError)`

Raised when a cgroup filesystem write fails (permission denied, invalid path). Caught internally
by `cgroup.create` and downgraded to a warning to avoid aborting the run.

### `CampaignError(KMTFError)`

Raised for fatal campaign-level failures.

**When raised**:
- `grubby` exits non-zero or is not found on PATH
- Kernel mismatch after 2 retry attempts
- `kernel_index` out of range (corrupt state)
- `reboot` command returns unexpectedly
- `systemctl daemon-reload` or `systemctl enable` fails

---

## Enums

### `StepType`

| Variant | Value | Meaning |
|---|---|---|
| `PREPARE` | `"prepare"` | One-time setup step before iterations |
| `WARMUP` | `"warmup"` | Warmup iteration (results not used in stats) |
| `WORKLOAD` | `"workload"` | Measured iteration (results contribute to stats) |
| `TEARDOWN` | `"teardown"` | One-time cleanup step after all iterations |

### `RunStatus`

| Variant | Value | Meaning |
|---|---|---|
| `COMPLETED` | `"completed"` | All steps finished successfully |
| `FAILED` | `"failed"` | At least one step exited non-zero or raised an exception |
| `SKIPPED` | `"skipped"` | Defined but not currently emitted by the runner |
| `TIMEOUT` | `"timeout"` | A step exceeded its timeout |

### `CgroupVersion`

| Variant | Value | Meaning |
|---|---|---|
| `V1` | `"v1"` | Legacy cgroup v1 hierarchy detected |
| `V2` | `"v2"` | Unified cgroup v2 hierarchy detected |
| `NONE` | `"none"` | No cgroup support available |

---

## Dataclasses — Spec Model

### `ParamDef`

Defines a single workload parameter.

| Field | Type | Default | Description |
|---|---|---|---|
| `type` | `str` | *(required)* | One of `"int"`, `"float"`, `"path"`, `"str"` |
| `default` | `object` | *(required)* | Default value (used as-is, no type coercion) |
| `description` | `str` | `""` | Human-readable description |

### `StepDef`

Defines a single execution step.

| Field | Type | Default | Description |
|---|---|---|---|
| `id` | `str` | *(required)* | Unique step identifier (referenced by metrics) |
| `run` | `str` | *(required)* | Shell command with optional `{param}` placeholders |
| `label` | `str` | `""` | Human-readable label |
| `timeout` | `int \| None` | `None` | Per-step timeout in seconds; `None` inherits global |

### `MetricDef`

Defines a metric to extract from step output.

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | *(required)* | Metric name (appears in results and reports) |
| `step` | `str` | *(required)* | Step `id` whose stdout is parsed |
| `pattern` | `str` | `""` | Python regex with at least one capture group. Required if `parser` is `None`. |
| `parser` | `str \| None` | `None` | Path to a `.py` parser file. Required if `pattern` is empty. Mutually exclusive with `pattern`. |
| `group` | `int` | `1` | 1-indexed capture group number (regex only) |
| `transform` | `str \| None` | `None` | Python expression; `value` is the matched float |
| `unit` | `str` | `""` | Human-readable unit label |
| `aggregation` | `str` | `"first"` | One of `"first"`, `"mean"`, `"median"`, `"last"`, `"all"` (regex only) |

### `CgroupDef`

Defines cgroup resource limits.

| Field | Type | Default | Description |
|---|---|---|---|
| `memory_max` | `str \| None` | `None` | Hard memory limit (e.g. `"4G"`, `"512M"`) |
| `memory_high` | `str \| None` | `None` | Soft memory limit (v2 only; ignored on v1) |

### `Spec`

Complete workload specification.

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | *(required)* | Unique workload identifier |
| `description` | `str` | *(required)* | Human-readable description |
| `version` | `int` | *(required)* | Spec format version (must be `1`) |
| `params` | `dict[str, ParamDef]` | `{}` | Parameterisable variables |
| `cgroup` | `CgroupDef \| None` | `None` | Optional cgroup resource limits |
| `prepare` | `list[StepDef]` | `[]` | One-time setup steps |
| `run_steps` | `list[StepDef]` | `[]` | Steps executed in each iteration |
| `iterations` | `int` | `1` | Number of measured iterations |
| `warmup_iterations` | `int` | `0` | Number of warmup iterations (results discarded for stats) |
| `metrics` | `list[MetricDef]` | `[]` | Metrics to extract from run step output |
| `teardown` | `list[StepDef]` | `[]` | One-time cleanup steps |
| `timeout` | `int` | `600` | Global timeout in seconds (overridable per-step) |

---

## Dataclasses — Campaign Model

### `KernelConfig`

A single kernel entry in `kernels.yaml`.

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | *(required)* | Kernel release string (checked against `uname -r`) |
| `label` | `str` | *(required)* | Short label for reports and CLI |
| `kernel_path` | `str` | *(required)* | Absolute path to kernel image (e.g. `/boot/vmlinuz-…`), passed to `grubby --set-default` |

### `CampaignConfig`

Complete campaign configuration (parsed `kernels.yaml`).

| Field | Type | Default | Description |
|---|---|---|---|
| `kernels` | `list[KernelConfig]` | `[]` | All available kernels |
| `order` | `list[str]` | `[]` | Kernel labels in testing order |
| `cycles` | `int` | `1` | Number of full cycles through the order |

### `WorkloadProgress`

Step-level progress tracking during campaign mode.

| Field | Type | Default | Description |
|---|---|---|---|
| `workload_name` | `str` | `""` | Workload name being executed |
| `phase` | `str` | `""` | Current phase: `"prepare"`, `"warmup"`, `"workload"`, `"teardown"`, or `""` (not started/finished) |
| `step_index` | `int` | `0` | Current step index in the phase (0-based) |
| `iteration_index` | `int` | `0` | Current iteration index (0-based) |

### `CampaignState`

Serialised campaign progress (contents of `state.json`).

| Field | Type | Default | Description |
|---|---|---|---|
| `campaign_file` | `str` | *(required)* | Path to the campaign config file |
| `cycle` | `int` | *(required)* | Current cycle (1-indexed) |
| `kernel_index` | `int` | *(required)* | Index into `campaign.order` for current kernel |
| `completed_kernels` | `dict[str, int]` | `{}` | `{kernel_label: completed_cycles}` |
| `timestamp` | `str` | `""` | ISO 8601 last-update timestamp |
| `retry_count` | `int` | `0` | Kernel mismatch retry counter |
| `workload_progress` | `WorkloadProgress` | `WorkloadProgress()` | Step-level progress for crash recovery |

---

## Dataclasses — Result Model

### `StepResult`

Result of executing a single step.

| Field | Type | Default | Description |
|---|---|---|---|
| `step_id` | `str` | *(required)* | Step identifier |
| `label` | `str` | *(required)* | Step label |
| `step_type` | `StepType` | *(required)* | Phase this step belonged to |
| `exit_code` | `int` | *(required)* | Process exit code (`-1` if timed out or exception) |
| `duration_sec` | `float` | *(required)* | Wall-clock duration in seconds |
| `stdout_path` | `str` | *(required)* | Path to captured stdout log |
| `stderr_path` | `str` | *(required)* | Path to captured stderr log |
| `status` | `RunStatus` | *(required)* | `COMPLETED`, `FAILED`, or `TIMEOUT` |
| `error_message` | `str` | `""` | Error description when status is not COMPLETED |

### `IterationResult`

Result of a single iteration (all run_steps executed once).

| Field | Type | Default | Description |
|---|---|---|---|
| `index` | `int` | *(required)* | 1-indexed iteration number (warmup + workload combined) |
| `step_type` | `StepType` | *(required)* | `WARMUP` or `WORKLOAD` |
| `steps` | `list[StepResult]` | `[]` | Individual step results |
| `duration_sec` | `float` | `0.0` | Total iteration wall-clock time |
| `metrics` | `dict[str, float]` | `{}` | Extracted metric name → value |

### `RunResult`

Result of a complete run (one workload on one kernel).

| Field | Type | Default | Description |
|---|---|---|---|
| `kernel` | `str` | *(required)* | `uname -r` release string |
| `kernel_label` | `str` | *(required)* | Kernel label (from campaign config or release string) |
| `workload` | `str` | *(required)* | Workload name (from `spec.name`) |
| `timestamp` | `str` | *(required)* | ISO 8601 run start timestamp |
| `duration_sec` | `float` | *(required)* | Total wall-clock time |
| `status` | `RunStatus` | *(required)* | Overall run status |
| `iterations` | `list[IterationResult]` | `[]` | All iterations (warmup then workload) |
| `environment` | `dict[str, object]` | `{}` | Machine info: kernel_release, hostname, machine, cpu_model, memory_gb, disk, cgroup_version, cgroup |
| `params` | `dict[str, object]` | `{}` | Resolved parameter values used for this run |
| `error_message` | `str` | `""` | Error description when status is not COMPLETED |

---

## Internal Module APIs

### `kmtf.spec`

#### `load_spec(path: str) -> Spec`

Load and validate a workload spec YAML file.

- **Parameters**: `path` — filesystem path to a `.yaml` spec file.
- **Returns**: Fully validated `Spec` object.
- **Raises**: `SpecError` on any parse or validation failure. Error messages include the
  precise field path (e.g. `"metrics[0].pattern: required field missing (metric 'fillseq_ops')"`).

#### `resolve_params(spec: Spec) -> dict[str, object]`

Flatten `spec.params` into a `{name: default_value}` dict. Values are taken from the spec
as-is — no type conversion is performed.

- **Parameters**: `spec` — a parsed `Spec`.
- **Returns**: Flat parameter dictionary. Empty dict if spec has no params.

#### `substitute_params(template: str, params: dict[str, object]) -> str`

Replace `{param_name}` placeholders in a template string with values from `params`.

- **Parameters**:
  - `template` — string with `{name}` placeholders.
  - `params` — dictionary of parameter name → value.
- **Returns**: Substituted string.
- **Raises**: `SpecError` if a placeholder references a key not in `params`.

**Internal**: Uses `_SafeFormatter(string.Formatter)` which overrides `get_field` to raise
`SpecError` instead of `KeyError` on unknown fields.

---

### `kmtf.config`

#### `load_campaign(path: str) -> CampaignConfig`

Load and validate a campaign YAML configuration file (`kernels.yaml`).

- **Parameters**: `path` — filesystem path.
- **Returns**: Validated `CampaignConfig`.
- **Raises**: `ConfigError` on any parse or validation failure.
- **Validation**: Checks kernels list is non-empty, labels are unique, `campaign.order`
  references existing labels, `cycles >= 1`.

#### `load_state(path: str = DEFAULT_STATE_PATH) -> CampaignState | None`

Load campaign state from a JSON file.

- **Parameters**: `path` — filesystem path (default: `/var/lib/kmtf/state.json`).
- **Returns**: `CampaignState` if the file exists and is valid; `None` if the file does not
  exist (first boot).
- **Raises**: `ConfigError` if the file exists but is corrupt (invalid JSON, missing keys,
  wrong types).
- **Backward-compat**: Handles older state files missing `retry_count` by defaulting it to 0.

#### `save_state(state: CampaignState, path: str = DEFAULT_STATE_PATH) -> None`

Atomically persist campaign state to a JSON file.

- **Parameters**:
  - `state` — `CampaignState` to persist.
  - `path` — filesystem path (default: `/var/lib/kmtf/state.json`).
- **Algorithm**: Creates parent directories, writes to `path.tmp`, `fsync`s, renames.
  Crash-safe: a partial write never corrupts the real file.
- **Raises**: `OSError` if the filesystem is unwritable.

---

### `kmtf.cgroup`

#### `detect_version() -> CgroupVersion`

Detect the active cgroup version.

- **Returns**: `CgroupVersion.V2` if `/sys/fs/cgroup/cgroup.controllers` exists;
  `CgroupVersion.V1` if `/sys/fs/cgroup/memory/` exists;
  `CgroupVersion.NONE` otherwise.

#### `create(cgroup_def: CgroupDef | None = None) -> CgroupVersion`

Create the KMTF cgroup directory and apply resource limits.

- **Parameters**: `cgroup_def` — optional limits from the spec. When `None`, only the
  directory is created.
- **Returns**: The detected `CgroupVersion`. Returns `NONE` if cgroups are unavailable or
  the directory cannot be created (permission error).
- **Behaviour**:
  - V2: writes to `memory.max` and `memory.high`.
  - V1: writes to `memory.limit_in_bytes` (for `memory_max`); `memory_high` is logged and ignored.
  - Idempotent — safe to call multiple times across reboots.
  - Non-fatal: all errors are logged as warnings; no exceptions propagate.

#### `enter(ver: CgroupVersion) -> None`

Move the current process (and future children) into the KMTF cgroup.

- **Parameters**: `ver` — version from `detect_version()` or `create()`.
- **No-op** when `ver == CgroupVersion.NONE`.
- **Non-fatal**: write failures are logged as warnings.

#### `leave(ver: CgroupVersion) -> None`

Move the current process back to the root cgroup.

- **Parameters**: `ver` — version from `detect_version()` or `create()`.
- **No-op** when `ver == CgroupVersion.NONE`.
- **Non-fatal**: write failures are logged as warnings.

#### `destroy(ver: CgroupVersion) -> None`

Remove the KMTF cgroup directory.

- **Parameters**: `ver` — version from `detect_version()` or `create()`.
- **No-op** when `ver == CgroupVersion.NONE`.
- **Non-fatal**: `FileNotFoundError` (already removed) and `OSError` (directory not empty)
  are caught and logged.

---

### `kmtf.runner`

#### `execute_step(step: StepDef, params: dict[str, object], timeout: int, log_dir: str) -> StepResult`

Execute a single step as a subprocess and capture its output.

- **Parameters**:
  - `step` — step definition (command, timeout override).
  - `params` — resolved parameter dict for template substitution.
  - `timeout` — global timeout seconds (used when `step.timeout` is `None`).
  - `log_dir` — directory for stdout/stderr log files (`{log_dir}/{step.id}.stdout`).
- **Returns**: `StepResult` with `step_type` set to `StepType.WORKLOAD` (caller must override
  for correct phase).
- **Behaviour**:
  - Substitutes `{params}` into the command string.
  - Executes via `subprocess.run(cmd, shell=True, ...)` with file-redirected stdout/stderr.
  - Times execution with `time.perf_counter()`.
  - On timeout: `status = TIMEOUT`, `exit_code = -1`.
  - On exception: `status = FAILED`, `exit_code = -1`.

#### `extract_metrics(stdout_path: str, metric_defs: list[MetricDef]) -> dict[str, float | None | list[float]]`

Extract and aggregate metric values from a step's stdout log.

- **Parameters**:
  - `stdout_path` — path to the stdout log file.
  - `metric_defs` — list of metric definitions to extract.
- **Returns**: `{metric_name: value}`. Value is `None` when no matches found or all
  conversions failed. Value is `list[float]` when aggregation is `"all"`.
- **Algorithm**: See [Key Algorithms](architecture.md#metric-extraction) in architecture docs.

#### `run_workload(spec: Spec, kernel_label: str, result_dir: str, cgroup_ver: CgroupVersion = CgroupVersion.NONE, state: CampaignState | None = None, state_path: str | None = None) -> RunResult`

Execute a full workload run: prepare → warmup iterations → workload iterations → teardown.

- **Parameters**:
  - `spec` — parsed workload spec.
  - `kernel_label` — label for the current kernel.
  - `result_dir` — base directory for logs and results.
  - `cgroup_ver` — cgroup version (for environment collection).
  - `state` — campaign state for progress persistence (campaign mode only).
  - `state_path` — path to state.json for progress persistence (campaign mode only).
- **Returns**: `RunResult` with all iteration data, metrics, and environment info (including `cgroup_version` and `cgroup` details).
- **Behaviour**:
  - Prepare steps execute serially; any failure aborts the run.
  - Warmup iterations execute `spec.run_steps` `spec.warmup_iterations` times; metrics
    extracted but not used for statistics.
  - Workload iterations execute `spec.run_steps` `spec.iterations` times; metrics extracted
    for reporting.
  - Teardown steps execute serially; failures are warnings.
  - Environment info (`uname`, CPU model, memory, disk, cgroup_version, cgroup) is collected after teardown.
  - Iteration numbering: warmup starts at 1, workload continues from `warmup_iterations + 1`.
  - When `state` and `state_path` are provided, step-level progress is persisted after
    each step execution for crash recovery (NFR-2).

---

### `kmtf.store`

#### `insert(result: RunResult, db_path: str = DEFAULT_DB_PATH, disk_dir: str | None = None) -> int`

Persist a `RunResult` to SQLite and optionally to disk as JSON.

- **Parameters**:
  - `result` — completed `RunResult`.
  - `db_path` — SQLite database path (default: `/var/lib/kmtf/results.db`).
  - `disk_dir` — if provided, writes `{disk_dir}/{kernel_label}/{workload}/{timestamp}/result.json`.
- **Returns**: Auto-incremented row ID.
- **Behaviour**: Serialises the full result as JSON in `result_json` column. Top-level fields
  are duplicated in separate columns for SQL queryability.

#### `query(kernel: str | None = None, workload: str | None = None, since: str | None = None, until: str | None = None, db_path: str = DEFAULT_DB_PATH) -> list[RunResult]`

Query stored results with optional filters.

- **Parameters**: All filters are optional. `since`/`until` are ISO 8601 strings.
- **Returns**: Results ordered by timestamp descending. Empty list if no matches.

#### `get_all_kernels(db_path: str = DEFAULT_DB_PATH) -> list[str]`

Return distinct kernel labels in the database, sorted alphabetically.

#### `get_all_workloads(db_path: str = DEFAULT_DB_PATH) -> list[str]`

Return distinct workload names in the database, sorted alphabetically.

#### `aggregate(workload: str, metric: str, db_path: str = DEFAULT_DB_PATH) -> dict[str, tuple[float, float]]`

Aggregate a single metric across kernels for a given workload.

- **Parameters**:
  - `workload` — workload name to filter.
  - `metric` — metric name to extract from each iteration.
- **Returns**: `{kernel_label: (mean, stddev)}`. Only completed runs and `WORKLOAD`-type
  iterations are included. Single data point → `stddev = 0.0`.

---

### `kmtf.report`

#### `generate_report(store_path: str = DEFAULT_DB_PATH, baseline_label: str = "", fmt: str = "table", output: str | None = None, workload: str | None = None) -> None`

Generate a comparison report across all kernels.

- **Parameters**:
  - `store_path` — SQLite database path.
  - `baseline_label` — kernel label to use as baseline for percentage comparisons. Required.
  - `fmt` — `"table"` (rich terminal), `"json"`, or `"html"`.
  - `output` — file path to write to; prints to stdout when `None`.
  - `workload` — filter results to a single workload name. `None` includes all workloads.
- **Raises**:
  - `ValueError` if `baseline_label` is empty or `fmt` is invalid.
  - `ValueError` if `baseline_label` is not found in results.
  - `FileNotFoundError` if `store_path` does not exist.

**Output formats**:

- **table**: Rich terminal table with workload/metric rows, mean±stddev per kernel, and
  percentage change vs baseline.
- **json**: Array of `{workload, metric, baseline: {label, mean, stddev}, kernels: [{label, mean, stddev, change_pct}]}` objects.
- **html**: Self-contained HTML document with tables and CSS bar charts. Green bars for
  improvement, red for regression, blue for baseline. No external dependencies.

---

### `kmtf.campaign`

#### `run_campaign(config: CampaignConfig, specs: list[Spec], state_path: str = "/var/lib/kmtf/state.json", result_base: str = "/var/lib/kmtf/results") -> None`

Execute one tick of the campaign state machine. Designed to be called once per boot.

- **Parameters**:
  - `config` — parsed campaign configuration.
  - `specs` — list of workload specs to run on each kernel.
  - `state_path` — JSON state file for crash-safe persistence.
  - `result_base` — base directory for per-run result artifacts.
- **Behaviour**: See [Campaign Flow](architecture.md#campaign-flow) in architecture docs.
- **Raises**: `CampaignError` on fatal errors (kernel mismatch after retry, grub failure,
  corrupt state).

#### `grub_set_default(kernel_path: str) -> None`

Set the default boot kernel via `grubby --set-default`.

- **Parameters**: `kernel_path` — absolute path to kernel image (e.g. `/boot/vmlinuz-…`).
- **Raises**: `CampaignError` if `grubby` exits non-zero or is not on PATH.

#### `install_systemd_unit(exec_path: str = "/usr/local/bin/kmtf", config_path: str = "/etc/kmtf/kernels.yaml", specs_dir: str = "/etc/kmtf/specs") -> None`

Install and enable the `kmtf-controller.service` systemd oneshot unit.

- **Parameters**:
  - `exec_path` — path to the `kmtf` CLI binary.
  - `config_path` — path to `kernels.yaml`.
  - `specs_dir` — directory containing workload spec YAML files.
- **Behaviour**: Writes the unit file to `/etc/systemd/system/`, runs `daemon-reload` and
  `enable`. The unit starts on every boot and triggers `run_campaign`.
- **Raises**: `CampaignError` if `systemctl` commands fail.

---

## CLI Contract

### Exit Codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | Spec or config error, general KMTF error, or no spec files found |
| `2` | Fatal campaign error (grub failure, kernel mismatch) |
| `130` | Interrupted by SIGINT (Ctrl+C) |

### stdout / stderr

- **stdout**: Human-readable output — run summaries, report tables, status displays.
  Machine-readable JSON reports go to stdout unless `--output` is specified.
- **stderr**: Error messages, log output (at configured level).

### Logging

Format: `%(asctime)s [%(levelname)s] %(message)s`

| Flag | Level | Usage |
|---|---|---|
| (default) | `INFO` | Run start/end, cgroup operations, major state transitions |
| `-v` / `--verbose` | `DEBUG` | Every step command, metric extraction details, all cgroup writes |

Every module acquires its logger via `logging.getLogger(__name__)`. The CLI configures the
root handler in `main()` before dispatching to subcommand handlers.
