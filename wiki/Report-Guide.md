# Report Guide

KMTF generates comparison reports across kernels in three formats: rich terminal tables,
machine-readable JSON, and self-contained HTML with CSS bar charts.

## Three Formats Overview

| Format | CLI Flag | Best For |
|--------|----------|----------|
| Table | `--format table` (default) | Quick terminal review |
| JSON | `--format json` | Machine consumption, CI pipelines |
| HTML | `--format html` | Sharing results, presentations |

All formats require `--baseline <label>` — the kernel label used as the reference for
percentage-change calculations.

## Table Format

Rendered via the `rich` library. Columns:

| Column | Content |
|--------|---------|
| Workload | Workload name from spec |
| Metric | Metric name |
| Kernel columns | `mean ± stddev` for each kernel |

Each workload+metric pair gets two rows:
1. **Values row**: Workload name, metric name, and `mean ± stddev` for every kernel.
2. **Change row**: Empty first two columns, then percentage change vs baseline for non-baseline kernels (baseline shows `(baseline)`).

Kernels are ordered: baseline first, then alphabetically.

### Example

```
                    KMTF Benchmark Report
┌──────────┬─────────────────────┬──────────────────────┬──────────────────────┐
│ Workload │ Metric              │ linux-6.1.0 (baseline)│ linux-6.6.0          │
├──────────┼─────────────────────┼──────────────────────┼──────────────────────┤
│ leveldb  │ fillseq_ops_per_sec │ 1234567.9 ± 12345.7  │ 1345678.2 ± 9876.5  │
│          │                     │ (baseline)           │ +9.0%                │
│ leveldb  │ readrandom_p99_us   │ 450.2 ± 12.3         │ 420.8 ± 8.9         │
│          │                     │ (baseline)           │ -6.5%                │
└──────────┴─────────────────────┴──────────────────────┴──────────────────────┘
```

### Formatting Rules

- **mean ± stddev**: One decimal place. Standard deviation is omitted for single data points
  (shown as just the mean). When at least 2 data points exist, **CV%** (Coefficient of Variation)
  is also displayed: `(stddev / mean) * 100%`.
- **Percentage change**: Calculated as `((mean - baseline_mean) / baseline_mean) * 100`.
  Positive values prefixed with `+`, negative values shown as-is, zero as `0.0%`.
- **Missing data**: `N/A` when a kernel has no completed runs for a workload+metric pair.
- **No data at all**: Prints `"No completed runs found."`.

## JSON Format

A structured JSON array suitable for machine consumption. Each entry represents one
workload+metric pair with the baseline and all other kernels.

### Schema

```json
[
  {
    "workload": "leveldb",
    "metric": "fillseq_ops_per_sec",
    "baseline": {
      "label": "linux-6.1.0",
      "mean": 1234567.89,
      "stddev": 12345.678,
      "cv": 1.0,
      "outlier_count": 0
    },
    "kernels": [
      {
        "label": "linux-6.6.0",
        "mean": 1345678.234,
        "stddev": 9876.543,
        "cv": 0.734,
        "outlier_count": 0,
        "change_pct": 9.012
      }
    ]
  }
]
```

### Key Details

- All numeric values are rounded to 3 decimal places.
- `stddev` is `null` when there is only a single data point.
- `cv` (Coefficient of Variation) is `stddev / mean * 100%`; `null` when there is only a single data point or mean is zero.
- `outlier_count` is the number of values that deviate from the mean by more than 2 standard deviations (2σ).
- `change_pct` is `null` when the baseline mean is zero (division avoided).
- Kernels array is ordered alphabetically (baseline excluded).
- Empty result set produces `[]`.
- Raises `ValueError` if the baseline label is not found for a workload+metric pair.

## HTML Format

A self-contained HTML document with embedded CSS. No external dependencies — open in any
browser.

### Structure

```
<!DOCTYPE html>
<html>
  <head> — meta, title "KMTF Benchmark Report", fully embedded <style>
  <body>
    <h1>KMTF Benchmark Report</h1>
    <p class="subtitle">Baseline: <strong>linux-6.1.0</strong></p>

    For each workload+metric:
      <div class="section-header">
        <span class="workload">leveldb</span>
        <span class="metric">— fillseq_ops_per_sec</span>
      </div>

      <table> — Kernel | Mean±StdDev | Change vs Baseline </table>
      <div class="bar-chart"> — horizontal bars per kernel </div>
  </body>
</html>
```

### Table Columns

| Column | Content |
|--------|---------|
| Kernel | Kernel label |
| Mean ± StdDev | Formatted value (one decimal) with optional CV% |
| CV | Coefficient of Variation `(stddev / mean) × 100%` |
| Outliers | Count of values > 2σ from the mean |
| Change vs Baseline | Formatted percentage or `(baseline)` |

### CSS Bar Charts

Each section includes a horizontal bar chart:

- **Baseline kernel**: Always 100% width, blue gradient (`.bar-baseline`).
- **Better or equal**: Green gradient (`.bar-better`), for non-baseline kernels with
  `change_pct >= 0` (or baseline when no change_pct available).
- **Worse**: Red gradient (`.bar-worse`), for non-baseline kernels with negative change.
- Bar width is relative to baseline: `(mean / baseline_mean) * 100%`. Minimum 2% so labels
  are always readable.
- Each bar shows the percentage inside the fill and `mean ± stddev` to the right.

### CSS Design

- Max-width 1200px, centered, light gray background.
- Dark table headers with uppercase white text.
- Baseline table cells have a light blue background (`#e7f1ff`).
- Percentage labels: green for positive, red for negative, gray for neutral/baseline.
- Rounded corners, subtle box shadows on tables.
- System font stack: `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, ...`.

### Self-Contained Note

All CSS is embedded in a `<style>` block. No external stylesheets, no JavaScript. The
resulting HTML file can be emailed, archived, or opened directly.

## How to Interpret

### Mean and Standard Deviation

- **Mean** (`statistics.mean`): The arithmetic average of all metric values across
  iterations for a given kernel+workload combination. Only WORKLOAD iterations contribute;
  warmup iterations are excluded.
- **StdDev** (`statistics.stdev`): Sample standard deviation. A smaller value means the
  iterations were more consistent. `null` or omitted when there is only one data point.
- In table/HTML: displayed as `mean ± stddev` with one decimal place.

### CV (Coefficient of Variation)

- **CV** = `(stddev / mean) × 100%`. Displayed when there are at least 2 data points.
- Lower CV indicates more consistent, reproducible results. Higher CV suggests the
  measurement has high variability — the data may be noisy.
- Available in all three output formats:
  - **Table**: shown alongside `mean ± stddev`
  - **JSON**: `cv` field in each kernel entry (3 decimal places)
  - **HTML**: dedicated **CV** column in each table

### Outlier Detection (2σ)

- Values that deviate from the mean by more than **2 standard deviations** are flagged
  as outliers.
- Outliers are identified during the `_compute_stats()` step using the formula:
  `|value - mean| > 2 × stddev`.
- **JSON**: `outlier_count` field indicates how many values are outliers.
- **HTML**: a dedicated **Outliers** column shows the count; non-zero counts are
  highlighted in red.
- **Table**: outlier information is not shown inline, but outliers still affect the
  reported mean and stddev. Use JSON or HTML for outlier-aware analysis.

### Percentage Change

`change_pct = ((mean - baseline_mean) / baseline_mean) * 100`

- **Positive**: This kernel is faster/higher than baseline. For throughput metrics (ops/sec),
  higher is better. For latency metrics (µs), lower is better — interpret the sign accordingly.
- **Negative**: This kernel is slower/lower than baseline.
- **Zero**: No difference from baseline.
- **N/A**: Baseline mean is zero (division avoided) or baseline data missing for this
  workload+metric.

The framework does not prescribe a "higher is better" or "lower is better" interpretation.
The report shows raw means and changes; domain knowledge determines direction.

### What's Included

- Only runs with `status == "completed"` are included.
- Only iterations with `step_type == "workload"` contribute metric values. Warmup iterations
  are always excluded.
- If a metric's `aggregation` was `"all"` (a list of floats), individual values from
  the list are collected per-iteration. The aggregation and statistics then operate on
  these individual values.

## Workflow: Multi-Kernel Comparison

### 1. Run workloads on multiple kernels

```bash
# On kernel A
kmtf run --spec specs/bench1.yaml --result-dir ./results
kmtf run --spec specs/bench2.yaml --result-dir ./results

# Reboot into kernel B, run again
kmtf run --spec specs/bench1.yaml --result-dir ./results
kmtf run --spec specs/bench2.yaml --result-dir ./results
```

Or use campaign mode for automated cycling:

```bash
kmtf campaign --config kernels.yaml --specs-dir ./specs
```

### 2. Generate reports

```bash
# Quick terminal view
kmtf report --baseline linux-6.1.0

# Export for CI
kmtf report --baseline linux-6.1.0 --format json --output comparison.json

# Shareable HTML
kmtf report --baseline linux-6.1.0 --format html --output report.html
```

### 3. With a non-default database

```bash
kmtf report --baseline linux-6.1.0 --db /mnt/data/my-results.db --format table
```

The `--db` flag overrides the default `/var/lib/kmtf/results.db`. The `--result-dir` from
`kmtf run` produces a local `results.db` in that directory: use `--db ./results/results.db`
to report on those runs.
