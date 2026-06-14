# Campaign Mode

Campaign mode automates multi-kernel, multi-cycle benchmarking. KMTF cycles through a
user-specified list of kernels, rebooting between each, running all workload specs on
every kernel, and persisting state so it survives power loss.

## Concepts

- **Kernel**: A Linux kernel version identified by a grub menu entry. Each kernel has a
  `name` (the release string checked against `uname -r`), a `label` (used in reports),
  and a `grub_entry` (the grub menu title).
- **Order**: The sequence in which kernels are tested. After the last kernel, the cycle
  increments and the order wraps around.
- **Cycle**: One complete pass through all kernels in the order. Multiple cycles provide
  statistical confidence.
- **State**: Persisted to `/var/lib/kmtf/state.json`. Tracks current cycle, kernel index,
  per-kernel completion counts, and a retry counter.

## `kernels.yaml` Format

The campaign configuration file defines available kernels and the testing order.

```yaml
# kernels.yaml — example with three kernels, two cycles
kernels:
  - name: 6.1.0
    label: linux-6.1.0
    grub_entry: "Arch Linux, with Linux 6.1.0"
  - name: 6.6.0
    label: linux-6.6.0
    grub_entry: "Arch Linux, with Linux 6.6.0"
  - name: 6.9.0
    label: linux-6.9.0
    grub_entry: "Arch Linux, with Linux 6.9.0"

campaign:
  order:
    - linux-6.1.0
    - linux-6.6.0
    - linux-6.9.0
  cycles: 2
```

### Validation Rules

- `kernels`: Must be a non-empty list. Each entry requires non-empty strings for `name`,
  `label`, and `grub_entry`. Duplicate labels are rejected.
- `campaign.order`: Must be a non-empty list of strings. Every label must exist in `kernels`.
- `campaign.cycles`: Must be an integer ≥ 1.
- All validation failures raise `ConfigError` with field-precise messages.

## Lifecycle State Diagram

```
                    ┌─────────────────────────────┐
                    │       System Boot           │
                    │  (systemd starts kmtf-      │
                    │   controller.service)       │
                    └─────────────┬───────────────┘
                                  │
                                  ▼
                    ┌─────────────────────────────┐
                    │  Load state.json            │
                    │  (first boot: init fresh)   │
                    └─────────────┬───────────────┘
                                  │
                                  ▼
                    ┌─────────────────────────────┐
                    │  All kernels done?          │
                    │  (each label ≥ cycles)      │
                    └──────┬──────────────┬───────┘
                           │ YES          │ NO
                           ▼              ▼
              ┌──────────────────┐  ┌─────────────────────┐
              │ Write sentinel   │  │ Identify target      │
              │ Disable unit     │  │ kernel from order    │
              │ Campaign done    │  └──────────┬──────────┘
              └──────────────────┘             │
                                               ▼
                                  ┌─────────────────────────┐
                                  │ uname -r contains       │
                                  │ target_kernel.name?     │
                                  └──────┬──────────┬───────┘
                                         │ NO        │ YES
                                         ▼           ▼
                              ┌──────────────┐  ┌──────────────────┐
                              │ retry_count  │  │ Run all workloads │
                              │ += 1         │  │ on this kernel    │
                              │              │  └────────┬─────────┘
                              │ retry ≥ 2?   │           │
                              └──┬──────┬────┘           ▼
                                 │ YES  │ NO    ┌──────────────────┐
                                 ▼      ▼       │ Advance state:   │
                           ┌────────┐ ┌───────┐ │ cycle, index,    │
                           │ Raise  │ │ Set   │ │ completed_kernels│
                           │ Camp-  │ │ grub  │ │ Save state.json  │
                           │ aign   │ │ def-  │ └────────┬─────────┘
                           │ Error  │ │ ault  │          │
                           └────────┘ │ and   │          ▼
                                      │ reboot│ ┌──────────────────┐
                                      └───────┘ │ All kernels done │
                                                │ after advance?    │
                                                └──┬──────┬────────┘
                                                   │ YES  │ NO
                                                   ▼      ▼
                                          ┌──────────┐ ┌───────────┐
                                          │ Write    │ │ Set grub  │
                                          │ sentinel │ │ default   │
                                          │ Disable  │ │ to next   │
                                          │ unit     │ │ kernel    │
                                          │ Done     │ │ and reboot│
                                          └──────────┘ └───────────┘
```

The state machine is designed to be called **once per boot** by the systemd unit. Each
invocation advances the campaign by one kernel's worth of work. After saving state, it
sets the grub default for the next kernel and reboots. The next boot picks up from the
saved state.

## State Persistence

### `state.json` Location and Format

Path: `/var/lib/kmtf/state.json`

```json
{
  "campaign_file": "/etc/kmtf/kernels.yaml",
  "cycle": 2,
  "kernel_index": 1,
  "completed_kernels": {
    "linux-6.1.0": 2,
    "linux-6.6.0": 1,
    "linux-6.9.0": 1
  },
  "timestamp": "2026-06-13T12:00:00+00:00",
  "retry_count": 0,
  "workload_progress": {
    "workload_name": "",
    "phase": "",
    "step_index": 0,
    "iteration_index": 0
  }
}
```

| Field | Type | Description |
|-------|------|-------------|
| `campaign_file` | string | Path to the campaign config (set by the caller, not validated at state load time) |
| `cycle` | int | Current cycle number (1-indexed) |
| `kernel_index` | int | Index into `campaign.order` for the next kernel to test |
| `completed_kernels` | object | `{kernel_label: cycles_completed}` for each kernel in order |
| `timestamp` | string | ISO 8601 with timezone of last state save |
| `retry_count` | int | Kernel mismatch retry counter (0 when kernel verified) |
| `workload_progress` | object | Step-level progress for crash recovery: `{workload_name, phase, step_index, iteration_index}` (NFR-2) |

### Atomic Writes

State is written atomically to survive power loss:

1. Write JSON to `state.json.tmp`.
2. `f.flush()` + `os.fsync(f.fileno())` to ensure data hits disk.
3. `os.rename(tmp_path, path)` — POSIX-atomic rename.

The worst case is losing the most recent increment, which will be re-executed on next boot.

### Backward Compatibility

`load_state()` handles older state files missing `retry_count` by defaulting it to 0,
and missing `workload_progress` by defaulting to an empty `WorkloadProgress()` object.
Corrupt JSON raises `ConfigError`.

## Kernel Verification

On each boot, KMTF checks that the running kernel matches the expected target:

```python
current_release = os.uname().release
if target_kernel.name not in current_release:
    # mismatch
```

The check uses substring matching — `target_kernel.name` must appear inside the
`uname -r` string.

### Retry Logic

On mismatch:
1. `retry_count` is incremented.
2. If `retry_count >= 2`: raises `CampaignError` with the expected and actual kernel strings.
3. Otherwise: sets the grub default to the target kernel and reboots.

This handles cases where the grub default didn't take effect (e.g. a concurrent grub
update, manual intervention at the boot menu). After two failed attempts, the campaign
halts rather than rebooting indefinitely.

## Systemd Integration

### Unit File

KMTF installs a oneshot systemd unit at `/etc/systemd/system/kmtf-controller.service`:

```ini
[Unit]
Description=KMTF Controller — kernel benchmark runner
After=multi-user.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/kmtf campaign --config /etc/kmtf/kernels.yaml --specs-dir /etc/kmtf/specs
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

The unit runs once per boot after the system reaches multi-user target. stdout/stderr go
to the journal.

### Installation

`install_systemd_unit()`:
1. Writes the unit file (creating `/etc/systemd/system/` if needed).
2. Runs `systemctl daemon-reload`.
3. Runs `systemctl enable kmtf-controller`.

On campaign completion, the state machine runs `systemctl disable kmtf-controller` to
stop the cycle.

### Viewing Logs

```bash
journalctl -u kmtf-controller
journalctl -u kmtf-controller -f    # follow
journalctl -u kmtf-controller --since "2026-06-13"  # date range
```

## Campaign Complete Sentinel

When every kernel has met its cycle target (i.e. `completed_kernels[label] >= cycles` for
all labels in `order`), KMTF writes `/var/lib/kmtf/campaign_complete`. The file contains
the UTC timestamp of completion.

The sentinel is written **before** disabling the systemd unit, so it survives even if
systemctl fails. Its presence is a durable signal that the campaign finished.

## Manual Intervention

### Checking Progress

```bash
kmtf status
```

Shows the current cycle, next kernel, and per-kernel completion counts. See
[CLI Reference](CLI-Reference.md#kmtf-status) for the full output format.

### Cancelling a Campaign

```bash
kmtf cancel
```

Removes `state.json` and runs `systemctl disable kmtf-controller`. On the next boot,
the systemd unit won't fire. Results already stored in the database are preserved.

### Restarting a Campaign

Running `kmtf campaign --config ...` while a campaign is in progress prompts:

```
A campaign is already in progress (cycle 2).
Use 'kmtf status' to view progress.
Do you want to restart the campaign? [y/N]:
```

Answer `y` to delete the old state and start fresh from cycle 1.
