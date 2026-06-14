# Contributing to KMTF

## Development Setup

### Prerequisites

- Python 3.10 or later (minimum version; no features from later Python versions).
- Linux system — cgroup, grub, and systemd integration are Linux-specific.
- Root access for campaign mode (cgroup writes, `grub-set-default`, `reboot` require root).
  Non-root users can run `kmtf run` without cgroup isolation.

### Clone and Install

```bash
# Clone the repository
git clone <repo-url> kmtf
cd kmtf

# Create a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install in editable mode with dev dependencies
pip install -e ".[dev]"
```

The `[dev]` extra installs:
- `mypy>=1.0` — static type checking
- `ruff>=0.1` — linting and import sorting
- `pytest>=7.0` — test runner

### Verify Installation

```bash
kmtf --help
```

## Running Tests

### Full Suite

```bash
pytest
```

### Specific File

```bash
pytest tests/test_spec.py
```

### Single Test

```bash
pytest tests/test_spec.py::test_load_spec_basic
```

### Pattern Matching

```bash
# All tests with "spec" in the name
pytest -k "spec"

# All tests with "error" in the name
pytest -k "error"
```

### Verbose Output

```bash
pytest -v
```

## Linting

```bash
ruff check src/
```

Ruff is configured in `pyproject.toml` with rules `E` (pycodestyle errors), `F` (pyflakes),
`I` (isort), and `W` (pycodestyle warnings). Line length is 100 characters.

To auto-fix issues:

```bash
ruff check --fix src/
```

## Type Checking

```bash
mypy src/
```

The project targets strict mypy compatibility. Every public function has type annotations.
`from __future__ import annotations` is used in every module to enable PEP 604 (`X | None`)
syntax and forward references without runtime cost.

## Project Conventions

### Python Version

- **Python 3.10+** is the minimum version.
- `from __future__ import annotations` at the top of every module — enables PEP 604
  (`X | None`) and forward references in type annotations without runtime cost.
- Type annotations on all public functions and methods.

### Data Model

- **Dataclasses for data**. All structured data uses `@dataclass` with default factories for
  mutable fields:
  ```python
  from dataclasses import dataclass, field

  @dataclass
  class Spec:
      name: str
      params: dict[str, ParamDef] = field(default_factory=dict)
      prepare: list[StepDef] = field(default_factory=list)
  ```
- Dataclass fields are intentionally simple — no custom `__init__`, no property descriptors,
  no metaclasses. A dataclass is a record, not an object with behaviour.
- The `types.py` module is the single source of truth for all types. Every other module imports
  types from `kmtf.types`.
- Immutability by convention: result types (`StepResult`, `IterationResult`, `RunResult`) are
  never mutated after construction. The runner rebuilds them with corrected fields rather than
  mutating in place.

### Error Handling

- **`KMTFError` base class** — all framework exceptions inherit from it. Catch `KMTFError` to
  handle any framework error.
- Domain-specific subclasses (all in `types.py`):
  - `SpecError(KMTFError)` — spec YAML parse/validation failures.
  - `ConfigError(KMTFError)` — campaign config parse/validation failures.
  - `StepError(KMTFError)` — step execution failures (defined, not currently raised).
  - `CgroupError(KMTFError)` — cgroup filesystem operation failures (caught internally).
  - `CampaignError(KMTFError)` — fatal campaign-level failures.
- **Non-fatal errors are logged as warnings**, never raised. This applies to:
  - Cgroup unavailability or write failures.
  - Individual metric extraction failures (one bad metric doesn't abort the run).
  - Teardown step failures.
  - `systemctl disable` failures at campaign end.
- Error messages include **field paths** for spec/config validation:
  ```
  SpecError: metrics[2].step 'fillseq' not found in run.steps
  ConfigError: campaign.order[3]: label 'memreclaim' not found in kernels
  ```

### Logging

- Every module uses `logger = logging.getLogger(__name__)`.
- Log format: `%(asctime)s [%(levelname)s] %(message)s`.
- Log levels by convention:
  - `DEBUG`: step commands, metric extraction details, cgroup writes, state saves.
  - `INFO`: run start/end, campaign state transitions, cgroup creation, kernel verification.
  - `WARNING`: non-fatal errors (cgroup unavailable, metric match empty, teardown failure).
  - `ERROR`: run failures, campaign fatal errors, kernel mismatch.
- The CLI configures the root logger in `main()` via `logging.basicConfig`. Library code
  assumes a logger is available but does not configure it.

### Imports

- **Order**: standard library first, then third-party, then local (`kmtf.*`).
  Ruff's isort (`I` rule) enforces this.
- **Relative imports** within the package:
  ```python
  from .types import Spec, SpecError
  from .spec import load_spec
  ```
- **Avoid circular imports**: `store.py` uses a local import inside `_deserialize_run` to
  avoid a module-level circular dependency on `types.py`:
  ```python
  def _deserialize_run(data: dict) -> RunResult:
      from .types import (  # noqa: PLC0415
          IterationResult, RunResult, RunStatus, StepResult, StepType,
      )
      ...
  ```

### Code Style

- **Line length**: 100 characters (configured in `pyproject.toml` under `[tool.ruff]`).
- **Ruff rules**: `E` (pycodestyle errors), `F` (pyflakes), `I` (isort), `W` (pycodestyle
  warnings). Selected in `[tool.ruff.lint] select`.
- No separate formatter (e.g. black) is configured — keep code boring and readable.
- Target Python version: `py310` (set in `[tool.ruff] target-version`).

### No `__init__.py` Trickery

`kmtf/__init__.py` only re-exports the public API from `types.py`. Module functionality is
accessed through module paths (e.g. `kmtf.runner.run_workload`, `kmtf.store.query`). The CLI
imports directly from each module — it is the primary consumer.

---

## Adding a New Module

### Location

New modules go in `src/kmtf/`. Keep one responsibility per module — if you're adding something
that doesn't belong in any existing module, it probably deserves its own file.

### Naming

- Module file: `src/kmtf/<name>.py` — lowercase, underscore-separated.
- No `__init__.py` changes needed unless you're adding new types.

### Boilerplate

```python
"""One-line module purpose."""

from __future__ import annotations

import logging
from typing import ...

from .types import ...

logger = logging.getLogger(__name__)
```

### Adding New Types

New dataclasses, enums, or exceptions go in `src/kmtf/types.py` — NOT in the new module.
Add the symbol to `__all__` in `__init__.py` to make it part of the public API.

### Registration

Only `types.py` symbols are exported from `__init__.py`. If the module provides functions that
should be part of the public API, they are accessed through their module path. The CLI is the
primary consumer — it imports directly from each module:

```python
# In cli.py
from .runner import run_workload
from .store import insert
```

### Wiring into the CLI

Add a new subparser in `cli.main()` and a handler function following the existing pattern
(`cmd_<name>`). Handler functions receive `argparse.Namespace` and return `None`.

---

## Test Patterns

### File Naming

- Test files: `tests/test_<module>.py`
- Test fixtures: `tests/fixtures/` (YAML files, sample output, etc.)
- Test functions: `test_<what_it_tests>`

### Tooling

- **pytest** is the only test runner. No `unittest.TestCase`, no nose.
- Use `tmp_path` fixture for temporary files and directories (auto-cleaned).
- Use `monkeypatch` for environment manipulation.
- Use `capsys` for stdout/stderr assertion.

### Testing Philosophy

Test real behaviour, not implementation details:

- **DO**: Feed a spec YAML string, call `load_spec`, assert the returned `Spec` fields.
- **DON'T**: Assert that `_parse_param` was called N times (it's private).

### Testing Specs (validation)

```python
from kmtf.spec import load_spec
from kmtf.types import SpecError

def test_load_spec_valid(tmp_path):
    """A minimal valid spec should load without error."""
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

    spec = load_spec(str(path))

    assert spec.name == "test"
    assert spec.version == 1
    assert len(spec.run_steps) == 1
    assert spec.run_steps[0].id == "step1"

def test_load_spec_missing_name(tmp_path):
    """Missing required field should raise SpecError."""
    spec_yaml = """
description: desc
version: 1
run:
  steps:
    - id: step1
      run: echo hello
"""
    path = tmp_path / "spec.yaml"
    path.write_text(spec_yaml)

    with pytest.raises(SpecError, match="name: required field missing"):
        load_spec(str(path))

def test_load_spec_duplicate_step_ids(tmp_path):
    """Duplicate step ids across phases should raise SpecError."""
    spec_yaml = """
name: test
description: desc
version: 1
prepare:
  - id: dup
    run: echo prepare
run:
  steps:
    - id: dup
      run: echo run
"""
    path = tmp_path / "spec.yaml"
    path.write_text(spec_yaml)

    with pytest.raises(SpecError, match="duplicates id"):
        load_spec(str(path))
```

### Testing the Runner

```python
from kmtf.runner import execute_step
from kmtf.types import StepDef, RunStatus
from pathlib import Path

def test_execute_step_success(tmp_path):
    """A successful step should return COMPLETED with captured output."""
    step = StepDef(id="test", run="echo hello")
    log_dir = str(tmp_path / "logs")

    result = execute_step(step, {}, timeout=30, log_dir=log_dir)

    assert result.status == RunStatus.COMPLETED
    assert result.exit_code == 0
    assert Path(result.stdout_path).read_text().strip() == "hello"

def test_execute_step_failure(tmp_path):
    """A failing step should return FAILED with non-zero exit code."""
    step = StepDef(id="test", run="exit 42")
    log_dir = str(tmp_path / "logs")

    result = execute_step(step, {}, timeout=30, log_dir=log_dir)

    assert result.status == RunStatus.FAILED
    assert result.exit_code == 42

def test_execute_step_timeout(tmp_path):
    """A step exceeding its timeout should return TIMEOUT."""
    step = StepDef(id="test", run="sleep 10", timeout=1)
    log_dir = str(tmp_path / "logs")

    result = execute_step(step, {}, timeout=30, log_dir=log_dir)

    assert result.status == RunStatus.TIMEOUT
    assert "timed out" in result.error_message.lower()
```

### Testing Metric Extraction

```python
from kmtf.runner import extract_metrics
from kmtf.types import MetricDef

def test_extract_single_match(tmp_path):
    """A regex with one match should return the captured value."""
    stdout = tmp_path / "test.stdout"
    stdout.write_text("Throughput: 12345.6 ops/sec\n")

    mdef = MetricDef(
        name="throughput",
        step="test",
        pattern=r"Throughput: (\d+\.?\d*) ops/sec",
        group=1,
    )

    result = extract_metrics(str(stdout), [mdef])

    assert result["throughput"] == 12345.6

def test_extract_with_transform(tmp_path):
    """A transform expression should be applied to the matched value."""
    stdout = tmp_path / "test.stdout"
    stdout.write_text("123.4 micros/op\n")

    mdef = MetricDef(
        name="ops_per_sec",
        step="test",
        pattern=r"(\d+\.?\d*) micros/op",
        group=1,
        transform="1 / value * 1_000_000",
    )

    result = extract_metrics(str(stdout), [mdef])

    assert result["ops_per_sec"] == pytest.approx(8103.7, rel=1e-3)

def test_extract_no_match(tmp_path):
    """No regex match should return None for the metric."""
    stdout = tmp_path / "test.stdout"
    stdout.write_text("no numbers here\n")

    mdef = MetricDef(
        name="missing",
        step="test",
        pattern=r"(\d+)",
    )

    result = extract_metrics(str(stdout), [mdef])

    assert result["missing"] is None
```

### Testing the Store

```python
from kmtf.types import RunResult, RunStatus
from kmtf.store import insert, query, aggregate

def test_insert_and_query(tmp_path, sample_run_result):
    """Inserting a result and querying should return equivalent data."""
    db_path = str(tmp_path / "test.db")

    row_id = insert(sample_run_result, db_path=db_path)
    assert row_id == 1

    results = query(db_path=db_path)
    assert len(results) == 1
    assert results[0].workload == sample_run_result.workload
    assert results[0].kernel_label == sample_run_result.kernel_label

def test_query_filter_by_workload(tmp_path, sample_run_result):
    """Query with workload filter should only return matching runs."""
    db_path = str(tmp_path / "test.db")
    insert(sample_run_result, db_path=db_path)

    results = query(workload=sample_run_result.workload, db_path=db_path)
    assert len(results) == 1

    results = query(workload="nonexistent", db_path=db_path)
    assert len(results) == 0
```

### What to Test

- **Validation paths**: valid input → success. Invalid input → specific error message.
- **Edge cases**: empty values, zero iterations, missing optional fields, boundary values
  (timeout=0, cycles=1, etc.).
- **Error recovery**: non-fatal failures produce warnings, not exceptions.
- **Data round-trips**: insert → query returns equivalent data.
- **State transitions**: campaign state advances correctly after each boot.

---

## Spec Development

### Writing a Good Spec

A workload spec is the declarative definition of a benchmark. Follow these principles:

1. **Self-contained**: The spec should fully describe the benchmark. Anyone reading it should
   understand what is measured and how.
2. **Explicit isolation**: Use `prepare` steps to set up the test environment — mount tmpfs,
   drop caches, clone dependencies. Don't rely on pre-existing system state.
3. **Clean teardown**: Always clean up in `teardown` steps. Use `|| true` for cleanup commands
   that might fail harmlessly.
4. **Idempotent steps where possible**: Prepare steps should be safe to re-run
   (e.g. `mkdir -p`, `mount` with error suppression).
5. **One metric per measurement**: Define a separate `MetricDef` for each number you want to
   track. Use `aggregation: mean` for multi-line outputs.
6. **Timeouts**: Set realistic timeouts. A step that hangs should not block the campaign.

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
    pattern: "Throughput: (\\d+\\.?\\d*) ops/sec"
    group: 1
    unit: ops/sec
    aggregation: mean
```

### Testing Your Spec

Run the spec directly (no campaign, no reboot):

```bash
# Quick smoke test (kmtf run uses the current kernel)
kmtf run --spec specs/my-workload.yaml

# Check the results
cat results/my-workload/*/result.json | python -m json.tool

# Enable debug logging
kmtf run --spec specs/my-workload.yaml --verbose
```

### Tips for Metric Patterns

- Use **raw strings** in YAML for regex patterns: `pattern: '(\d+\.?\d*)'` — the single quotes
  prevent YAML from interpreting backslashes.
- Always include at least one **capture group** `(...)` — the framework extracts from groups.
- Use `group: 1` for the first group (1-indexed). Default is `1`.
- For **multi-line outputs** where each line has a value, use `aggregation: mean` or `median`.
- For **single values**, `aggregation: first` (the default) is sufficient.
- The `transform` expression runs in a sandboxed `eval()` with only `abs`, `round`, `min`,
  `max` available — plus the matched `value`. Use for unit conversions.

### Parameter Substitution

Parameters use `{param_name}` syntax in step `run` fields:

```yaml
params:
  count:
    type: int
    default: 1000000

run:
  steps:
    - id: bench
      run: my_tool --count={count}
```

Unknown parameters raise `SpecError` at execution time — there are no silent fallbacks.
Parameters cannot be overridden from the command line — the spec is the single source of truth.

### Cgroup Limits

```yaml
cgroup:
  memory:
    max: 4G       # Hard limit (v2: memory.max, v1: memory.limit_in_bytes)
    # high: 3G    # Soft limit (v2 only — silently ignored on v1)
```

Supported suffixes: `G` (gibibytes), `M` (mebibytes), `K` (kibibytes). Bare numbers are bytes.
If cgroups are unavailable, KMTF logs a warning and continues without isolation — the spec
doesn't need to handle this case.

---

## Writing a Custom Parser

When regex-based metric extraction is insufficient, you can delegate parsing to an
external Python script loaded via `importlib`.

### When to Write a Parser

| Situation | Why Parser |
|---|---|
| stdout is structured (JSON, CSV) | `json.loads()` / `csv.reader()` is more robust than regex |
| Multiple metrics from one parse pass | Parse once, return a dict — framework distributes by name |
| Conditional logic required | Python handles edge cases better than regex |
| Output format varies by flags or version | Easier to adapt in code |

### Parser Contract

A parser is a standalone `.py` file. It must define:

```python
def parse(stdout: str) -> dict[str, float]:
    """Extract metrics from a single step's stdout.

    Keys must match metric ``name`` values in the spec.
    """
```

| Rule | Detail |
|---|---|
| **Function name** | Must be `parse`. Checked with `hasattr(mod, "parse")`. |
| **Input** | One `str` — complete stdout of one step. No stderr, no file path. |
| **Return** | `dict[str, float]`. Values must be numeric. Other types → warning. |
| **Key matching** | Keys are matched against spec metric `name` values. Missing → `None`. Extra → ignored. |
| **Error handling** | Don't add broad try/except. Framework wraps parser calls — crashes become warnings + `None`. |
| **No side effects** | Pure function of input. No file I/O, no network, no imports from `kmtf`. |
| **File extension** | Must be `.py`. Enforced at spec load time. |

### Caching

- Same parser file × same step → loaded once, called once. Dict distributed by key.
- Same parser file × different steps → loaded once, called once per step (different stdout).

### Spec Wiring

```yaml
metrics:
  - name: bw_4k
    step: write-4k
    parser: parsers/fio_json.py     # mutually exclusive with pattern
    unit: KiB/s
```

### Testing Parsers

Parsers are plain Python — test with standard `pytest`:

```python
from parsers.fio_json import parse

def test_fio_parser():
    result = parse('{"jobs":[{"job options":{"bs":"4k"},"write":{"bw":1234}}]}')
    assert result == {"bw_4k": 1234.0}
```

See `parsers/fio_json.py` for a complete example.
