# KMTF — Kernel Microbenchmark Test Framework

**Repeatable, cross-kernel microbenchmark campaigns on real hardware.**

KMTF runs declarative workload specs against multiple Linux kernels, cycling through them via
cold reboots, extracting metrics with regex, and producing comparison reports — terminal tables,
machine-readable JSON, or self-contained HTML with CSS bar charts.

## Key Features

- **Declarative YAML specs** — Define prepare/run/teardown steps, parameters, and metrics
  with regex extraction. No framework code changes needed to add a new benchmark.
- **Safe parameter substitution** — `{param_name}` placeholders in step commands, validated at
  parse time with explicit error messages on unknown parameters.
- **Cgroup isolation** — Automatic cgroup v1/v2 detection. Optional `memory.max` (hard limit)
  and `memory.high` (soft throttle, v2 only) with human-readable suffixes (`4G`, `512M`).
- **Campaign mode** — Multi-kernel, multi-cycle benchmarking with automatic grub switching,
  cold reboots, and kernel verification on each boot.
- **Crash-safe state persistence** — Campaign state survives power loss via atomic writes
  (temp file + fsync + rename) to `/var/lib/kmtf/state.json`.
- **Three report formats** — Rich terminal tables with mean ± stddev, JSON for machine
  consumption, self-contained HTML with gradient bar charts and percentage-change coloring.
- **Warmup support** — Configure warmup iterations whose steps execute normally but whose
  metrics are excluded from all reports and aggregation.

## Quick Start

```bash
# Install from source
pip install .

# Verify installation
kmtf --help

# Run a smoke-test spec
kmtf run --spec specs/echo-test.yaml
```

Create a minimal spec (`specs/hello.yaml`):

```yaml
name: hello
description: My first benchmark
version: 1

run:
  iterations: 3
  steps:
    - id: greet
      run: echo "hello kmtf"

metrics:
  - name: word_count
    step: greet
    pattern: '(\w+)'
    aggregation: all
```

Run it:

```bash
kmtf run --spec specs/hello.yaml
```

## Navigation

| Page | Audience | Description |
|------|----------|-------------|
| [Home](Home.md) | All | Project landing page (this page) |
| [Getting Started](Getting-Started.md) | Users | Prerequisites, install, first run, where results go |
| [Spec File Reference](Spec-File-Reference.md) | Users | Complete YAML spec format: params, steps, cgroup, metrics, lifecycle |
| [CLI Reference](CLI-Reference.md) | Users | All six commands: run, campaign, report, query, status, cancel |
| [Campaign Mode](Campaign-Mode.md) | Users | Multi-kernel campaigns: state machine, kernels.yaml, systemd, crash recovery |
| [Report Guide](Report-Guide.md) | Users | Table, JSON, and HTML report formats; interpreting results |
| [FAQ](FAQ.md) | Users | Answers to common questions grounded in actual code behavior |
| [Architecture](Architecture.md) | Developers | Project architecture, data flow, module design, key algorithms |
| [API Reference](API-Reference.md) | Developers | Full API: exceptions, enums, dataclass fields, module function signatures |
| [Contributing](Contributing.md) | Developers | Dev setup, conventions, test patterns, spec development guide |

## Project Status

KMTF is feature-complete (MVP). All 40 requirements (29 FR + 11 NFR) are implemented and covered by 123 passing tests. The current spec format is version **1**.
Results are stored in SQLite (`/var/lib/kmtf/results.db`) with a well-defined schema. The framework targets
Python 3.10+, Linux with cgroup v1 or v2, and root privileges for full functionality.

Single-run mode (`kmtf run`) works without root (with degraded cgroup isolation). Campaign mode
(`kmtf campaign`) requires root for grub operations and reboots.
