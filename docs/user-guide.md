# KMTF User Guide

## Table of Contents

- [Installation](#installation)
- [Quick Start](#quick-start)
- [Spec File Reference](#spec-file-reference)
- [Metric Patterns](#metric-patterns)
- [CLI Reference](#cli-reference)
- [Campaign Mode](#campaign-mode)
- [Report Guide](#report-guide)
- [Troubleshooting](#troubleshooting)

---

## Installation

### From source

```bash
git clone <repo-url> kmtf
cd kmtf
pip install .
```

After installation, the `kmtf` command is available on your PATH.

### Requirements

| Requirement | Why |
|---|---|
| Python 3.10+ | Language runtime |
| Linux | cgroup, grub, and `/proc` access |
| Root privileges | cgroup management (`/sys/fs/cgroup/…`), `grubby`, `reboot` |
| `grubby` | Campaign mode kernel switching |

The Python dependencies (`pyyaml`, `rich`) are installed automatically via pip.

### Development install

```bash
pip install -e ".[dev]"
```

This adds `mypy`, `ruff`, and `pytest` for development work.

---

## Quick Start

### 1. Create a spec

Write a minimal workload spec to `specs/hello.yaml`:

```yaml
name: hello
description: My first benchmark
version: 1

run:
  iterations: 3
  steps:
    - id: count
      run: echo "1 2 3"

metrics:
  - name: numbers
    step: count
    pattern: '(\d)'
    aggregation: all
```

### 2. Run it

```bash
kmtf run --spec specs/hello.yaml
```

Expected output:

```
Workload:  hello
Kernel:    6.6.0-fc43 (6.6.0-71.fc43.aarch64)
Status:    completed
Duration:  2.3s
Iterations: 3/3

Metrics:
  numbers: 2.00  (mean of 3)
```

### 3. Where results go

Results are stored in `./results/<workload>/<timestamp>/` (campaign mode adds a kernel label level: `./results/<kernel_label>/<workload>/<timestamp>/`):

```
results/hello/20260613T120000/
├── logs/
│   ├── count.stdout
│   └── count.stderr
└── result.json
```

- **`logs/`** — stdout and stderr for every step executed
- **`result.json`** — full `RunResult` including metrics, environment info (`kernel_release`, `hostname`, `cpu_model`, `memory_gb`, `cgroup_version`, `cgroup`), and timing

### 4. Generate a report

After running a workload on multiple kernels, compare them:

```bash
kmtf report --baseline linux-6.1.0 --format table
```

---

## Spec File Reference

A KMTF spec file is a YAML document that defines **what** to run, **how** to measure it, and **under what constraints**.

### Top-level fields

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `name` | string | yes | — | Workload name (used in reports and filenames) |
| `description` | string | yes | — | Human-readable description |
| `version` | int | yes | — | Spec format version (must be `1`) |
| `params` | map | no | `{}` | Parameter definitions with defaults |
| `cgroup` | map | no | — | Cgroup constraints (memory limits) |
| `prepare` | list of steps | no | `[]` | Steps executed once before all iterations |
| `run` | map | yes | — | Iteration configuration and workload steps |
| `teardown` | list of steps | no | `[]` | Steps executed once after all iterations |
| `metrics` | list | no | `[]` | Metric extraction definitions |
| `timeout` | int | no | `600` | Global step timeout in seconds |

### `params`

Parameters let you write reusable specs. Define them in `params` and reference them with `{param_name}` in step commands.

Each parameter:

| Field | Type | Required | Description |
|---|---|---|---|
| `type` | string | yes | Value type: `int`, `float`, `path`, or `str` |
| `default` | any | yes | Default value (type must match `type`) |
| `description` | string | no | Human-readable description |

Example:

```yaml
params:
  num_rows:
    type: int
    default: 1000000
    description: "Number of key-value pairs"
  db_path:
    type: path
    default: /mnt/bench/leveldb
```

Parameter substitution uses `{param_name}` syntax in any step's `run` field:

```yaml
run:
  steps:
    - id: fill
      run: db_bench --num={num_rows} --db={db_path}
```

Unknown parameters in a template raise a `SpecError` at execution time — there are no silent fallbacks.

### Steps

A step is a shell command with metadata. Every step across `prepare`, `run.steps`, and `teardown` must have a unique `id`.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes | Unique step identifier |
| `run` | string | yes | Shell command (supports `{param}` substitution) |
| `label` | string | no | Human-readable label for reports |
| `timeout` | int | no | Per-step timeout in seconds (overrides global) |

Multi-line commands use YAML literal block scalar:

```yaml
- id: build
  run: |
    git clone --depth=1 https://github.com/google/leveldb /tmp/leveldb-build
    cd /tmp/leveldb-build && mkdir -p build && cd build
    cmake -DCMAKE_BUILD_TYPE=Release .. && make -j$(nproc) db_bench
```

### `run` section

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `iterations` | int | no | `1` | Number of measurement iterations |
| `warmup_iterations` | int | no | `0` | Warmup iterations (metrics discarded) |
| `steps` | list of steps | yes | — | Workload steps executed per iteration |

Warmup iterations execute the same steps but their metrics are logged separately and excluded from reports and aggregation. Each iteration executes steps serially; a step failure skips remaining steps in that iteration.

### `cgroup`

| Field | Type | Required | Description |
|---|---|---|---|
| `memory.max` | string | no | Hard memory limit (e.g. `"4G"`, `"512M"`) |
| `memory.high` | string | no | Soft memory throttle (cgroup v2 only) |

Supported suffixes: `G` (gibibytes), `M` (mebibytes), `K` (kibibytes). Bare numbers are treated as bytes.

Example:

```yaml
cgroup:
  memory:
    max: 4G
```

On cgroup v1, `memory.high` is silently ignored. If cgroups are unavailable, KMTF logs a warning and continues without isolation.

### `metrics`

Each metric definition tells KMTF how to extract a numeric value from a step's stdout.

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `name` | string | yes | — | Metric name (used in reports) |
| `step` | string | yes | — | Step `id` whose stdout to search |
| `pattern` | string | conditional | — | Python regex. Required if `parser` is not set. |
| `parser` | string | conditional | — | Path to `.py` parser file. Required if `pattern` is not set. Mutually exclusive with `pattern`. |
| `group` | int | no | `1` | Capture group number, 1-indexed (regex only) |
| `transform` | string | no | — | Python expression to transform the value |
| `unit` | string | no | `""` | Unit label for reports |
| `aggregation` | string | no | `"first"` | How to combine multiple matches (regex only) |

Aggregation modes:

| Mode | Behavior |
|---|---|
| `first` | Use the first match (default) |
| `last` | Use the last match |
| `mean` | Arithmetic mean of all matches |
| `median` | Median of all matches |
| `all` | Return all matches as a list |

### `prepare` and `teardown`

- **prepare** — runs before any iteration. A failed prepare step aborts the entire run, but teardown still executes.
- **teardown** — runs after all iterations complete (or after a failure). Failures are logged as warnings but do not affect the run result.

### Full annotated example

This is `specs/leveldb.yaml` — a complete spec with all features:

```yaml
name: leveldb
description: LevelDB sequential write + random read benchmark
version: 1

# Reusable parameters
params:
  num_rows:
    type: int
    default: 1000000
    description: "Number of key-value pairs"
  db_path:
    type: path
    default: /mnt/bench/leveldb

# Memory isolation
cgroup:
  memory:
    max: 4G

# One-time setup: mount tmpfs (db_bench must be pre-installed)
prepare:
  - id: mount-tmpfs
    run: mount -t tmpfs -o size=8G tmpfs {db_path}

# Benchmark execution
run:
  iterations: 3
  warmup_iterations: 1
  steps:
    - id: fillseq
      run: db_bench --benchmarks=fillseq --num={num_rows} --db={db_path}
      label: "Sequential fill"
      timeout: 300
    - id: readrandom
      run: db_bench --benchmarks=readrandom --num={num_rows} --db={db_path} --use_existing_db=1
      label: "Random read"
      timeout: 300

# Metric extraction
metrics:
  - name: fillseq_ops_per_sec
    step: fillseq
    pattern: '(\d+\.?\d*) micros/op'
    group: 1
    transform: "1 / value * 1_000_000"
    unit: ops/sec

  - name: readrandom_p99_us
    step: readrandom
    pattern: 'Percentiles:.*P99: (\d+\.?\d*)'
    group: 1
    unit: us

# Cleanup
teardown:
  - id: cleanup
    run: |
      umount {db_path} 2>/dev/null || true
      rm -rf /tmp/leveldb-build

# Global timeout
timeout: 1200
```

---

## Metric Patterns

### Regex syntax

Metrics use Python's `re` module (PCRE-like). The pattern must contain at least one capture group `(…)`.

```yaml
# Capture the first number on a line
pattern: '(\d+\.?\d*)'

# Capture a labelled value
pattern: 'throughput: (\d+) ops/sec'
```

### Capture groups

The `group` field selects which capture group to use (1-indexed). Defaults to `group: 1`.

```yaml
# A pattern with two groups — select the second
pattern: 'fillseq.*: (\d+\.\d) micros/op; (\d+\.\d) MB/s'
group: 2   # extract the MB/s value
```

If a pattern has no groups, the entire match is used as the value (`group` is ignored).

### Data transforms

The `transform` field is a Python expression where `value` is set to the extracted float. Available functions:

| Function | Description |
|---|---|
| `abs(x)` | Absolute value |
| `round(x)` | Round to integer |
| `min(x, y)` | Minimum of two values |
| `max(x, y)` | Maximum of two values |

Example — convert micros/op to ops/sec:

```yaml
transform: "1 / value * 1_000_000"
```

Transforms use a restricted namespace (no `__builtins__`). If the expression raises an error, the untransformed value is kept and a warning is logged.

### Aggregation

When a pattern matches multiple times in a step's output, `aggregation` controls how the matches are combined into a single metric value.

| Mode | Use case |
|---|---|
| `first` | Single-value benchmarks (the first result is the final result) |
| `last` | Benchmarks where the last iteration is authoritative |
| `mean` | Benchmarks that sample multiple times and need the average |
| `median` | Latency benchmarks that need P50 |
| `all` | Cases requiring per-sample custom analysis |

---

## CLI Reference

### `kmtf run`

Run a single workload on the currently booted kernel.

```
kmtf run --spec <path> [--result-dir <path>]
```

| Option | Required | Default | Description |
|---|---|---|---|
| `--spec` | yes | — | Path to a workload spec YAML |
| `--result-dir` | no | `./results` | Output directory for logs and results |

Execution flow:

1. Parse and validate the spec
2. Create a cgroup (if configured) and enter it
3. Execute prepare steps (serially)
4. Run warmup iterations (steps executed serially per iteration)
5. Run workload iterations (steps executed serially per iteration)
6. Extract metrics from workload iterations' stdout
7. Execute teardown steps (serially)
8. Leave and destroy the cgroup
9. Persist results to SQLite and disk
10. Print a summary to stdout

Exit codes: `0` for success, `1` for spec/config errors, `130` for interruption.

### `kmtf campaign`

Start a multi-kernel benchmarking campaign.

```
kmtf campaign --config <path> [--specs-dir <path>] [--spec <path>...]
```

| Option | Required | Default | Description |
|---|---|---|---|
| `--config` | yes | — | Path to `kernels.yaml` |
| `--specs-dir` | no | `./specs` | Directory containing spec YAML files |
| `--spec` | no | — | Path to a single spec file (may be given multiple times; combines with `--specs-dir`) |

On first run, it installs a systemd oneshot unit (`kmtf-controller.service`) and begins cycling through the first kernel in the rotation. See [Campaign Mode](#campaign-mode).

### `kmtf report`

Generate a comparison report across kernels.

```
kmtf report --baseline <label> [--format table|json|html] [--output <path>] [--db <path>] [--workload <name>]
```

| Option | Required | Default | Description |
|---|---|---|---|
| `--baseline` | yes | — | Kernel label to use as baseline |
| `--format` | no | `table` | Output format: `table`, `json`, or `html` |
| `--output` | no | stdout | Write the report to a file instead of stdout |
| `--db` | no | `/var/lib/kmtf/results.db` | SQLite database path |
| `--workload` | no | all | Filter by workload name |

See [Report Guide](#report-guide) for output examples.

### `kmtf query`

Query historical results stored in the SQLite database.

```
kmtf query [--kernel <label>] [--workload <name>] [--since <iso>] [--until <iso>] [--aggregate <workload/metric>] [--list-kernels] [--list-workloads] [--db <path>]
```

| Option | Required | Default | Description |
|---|---|---|---|
| `--kernel` | no | — | Filter by kernel label (exact match) |
| `--workload` | no | — | Filter by workload name (exact match) |
| `--since` | no | — | ISO 8601 timestamp lower bound (inclusive) |
| `--until` | no | — | ISO 8601 timestamp upper bound (inclusive) |
| `--aggregate` | no | — | Aggregate stats: `<workload>/<metric>` format |
| `--list-kernels` | no | — | List all distinct kernel labels in the database |
| `--list-workloads` | no | — | List all distinct workload names in the database |
| `--db` | no | `/var/lib/kmtf/results.db` | SQLite database path |

**List mode**: `kmtf query --list-kernels` or `kmtf query --list-workloads` prints one entry per line.

**Aggregate mode**: `kmtf query --aggregate leveldb/fillseq_ops_per_sec` shows mean and stddev per kernel.

**Query mode**: with optional filters, prints matching runs including timestamp, kernel, workload, duration, and status.

### `kmtf status`

Show current campaign progress.

```
kmtf status
```

Displays:

- Campaign config file path
- Current cycle and total cycles
- Per-kernel completion: how many cycles each kernel has completed
- The next kernel in the rotation
- Last update timestamp

If there is no active campaign (no `state.json`), it prints "No active campaign.".

### `kmtf cancel`

Cancel a running campaign.

```
kmtf cancel
```

Execution flow:

1. Deletes `/var/lib/kmtf/state.json`
2. Removes the campaign completion sentinel file (if present)
3. Disables and stops the `kmtf-controller` systemd unit
4. Prints "No active campaign to cancel." if there is no active campaign

---

## Campaign Mode

Campaign mode automates benchmarking across multiple kernels. It sequentially reboots the machine into each kernel, runs all workloads on each kernel, collects results, and repeats for the configured number of cycles.

### `kernels.yaml` format

```yaml
kernels:
  - name: 6.1.0-300.fc40.aarch64
    label: baseline
    kernel_path: /boot/vmlinuz-6.1.0-300.fc40.aarch64
  - name: 6.6.0-101.fc40.aarch64
    label: new-kernel
    kernel_path: /boot/vmlinuz-6.6.0-101.fc40.aarch64
  - name: 6.6.0-101.fc40.aarch64+
    label: memreclaim
    kernel_path: /boot/vmlinuz-6.6.0-101.fc40.aarch64+

campaign:
  order:
    - baseline
    - new-kernel
    - memreclaim
  cycles: 3
```

| Field | Required | Description |
|---|---|---|
| `kernels[].name` | yes | Kernel release string (matches `uname -r`) |
| `kernels[].label` | yes | Short name used in reports (must be unique) |
| `kernels[].kernel_path` | yes | Absolute path to kernel image (e.g. `/boot/vmlinuz-…`), passed to `grubby --set-default` |
| `campaign.order` | yes | List of kernel labels defining the rotation order |
| `campaign.cycles` | yes (≥ 1) | Number of full rotations |

### Campaign lifecycle

KMTF uses a systemd oneshot unit that runs on every boot. The state machine is:

```
boot → [controller runs] → run all workloads on current kernel → advance state
                                                                       │
                                        ┌──────────────────────────────┘
                                        ▼
                              all cycles complete?
                              ├── yes → write sentinel, disable unit, done
                              └── no → grubby --set-default next kernel → reboot
```

### State persistence

Campaign state is stored in `/var/lib/kmtf/state.json`:

```json
{
  "campaign_file": "/home/user/kernels.yaml",
  "cycle": 2,
  "kernel_index": 1,
  "completed_kernels": {
    "baseline": 2,
    "new-kernel": 1,
    "memreclaim": 1
  },
  "timestamp": "2026-06-13T12:00:00",
  "retry_count": 0
}
```

The state file is written atomically (temp file → `fsync` → `rename`) to survive power loss.

When all kernels have met their cycle targets, KMTF writes a sentinel file at `/var/lib/kmtf/campaign_complete`, disables the systemd unit, and exits without rebooting.

### Systemd integration

The controller unit is installed at `/etc/systemd/system/kmtf-controller.service`:

```ini
[Unit]
Description=KMTF Controller — kernel benchmark runner
After=multi-user.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/kmtf campaign --config <config> --specs-dir <specs-dir>
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

Use `journalctl -u kmtf-controller` to view controller logs.

### Kernel verification

On every boot, KMTF verifies that `uname -r` matches the expected kernel name. If not:

- **First mismatch**: logs an error and retries via `grubby --set-default` + reboot (incrementing `retry_count`)
- **Second mismatch**: raises a fatal `CampaignError` and exits (the campaign needs manual intervention)

---

## Report Guide

### Table format (terminal)

The default format uses `rich` to render a rich terminal table:

```
┌──────────┬──────────────────────┬─────────────────┬──────────────────┬─────────────────────┐
│ Workload │ Metric               │ baseline (6.1.0) │ new-kernel (6.6.0)│ memreclaim (6.6.0+) │
├──────────┼──────────────────────┼─────────────────┼──────────────────┼─────────────────────┤
│ leveldb  │ fillseq_ops_per_sec  │  85623.4 ± 1234.5│  91234.1 ± 987.6 │  84567.8 ± 2345.1   │
│          │                      │      (baseline)  │            +6.6% │              -1.2%   │
│ leveldb  │ readrandom_p99_us    │    342.1 ± 12.3  │    298.7 ± 8.9   │    355.2 ± 15.1     │
│          │                      │      (baseline)  │          -12.7%  │              +3.8%   │
└──────────┴──────────────────────┴─────────────────┴──────────────────┴─────────────────────┘
```

- Baseline kernel shows `(baseline)` instead of a percentage
- Non-baseline kernels show percentage change relative to baseline
- Each cell shows `mean ± stddev` with optional **coefficient of variation (CV%)**
- **Outliers** (values deviating > 2σ from the mean) are flagged in JSON and HTML reports

### JSON format

Machine-readable output. Each workload/metric combination is one object:

```json
[
  {
    "workload": "leveldb",
    "metric": "fillseq_ops_per_sec",
    "unit": "ops/sec",
    "baseline": {
      "label": "baseline",
      "mean": 85623.4,
      "stddev": 1234.5,
      "cv": 1.442,
      "outlier_count": 0
    },
    "kernels": [
      {
        "label": "new-kernel",
        "mean": 91234.1,
        "stddev": 987.6,
        "cv": 1.082,
        "outlier_count": 0,
        "change_pct": 6.6
      }
    ]
  }
]
```

### HTML format

Self-contained single-file HTML with inline CSS. No external dependencies — open directly in a browser.

Structure:

- **Header**: Campaign overview — machine info, kernel list, total run count
- **Tables**: One table per workload, with columns for Kernel, Mean ± StdDev, **CV**, **Outliers**, and change vs baseline
- **Bar charts**: Pure CSS horizontal bar charts showing performance relative to baseline. Baseline is always 100% width; other kernels scale proportionally. Green bars = improvement, red bars = regression.

Generate with:

```bash
kmtf report --baseline baseline --format html --output report.html
```

### Interpreting results

- **Mean**: The average of all metric values across all iterations. With 3 iterations and `first` aggregation, that's the mean of 3 values.
- **StdDev**: Sample standard deviation. With only 1 data point, stddev is `0.0`.
- **CV (Coefficient of Variation)**: `(stddev / mean) * 100%`, shown when there are at least 2 data points. Lower CV means more consistent results.
- **Outliers**: Values more than 2 standard deviations (2σ) from the mean. Counted and flagged in JSON and HTML reports.
- **Percentage change**: Calculated as `(kernel mean - baseline mean) / baseline mean * 100`. Positive = improvement (higher is better), negative = regression. KMTF does not assume direction — it's up to you to judge whether a change is good or bad for a given metric.
- **Missing data**: If a kernel has no completed runs for a workload, the cell is empty.

---

## Troubleshooting

### "/sys/fs/cgroup permission denied"

```
Error: [Errno 13] Permission denied: '/sys/fs/cgroup/kmtf/'
```

KMTF requires root privileges to create and manage cgroups. Run with `sudo`:

```bash
sudo kmtf run --spec specs/leveldb.yaml
```

If cgroups are entirely unavailable (in an unprivileged container), KMTF logs a warning and continues without isolation. Metrics are still collected.

### "grubby: command not found"

Campaign mode requires the `grubby` command (part of the `grubby` package):

```bash
# Fedora/RHEL
dnf install grubby

# Debian/Ubuntu
apt install grubby
```

### Spec validation errors

All spec errors include the path of the field that failed. Common problems:

| Error | Fix |
|---|---|
| `metrics[0].step 'fillseq' not found in run.steps` | The `step` field must match an `id` in `run.steps` |
| `version: expected int, got str` | `version: 1` (not `version: "1"`) |
| `Duplicate step id 'cleanup'` | Each step `id` must be unique across prepare, run.steps, and teardown |
| `params.num_rows: unknown type 'bool'` | Valid types are `int`, `float`, `path`, `str` |
| `Missing required key 'run'` | The `run` section is mandatory |

### Timeout handling

Steps use `step.timeout` first (if set), otherwise `spec.timeout` (default 600 seconds). When a step times out:

- The step is marked `TIMEOUT`
- Remaining steps in the current iteration are skipped
- Teardown always runs (regardless of timeout)

Increase the global timeout for long-running workloads:

```yaml
timeout: 3600  # 1 hour
```

Set per-step timeouts for steps that might hang:

```yaml
steps:
  - id: risky-bench
    run: ./might-hang.sh
    timeout: 60  # killed after 60 seconds
```

### Log locations

| Content | Location |
|---|---|
| Per-step stdout | `<result_dir>/<workload>/<timestamp>/logs/<step_id>.stdout` |
| Per-step stderr | `<result_dir>/<workload>/<timestamp>/logs/<step_id>.stderr` |
| Full run result | `<result_dir>/<workload>/<timestamp>/result.json` |
| SQLite database | `<result_dir>/results.db` (default), or `/var/lib/kmtf/results.db` |
| Campaign state | `/var/lib/kmtf/state.json` |
| Campaign sentinel | `/var/lib/kmtf/campaign_complete` |
| Systemd controller logs | `journalctl -u kmtf-controller` |
