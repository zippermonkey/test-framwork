# KMTF API 参考

## 公共 API (`kmtf.__init__`)

`kmtf` 重新导出的每个符号均定义在 `kmtf.types` 中。包导出以下内容：

```python
from kmtf import (
    # Exceptions
    KMTFError, SpecError, ConfigError, StepError, CgroupError, CampaignError,
    # Enums
    StepType, RunStatus, CgroupVersion,
    # Spec data
    ParamDef, StepDef, MetricDef, CgroupDef, Spec,
    # Campaign data
    KernelConfig, CampaignConfig, CampaignState, WorkloadProgress,
    # Result data
    StepResult, IterationResult, RunResult,
)
```

---

## 异常

### `KMTFError(Exception)`

所有 KMTF 异常的基类。从不直接抛出——捕获此类可处理任何框架错误。

### `SpecError(KMTFError)`

当工作负载规格 YAML 文件解析或验证失败时抛出。

**抛出时机**：
- 规格文件未找到或无法读取
- YAML 语法错误
- 缺少必填的顶层字段（`name`、`description`、`version`、`run`）
- 不支持的 `version`（仅支持 `1`）
- 无效的参数类型（必须为 `int`、`float`、`path` 或 `str`）
- prepare、run.steps 或 teardown 中存在重复的步骤 `id`
- 指标的 `step` 引用了 `run.steps` 中不存在的步骤 id
- 模板字符串中包含未知的 `{param}` 占位符
- 无效的 `aggregation` 值
- 任意字段的类型不匹配

### `ConfigError(KMTFError)`

当 `kernels.yaml` 或 `state.json` 解析或验证失败时抛出。

**抛出时机**：
- 测试活动配置文件未找到
- kernels.yaml 中存在 YAML 语法错误
- 缺少 `kernels` 或 `campaign` 部分
- 内核列表为空
- 存在重复的内核标签
- `campaign.order` 引用了不在内核列表中的标签
- `campaign.cycles < 1`
- state.json 已损坏或被截断

### `StepError(KMTFError)`

保留用于步骤执行失败。目前已定义但未被运行器抛出——步骤失败被捕获在 `StepResult.status` 中而非抛出。

### `CgroupError(KMTFError)`

当 cgroup 文件系统写入失败（权限不足、路径无效）时抛出。被 `cgroup.create` 内部捕获并降级为警告，以避免中止运行。

### `CampaignError(KMTFError)`

当发生致命的活动级故障时抛出。

**抛出时机**：
- `grubby` 以非零退出码退出或不在 PATH 中
- 经过 2 次重试后内核仍不匹配
- `kernel_index` 超出范围（状态损坏）
- `reboot` 命令意外返回
- `systemctl daemon-reload` 或 `systemctl enable` 失败

---

## 枚举

### `StepType`

| 变体 | 值 | 含义 |
|---|---|---|
| `PREPARE` | `"prepare"` | 迭代前的单次设置步骤 |
| `WARMUP` | `"warmup"` | 预热迭代（结果不用于统计） |
| `WORKLOAD` | `"workload"` | 测量迭代（结果计入统计） |
| `TEARDOWN` | `"teardown"` | 所有迭代后的单次清理步骤 |

### `RunStatus`

| 变体 | 值 | 含义 |
|---|---|---|
| `COMPLETED` | `"completed"` | 所有步骤成功完成 |
| `FAILED` | `"failed"` | 至少一个步骤以非零退出码退出或引发异常 |
| `SKIPPED` | `"skipped"` | 已定义但运行器当前不发出此状态 |
| `TIMEOUT` | `"timeout"` | 某个步骤超出其超时限制 |

### `CgroupVersion`

| 变体 | 值 | 含义 |
|---|---|---|
| `V1` | `"v1"` | 检测到旧版 cgroup v1 层次结构 |
| `V2` | `"v2"` | 检测到统一 cgroup v2 层次结构 |
| `NONE` | `"none"` | 无可用的 cgroup 支持 |

---

## 数据类 — 规格模型

### `ParamDef`

定义单个工作负载参数。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `type` | `str` | *(必填)* | `"int"`、`"float"`、`"path"` 或 `"str"` 之一 |
| `default` | `object` | *(必填)* | 默认值（直接使用，不做类型强制转换） |
| `description` | `str` | `""` | 人类可读的描述 |

### `StepDef`

定义单个执行步骤。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `id` | `str` | *(必填)* | 唯一步骤标识符（供指标引用） |
| `run` | `str` | *(必填)* | Shell 命令，可包含 `{param}` 占位符 |
| `label` | `str` | `""` | 人类可读标签 |
| `timeout` | `int \| None` | `None` | 每步超时时间（秒）；`None` 则继承全局设置 |

### `MetricDef`

定义从步骤输出中提取的指标。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `name` | `str` | *(必填)* | 指标名称（出现在结果和报告中） |
| `step` | `str` | *(必填)* | 要解析其 stdout 的步骤 `id` |
| `pattern` | `str` | `""` | Python 正则表达式，至少包含一个捕获组。`parser` 为 `None` 时必须提供。 |
| `parser` | `str \| None` | `None` | `.py` parser 文件路径。`pattern` 为空时必须提供。与 `pattern` 互斥。 |
| `group` | `int` | `1` | 从 1 开始计数的捕获组编号（仅 regex） |
| `transform` | `str \| None` | `None` | Python 表达式；`value` 为匹配到的浮点数 |
| `unit` | `str` | `""` | 人类可读的单位标签 |
| `aggregation` | `str` | `"first"` | `"first"`、`"mean"`、`"median"`、`"last"` 或 `"all"` 之一（仅 regex） |

### `CgroupDef`

定义 cgroup 资源限制。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `memory_max` | `str \| None` | `None` | 硬内存限制（如 `"4G"`、`"512M"`） |
| `memory_high` | `str \| None` | `None` | 软内存限制（仅 v2；v1 上忽略） |

### `Spec`

完整的工作负载规格。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `name` | `str` | *(必填)* | 唯一的工作负载标识符 |
| `description` | `str` | *(必填)* | 人类可读的描述 |
| `version` | `int` | *(必填)* | 规格格式版本（必须为 `1`） |
| `params` | `dict[str, ParamDef]` | `{}` | 可参数化的变量 |
| `cgroup` | `CgroupDef \| None` | `None` | 可选的 cgroup 资源限制 |
| `prepare` | `list[StepDef]` | `[]` | 单次设置步骤 |
| `run_steps` | `list[StepDef]` | `[]` | 每次迭代中执行的步骤 |
| `iterations` | `int` | `1` | 测量迭代次数 |
| `warmup_iterations` | `int` | `0` | 预热迭代次数（结果不计入统计） |
| `metrics` | `list[MetricDef]` | `[]` | 要从运行步骤输出中提取的指标 |
| `teardown` | `list[StepDef]` | `[]` | 单次清理步骤 |
| `timeout` | `int` | `600` | 全局超时时间（秒），可被各步骤覆盖 |

---

## 数据类 — 测试活动模型

### `KernelConfig`

`kernels.yaml` 中的单个内核条目。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `name` | `str` | *(必填)* | 内核发行版本字符串（与 `uname -r` 比对） |
| `label` | `str` | *(必填)* | 用于报告和 CLI 的简短标签 |
| `kernel_path` | `str` | *(必填)* | 内核镜像绝对路径（如 `/boot/vmlinuz-…`），传递给 `grubby --set-default` |

### `CampaignConfig`

完整的测试活动配置（解析后的 `kernels.yaml`）。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `kernels` | `list[KernelConfig]` | `[]` | 所有可用的内核 |
| `order` | `list[str]` | `[]` | 按测试顺序排列的内核标签 |
| `cycles` | `int` | `1` | 遍历该顺序的完整周期数 |

### `WorkloadProgress`

活动模式下的步骤级进度跟踪。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `workload_name` | `str` | `""` | 正在执行的工作负载名称 |
| `phase` | `str` | `""` | 当前阶段：`"prepare"`、`"warmup"`、`"workload"`、`"teardown"` 或 `""`（未开始/已完成） |
| `step_index` | `int` | `0` | 阶段中当前的步骤索引（从 0 开始） |
| `iteration_index` | `int` | `0` | 当前迭代索引（从 0 开始） |

### `CampaignState`

序列化的测试活动进度（`state.json` 的内容）。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `campaign_file` | `str` | *(必填)* | 测试活动配置文件的路径 |
| `cycle` | `int` | *(必填)* | 当前周期（从 1 开始计数） |
| `kernel_index` | `int` | *(必填)* | 当前内核在 `campaign.order` 中的索引 |
| `completed_kernels` | `dict[str, int]` | `{}` | `{kernel_label: completed_cycles}` |
| `timestamp` | `str` | `""` | ISO 8601 格式的最后更新时间戳 |
| `retry_count` | `int` | `0` | 内核不匹配重试计数器 |
| `workload_progress` | `WorkloadProgress` | `WorkloadProgress()` | 用于崩溃恢复的步骤级进度 |

---

## 数据类 — 结果模型

### `StepResult`

执行单个步骤的结果。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `step_id` | `str` | *(必填)* | 步骤标识符 |
| `label` | `str` | *(必填)* | 步骤标签 |
| `step_type` | `StepType` | *(必填)* | 该步骤所属的阶段 |
| `exit_code` | `int` | *(必填)* | 进程退出码（超时或异常时为 `-1`） |
| `duration_sec` | `float` | *(必填)* | 实际耗时（秒） |
| `stdout_path` | `str` | *(必填)* | 捕获的 stdout 日志路径 |
| `stderr_path` | `str` | *(必填)* | 捕获的 stderr 日志路径 |
| `status` | `RunStatus` | *(必填)* | `COMPLETED`、`FAILED` 或 `TIMEOUT` |
| `error_message` | `str` | `""` | 当状态不是 COMPLETED 时的错误描述 |

### `IterationResult`

单次迭代的结果（所有 run_steps 执行一次）。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `index` | `int` | *(必填)* | 从 1 开始计数的迭代编号（预热和工作负载合并计算） |
| `step_type` | `StepType` | *(必填)* | `WARMUP` 或 `WORKLOAD` |
| `steps` | `list[StepResult]` | `[]` | 各个步骤的结果 |
| `duration_sec` | `float` | `0.0` | 迭代总耗时 |
| `metrics` | `dict[str, float]` | `{}` | 提取的指标名称 → 值 |

### `RunResult`

完整运行的结果（一个工作负载在一个内核上）。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `kernel` | `str` | *(必填)* | `uname -r` 发行版本字符串 |
| `kernel_label` | `str` | *(必填)* | 内核标签（来自测试活动配置或发行版本字符串） |
| `workload` | `str` | *(必填)* | 工作负载名称（来自 `spec.name`） |
| `timestamp` | `str` | *(必填)* | ISO 8601 格式的运行开始时间戳 |
| `duration_sec` | `float` | *(必填)* | 总耗时 |
| `status` | `RunStatus` | *(必填)* | 总体运行状态 |
| `iterations` | `list[IterationResult]` | `[]` | 所有迭代（预热迭代在前，工作负载迭代在后） |
| `environment` | `dict[str, object]` | `{}` | 机器信息：kernel_release、hostname、machine、cpu_model、memory_gb、disk、cgroup_version、cgroup |
| `params` | `dict[str, object]` | `{}` | 本次运行所用的已解析参数值 |
| `error_message` | `str` | `""` | 当状态不是 COMPLETED 时的错误描述 |

---

## 内部模块 API

### `kmtf.spec`

#### `load_spec(path: str) -> Spec`

加载并验证工作负载规格 YAML 文件。

- **参数**：`path` — `.yaml` 规格文件的文件系统路径。
- **返回值**：经过完全验证的 `Spec` 对象。
- **抛出**：在解析或验证失败时抛出 `SpecError`。错误消息包含精确的字段路径（例如 `"metrics[0].pattern: required field missing (metric 'fillseq_ops')"`）。

#### `resolve_params(spec: Spec) -> dict[str, object]`

将 `spec.params` 展平为 `{name: default_value}` 字典。值直接从规格文件中获取——不做类型转换。

- **参数**：`spec` — 已解析的 `Spec`。
- **返回值**：展平后的参数字典。如果规格文件没有参数则返回空字典。

#### `substitute_params(template: str, params: dict[str, object]) -> str`

将模板字符串中的 `{param_name}` 占位符替换为 `params` 中的值。

- **参数**：
  - `template` — 包含 `{name}` 占位符的字符串。
  - `params` — 参数名称 → 值的字典。
- **返回值**：替换后的字符串。
- **抛出**：如果占位符引用了 `params` 中不存在的键则抛出 `SpecError`。

**内部实现**：使用 `_SafeFormatter(string.Formatter)`，它重写了 `get_field` 方法，在遇到未知字段时抛出 `SpecError` 而非 `KeyError`。

---

### `kmtf.config`

#### `load_campaign(path: str) -> CampaignConfig`

加载并验证测试活动 YAML 配置文件（`kernels.yaml`）。

- **参数**：`path` — 文件系统路径。
- **返回值**：经验证的 `CampaignConfig`。
- **抛出**：在解析或验证失败时抛出 `ConfigError`。
- **验证内容**：检查内核列表非空、标签唯一、`campaign.order` 引用了存在的标签、`cycles >= 1`。

#### `load_state(path: str = DEFAULT_STATE_PATH) -> CampaignState | None`

从 JSON 文件加载测试活动状态。

- **参数**：`path` — 文件系统路径（默认：`/var/lib/kmtf/state.json`）。
- **返回值**：如果文件存在且有效则返回 `CampaignState`；如果文件不存在（首次启动）则返回 `None`。
- **抛出**：如果文件存在但已损坏（无效的 JSON、缺少键、类型错误）则抛出 `ConfigError`。
- **向后兼容**：处理缺少 `retry_count` 的旧状态文件，将其默认设为 0。

#### `save_state(state: CampaignState, path: str = DEFAULT_STATE_PATH) -> None`

原子性地将测试活动状态持久化到 JSON 文件。

- **参数**：
  - `state` — 要持久化的 `CampaignState`。
  - `path` — 文件系统路径（默认：`/var/lib/kmtf/state.json`）。
- **算法**：创建父目录，写入 `path.tmp`，执行 `fsync`，然后重命名。崩溃安全：不完整的写入不会损坏实际文件。
- **抛出**：如果文件系统不可写则抛出 `OSError`。

---

### `kmtf.cgroup`

#### `detect_version() -> CgroupVersion`

检测当前生效的 cgroup 版本。

- **返回值**：如果 `/sys/fs/cgroup/cgroup.controllers` 存在则返回 `CgroupVersion.V2`；如果 `/sys/fs/cgroup/memory/` 存在则返回 `CgroupVersion.V1`；否则返回 `CgroupVersion.NONE`。

#### `create(cgroup_def: CgroupDef | None = None) -> CgroupVersion`

创建 KMTF cgroup 目录并应用资源限制。

- **参数**：`cgroup_def` — 来自规格文件的可选限制。为 `None` 时仅创建目录。
- **返回值**：检测到的 `CgroupVersion`。如果 cgroup 不可用或无法创建目录（权限错误）则返回 `NONE`。
- **行为**：
  - V2：写入 `memory.max` 和 `memory.high`。
  - V1：写入 `memory.limit_in_bytes`（针对 `memory_max`）；`memory_high` 记录日志后忽略。
  - 幂等 — 可安全地在多次重启间重复调用。
  - 非致命：所有错误记录为警告；无异常传播。

#### `enter(ver: CgroupVersion) -> None`

将当前进程（及未来的子进程）移入 KMTF cgroup。

- **参数**：`ver` — 来自 `detect_version()` 或 `create()` 的版本。
- 当 `ver == CgroupVersion.NONE` 时为空操作。
- 非致命：写入失败会记录为警告。

#### `leave(ver: CgroupVersion) -> None`

将当前进程移回根 cgroup。

- **参数**：`ver` — 来自 `detect_version()` 或 `create()` 的版本。
- 当 `ver == CgroupVersion.NONE` 时为空操作。
- 非致命：写入失败会记录为警告。

#### `destroy(ver: CgroupVersion) -> None`

删除 KMTF cgroup 目录。

- **参数**：`ver` — 来自 `detect_version()` 或 `create()` 的版本。
- 当 `ver == CgroupVersion.NONE` 时为空操作。
- 非致命：`FileNotFoundError`（已被删除）和 `OSError`（目录非空）会被捕获并记录。

---

### `kmtf.runner`

#### `execute_step(step: StepDef, params: dict[str, object], timeout: int, log_dir: str) -> StepResult`

以子进程方式执行单个步骤并捕获其输出。

- **参数**：
  - `step` — 步骤定义（命令、超时覆盖）。
  - `params` — 用于模板替换的已解析参数字典。
  - `timeout` — 全局超时秒数（当 `step.timeout` 为 `None` 时使用）。
  - `log_dir` — stdout/stderr 日志文件的目录（`{log_dir}/{step.id}.stdout`）。
- **返回值**：`StepResult`，其中 `step_type` 设为 `StepType.WORKLOAD`（调用方必须覆盖为正确的阶段）。
- **行为**：
  - 将 `{params}` 替换到命令字符串中。
  - 通过 `subprocess.run(cmd, shell=True, ...)` 执行，stdout/stderr 重定向到文件。
  - 使用 `time.perf_counter()` 计时。
  - 超时时：`status = TIMEOUT`，`exit_code = -1`。
  - 异常时：`status = FAILED`，`exit_code = -1`。

#### `extract_metrics(stdout_path: str, metric_defs: list[MetricDef]) -> dict[str, float | None | list[float]]`

从步骤的 stdout 日志中提取并聚合指标值。

- **参数**：
  - `stdout_path` — stdout 日志文件的路径。
  - `metric_defs` — 要提取的指标定义列表。
- **返回值**：`{metric_name: value}`。未找到匹配或所有转换均失败时值为 `None`。聚合模式为 `"all"` 时值为 `list[float]`。
- **算法**：参见架构文档中的[关键算法](architecture.md#metric-extraction)。

#### `run_workload(spec: Spec, kernel_label: str, result_dir: str, cgroup_ver: CgroupVersion = CgroupVersion.NONE, state: CampaignState | None = None, state_path: str | None = None) -> RunResult`

执行完整的工作负载运行：准备 → 预热迭代 → 工作负载迭代 → 清理。

- **参数**：
  - `spec` — 已解析的工作负载规格。
  - `kernel_label` — 当前内核的标签。
  - `result_dir` — 日志和结果的基础目录。
  - `cgroup_ver` — cgroup 版本（用于环境信息收集）。
  - `state` — 用于进度持久化的测试活动状态（仅测试活动模式）。
  - `state_path` — 用于进度持久化的 state.json 路径（仅测试活动模式）。
- **返回值**：包含所有迭代数据、指标和环境信息（包括 `cgroup_version` 和 `cgroup` 详情）的 `RunResult`。
- **行为**：
  - 准备步骤串行执行；任何失败都会中止本次运行。
  - 预热迭代执行 `spec.run_steps` `spec.warmup_iterations` 次；提取指标但不用于统计。
  - 工作负载迭代执行 `spec.run_steps` `spec.iterations` 次；提取指标用于报告。
  - 清理步骤串行执行；失败记录为警告。
  - 环境信息（`uname`、CPU 型号、内存、磁盘、cgroup_version、cgroup）在清理后收集。
  - 迭代编号：预热从 1 开始，工作负载从 `warmup_iterations + 1` 继续。
  - 当提供了 `state` 和 `state_path` 时，每个步骤执行后会持久化步骤级进度以实现崩溃恢复（NFR-2）。

---

### `kmtf.store`

#### `insert(result: RunResult, db_path: str = DEFAULT_DB_PATH, disk_dir: str | None = None) -> int`

将 `RunResult` 持久化到 SQLite，并可选地以 JSON 格式写入磁盘。

- **参数**：
  - `result` — 已完成的 `RunResult`。
  - `db_path` — SQLite 数据库路径（默认：`/var/lib/kmtf/results.db`）。
  - `disk_dir` — 如果提供，则写入 `{disk_dir}/{kernel_label}/{workload}/{timestamp}/result.json`。
- **返回值**：自增行 ID。
- **行为**：将完整结果序列化为 JSON 存入 `result_json` 列。顶级字段复制到单独的列中以支持 SQL 查询。

#### `query(kernel: str | None = None, workload: str | None = None, since: str | None = None, until: str | None = None, db_path: str = DEFAULT_DB_PATH) -> list[RunResult]`

查询已存储的结果，支持可选过滤。

- **参数**：所有过滤器均为可选。`since`/`until` 为 ISO 8601 字符串。
- **返回值**：结果按时间戳降序排列。无匹配时返回空列表。

#### `get_all_kernels(db_path: str = DEFAULT_DB_PATH) -> list[str]`

返回数据库中不重复的内核标签，按字母顺序排序。

#### `get_all_workloads(db_path: str = DEFAULT_DB_PATH) -> list[str]`

返回数据库中不重复的工作负载名称，按字母顺序排序。

#### `aggregate(workload: str, metric: str, db_path: str = DEFAULT_DB_PATH) -> dict[str, tuple[float, float]]`

对给定工作负载在多个内核间聚合单个指标。

- **参数**：
  - `workload` — 要过滤的工作负载名称。
  - `metric` — 要从每次迭代中提取的指标名称。
- **返回值**：`{kernel_label: (mean, stddev)}`。仅包含已完成的运行和 `WORKLOAD` 类型的迭代。单个数据点 → `stddev = 0.0`。

---

### `kmtf.report`

#### `generate_report(store_path: str = DEFAULT_DB_PATH, baseline_label: str = "", fmt: str = "table", output: str | None = None, workload: str | None = None) -> None`

生成跨所有内核的比较报告。

- **参数**：
  - `store_path` — SQLite 数据库路径。
  - `baseline_label` — 用作百分比比较基线的内核标签。必填。
  - `fmt` — `"table"`（rich 终端）、`"json"` 或 `"html"`。
  - `output` — 要写入的文件路径；为 `None` 时输出到 stdout。
  - `workload` — 仅报告指定工作负载的结果。为 `None` 时包含全部工作负载。
- **抛出**：
  - 如果 `baseline_label` 为空或 `fmt` 无效则抛出 `ValueError`。
  - 如果在结果中找不到 `baseline_label` 则抛出 `ValueError`。
  - 如果 `store_path` 不存在则抛出 `FileNotFoundError`。

**输出格式**：

- **table**：Rich 终端表格，每行显示工作负载/指标、每个内核的 mean±stddev，以及相对于基线的百分比变化。
- **json**：`{workload, metric, baseline: {label, mean, stddev}, kernels: [{label, mean, stddev, change_pct}]}` 对象的数组。
- **html**：自包含的 HTML 文档，包含表格和 CSS 柱状图。绿色条表示改进，红色条表示退步，蓝色条表示基线。无外部依赖。

---

### `kmtf.campaign`

#### `run_campaign(config: CampaignConfig, specs: list[Spec], state_path: str = "/var/lib/kmtf/state.json", result_base: str = "/var/lib/kmtf/results") -> None`

执行测试活动状态机的一次推进。设计为每次启动时调用一次。

- **参数**：
  - `config` — 已解析的测试活动配置。
  - `specs` — 要在每个内核上运行的工作负载规格列表。
  - `state_path` — 用于崩溃安全持久化的 JSON 状态文件。
  - `result_base` — 每次运行结果产物的基础目录。
- **行为**：参见架构文档中的[测试活动流程](architecture.md#campaign-flow)。
- **抛出**：致命错误时抛出 `CampaignError`（重试后内核不匹配、grub 失败、状态损坏）。

#### `grub_set_default(kernel_path: str) -> None`

通过 `grubby --set-default` 设置默认启动内核。

- **参数**：`kernel_path` — 内核镜像绝对路径（如 `/boot/vmlinuz-…`）。
- **抛出**：如果 `grubby` 以非零退出码退出或不在 PATH 中则抛出 `CampaignError`。

#### `install_systemd_unit(exec_path: str = "/usr/local/bin/kmtf", config_path: str = "/etc/kmtf/kernels.yaml", specs_dir: str = "/etc/kmtf/specs") -> None`

安装并启用 `kmtf-controller.service` systemd oneshot 单元。

- **参数**：
  - `exec_path` — `kmtf` CLI 二进制文件的路径。
  - `config_path` — `kernels.yaml` 的路径。
  - `specs_dir` — 包含工作负载规格 YAML 文件的目录。
- **行为**：将单元文件写入 `/etc/systemd/system/`，执行 `daemon-reload` 和 `enable`。该单元在每次启动时启动并触发 `run_campaign`。
- **抛出**：如果 `systemctl` 命令失败则抛出 `CampaignError`。

---

## CLI 约定

### 退出码

| 代码 | 含义 |
|---|---|
| `0` | 成功 |
| `1` | 规格或配置错误、一般 KMTF 错误或未找到规格文件 |
| `2` | 致命活动错误（grub 失败、内核不匹配） |
| `130` | 被 SIGINT 中断（Ctrl+C） |

### 标准输出 / 标准错误

- **stdout**：人类可读的输出——运行摘要、报告表格、状态显示。机器可读的 JSON 报告输出到 stdout，除非指定了 `--output`。
- **stderr**：错误消息、日志输出（按配置的级别）。

### 日志记录

格式：`%(asctime)s [%(levelname)s] %(message)s`

| 标志 | 级别 | 用途 |
|---|---|---|
| （默认） | `INFO` | 运行开始/结束、cgroup 操作、主要状态转换 |
| `-v` / `--verbose` | `DEBUG` | 每个步骤的命令、指标提取详情、所有 cgroup 写入 |

每个模块通过 `logging.getLogger(__name__)` 获取其日志记录器。CLI 在 `main()` 中配置根处理器，然后分发到子命令处理器。
