"""Tests for kmtf.runner — step execution, metric extraction, environment, and workload runs."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from kmtf.runner import (
    execute_step,
    extract_metrics,
    _get_environment,
    run_workload,
    _safe_eval_transform,
)
from kmtf.types import (
    MetricDef,
    RunStatus,
    Spec,
    StepDef,
    StepType,
)


# ---------------------------------------------------------------------------
# execute_step
# ---------------------------------------------------------------------------

def test_execute_step_success():
    log_dir = tempfile.mkdtemp()
    try:
        step = StepDef(id="hello", run="echo hello")
        result = execute_step(step, {}, timeout=30, log_dir=log_dir)

        assert result.step_id == "hello"
        assert result.status == RunStatus.COMPLETED
        assert result.exit_code == 0
        assert result.duration_sec >= 0

        stdout_path = os.path.join(log_dir, "hello.stdout")
        assert os.path.isfile(stdout_path)
        with open(stdout_path) as f:
            content = f.read()
        assert "hello" in content
    finally:
        import shutil
        shutil.rmtree(log_dir, ignore_errors=True)


def test_execute_step_failure():
    log_dir = tempfile.mkdtemp()
    try:
        step = StepDef(id="fail", run="exit 1")
        result = execute_step(step, {}, timeout=30, log_dir=log_dir)

        assert result.step_id == "fail"
        assert result.status == RunStatus.FAILED
        assert result.exit_code == 1
        assert "exited with code 1" in result.error_message
    finally:
        import shutil
        shutil.rmtree(log_dir, ignore_errors=True)


def test_execute_step_timeout():
    log_dir = tempfile.mkdtemp()
    try:
        step = StepDef(id="sleepy", run="sleep 10")
        result = execute_step(step, {}, timeout=1, log_dir=log_dir)

        assert result.step_id == "sleepy"
        assert result.status == RunStatus.TIMEOUT
        assert "timed out" in result.error_message.lower()
        assert result.exit_code == -1
    finally:
        import shutil
        shutil.rmtree(log_dir, ignore_errors=True)


def test_execute_step_param_substitution():
    log_dir = tempfile.mkdtemp()
    try:
        step = StepDef(id="greet", run="echo hello {name}")
        params = {"name": "world"}
        result = execute_step(step, params, timeout=30, log_dir=log_dir)

        assert result.status == RunStatus.COMPLETED
        stdout_path = os.path.join(log_dir, "greet.stdout")
        with open(stdout_path) as f:
            content = f.read()
        assert "hello world" in content
    finally:
        import shutil
        shutil.rmtree(log_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# extract_metrics
# ---------------------------------------------------------------------------

def test_extract_metrics_single_match():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".stdout", delete=False) as f:
        f.write("throughput: 1234.5 ops/sec\n")
        stdout_path = f.name

    try:
        mdef = MetricDef(
            name="ops_per_sec",
            step="run_step",
            pattern=r"throughput:\s+([\d.]+)",
            group=1,
            aggregation="first",
        )
        results = extract_metrics(stdout_path, [mdef])
        assert results["ops_per_sec"] == pytest.approx(1234.5)
    finally:
        os.unlink(stdout_path)


def test_extract_metrics_multiple_matches_mean():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".stdout", delete=False) as f:
        f.write("latency: 10\n")
        f.write("latency: 20\n")
        f.write("latency: 30\n")
        stdout_path = f.name

    try:
        mdef = MetricDef(
            name="avg_latency",
            step="run_step",
            pattern=r"latency:\s+(\d+)",
            group=1,
            aggregation="mean",
        )
        results = extract_metrics(stdout_path, [mdef])
        assert results["avg_latency"] == pytest.approx(20.0)
    finally:
        os.unlink(stdout_path)


def test_extract_metrics_median():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".stdout", delete=False) as f:
        f.write("val: 5\n")
        f.write("val: 10\n")
        f.write("val: 100\n")
        stdout_path = f.name

    try:
        mdef = MetricDef(
            name="med",
            step="run_step",
            pattern=r"val:\s+(\d+)",
            group=1,
            aggregation="median",
        )
        results = extract_metrics(stdout_path, [mdef])
        assert results["med"] == pytest.approx(10.0)
    finally:
        os.unlink(stdout_path)


def test_extract_metrics_last():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".stdout", delete=False) as f:
        f.write("count: 1\n")
        f.write("count: 2\n")
        f.write("count: 99\n")
        stdout_path = f.name

    try:
        mdef = MetricDef(
            name="final",
            step="run_step",
            pattern=r"count:\s+(\d+)",
            group=1,
            aggregation="last",
        )
        results = extract_metrics(stdout_path, [mdef])
        assert results["final"] == pytest.approx(99.0)
    finally:
        os.unlink(stdout_path)


def test_extract_metrics_no_match():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".stdout", delete=False) as f:
        f.write("nothing relevant here\n")
        stdout_path = f.name

    try:
        mdef = MetricDef(
            name="missing",
            step="run_step",
            pattern=r"found:\s+(\d+)",
            group=1,
            aggregation="first",
        )
        results = extract_metrics(stdout_path, [mdef])
        assert results["missing"] is None
    finally:
        os.unlink(stdout_path)


def test_extract_metrics_transform():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".stdout", delete=False) as f:
        f.write("value: 21\n")
        stdout_path = f.name

    try:
        mdef = MetricDef(
            name="doubled",
            step="run_step",
            pattern=r"value:\s+(\d+)",
            group=1,
            aggregation="first",
            transform="value * 2",
        )
        results = extract_metrics(stdout_path, [mdef])
        assert results["doubled"] == pytest.approx(42.0)
    finally:
        os.unlink(stdout_path)


def test_extract_metrics_custom_group():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".stdout", delete=False) as f:
        f.write("bench: read=100 write=200\n")
        stdout_path = f.name

    try:
        mdef = MetricDef(
            name="write_val",
            step="run_step",
            pattern=r"read=(\d+)\s+write=(\d+)",
            group=2,
            aggregation="first",
        )
        results = extract_metrics(stdout_path, [mdef])
        assert results["write_val"] == pytest.approx(200.0)
    finally:
        os.unlink(stdout_path)


# ---------------------------------------------------------------------------
# _get_environment
# ---------------------------------------------------------------------------

def test_get_environment():
    env = _get_environment()

    assert isinstance(env, dict)
    assert "kernel_release" in env
    assert "cpu_model" in env
    assert "memory_gb" in env
    assert "hostname" in env
    assert "machine" in env
    assert "disk" in env

    assert isinstance(env["kernel_release"], str)
    assert len(env["kernel_release"]) > 0
    assert isinstance(env["memory_gb"], (int, float))
    assert env["memory_gb"] > 0


# ---------------------------------------------------------------------------
# run_workload (integration)
# ---------------------------------------------------------------------------

def test_run_workload_minimal():
    result_dir = tempfile.mkdtemp()
    try:
        spec = Spec(
            name="minimal_test",
            description="Minimal integration test",
            version=1,
            run_steps=[
                StepDef(id="step1", run="echo hello"),
            ],
            iterations=1,
            warmup_iterations=0,
            timeout=30,
        )
        result = run_workload(spec, "test-kernel", result_dir)

        assert result.workload == "minimal_test"
        assert result.kernel_label == "test-kernel"
        assert result.status == RunStatus.COMPLETED
        assert result.duration_sec >= 0
        assert len(result.iterations) == 1
        assert result.iterations[0].step_type == StepType.WORKLOAD
        assert len(result.iterations[0].steps) == 1
        assert result.iterations[0].steps[0].status == RunStatus.COMPLETED
        assert hasattr(result, "params")
        assert isinstance(result.params, dict)
        assert result.error_message == ""

        # Verify log files were created
        log_dir = os.path.join(result_dir, "logs")
        assert os.path.isdir(log_dir)
        stdout_log = os.path.join(log_dir, "step1_i0.stdout")
        assert os.path.isfile(stdout_log)
        with open(stdout_log) as f:
            assert "hello" in f.read()
    finally:
        import shutil
        shutil.rmtree(result_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# _safe_eval_transform
# ---------------------------------------------------------------------------

class TestSafeEvalTransform:
    """Test the AST-based safe expression evaluator."""

    def test_basic_arithmetic(self):
        result = _safe_eval_transform("1 / value * 1000000", 123.4)
        assert result == pytest.approx(1 / 123.4 * 1000000)

    def test_addition(self):
        result = _safe_eval_transform("value + 10", 5.0)
        assert result == 15.0

    def test_subtraction(self):
        result = _safe_eval_transform("value - 3", 10.0)
        assert result == 7.0

    def test_multiplication(self):
        result = _safe_eval_transform("value * 2", 5.0)
        assert result == 10.0

    def test_division(self):
        result = _safe_eval_transform("value / 4", 20.0)
        assert result == 5.0

    def test_power(self):
        result = _safe_eval_transform("value ** 2", 3.0)
        assert result == 9.0

    def test_floor_div(self):
        result = _safe_eval_transform("value // 2", 7.0)
        assert result == 3.0

    def test_mod(self):
        result = _safe_eval_transform("value % 3", 10.0)
        assert result == 1.0

    def test_unary_negation(self):
        result = _safe_eval_transform("-value", 5.0)
        assert result == -5.0

    def test_unary_plus(self):
        result = _safe_eval_transform("+value", 5.0)
        assert result == 5.0

    def test_builtin_abs(self):
        result = _safe_eval_transform("abs(value)", -3.0)
        assert result == 3.0

    def test_builtin_round(self):
        result = _safe_eval_transform("round(value)", 3.7)
        assert result == 4.0

    def test_builtin_min(self):
        result = _safe_eval_transform("min(value, 5)", 10.0)
        assert result == 5.0

    def test_builtin_max(self):
        result = _safe_eval_transform("max(value, 5)", 2.0)
        assert result == 5.0

    def test_builtin_sqrt(self):
        result = _safe_eval_transform("sqrt(value)", 16.0)
        assert result == 4.0

    def test_builtin_log(self):
        import math
        result = _safe_eval_transform("log(value)", math.e)
        assert result == pytest.approx(1.0)

    def test_combined_expression(self):
        result = _safe_eval_transform("round(abs(value) * 2 + 1)", -3.5)
        assert result == 8.0

    def test_rejects_unsafe_calls(self):
        with pytest.raises(ValueError, match="not allowed"):
            _safe_eval_transform("__import__('os')", 1.0)

    def test_rejects_attribute_access(self):
        with pytest.raises(ValueError):
            _safe_eval_transform("value.__class__", 1.0)

    def test_rejects_string_literals(self):
        with pytest.raises(ValueError):
            _safe_eval_transform("'hello'", 1.0)

    def test_rejects_unknown_name(self):
        with pytest.raises(ValueError, match="unknown name"):
            _safe_eval_transform("foo + 1", 1.0)

    def test_accepts_integer_literal(self):
        result = _safe_eval_transform("value + 42", 0.0)
        assert result == 42.0

    def test_accepts_float_literal(self):
        result = _safe_eval_transform("value * 3.14", 2.0)
        assert result == pytest.approx(6.28)
