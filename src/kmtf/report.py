from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from .store import DEFAULT_DB_PATH, aggregate, get_all_kernels, get_all_workloads, query
from .types import RunResult, RunStatus


def _discover_workload_metrics(
    runs: list[RunResult],
) -> dict[str, set[str]]:
    """Discover all unique (workload -> {metric names}) from completed runs."""
    result: dict[str, set[str]] = defaultdict(set)
    for run in runs:
        if run.status != RunStatus.COMPLETED:
            continue
        for it in run.iterations:
            if it.step_type.value == "warmup":
                continue
            for metric_name in it.metrics:
                result[run.workload].add(metric_name)
    return dict(result)


def _compute_stats(
    values: list[float],
) -> dict[str, float | None | list[int]]:
    """Compute mean, stddev, coefficient of variation, and outlier indices for a list of values.

    Returns dict with 'mean', 'stddev', 'cv', and 'outlier_indices' keys.
    stddev and cv are None when there is only a single data point.
    cv (coefficient of variation) = stddev / mean * 100 (%).
    outlier_indices contains 0-based indices of values that deviate from the mean
    by more than 2 standard deviations.
    """
    if not values:
        return {"mean": 0.0, "stddev": None, "cv": None, "outlier_indices": []}
    mean_val = statistics.mean(values)
    if len(values) < 2:
        return {"mean": mean_val, "stddev": None, "cv": None, "outlier_indices": []}
    stddev_val = statistics.stdev(values)
    cv = (stddev_val / mean_val * 100) if mean_val != 0 else None
    # Outlier detection: values more than 2σ from the mean
    outlier_indices = [i for i, v in enumerate(values) if abs(v - mean_val) > 2 * stddev_val]
    return {"mean": mean_val, "stddev": stddev_val, "cv": cv, "outlier_indices": outlier_indices}


def _format_mean_std(mean_val: float, stddev_val: float | None, cv_val: float | None = None) -> str:
    """Format mean ± stddev (and optional CV%) for display."""
    parts = []
    if stddev_val is not None:
        parts.append(f"{mean_val:.1f} ± {stddev_val:.1f}")
    else:
        parts.append(f"{mean_val:.1f}")
    if cv_val is not None:
        parts.append(f"(CV {cv_val:.1f}%)")
    return " ".join(parts)


def _format_pct(change_pct: float) -> str:
    """Format percentage change for display."""
    if change_pct > 0:
        return f"+{change_pct:.1f}%"
    elif change_pct < 0:
        return f"{change_pct:.1f}%"
    return "0.0%"


def _collect_run_metric_values(
    runs: list[RunResult],
    workload: str,
    metric_name: str,
) -> dict[str, list[float]]:
    """Collect per-kernel metric values from completed runs.

    Returns {kernel_label: [values...]} for the given workload+metric.
    Only includes WORKLOAD-type iterations (not warmup).
    """
    kernel_values: dict[str, list[float]] = defaultdict(list)
    for run in runs:
        if run.status != RunStatus.COMPLETED:
            continue
        if run.workload != workload:
            continue
        for it in run.iterations:
            if it.step_type.value == "warmup":
                continue
            val = it.metrics.get(metric_name)
            if val is None:
                continue
            # When aggregation is "all", val is a list[float]; flatten it.
            if isinstance(val, list):
                if len(val) == 0:
                    continue
                kernel_values[run.kernel_label].extend(val)
            else:
                kernel_values[run.kernel_label].append(val)
    return dict(kernel_values)


def _render_table(
    runs: list[RunResult],
    baseline_label: str,
    workload_metrics: dict[str, set[str]],
) -> str:
    """Render comparison report as a rich Table and return the rendered string."""
    # Collect per-kernel metric stats for all workload+metric pairs
    data: dict[tuple[str, str], dict[str, dict[str, float | None]]] = {}
    all_kernel_labels: set[str] = set()

    for workload, metrics in workload_metrics.items():
        for metric_name in metrics:
            kernel_values = _collect_run_metric_values(runs, workload, metric_name)
            stats: dict[str, dict[str, float | None]] = {}
            for kl, values in kernel_values.items():
                s = _compute_stats(values)
                stats[kl] = s
                all_kernel_labels.add(kl)
            data[(workload, metric_name)] = stats

    if not data:
        return "No completed runs found."

    # Validate baseline_label exists
    if baseline_label not in all_kernel_labels:
        available = ", ".join(sorted(all_kernel_labels))
        raise ValueError(
            f"Baseline kernel label '{baseline_label}' not found in results. "
            f"Available kernels: {available}"
        )

    # Order kernels: baseline first, then others alphabetically
    ordered_kernels = [baseline_label] + sorted(all_kernel_labels - {baseline_label})

    # Build rich Table
    table = Table(title="KMTF Benchmark Report")
    table.add_column("Workload", style="cyan")
    table.add_column("Metric", style="cyan")
    for kl in ordered_kernels:
        header = f"{kl} (baseline)" if kl == baseline_label else kl
        table.add_column(header, justify="right")

    # Render rows — two per workload+metric pair:
    #   row 1: workload | metric | mean±std for each kernel
    #   row 2: (empty)  | (empty) | pct change (or "(baseline)")
    for (workload, metric_name), kernel_stats in sorted(data.items()):
        baseline_s = kernel_stats.get(baseline_label, {})
        baseline_mean = baseline_s.get("mean")

        # Row 1: values
        row_values: list[str] = []
        for kl in ordered_kernels:
            if kl in kernel_stats:
                s = kernel_stats[kl]
                row_values.append(_format_mean_std(s["mean"], s["stddev"], s.get("cv")))
            else:
                row_values.append("N/A")
        table.add_row(workload, metric_name, *row_values)

        # Row 2: percentages (only for non-baseline kernels)
        pct_values: list[str] = []
        for kl in ordered_kernels:
            if kl == baseline_label:
                pct_values.append("(baseline)")
            elif kl in kernel_stats and baseline_mean is not None and baseline_mean != 0:
                mean_val = kernel_stats[kl]["mean"]
                change_pct = ((mean_val - baseline_mean) / baseline_mean) * 100
                pct_values.append(_format_pct(change_pct))
            else:
                pct_values.append("")

        if any(pct_values):
            table.add_row("", "", *pct_values)

    # Render to string
    console = Console(force_terminal=True, width=160)
    with console.capture() as capture:
        console.print(table)
    return capture.get()


def _render_json(
    runs: list[RunResult],
    baseline_label: str,
    workload_metrics: dict[str, set[str]],
) -> str:
    """Render comparison report as JSON."""
    result: list[dict[str, Any]] = []

    for workload, metrics in sorted(workload_metrics.items()):
        for metric_name in sorted(metrics):
            kernel_values = _collect_run_metric_values(runs, workload, metric_name)

            if baseline_label not in kernel_values:
                available = ", ".join(sorted(kernel_values.keys()))
                raise ValueError(
                    f"Baseline kernel label '{baseline_label}' not found for "
                    f"workload '{workload}', metric '{metric_name}'. "
                    f"Available kernels: {available}"
                )

            baseline_stats = _compute_stats(kernel_values[baseline_label])
            baseline_mean = baseline_stats["mean"]
            baseline_outlier_count = len(baseline_stats.get("outlier_indices", []))

            kernels_list: list[dict[str, Any]] = []
            other_labels = sorted(k for k in kernel_values if k != baseline_label)
            for kl in other_labels:
                s = _compute_stats(kernel_values[kl])
                change_pct: float | None = None
                if baseline_mean != 0:
                    change_pct = ((s["mean"] - baseline_mean) / baseline_mean) * 100
                outlier_count = len(s.get("outlier_indices", []))
                kernels_list.append({
                    "label": kl,
                    "mean": round(s["mean"], 3),
                    "stddev": round(s["stddev"], 3) if s["stddev"] is not None else None,
                    "cv": round(s["cv"], 3) if s["cv"] is not None else None,
                    "outlier_count": outlier_count,
                    "change_pct": round(change_pct, 3) if change_pct is not None else None,
                })

            result.append({
                "workload": workload,
                "metric": metric_name,
                "baseline": {
                    "label": baseline_label,
                    "mean": round(baseline_stats["mean"], 3),
                    "stddev": round(baseline_stats["stddev"], 3) if baseline_stats["stddev"] is not None else None,
                    "cv": round(baseline_stats["cv"], 3) if baseline_stats["cv"] is not None else None,
                    "outlier_count": baseline_outlier_count,
                },
                "kernels": kernels_list,
            })

    return json.dumps(result, indent=2)


def _render_html(
    runs: list[RunResult],
    baseline_label: str,
    workload_metrics: dict[str, set[str]],
) -> str:
    """Render comparison report as a self-contained HTML file."""
    sections: list[dict[str, Any]] = []

    for workload, metrics in sorted(workload_metrics.items()):
        for metric_name in sorted(metrics):
            kernel_values = _collect_run_metric_values(runs, workload, metric_name)
            baseline_values = kernel_values.get(baseline_label, [])
            if not baseline_values:
                continue

            baseline_stats = _compute_stats(baseline_values)
            baseline_mean = baseline_stats["mean"]

            kernel_data: list[dict[str, Any]] = []
            for kl in sorted(kernel_values.keys()):
                s = _compute_stats(kernel_values[kl])
                change_pct: float | None = None
                if baseline_mean != 0:
                    change_pct = ((s["mean"] - baseline_mean) / baseline_mean) * 100
                kernel_data.append({
                    "label": kl,
                    "mean": s["mean"],
                    "stddev": s["stddev"],
                    "cv": s["cv"],
                    "outlier_count": len(s.get("outlier_indices", [])),
                    "change_pct": change_pct,
                })

            sections.append({
                "workload": workload,
                "metric": metric_name,
                "baseline_label": baseline_label,
                "kernels": kernel_data,
            })

    html = _build_html(sections, baseline_label)
    return html


def _build_html(
    sections: list[dict[str, Any]],
    baseline_label: str,
) -> str:
    """Build the full HTML document from pre-computed section data."""
    parts: list[str] = []
    parts.append("""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>KMTF Benchmark Report</title>
<style>
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    max-width: 1200px;
    margin: 0 auto;
    padding: 2rem;
    color: #1a1a2e;
    background: #f8f9fa;
  }
  h1 { font-size: 1.75rem; margin-bottom: 0.25rem; }
  .subtitle { color: #6c757d; font-size: 0.95rem; margin-bottom: 2rem; }
  h2 { font-size: 1.25rem; margin: 2rem 0 1rem; border-bottom: 2px solid #dee2e6; padding-bottom: 0.5rem; }
  table {
    width: 100%;
    border-collapse: collapse;
    margin-bottom: 2rem;
    background: #fff;
    border-radius: 6px;
    overflow: hidden;
    box-shadow: 0 1px 3px rgba(0,0,0,0.08);
  }
  th, td {
    padding: 0.6rem 1rem;
    text-align: right;
    border-bottom: 1px solid #e9ecef;
  }
  th {
    background: #343a40;
    color: #fff;
    font-weight: 600;
    font-size: 0.85rem;
    text-transform: uppercase;
    letter-spacing: 0.03em;
  }
  td:first-child, th:first-child { text-align: left; }
  td.baseline-col { background: #e7f1ff; }
  th.baseline-col { background: #0d6efd; }
  .mean-std { font-weight: 500; }
  .pct { font-size: 0.85rem; opacity: 0.8; }
  .pct-positive { color: #198754; }
  .pct-negative { color: #dc3545; }
  .pct-neutral { color: #6c757d; }
  .bar-chart { margin-bottom: 2rem; }
  .bar-row {
    display: flex;
    align-items: center;
    margin-bottom: 0.5rem;
  }
  .bar-label {
    width: 160px;
    font-size: 0.9rem;
    text-align: right;
    padding-right: 1rem;
    flex-shrink: 0;
  }
  .bar-container {
    flex: 1;
    background: #e9ecef;
    border-radius: 4px;
    overflow: hidden;
    height: 22px;
  }
  .bar-fill {
    height: 100%;
    border-radius: 4px;
    display: flex;
    align-items: center;
    justify-content: flex-end;
    padding-right: 8px;
    font-size: 0.8rem;
    font-weight: 600;
    color: #fff;
    min-width: 60px;
    transition: width 0.3s ease;
  }
  .bar-better { background: linear-gradient(135deg, #198754, #20c997); }
  .bar-worse { background: linear-gradient(135deg, #dc3545, #e4606d); }
  .bar-baseline { background: linear-gradient(135deg, #0d6efd, #6610f2); }
  .bar-value {
    font-size: 0.8rem;
    margin-left: 0.75rem;
    white-space: nowrap;
    color: #495057;
  }
  .section-header {
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
    margin-top: 1.5rem;
  }
  .section-header .workload { font-weight: 700; }
  .section-header .metric { color: #6c757d; font-size: 0.9rem; }
</style>
</head>
<body>
<h1>KMTF Benchmark Report</h1>
<p class="subtitle">Baseline: <strong>{baseline_label}</strong></p>
""".replace("{baseline_label}", baseline_label))

    for section in sections:
        workload = section["workload"]
        metric_name = section["metric"]
        kernels = section["kernels"]

        parts.append('<div class="section-header">')
        parts.append(f'<span class="workload">{workload}</span>')
        parts.append(f'<span class="metric">&mdash; {metric_name}</span>')
        parts.append('</div>')

        # Table
        parts.append('<table>')
        parts.append('<thead><tr>')
        parts.append('<th>Kernel</th>')
        parts.append('<th>Mean &plusmn; StdDev</th>')
        parts.append('<th>CV</th>')
        parts.append('<th>Outliers</th>')
        parts.append('<th>Change vs Baseline</th>')
        parts.append('</tr></thead>')
        parts.append('<tbody>')

        for kd in kernels:
            kl = kd["label"]
            mean_val = kd["mean"]
            stddev_val = kd["stddev"]
            cv_val = kd.get("cv")
            outlier_count = kd.get("outlier_count", 0)
            change_pct = kd["change_pct"]

            ms = _format_mean_std(mean_val, stddev_val)
            cv_str = f"{cv_val:.1f}%" if cv_val is not None else "N/A"
            outlier_str = f'<span class="pct pct-negative">{outlier_count}</span>' if outlier_count > 0 else "0"
            cell_class = ' class="baseline-col"' if kl == baseline_label else ""

            if kl == baseline_label:
                pct_html = '<span class="pct pct-neutral">(baseline)</span>'
            elif change_pct is not None:
                pct_class = (
                    "pct-positive" if change_pct > 0
                    else "pct-negative" if change_pct < 0
                    else "pct-neutral"
                )
                pct_html = f'<span class="pct {pct_class}">{_format_pct(change_pct)}</span>'
            else:
                pct_html = '<span class="pct pct-neutral">N/A</span>'

            parts.append('<tr>')
            parts.append(f'<td{cell_class}>{kl}</td>')
            parts.append(f'<td{cell_class}><span class="mean-std">{ms}</span></td>')
            parts.append(f'<td{cell_class}>{cv_str}</td>')
            parts.append(f'<td{cell_class}>{outlier_str}</td>')
            parts.append(f'<td{cell_class}>{pct_html}</td>')
            parts.append('</tr>')

        parts.append('</tbody></table>')

        # Bar chart
        baseline_kd = next((k for k in kernels if k["label"] == baseline_label), None)
        baseline_bar_mean = baseline_kd["mean"] if baseline_kd else 1.0

        parts.append('<div class="bar-chart">')
        for kd in kernels:
            kl = kd["label"]
            mean_val = kd["mean"]
            change_pct = kd["change_pct"]
            ms = _format_mean_std(mean_val, kd["stddev"])

            if baseline_bar_mean != 0:
                bar_pct = (mean_val / baseline_bar_mean) * 100
            else:
                bar_pct = 100.0

            if kl == baseline_label:
                bar_class = "bar-baseline"
            else:
                bar_class = "bar-better" if (change_pct is not None and change_pct >= 0) else "bar-worse"

            # Ensure bar is at least 2% wide so the label is always readable
            display_width = max(bar_pct, 2.0)

            parts.append('<div class="bar-row">')
            parts.append(f'<div class="bar-label">{kl}</div>')
            parts.append('<div class="bar-container">')
            parts.append(
                f'<div class="bar-fill {bar_class}" style="width: {display_width:.1f}%">'
                f'{bar_pct:.0f}%</div>'
            )
            parts.append('</div>')
            parts.append(f'<div class="bar-value">{ms}</div>')
            parts.append('</div>')

        parts.append('</div>')  # bar-chart

    parts.append('</body>\n</html>')
    return "\n".join(parts)


def generate_report(
    store_path: str = DEFAULT_DB_PATH,
    baseline_label: str = "",
    fmt: str = "table",
    output: str | None = None,
    workload: str | None = None,
) -> None:
    """Generate a comparison report across kernels.

    Queries completed runs from the store, groups by workload and
    metric, computes statistics per kernel, and renders a comparison
    report in the requested format.

    Args:
        store_path: Path to the SQLite results database.
        baseline_label: Kernel label to use as the baseline for comparisons.
        fmt: Output format — "table" (rich terminal table), "json", or "html".
        output: File path to write the report to. Prints to stdout if None.
        workload: Filter by workload name. None means all workloads.

    Raises:
        ValueError: If baseline_label is not found in the results or fmt is invalid.
        FileNotFoundError: If store_path does not exist.
    """
    if fmt not in ("table", "json", "html"):
        raise ValueError(f"Unknown format: '{fmt}'. Must be 'table', 'json', or 'html'.")

    if not baseline_label:
        raise ValueError("baseline_label is required.")

    # Validate store exists
    if not Path(store_path).exists():
        raise FileNotFoundError(f"Store database not found: {store_path}")

    # Query completed runs (optionally filtered by workload)
    runs = query(workload=workload, db_path=store_path)
    workload_metrics = _discover_workload_metrics(runs)

    if not workload_metrics:
        if fmt == "json":
            rendered = "[]"
        elif fmt == "html":
            rendered = _build_html([], baseline_label)
        else:
            rendered = "No completed runs found."
    elif fmt == "table":
        rendered = _render_table(runs, baseline_label, workload_metrics)
    elif fmt == "json":
        rendered = _render_json(runs, baseline_label, workload_metrics)
    elif fmt == "html":
        rendered = _render_html(runs, baseline_label, workload_metrics)
    else:
        rendered = ""
    if output:
        Path(output).write_text(rendered)
    else:
        print(rendered)
