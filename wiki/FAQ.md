# FAQ

## 1. "cgroup permission denied" — what do I do?

This warning appears when KMTF cannot create the cgroup directory under `/sys/fs/cgroup/`,
typically because you're not running as root. KMTF catches the `PermissionError` in
`cgroup.create()`, sets `CgroupVersion.NONE`, and continues — your benchmarks run without
resource isolation. To fix: run as root (`sudo kmtf run ...`). If you intentionally run
without root, the warning is harmless and can be ignored. See [Spec File Reference — Cgroup](Spec-File-Reference.md#cgroup).

## 2. "grub-set-default not found" — how do I fix it?

The `grub-set-default` binary is not on your PATH. Install grub: on Fedora, `dnf install grub2-tools`;
on Debian/Ubuntu, `apt install grub2-common`. This is only required for campaign mode
(`kmtf campaign`). The `kmtf run` command never calls grub and does not need it. The error
is raised as a `CampaignError` from `campaign.grub_set_default()` when `FileNotFoundError`
is caught on the `subprocess.run` call. See [Campaign Mode](Campaign-Mode.md).

## 3. "kernel mismatch on boot" — what does that mean?

KMTF expected to boot into a specific kernel but the running kernel's `uname -r` does not
contain the expected `name` string from `kernels.yaml`. This triggers a retry: the retry
counter increments, the grub default is set again, and the machine reboots. If it happens
twice (retry_count ≥ 2), a `CampaignError` is raised and the campaign halts. Common causes:
typo in `kernels.yaml`'s `name` field, a concurrent grub configuration change, or manually
selecting a different kernel at the boot menu. Verify your `kernels.yaml` entries against
`uname -r` output. See [Campaign Mode — Kernel Verification](Campaign-Mode.md#kernel-verification).

## 4. How do I add a new benchmark?

Create a new YAML spec file — no code changes required. Write `prepare` steps to set up
dependencies, define `run.steps` with your benchmark commands, and add `metrics` blocks
with regex patterns to extract the numbers you care about. Drop the file into your specs
directory (`./specs/` by default) and run it with `kmtf run --spec specs/my-bench.yaml`.
For campaign mode, all `*.yaml` files in the `--specs-dir` are loaded automatically. See
[Spec File Reference](Spec-File-Reference.md).

## 5. Can I run KMTF without root?

Yes, for `kmtf run` only. Cgroup creation fails with a logged warning and the run proceeds
without resource isolation. Campaign mode (`kmtf campaign`) requires root unconditionally
because it calls `grub-set-default`, `reboot`, and `systemctl enable`. The `kmtf report`
and `kmtf status` commands do not require root. See [Getting Started — Prerequisites](Getting-Started.md#prerequisites).

## 6. How do I reset a stuck campaign?

Run `kmtf cancel`. This removes `/var/lib/kmtf/state.json` and runs `systemctl disable
kmtf-controller`, which prevents the campaign from resuming on the next boot. If the state
file is already gone, it prints "No active campaign to cancel." To restart cleanly, run
`kmtf campaign --config kernels.yaml` again. Existing results in the database are preserved.
See [CLI Reference — cancel](CLI-Reference.md#kmtf-cancel).

## 7. "results.db can't be written" — what's wrong?

The SQLite database path doesn't exist or isn't writable. The default path is
`/var/lib/kmtf/results.db`, which requires root to create the directory. Use `--result-dir`
with `kmtf run` to write to a writable location (e.g. `--result-dir ./results`), then use
`--db ./results/results.db` with `kmtf report`. The store module calls `os.makedirs()` on
the parent directory with `exist_ok=True`, so the directory must be creatable by the current
user. See [CLI Reference — run](CLI-Reference.md#kmtf-run) and [Getting Started — Where Results Go](Getting-Started.md#where-results-go).

## 8. "metric not extracted" — why is my metric missing?

KMTF logs a warning: `Metric '<name>': no matches for pattern '<pattern>' in <stdout_path>`.
This means `re.findall()` returned no results on the step's stdout log. Check:
- Is the regex pattern correct? Test it against the actual stdout output in
  `results/<workload>/<timestamp>/logs/<step_id>.stdout`.
- Is the metric referencing the correct `step` id? The step must be in `run.steps`
  (not prepare or teardown).
- Is the capture group number correct? The `group` field is 1-indexed. If your pattern
  has no groups (no parentheses), the entire match is used and `group` is ignored.
See [Spec File Reference — Metrics](Spec-File-Reference.md#metrics).

## 9. What's the difference between warmup and workload iterations?

Warmup iterations execute the exact same `run.steps` but with `StepType.WARMUP`. Their
metrics are extracted and stored in the `IterationResult` for record-keeping, but they are
**excluded from all reports and aggregation**. The `_discover_workload_metrics()` and
`_collect_run_metric_values()` functions in `report.py` skip iterations where
`step_type == "warmup"`. Similarly, `store.aggregate()` filters on `step_type != "workload"`.
Warmup iterations let the system reach a steady state (caches warmed, CPU frequency
stabilized) before measured iterations begin. See
[Spec File Reference — Run Section](Spec-File-Reference.md#run-section).

## 10. What does aggregation "all" return?

A Python list of floats — every regex match value after conversion and optional transform.
Unlike `first`, `mean`, `median`, or `last` which return a single float, `all` preserves
every matched value. For example, if a step outputs "hello kmtf world" and the metric
pattern is `(\w+)` with `aggregation: all`, the extracted value is `[None, None, None]`
after float conversion fails, or if the values are numeric, e.g. `[1.0, 2.0, 3.0]`.
The list is stored in `IterationResult.metrics` and serialized to JSON as an array.
When `all` metrics are consumed by reports, individual list values are collected per-iteration
and then aggregated via `_compute_stats()` (mean/stddev). See
[Spec File Reference — Aggregation Modes](Spec-File-Reference.md#aggregation-modes).
