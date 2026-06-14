"""SQLite result storage for KMTF benchmark results."""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import sqlite3
import statistics
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .types import RunResult

logger = logging.getLogger(__name__)


DEFAULT_DB_PATH = "/var/lib/kmtf/results.db"


class _KMTFEncoder(json.JSONEncoder):
    """Custom encoder that writes Enum members as their .value string."""

    def default(self, o: object) -> object:
        if isinstance(o, Enum):
            return o.value
        return super().default(o)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kernel TEXT NOT NULL,
    kernel_label TEXT NOT NULL,
    workload TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    duration_sec REAL NOT NULL,
    status TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_kernel ON runs(kernel);
CREATE INDEX IF NOT EXISTS idx_workload ON runs(workload);
CREATE INDEX IF NOT EXISTS idx_timestamp ON runs(timestamp);
"""


def _get_conn(db_path: str) -> sqlite3.Connection:
    """Create or return a SQLite connection with WAL mode and auto-created schema.

    Uses check_same_thread=False so the connection can be shared across
    threads if needed.
    """
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(_SCHEMA_SQL)
    conn.commit()
    return conn


def _deserialize_run(data: dict) -> RunResult:
    """Recursively reconstruct a RunResult from a plain dict (JSON round-trip)."""
    from .types import (  # noqa: PLC0415 — local import avoids circular dependency
        IterationResult,
        RunResult,
        RunStatus,
        StepResult,
        StepType,
    )

    iterations = []
    for it_data in data.get("iterations", []):
        steps = []
        for s_data in it_data.get("steps", []):
            steps.append(
                StepResult(
                    step_id=s_data["step_id"],
                    label=s_data["label"],
                    step_type=StepType(s_data["step_type"]),
                    exit_code=s_data["exit_code"],
                    duration_sec=s_data["duration_sec"],
                    stdout_path=s_data["stdout_path"],
                    stderr_path=s_data["stderr_path"],
                    status=RunStatus(s_data["status"]),
                    error_message=s_data.get("error_message", ""),
                )
            )
        iterations.append(
            IterationResult(
                index=it_data["index"],
                step_type=StepType(it_data["step_type"]),
                steps=steps,
                duration_sec=it_data["duration_sec"],
                metrics=it_data.get("metrics", {}),
            )
        )

    return RunResult(
        kernel=data["kernel"],
        kernel_label=data["kernel_label"],
        workload=data["workload"],
        timestamp=data["timestamp"],
        duration_sec=data["duration_sec"],
        status=RunStatus(data["status"]),
        iterations=iterations,
        environment=data.get("environment", {}),
        params=data.get("params", {}),
        error_message=data.get("error_message", ""),
    )


def insert(
    result: RunResult,
    db_path: str = DEFAULT_DB_PATH,
    disk_dir: str | None = None,
) -> int:
    """Persist a RunResult to SQLite and optionally to disk as JSON.

    Args:
        result: The completed RunResult to store.
        db_path: Path to the SQLite database file.
        disk_dir: If given, also write a JSON file to
            ``{disk_dir}/{kernel_label}/{workload}/{timestamp}/result.json``.

    Returns:
        The auto-incremented row id of the inserted record.
    """
    data = dataclasses.asdict(result)
    json_text = json.dumps(data, ensure_ascii=False, cls=_KMTFEncoder)

    conn = _get_conn(db_path)
    try:
        row = conn.execute(
            """INSERT INTO runs (kernel, kernel_label, workload, timestamp,
                                 duration_sec, status, result_json)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               RETURNING id""",
            (
                result.kernel,
                result.kernel_label,
                result.workload,
                result.timestamp,
                result.duration_sec,
                result.status.value,
                json_text,
            ),
        ).fetchone()
        conn.commit()
        row_id = row["id"]
    finally:
        conn.close()

    if disk_dir is not None:
        disk_path = os.path.join(
            disk_dir,
            result.kernel_label,
            result.workload,
            result.timestamp,
            "result.json",
        )
        os.makedirs(os.path.dirname(disk_path), exist_ok=True)
        with open(disk_path, "w", encoding="utf-8") as f:
            f.write(json_text)
        logger.info("Wrote result to disk: %s", disk_path)

    logger.debug("Inserted run id=%d for %s/%s", row_id, result.kernel_label, result.workload)
    return row_id


def query(
    kernel: str | None = None,
    workload: str | None = None,
    since: str | None = None,
    until: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> list[RunResult]:
    """Query stored RunResults with optional filters.

    Args:
        kernel: Filter by kernel_label.
        workload: Filter by workload name.
        since: ISO 8601 lower bound on timestamp (inclusive).
        until: ISO 8601 upper bound on timestamp (inclusive).
        db_path: Path to the SQLite database file.

    Returns:
        List of matching RunResult objects, ordered by timestamp descending.
    """
    clauses: list[str] = []
    params: list[str] = []

    if kernel is not None:
        clauses.append("kernel_label = ?")
        params.append(kernel)
    if workload is not None:
        clauses.append("workload = ?")
        params.append(workload)
    if since is not None:
        clauses.append("timestamp >= ?")
        params.append(since)
    if until is not None:
        clauses.append("timestamp <= ?")
        params.append(until)

    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"SELECT result_json FROM runs{where} ORDER BY timestamp DESC"

    conn = _get_conn(db_path)
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    results: list[RunResult] = []
    for row in rows:
        data = json.loads(row["result_json"])
        results.append(_deserialize_run(data))

    return results


def get_all_kernels(db_path: str = DEFAULT_DB_PATH) -> list[str]:
    """Return distinct kernel labels present in the database."""
    conn = _get_conn(db_path)
    try:
        rows = conn.execute(
            "SELECT DISTINCT kernel_label FROM runs ORDER BY kernel_label"
        ).fetchall()
    finally:
        conn.close()

    return [row["kernel_label"] for row in rows]


def get_all_workloads(db_path: str = DEFAULT_DB_PATH) -> list[str]:
    """Return distinct workload names present in the database."""
    conn = _get_conn(db_path)
    try:
        rows = conn.execute(
            "SELECT DISTINCT workload FROM runs ORDER BY workload"
        ).fetchall()
    finally:
        conn.close()

    return [row["workload"] for row in rows]


def aggregate(
    workload: str,
    metric: str,
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, tuple[float, float]]:
    """Aggregate a single metric across kernels for a given workload.

    Only completed runs are considered.  Only iterations of type WORKLOAD
    contribute data points.

    Args:
        workload: Workload name to filter on.
        metric: Metric name to extract from each iteration.
        db_path: Path to the SQLite database file.

    Returns:
        Mapping of ``{kernel_label: (mean, stddev)}``.  If a kernel has only
        a single data point, *stddev* is ``0.0``.
    """
    conn = _get_conn(db_path)
    try:
        rows = conn.execute(
            """SELECT kernel_label, result_json
                 FROM runs
                WHERE workload = ? AND status = 'completed'
                ORDER BY kernel_label""",
            (workload,),
        ).fetchall()
    finally:
        conn.close()

    # Collect raw values per kernel
    per_kernel: dict[str, list[float]] = {}
    for row in rows:
        data = json.loads(row["result_json"])
        kernel_label = row["kernel_label"]
        values = per_kernel.setdefault(kernel_label, [])

        for it_data in data.get("iterations", []):
            if it_data.get("step_type") != "workload":
                continue
            metrics = it_data.get("metrics", {})
            if metric in metrics:
                values.append(float(metrics[metric]))

    # Compute statistics
    result: dict[str, tuple[float, float]] = {}
    for kernel_label, values in per_kernel.items():
        if not values:
            continue
        mean = statistics.mean(values)
        stddev = statistics.stdev(values) if len(values) > 1 else 0.0
        result[kernel_label] = (mean, stddev)

    return result
