# Spec File Reference

A KMTF spec file is a YAML document that defines **what** to run, **how** to measure it,
and **under what constraints**.

## Top-Level Fields

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `name` | string | yes | — | Workload name (used in reports, filenames, and the database `workload` column) |
| `description` | string | yes | — | Human-readable description |
| `version` | int | yes | — | Spec format version. Only `1` is supported; any other value raises `SpecError` |
| `params` | map | no | `{}` | Parameter definitions with defaults (see [params](#params)) |
| `cgroup` | map | no | — | Cgroup memory constraints (see [cgroup](#cgroup)) |
| `prepare` | list of steps | no | `[]` | Steps executed once before all iterations |
| `run` | map | yes | — | Iteration config and workload steps (see [run](#run-section)) |
| `teardown` | list of steps | no | `[]` | Steps executed once after all iterations (always runs, even on failure) |
| `metrics` | list | no | `[]` | Metric extraction definitions (see [metrics](#metrics)) |
| `timeout` | int | no | `600` | Global per-step timeout in seconds |

## Params

Parameters let you write reusable specs. Define them in `params` and reference them
using `{param_name}` placeholders in any step's `run` field.

Each parameter definition:

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `type` | string | yes | Value type. Must be one of: `int`, `float`, `path`, `str` |
| `default` | any | yes | Default value. The type label is documentation-only; no runtime type coercion is performed |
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

### Substitution Syntax

Use `{param_name}` in any step's `run` command:

```yaml
run:
  steps:
    - id: fill
      run: db_bench --num={num_rows} --db={db_path}
```

Substitution uses a custom `string.Formatter` subclass. If a template references a parameter
not defined in the spec, a `SpecError` is raised with the exact parameter name — there is no
silent fallback.

## Steps

A step is a shell command with metadata. Every step across `prepare`, `run.steps`, and
`teardown` **must have a unique `id`**. Duplicate ids across phases raise `SpecError`
(e.g. `"prepare step 'build' duplicates id already used in run.steps"`).

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `id` | string | yes | Unique step identifier (referenced by metric `step` field) |
| `run` | string | yes | Shell command executed via `subprocess.run(cmd, shell=True)`. Supports `{param}` substitution |
| `label` | string | no | Human-readable label for reports and log messages |
| `timeout` | int | no | Per-step timeout in seconds. Overrides the global `timeout`. Must be positive |

Multi-line commands use YAML literal block scalar (`|`):

```yaml
- id: build
  run: |
    git clone --depth=1 https://github.com/google/leveldb /tmp/leveldb-build
    cd /tmp/leveldb-build && mkdir -p build && cd build
    cmake -DCMAKE_BUILD_TYPE=Release .. && make -j$(nproc) db_bench
    cp db_bench /usr/local/bin/
```

## Run Section

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `iterations` | int | no | `1` | Number of measured (WORKLOAD) iterations. Must be ≥ 1 |
| `warmup_iterations` | int | no | `0` | Number of warmup iterations. Must be ≥ 0 |
| `steps` | list of steps | yes | — | Workload steps executed in each iteration |

Each iteration runs all `run.steps` serially. A step failure in a given iteration skips the
remaining steps in that iteration, but the next iteration still starts fresh. Warmup iterations
execute the same steps with `StepType.WARMUP`; their metrics are extracted but excluded from
reports and aggregation.

## Cgroup

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `memory.max` | string | no | Hard memory limit for the workload |
| `memory.high` | string | no | Soft memory throttle (only applied on cgroup v2; silently ignored on v1) |

### Suffix Parsing

Memory values support human-readable suffixes:

| Suffix | Multiplier | Example |
|--------|-----------|---------|
| `G` | 1024³ (gibibytes) | `4G` → 4,294,967,296 bytes |
| `M` | 1024² (mebibytes) | `512M` → 536,870,912 bytes |
| `K` | 1024 (kibibytes) | `256K` → 262,144 bytes |
| *(bare)* | 1 (bytes) | `1024` → 1,024 bytes |

The parser strips whitespace, checks the last character for a suffix, and converts via `float()`
before multiplying. Invalid values raise `CgroupError`, which is caught and logged as a warning
— the run continues without the limit.

### v1 vs v2 Behavior

- **cgroup v2**: Both `memory.max` and `memory.high` are written to the unified hierarchy
  at `/sys/fs/cgroup/kmtf/memory.max` and `/sys/fs/cgroup/kmtf/memory.high`.
- **cgroup v1**: `memory.max` is written to `memory.limit_in_bytes` in the legacy memory
  controller at `/sys/fs/cgroup/memory/kmtf/`. `memory.high` is silently ignored since
  v1 has no equivalent interface.
- **No cgroups**: If neither v1 nor v2 is detected, `CgroupVersion.NONE` is returned
  and all cgroup operations become no-ops. If the cgroup directory cannot be created
  (e.g. permission denied), the error is logged as a warning and cgroup isolation is
  disabled for that run.

Example:

```yaml
cgroup:
  memory:
    max: 4G
```

## Metrics

Each metric definition tells KMTF how to extract a numeric value from a step's stdout log.

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `name` | string | yes | — | Metric name (appears in reports) |
| `step` | string | yes | — | Step `id` whose stdout to parse. Must reference a step in `run.steps` (not prepare or teardown) |
| `pattern` | string | conditionally | — | Python regex applied with `re.findall()`. Required if `parser` is not set. Mutually exclusive with `parser`. |
| `parser` | string | conditionally | — | Path to a `.py` file with a `parse(stdout) -> dict` function. Required if `pattern` is not set. Mutually exclusive with `pattern`. |
| `group` | int | no | `1` | 1-indexed capture group to extract from each match (regex only) |
| `transform` | string | no | — | Python expression evaluated with `value` bound to the matched float |
| `unit` | string | no | `""` | Human-readable unit label for reports |
| `aggregation` | string | no | `"first"` | How to combine multiple regex matches into a single value (regex only) |

### Extraction Pipeline

For each metric definition, KMTF:

1. Reads the entire stdout log file for the referenced step.
2. Applies `re.findall(pattern, text)` to get all matches.
3. Extracts the specified capture group from each match. If the pattern has no groups,
   the entire match is used.
4. Converts each extracted string to `float`. Non-convertible values are skipped with a
   warning.
5. Optionally applies the `transform` expression to each value.
6. Aggregates the resulting float values according to `aggregation`.

### Transform Functions

The `transform` field is a Python expression evaluated with `eval()` in a restricted
namespace. The variable `value` holds the current matched float. Available built-in
functions: `abs`, `round`, `min`, `max`. No other builtins are accessible.

Example — convert microseconds/op to ops/sec:

```yaml
transform: "1 / value * 1_000_000"
```

If the transform raises an exception, the original value is kept and a warning is logged.

If no matches are found, or all matches fail to convert, the metric is set to `None`.

### Aggregation Modes

| Mode | Behavior |
|------|----------|
| `first` | Use the first match (default) |
| `last` | Use the last match |
| `mean` | Arithmetic mean of all matches (`statistics.mean`) |
| `median` | Median of all matches (`statistics.median`) |
| `all` | Return all matches as a list of floats |

When `aggregation: all` is used, the metric value is a list of floats rather than a single
float. This is stored verbatim in the `IterationResult.metrics` dict. Reports and the

## Custom Parser (Advanced)

Instead of regex patterns, you can delegate parsing to an external Python script.
This is the right choice when:

- stdout is structured (JSON, CSV, XML) — `json.loads()` is more robust than regex
- multiple metrics depend on the same parse pass (parse once, return dict)
- extraction requires conditional logic or complex calculations

### Spec Syntax

```yaml
metrics:
  - name: bw_4k
    step: write-4k
    parser: parsers/fio_json.py      # ← replaces pattern
    unit: KiB/s
```

`parser` and `pattern` are **mutually exclusive** — specifying both raises `SpecError`.
At least one must be present.

### Parser File Contract

A parser is a plain `.py` file (no `__init__.py` needed, no package structure). It must
define exactly one public function:

```python
def parse(stdout: str) -> dict[str, float]:
    """Extract metrics from a single step's stdout text.

    The returned keys MUST match the metric ``name`` values in the spec file.
    """
```

| Aspect | Rule |
|---|---|
| **Function name** | Must be `parse`. Missing → warning + `None` for all metrics. |
| **Parameter** | One `str` — the complete stdout of one step execution. |
| **Return type** | `dict[str, float]`. Other types → `TypeError` warning. |
| **Key matching** | Each key in the returned dict is looked up by `name` in the spec. Missing keys → `None` for that metric. |
| **Error handling** | Any exception is caught by the framework. The parser's metrics all become `None`, a warning is logged, and the run continues. |
| **File extension** | Must end with `.py`. Anything else → `SpecError`. |
| **Path resolution** | Relative to the current working directory. Absolute paths accepted. |

### Parser Caching and Reuse

- **Same parser, same step**: multiple `MetricDef` entries referencing the same
  `parser` path for the same step → the module is loaded once and `parse()` is
  called once. The returned dict is distributed by `name`.
- **Same parser, different steps**: the module is loaded once (cached by absolute
  path), but `parse()` is called once per step (different stdout each time).

This means a parser can return many keys, and the spec picks which ones to keep
as metrics:

```yaml
# One parser call returns {bw, iops, lat_us, clat_us}
metrics:
  - name: bw_4k
    step: write-4k
    parser: parsers/fio_json.py     # all three metrics share one call
  - name: iops_4k
    step: write-4k
    parser: parsers/fio_json.py
  - name: lat_4k_us
    step: write-4k
    parser: parsers/fio_json.py
```

### Example: fio JSON Parser

`parsers/fio_json.py` — extracts write-path bandwidth, IOPS, and latency from
fio's `--output-format=json` output:

```python
import json

def parse(stdout: str) -> dict[str, float]:
    data = json.loads(stdout)
    job = data["jobs"][0]
    bs = job.get("job options", {}).get("bs", "")
    suffix = f"_{bs}"   # e.g. "_4k", "_1m" → metric names bw_4k, bw_1m

    results: dict[str, float] = {}
    d = job.get("write", {})

    if d.get("bw"):
        results[f"bw{suffix}"] = float(d["bw"])
    if d.get("iops"):
        results[f"iops{suffix}"] = float(d["iops"])

    lat_ns = d.get("lat_ns", {})
    if lat_ns.get("mean"):
        results[f"lat{suffix}_us"] = lat_ns["mean"] / 1000

    return results
```

Key design pattern: the parser derives unique metric names from the fio job's
block size (`bs` option), so `bw_4k`, `bw_64k`, `bw_1m` are all produced by
the same parser file across different steps.

### When to Use Parser vs Regex

| Scenario | Use |
|---|---|
| One simple number per stdout, one regex | `pattern` |
| Structured output (JSON, CSV) | `parser` |
| Multiple metrics from the same parse | `parser` |
| Conditional extraction logic | `parser` |
| Complex unit conversions or arithmetic | `pattern` with `transform` |

## Prepare / Teardown Lifecycle

The execution order of a single run is:

```
prepare steps (serially)
  └─ if any prepare step fails → skip warmup + workload, jump to teardown
warmup iterations (serially, StepType.WARMUP)
  └─ metrics extracted but flagged as warmup
workload iterations (serially, StepType.WORKLOAD)
  └─ step failure in iteration aborts that iteration only; next iteration starts fresh
teardown steps (serially, always executed)
  └─ failures logged as warnings, never affect run status
environment collection (after teardown)
```

- **Prepare failure**: The entire run is marked `FAILED`. Warmup and workload iterations are
  skipped. Teardown still executes so cleanup happens.
- **Teardown failure**: Logged as a warning. The run status is unaffected.
- **Step timeout**: A step that exceeds its per-step timeout (or the global timeout) is marked
  `TIMEOUT`. For prepare, this aborts the run. For workload iterations, it aborts the current
  iteration.

## Timeout Inheritance

- The top-level `timeout` field (default 600s) is the **global per-step timeout**.
- A step with `timeout: None` (the default when not specified) inherits the global timeout.
- A step with an explicit `timeout` value overrides the global timeout for that step only.
- Timeouts are enforced via `subprocess.run(..., timeout=N)` and raised as
  `subprocess.TimeoutExpired`.
- The global `timeout` value itself is validated: must be an integer > 0.

## Full Annotated Example

This is `specs/leveldb.yaml`, demonstrating all features:

```yaml
# specs/leveldb.yaml — LevelDB sequential write + random read benchmark
name: leveldb
description: LevelDB sequential write + random read benchmark
version: 1

# Reusable parameters with type annotations
params:
  num_rows:
    type: int
    default: 1000000
    description: "Number of key-value pairs"
  db_path:
    type: path
    default: /mnt/bench/leveldb

# Memory isolation — 4 GiB hard limit
cgroup:
  memory:
    max: 4G

# One-time setup: mount tmpfs (db_bench must be pre-installed)
prepare:
  - id: mount-tmpfs
    run: mount -t tmpfs -o size=8G tmpfs {db_path}

# Benchmark execution: 1 warmup + 3 measured iterations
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

# Global timeout: 20 minutes per step
timeout: 1200
```

## Common Validation Errors and Fixes

| Error | Cause | Fix |
|-------|-------|-----|
| `name: required field missing` | Missing `name` at top level | Add `name: my-workload` |
| `version: unsupported version 2` | `version` is not `1` | Set `version: 1` |
| `run: required field missing` | Missing `run` section | Add `run:` with at least `steps:` |
| `run.steps: required field missing` | `run` section has no `steps` | Add `steps:` list under `run:` |
| `params.x.type: invalid type 'bool'` | Param type not in `{int, float, path, str}` | Use one of the four valid types |
| `params.x.default: required field missing` | Param has no default value | Add `default:` to the param |
| `prepare step 'x' duplicates id already used in run.steps` | Step id reused across phases | Give each step a unique id |
| `metrics[0].step 'x' not found in run.steps` | Metric references a prepare/teardown step | Reference a step id from `run.steps` |
| `metrics[0].pattern: required field missing` | Metric has no regex pattern | Add `pattern:` |
| `metrics[0].aggregation: invalid value 'avg'` | Aggregation not in the valid set | Use `first`, `last`, `mean`, `median`, or `all` |
| `timeout: must be positive` | Top-level timeout ≤ 0 | Set timeout ≥ 1 |
| `run.iterations: must be >= 1` | `iterations` is 0 or negative | Set `iterations: 1` or higher |
| `cgroup.memory.max: expected string` | `memory.max` is not a string | Quote the value: `max: "4G"` |
