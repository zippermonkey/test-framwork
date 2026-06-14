# KMTF — Kernel Microbenchmark Test Framework

[![Python](https://img.shields.io/badge/python-3.10+-blue.svg)](https://python.org)
[![License](https://img.shields.io/badge/license-TBD-lightgrey.svg)](LICENSE)

KMTF runs repeatable, cross-kernel microbenchmark campaigns on real hardware. Give it a workload spec and a list of kernels, and it reboots through them, runs the benchmarks, collects metrics, and produces comparison reports — terminal tables, JSON, or self-contained HTML with bar charts.

## Quick Start

```bash
# Install from source
pip install .

# Run a smoke-test spec
kmtf run --spec specs/echo-test.yaml
```

The `run` command executes the workload against the currently booted kernel and prints a results summary. You'll find per-run JSON results in `./results/<workload>/<timestamp>/result.json`.

## Key Features

- **Declarative specs** — YAML files define prepare/run/teardown steps, parameters, and metrics with regex extraction
- **Safe parameter substitution** — `{param_name}` placeholders in step commands, validated at parse time
- **Cgroup isolation** — automatic cgroup v1/v2 detection; optional `memory.max` / `memory.high` limits
- **Campaign mode** — multi-kernel, multi-cycle campaigns with automatic grub switching and reboot
- **State persistence** — campaign state survives power loss via atomic writes to `/var/lib/kmtf/state.json`
- **Three report formats** — rich terminal tables, machine-readable JSON, self-contained HTML with CSS bar charts
- **Warmup support** — configure warmup iterations whose metrics are discarded but execution is logged

## Minimal Example

Create a spec file (`specs/my-bench.yaml`):

```yaml
name: my-bench
description: Simple echo benchmark
version: 1

run:
  iterations: 3
  steps:
    - id: hello
      run: echo "hello world"

metrics:
  - name: word_count
    step: hello
    pattern: '(\w+)'
    aggregation: all
```

Run it:

```bash
kmtf run --spec specs/my-bench.yaml
```

## CLI Overview

| Command      | Purpose                                    |
|-------------|--------------------------------------------|
| `kmtf run`   | Run a single workload on the current kernel |
| `kmtf campaign` | Start a multi-kernel campaign             |
| `kmtf report` | Generate a comparison report              |
| `kmtf status` | Show campaign progress                    |
| `kmtf cancel` | Cancel a running campaign                 |

Run `kmtf --help` for usage, or `kmtf <command> --help` for per-command details.

## Documentation

- **[User Guide](docs/user-guide.md)** — full reference: spec format, CLI commands, campaign mode, reports, troubleshooting

## Requirements

- Python 3.10+
- Root privileges (required for cgroup management and grub operations)
- Linux with cgroup v1 or v2 support

## License

TBD
