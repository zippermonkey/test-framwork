# KMTF API 参考

## 公共 API（`kmtf.__init__`）

`kmtf` 重新导出的每个符号都在 `kmtf.types` 中定义。该包导出：

```python
from kmtf import (
    # 异常 (6)
    KMTFError, SpecError, ConfigError, StepError, CgroupError, CampaignError,
    # 枚举 (3)
    StepType, RunStatus, CgroupVersion,
    # 规格数据 (5)
    ParamDef, StepDef, MetricDef, CgroupDef, Spec,
    # 测试活动数据 (4)
    KernelConfig, CampaignConfig, CampaignState, WorkloadProgress,
    # 结果数据 (3)
    StepResult, IterationResult, RunResult,
)
```

内部模块函数（例如 `kmtf.runner.run_workload`、`kmtf.store.query`）通过其模块路径访问 — 它们不会从 `__init__.py` 重新导出。

---

## 异常层次结构

```
Exception
 └── KMTFError                所有框架错误的基础类。从不直接触发。
      ├── SpecError           规格文件 YAML 解析/验证失败。
      ├── ConfigError         测试活动配置（kernels.yaml / state.json）解析/验证失败。
      ├── StepError           步骤执行失败。已定义但当前未触发 —
      │                       步骤失败改为捕获在 StepResult.status 中。
      ├── CgroupError         Cgroup 文件系统写入失败。由 cgroup.create 内部捕获并降级为警告。
      └── CampaignError       致命的测试活动级别失败。
```

### 每种异常的触发条件

**`SpecError`** — 由 `kmtf.spec.load_spec` 和 `kmtf.spec.substitute_params` 触发：
- 规格文件未找到或不可读。
- YAML 语法错误。
- 缺少必需的顶层字段（`name`、`description`、`version`、`run`）。
- 不支持的 `version`（仅支持 `1`）。
- 无效的参数类型（必须为 `int`、`float`、`path` 或 `str`）。
- 在 prepare、run.steps 或 teardown 中存在重复的步骤 `id`。
- 指标的 `step` 引用了不在 `run.steps` 中的步骤 id。
- 模板字符串中有未知的 `{param}` 占位符。
- 无效的 `aggregation` 值。
- 任何字段上的类型不匹配（例如期望 int 却得到 string）。

**`ConfigError`** — 由 `kmtf.config.load_campaign` 和 `kmtf.config.load_state` 触发：
- 测试活动配置文件未找到。
- kernels.yaml 中 YAML 语法错误。
- 缺少 `kernels` 或 `campaign` 部分。
- 空内核列表。
- 重复的内核标签。
- `campaign.order` 引用了不在 kernels 中的标签。
- `campaign.cycles < 1`。
- state.json 损坏或被截断。

**`StepError`** — 已定义但未触发。步骤失败改为捕获在 `StepResult.status`（`FAILED` 或 `TIMEOUT`）中，而不是抛出异常。

**`CgroupError`** — 当 cgroup 文件系统写入失败（权限被拒、无效路径）时由 `_write_file` 触发。由 `cgroup.create` 内部捕获并降级为警告。

**`CampaignError`** — 由 `campaign.py` 触发：
- `grub-set-default` 退出非零或未在 PATH 中找到。
- 2 次重试尝试后内核不匹配。
- `kernel_index` 越界（损坏的状态）。
- `reboot` 命令意外返回。
- `systemctl daemon-reload` 或 `systemctl enable` 失败（在 `install_systemd_unit` 中）。

---

## 枚举表

### `StepType`

| 变体 | 值 | 含义 |
|---|---|---|
| `PREPARE` | `"prepare"` | 所有迭代前的一次性设置步骤 |
| `WARMUP` | `"warmup"` | 预热迭代（指标记录但不计入统计数据） |
| `WORKLOAD` | `"workload"` | 测量迭代（指标计入统计数据和报告） |
| `TEARDOWN` | `"teardown"` | 所有迭代后的一次性清理步骤 |

### `RunStatus`

| 变体 | 值 | 含义 |
|---|---|---|
| `COMPLETED` | `"completed"` | 所有步骤成功完成（退出码 0） |
| `FAILED` | `"failed"` | 至少一个步骤退出非零或触发了异常 |
| `SKIPPED` | `"skipped"` | 已定义但当前运行器未使用（保留） |
| `TIMEOUT` | `"timeout"` | 某个步骤超出了其超时时间 |

### `CgroupVersion`

| 变体 | 值 | 含义 |
|---|---|---|
| `V1` | `"v1"` | 检测到传统 cgroup v1 层次结构（`/sys/fs/cgroup/memory` 存在） |
| `V2` | `"v2"` | 检测到统一 cgroup v2 层次结构（`/sys/fs/cgroup/cgroup.controllers` 存在） |
| `NONE` | `"none"` | 无 cgroup 支持可用 — 所有 cgroup 操作为空操作 |

---

## 数据类字段表

### 规格模型（5 个数据类）

#### `ParamDef`

定义单个工作负载参数。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `type` | `str` | *(必需)* | 可选值：`"int"`、`"float"`、`"path"`、`"str"` |
| `default` | `object` | *(必需)* | 默认值（按原样使用；无类型强制转换） |
| `description` | `str` | `""` | 人类可读的描述 |

#### `StepDef`

定义单个执行步骤。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `id` | `str` | *(必需)* | 唯一步骤标识符（指标通过此引用） |
| `run` | `str` | *(必需)* | Shell 命令，可含 `{param}` 占位符 |
| `label` | `str` | `""` | 报告中人类可读的标签 |
| `timeout` | `int \| None` | `None` | 每个步骤的超时时间（秒）；`None` 继承全局超时 |

#### `MetricDef`

定义从步骤 stdout 中提取的指标。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `name` | `str` | *(必需)* | 指标名称（出现在结果和报告中） |
| `step` | `str` | *(必需)* | 要解析其 stdout 的步骤 `id` |
| `pattern` | `str` | *(必需)* | Python 正则表达式，至少一个捕获组 |
| `group` | `int` | `1` | 基于 1 的捕获组编号 |
| `transform` | `str \| None` | `None` | Python 表达式；`value` 是匹配到的浮点数。沙箱化 — 参见[安全 Eval](#安全-eval) |
| `unit` | `str` | `""` | 人类可读的单位标签 |
| `aggregation` | `str` | `"first"` | 可选值：`"first"`、`"mean"`、`"median"`、`"last"`、`"all"` |

#### `CgroupDef`

定义 cgroup 资源限制。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `memory_max` | `str \| None` | `None` | 硬内存限制（例如 `"4G"`、`"512M"`、`"1024"`） |
| `memory_high` | `str \| None` | `None` | 软内存节流（仅 cgroup v2；v1 上静默忽略） |

#### `Spec`

完整工作负载规格。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `name` | `str` | *(必需)* | 唯一工作负载标识符 |
| `description` | `str` | *(必需)* | 人类可读的描述 |
| `version` | `int` | *(必需)* | 规格格式版本（必须为 `1`） |
| `params` | `dict[str, ParamDef]` | `{}` | 可参数化的变量 |
| `cgroup` | `CgroupDef \| None` | `None` | 可选的 cgroup 资源限制 |
| `prepare` | `list[StepDef]` | `[]` | 一次性设置步骤（在所有迭代前执行一次） |
| `run_steps` | `list[StepDef]` | `[]` | 每次迭代中执行的步骤 |
| `iterations` | `int` | `1` | 测量迭代次数 |
| `warmup_iterations` | `int` | `0` | 预热迭代次数（指标记录但不计入统计数据） |
| `metrics` | `list[MetricDef]` | `[]` | 从运行步骤输出中提取的指标 |
| `teardown` | `list[StepDef]` | `[]` | 一次性清理步骤（在所有迭代后执行一次） |
| `timeout` | `int` | `600` | 全局超时时间（秒）（可通过 `StepDef.timeout` 针对每个步骤覆盖） |

---

### 测试活动模型（3 个数据类）

#### `KernelConfig`

`kernels.yaml` 中的单个内核条目。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `name` | `str` | *(必需)* | 内核发行版字符串（通过子字符串匹配检查 `uname -r`） |
| `label` | `str` | *(必需)* | 报告、CLI 和 `campaign.order` 引用所用的简短标签 |
| `grub_entry` | `str` | *(必需)* | `grub-set-default` 所用的 grub 菜单条目名称 |

#### `CampaignConfig`

完整的测试活动配置（解析后的 `kernels.yaml`）。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `kernels` | `list[KernelConfig]` | `[]` | 所有可用内核 |
| `order` | `list[str]` | `[]` | 按测试顺序排列的内核标签（可重复或省略条目） |
| `cycles` | `int` | `1` | 按此顺序执行的完整循环次数 |

#### `CampaignState`

序列化的测试活动进度（`state.json` 的内容）。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `campaign_file` | `str` | *(必需)* | 测试活动配置文件的路径（由调用方设置；可为 `""`） |
| `cycle` | `int` | *(必需)* | 当前循环编号（基于 1） |
| `kernel_index` | `int` | *(必需)* | `config.order` 中当前内核的索引 |
| `completed_kernels` | `dict[str, int]` | `{}` | `{内核标签: 已完成循环数}` 跟踪每个内核的进度 |
| `timestamp` | `str` | `""` | ISO 8601 最后更新时间戳 |
| `retry_count` | `int` | `0` | 内核不匹配重试计数器（在致命错误前最多 2 次） |
| `workload_progress` | `WorkloadProgress` | `WorkloadProgress()` | 用于崩溃恢复的步骤级进度（NFR-2） |

---

### 结果模型（3 个数据类）

#### `StepResult`

执行单个步骤的结果。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `step_id` | `str` | *(必需)* | 来自 `StepDef.id` 的步骤标识符 |
| `label` | `str` | *(必需)* | 来自 `StepDef.label` 的步骤标签 |
| `step_type` | `StepType` | *(必需)* | 此步骤所属的阶段（由调用方设置，非 `execute_step`） |
| `exit_code` | `int` | *(必需)* | 进程退出码（超时或异常时为 `-1`） |
| `duration_sec` | `float` | *(必需)* | 墙钟时间（秒）（来自 `time.perf_counter`） |
| `stdout_path` | `str` | *(必需)* | 捕获的 stdout 日志的文件系统路径 |
| `stderr_path` | `str` | *(必需)* | 捕获的 stderr 日志的文件系统路径 |
| `status` | `RunStatus` | *(必需)* | `COMPLETED`、`FAILED` 或 `TIMEOUT` |
| `error_message` | `str` | `""` | 当 status 不是 COMPLETED 时的人类可读错误描述 |

#### `IterationResult`

单次迭代的结果（所有 run_steps 执行一次）。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `index` | `int` | *(必需)* | 基于 1 的迭代编号（预热 + 工作负载合并计数） |
| `step_type` | `StepType` | *(必需)* | `WARMUP` 或 `WORKLOAD` |
| `steps` | `list[StepResult]` | `[]` | 按执行顺序排列的各个步骤结果 |
| `duration_sec` | `float` | `0.0` | 总迭代墙钟时间 |
| `metrics` | `dict[str, float]` | `{}` | 提取的指标名称 → 聚合值 |

#### `RunResult`

一次完整运行的结果（一个工作负载在一个内核上）。

| 字段 | 类型 | 默认值 | 描述 |
|---|---|---|---|
| `kernel` | `str` | *(必需)* | `uname -r` 发行版字符串 |
| `kernel_label` | `str` | *(必需)* | 内核标签（来自测试活动配置，或 `kmtf run` 的发行版字符串） |
| `workload` | `str` | *(必需)* | 来自 `spec.name` 的工作负载名称 |
| `timestamp` | `str` | *(必需)* | ISO 8601 运行开始时间戳（UTC） |
| `duration_sec` | `float` | *(必需)* | 含所有阶段的总墙钟时间 |
| `status` | `RunStatus` | *(必需)* | 整体运行状态（`COMPLETED`、`FAILED` 或 `TIMEOUT`） |
| `iterations` | `list[IterationResult]` | `[]` | 所有迭代（先预热，后工作负载） |
| `environment` | `dict[str, object]` | `{}` | 机器信息：`kernel_release`、`hostname`、`machine`、`cpu_model`、`memory_gb`、`disk`、`kernel_version`、`cgroup_version`、`cgroup` |
| `params` | `dict[str, object]` | `{}` | 此运行使用的已解析参数值 |
| `error_message` | `str` | `""` | 当 status 不是 COMPLETED 时的人类可读错误描述 |

---

## 模块函数参考

### `kmtf.spec`

#### `load_spec(path: str) -> Spec`

加载并验证工作负载规格 YAML 文件。

| 参数 | 类型 | 描述 |
|---|---|---|
| `path` | `str` | `.yaml` 规格文件的文件系统路径 |

**返回**：`Spec` — 完全验证的工作负载规格。

**异常**：

| 异常 | 条件 |
|---|---|
| `SpecError` | 文件未找到、YAML 解析错误或任何验证失败。消息包含精确的字段路径。 |

---

#### `resolve_params(spec: Spec) -> dict[str, object]`

将 `spec.params` 扁平化为 `{name: default_value}` 字典。

| 参数 | 类型 | 描述 |
|---|---|---|
| `spec` | `Spec` | 已解析的工作负载 `Spec` |

**返回**：`dict[str, object]` — 扁平的参数字典。如果规格没有 params，则为空字典。值按规格原样获取 — 不执行类型转换。

---

#### `substitute_params(template: str, params: dict[str, object]) -> str`

将模板字符串中的 `{param_name}` 占位符替换为 `params` 中的值。

| 参数 | 类型 | 描述 |
|---|---|---|
| `template` | `str` | 含有 `{name}` 占位符的字符串 |
| `params` | `dict[str, object]` | 参数名称 → 值的字典 |

**返回**：`str` — 替换后的字符串。

**异常**：

| 异常 | 条件 |
|---|---|
| `SpecError` | 占位符引用了不在 `params` 中的键（例如 `"Unknown parameter '{num_rows}' in template"`） |

---

### `kmtf.config`

#### `load_campaign(path: str) -> CampaignConfig`

加载并验证测试活动 YAML 配置文件（`kernels.yaml`）。

| 参数 | 类型 | 描述 |
|---|---|---|
| `path` | `str` | `kernels.yaml` 的文件系统路径 |

**返回**：`CampaignConfig` — 完全验证的测试活动配置。

**异常**：

| 异常 | 条件 |
|---|---|
| `ConfigError` | 文件未找到、YAML 解析错误、缺少 `kernels`/`campaign` 部分、空内核列表、重复标签、order 中有未知标签、无效的 cycles 值或任何类型不匹配 |

---

#### `load_state(path: str = "/var/lib/kmtf/state.json") -> CampaignState | None`

从 JSON 文件加载测试活动状态。

| 参数 | 类型 | 描述 |
|---|---|---|
| `path` | `str` | `state.json` 的文件系统路径（默认：`/var/lib/kmtf/state.json`） |

**返回**：如果文件存在且为有效 JSON 则返回 `CampaignState`；如果文件不存在（首次启动）则返回 `None`。

**异常**：

| 异常 | 条件 |
|---|---|
| `ConfigError` | JSON 损坏（解码错误）或无效的字段类型 |

**注意**：缺少 `retry_count` 的旧状态文件通过 `data.setdefault("retry_count", 0)` 处理。

---

#### `save_state(state: CampaignState, path: str = "/var/lib/kmtf/state.json") -> None`

将测试活动状态原子地持久化到 JSON 文件。

| 参数 | 类型 | 描述 |
|---|---|---|
| `state` | `CampaignState` | 当前测试活动进度 |
| `path` | `str` | `state.json` 的文件系统路径（默认：`/var/lib/kmtf/state.json`） |

**返回**：`None`。

使用临时文件 + fsync + 原子重命名 — 崩溃安全。按需创建父目录。

---

### `kmtf.runner`

#### `execute_step(step: StepDef, params: dict[str, object], timeout: int, log_dir: str) -> StepResult`

以子进程方式执行单个步骤，并进行参数替换。

| 参数 | 类型 | 描述 |
|---|---|---|
| `step` | `StepDef` | 步骤定义（id、shell 命令、标签、超时） |
| `params` | `dict[str, object]` | 用于 `{param}` 替换的已解析参数值 |
| `timeout` | `int` | 全局超时时间（秒）（当 step.timeout 为 None 时使用） |
| `log_dir` | `str` | stdout/stderr 日志文件的目录 |

**返回**：`StepResult` — 包含退出码、耗时、日志路径、状态、错误消息。返回的 `step_type` 始终为 `StepType.WORKLOAD`（占位符）；调用方必须用正确的 `StepType` 重新构建结果。

**注意**：此函数从不抛出 — 所有失败都捕获在 `StepResult.status` 中。

---

#### `extract_metrics(stdout_path: str, metric_defs: list[MetricDef]) -> dict[str, float | None | list[float]]`

从步骤的 stdout 日志文件中提取指标值。

| 参数 | 类型 | 描述 |
|---|---|---|
| `stdout_path` | `str` | 捕获的 stdout 日志文件路径 |
| `metric_defs` | `list[MetricDef]` | 指标提取定义 |

**返回**：`dict[str, float | None | list[float]]` — 指标名称到其提取值的映射。`None` 表示提取失败（无匹配、转换错误）。当 `aggregation: "all"` 时返回列表。

**注意**：此函数从不抛出 — 单个指标失败记录为警告。

---

#### `run_workload(spec: Spec, kernel_label: str, result_dir: str, cgroup_ver: CgroupVersion = CgroupVersion.NONE, state: CampaignState | None = None, state_path: str | None = None) -> RunResult`

执行完整的工作负载运行：prepare → 预热迭代 → 工作负载迭代 → teardown。

| 参数 | 类型 | 描述 |
|---|---|---|
| `spec` | `Spec` | 工作负载规格 |
| `kernel_label` | `str` | 结果中的人类可读内核标签 |
| `result_dir` | `str` | 结果制品的基础目录（日志、result.json） |
| `cgroup_ver` | `CgroupVersion` | 用于环境收集的 cgroup 版本（默认：NONE） |
| `state` | `CampaignState \| None` | 用于步骤级进度持久化的测试活动状态（仅测试活动模式） |
| `state_path` | `str \| None` | 用于进度持久化的 state.json 路径（仅测试活动模式） |

**返回**：`RunResult` — 完整的运行结果，包含所有迭代、指标、环境信息（含 `cgroup_version` 和 `cgroup` 详情）、计时和状态。

**流程**：
1. 解析参数，创建日志目录
2. 执行 prepare 步骤 — 失败时中止运行
3. 执行预热迭代 — 步骤失败仅中止该次迭代
4. 执行工作负载迭代 — 步骤失败仅中止该次迭代
5. 执行 teardown 步骤 — 失败仅为警告
6. 收集环境信息（uname、CPU、内存、磁盘、cgroup_version、cgroup）
7. 返回 `RunResult`

**注意**：当提供 `state` 和 `state_path` 时（测试活动模式），通过 `_flush_progress()` 在每个步骤后持久化步骤级进度以实现崩溃恢复（NFR-2）。

---

### `kmtf.store`

#### `insert(result: RunResult, db_path: str = "/var/lib/kmtf/results.db", disk_dir: str | None = None) -> int`

将 `RunResult` 持久化到 SQLite 并可选择性地以 JSON 形式写入磁盘。

| 参数 | 类型 | 描述 |
|---|---|---|
| `result` | `RunResult` | 要存储的已完成运行结果 |
| `db_path` | `str` | SQLite 数据库文件路径 |
| `disk_dir` | `str \| None` | 如果提供，还将 JSON 文件写入 `{disk_dir}/{kernel_label}/{workload}/{timestamp}/result.json` |

**返回**：`int` — 插入记录的自增行 id。

---

#### `query(kernel: str | None = None, workload: str | None = None, since: str | None = None, until: str | None = None, db_path: str = "/var/lib/kmtf/results.db") -> list[RunResult]`

查询存储的 `RunResult` 对象，带可选过滤条件。

| 参数 | 类型 | 描述 |
|---|---|---|
| `kernel` | `str \| None` | 按 `kernel_label` 过滤（精确匹配） |
| `workload` | `str \| None` | 按工作负载名称过滤（精确匹配） |
| `since` | `str \| None` | ISO 8601 时间戳下限（含） |
| `until` | `str \| None` | ISO 8601 时间戳上限（含） |
| `db_path` | `str` | SQLite 数据库文件路径 |

**返回**：`list[RunResult]` — 匹配的结果，按时间戳降序排列。

---

#### `aggregate(workload: str, metric: str, db_path: str = "/var/lib/kmtf/results.db") -> dict[str, tuple[float, float]]`

对给定工作负载按内核聚合单个指标。

| 参数 | 类型 | 描述 |
|---|---|---|
| `workload` | `str` | 要过滤的工作负载名称 |
| `metric` | `str` | 从每次迭代中提取的指标名称 |
| `db_path` | `str` | SQLite 数据库文件路径 |

**返回**：`dict[str, tuple[float, float]]` — `{内核标签: (均值, 标准差)}` 的映射。仅考虑已完成的运行和 WORKLOAD 类型迭代。如果内核只有一个数据点，标准差为 `0.0`。

---

#### `get_all_kernels(db_path: str = "/var/lib/kmtf/results.db") -> list[str]`

返回数据库中存在的所有不重复内核标签。

| 参数 | 类型 | 描述 |
|---|---|---|
| `db_path` | `str` | SQLite 数据库文件路径 |

**返回**：`list[str]` — 不重复的内核标签，按字母排序。

---

#### `get_all_workloads(db_path: str = "/var/lib/kmtf/results.db") -> list[str]`

返回数据库中存在的所有不重复工作负载名称。

| 参数 | 类型 | 描述 |
|---|---|---|
| `db_path` | `str` | SQLite 数据库文件路径 |

**返回**：`list[str]` — 不重复的工作负载名称，按字母排序。

---

### `kmtf.cgroup`

#### `detect_version() -> CgroupVersion`

检测系统上的活动 cgroup 版本。

**返回**：如果存在统一层次结构（`/sys/fs/cgroup/cgroup.controllers`）则为 `CgroupVersion.V2`；如果存在传统内存控制器（`/sys/fs/cgroup/memory`）则为 `CgroupVersion.V1`；如果两者都不可用则为 `CgroupVersion.NONE`。

---

#### `create(cgroup_def: CgroupDef | None = None) -> CgroupVersion`

创建 `kmtf` cgroup 并应用资源限制。

| 参数 | 类型 | 描述 |
|---|---|---|
| `cgroup_def` | `CgroupDef \| None` | 可选的资源限制。当为 `None` 时，仅创建 cgroup 目录，不应用限制。 |

**返回**：`CgroupVersion` — 检测到的 cgroup 版本。当 cgroup 不可用或无法访问（权限被拒）时返回 `CgroupVersion.NONE`。

**注意**：幂等 — `os.makedirs(..., exist_ok=True)`。失败降级为警告；此函数从不抛出。

---

#### `enter(ver: CgroupVersion) -> None`

将当前进程移入 `kmtf` cgroup。

| 参数 | 类型 | 描述 |
|---|---|---|
| `ver` | `CgroupVersion` | 活动的 cgroup 版本 |

**返回**：`None`。当 `ver` 为 `CgroupVersion.NONE` 时为空操作。此进程的子进程自动继承该 cgroup。

---

#### `leave(ver: CgroupVersion) -> None`

将当前进程移回根 cgroup。

| 参数 | 类型 | 描述 |
|---|---|---|
| `ver` | `CgroupVersion` | 活动的 cgroup 版本 |

**返回**：`None`。当 `ver` 为 `CgroupVersion.NONE` 时为空操作。

---

#### `destroy(ver: CgroupVersion) -> None`

删除 `kmtf` cgroup 目录。

| 参数 | 类型 | 描述 |
|---|---|---|
| `ver` | `CgroupVersion` | 活动的 cgroup 版本 |

**返回**：`None`。当 `ver` 为 `CgroupVersion.NONE` 时为空操作。非空目录错误记录为警告。缺失目录以 DEBUG 级别记录。

---

### `kmtf.campaign`

#### `run_campaign(config: CampaignConfig, specs: list[Spec], state_path: str = "/var/lib/kmtf/state.json", result_base: str = "/var/lib/kmtf/results") -> None`

运行测试活动状态机的一次迭代。设计为每次启动由 `kmtf-controller` systemd 单元调用一次。

| 参数 | 类型 | 描述 |
|---|---|---|
| `config` | `CampaignConfig` | 已解析的测试活动配置 |
| `specs` | `list[Spec]` | 要在每个内核上运行的已解析工作负载 Spec 对象列表 |
| `state_path` | `str` | 跨重启持久化的 JSON 状态文件路径 |
| `result_base` | `str` | 每次运行结果制品的基础目录 |

**返回**：`None`。要么重启系统（不可达的返回），要么发出测试活动完成信号。

**异常**：

| 异常 | 条件 |
|---|---|
| `CampaignError` | `grub-set-default` 失败、2 次重试后内核不匹配、损坏的状态（`kernel_index` 越界）、`reboot` 意外返回 |

---

#### `grub_set_default(entry: str) -> None`

设置默认 grub 启动条目。

| 参数 | 类型 | 描述 |
|---|---|---|
| `entry` | `str` | grub 菜单条目名称（传递给 `grub-set-default`） |

**返回**：`None`。

**异常**：

| 异常 | 条件 |
|---|---|
| `CampaignError` | `grub-set-default` 未在 PATH 中找到或退出非零 |

---

#### `install_systemd_unit(python_bin: str, controller_script: str, state_path: str, config_path: str, specs_dir: str) -> None`

安装并启用 `kmtf-controller` systemd oneshot 单元。

| 参数 | 类型 | 描述 |
|---|---|---|
| `python_bin` | `str` | Python 解释器路径 |
| `controller_script` | `str` | 控制器入口脚本路径 |
| `state_path` | `str` | state.json 路径（传递给服务） |
| `config_path` | `str` | kernels.yaml 路径（传递给服务） |
| `specs_dir` | `str` | specs 目录路径（传递给服务） |

**返回**：`None`。

**异常**：

| 异常 | 条件 |
|---|---|
| `CampaignError` | `systemctl daemon-reload`、`enable` 或单元文件写入失败 |

---

### `kmtf.report`

#### `generate_report(store_path: str = "/var/lib/kmtf/results.db", baseline_label: str = "", fmt: str = "table", output: str | None = None) -> None`

生成跨内核的对比报告。

| 参数 | 类型 | 描述 |
|---|---|---|
| `store_path` | `str` | SQLite 结果数据库路径 |
| `baseline_label` | `str` | 用作百分比变化比较基线的内核标签 |
| `fmt` | `str` | 输出格式：`"table"`（rich 终端表格，含均值±标准差和百分比变化行）、`"json"`（机器可读 JSON）或 `"html"`（自包含 HTML，含 CSS 柱状图） |
| `output` | `str \| None` | 报告写入的文件路径；如果为 `None` 则输出到 stdout |

**返回**：`None`。

**异常**：

| 异常 | 条件 |
|---|---|
| `ValueError` | 未知格式，或 `baseline_label` 为空 |
| `FileNotFoundError` | `store_path` 处不存在存储数据库 |

---

## 存储模式

```sql
-- 表：runs
-- 每行存储一次已完成或失败的运行。完整的 RunResult 以 JSON 形式存储在
-- result_json 中；反规范化列支持索引查询。
CREATE TABLE IF NOT EXISTS runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kernel          TEXT NOT NULL,              -- uname -r 发行版字符串
    kernel_label    TEXT NOT NULL,              -- 人类可读的内核标签
    workload        TEXT NOT NULL,              -- 来自 spec.name 的工作负载名称
    timestamp       TEXT NOT NULL,              -- ISO 8601 运行开始时间戳
    duration_sec    REAL NOT NULL,              -- 总墙钟耗时
    status          TEXT NOT NULL,              -- RunStatus 值："completed"、"failed"、"timeout"
    result_json     TEXT NOT NULL,              -- 序列化为 JSON 的完整 RunResult
    created_at      TEXT DEFAULT (datetime('now'))
);

-- 常见查询模式的索引
CREATE INDEX IF NOT EXISTS idx_kernel    ON runs(kernel);
CREATE INDEX IF NOT EXISTS idx_workload  ON runs(workload);
CREATE INDEX IF NOT EXISTS idx_timestamp ON runs(timestamp);
```

**设计说明**：

- SQLite 使用 WAL 日志模式 — 允许并发读取而不阻塞。
- `result_json` 包含通过 `dataclasses.asdict` + `json.dumps` 序列化的完整 `RunResult` 对象。`_KMTFEncoder` 确保 `Enum` 成员以 `.value` 字符串形式写入。
- 反规范化列支持在不解析 JSON 的情况下进行高效的过滤查询（`WHERE kernel_label = ?` 等）。
- 无外键、无触发器、无视图 — 保持简单。
- `created_at` 默认为 SQLite 的 `datetime('now')` 用于审计追踪。

---

## CLI 契约

### 退出码

| 退出码 | 含义 |
|---|---|
| `0` | 成功 |
| `1` | `SpecError`、`ConfigError` 或通用 `KMTFError`（验证/解析失败） |
| `2` | `CampaignError`（致命测试活动失败：grub 失败、重试后内核不匹配） |
| `130` | `KeyboardInterrupt`（SIGINT） |

### 子命令

| 命令 | 参数 | 描述 |
|---|---|---|
| `kmtf run` | `--spec PATH [--result-dir DIR]` | 在当前内核上运行单个工作负载 |
| `kmtf campaign` | `--config PATH [--specs-dir DIR]` | 启动多内核测试活动 |
| `kmtf report` | `--baseline LABEL [--format table\|json\|html] [--output PATH] [--db PATH]` | 生成对比报告 |
| `kmtf query` | `[--kernel LABEL] [--workload NAME] [--since ISO] [--until ISO] [--aggregate W/M] [--list-kernels] [--list-workloads] [--db PATH]` | 从数据库查询历史结果 |
| `kmtf status` | *(无)* | 从 `state.json` 显示测试活动进度 |
| `kmtf cancel` | *(无)* | 取消正在运行的测试活动（删除状态 + systemd 单元） |
| `kmtf --verbose` | *(全局标志)* | 启用 DEBUG 级别日志记录 |

### stdout / stderr 约定

- **正常输出**（运行摘要、报告表格、状态）发送到 **stdout**。
- **错误消息**发送到 **stderr**，格式为：`Error: <message>` 或 `Campaign error: <message>`。
- **日志输出**（INFO、WARNING、DEBUG、ERROR）通过 `logging.basicConfig` 发送到 **stderr**，格式为 `%(asctime)s [%(levelname)s] %(message)s`。
- **报告生成** 使用 `--output` 时写入文件；不使用 `--output` 时打印到 stdout。
- **中断** 将 `"Interrupted."` 打印到 stderr。

### 日志记录

- 默认级别：`INFO`。
- `--verbose` / `-v`：`DEBUG`。
- 日志格式：`2026-06-13 10:00:00,123 [INFO] Running workload 'leveldb' on kernel '6.6.0'`。
- 每个模块使用 `logger = logging.getLogger(__name__)` — 日志消息在日志记录器名称中包含模块路径。
