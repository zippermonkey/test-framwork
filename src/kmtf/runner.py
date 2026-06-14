from __future__ import annotations

import ast
import importlib.util
import logging
import math
import operator
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .types import (
    CampaignState,
    CgroupDef,
    CgroupVersion,
    IterationResult,
    MetricDef,
    RunResult,
    RunStatus,
    Spec,
    StepDef,
    StepResult,
    StepType,
    WorkloadProgress,
)
from .spec import resolve_params, substitute_params

logger = logging.getLogger(__name__)


def _flush_progress(
    state: CampaignState | None,
    state_path: str | None,
    phase: str,
    step_index: int,
    iteration_index: int = 0,
) -> None:
    """Update workload progress in campaign state and persist to disk.

    No-op when *state* or *state_path* is None (e.g. single-run mode).
    """
    if state is None or state_path is None:
        return
    state.workload_progress = WorkloadProgress(
        workload_name=state.workload_progress.workload_name,
        phase=phase,
        step_index=step_index,
        iteration_index=iteration_index,
    )
    from .config import save_state  # avoid circular import at module level
    save_state(state, state_path)
    logger.debug(
        "Progress flushed: phase=%s step=%d iter=%d",
        phase, step_index, iteration_index,
    )


def execute_step(
    step: StepDef,
    params: dict[str, object],
    timeout: int,
    log_dir: str,
    iteration: int | None = None,
) -> StepResult:
    """Execute a single step.

    Substitutes parameters into the step's run command, executes it via
    subprocess, captures stdout/stderr to log files, and times the execution.

    If `iteration` is provided, it is included in the log filenames so that
    per-iteration outputs are preserved (e.g. ``write-4k_i2.stdout``).
    prepare/teardown steps should omit this parameter.
    """
    cmd = substitute_params(step.run, params)
    effective_timeout = step.timeout if step.timeout is not None else timeout

    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    iter_suffix = f"_i{iteration}" if iteration is not None else ""
    stdout_path = str(log_path / f"{step.id}{iter_suffix}.stdout")
    stderr_path = str(log_path / f"{step.id}{iter_suffix}.stderr")
    logger.debug("Executing step %s: %s (timeout=%ds)", step.id, cmd, effective_timeout)

    start = time.perf_counter()

    exit_code = -1

    try:
        with open(stdout_path, "w") as f_out, open(stderr_path, "w") as f_err:
            completed = subprocess.run(
                cmd,
                shell=True,
                stdout=f_out,
                stderr=f_err,
                timeout=effective_timeout,
            )
        exit_code = completed.returncode
        duration = time.perf_counter() - start
        status = RunStatus.COMPLETED if exit_code == 0 else RunStatus.FAILED
        error_message = (
            ""
            if exit_code == 0
            else f"Command exited with code {exit_code}"
        )
        logger.debug(
            "Step %s: exit_code=%d duration=%.3fs status=%s",
            step.id,
            exit_code,
            duration,
            status.value,
        )
    except subprocess.TimeoutExpired:
        duration = time.perf_counter() - start
        status = RunStatus.TIMEOUT
        error_message = f"Command timed out after {effective_timeout}s"
        logger.warning("Step %s timed out after %ds", step.id, effective_timeout)
    except Exception as e:
        duration = time.perf_counter() - start
        status = RunStatus.FAILED
        error_message = str(e)
        logger.error("Step %s failed with exception: %s", step.id, e)

    return StepResult(
        step_id=step.id,
        label=step.label,
        step_type=StepType.WORKLOAD,  # caller overrides this based on phase
        exit_code=exit_code,
        duration_sec=duration,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
        status=status,
        error_message=error_message,
    )


# --- Safe expression evaluator for metric transforms ---

# Whitelisted binary operators and their handler functions.
_SAFE_BINOPS: dict[type[ast.AST], object] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

# Whitelisted unary operators.
_SAFE_UNARYOPS: dict[type[ast.AST], object] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

# Whitelisted built-in functions.
_SAFE_BUILTINS: dict[str, object] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "ceil": math.ceil,
    "floor": math.floor,
}


def _safe_eval_transform(expr: str, value: float) -> float:
    """Safely evaluate a mathematical transform expression.

    Only allows a whitelisted set of AST nodes:
    - Literal numbers (int, float)
    - The special name ``value`` (bound to the current metric value)
    - Whitelisted binary and unary arithmetic operators
    - Whitelisted function calls (abs, round, min, max, sqrt, log, etc.)

    The evaluator walks the AST recursively and raises ValueError for any
    disallowed construct, making it safe against arbitrary code injection.

    Args:
        expr: A mathematical expression string (e.g. ``"1 / value * 1_000_000"``).
        value: The current metric value to substitute for ``value``.

    Returns:
        The float result of evaluating the expression.

    Raises:
        ValueError: If the expression contains disallowed constructs.
    """
    tree = ast.parse(expr.strip(), mode="eval")
    return float(_eval_node(tree.body, value))


def _eval_node(node: ast.AST, value: float) -> object:
    """Recursively evaluate a single AST node in the safe sandbox."""

    # --- Literals ---
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError(f"unsupported literal type: {type(node.value).__name__}")

    # --- The "value" variable ---
    if isinstance(node, ast.Name):
        if node.id == "value":
            return value
        raise ValueError(f"unknown name: {node.id!r}")

    # --- Binary operations ---
    if isinstance(node, ast.BinOp):
        op_cls = type(node.op)
        if op_cls not in _SAFE_BINOPS:
            raise ValueError(f"unsupported binary operator: {op_cls.__name__}")
        left = _eval_node(node.left, value)
        right = _eval_node(node.right, value)
        return _SAFE_BINOPS[op_cls](left, right)

    # --- Unary operations ---
    if isinstance(node, ast.UnaryOp):
        op_cls = type(node.op)
        if op_cls not in _SAFE_UNARYOPS:
            raise ValueError(f"unsupported unary operator: {op_cls.__name__}")
        operand = _eval_node(node.operand, value)
        return _SAFE_UNARYOPS[op_cls](operand)

    # --- Function calls ---
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ValueError("only simple function calls are allowed")
        func_name = node.func.id
        if func_name not in _SAFE_BUILTINS:
            raise ValueError(f"function {func_name!r} is not allowed")
        if node.keywords:
            raise ValueError("keyword arguments are not allowed")
        args = [_eval_node(a, value) for a in node.args]
        return _SAFE_BUILTINS[func_name](*args)

    raise ValueError(f"unsupported AST node: {type(node).__name__}")


# --- Parser loading ---

_parser_cache: dict[str, object] = {}
"""Cache for loaded parser modules, keyed by absolute file path."""
def _load_parser(parser_path: str) -> object:
    """Load a Python module from a file path. Results are cached per-path."""
    abs_path = os.path.abspath(parser_path)
    if abs_path in _parser_cache:
        return _parser_cache[abs_path]

    if not os.path.isfile(abs_path):
        raise FileNotFoundError(f"parser file not found: {abs_path}")

    module_name = f"_kmtf_parser_{abs(abs_path.__hash__())}"
    spec = importlib.util.spec_from_file_location(module_name, abs_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load parser from: {abs_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    _parser_cache[abs_path] = module
    return module


def _run_parsers(
    text: str,
    parser_metrics: list[MetricDef],
) -> dict[str, float | None]:
    """Run one parser module per unique parser path, distributing results.

    A parser module must define::

        def parse(stdout: str) -> dict[str, float]:
            ...

    The returning keys should match the metric names declared in the spec.
    """
    from collections import defaultdict

    results: dict[str, float | None] = {}
    by_parser: dict[str, list[MetricDef]] = defaultdict(list)
    for mdef in parser_metrics:
        by_parser[mdef.parser or ""].append(mdef)

    for parser_path, mdefs in by_parser.items():
        if not parser_path:
            continue
        try:
            mod = _load_parser(parser_path)
            if not hasattr(mod, "parse"):
                raise AttributeError(f"parser module '{parser_path}' has no parse() function")
            parsed = mod.parse(text)
            if not isinstance(parsed, dict):
                raise TypeError(
                    f"parser '{parser_path}': parse() must return dict, "
                    f"got {type(parsed).__name__}"
                )
            for mdef in mdefs:
                if mdef.name in parsed:
                    val = parsed[mdef.name]
                    if isinstance(val, (int, float)):
                        results[mdef.name] = float(val)
                    else:
                        logger.warning(
                            "parser '%s': metric '%s' value %r is not numeric",
                            parser_path,
                            mdef.name,
                            val,
                        )
                        results[mdef.name] = None
                else:
                    logger.warning(
                        "parser '%s': did not return metric '%s'",
                        parser_path,
                        mdef.name,
                    )
                    results[mdef.name] = None
        except Exception as e:
            logger.warning(
                "parser '%s' failed: %s",
                parser_path,
                e,
            )
            for mdef in mdefs:
                if mdef.name not in results:
                    results[mdef.name] = None

    return results


def extract_metrics(
    stdout_path: str,
    metric_defs: list[MetricDef],
) -> dict[str, float | None | list[float]]:
    """Extract metric values from a step's stdout log.

    Dispatches to parser-based extraction or regex-based extraction
    depending on each MetricDef's configuration.
    """
    try:
        with open(stdout_path, "r") as f:
            text = f.read()
    except FileNotFoundError:
        logger.warning("stdout log not found: %s", stdout_path)
        return {}

    results: dict[str, float | None | list[float]] = {}

    parser_metrics = [m for m in metric_defs if m.parser is not None]
    regex_metrics = [m for m in metric_defs if m.parser is None]

    # Parser path: group by parser, call once, distribute
    if parser_metrics:
        results.update(_run_parsers(text, parser_metrics))

    # Regex path: existing pipeline
    for mdef in regex_metrics:
        matches = re.findall(mdef.pattern, text)

        if not matches:
            logger.warning(
                "Metric '%s': no matches for pattern '%s' in %s",
                mdef.name,
                mdef.pattern,
                stdout_path,
            )
            results[mdef.name] = None
            continue

        # Extract the specified capture group from each match.
        # re.findall returns strings if no groups, tuples if groups are present.
        group_idx = mdef.group - 1  # 1-indexed to 0-indexed
        raw_values: list[str] = []
        for m in matches:
            if isinstance(m, tuple):
                if group_idx < len(m):
                    raw_values.append(m[group_idx])
                else:
                    logger.warning(
                        "Metric '%s': group %d out of range for match (got %d groups)",
                        mdef.name,
                        mdef.group,
                        len(m),
                    )
                    continue
            else:
                # No groups in pattern — the whole match is the value
                raw_values.append(m)

        # Convert to float
        float_values: list[float] = []
        for raw in raw_values:
            try:
                float_values.append(float(raw))
            except ValueError:
                logger.warning(
                    "Metric '%s': cannot convert '%s' to float", mdef.name, raw
                )
                continue

        if not float_values:
            results[mdef.name] = None
            continue

        # Apply transform if specified
        if mdef.transform is not None:
            transformed: list[float] = []
            for v in float_values:
                try:
                    new_val = _safe_eval_transform(mdef.transform, v)
                    transformed.append(float(new_val))
                except Exception as e:
                    logger.warning(
                        "Metric '%s': transform '%s' failed for value %s: %s",
                        mdef.name,
                        mdef.transform,
                        v,
                        e,
                    )
                    transformed.append(v)
            float_values = transformed

        # Aggregate
        aggregation = mdef.aggregation
        if aggregation == "first":
            results[mdef.name] = float_values[0]
        elif aggregation == "last":
            results[mdef.name] = float_values[-1]
        elif aggregation == "mean":
            results[mdef.name] = statistics.mean(float_values)
        elif aggregation == "median":
            results[mdef.name] = statistics.median(float_values)
        elif aggregation == "all":
            results[mdef.name] = float_values
        else:
            logger.warning(
                "Metric '%s': unknown aggregation '%s', using 'first'",
                mdef.name,
                aggregation,
            )
            results[mdef.name] = float_values[0]

    return results



def _get_environment(
    cgroup_ver: CgroupVersion = CgroupVersion.NONE,
    cgroup_def: CgroupDef | None = None,
) -> dict[str, str | float | dict[str, str]]:
    """Collect information about the test machine environment."""
    uname_info = os.uname()
    env: dict[str, str | float | dict[str, str]] = {
        "kernel_release": uname_info.release,
        "hostname": uname_info.nodename,
        "machine": uname_info.machine,
        "cgroup_version": cgroup_ver.value,
    }

    # Cgroup details
    cgroup_info: dict[str, str] = {"name": "kmtf"}
    if cgroup_def is not None:
        if cgroup_def.memory_max is not None:
            cgroup_info["memory_max"] = cgroup_def.memory_max
        if cgroup_def.memory_high is not None:
            cgroup_info["memory_high"] = cgroup_def.memory_high
    env["cgroup"] = cgroup_info

    # CPU model from /proc/cpuinfo
    try:
        with open("/proc/cpuinfo", "r") as f:
            for line in f:
                if line.startswith("model name"):
                    env["cpu_model"] = line.split(":", 1)[1].strip()
                    break
            else:
                env["cpu_model"] = "unknown"
    except (FileNotFoundError, PermissionError):
        env["cpu_model"] = "unknown"

    # Memory from /proc/meminfo
    try:
        with open("/proc/meminfo", "r") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    # MemTotal is in kB; convert to GB
                    parts = line.split()
                    mem_kb = int(parts[1])
                    env["memory_gb"] = round(mem_kb / (1024 * 1024), 2)
                    break
            else:
                env["memory_gb"] = 0.0
    except (FileNotFoundError, PermissionError, ValueError, IndexError):
        env["memory_gb"] = 0.0

    # Disk info — attempt lsblk, fall back to "unknown"
    env["disk"] = "unknown"
    try:
        result = subprocess.run(
            ["lsblk", "-dn", "-o", "NAME,SIZE,TYPE"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            disks = []
            for line in result.stdout.strip().splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    name, size = parts[0], parts[1]
                    disks.append(f"{name}:{size}")
            if disks:
                env["disk"] = ", ".join(disks)
    except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
        pass

    return env


def run_workload(
    spec: Spec,
    kernel_label: str,
    result_dir: str,
    cgroup_ver: CgroupVersion = CgroupVersion.NONE,
    state: CampaignState | None = None,
    state_path: str | None = None,
) -> RunResult:
    """Execute a full workload run against the current kernel.

    Flow: prepare -> warmup iterations -> workload iterations -> teardown.
    Collects environment info and all metrics along the way.

    When *state* and *state_path* are provided, the workload progress is
    persisted after every step completion, enabling crash recovery at the
    step level (NFR-2).
    """
    params = resolve_params(spec)
    log_dir = os.path.join(result_dir, "logs")
    os.makedirs(log_dir, exist_ok=True)

    timestamp = datetime.now(timezone.utc).isoformat()
    global_timeout = spec.timeout
    overall_start = time.perf_counter()

    iterations: list[IterationResult] = []
    run_status = RunStatus.COMPLETED
    run_error = ""

    # --- Prepare phase ---
    logger.info("Workload '%s': running prepare steps", spec.name)
    for si, step in enumerate(spec.prepare):
        result = execute_step(step, params, global_timeout, log_dir)
        result = StepResult(
            step_id=result.step_id,
            label=result.label,
            step_type=StepType.PREPARE,
            exit_code=result.exit_code,
            duration_sec=result.duration_sec,
            stdout_path=result.stdout_path,
            stderr_path=result.stderr_path,
            status=result.status,
            error_message=result.error_message,
        )
        _flush_progress(state, state_path, "prepare", si + 1)
        if result.status != RunStatus.COMPLETED:
            logger.error(
                "Prepare step '%s' failed: %s. Aborting run.",
                step.id,
                result.error_message,
            )
            run_status = RunStatus.FAILED
            run_error = f"Prepare step '{step.id}' failed: {result.error_message}"
            # Jump to teardown regardless of prepare failure
            break

    # --- Warmup iterations ---
    if run_status == RunStatus.COMPLETED:
        for i in range(spec.warmup_iterations):
            iter_index = i + 1  # 1-indexed
            logger.debug(
                "Workload '%s': warmup iteration %d/%d",
                spec.name,
                iter_index,
                spec.warmup_iterations,
            )
            iter_steps: list[StepResult] = []
            iter_failed = False
            iter_start = time.perf_counter()
            for si, step in enumerate(spec.run_steps):
                s_result = execute_step(step, params, global_timeout, log_dir, iteration=i)
                s_result = StepResult(
                    step_id=s_result.step_id,
                    label=s_result.label,
                    step_type=StepType.WARMUP,
                    exit_code=s_result.exit_code,
                    duration_sec=s_result.duration_sec,
                    stdout_path=s_result.stdout_path,
                    stderr_path=s_result.stderr_path,
                    status=s_result.status,
                    error_message=s_result.error_message,
                )
                if s_result.status != RunStatus.COMPLETED:
                    logger.warning(
                        "Warmup iteration %d step '%s' failed: %s",
                        iter_index,
                        step.id,
                        s_result.error_message,
                    )
                    iter_failed = True
                    break

            iter_duration = time.perf_counter() - iter_start
            # Extract metrics even for warmup (for record-keeping)
            warmup_metrics: dict[str, float | None | list[float]] = {}
            for mdef in spec.metrics:
                target_step = next(
                    (s for s in iter_steps if s.step_id == mdef.step), None
                )
                if target_step is not None:
                    step_metrics = extract_metrics(
                        target_step.stdout_path, [mdef]
                    )
                    warmup_metrics.update(step_metrics)
                else:
                    warmup_metrics[mdef.name] = None

            iterations.append(
                IterationResult(
                    index=iter_index,
                    step_type=StepType.WARMUP,
                    steps=iter_steps,
                    duration_sec=iter_duration,
                    metrics=warmup_metrics,
                )
            )

    # --- Workload iterations ---
    if run_status == RunStatus.COMPLETED:
        for i in range(spec.iterations):
            iter_index = spec.warmup_iterations + i + 1
            logger.info(
                "Workload '%s': iteration %d/%d",
                spec.name,
                i + 1,
                spec.iterations,
            )
            iter_steps: list[StepResult] = []
            iter_failed = False
            iter_start = time.perf_counter()
            for si, step in enumerate(spec.run_steps):
                s_result = execute_step(step, params, global_timeout, log_dir, iteration=i)
                s_result = StepResult(
                    step_id=s_result.step_id,
                    label=s_result.label,
                    step_type=StepType.WORKLOAD,
                    exit_code=s_result.exit_code,
                    duration_sec=s_result.duration_sec,
                    stdout_path=s_result.stdout_path,
                    stderr_path=s_result.stderr_path,
                    status=s_result.status,
                    error_message=s_result.error_message,
                )
                iter_steps.append(s_result)
                _flush_progress(state, state_path, "workload", si + 1, i)
                if s_result.status != RunStatus.COMPLETED:
                    logger.warning(
                        "Iteration %d step '%s' failed: %s",
                        iter_index,
                        step.id,
                        s_result.error_message,
                    )
                    iter_failed = True
                    break

            iter_duration = time.perf_counter() - iter_start
            iter_metrics: dict[str, float | None | list[float]] = {}
            for mdef in spec.metrics:
                target_step = next(
                    (s for s in iter_steps if s.step_id == mdef.step), None
                )
                if target_step is not None:
                    step_metrics = extract_metrics(
                        target_step.stdout_path, [mdef]
                    )
                    iter_metrics.update(step_metrics)
                else:
                    iter_metrics[mdef.name] = None

            iterations.append(
                IterationResult(
                    index=iter_index,
                    step_type=StepType.WORKLOAD,
                    steps=iter_steps,
                    duration_sec=iter_duration,
                    metrics=iter_metrics,
                )
            )


    # --- Teardown phase ---
    logger.info("Workload '%s': running teardown steps", spec.name)
    for step in spec.teardown:
        result = execute_step(step, params, global_timeout, log_dir)
        if result.status != RunStatus.COMPLETED:
            logger.warning(
                "Teardown step '%s' failed (non-fatal): %s",
                step.id,
                result.error_message,
            )

    # --- Environment ---
    environment = _get_environment(cgroup_ver=cgroup_ver, cgroup_def=spec.cgroup)

    total_duration = time.perf_counter() - overall_start

    return RunResult(
        kernel=os.uname().release,
        kernel_label=kernel_label,
        workload=spec.name,
        timestamp=timestamp,
        duration_sec=total_duration,
        status=run_status,
        iterations=iterations,
        environment=environment,
        params=params,
        error_message=run_error,
    )
