# 为 KMTF 做贡献

## 开发环境设置

### 前提条件

- Python 3.10 或更高版本（最低版本；不使用后续 Python 版本的新特性）。
- Linux 系统 — cgroup、grub 和 systemd 集成是 Linux 特有的。
- 测试活动模式需要 root 权限（cgroup 写入、`grub-set-default`、`reboot` 需要 root）。非 root 用户可在无 cgroup 隔离的情况下运行 `kmtf run`。

### 克隆与安装

```bash
# 克隆仓库
git clone <repo-url> kmtf
cd kmtf

# 创建虚拟环境
python3 -m venv .venv
source .venv/bin/activate

# 以可编辑模式安装，含开发依赖
pip install -e ".[dev]"
```

`[dev]` 额外安装：
- `mypy>=1.0` — 静态类型检查
- `ruff>=0.1` — 代码检查与导入排序
- `pytest>=7.0` — 测试运行器

### 验证安装

```bash
kmtf --help
```

## 运行测试

### 完整测试套件

```bash
pytest
```

### 特定文件

```bash
pytest tests/test_spec.py
```

### 单个测试

```bash
pytest tests/test_spec.py::test_load_spec_basic
```

### 模式匹配

```bash
# 所有名称中含 "spec" 的测试
pytest -k "spec"

# 所有名称中含 "error" 的测试
pytest -k "error"
```

### 详细输出

```bash
pytest -v
```

## 代码检查

```bash
ruff check src/
```

Ruff 在 `pyproject.toml` 中配置了规则 `E`（pycodestyle 错误）、`F`（pyflakes）、`I`（isort）和 `W`（pycodestyle 警告）。行长度为 100 个字符。

自动修复问题：

```bash
ruff check --fix src/
```

## 类型检查

```bash
mypy src/
```

项目目标是与 mypy 严格兼容。每个公共函数都有类型注解。每个模块中均使用 `from __future__ import annotations` 以启用 PEP 604（`X | None`）语法和前向引用，且无运行时开销。

## 项目约定

### Python 版本

- **Python 3.10+** 是最低版本要求。
- 每个模块顶部添加 `from __future__ import annotations` — 启用 PEP 604（`X | None`）以及类型注解中的前向引用，无运行时开销。
- 所有公共函数和方法都要有类型注解。

### 数据模型

- **数据类用于数据**。所有结构化数据都使用 `@dataclass`，可变字段使用默认工厂：
  ```python
  from dataclasses import dataclass, field

  @dataclass
  class Spec:
      name: str
      params: dict[str, ParamDef] = field(default_factory=dict)
      prepare: list[StepDef] = field(default_factory=list)
  ```
- 数据类字段有意保持简单 — 无自定义 `__init__`、无属性描述符、无元类。数据类是记录，不是带行为的对象。
- `types.py` 模块是所有类型的唯一数据源。每个其他模块从 `kmtf.types` 导入类型。
- 按约定不可变：结果类型（`StepResult`、`IterationResult`、`RunResult`）在构造后从不修改。运行器用修正后的字段重新构建它们，而不是原地修改。

### 错误处理

- **`KMTFError` 基础类** — 所有框架异常均继承自它。捕获 `KMTFError` 可处理任何框架错误。
- 领域特定的子类（全部在 `types.py` 中）：
  - `SpecError(KMTFError)` — 规格文件 YAML 解析/验证失败。
  - `ConfigError(KMTFError)` — 测试活动配置解析/验证失败。
  - `StepError(KMTFError)` — 步骤执行失败（已定义，当前未触发）。
  - `CgroupError(KMTFError)` — cgroup 文件系统操作失败（内部捕获）。
  - `CampaignError(KMTFError)` — 致命的活动级失败。
- **非致命错误记录为警告**，从不抛出。这适用于：
  - Cgroup 不可用或写入失败。
  - 单个指标提取失败（一个坏的指标不会中止运行）。
  - Teardown 步骤失败。
  - 测试活动结束时的 `systemctl disable` 失败。
- 错误消息包含规格/配置验证的**字段路径**：
  ```
  SpecError: metrics[2].step 'fillseq' not found in run.steps
  ConfigError: campaign.order[3]: label 'memreclaim' not found in kernels
  ```

### 日志记录

- 每个模块使用 `logger = logging.getLogger(__name__)`。
- 日志格式：`%(asctime)s [%(levelname)s] %(message)s`。
- 按约定划分的日志级别：
  - `DEBUG`：步骤命令、指标提取细节、cgroup 写入、状态保存。
  - `INFO`：运行开始/结束、测试活动状态转换、cgroup 创建、内核验证。
  - `WARNING`：非致命错误（cgroup 不可用、指标匹配为空、teardown 失败）。
  - `ERROR`：运行失败、测试活动致命错误、内核不匹配。
- CLI 在 `main()` 中通过 `logging.basicConfig` 配置根日志记录器。库代码假定日志记录器可用但不配置它。

### 导入

- **顺序**：标准库优先，然后是第三方库，最后是本地的（`kmtf.*`）。Ruff 的 isort（`I` 规则）强制执行此规则。
- 包内使用**相对导入**：
  ```python
  from .types import Spec, SpecError
  from .spec import load_spec
  ```
- **避免循环导入**：`store.py` 在 `_deserialize_run` 内部使用本地导入以避免与 `types.py` 的模块级循环依赖：
  ```python
  def _deserialize_run(data: dict) -> RunResult:
      from .types import (  # noqa: PLC0415
          IterationResult, RunResult, RunStatus, StepResult, StepType,
      )
      ...
  ```

### 代码风格

- **行长度**：100 字符（在 `pyproject.toml` 中的 `[tool.ruff]` 下配置）。
- **Ruff 规则**：`E`（pycodestyle 错误）、`F`（pyflakes）、`I`（isort）、`W`（pycodestyle 警告）。在 `[tool.ruff.lint] select` 中选择。
- 未配置单独格式化器（如 black）—— 保持代码朴实可读。
- 目标 Python 版本：`py310`（在 `[tool.ruff] target-version` 中设置）。

### `__init__.py` 无花招

`kmtf/__init__.py` 仅从 `types.py` 重新导出公共 API。模块功能通过模块路径访问（例如 `kmtf.runner.run_workload`、`kmtf.store.query`）。CLI 直接从每个模块导入 — 它是主要消费者。

---

## 添加新模块

### 位置

新模块放在 `src/kmtf/` 中。每个模块保持单一职责 — 如果你要添加的内容不属于任何现有模块，它可能值得拥有自己的文件。

### 命名

- 模块文件：`src/kmtf/<name>.py` — 小写，下划线分隔。
- 除非添加新类型，否则无需修改 `__init__.py`。

### 模板代码

```python
"""单行模块用途说明。"""

from __future__ import annotations

import logging
from typing import ...

from .types import ...

logger = logging.getLogger(__name__)
```

### 添加新类型

新的数据类、枚举或异常放在 `src/kmtf/types.py` 中 — 而不是新模块中。将符号添加到 `__init__.py` 中的 `__all__` 使其成为公共 API 的一部分。

### 注册

只有 `types.py` 的符号从 `__init__.py` 导出。如果模块提供应成为公共 API 的函数，则通过其模块路径访问。CLI 是主要消费者 — 它直接从每个模块导入：

```python
# 在 cli.py 中
from .runner import run_workload
from .store import insert
```

### 连接到 CLI

在 `cli.main()` 中添加新的子解析器，以及遵循现有模式（`cmd_<name>`）的处理函数。处理函数接收 `argparse.Namespace` 并返回 `None`。

---

## 测试模式

### 文件命名

- 测试文件：`tests/test_<module>.py`
- 测试夹具：`tests/fixtures/`（YAML 文件、示例输出等）
- 测试函数：`test_<what_it_tests>`

### 工具

- **pytest** 是唯一的测试运行器。不使用 `unittest.TestCase`，不使用 nose。
- 使用 `tmp_path` 夹具创建临时文件和目录（自动清理）。
- 使用 `monkeypatch` 进行环境操作。
- 使用 `capsys` 进行 stdout/stderr 断言。

### 测试理念

测试真实行为，而非实现细节：

- **应该做**：提供规格 YAML 字符串，调用 `load_spec`，断言返回的 `Spec` 字段。
- **不应该做**：断言 `_parse_param` 被调用了 N 次（它是私有的）。

### 测试规格（验证）

```python
from kmtf.spec import load_spec
from kmtf.types import SpecError

def test_load_spec_valid(tmp_path):
    """一个最小有效规格应该能无错误加载。"""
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

    spec = load_spec(str(path))

    assert spec.name == "test"
    assert spec.version == 1
    assert len(spec.run_steps) == 1
    assert spec.run_steps[0].id == "step1"

def test_load_spec_missing_name(tmp_path):
    """缺少必需字段应该触发 SpecError。"""
    spec_yaml = """
description: desc
version: 1
run:
  steps:
    - id: step1
      run: echo hello
"""
    path = tmp_path / "spec.yaml"
    path.write_text(spec_yaml)

    with pytest.raises(SpecError, match="name: required field missing"):
        load_spec(str(path))

def test_load_spec_duplicate_step_ids(tmp_path):
    """跨阶段的重复步骤 id 应该触发 SpecError。"""
    spec_yaml = """
name: test
description: desc
version: 1
prepare:
  - id: dup
    run: echo prepare
run:
  steps:
    - id: dup
      run: echo run
"""
    path = tmp_path / "spec.yaml"
    path.write_text(spec_yaml)

    with pytest.raises(SpecError, match="duplicates id"):
        load_spec(str(path))
```

### 测试运行器

```python
from kmtf.runner import execute_step
from kmtf.types import StepDef, RunStatus
from pathlib import Path

def test_execute_step_success(tmp_path):
    """成功步骤应返回 COMPLETED 并捕获输出。"""
    step = StepDef(id="test", run="echo hello")
    log_dir = str(tmp_path / "logs")

    result = execute_step(step, {}, timeout=30, log_dir=log_dir)

    assert result.status == RunStatus.COMPLETED
    assert result.exit_code == 0
    assert Path(result.stdout_path).read_text().strip() == "hello"

def test_execute_step_failure(tmp_path):
    """失败步骤应返回 FAILED 并带有非零退出码。"""
    step = StepDef(id="test", run="exit 42")
    log_dir = str(tmp_path / "logs")

    result = execute_step(step, {}, timeout=30, log_dir=log_dir)

    assert result.status == RunStatus.FAILED
    assert result.exit_code == 42

def test_execute_step_timeout(tmp_path):
    """超出超时的步骤应返回 TIMEOUT。"""
    step = StepDef(id="test", run="sleep 10", timeout=1)
    log_dir = str(tmp_path / "logs")

    result = execute_step(step, {}, timeout=30, log_dir=log_dir)

    assert result.status == RunStatus.TIMEOUT
    assert "timed out" in result.error_message.lower()
```

### 测试指标提取

```python
from kmtf.runner import extract_metrics
from kmtf.types import MetricDef

def test_extract_single_match(tmp_path):
    """带有一个匹配的正则表达式应返回捕获的值。"""
    stdout = tmp_path / "test.stdout"
    stdout.write_text("Throughput: 12345.6 ops/sec\n")

    mdef = MetricDef(
        name="throughput",
        step="test",
        pattern=r"Throughput: (\d+\.?\d*) ops/sec",
        group=1,
    )

    result = extract_metrics(str(stdout), [mdef])

    assert result["throughput"] == 12345.6

def test_extract_with_transform(tmp_path):
    """转换表达式应应用于匹配到的值。"""
    stdout = tmp_path / "test.stdout"
    stdout.write_text("123.4 micros/op\n")

    mdef = MetricDef(
        name="ops_per_sec",
        step="test",
        pattern=r"(\d+\.?\d*) micros/op",
        group=1,
        transform="1 / value * 1_000_000",
    )

    result = extract_metrics(str(stdout), [mdef])

    assert result["ops_per_sec"] == pytest.approx(8103.7, rel=1e-3)

def test_extract_no_match(tmp_path):
    """无正则匹配时应返回 None 作为指标值。"""
    stdout = tmp_path / "test.stdout"
    stdout.write_text("no numbers here\n")

    mdef = MetricDef(
        name="missing",
        step="test",
        pattern=r"(\d+)",
    )

    result = extract_metrics(str(stdout), [mdef])

    assert result["missing"] is None
```

### 测试存储

```python
from kmtf.types import RunResult, RunStatus
from kmtf.store import insert, query, aggregate

def test_insert_and_query(tmp_path, sample_run_result):
    """插入结果后查询应返回等价数据。"""
    db_path = str(tmp_path / "test.db")

    row_id = insert(sample_run_result, db_path=db_path)
    assert row_id == 1

    results = query(db_path=db_path)
    assert len(results) == 1
    assert results[0].workload == sample_run_result.workload
    assert results[0].kernel_label == sample_run_result.kernel_label

def test_query_filter_by_workload(tmp_path, sample_run_result):
    """按工作负载过滤的查询应仅返回匹配的运行。"""
    db_path = str(tmp_path / "test.db")
    insert(sample_run_result, db_path=db_path)

    results = query(workload=sample_run_result.workload, db_path=db_path)
    assert len(results) == 1

    results = query(workload="nonexistent", db_path=db_path)
    assert len(results) == 0
```

### 应该测试什么

- **验证路径**：有效输入 → 成功。无效输入 → 具体的错误消息。
- **边界情况**：空值、零次迭代、缺失可选字段、边界值（timeout=0、cycles=1 等）。
- **错误恢复**：非致命失败产生警告而非异常。
- **数据往返**：插入 → 查询返回等价数据。
- **状态转换**：每次启动后测试活动状态正确推进。

---

## 规格开发

### 编写好的规格

工作负载规格是基准测试的声明式定义。遵循以下原则：

1. **自包含**：规格应完全描述基准测试。阅读它的人应该理解测量了什么以及如何测量。
2. **显式隔离**：使用 `prepare` 步骤设置测试环境 — 挂载 tmpfs、清除缓存、克隆依赖。不要依赖预先存在的系统状态。
3. **干净清理**：始终在 `teardown` 步骤中清理。对可能无害失败的清理命令使用 `|| true`。
4. **尽可能幂等**：prepare 步骤应该可以安全地重复运行（例如 `mkdir -p`、带错误抑制的 `mount`）。
5. **每次测量一个指标**：为你想要跟踪的每个数字定义一个单独的 `MetricDef`。对多行输出使用 `aggregation: mean`。
6. **超时**：设置现实的超时时间。一个挂起的步骤不应阻塞整个测试活动。

### 最小规格模板

```yaml
name: my-workload
description: 描述此工作负载测量的内容
version: 1

params:
  num_items:
    type: int
    default: 100000
    description: "要处理的项数"

run:
  iterations: 3
  warmup_iterations: 1
  steps:
    - id: benchmark
      run: my_benchmark --count={num_items}
      label: "主基准测试"
      timeout: 300

metrics:
  - name: throughput
    step: benchmark
    pattern: "Throughput: (\\d+\\.?\\d*) ops/sec"
    group: 1
    unit: ops/sec
    aggregation: mean
```

### 测试你的规格

直接运行规格（无测试活动，无重启）：

```bash
# 快速冒烟测试（kmtf run 使用当前内核）
kmtf run --spec specs/my-workload.yaml

# 检查结果
cat results/my-workload/*/result.json | python -m json.tool

# 启用 debug 日志记录
kmtf run --spec specs/my-workload.yaml --verbose
```

### 指标模式的提示

- 在 YAML 中对正则表达式模式使用**原始字符串**：`pattern: '(\d+\.?\d*)'` — 单引号防止 YAML 解释反斜杠。
- 始终包含至少一个**捕获组** `(...)` — 框架从捕获组中提取。
- 使用 `group: 1` 表示第一组（基于 1 索引）。默认为 `1`。
- 对于**多行输出**，每行有一个值，使用 `aggregation: mean` 或 `median`。
- 对于**单个值**，`aggregation: first`（默认值）就足够了。
- `transform` 表达式在沙箱化的 `eval()` 中运行，仅有 `abs`、`round`、`min`、`max` 可用 — 外加匹配到的 `value`。用于单位转换。

### 参数替换

参数在步骤 `run` 字段中使用 `{param_name}` 语法：

```yaml
params:
  count:
    type: int
    default: 1000000

run:
  steps:
    - id: bench
      run: my_tool --count={count}
```

未知参数在执行时触发 `SpecError` — 没有静默回退。参数不能从命令行覆盖 — 规格是唯一的数据源。

### Cgroup 限制

```yaml
cgroup:
  memory:
    max: 4G       # 硬限制（v2: memory.max, v1: memory.limit_in_bytes）
    # high: 3G    # 软限制（仅 v2 — v1 上静默忽略）
```

支持的后缀：`G`（gibibytes）、`M`（mebibytes）、`K`（kibibytes）。裸数字表示字节。如果 cgroup 不可用，KMTF 记录警告并在无隔离的情况下继续 — 规格不需要处理此情况。
