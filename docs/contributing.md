# Contributing to KMTF

## Setup

### Prerequisites

- Python 3.10 or later
- Linux system (cgroup, grub, and systemd integration are Linux-specific)
- Root access for campaign mode (cgroup writes and grub operations require root)

### Development Environment

```bash
# Clone
git clone <repo-url> kmtf
cd kmtf

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install in editable mode with dev dependencies
pip install -e ".[dev]"
```

### Running Tests

```bash
# All tests
pytest

# Specific test file
pytest tests/test_spec.py

# With verbose output
pytest -v

# Single test
pytest tests/test_spec.py::test_load_spec_basic
```

### Linting

```bash
ruff check src/
```

### Type Checking

```bash
mypy src/
```

---

## Project Conventions

### Language

- Python 3.10+ is the minimum version. No features from later Python versions.
- `from __future__ import annotations` at the top of every module — enables PEP 604
  (`X | None`) and forward references in type annotations without runtime cost.
- Type annotations on all public functions and methods. The project targets mypy strict
  compatibility.

### Data Model

- **Dataclasses for data, no ORM**. All structured data uses `@dataclass` with default
  factories for mutable fields (`field(default_factory=list)`, `field(default_factory=dict)`).
- Dataclass fields are intentionally simple — no custom `__init__`, no property descriptors,
  no metaclasses. A dataclass is a record, not an object with behaviour.
- The `types.py` module is the single source of truth for all types. Every other module
  imports types from `kmtf.types`.

### Error Handling

- **`KMTFError` base class** — all framework exceptions inherit from it.
- Domain-specific subclasses:
  - `SpecError` — spec YAML parse/validation failures.
  - `ConfigError` — campaign config parse/validation failures.
  - `StepError` — step execution failures (defined, not currently raised).
  - `CgroupError` — cgroup filesystem operation failures.
  - `CampaignError` — fatal campaign-level failures.
- Non-fatal errors are **logged as warnings**, never raised. This applies to:
  - Cgroup unavailability or write failures.
  - Individual metric extraction failures (one bad metric doesn't abort the run).
  - Teardown step failures.
  - Systemctl disable failures at campaign end.
- Error messages include **field paths** for spec/config validation (e.g.
  `"metrics[2].step 'fillseq' not found in run.steps"`).

### Logging

- Every module uses `logger = logging.getLogger(__name__)`.
- Log format: `%(asctime)s [%(levelname)s] %(message)s`.
- Log levels:
  - `DEBUG`: step commands, metric extraction details, cgroup writes.
  - `INFO`: run start/end, campaign state transitions, cgroup creation.
  - `WARNING`: non-fatal errors (cgroup unavailable, metric match empty, teardown failure).
  - `ERROR`: run failures, campaign fatal errors, kernel mismatch.
- The CLI configures the root logger in `main()`; library code assumes a logger is available.

### Imports

- Standard library first, then third-party, then local (`kmtf.*`).
- Local imports use relative imports within the package (`from .types import ...`).
- Avoid circular imports: `store.py` uses a local import inside `_deserialize_run` to
  avoid a module-level circular dependency on `types.py`.

### Code Style

- Line length: 100 characters (configured in `pyproject.toml` under `[tool.ruff]`).
- Ruff rules: `E` (pycodestyle errors), `F` (pyflakes), `I` (isort), `W` (pycodestyle warnings).
- No formatter is configured beyond ruff; keep code boring and readable.

---

## Adding a New Module

### Where to Put It

New modules go in `src/kmtf/`. Keep one responsibility per module — if you're adding
something that doesn't belong in any existing module, it probably deserves its own file.

### Naming

- Module file: `src/kmtf/<name>.py` (lowercase, underscore-separated).
- No `__init__.py` trickery — `kmtf/__init__.py` only re-exports the public API from
  `types.py`.

### What to Import

```python
from __future__ import annotations

import logging
from typing import ...

from .types import ...  # for types

logger = logging.getLogger(__name__)
```

### Registering in `__init__.py`

Only `types.py` symbols are exported from `__init__.py`. New types go in `types.py`, not
in the new module. If the module provides functions that should be part of the public API,
they are accessed through their module path (e.g. `kmtf.runner.run_workload`). The CLI is
the primary consumer — it imports directly from each module.

---

## Adding Tests

### File Naming

- Test files: `tests/test_<module>.py`.
- Test fixtures: `tests/fixtures/` (YAML files, sample output, etc.).
- Test functions: `test_<what_it_tests>`.

### Tooling

- **pytest** is the only test runner. No unittest.TestCase, no nose.
- Use `tmp_path` fixture for temporary files and directories.
- Use `monkeypatch` for environment manipulation.
- Use `capsys` for stdout/stderr assertion.

### Testing Philosophy

Test real behaviour, not implementation details:

- **DO**: Feed a spec YAML string, call `load_spec`, assert the returned `Spec` fields.
- **DON'T**: Assert that `_parse_param` was called N times.

Pattern for spec/config tests:

```python
def test_load_spec_valid():
    """Arrange: write a minimal valid YAML file."""
    spec_yaml = """
name: test
description: desc
version: 1
run:
  steps:
    - id: step1
      run: echo hello
"""
    path = tmp_path / "spec.yaml"
    path.write_text(spec_yaml)

    """Act: load it."""
    spec = load_spec(str(path))

    """Assert: check the result."""
    assert spec.name == "test"
    assert spec.version == 1
    assert len(spec.run_steps) == 1
    assert spec.run_steps[0].id == "step1"
```

Pattern for runner tests:

```python
def test_execute_step_success(tmp_path):
    """Arrange: define a step that echoes."""
    step = StepDef(id="test", run="echo hello")
    log_dir = str(tmp_path / "logs")

    """Act: execute it."""
    result = execute_step(step, {}, timeout=30, log_dir=log_dir)

    """Assert: check the result and log files."""
    assert result.status == RunStatus.COMPLETED
    assert result.exit_code == 0
    assert Path(result.stdout_path).read_text().strip() == "hello"
```

Pattern for store tests:

```python
def test_insert_and_query(tmp_path):
    """Arrange: create a RunResult."""
    db_path = str(tmp_path / "test.db")

    """Act: insert and query."""
    insert(result, db_path=db_path)
    results = query(db_path=db_path)

    """Assert."""
    assert len(results) == 1
    assert results[0].workload == result.workload
```

### What to Test

- **Validation paths**: valid input → success, invalid input → specific error message.
- **Edge cases**: empty values, zero iterations, missing optional fields, boundary values.
- **Error recovery**: non-fatal failures produce warnings, not exceptions.
- **Data round-trips**: insert → query returns equivalent data.

### Running a Subset

```bash
# One file
pytest tests/test_spec.py

# One test
pytest tests/test_spec.py::test_load_spec_missing_name

# Tests matching a pattern
pytest -k "spec"
```

---

## Spec Development

### Writing a Good Spec

A workload spec is the declarative definition of a benchmark. Follow these principles:

1. **Self-contained**: The spec should fully describe the benchmark. Anyone reading it should
   understand what is measured and how.
2. **Explicit isolation**: Use `prepare` steps to set up the test environment — mount tmpfs,
   drop caches, clone dependencies. Don't rely on pre-existing system state.
3. **Clean teardown**: Always clean up in `teardown` steps. Use `|| true` for cleanup
   commands that might fail harmlessly.
4. **Idempotent steps where possible**: Prepare steps should be safe to re-run
   (e.g. `mkdir -p`, `mount` with error suppression).

### Minimal Spec Template

```yaml
name: my-workload
description: Description of what this workload measures
version: 1

params:
  num_items:
    type: int
    default: 100000
    description: "Number of items to process"

run:
  iterations: 3
  warmup_iterations: 1
  steps:
    - id: benchmark
      run: my_benchmark --count={num_items}
      label: "Main benchmark"
      timeout: 300

metrics:
  - name: throughput
    step: benchmark
    pattern: "Throughput: (\d+\.?\d*) ops/sec"
    group: 1
    unit: ops/sec
    aggregation: mean
```

### Metric Pattern Tips

- **Test your regex** against real benchmark output before writing the spec. Use
  `grep -oP 'pattern'` or Python's `re.findall` interactively.
- **Use non-greedy quantifiers** when the output has multiple numbers on one line:
  `"latency: (\d+\.?\d*)"` not `"latency: (.*)"`.
- **Prefer specific patterns**: `"fillseq.*: (\d+\.?\d*) micros/op"` is better than
  `"(\d+\.?\d*) micros/op"` because it won't accidentally match a different line.
- **Use `group: 1`** for the value you want. Groups are 1-indexed.
- **Use `transform` for unit conversion**: `"1 / value * 1_000_000"` converts micros/op to
  ops/sec.
- **Use `aggregation: mean`** when the benchmark outputs per-thread or per-phase values.
  `first` is the default and is appropriate for single-value outputs.
- **Safe transform functions**: only `abs`, `round`, `min`, `max` are available in transform
  expressions (plus `value` itself).

### Testing Specs

Before running a full campaign, test your spec with the direct run mode:

```bash
# Quick validation (parses spec, checks for errors):
python -c "from kmtf.spec import load_spec; load_spec('specs/my_workload.yaml')"

# Single run (no kernel switching):
kmtf run --spec specs/my_workload.yaml

# With debug output:
kmtf -v run --spec specs/my_workload.yaml

# Check the result:
cat results/*/my_workload/*/result.json | python -m json.tool
```


## Writing a Custom Parser

When regex-based metric extraction is insufficient, you can delegate parsing to an
external Python script.

### When to Write a Parser

| Situation | Why Parser |
|---|---|
| stdout is structured (JSON, CSV) | `json.loads()` / `csv.reader()` is more robust than regex |
| Multiple metrics from one parse pass | Parse once, return a dict — framework distributes by name |
| Conditional logic required | Python is better than trying to encode conditions in regex |
| Output format is complex or varies by flag | Easier to handle edge cases in Python |

### Parser File Structure

A parser is a standalone `.py` file in a `parsers/` directory (or anywhere accessible).
It needs exactly **one function**:

```python
# parsers/my_tool.py
def parse(stdout: str) -> dict[str, float]:
    """Extract metrics from a single step's stdout.

    Returns a dict where keys are metric names matching the spec.
    """
    results: dict[str, float] = {}
    # ... parse stdout ...
    return results
```

### Rules

1. **Function name**: Must be `parse`. The framework checks with `hasattr(mod, "parse")`.
2. **Parameter**: One `str` — the complete stdout of one step invocation. No stderr, no file path.
3. **Return type**: `dict[str, float]`. Must be a dict. Values must be numeric (int or float).
4. **Key matching**: Each key in the returned dict is matched against spec metric `name` values.
   Missing keys → `None` + warning. Extra keys → silently ignored.
5. **Error handling**: Do NOT add `try/except` to catch every exception. The framework already
   wraps parser calls in `try/except Exception` — crashed parsers produce a warning and `None`
   for all their metrics; the run continues.
6. **No side effects**: The parser should be a pure function of its input. Don't read files,
   don't write to disk, don't access the network.
7. **No imports from `kmtf`**: Parsers are loaded via `importlib` outside the KMTF package.
   They should only import standard library modules or third-party packages.
8. **Unique metric names**: If the same parser is used across different steps (e.g. different
   block sizes in fio), the returned keys must be unique per step. Standard pattern: derive
   a suffix from the tool's own output (like fio's `bs` option) rather than hardcoding names.

### Spec Wiring

```yaml
metrics:
  - name: bw_4k
    step: write-4k
    parser: parsers/fio_json.py
    unit: KiB/s
    # pattern, group, aggregation are ignored when parser is set
```

`parser` and `pattern` are mutually exclusive — a `SpecError` is raised if both are set or
neither is set for a given metric.

### Testing a Parser

Parsers are regular Python modules — test them with standard unit tests:

```python
import json
from parsers.fio_json import parse

def test_fio_parser():
    fake_output = json.dumps({
        "jobs": [{
            "job options": {"bs": "4k"},
            "write": {"bw": 1234, "iops": 5678.5, "total_ios": 256}
        }]
    })
    result = parse(fake_output)
    assert result == {"bw_4k": 1234.0, "iops_4k": 5678.5}
```

Integration testing: create a minimal spec that uses the parser, run `kmtf run`, and inspect
the result JSON.

### Real Example

See `parsers/fio_json.py` in the repository — a parser for fio's `--output-format=json` that
extracts bandwidth, IOPS, and latency metrics across multiple block sizes.

### Common Pitfalls

- **Step id collisions**: All step ids across prepare, run.steps, and teardown must be unique.
- **Metric `step` references**: Metrics can only reference steps in `run.steps`, not prepare
  or teardown steps.
- **Timeout inheritance**: A step without `timeout` inherits the global `timeout`. Set
  per-step timeouts for steps you know take longer or shorter than the default.
- **Cgroup limits are advisory**: If cgroups are unavailable, the benchmark runs without
  resource isolation. This is intentional (NFR-6).
- **Shell commands run with `shell=True`**: Use shell syntax (`&&`, `|`, `$()`). Make sure
  to quote variables and paths that contain spaces.
- **Teardown always runs**: Even if prepare fails or the workload aborts, teardown steps
  execute. Design teardown steps to be safe regardless of prepare success.
