"""Workload spec loading and validation."""


import os
import string
from typing import Any

import yaml

from .types import (
    CgroupDef,
    MetricDef,
    ParamDef,
    Spec,
    SpecError,
    StepDef,
)

_VALID_PARAM_TYPES = frozenset({"int", "float", "path", "str"})


def _ensure_str(raw: Any, path: str) -> str:
    if not isinstance(raw, str):
        raise SpecError(f"{path}: expected string, got {type(raw).__name__}")
    return raw


def _ensure_int(raw: Any, path: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise SpecError(f"{path}: expected int, got {type(raw).__name__}")
    return raw


def _ensure_dict(raw: Any, path: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise SpecError(f"{path}: expected dict, got {type(raw).__name__}")
    return raw


def _optional_int(raw: dict[str, Any], key: str, path: str, default: int) -> int:
    if key not in raw:
        return default
    val = raw[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise SpecError(f"{path}.{key}: expected int, got {type(val).__name__}")
    return val


def _parse_param(name: str, raw: Any, path: str) -> ParamDef:
    if not isinstance(raw, dict):
        raise SpecError(f"{path}: expected dict for param '{name}', got {type(raw).__name__}")

    ptype = raw.get("type")
    if ptype is None:
        raise SpecError(f"{path}.type: required field missing")
    if not isinstance(ptype, str):
        raise SpecError(f"{path}.type: expected string, got {type(ptype).__name__}")
    if ptype not in _VALID_PARAM_TYPES:
        raise SpecError(
            f"{path}.type: invalid type '{ptype}', must be one of: {', '.join(sorted(_VALID_PARAM_TYPES))}"
        )

    if "default" not in raw:
        raise SpecError(f"{path}.default: required field missing")

    description = raw.get("description", "")
    if not isinstance(description, str):
        raise SpecError(f"{path}.description: expected string, got {type(description).__name__}")

    return ParamDef(type=ptype, default=raw["default"], description=description)


def _parse_step(raw: Any, path: str) -> StepDef:
    if not isinstance(raw, dict):
        raise SpecError(f"{path}: expected dict, got {type(raw).__name__}")

    if "id" not in raw:
        raise SpecError(f"{path}.id: required field missing")
    step_id = _ensure_str(raw["id"], f"{path}.id")

    if "run" not in raw:
        raise SpecError(f"{path}.run: required field missing (step '{step_id}')")
    run = _ensure_str(raw["run"], f"{path}.run")

    label = raw.get("label", "")
    if not isinstance(label, str):
        raise SpecError(f"{path}.label: expected string, got {type(label).__name__}")

    timeout = raw.get("timeout")
    if timeout is not None:
        if isinstance(timeout, bool) or not isinstance(timeout, int):
            raise SpecError(f"{path}.timeout: expected int, got {type(timeout).__name__}")
        if timeout <= 0:
            raise SpecError(f"{path}.timeout: must be positive, got {timeout}")

    return StepDef(id=step_id, run=run, label=label, timeout=timeout)


def _parse_cgroup(raw: Any, path: str) -> CgroupDef:
    if not isinstance(raw, dict):
        raise SpecError(f"{path}: expected dict, got {type(raw).__name__}")

    memory_max = raw.get("memory", {}).get("max") if isinstance(raw.get("memory"), dict) else None
    if memory_max is not None and not isinstance(memory_max, str):
        raise SpecError(f"{path}.memory.max: expected string, got {type(memory_max).__name__}")

    memory_high = raw.get("memory", {}).get("high") if isinstance(raw.get("memory"), dict) else None
    if memory_high is not None and not isinstance(memory_high, str):
        raise SpecError(f"{path}.memory.high: expected string, got {type(memory_high).__name__}")

    return CgroupDef(memory_max=memory_max, memory_high=memory_high)


def _parse_metric(raw: Any, index: int, run_step_ids: set[str]) -> MetricDef:
    path = f"metrics[{index}]"
    if not isinstance(raw, dict):
        raise SpecError(f"{path}: expected dict, got {type(raw).__name__}")

    if "name" not in raw:
        raise SpecError(f"{path}.name: required field missing")
    name = _ensure_str(raw["name"], f"{path}.name")

    if "step" not in raw:
        raise SpecError(f"{path}.step: required field missing (metric '{name}')")
    step = _ensure_str(raw["step"], f"{path}.step")

    # parser and pattern are mutually exclusive
    has_pattern = "pattern" in raw
    has_parser = "parser" in raw
    if not has_pattern and not has_parser:
        raise SpecError(
            f"{path}: either 'pattern' or 'parser' is required (metric '{name}')"
        )
    if has_pattern and has_parser:
        raise SpecError(
            f"{path}: 'pattern' and 'parser' are mutually exclusive (metric '{name}')"
        )

    pattern = ""
    if has_pattern:
        pattern = _ensure_str(raw["pattern"], f"{path}.pattern")

    parser_path: str | None = None
    if has_parser:
        parser_path = _ensure_str(raw["parser"], f"{path}.parser")
        if not parser_path.endswith(".py"):
            raise SpecError(
                f"{path}.parser: must be a .py file path, got '{parser_path}'"
            )

    group = raw.get("group", 1)
    if isinstance(group, bool) or not isinstance(group, int):
        raise SpecError(f"{path}.group: expected int, got {type(group).__name__}")
    if group < 0:
        raise SpecError(f"{path}.group: must be >= 0, got {group}")

    transform = raw.get("transform")
    if transform is not None and not isinstance(transform, str):
        raise SpecError(f"{path}.transform: expected string, got {type(transform).__name__}")

    unit = raw.get("unit", "")
    if not isinstance(unit, str):
        raise SpecError(f"{path}.unit: expected string, got {type(unit).__name__}")

    aggregation = raw.get("aggregation", "first")
    if not isinstance(aggregation, str):
        raise SpecError(f"{path}.aggregation: expected string, got {type(aggregation).__name__}")
    if aggregation not in ("first", "mean", "median", "last", "all"):
        raise SpecError(
            f"{path}.aggregation: invalid value '{aggregation}', must be one of: first, mean, median, last, all"
        )

    if step not in run_step_ids:
        raise SpecError(f"{path}.step '{step}' not found in run.steps")

    return MetricDef(
        name=name,
        step=step,
        pattern=pattern,
        group=group,
        transform=transform,
        unit=unit,
        aggregation=aggregation,
        parser=parser_path,
    )


def load_spec(path: str) -> Spec:
    """Load and validate a workload spec from a YAML file.

    Raises SpecError on any validation failure.
    """
    try:
        with open(path, "r") as fh:
            raw = yaml.safe_load(fh)
    except FileNotFoundError:
        raise SpecError(f"spec file not found: {path}")
    except yaml.YAMLError as exc:
        raise SpecError(f"YAML parse error in {path}: {exc}")

    if raw is None:
        raise SpecError(f"spec file is empty: {path}")

    raw_dict = _ensure_dict(raw, "<root>")

    # --- required top-level fields ---
    for field in ("name", "description", "version", "run"):
        if field not in raw_dict:
            raise SpecError(f"{field}: required field missing")

    spec_name = _ensure_str(raw_dict["name"], "name")
    spec_desc = _ensure_str(raw_dict["description"], "description")
    spec_version = _ensure_int(raw_dict["version"], "version")

    if spec_version != 1:
        raise SpecError(f"version: unsupported version {spec_version} (only version 1 is supported)")

    run_raw = _ensure_dict(raw_dict["run"], "run")

    # --- params (optional) ---
    params: dict[str, ParamDef] = {}
    if "params" in raw_dict:
        params_raw = raw_dict["params"]
        if not isinstance(params_raw, dict):
            raise SpecError(f"params: expected dict, got {type(params_raw).__name__}")
        for pname, pdef in params_raw.items():
            params[pname] = _parse_param(pname, pdef, f"params.{pname}")

    # --- cgroup (optional) ---
    cgroup: CgroupDef | None = None
    if "cgroup" in raw_dict and raw_dict["cgroup"] is not None:
        cgroup = _parse_cgroup(raw_dict["cgroup"], "cgroup")

    # --- prepare (optional) ---
    prepare: list[StepDef] = []
    if "prepare" in raw_dict:
        prepare_raw = raw_dict["prepare"]
        if prepare_raw is not None:
            if not isinstance(prepare_raw, list):
                raise SpecError(f"prepare: expected list, got {type(prepare_raw).__name__}")
            for i, step_raw in enumerate(prepare_raw):
                prepare.append(_parse_step(step_raw, f"prepare[{i}]"))

    # --- run.steps (required) ---
    run_steps: list[StepDef] = []
    if "steps" not in run_raw:
        raise SpecError("run.steps: required field missing")
    steps_raw = run_raw["steps"]
    if not isinstance(steps_raw, list):
        raise SpecError(f"run.steps: expected list, got {type(steps_raw).__name__}")
    for i, step_raw in enumerate(steps_raw):
        run_steps.append(_parse_step(step_raw, f"run.steps[{i}]"))

    # --- teardown (optional) ---
    teardown: list[StepDef] = []
    if "teardown" in raw_dict:
        teardown_raw = raw_dict["teardown"]
        if teardown_raw is not None:
            if not isinstance(teardown_raw, list):
                raise SpecError(f"teardown: expected list, got {type(teardown_raw).__name__}")
            for i, step_raw in enumerate(teardown_raw):
                teardown.append(_parse_step(step_raw, f"teardown[{i}]"))

    # --- validate all step.id unique across prepare + run.steps + teardown ---
    seen_ids: dict[str, str] = {}  # step_id -> source path
    for step in prepare:
        if step.id in seen_ids:
            raise SpecError(
                f"prepare step '{step.id}' duplicates id already used in {seen_ids[step.id]}"
            )
        seen_ids[step.id] = "prepare"
    for step in run_steps:
        if step.id in seen_ids:
            raise SpecError(
                f"run.steps step '{step.id}' duplicates id already used in {seen_ids[step.id]}"
            )
        seen_ids[step.id] = "run.steps"
    for step in teardown:
        if step.id in seen_ids:
            raise SpecError(
                f"teardown step '{step.id}' duplicates id already used in {seen_ids[step.id]}"
            )
        seen_ids[step.id] = "teardown"

    # --- run.iterations / run.warmup_iterations ---
    iterations = _optional_int(run_raw, "iterations", "run", 1)
    if iterations < 1:
        raise SpecError(f"run.iterations: must be >= 1, got {iterations}")
    warmup_iterations = _optional_int(run_raw, "warmup_iterations", "run", 0)
    if warmup_iterations < 0:
        raise SpecError(f"run.warmup_iterations: must be >= 0, got {warmup_iterations}")

    # --- metrics ---
    run_step_ids: set[str] = {s.id for s in run_steps}
    metrics: list[MetricDef] = []
    if "metrics" in raw_dict:
        metrics_raw = raw_dict["metrics"]
        if metrics_raw is not None:
            if not isinstance(metrics_raw, list):
                raise SpecError(f"metrics: expected list, got {type(metrics_raw).__name__}")
            for i, mraw in enumerate(metrics_raw):
                metrics.append(_parse_metric(mraw, i, run_step_ids))

    # Resolve parser paths relative to the spec file's directory,
    # so they work regardless of CWD (e.g. when running under systemd).
    spec_dir = os.path.dirname(os.path.abspath(path))
    for m in metrics:
        if m.parser is not None:
            if not os.path.isabs(m.parser):
                m.parser = os.path.normpath(os.path.join(spec_dir, m.parser))
    # --- timeout ---
    timeout = raw_dict.get("timeout", 600)
    if isinstance(timeout, bool) or not isinstance(timeout, int):
        raise SpecError(f"timeout: expected int, got {type(timeout).__name__}")
    if timeout <= 0:
        raise SpecError(f"timeout: must be positive, got {timeout}")
    return Spec(
        name=spec_name,
        description=spec_desc,
        version=spec_version,
        params=params,
        cgroup=cgroup,
        prepare=prepare,
        run_steps=run_steps,
        iterations=iterations,
        warmup_iterations=warmup_iterations,
        metrics=metrics,
        teardown=teardown,
        timeout=timeout,
    )


def resolve_params(spec: Spec) -> dict[str, object]:
    """Return a flat dict of {param_name: default_value} from the spec's params."""
    return {name: pdef.default for name, pdef in spec.params.items()}


class _SafeFormatter(string.Formatter):
    """Formatter that raises SpecError on missing keys instead of KeyError."""

    def __init__(self, param_keys: set[str]) -> None:
        super().__init__()
        self._param_keys = param_keys

    def get_field(self, field_name: str, args: list[object], kwargs: dict[str, object]) -> Any:
        if field_name not in self._param_keys:
            raise SpecError(f"Unknown parameter '{{{field_name}}}' in template")
        return super().get_field(field_name, args, kwargs)


def substitute_params(template: str, params: dict[str, object]) -> str:
    """Replace {param_name} placeholders in *template* with values from *params*.

    Raises SpecError if a placeholder references a key not in *params*.
    """
    formatter = _SafeFormatter(set(params.keys()))
    return formatter.vformat(template, [], params)
