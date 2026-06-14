# Getting Started

## Prerequisites

| Requirement | Version / Detail | Why |
|-------------|-----------------|-----|
| Python | 3.10 or later | Language runtime (`X \| None` syntax, dataclasses) |
| Linux | Any distribution | cgroup, grub, `/proc` filesystem, systemd |
| Root privileges | Required for full functionality | cgroup writes (`/sys/fs/cgroup/…`), `grub-set-default`, `reboot` |
| `grub-set-default` | On PATH | Campaign mode kernel switching |
| Dependencies | pyyaml, rich | Installed automatically via pip |

Single-run mode (`kmtf run`) works without root, but cgroup isolation degrades to a warning.
Campaign mode requires root unconditionally.

## Install

### From source

```bash
git clone <repo-url> kmtf
cd kmtf
pip install .
```

### Development install

```bash
pip install -e ".[dev]"
```

This adds `mypy`, `ruff`, and `pytest` for development work.

## Verify

```bash
kmtf --help
```

Expected output shows six subcommands:

```
usage: kmtf [-h] [--verbose] {run,campaign,report,query,status,cancel} ...

Kernel Microbenchmark Test Framework

subcommands:
  run        Run a single workload
  campaign   Start a multi-kernel campaign
  report     Generate comparison report
  query      Query historical results
  status     Show campaign progress
  cancel     Cancel running campaign
```

Run `kmtf <command> --help` for per-command options.

## First Run — Minimal Spec

Create a spec file at `specs/hello.yaml`:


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

Run it:

```bash
kmtf run --spec specs/hello.yaml
```

You'll see output like:

```
Workload:  hello
Kernel:    6.6.0-fc43 (6.6.0-71.fc43.aarch64)
Status:    completed
Duration:  2.3s
Iterations: 3/3

Metrics:
  numbers: 2.00  (mean of 3)
```

`aggregation: all` keeps every match from each iteration as a list (`[1.0, 2.0, 3.0]`).
When the report computes the mean, these lists are flattened before statistics.

## Where Results Go

After a run, the result directory contains:

```
results/hello/20260613T120000/
├── logs/
│   ├── greet.stdout
│   └── greet.stderr
└── result.json
```

- **`logs/<step_id>.stdout`** — Captured stdout for each step.
- **`logs/<step_id>.stderr`** — Captured stderr for each step.
- **`result.json`** — Full `RunResult` including:
  - kernel info (`uname -r`)
  - environment (CPU model, memory, disk, cgroup_version)
  - resolved parameters
  - per-iteration results with step status, timing, and extracted metrics

Results are also inserted into the SQLite database at `results/results.db` (in the
`--result-dir` directory). Use `kmtf report` to query and compare across kernels.

## Next Steps

- [Spec File Reference](Spec-File-Reference.md) — Learn the full YAML spec format.
- [CLI Reference](CLI-Reference.md) — Master all six commands.
- [Campaign Mode](Campaign-Mode.md) — Set up multi-kernel campaigns with automatic reboots.
- [Report Guide](Report-Guide.md) — Generate comparison reports across kernels.
- [FAQ](FAQ.md) — Answers to common problems.
