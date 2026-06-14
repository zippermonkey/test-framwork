"""Tests for kmtf.spec — workload spec loading and validation."""

import os
import tempfile

import pytest

from kmtf.spec import load_spec, resolve_params, substitute_params
from kmtf.types import (
    CgroupDef,
    MetricDef,
    ParamDef,
    Spec,
    SpecError,
    StepDef,
    StepType,
)


def _write_temp_spec(content: str) -> str:
    """Write *content* to a temporary .yaml file and return its path."""
    fd, path = tempfile.mkstemp(suffix=".yaml")
    os.write(fd, content.encode())
    os.close(fd)
    return path


def _try_remove(path: str) -> None:
    """Remove *path* if it exists; never raises."""
    try:
        os.unlink(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# load_spec tests
# ---------------------------------------------------------------------------


class TestLoadSpec:
    def test_load_valid_minimal_spec(self):
        path = _write_temp_spec(
            """\
name: minimal
description: A minimal workload
version: 1
run:
  steps:
    - id: hello
      run: echo hello
"""
        )
        try:
            spec = load_spec(path)
            assert spec.name == "minimal"
            assert spec.description == "A minimal workload"
            assert spec.version == 1
            assert len(spec.run_steps) == 1
            assert spec.run_steps[0].id == "hello"
            assert spec.run_steps[0].run == "echo hello"
            assert spec.timeout == 600
            assert spec.iterations == 1
            assert spec.warmup_iterations == 0
            assert spec.params == {}
            assert spec.cgroup is None
            assert spec.prepare == []
            assert spec.teardown == []
            assert spec.metrics == []
        finally:
            _try_remove(path)

    def test_load_full_spec(self):
        path = _write_temp_spec(
            r"""
name: full
description: A fully-populated workload
version: 1
params:
  num:
    type: int
    default: 42
    description: "the answer"
  ratio:
    type: float
    default: 0.5
cgroup:
  memory:
    max: 2G
    high: 1G
prepare:
  - id: setup
    run: ./setup.sh
    label: "Setup environment"
    timeout: 30
run:
  iterations: 5
  warmup_iterations: 2
  steps:
    - id: bench
      run: ./bench --num={num}
      label: "Main benchmark"
      timeout: 120
metrics:
  - name: ops_per_sec
    step: bench
    pattern: '(\d+\.?\d*) ops/sec'
    group: 1
    transform: "value * 2"
    unit: ops/sec
    aggregation: mean
teardown:
  - id: cleanup
    run: rm -rf /tmp/bench
timeout: 900
"""
        )
        try:
            spec = load_spec(path)
            assert spec.name == "full"
            assert spec.description == "A fully-populated workload"
            assert spec.version == 1
            assert spec.timeout == 900
            assert spec.iterations == 5
            assert spec.warmup_iterations == 2

            # params
            assert "num" in spec.params
            assert spec.params["num"].type == "int"
            assert spec.params["num"].default == 42
            assert spec.params["num"].description == "the answer"
            assert "ratio" in spec.params
            assert spec.params["ratio"].type == "float"
            assert spec.params["ratio"].default == 0.5

            # cgroup
            assert spec.cgroup is not None
            assert spec.cgroup.memory_max == "2G"
            assert spec.cgroup.memory_high == "1G"

            # prepare
            assert len(spec.prepare) == 1
            assert spec.prepare[0].id == "setup"
            assert spec.prepare[0].run == "./setup.sh"
            assert spec.prepare[0].label == "Setup environment"
            assert spec.prepare[0].timeout == 30

            # run steps
            assert len(spec.run_steps) == 1
            assert spec.run_steps[0].id == "bench"
            assert spec.run_steps[0].run == "./bench --num={num}"
            assert spec.run_steps[0].timeout == 120

            # metrics
            assert len(spec.metrics) == 1
            assert spec.metrics[0].name == "ops_per_sec"
            assert spec.metrics[0].step == "bench"
            assert spec.metrics[0].pattern == r"(\d+\.?\d*) ops/sec"
            assert spec.metrics[0].group == 1
            assert spec.metrics[0].transform == "value * 2"
            assert spec.metrics[0].unit == "ops/sec"
            assert spec.metrics[0].aggregation == "mean"

            # teardown
            assert len(spec.teardown) == 1
            assert spec.teardown[0].id == "cleanup"
        finally:
            _try_remove(path)

    # --- required field errors ---

    def test_load_missing_name(self):
        path = _write_temp_spec(
            """\
description: desc
version: 1
run:
  steps:
    - id: s
      run: echo
"""
        )
        try:
            with pytest.raises(SpecError, match="name: required field missing"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_missing_description(self):
        path = _write_temp_spec(
            """\
name: n
version: 1
run:
  steps:
    - id: s
      run: echo
"""
        )
        try:
            with pytest.raises(SpecError, match="description: required field missing"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_missing_version(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
run:
  steps:
    - id: s
      run: echo
"""
        )
        try:
            with pytest.raises(SpecError, match="version: required field missing"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_wrong_version(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 2
run:
  steps:
    - id: s
      run: echo
"""
        )
        try:
            with pytest.raises(SpecError, match="unsupported version 2"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_missing_run(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
"""
        )
        try:
            with pytest.raises(SpecError, match="run: required field missing"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_invalid_version_type(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: "one"
run:
  steps:
    - id: s
      run: echo
"""
        )
        try:
            with pytest.raises(SpecError, match="version: expected int"):
                load_spec(path)
        finally:
            _try_remove(path)

    # --- step validation ---

    def test_load_missing_step_id(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
run:
  steps:
    - run: echo
"""
        )
        try:
            with pytest.raises(SpecError, match=r"run\.steps\[0\]\.id: required field missing"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_missing_step_run(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
run:
  steps:
    - id: s
"""
        )
        try:
            with pytest.raises(SpecError, match=r"run\.steps\[0\]\.run: required field missing"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_duplicate_step_ids_in_run(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
run:
  steps:
    - id: dup
      run: echo a
    - id: dup
      run: echo b
"""
        )
        try:
            with pytest.raises(SpecError, match="duplicates id already used in run.steps"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_duplicate_step_ids_across_sections(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
prepare:
  - id: shared
    run: echo setup
run:
  steps:
    - id: shared
      run: echo bench
"""
        )
        try:
            with pytest.raises(SpecError, match="duplicates id already used in prepare"):
                load_spec(path)
        finally:
            _try_remove(path)

    # --- metric validation ---

    def test_load_metric_references_missing_step(self):
        path = _write_temp_spec(
            r"""
name: n
description: desc
version: 1
run:
  steps:
    - id: bench
      run: ./bench
metrics:
  - name: ops
    step: nosuch
    pattern: '(\d+)'
"""
        )
        try:
            with pytest.raises(SpecError, match="step 'nosuch' not found in run.steps"):
                load_spec(path)
        finally:
            _try_remove(path)

    # --- param validation ---

    def test_load_invalid_param_type(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
params:
  flag:
    type: bool
    default: true
run:
  steps:
    - id: s
      run: echo
"""
        )
        try:
            with pytest.raises(SpecError, match="invalid type 'bool'"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_valid_param_types(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
params:
  p_int:
    type: int
    default: 1
  p_float:
    type: float
    default: 1.5
  p_path:
    type: path
    default: /tmp/bench
  p_str:
    type: str
    default: hello
run:
  steps:
    - id: s
      run: echo
"""
        )
        try:
            spec = load_spec(path)
            assert spec.params["p_int"].type == "int"
            assert spec.params["p_int"].default == 1
            assert spec.params["p_float"].type == "float"
            assert spec.params["p_float"].default == 1.5
            assert spec.params["p_path"].type == "path"
            assert spec.params["p_path"].default == "/tmp/bench"
            assert spec.params["p_str"].type == "str"
            assert spec.params["p_str"].default == "hello"
        finally:
            _try_remove(path)

    # --- defaults ---

    def test_load_default_timeout(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
run:
  steps:
    - id: s
      run: echo
"""
        )
        try:
            spec = load_spec(path)
            assert spec.timeout == 600
        finally:
            _try_remove(path)

    def test_load_default_iterations(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
run:
  steps:
    - id: s
      run: echo
"""
        )
        try:
            spec = load_spec(path)
            assert spec.iterations == 1
            assert spec.warmup_iterations == 0
        finally:
            _try_remove(path)

    # --- edge cases ---

    def test_load_warmup_iterations_zero(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
run:
  warmup_iterations: 0
  steps:
    - id: s
      run: echo
"""
        )
        try:
            spec = load_spec(path)
            assert spec.warmup_iterations == 0
        finally:
            _try_remove(path)

    def test_load_cgroup_memory_max_only(self):
        path = _write_temp_spec(
            """\
name: n
description: desc
version: 1
run:
  steps:
    - id: s
      run: echo
cgroup:
  memory:
    max: 512M
"""
        )
        try:
            spec = load_spec(path)
            assert spec.cgroup is not None
            assert spec.cgroup.memory_max == "512M"
            assert spec.cgroup.memory_high is None
        finally:
            _try_remove(path)

    def test_load_empty_file(self):
        path = _write_temp_spec("")
        try:
            with pytest.raises(SpecError, match="empty"):
                load_spec(path)
        finally:
            _try_remove(path)

    def test_load_spec_from_file(self):
        """Load the real specs/leveldb.yaml fixture."""
        spec = load_spec("specs/leveldb.yaml")
        assert spec.name == "leveldb"
        assert spec.description == "LevelDB sequential write + random read benchmark"
        assert spec.version == 1
        assert spec.iterations == 3
        assert spec.warmup_iterations == 1
        assert spec.timeout == 1200
        assert len(spec.params) == 2
        assert spec.params["num_rows"].type == "int"
        assert spec.params["num_rows"].default == 1000000
        assert spec.params["db_path"].type == "path"
        assert spec.params["db_path"].default == "/mnt/bench/leveldb"
        assert spec.cgroup is not None
        assert spec.cgroup.memory_max == "4G"
        assert len(spec.prepare) == 2
        assert len(spec.run_steps) == 2
        assert len(spec.metrics) == 2
        assert len(spec.teardown) == 1


# ---------------------------------------------------------------------------
# resolve_params tests
# ---------------------------------------------------------------------------


class TestResolveParams:
    def test_resolve_params(self):
        spec = Spec(
            name="n",
            description="desc",
            version=1,
            params={
                "num": ParamDef(type="int", default=42),
                "path": ParamDef(type="path", default="/tmp/x"),
            },
            run_steps=[StepDef(id="s", run="echo")],
        )
        result = resolve_params(spec)
        assert result == {"num": 42, "path": "/tmp/x"}

    def test_resolve_params_empty(self):
        spec = Spec(
            name="n",
            description="desc",
            version=1,
            run_steps=[StepDef(id="s", run="echo")],
        )
        result = resolve_params(spec)
        assert result == {}

    def test_resolve_params_none_default(self):
        """None defaults are passed through as-is."""
        spec = Spec(
            name="n",
            description="desc",
            version=1,
            params={
                "opt": ParamDef(type="str", default=None),
            },
            run_steps=[StepDef(id="s", run="echo")],
        )
        result = resolve_params(spec)
        assert result == {"opt": None}


# ---------------------------------------------------------------------------
# substitute_params tests
# ---------------------------------------------------------------------------


class TestSubstituteParams:
    def test_substitute_params_basic(self):
        result = substitute_params("hello {name}", {"name": "world"})
        assert result == "hello world"

    def test_substitute_params_multiple(self):
        result = substitute_params(
            "{greeting} {target} from {sender}",
            {"greeting": "Hi", "target": "Alice", "sender": "Bob"},
        )
        assert result == "Hi Alice from Bob"

    def test_substitute_params_int_value(self):
        result = substitute_params("--num={count}", {"count": 42})
        assert result == "--num=42"

    def test_substitute_params_missing_key(self):
        with pytest.raises(SpecError, match="Unknown parameter '{missing}'"):
            substitute_params("use {missing}", {"present": "val"})

    def test_substitute_params_no_placeholders(self):
        result = substitute_params("plain text", {"a": 1})
        assert result == "plain text"

    def test_substitute_params_empty_template(self):
        result = substitute_params("", {"a": 1})
        assert result == ""

    def test_substitute_params_double_braces_escape(self):
        """Literal { and } via double-brace escaping."""
        result = substitute_params("echo '{{literal}}' {key}", {"key": "val"})
        assert result == "echo '{literal}' val"

    def test_substitute_params_repeated_key(self):
        result = substitute_params("{x} {x} {x}", {"x": "a"})
        assert result == "a a a"
