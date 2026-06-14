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
| Root privileges | cgroup management (`/sys/fs/cgroup/…`), `grub-set-default`, `reboot` |
| `grub-set-default` | Campaign mode kernel switching |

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

Results are stored in `./results/<kernel>/<workload>/<timestamp>/`:

```
results/6.6.0-fc43/hello/20260613T120000/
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
- id: setup
  run: |
    mount -t tmpfs -o size=8G tmpfs /mnt/bench
    mkdir -p /mnt/bench/data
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
| `parser` | string | conditional | — | Path to `.py` parser file. Required if `pattern` is not set. |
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

Detailed reference at [wiki/Spec-File-Reference](wiki/Spec-File-Reference.md#metrics) and [wiki/Spec-File-Reference](wiki/Spec-File-Reference.md#custom-parser-advanced).

---

## CLI Reference

See [wiki/CLI-Reference](wiki/CLI-Reference.md).

---

## Campaign Mode

See [wiki/Campaign-Mode](wiki/Campaign-Mode.md).

---

## Report Guide

See [wiki/Report-Guide](wiki/Report-Guide.md).

---

## Troubleshooting

| Problem | Check |
|---|---|
| `kmtf: command not found` | `pip install` completed? Is the virtual env active? |
| `SpecError: ... required field missing` | Missing mandatory field in spec YAML |
| `ConfigError: label 'x' not found` | `--baseline` uses kernel label, not name |
| `Metric 'x': no matches` | Regex pattern doesn't match stdout. Check `results/<workload>/<timestamp>/logs/<step>.stdout` |
| `CgroupError` or cgroup warning | Run as root, or ignore if cgroup isolation isn't needed |
| Campaign hangs after reboot | `systemctl status kmtf-controller` — check state.json and kernel verification |
| Systemd controller logs | `journalctl -u kmtf-controller` |
