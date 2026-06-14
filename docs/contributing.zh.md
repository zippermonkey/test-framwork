# KMTF 贡献指南

## 环境设置

### 前提条件

- Python 3.10 或更高版本
- Linux 系统（cgroup、grub 和 systemd 集成是 Linux 特有的）
- campaign 模式需要 root 权限（cgroup 写入和 grub 操作需要 root）

### 开发环境

```bash
# Clone
git clone <repo-url> kmtf
cd kmtf

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install in editable mode with dev dependencies
pip install -e ".[dev]"
```

### 运行测试

```bash
# All tests
pytest

# Specific test file
pytest tests/test_spec.py

# With verbose output
pytest -v

# Single test
pytest tests/test_spec.py::test_load_spec_basic
```

### 代码检查

```bash
ruff check src/
```

### 类型检查

```bash
mypy src/
```

---

## 项目约定

### 语言

- Python 3.10+ 是最低版本要求。不使用更高版本 Python 的特性。
- 每个模块顶部添加 `from __future__ import annotations` — 启用 PEP 604（`X | None`）和类型注解中的前向引用，无运行时开销。
- 所有公共函数和方法都需要类型注解。项目目标是 mypy strict 兼容。

### 数据模型

- **数据使用 dataclass，不使用 ORM**。所有结构化数据使用 `@dataclass`，可变字段使用默认工厂函数（`field(default_factory=list)`、`field(default_factory=dict)`）。
- Dataclass 字段刻意保持简单 — 没有自定义 `__init__`，没有属性描述符，没有元类。dataclass 是记录，不是带有行为的对象。
- `types.py` 模块是所有类型的唯一数据源。其他模块从 `kmtf.types` 导入类型。

### 错误处理

- **`KMTFError` 基类** — 所有框架异常都继承自它。
- 特定领域的子类：
  - `SpecError` — spec YAML 解析/验证失败。
  - `ConfigError` — campaign 配置解析/验证失败。
  - `StepError` — 步骤执行失败（已定义，当前未抛出）。
  - `CgroupError` — cgroup 文件系统操作失败。
  - `CampaignError` — 致命的 campaign 级别失败。
- 非致命错误**记录为警告**，不抛出异常。适用于：
  - Cgroup 不可用或写入失败。
  - 单个指标提取失败（一个错误的指标不会中止运行）。
  - Teardown 步骤失败。
  - Campaign 结束时 systemctl disable 失败。
- 错误消息包含 spec/config 验证的**字段路径**（例如 `"metrics[2].step 'fillseq' not found in run.steps"`）。

### 日志

- 每个模块使用 `logger = logging.getLogger(__name__)`。
- 日志格式：`%(asctime)s [%(levelname)s] %(message)s`。
- 日志级别：
  - `DEBUG`：步骤命令、指标提取详情、cgroup 写入。
  - `INFO`：运行开始/结束、campaign 状态转换、cgroup 创建。
  - `WARNING`：非致命错误（cgroup 不可用、指标匹配为空、teardown 失败）。
  - `ERROR`：运行失败、campaign 致命错误、内核不匹配。
- CLI 在 `main()` 中配置根日志记录器；库代码假定日志记录器可用。

### 导入

- 标准库优先，然后是第三方库，最后是本地的（`kmtf.*`）。
- 包内使用相对导入（`from .types import ...`）。
- 避免循环导入：`store.py` 在 `_deserialize_run` 内部使用局部导入，以避免模块级别对 `types.py` 的循环依赖。

### 代码风格

- 行长度：100 个字符（在 `pyproject.toml` 的 `[tool.ruff]` 下配置）。
- Ruff 规则：`E`（pycodestyle 错误）、`F`（pyflakes）、`I`（isort）、`W`（pycodestyle 警告）。
- 除 ruff 外不配置其他格式化工具；保持代码朴素可读。

---

## 添加新模块

### 放置位置

新模块放在 `src/kmtf/` 中。每个模块只负责一项职责 — 如果你添加的内容不属于任何现有模块，它可能应该有自己的文件。

### 命名

- 模块文件：`src/kmtf/<name>.py`（小写，下划线分隔）。
- 不使用 `__init__.py` 的花招 — `kmtf/__init__.py` 仅从 `types.py` 重新导出公共 API。

### 导入内容

```python
from __future__ import annotations

import logging
from typing import ...

from .types import ...  # for types

logger = logging.getLogger(__name__)
```

### 在 `__init__.py` 中注册

仅 `types.py` 中的符号从 `__init__.py` 导出。新类型放在 `types.py` 中，而不是新模块中。如果模块提供了应该属于公共 API 的函数，则通过其模块路径访问（例如 `kmtf.runner.run_workload`）。CLI 是主要消费者 — 它直接从每个模块导入。

---

## 添加测试

### 文件命名

- 测试文件：`tests/test_<module>.py`。
- 测试 fixtures：`tests/fixtures/`（YAML 文件、示例输出等）。
- 测试函数：`test_<what_it_tests>`。

### 工具

- **pytest** 是唯一的测试运行器。不使用 unittest.TestCase，不使用 nose。
- 使用 `tmp_path` fixture 创建临时文件和目录。
- 使用 `monkeypatch` 进行环境操作。
- 使用 `capsys` 断言 stdout/stderr。

### 测试理念

测试真实行为，而非实现细节：

- **应该做**：传入 spec YAML 字符串，调用 `load_spec`，断言返回的 `Spec` 字段。
- **不应该做**：断言 `_parse_param` 被调用了 N 次。

spec/config 测试模式：

```python
def test_load_spec_valid():
    """Arrange: write a minimal valid YAML file."""
    spec_yaml = """
name: test
description: desc
version: 1
run:
  steps:
    - id: step1
      run: echo hello
"""
    path = tmp_path / "spec.yaml"
    path.write_text(spec_yaml)

    """Act: load it."""
    spec = load_spec(str(path))

    """Assert: check the result."""
    assert spec.name == "test"
    assert spec.version == 1
    assert len(spec.run_steps) == 1
    assert spec.run_steps[0].id == "step1"
```

runner 测试模式：

```python
def test_execute_step_success(tmp_path):
    """Arrange: define a step that echoes."""
    step = StepDef(id="test", run="echo hello")
    log_dir = str(tmp_path / "logs")

    """Act: execute it."""
    result = execute_step(step, {}, timeout=30, log_dir=log_dir)

    """Assert: check the result and log files."""
    assert result.status == RunStatus.COMPLETED
    assert result.exit_code == 0
    assert Path(result.stdout_path).read_text().strip() == "hello"
```

store 测试模式：

```python
def test_insert_and_query(tmp_path):
    """Arrange: create a RunResult."""
    db_path = str(tmp_path / "test.db")

    """Act: insert and query."""
    insert(result, db_path=db_path)
    results = query(db_path=db_path)

    """Assert."""
    assert len(results) == 1
    assert results[0].workload == result.workload
```

### 测试内容

- **验证路径**：有效输入 → 成功，无效输入 → 明确的错误消息。
- **边界情况**：空值、零次迭代、缺失可选字段、边界值。
- **错误恢复**：非致命失败产生警告，不抛出异常。
- **数据往返**：insert → query 返回等效数据。

### 运行部分测试

```bash
# One file
pytest tests/test_spec.py

# One test
pytest tests/test_spec.py::test_load_spec_missing_name

# Tests matching a pattern
pytest -k "spec"
```

---

## Spec 开发

### 编写良好的 Spec

工作负载 spec 是基准测试的声明式定义。遵循以下原则：

1. **自包含**：spec 应完整描述基准测试。任何阅读者都应理解测量内容和方法。
2. **显式隔离**：使用 `prepare` 步骤设置测试环境 — 挂载 tmpfs、清除缓存、克隆依赖。不要依赖预先存在的系统状态。
3. **清理 teardown**：始终在 `teardown` 步骤中清理。对可能无害失败的清理命令使用 `|| true`。
4. **尽可能幂等的步骤**：prepare 步骤应可以安全地重复运行（例如 `mkdir -p`、带错误抑制的 `mount`）。

### 最小 Spec 模板

```yaml
name: my-workload
description: Description of what this workload measures
version: 1

params:
  num_items:
    type: int
    default: 100000
    description: "Number of items to process"

run:
  iterations: 3
  warmup_iterations: 1
  steps:
    - id: benchmark
      run: my_benchmark --count={num_items}
      label: "Main benchmark"
      timeout: 300

metrics:
  - name: throughput
    step: benchmark
    pattern: "Throughput: (\d+\.?\d*) ops/sec"
    group: 1
    unit: ops/sec
    aggregation: mean
```

### 指标模式技巧

- **在编写 spec 之前**，用真实的基准测试输出**测试你的正则表达式**。交互式地使用 `grep -oP 'pattern'` 或 Python 的 `re.findall`。
- 当输出在一行中有多个数字时，**使用非贪婪量词**：`"latency: (\d+\.?\d*)"` 而不是 `"latency: (.*)"`。
- **优先使用具体模式**：`"fillseq.*: (\d+\.?\d*) micros/op"` 比 `"(\d+\.?\d*) micros/op"` 更好，因为不会意外匹配到其他行。
- 对你想要的值**使用 `group: 1`**。组从 1 开始索引。
- **使用 `transform` 进行单位转换**：`"1 / value * 1_000_000"` 将 micros/op 转换为 ops/sec。
- 当基准测试输出每线程或每阶段的值时，**使用 `aggregation: mean`**。`first` 是默认值，适用于单值输出。
- **安全的转换函数**：transform 表达式中仅 `abs`、`round`、`min`、`max` 可用（外加 `value` 本身）。

### 测试 Spec

在运行完整 campaign 之前，使用直接运行模式测试你的 spec：

```bash
# Quick validation (parses spec, checks for errors):
python -c "from kmtf.spec import load_spec; load_spec('specs/my_workload.yaml')"

# Single run (no kernel switching):
kmtf run --spec specs/my_workload.yaml

# With debug output:
kmtf -v run --spec specs/my_workload.yaml

# Check the result:
cat results/*/my_workload/*/result.json | python -m json.tool
```

### 常见陷阱

- **步骤 id 冲突**：prepare、run.steps 和 teardown 中的所有步骤 id 必须唯一。
- **指标 `step` 引用**：指标只能引用 `run.steps` 中的步骤，不能引用 prepare 或 teardown 步骤。
- **超时继承**：没有 `timeout` 的步骤继承全局 `timeout`。为你知道耗时比默认值更长或更短的步骤设置每步超时。
- **Cgroup 限制是建议性的**：如果 cgroup 不可用，基准测试将在没有资源隔离的情况下运行。这是有意为之（NFR-6）。
- **Shell 命令以 `shell=True` 运行**：使用 shell 语法（`&&`、`|`、`$()`）。确保对包含空格的变量和路径加引号。
- **Teardown 始终运行**：即使 prepare 失败或工作负载中止，teardown 步骤也会执行。设计 teardown 步骤时，无论 prepare 是否成功，都要保证其安全性。
