"""Tests for kmtf.store — SQLite result storage."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone

import pytest

from kmtf.store import (
    DEFAULT_DB_PATH,
    aggregate,
    get_all_kernels,
    get_all_workloads,
    insert,
    query,
)
from kmtf.types import IterationResult, RunResult, RunStatus, StepType


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _make_result(
    kernel_label: str,
    workload: str,
    metrics: dict[str, float],
    *,
    kernel: str = "linux-6.6.0",
    status: RunStatus = RunStatus.COMPLETED,
    iterations: list[IterationResult] | None = None,
) -> RunResult:
    """Create a RunResult with sensible defaults for testing."""
    if iterations is None:
        iterations = [
            IterationResult(
                index=1,
                step_type=StepType.WORKLOAD,
                steps=[],
                duration_sec=100.0,
                metrics=metrics,
            )
        ]
    return RunResult(
        kernel=kernel,
        kernel_label=kernel_label,
        workload=workload,
        timestamp=datetime.now(timezone.utc).isoformat(),
        duration_sec=100.0,
        status=status,
        iterations=iterations,
        environment={"uname": "Linux"},
        params={},
    )


def _temp_db() -> str:
    """Return a path inside a new temporary directory that lives for the test."""
    # pytest's tmp_path fixture is cleaner, but the assignment uses tempfile.
    return os.path.join(tempfile.mkdtemp(), "results.db")


# ---------------------------------------------------------------------------
# insert + query
# ---------------------------------------------------------------------------

def test_insert_and_query() -> None:
    """Insert one result and query it back — all top-level fields match."""
    db_path = _temp_db()
    try:
        result = _make_result("baseline", "leveldb", {"ops": 100.0})
        row_id = insert(result, db_path=db_path)
        assert row_id == 1

        rows = query(db_path=db_path)
        assert len(rows) == 1

        got = rows[0]
        assert got.kernel_label == "baseline"
        assert got.workload == "leveldb"
        assert got.kernel == "linux-6.6.0"
        assert got.status == RunStatus.COMPLETED
        assert got.duration_sec == 100.0
        assert got.environment == {"uname": "Linux"}
        assert len(got.iterations) == 1
        assert got.iterations[0].metrics == {"ops": 100.0}
    finally:
        # Best-effort cleanup
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


def test_query_filter_by_kernel() -> None:
    """Insert results for two kernels, filter by one — only its rows returned."""
    db_path = _temp_db()
    try:
        insert(_make_result("kern-a", "w1", {"m": 1}), db_path=db_path)
        insert(_make_result("kern-b", "w1", {"m": 2}), db_path=db_path)
        insert(_make_result("kern-a", "w2", {"m": 3}), db_path=db_path)

        rows = query(kernel="kern-a", db_path=db_path)
        assert len(rows) == 2
        assert all(r.kernel_label == "kern-a" for r in rows)
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


def test_query_filter_by_workload() -> None:
    """Insert results with different workloads, filter by workload name."""
    db_path = _temp_db()
    try:
        insert(_make_result("kern-a", "leveldb", {"m": 1}), db_path=db_path)
        insert(_make_result("kern-a", "rocksdb", {"m": 2}), db_path=db_path)
        insert(_make_result("kern-b", "leveldb", {"m": 3}), db_path=db_path)

        rows = query(workload="leveldb", db_path=db_path)
        assert len(rows) == 2
        assert all(r.workload == "leveldb" for r in rows)
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


def test_query_no_results() -> None:
    """Query with a filter that matches nothing returns an empty list."""
    db_path = _temp_db()
    try:
        insert(_make_result("kern-a", "w1", {"m": 1}), db_path=db_path)

        rows = query(kernel="nonexistent", db_path=db_path)
        assert rows == []
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


# ---------------------------------------------------------------------------
# get_all_kernels / get_all_workloads
# ---------------------------------------------------------------------------

def test_get_all_kernels() -> None:
    """Returns distinct kernel labels, sorted."""
    db_path = _temp_db()
    try:
        insert(_make_result("c-kernel", "w1", {"m": 1}), db_path=db_path)
        insert(_make_result("a-kernel", "w1", {"m": 2}), db_path=db_path)
        insert(_make_result("b-kernel", "w1", {"m": 3}), db_path=db_path)
        # Duplicate — should only appear once
        insert(_make_result("a-kernel", "w2", {"m": 4}), db_path=db_path)

        kernels = get_all_kernels(db_path=db_path)
        assert kernels == ["a-kernel", "b-kernel", "c-kernel"]
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


def test_get_all_workloads() -> None:
    """Returns distinct workload names, sorted."""
    db_path = _temp_db()
    try:
        insert(_make_result("kern-a", "rocksdb", {"m": 1}), db_path=db_path)
        insert(_make_result("kern-a", "leveldb", {"m": 2}), db_path=db_path)
        insert(_make_result("kern-b", "leveldb", {"m": 3}), db_path=db_path)

        workloads = get_all_workloads(db_path=db_path)
        assert workloads == ["leveldb", "rocksdb"]
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


# ---------------------------------------------------------------------------
# aggregate
# ---------------------------------------------------------------------------

def test_aggregate_single_kernel() -> None:
    """One kernel, one completed run, one metric → mean equals value, stddev 0.0."""
    db_path = _temp_db()
    try:
        insert(
            _make_result("baseline", "leveldb", {"fillseq_ops": 100.0}),
            db_path=db_path,
        )
        result = aggregate("leveldb", "fillseq_ops", db_path=db_path)
        assert result == {"baseline": (100.0, 0.0)}
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


def test_aggregate_multiple_kernels() -> None:
    """Two kernels — both appear in the result with their respective values."""
    db_path = _temp_db()
    try:
        insert(
            _make_result("kern-a", "leveldb", {"ops": 10.0}),
            db_path=db_path,
        )
        insert(
            _make_result("kern-b", "leveldb", {"ops": 20.0}),
            db_path=db_path,
        )
        result = aggregate("leveldb", "ops", db_path=db_path)
        assert len(result) == 2
        assert "kern-a" in result
        assert "kern-b" in result
        assert result["kern-a"][0] == 10.0
        assert result["kern-b"][0] == 20.0
        # Single data point each → stddev 0.0
        assert result["kern-a"][1] == 0.0
        assert result["kern-b"][1] == 0.0
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


def test_aggregate_multi_point() -> None:
    """Multiple runs for the same kernel → stddev > 0."""
    db_path = _temp_db()
    try:
        insert(
            _make_result("baseline", "leveldb", {"ops": 10.0}),
            db_path=db_path,
        )
        insert(
            _make_result("baseline", "leveldb", {"ops": 20.0}),
            db_path=db_path,
        )
        insert(
            _make_result("baseline", "leveldb", {"ops": 30.0}),
            db_path=db_path,
        )
        result = aggregate("leveldb", "ops", db_path=db_path)
        mean, stddev = result["baseline"]
        assert mean == 20.0
        assert stddev > 0.0
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


def test_aggregate_ignores_non_workload_iterations() -> None:
    """Only WORKLOAD iterations contribute; WARMUP iterations are skipped."""
    db_path = _temp_db()
    try:
        result = RunResult(
            kernel="linux-6.6.0",
            kernel_label="baseline",
            workload="leveldb",
            timestamp=datetime.now(timezone.utc).isoformat(),
            duration_sec=100.0,
            status=RunStatus.COMPLETED,
            iterations=[
                IterationResult(
                    index=1,
                    step_type=StepType.WARMUP,
                    steps=[],
                    duration_sec=10.0,
                    metrics={"ops": 999.0},  # should be ignored
                ),
                IterationResult(
                    index=2,
                    step_type=StepType.WORKLOAD,
                    steps=[],
                    duration_sec=100.0,
                    metrics={"ops": 42.0},
                ),
            ],
            environment={"uname": "Linux"},
            params={},
        )
        insert(result, db_path=db_path)
        agg = aggregate("leveldb", "ops", db_path=db_path)
        assert agg == {"baseline": (42.0, 0.0)}
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


def test_aggregate_ignores_failed_runs() -> None:
    """Only COMPLETED runs are considered by aggregate."""
    db_path = _temp_db()
    try:
        insert(
            _make_result("baseline", "leveldb", {"ops": 100.0}),
            db_path=db_path,
        )
        insert(
            _make_result(
                "baseline",
                "leveldb",
                {"ops": 999.0},
                status=RunStatus.FAILED,
            ),
            db_path=db_path,
        )
        agg = aggregate("leveldb", "ops", db_path=db_path)
        assert agg == {"baseline": (100.0, 0.0)}
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


def test_aggregate_empty_db() -> None:
    """Aggregate on an empty database returns an empty dict."""
    db_path = _temp_db()
    try:
        result = aggregate("no-such-workload", "no-such-metric", db_path=db_path)
        assert result == {}
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))


# ---------------------------------------------------------------------------
# disk output
# ---------------------------------------------------------------------------

def test_insert_disk_output() -> None:
    """With disk_dir, a JSON file is written at the expected path."""
    db_path = _temp_db()
    disk_dir = tempfile.mkdtemp()
    try:
        result = _make_result("baseline", "leveldb", {"ops": 100.0})
        insert(result, db_path=db_path, disk_dir=disk_dir)

        expected_dir = os.path.join(disk_dir, "baseline", "leveldb", result.timestamp)
        expected_file = os.path.join(expected_dir, "result.json")
        assert os.path.isdir(expected_dir)
        assert os.path.isfile(expected_file)

        with open(expected_file, encoding="utf-8") as f:
            data = json.load(f)
        assert data["kernel_label"] == "baseline"
        assert data["workload"] == "leveldb"
    finally:
        os.remove(db_path)
        os.rmdir(os.path.dirname(db_path))
        # Recursively clean up disk_dir
        import shutil

        shutil.rmtree(disk_dir, ignore_errors=True)
