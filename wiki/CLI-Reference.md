# CLI Reference

## Overview

KMTF has six subcommands:

| Command | Purpose | Requires Root |
|---------|---------|---------------|
| `kmtf run` | Execute a single workload spec on the current kernel | No* |
| `kmtf campaign` | Start a multi-kernel, multi-cycle benchmarking campaign | Yes |
| `kmtf report` | Generate a comparison report from stored results | No |
| `kmtf query` | Query historical results from the SQLite database | No |
| `kmtf status` | Show progress of a running campaign | No |
| `kmtf cancel` | Cancel a running campaign (remove state, disable systemd unit) | Yes |

\* `kmtf run` works without root, but cgroup isolation degrades to a warning.

Global flags:

| Flag | Description |
|------|-------------|
| `--verbose`, `-v` | Enable DEBUG-level logging |

Exit codes:

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | Spec/config error, or general `KMTFError` |
| 2 | Campaign fatal error |
| 130 | Keyboard interrupt |

## `kmtf run`

Run a single workload spec on the currently booted kernel.

```
kmtf run --spec <path> [--result-dir <dir>]
```

| Option | Required | Default | Description |
|--------|----------|---------|-------------|
| `--spec` | yes | — | Path to workload spec YAML file |
| `--result-dir` | no | `./results` | Directory for per-run results and SQLite database |

### Flow

1. Load and validate the spec YAML via `spec.load_spec()`.
2. Detect the current kernel label from `platform.uname().release`.
3. Create the cgroup (if configured) via `cgroup.create()`.
4. Enter the cgroup via `cgroup.enter()`.
5. Create a timestamped result directory: `<result-dir>/<workload-name>/<YYYYMMDDTHHMMSS>/`.
6. Execute the full workload lifecycle via `runner.run_workload()`:
   - prepare → warmup iterations → workload iterations → teardown → environment collection.
7. Insert the `RunResult` into the SQLite database at `<result-dir>/results.db`
   and write `result.json` to the timestamped directory.
8. Leave and destroy the cgroup (in a `finally` block — always executes).
9. Print a summary to stdout.

### Output Example

```
Workload:  leveldb
Kernel:    6.6.0-fc43 (6.6.0-71.fc43.aarch64)
Status:    completed
Duration:  145.2s
Iterations: 3/4

Metrics:
  fillseq_ops_per_sec: 1234567.89  (mean of 3)
  readrandom_p99_us: 450.23  (mean of 3)
```

- `Iterations`: workout iterations / total iterations (including warmup).
- `Metrics`: for metrics with multiple iterations, the mean across iterations is shown.
  Single-iteration metrics show the raw value.
- If the run failed, `Error:` is shown with the error message.

## `kmtf campaign`

Start a multi-kernel benchmarking campaign.

```
kmtf campaign --config <path> [--specs-dir <dir>]
```

| Option | Required | Default | Description |
|--------|----------|---------|-------------|
| `--config` | yes | — | Path to `kernels.yaml` campaign configuration |
| `--specs-dir` | no | `./specs` | Directory containing `*.yaml` spec files (loaded sorted by name) |

### First-Boot Behavior

On first invocation, `kmtf campaign`:

1. Loads the campaign config from `--config`.
2. Loads all `*.yaml` files from `--specs-dir`. Each spec is validated; a `SpecError` on any
   file aborts the campaign.
3. Checks for an existing state file at `/var/lib/kmtf/state.json`.
   - If found, warns that a campaign is in progress and prompts: `"Do you want to restart? [y/N]"`.
     Answer `y` to delete the old state and start fresh.
   - If not found, initializes a fresh `CampaignState` with `cycle=1`, `kernel_index=0`.
4. Installs the `kmtf-controller` systemd oneshot unit at
   `/etc/systemd/system/kmtf-controller.service` and enables it with `systemctl enable`.
5. Calls `run_campaign()`, which runs all workloads on the current kernel, advances state,
   sets the next grub default, and reboots.

On subsequent boots, the systemd unit triggers `kmtf campaign` again. The state machine
picks up where it left off. See [Campaign Mode](Campaign-Mode.md) for the full lifecycle.

## `kmtf report`

Generate a comparison report across kernels.

```
kmtf report --baseline <label> [--format <fmt>] [--output <path>] [--db <path>]
```

| Option | Required | Default | Description |
|--------|----------|---------|-------------|
| `--baseline` | yes | — | Kernel label to use as the baseline for % change calculations |
| `--format` | no | `table` | Output format: `table`, `json`, or `html` |
| `--output` | no | stdout | File path to write the report (prints to stdout if omitted) |
| `--db` | no | `/var/lib/kmtf/results.db` | Path to the SQLite results database |

### Baseline Logic

The `--baseline` label is used as the reference for computing percentage changes:
`((mean - baseline_mean) / baseline_mean) * 100`.

- If the baseline label is not found in any completed run's `kernel_label`, a `ValueError`
  is raised listing available kernels.
- If the baseline has zero mean for a metric, percentage change is shown as `N/A`.
- In table format, baseline values show `(baseline)` in the change row.
- In HTML format, the baseline bar is always 100% width with a blue gradient; other bars
  scale proportionally and use green (better/same) or red (worse) gradients.

### Formats

See [Report Guide](Report-Guide.md) for detailed format descriptions and examples.

## `kmtf query`

Query historical results stored in the SQLite database.

```
kmtf query [--kernel <label>] [--workload <name>] [--since <iso>] [--until <iso>]
         [--aggregate <workload/metric>] [--list-kernels] [--list-workloads] [--db <path>]
```

| Option | Required | Default | Description |
|--------|----------|---------|-------------|
| `--kernel` | no | — | Filter by kernel label (exact match) |
| `--workload` | no | — | Filter by workload name (exact match) |
| `--since` | no | — | ISO 8601 lower bound on timestamp (inclusive) |
| `--until` | no | — | ISO 8601 upper bound on timestamp (inclusive) |
| `--aggregate` | no | — | Aggregate stats for `<workload>/<metric>` pair |
| `--list-kernels` | no | — | List all distinct kernel labels in the database |
| `--list-workloads` | no | — | List all distinct workload names in the database |
| `--db` | no | `/var/lib/kmtf/results.db` | Path to the SQLite results database |

### Modes

**List mode**: `kmtf query --list-kernels` or `kmtf query --list-workloads` prints one entry per line.

**Aggregate mode**: `kmtf query --aggregate leveldb/fillseq_ops_per_sec` shows per-kernel mean and
standard deviation for the given workload/metric pair.

**Query mode**: with optional filters (`--kernel`, `--workload`, `--since`, `--until`), prints
matching runs with timestamp, kernel, workload, duration, and status.

## `kmtf status`

Show the progress of a running (or paused) campaign.

```
kmtf status
```

No options. Reads `/var/lib/kmtf/state.json`.

### Fields Shown

```
Campaign Status
===============
Config:     /etc/kmtf/kernels.yaml
Updated:    2026-06-13T12:00:00+00:00
Cycle:      2
Next index: 1

Kernel Progress
---------------
  linux-6.1.0          2/2 cycles
  linux-6.6.0          2/2 cycles
  linux-6.9.0          1/2 cycles

Current kernel: linux-6.9.0
```

- **Config**: Path to the campaign config file (from `state.campaign_file`).
- **Updated**: ISO 8601 timestamp of the last state save.
- **Cycle**: Current cycle number (1-indexed).
- **Next index**: Index into the campaign's `order` list for the next kernel to test.
- **Kernel Progress**: Each kernel label with `completed/total` cycles. Total cycles
  is read from the campaign config file; if the config file is missing, only the
  completed count is shown.
- **Current kernel**: The kernel at `order[kernel_index]`, shown when `kernel_index` is
  in range.

## `kmtf cancel`

Cancel a running campaign.

```
kmtf cancel
```

No options. Performs:

1. Removes `/var/lib/kmtf/state.json` if it exists.
2. Runs `systemctl disable kmtf-controller` to prevent the campaign from resuming on
   the next boot.
   - If systemctl is not found on PATH: logged as a warning.
   - If the unit is not loaded: logged as info, not an error.
   - If systemctl times out (30s): logged as a warning.
3. Prints confirmation or "No active campaign to cancel."

The cancel command does **not** remove the results database or per-run result directories.

## Common Workflows

### Workflow 1: Single Benchmark Iteration

```bash
# Run a spec once, see the summary
kmtf run --spec specs/my-bench.yaml

# Run with verbose logging
kmtf -v run --spec specs/my-bench.yaml

# Run to a custom results directory
kmtf run --spec specs/my-bench.yaml --result-dir /mnt/data/results
```

### Workflow 2: Multi-Kernel Comparison (Manual)

```bash
# Boot kernel A, run all specs
kmtf run --spec specs/bench1.yaml
kmtf run --spec specs/bench2.yaml

# Reboot into kernel B, run again
# ... (manually reboot)

# Generate comparison
kmtf report --baseline kernel-A --format table
kmtf report --baseline kernel-A --format html --output report.html
```

### Workflow 3: Automated Campaign

```bash
# Create kernels.yaml listing all target kernels
# Start the campaign
kmtf campaign --config kernels.yaml --specs-dir ./specs

# After the machine reboots through all kernels and cycles,
# check results
kmtf status           # should show "No campaign in progress."
ls /var/lib/kmtf/     # campaign_complete sentinel present

# Generate reports
kmtf report --baseline linux-6.1.0 --format table
kmtf report --baseline linux-6.1.0 --format html --output campaign-report.html
```
