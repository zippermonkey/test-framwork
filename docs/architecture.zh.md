# KMTF 架构

## 概述

KMTF（内核微基准测试框架）是一个确定性、声明式的操作系统基准测试框架。它在真实工作负载下比较 Linux 内核版本，支持通过 grub 冷重启实现全自动多内核循环，并生成结构化的终端、JSON 和自包含 HTML 报告。

### 项目目标

- **比较内核**：衡量不同内核版本或功能开关（例如主动内存回收开/关）之间的性能差异。
- **无人值守循环**：通过用户指定的内核顺序重启，在每次启动后从中断处继续，直到每个内核都经过所请求次数的测试。
- **声明式工作负载**：新工作负载以纯 YAML 规格文件的形式添加——无需修改框架代码。
- **确定性**：执行路径仅依赖于规格文件、内核配置和状态；运行时没有任何 AI 或 LLM 参与。
- **自包含**：一个 Python 包；依赖 PyYAML、rich 和标准库。SQLite 存储所有结果。

### 高层数据流

```
                    ┌──────────────┐
                    │    CLI       │  argparse 子命令：run / campaign / report / status / cancel
                    └──────┬───────┘
                           │
        ┌──────────────────┼──────────────────┐
        ▼                  ▼                  ▼
   ┌─────────┐      ┌──────────┐       ┌──────────┐
   │  spec   │      │  config  │       │  report  │
   │ .py     │      │  .py     │       │  .py     │
   │ 解析 &  │      │ 测试活动 │       │ 表格 /   │
   │ 验证    │      │ 内核     │       │ json /   │
   └────┬────┘      └────┬─────┘       │ html     │
        │                │             └────┬─────┘
        ▼                ▼                  │
   ┌─────────┐      ┌──────────┐            │
   │ runner  │      │ campaign │            │
   │ .py     │◄─────│  .py     │            │
   │ 执行步骤 │      │ 状态机   │            │
   │ & 指标   │      └────┬─────┘            │
   └────┬────┘           │                  │
        │                │                  │
        ▼                ▼                  │
   ┌─────────┐      ┌──────────┐            │
   │ cgroup  │      │  store   │◄───────────┘
   │ .py     │      │  .py     │
   │ v1/v2   │      │ SQLite + │
   │ 隔离    │      │ JSON     │
   └─────────┘      └──────────┘
```

### 模块依赖图

```
                    ┌──────────┐
                    │  types   │  （零依赖）
                    └────┬─────┘
                         │
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
     ┌─────────┐   ┌─────────┐   ┌──────────┐
     │  spec   │   │ config  │   │  cgroup  │
     │ .py     │   │ .py     │   │  .py     │
     └────┬────┘   └────┬────┘   └──────────┘
          │              │
          ▼              │
     ┌─────────┐         │
     │ runner  │         │
     │ .py     │         │
     └────┬────┘         │
          │              │
          ▼              ▼
     ┌──────────┐  ┌──────────┐
     │  store   │  │ campaign │
     │ .py      │  │ .py      │
     └────┬─────┘  └──────────┘
          │
          ▼
     ┌──────────┐
     │  report  │
     │ .py      │
     └──────────┘

     ┌──────────┐
     │   cli    │  （导入 spec、config、runner、cgroup、campaign、store、report）
     │  .py     │
     └──────────┘
```

- `types.py` 是唯一的瓶颈——每个模块都依赖它，而它不依赖任何东西。
- `runner.py` 依赖 `spec.py`（用于 `resolve_params`、`substitute_params`）。
- `campaign.py` 依赖 `config.py`、`runner.py`、`store.py` 和 `cgroup.py`。
- `cli.py` 编排一切；它是唯一导入所有其他模块的模块。

---

## 模块设计

### types.py — 数据模型

**用途**：定义框架中使用的所有 dataclass、enum 和异常。

**导出**：

| 符号 | 类型 | 说明 |
|---|---|---|
| `KMTFError` | 基础异常 | 所有框架错误均继承自此 |
| `SpecError` | 异常 | 规格文件解析/验证失败 |
| `ConfigError` | 异常 | 测试活动配置解析/验证失败 |
| `StepError` | 异常 | 步骤执行失败 |
| `CgroupError` | 异常 | Cgroup 操作失败 |
| `CampaignError` | 异常 | 测试活动致命错误 |
| `StepType` | Enum | `PREPARE`、`WARMUP`、`WORKLOAD`、`TEARDOWN` |
| `RunStatus` | Enum | `COMPLETED`、`FAILED`、`SKIPPED`、`TIMEOUT` |
| `CgroupVersion` | Enum | `V1`、`V2`、`NONE` |
| `ParamDef` | Dataclass | `type`、`default`、`description` |
| `StepDef` | Dataclass | `id`、`run`、`label`、`timeout` |
| `MetricDef` | Dataclass | `name`、`step`、`pattern`、`group`、`transform`、`unit`、`aggregation` |
| `CgroupDef` | Dataclass | `memory_max`、`memory_high` |
| `Spec` | Dataclass | 完整工作负载规格文件（params、cgroup、phases、iterations、metrics、timeout） |
| `KernelConfig` | Dataclass | `name`、`label`、`kernel_path` |
| `CampaignConfig` | Dataclass | `kernels`、`order`、`cycles` |
| `StepResult` | Dataclass | 每步结果（退出码、持续时间、日志路径、状态） |
| `IterationResult` | Dataclass | 每次迭代结果（步骤、持续时间、指标） |
| `RunResult` | Dataclass | 完整运行结果（内核、工作负载、迭代、环境、参数） |
| `WorkloadProgress` | Dataclass | 活动期间步骤级进度跟踪 (workload_name, phase, step_index, iteration_index) |
| `CampaignState` | Dataclass | 序列化的测试活动进度（cycle、kernel_index、completed_kernels、retry_count、workload_progress） |

**设计决策**：

- Dataclass 使用 `from __future__ import annotations`——清晰的前向引用，无运行时开销。
- Enum 使用字符串值（`"prepare"`、`"completed"` 等），以便直接序列化为 JSON。
- `list` 字段通过 `field(default_factory=list)` 默认为空，以避免可变默认值的陷阱。
- 结果类型（`StepResult`、`IterationResult`、`RunResult`）按约定不可变（构造后不可修改）；runner 在覆盖 `step_type` 时重新构建它们。

**处理的边界情况**：

- `RunStatus.SKIPPED` 已定义但当前 runner 未发出——保留供将来使用（例如当依赖步骤失败时跳过步骤）。
- `CgroupVersion.NONE` 使 cgroup 操作无条件成为空操作，无需在每个调用点进行特殊检查。

---

### spec.py — 规格文件加载

**用途**：加载、验证和参数替换 YAML 工作负载规格文件。

**关键函数**：

| 函数 | 签名 | 说明 |
|---|---|---|
| `load_spec` | `(path: str) -> Spec` | 完整解析 + 验证；任何失败均抛出 `SpecError` |
| `resolve_params` | `(spec: Spec) -> dict[str, object]` | 将参数展开为 `{name: default}` |
| `substitute_params` | `(template: str, params: dict[str, object]) -> str` | 替换 `{param}` 占位符 |

**设计决策**：

- 单遍验证：`load_spec` 读取 YAML，按严格顺序验证每个字段，并返回完全填充的 `Spec`。没有"先解析再验证"的两阶段做法——所有检查在构造过程中完成，因此不可能存在无效的 `Spec` 对象。
- 自定义 `_SafeFormatter`（`string.Formatter` 的子类）在模板引用未知参数时抛出 `SpecError` 而非 `KeyError`——提供更好的错误消息。
- 步骤 id 唯一性在所有阶段（prepare + run.steps + teardown）中统一检查，而非按阶段分别检查。
- 指标 `step` 引用仅针对 `run.steps` id 进行验证——指标不能引用 prepare 或 teardown 步骤。

**错误处理**：

- 每次验证失败都会抛出带有路径式消息的 `SpecError`（例如 `"metrics[2].step 'fillseq' not found in run.steps"`），指向精确的字段。
- 文件未找到和 YAML 解析错误被包装在 `SpecError` 中。
- 空规格文件（YAML `null`）被显式拒绝。

**边界情况**：

- 没有 `params` 部分的规格文件 → 空字典，无错误。
- 没有 `cgroup` 部分的规格文件 → `cgroup=None`。
- 没有 `prepare` / `teardown` → 空列表。
- `group: 0` 被接受但在指标提取时发出警告（小于 1 的 group 编号不常见）。
- `StepDef` 上 `timeout: None` 表示"继承全局超时"——在执行时解析。

---

### config.py — 测试活动配置

**用途**：加载/验证测试活动 YAML（`kernels.yaml`）并持久化/恢复测试活动状态（`state.json`）。

**关键函数**：

| 函数 | 签名 | 说明 |
|---|---|---|
| `load_campaign` | `(path: str) -> CampaignConfig` | 解析 + 验证 kernels.yaml |
| `load_state` | `(path: str = DEFAULT) -> CampaignState \| None` | 加载 state.json；若缺失则返回 `None` |
| `save_state` | `(state: CampaignState, path: str = DEFAULT) -> None` | 原子写入 state.json |

**设计决策**：

- `load_state` 对于缺失文件（首次启动）返回 `None` 而非抛出异常——调用者（campaign.py）初始化全新状态。损坏的 JSON 仍会抛出异常。
- `load_state` 通过将 `retry_count` 默认为 0 来处理缺少该字段的旧状态文件。
- `save_state` 写入 `.tmp` 文件，执行 `fsync`，然后原子重命名——即使写入中途断电也能保证崩溃安全。最坏情况是丢失最新增量（下次启动时重做）。

**错误处理**：

- 所有验证失败都抛出带有精确字段消息的 `ConfigError`。
- `retry_count` 向后兼容：在构造 `CampaignState` 之前执行 `data.setdefault("retry_count", 0)`。

**边界情况**：

- 空内核列表 → `ConfigError`。
- 重复的内核标签 → `ConfigError`。
- `campaign.order` 引用了不在内核列表中的标签 → `ConfigError`。
- `cycles < 1` → `ConfigError`。

---

### cgroup.py — Cgroup 管理

**用途**：检测 cgroup 版本，创建/销毁 `kmtf` cgroup，应用内存限制，以及移入/移出当前进程。

**关键函数**：

| 函数 | 签名 | 说明 |
|---|---|---|
| `detect_version` | `() -> CgroupVersion` | 检查 `/sys/fs/cgroup` 文件系统 |
| `create` | `(cgroup_def: CgroupDef \| None) -> CgroupVersion` | 创建 cgroup 目录，应用限制 |
| `enter` | `(ver: CgroupVersion) -> None` | 将当前 PID 移入 kmtf cgroup |
| `leave` | `(ver: CgroupVersion) -> None` | 将当前 PID 移回根 cgroup |
| `destroy` | `(ver: CgroupVersion) -> None` | 移除 kmtf cgroup 目录 |

**设计决策**：

- 所有函数显式接受 `CgroupVersion` 参数，而非在内部调用 `detect_version`。这避免了重复的文件系统探测，并使空操作路径（`CgroupVersion.NONE`）变得简单。
- `create` 是幂等的（使用 `exist_ok=True`）——可安全地在多次重启间多次调用。
- 内存限制解析失败记录为警告，不抛出异常——`memory.max` 中有拼写错误的规格文件不应中止整个测试活动。
- `memory.high` 在 cgroup v1 上被静默忽略（无等效接口）。
- `enter`/`leave` 失败记录为警告——基准测试仍然运行，只是没有资源隔离。

**关键算法 — 内存值解析**：

```
_parse_memory_bytes("4G")  → 4 * 1024³  = 4294967296
_parse_memory_bytes("512M") → 512 * 1024² = 536870912
_parse_memory_bytes("1024") → 1024
```

**边界情况**：

- 无可用的 cgroup → `CgroupVersion.NONE`；所有操作变为空操作。
- 创建 cgroup 目录权限被拒绝 → 记录日志，返回 `NONE`。
- `destroy` 时目录非空（存在子进程）→ 记录警告，不致命。
- `destroy` 时目录已不存在 → 空操作（捕获 `FileNotFoundError`）。

---

### runner.py — 步骤执行与指标提取

**用途**：通过子进程执行工作负载步骤，捕获 stdout/stderr，使用正则表达式提取指标，并生成结构化的 `RunResult` 对象。

**关键函数**：

| 函数 | 签名 | 说明 |
|---|---|---|
| `execute_step` | `(step: StepDef, params: dict, timeout: int, log_dir: str) -> StepResult` | 单次子进程执行 |
| `extract_metrics` | `(stdout_path: str, metric_defs: list[MetricDef]) -> dict[str, float \| None \| list[float]]` | 正则匹配 + 变换 + 聚合 |
| `run_workload` | `(spec: Spec, kernel_label: str, result_dir: str, cgroup_ver: CgroupVersion, state: CampaignState \| None, state_path: str \| None) -> RunResult` | 完整的 prepare→warmup→workload→teardown |
| `_get_environment` | `(cgroup_ver: CgroupVersion, cgroup_def: CgroupDef \| None) -> dict` | 收集机器信息 + cgroup 详情 |
| `_flush_progress` | `(state, state_path, phase, step_index, iteration_index) -> None` | 活动期间持久化步骤级进度 |

**设计决策**：

- `execute_step` 不知道步骤的阶段——它返回带有占位 `step_type` 的 `StepResult`；调用者（`run_workload`）用正确的 `StepType` 覆盖它。这种分离使 `execute_step` 纯粹专注于子进程机制。
- 预热和工作负载迭代使用相同的执行逻辑；唯一区别是 `StepType` 标记。这使核心循环保持 DRY。
- Prepare 失败中止整个运行（status = `FAILED`，跳过 warmup + workload，仍然执行 teardown）。
- 工作负载迭代中某步骤失败仅中止_该次迭代_——下一次迭代重新开始。
- Teardown 失败仅作为警告；它们从不影响运行状态。
- 环境信息收集在 teardown 之后进行，以反映运行期间的状态。

**关键算法 — 指标提取**：

```
1. 读取整个 stdout 文件
2. 对每个 MetricDef：
   a. re.findall(pattern, text) → 匹配列表
   b. 无匹配 → 记录警告，metric = None
   c. 从每个匹配中提取第 N 组（1 索引 → 0 索引）
   d. 将字符串转换为 float（ValueError 时记录警告 + 跳过）
   e. 应用变换：eval(transform, {"__builtins__": {}}, {"value": v, "abs": abs, ...})
   f. 聚合：first | last | mean | median | all
```

**关键算法 — 指标变换安全性**：

`transform` 字段在禁用 `__builtins__` 且仅暴露五个安全函数（`abs`、`round`、`min`、`max` 以及 `value` 变量）的环境中进行求值。这防止了 YAML 规格文件中的任意代码执行，同时支持常见的变换，如 `"1 / value * 1_000_000"` 或 `"round(value, 2)"`。

**边界情况**：

- `extract_metrics` stdout 文件缺失 → 返回 `{}`（空字典）。
- 无捕获组的正则模式 → `re.findall` 返回字符串；视为单组匹配处理。
- 有捕获组的正则模式 → `re.findall` 返回元组；从元组中解析组索引。
- 组索引超出范围 → 记录警告，跳过该匹配。
- Float 转换失败 → 记录警告，跳过该值。
- 变换求值失败 → 记录警告，保留原始值。
- 零次预热迭代 → 预热循环干净跳过。
- 所有迭代均失败 → `RunResult.status = FAILED`，`error_message` 设置为 prepare 失败原因。

---

### store.py — SQLite 持久化

**用途**：将 `RunResult` 对象存储在 SQLite 中并可选择以 JSON 格式写入磁盘；使用过滤器查询结果；跨内核聚合指标。

**关键函数**：

| 函数 | 签名 | 说明 |
|---|---|---|
| `insert` | `(result: RunResult, db_path: str, disk_dir: str \| None) -> int` | 持久化到 SQLite + 可选的 JSON 文件 |
| `query` | `(kernel, workload, since, until, db_path) -> list[RunResult]` | 带过滤的查询，按时间戳降序排列 |
| `get_all_kernels` | `(db_path: str) -> list[str]` | 去重的内核标签 |
| `get_all_workloads` | `(db_path: str) -> list[str]` | 去重的工作负载名称 |
| `aggregate` | `(workload: str, metric: str, db_path: str) -> dict[str, tuple[float, float]]` | `{kernel_label: (mean, stddev)}` |

**设计决策**：

- 双重持久化：SQLite 用于查询，磁盘 JSON 用于人工检查和可移植性。JSON 文件是同一 `result_json` 列的完整序列化。
- `result_json` 将完整的 `RunResult` 存储为 JSON——不将迭代或步骤规范化为单独的表。在简单性和范式纯粹性之间选择了前者；数据量很小（数百次运行，而非数百万次）。
- SQLite 使用 WAL 模式——写入期间的并发读取是安全的。
- `_KMTFEncoder` 将 `Enum` 成员序列化为其 `.value` 字符串，以获得干净的 JSON 输出。
- `_deserialize_run` 重构完整的 `RunResult` 对象，包括从字符串值重构 `StepType` 和 `RunStatus` enum。

**错误处理**：

- `insert` 每次调用打开并关闭一个连接——无连接池复杂性，对于预期的吞吐量（每次测试活动运行数十次插入）是可接受的。
- `aggregate` 仅考虑 `status = 'completed'` 的运行和 `step_type = 'workload'` 的迭代。
- 单个数据点 → `stddev = 0.0`。

**边界情况**：

- 数据库目录缺失 → `_get_conn` 使用 `os.makedirs` 创建。
- `query` 返回空结果集 → `[]`。
- `disk_dir=None` → 完全跳过磁盘写入。

---

### report.py — 报告生成

**用途**：查询存储的结果并以终端（rich 表格）、JSON 或自包含 HTML 格式呈现比较报告。

**关键函数**：

| 函数 | 签名 | 说明 |
|---|---|---|
| `generate_report` | `(store_path, baseline_label, fmt, output) -> None` | 主入口点 |
| `_render_table` | `(runs, baseline, metrics) -> str` | Rich 终端表格 |
| `_render_json` | `(runs, baseline, metrics) -> str` | JSON 数组 |
| `_render_html` | `(runs, baseline, metrics) -> str` | 自包含 HTML |
| `_compute_stats` | `(values: list[float]) -> dict` | 均值 + 标准差 + CV + outlier_indices |

**设计决策**：

- 单次查询预先获取所有运行结果；然后按 workload × metric 进行本地分组。这避免了 N+1 查询，并使报告逻辑与数据库无关。
- 基准标签在渲染_之前_验证——如果请求的基准在结果中不存在，则抛出带有可用内核标签的 `ValueError`。
- **CV（变异系数）** = `(stddev / mean) * 100%`，由 `_compute_stats` 返回，在表格和 HTML 格式中作为结果一致性的指标显示。
- **异常值检测**：与均值偏差超过 2 个标准偏差的值被标记。`_compute_stats` 返回 `outlier_indices`（从 0 开始）；`outlier_count` 在 JSON 和 HTML 报告中显示。
- HTML 是真正自包含的：所有 CSS 内联在 `<style>` 块中，无外部字体或 JS 库。CSS flexbox 柱状图带有颜色编码的柱子（绿色 = 更好，红色 = 更差，蓝色 = 基准）。
- 终端表格使用带有 capture 功能的 `rich.Console`，以便渲染为字符串后打印或写入文件。

**边界情况**：

- 无已完成运行 → 渲染 "No completed runs found."（表格）、`"[]"`（JSON）或最小化的 HTML 文档。
- 单个数据点 → `stddev = None`，显示为 `"mean"` 不带 `±`。
- 基准内核对某指标有零个值 → 百分比变化为 `"N/A"`。
- 未知格式 → `ValueError`。

---

### campaign.py — 测试活动状态机

**用途**：驱动多内核测试活动生命周期：状态管理、内核验证、基于 grub 的重启循环、systemd 单元安装。

**关键函数**：

| 函数 | 签名 | 说明 |
|---|---|---|
| `run_campaign` | `(config, specs, state_path, result_base) -> None` | 状态机的一次节拍 |
| `grub_set_default` | `(kernel_path: str) -> None` | 通过 `grubby --set-default` 设置默认启动内核 |
| `install_systemd_unit` | `(exec_path, config_path, specs_dir) -> None` | 安装并启用 kmtf-controller.service |
| `_reboot` | `() -> None` | 重启系统（终止） |

**关键算法 — 状态机**：

```
1. load_state → 若为 None：初始化 CampaignState（cycle=1, kernel_index=0, retry_count=0）
2. 若 _all_kernels_complete → 写入哨兵文件，禁用单元，返回
3. 从 config.order[state.kernel_index] 确定当前内核
4. 验证 uname -r 与目标内核名称匹配：
   - 不匹配 → retry_count++，grubby --set-default + 重启（最多 2 次重试）
   - 匹配 → retry_count=0，继续
5. 对每个 Spec：
   - cgroup.create → cgroup.enter → run_workload → store.insert
   - cgroup.leave → cgroup.destroy（始终在 finally 中）
   - 单个工作负载失败不会中止测试活动
6. 推进：completed_kernels[label]++，kernel_index = (index+1) % len(order)
   - kernel_index 回绕到 0 → cycle++
7. save_state
8. 若 _all_kernels_complete → 写入哨兵文件，禁用单元，返回
9. 为下一个内核执行 grubby --set-default，save_state，重启
```

**关键算法 — 原子状态持久化**：

`config.save_state` 写入 `state.json.tmp`，调用 `fsync()`，然后执行 `os.rename`。如果写入中途断电，`.tmp` 文件不完整/损坏，但真正的 `state.json`（来自上一次成功保存）完好无损。下次启动时，测试活动从上次检查点的状态恢复。

**设计决策**：

- `run_campaign` 设计为每次启动调用一次——它恰好处理一个内核。systemd `Type=oneshot` 单元调用它，末尾的 `_reboot()` 触发下一次启动。
- 内核不匹配重试：`retry_count >= 2` 抛出 `CampaignError` 而非无限循环——这防止了在 grub 配置损坏时出现无限重启循环。
- 单个工作负载异常被捕获并记录；测试活动继续下一个工作负载。这实现了 NFR-1（单次测试失败不影响其他测试）。
- 每个工作负载独立包裹 cgroup enter/leave/destroy 的 try/finally，而非每个测试活动——为每个工作负载设置全新的 cgroup。

**边界情况**：

- `state.json` 缺失 → 全新的测试活动初始化。
- `kernel_index` 超出范围 → `CampaignError`（使用已验证的配置不应发生）。
- `grubby` 不在 PATH 上 → `CampaignError`。
- 完成时 `systemctl disable` 失败 → 记录警告，不致命。
- `reboot` 命令返回（以某种方式）→ `CampaignError`。

---

### cli.py — CLI 入口点

**用途**：解析 CLI 参数，分派到子命令处理程序，处理顶层错误格式和退出码。

**子命令**：

| 命令 | 处理函数 | 描述 |
|---|---|---|
| `kmtf run` | `cmd_run` | 单次工作负载执行 |
| `kmtf campaign` | `cmd_campaign` | 多内核测试活动 |
| `kmtf report` | `cmd_report` | 比较报告 |
| `kmtf query` | `cmd_query` | 查询历史结果 |
| `kmtf status` | `cmd_status` | 测试活动进度 |
| `kmtf cancel` | `cmd_cancel` | 取消测试活动 |

**设计决策**：

- `main()` 是唯一入口点；它配置日志、解析参数并分派。
- 顶层异常处理将领域异常转换为退出码：
  - `SpecError` / `ConfigError` → 退出码 1
  - `CampaignError` → 退出码 2
  - `KeyboardInterrupt` → 退出码 130
- `cmd_run` 在 `args.result_dir` 下创建自己的基于时间戳的结果目录。
- `cmd_campaign` 如果测试活动已在运行中，则提示确认。
- `cmd_cancel` 处理三种状态：活跃（移除状态 + 禁用单元）、仅有单元（无状态文件）和无操作（空操作）。
- `cmd_query` 支持三种模式：`--list-kernels`/`--list-workloads`（列表）、`--aggregate`（统计）和带过滤器的查询（可选的 `--kernel`、`--workload`、`--since`、`--until`）。

**边界情况**：

- `kmtf campaign` 在 `--specs-dir` 中没有规格文件 → 退出码 1 并显示消息。
- `kmtf report` 使用不存在的数据库 → 退出码 1 并显示错误消息。
- `--verbose` 标志在 `INFO` 和 `DEBUG` 日志级别之间切换。

---

## 数据流图

### 运行流程

```
CLI (kmtf run --spec leveldb.yaml)
  │
  ▼
spec.load_spec("leveldb.yaml")           → Spec 对象
  │
  ▼
cgroup.create(spec.cgroup)               → CgroupVersion
  │
  ▼
cgroup.enter(ver)                        → pid 移入 kmtf cgroup
  │
  ▼
runner.run_workload(spec, kernel, dir)   → RunResult
  │   ├── resolve_params(spec)
  │   ├── prepare 步骤（串行，快速失败）
  │   ├── warmup 迭代（N× run_steps）
  │   ├── workload 迭代（M× run_steps + extract_metrics）
  │   └── teardown 步骤（串行，尽力而为）
  │
  ▼
cgroup.leave(ver)                        → pid 移回根 cgroup
  │
  ▼
cgroup.destroy(ver)                      → 移除 kmtf 目录
  │
  ▼
store.insert(result, disk_dir=...)       → SQLite 行 + JSON 文件
  │
  ▼
_print_run_summary(result)               → stdout
```

### 测试活动流程

```
CLI (kmtf campaign --config kernels.yaml --specs-dir specs/)
  │
  ▼
config.load_campaign("kernels.yaml")     → CampaignConfig
  │
  ▼
install_systemd_unit()                   → kmtf-controller.service
  │
  ▼
campaign.run_campaign(config, specs)
  │
  ▼
[重启 → systemd 启动 kmtf-controller]
  │
  ▼
run_campaign(config, specs)   [每次启动调用一次]
  │
  ├── load_state → CampaignState（或初始化新的）
  ├── 检查完成 → 若完成：哨兵文件 + 禁用
  ├── 验证 uname -r → 不匹配：重试/重启
  ├── 对每个 spec：cgroup + run_workload + store
  ├── 推进状态：cycle++, kernel_index++
  ├── save_state
  └── grubby --set-default + reboot → [重启]
```

### 报告流程

```
CLI (kmtf report --baseline baseline --format html --output report.html)
  │
  ▼
store.query()                            → list[RunResult]
  │
  ▼
_discover_workload_metrics(runs)         → {workload: {metric_names}}
  │
  ▼
_collect_run_metric_values() 每对        → {kernel_label: [values]}
  │
  ▼
_compute_stats 每个内核                  → {kernel_label: (mean, stddev)}
  │
  ▼
_render_{table|json|html}()              → 格式化字符串
  │
  ▼
stdout 或输出文件
```

---

## 关键算法

### 指标提取

指标引擎支持五种聚合模式、安全的变换以及在每个阶段的健壮错误处理。无法解析为 float 的匹配项被单独跳过；单个错误匹配不会污染整个指标。变换通过 `eval` 结合 `{"__builtins__": {}}` 进行沙盒化。

### 测试活动状态机

测试活动是一个持久化到 `state.json` 的有限状态机。每次启动处理一个内核；状态在结束时推进。内核顺序是一个环：在 `campaign.order` 中最后一个内核之后，`kernel_index` 回绕到 0 并且 `cycle` 递增。完成状态在每个内核工作前后均进行检查。

### 原子状态持久化

`save_state` 使用临时文件 + fsync + 重命名的模式。文件绝不原地截断。写入期间的崩溃会使上一个有效检查点保持完好。

### Cgroup 版本检测

检测顺序是先 V2（检查 `cgroup.controllers`），然后 V1（检查 `/sys/fs/cgroup/memory/`）。V2 是现代默认值并优先；V1 检测是旧系统的回退。

### 指标变换的安全求值

`transform` 表达式在空的 `__builtins__` 字典和受限命名空间中求值：`{"value": v, "abs": abs, "round": round, "min": min, "max": max}`。这阻止了任意代码执行，同时支持单位转换和归一化所需的常用算术变换。
