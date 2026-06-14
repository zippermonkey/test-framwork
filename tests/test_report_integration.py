"""End-to-end tests for report rendering (table/json/html) with real RunResult data."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

from kmtf.report import (
    _render_table,
    _render_json,
    _render_html,
    generate_report,
)
from kmtf.store import insert
from kmtf.types import (
    IterationResult,
    RunResult,
    RunStatus,
    StepResult,
    StepType,
)


def _make_run(
    kernel_label: str,
    workload: str,
    metrics: dict[str, float],
    status: RunStatus = RunStatus.COMPLETED,
) -> RunResult:
    return RunResult(
        kernel=f"6.6.0-{kernel_label}",
        kernel_label=kernel_label,
        workload=workload,
        timestamp="2026-06-13T00:00:00Z",
        duration_sec=30.0,
        status=status,
        iterations=[
            IterationResult(
                index=1,
                step_type=StepType.WORKLOAD,
                steps=[
                    StepResult(
                        step_id="bench",
                        label="bench",
                        step_type=StepType.WORKLOAD,
                        exit_code=0,
                        duration_sec=10.0,
                        stdout_path="/tmp/out",
                        stderr_path="/tmp/err",
                        status=RunStatus.COMPLETED,
                    )
                ],
                duration_sec=10.0,
                metrics=metrics,
            )
        ],
    )


class TestReportRendering:
    """Test report rendering functions (table, json, html) end-to-end."""

    def test_render_table_with_baseline(self):
        """Table report should include mean/std/cv for each kernel and pct changes."""
        runs = [
            _make_run("baseline", "leveldb", {"ops": 100.0}),
            _make_run("baseline", "leveldb", {"ops": 102.0}),
            _make_run("new-kernel", "leveldb", {"ops": 120.0}),
            _make_run("new-kernel", "leveldb", {"ops": 122.0}),
        ]

        result = _render_table(
            runs,
            baseline_label="baseline",
            workload_metrics={"leveldb": {"ops"}},
        )

        # Should contain both kernel labels
        assert "baseline" in result
        assert "new-kernel" in result
        # Should contain benchmark title
        assert "KMTF Benchmark Report" in result
        assert "leveldb" in result
        assert "ops" in result

    def test_render_json_with_baseline(self):
        """JSON report should be valid JSON with baseline and comparisons."""
        runs = [
            _make_run("baseline", "leveldb", {"ops": 100.0}),
            _make_run("new-kernel", "leveldb", {"ops": 120.0}),
        ]

        result = _render_json(
            runs,
            baseline_label="baseline",
            workload_metrics={"leveldb": {"ops"}},
        )

        data = json.loads(result)
        assert isinstance(data, list)
        assert len(data) == 1
        entry = data[0]
        assert entry["workload"] == "leveldb"
        assert entry["metric"] == "ops"
        assert entry["baseline"]["label"] == "baseline"
        assert entry["baseline"]["mean"] == 100.0
        assert len(entry["kernels"]) == 1
        assert entry["kernels"][0]["change_pct"] == 20.0

    def test_render_html_with_baseline(self):
        """HTML report should be self-contained with chart elements."""
        runs = [
            _make_run("baseline", "leveldb", {"ops": 100.0}),
            _make_run("new-kernel", "leveldb", {"ops": 120.0}),
        ]

        result = _render_html(
            runs,
            baseline_label="baseline",
            workload_metrics={"leveldb": {"ops"}},
        )

        assert "<!DOCTYPE html>" in result
        assert "<title>KMTF Benchmark Report</title>" in result
        assert "leveldb" in result
        assert "new-kernel" in result
        assert "bar-chart" in result

    def test_render_table_baseline_not_found(self):
        """Should raise ValueError when baseline kernel is not in results."""
        runs = [_make_run("baseline", "leveldb", {"ops": 100.0})]

        with pytest.raises(ValueError, match="not found"):
            _render_table(
                runs,
                baseline_label="nonexistent",
                workload_metrics={"leveldb": {"ops"}},
            )

    def test_generate_report_end_to_end(self):
        """generate_report should query the store DB and produce output."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "results.db")

            # Insert some runs
            runs = [
                _make_run("baseline", "leveldb", {"ops": 100.0}),
                _make_run("baseline", "leveldb", {"ops": 102.0}),
                _make_run("new-kernel", "leveldb", {"ops": 120.0}),
            ]
            for run in runs:
                insert(run, db_path=db_path)

            # Generate table report to file
            output_path = os.path.join(tmp, "report.txt")
            generate_report(
                store_path=db_path,
                baseline_label="baseline",
                fmt="table",
                output=output_path,
            )

            assert os.path.exists(output_path)
            content = Path(output_path).read_text()
            assert "KMTF Benchmark Report" in content

    def test_generate_report_json_output(self):
        """JSON report should be valid JSON output."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "results.db")

            runs = [
                _make_run("baseline", "leveldb", {"ops": 100.0}),
                _make_run("new-kernel", "leveldb", {"ops": 120.0}),
            ]
            for run in runs:
                insert(run, db_path=db_path)

            output_path = os.path.join(tmp, "report.json")
            generate_report(
                store_path=db_path,
                baseline_label="baseline",
                fmt="json",
                output=output_path,
            )

            data = json.loads(Path(output_path).read_text())
            assert len(data) == 1

    def test_generate_report_no_completed_runs(self):
        """When there are no completed runs, output should be a clear message."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "results.db")

            # Insert only a failed run
            failed_run = _make_run("baseline", "leveldb", {"ops": 100.0}, status=RunStatus.FAILED)
            insert(failed_run, db_path=db_path)

            output_path = os.path.join(tmp, "report.txt")
            generate_report(
                store_path=db_path,
                baseline_label="baseline",
                fmt="table",
                output=output_path,
            )

            content = Path(output_path).read_text()
            assert "No completed runs found" in content
