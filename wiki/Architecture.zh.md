# KMTF 架构

## 项目目标

KMTF（内核微基准测试框架）是一个**确定性的、声明式的**操作系统基准测试框架，构建目标如下：

- **比较 Linux 内核** — 在真实工作负载下，衡量不同内核版本或功能开关（例如主动内存回收开/关）之间的性能差异。
- **无人值守运行测试活动** — 通过 grub 冷重启按照用户指定的内核顺序依次重启，每次启动后从上次中断处继续，直到每个内核都完成了请求的循环次数。
- **声明式** — 新的工作负载以纯 YAML 规格文件形式添加；无需修改框架代码。
- **确定性** — 执行路径仅依赖于规格文件、内核配置和持久化状态。运行时没有任何 AI 或 LLM 参与。
- **自包含** — 一个仅依赖 PyYAML、rich 和标准库的 Python 包。所有结果存储在 SQLite 中。

### 明确的非目标

- 无 AI/LLM 运行时参与。
- 无内核功能开关控制 — 用户在构建/grub 阶段设置内核配置。
- 无预置基准测试套件 — 工作负载完全由规格文件定义。
- 无 kexec — grub 冷重启保证干净的硬件状态，确保可复现的基准测试。

---

## 高层数据流

```
                                   ┌────────────────┐
       specs/*.yaml ──────────────▶│                │
       kernels.yaml ──────────────▶│      CLI       │────▶ stdout / stderr
                                   │   (cli.py)     │────▶ exit codes
                                   │                │
                                   └───────┬────────┘
                                           │
          ┌────────────────────────────────┼─────────────────────────────┐
          │                                │                             │
          ▼                                ▼                             ▼
   ┌────────────┐                  ┌────────────┐                ┌────────────┐
   │  spec.py   │                  │ config.py  │                │ report.py  │
   │            │                  │            │                │            │
   │ Parse YAML │                  │ Load       │                │ Query      │
   │ Validate   │                  │ kernels/   │                │ store,     │
   │ Resolve    │                  │ state      │                │ compute    │
   │ params     │                  │ Persist    │                │ stats,     │
   └─────┬──────┘                  └─────┬──────┘                │ render     │
         │                               │                       └─────┬──────┘
         │ spec objects                  │ state                       │
         ▼                               ▼                             │
   ┌────────────┐                  ┌────────────┐                      │
   │ runner.py  │◄─────────────────│campaign.py │                      │
   │            │  run_workload()  │            │                      │
   │ Execute    │                  │ State      │                      │
   │ steps      │                  │ machine    │                      │
   │ Extract    │                  │ Grub ops   │                      │
   │ metrics    │                  │ Reboot     │                      │
   └─────┬──────┘                  └─────┬──────┘                      │
         │                               │                             │
         │ stdout/stderr logs            │ RunResult                   │
         ▼                               ▼                             │
   ┌────────────┐                  ┌────────────┐                      │
   │ cgroup.py  │                  │  store.py  │◄─────────────────────┘
   │            │                  │            │
   │ v1/v2      │                  │ SQLite +   │
   │ detection  │                  │ JSON disk  │
   │ create/    │                  │ Query/     │
   │ enter/     │                  │ Aggregate  │
   │ leave/     │                  │            │
   │ destroy    │                  └────────────┘
   └────────────┘
```

**流程说明**：

1. **CLI** 解析子命令（`run`、`campaign`、`report`、`query`、`status`、`cancel`）。
2. **spec.py** 加载并验证 YAML 工作负载规格文件为 `Spec` 对象。
3. **config.py** 加载 `kernels.yaml` 为 `CampaignConfig` 并持久化 `CampaignState`。
4. **runner.py** 通过子进程执行步骤，用正则表达式提取指标，并生成 `RunResult` 对象。
5. **campaign.py** 编排多内核循环：验证内核，运行所有工作负载，推进状态，切换 grub 条目，重启。
6. **cgroup.py** 管理 v1/v2 cgroup 检测、创建、进入/退出以及内存限制。
7. **store.py** 将 `RunResult` 对象持久化到 SQLite 和可选的 JSON 磁盘文件；提供查询和聚合 API。
8. **report.py** 查询存储，计算每个内核的统计数据，并以表格/JSON/HTML 格式渲染报告。

---

## 模块依赖图

```
                          ┌──────────┐
                          │  types   │  (零依赖)
                          └────┬─────┘
                               │
               ┌───────────────┼───────────────┐
               ▼               ▼               ▼
          ┌─────────┐    ┌─────────┐    ┌──────────┐
          │  spec   │    │ config  │    │  cgroup  │
          │ .py     │    │ .py     │    │  .py     │
          └────┬────┘    └────┬────┘    └──────────┘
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
          │   cli    │  (间接导入除 types 外的所有模块)
          │  .py     │
          └──────────┘
```

**关键依赖规则**：

- **`types.py`** 是唯一的瓶颈 — 每个模块都依赖它；它不依赖任何模块。
- **`spec.py`** 只依赖 `types.py`。
- **`config.py`** 只依赖 `types.py`。
- **`cgroup.py`** 只依赖 `types.py`。
- **`runner.py`** 依赖 `types.py` 和 `spec.py`（用于 `resolve_params`、`substitute_params`）。
- **`store.py`** 依赖 `types.py`（在 `_deserialize_run` 内部延迟导入以避免模块级别的循环依赖）。
- **`campaign.py`** 依赖 `types.py`、`config.py`、`runner.py`、`store.py` 和 `cgroup.py`。
- **`report.py`** 依赖 `types.py` 和 `store.py`。
- **`cli.py`** 直接从每个模块导入 — 它是唯一接触所有模块的模块。

---

## 各模块深入分析

### types.py — 数据模型

**目的**：定义框架使用的所有数据类、枚举和异常 — 所有结构化数据的唯一数据源。

**关键导出**：

| 符号 | 类型 | 备注 |
|---|---|---|
| `KMTFError` | 基础异常 | 所有框架错误均继承自此 |
| `SpecError(KMTFError)` | 异常 | 规格文件解析/验证失败 |
| `ConfigError(KMTFError)` | 异常 | 测试活动配置解析/验证失败 |
| `StepError(KMTFError)` | 异常 | 步骤执行失败（已定义，当前未触发） |
| `CgroupError(KMTFError)` | 异常 | Cgroup 文件系统操作失败 |
| `CampaignError(KMTFError)` | 异常 | 测试活动致命错误 |
| `StepType` | 枚举 | `PREPARE`、`WARMUP`、`WORKLOAD`、`TEARDOWN` — 使用字符串值以支持 JSON 序列化 |
| `RunStatus` | 枚举 | `COMPLETED`、`FAILED`、`SKIPPED`、`TIMEOUT` — 字符串值 |
| `CgroupVersion` | 枚举 | `V1`、`V2`、`NONE` — 字符串值 |
| `ParamDef` | 数据类 | 规格参数：`type`、`default`、`description` |
| `StepDef` | 数据类 | 执行步骤：`id`、`run`、`label`、`timeout` |
| `MetricDef` | 数据类 | 指标提取：`name`、`step`、`pattern`、`group`、`transform`、`unit`、`aggregation` |
| `CgroupDef` | 数据类 | Cgroup 限制：`memory_max`、`memory_high` |
| `Spec` | 数据类 | 完整工作负载规格 |
| `KernelConfig` | 数据类 | 单个内核条目：`name`、`label`、`grub_entry` |
| `CampaignConfig` | 数据类 | 测试活动配置：`kernels`、`order`、`cycles` |
| `StepResult` | 数据类 | 每个步骤的结果 |
| `IterationResult` | 数据类 | 每次迭代的结果 |
| `RunResult` | 数据类 | 完整运行结果 |
| `CampaignState` | 数据类 | 序列化的测试活动进度 |
| `WorkloadProgress` | 数据类 | 步骤级进度（workload_name, phase, step_index, iteration_index） |

**设计决策**：

- 数据类使用 `from __future__ import annotations` — 干净的前向引用，无运行时开销。
- 枚举使用字符串值（`"prepare"`、`"completed"`），以便通过 `json.dumps` 直接序列化为 JSON，无需自定义编码器（枚举成员身份除外，由 `store.py` 中的 `_KMTFEncoder` 处理）。
- 可变字段（`list`、`dict`）使用 `field(default_factory=list)` / `field(default_factory=dict)` 以避免共享可变默认值的陷阱。
- 结果类型（`StepResult`、`IterationResult`、`RunResult`）按约定不可变 — 运行器用修正后的 `step_type` 重新构建它们，而不是原地修改。
- 只有 `types.py` 的符号从 `kmtf.__init__` 重新导出。内部模块函数通过其模块路径访问（例如 `kmtf.runner.run_workload`）。

**错误处理策略**：异常在 `KMTFError` 下形成浅层层次结构。每个领域有一个异常类。非致命错误记录日志而不抛出（这是调用方约定，不在 `types.py` 本身强制执行）。

**已处理的边界情况**：

- `RunStatus.SKIPPED` 已定义但未使用 — 保留供将来使用。
- `CgroupVersion.NONE` 使 cgroup 操作成为空操作，无需在每个调用点进行版本检查。
- `StepType.WARMUP` 与 `WORKLOAD` — 不同的枚举值，以便报告可以过滤掉预热结果。

---

### spec.py — 规格加载

**目的**：加载、验证和参数替换 YAML 工作负载规格文件。

**关键导出**：

| 函数 | 签名 | 备注 |
|---|---|---|
| `load_spec` | `(path: str) -> Spec` | 完整解析 + 验证；触发 `SpecError` |
| `resolve_params` | `(spec: Spec) -> dict[str, object]` | 将参数扁平化为 `{name: default}` |
| `substitute_params` | `(template: str, params: dict[str, object]) -> str` | 替换 `{param}` 占位符 |

**内部实现**：

- `_SafeFormatter(string.Formatter)` — 重写 `get_field`，在遇到未知模板参数时触发 `SpecError` 而不是 `KeyError`。
- `_ensure_str`、`_ensure_int`、`_ensure_dict` — 类型守卫，触发 `SpecError` 并附带字段精确路径信息。
- `_optional_int` — 读取可选整数字段并应用默认值，拒绝 `bool`（因为 Python 中 `bool` 是 `int` 的子类）。
- `_parse_param`、`_parse_step`、`_parse_cgroup`、`_parse_metric` — 各部分的解析器。

**设计决策**：

- 单遍验证：`load_spec` 读取 YAML，按顺序验证每个字段，返回完全填充的 `Spec`。没有"先解析后验证"的两阶段模式 — 每个检查都在构建过程中完成，因此不可能存在无效的 `Spec` 对象。
- 步骤 id 唯一性在所有阶段（prepare + run.steps + teardown）之间强制执行，而不是按阶段单独检查。
- 指标的 `step` 引用仅针对 `run.steps` 的 id 进行验证 — 指标不能引用 prepare 或 teardown 步骤，因为这些步骤只执行一次而非每次迭代。
- 参数类型限制为 `int`、`float`、`path`、`str`，通过 `frozenset` 约束。
- 仅支持版本 `1` 的规格 — 任何其他版本立即触发 `SpecError`。

**错误处理策略**：

- 每次验证失败都触发 `SpecError`，附带路径式消息（例如 `"metrics[2].step 'fillseq' not found in run.steps"`），指向精确的字段。
- 文件未找到和 YAML 解析错误被包装在 `SpecError` 中。
- 空规格文件（YAML `null`）被显式拒绝。
- 在需要 `int` 的地方传入 `bool` 值会被拒绝（显式的 `isinstance(raw, bool)` 守卫）。

**边界情况**：

- 没有 `params` 部分的规格 → 空字典，不报错。
- 没有 `cgroup` 部分的规格 → `cgroup=None`。
- 没有 `prepare` / `teardown` → 空列表。
- `StepDef` 上的 `timeout: None` 表示"继承全局超时" — 在执行时解析。
- `prepare` / `teardown` 显式设为 `null`（相对于缺失）→ 视为缺失（空列表）。

---

### config.py — 测试活动配置

**目的**：加载/验证测试活动 YAML（`kernels.yaml`）并持久化/恢复测试活动状态（`state.json`）。

**关键导出**：

| 函数 | 签名 | 备注 |
|---|---|---|
| `load_campaign` | `(path: str) -> CampaignConfig` | 解析 + 验证 kernels.yaml |
| `load_state` | `(path: str = DEFAULT) -> CampaignState \| None` | 加载 state.json；缺失返回 `None` |
| `save_state` | `(state: CampaignState, path: str = DEFAULT) -> None` | 原子写入 state.json |

**设计决策**：

- `load_state` 对缺失的状态文件（首次启动）返回 `None` 而不是抛出异常 — 调用方（`campaign.py`）初始化一个新的 `CampaignState`。损坏的 JSON 仍会触发 `ConfigError`。
- `load_state` 处理缺少 `retry_count` 的旧状态文件，默认为 `0`（`data.setdefault("retry_count", 0)`）。
- `save_state` 写入 `.tmp` 文件，对文件描述符执行 `fsync`，然后原子重命名 — 即使写入过程中断电也能保证崩溃安全。最坏情况是丢失最新的增量（下次启动时重做）。
- 内核标签必须唯一 — `load_campaign` 期间进行重复检测。
- `campaign.order` 条目必须引用 `kernels` 中定义的标签。
- 在需要 `int` 时显式拒绝 `bool` 值（`isinstance(raw, bool)` 守卫）。

**错误处理策略**：

- 所有验证失败触发 `ConfigError`，附带字段精确的消息（例如 `"campaign.order[2]: label 'memreclaim' not found in kernels"`）。
- 文件缺失 → `ConfigError`。
- YAML 解析错误 → `ConfigError`。
- 缺少或为空的必需部分 → `ConfigError`。
- 通过 `setdefault` 进行向后兼容的字段处理，避免旧代码读取新状态文件时抛出异常。

**边界情况**：

- 空内核列表 → `ConfigError("'kernels' list must not be empty")`。
- 重复的内核标签 → `ConfigError("duplicate label '...'")`。
- `campaign.order` 引用未知标签 → `ConfigError`。
- `cycles < 1` → `ConfigError`。
- `cycles` 为 `bool` → `ConfigError`（Python 的 `bool` 是 `int` 的子类）。

---

### cgroup.py — Cgroup 管理

**目的**：检测 cgroup 版本，创建/销毁 `kmtf` cgroup，应用内存限制，并将当前进程移入/移出。

**关键导出**：

| 函数 | 签名 | 备注 |
|---|---|---|
| `detect_version` | `() -> CgroupVersion` | 检查 `/sys/fs/cgroup` 文件系统 |
| `create` | `(cgroup_def: CgroupDef \| None) -> CgroupVersion` | 创建 cgroup 目录，应用限制 |
| `enter` | `(ver: CgroupVersion) -> None` | 将当前 PID 移入 kmtf cgroup |
| `leave` | `(ver: CgroupVersion) -> None` | 将当前 PID 移回根 cgroup |
| `destroy` | `(ver: CgroupVersion) -> None` | 删除 kmtf cgroup 目录 |

**设计决策**：

- 所有生命周期函数显式接收 `CgroupVersion` 而不是内部调用 `detect_version`。这避免了重复的文件系统探测，并使空操作路径（`CgroupVersion.NONE`）变得简单 — 每个函数立即返回。
- `create` 是幂等的（`os.makedirs(..., exist_ok=True)`）— 跨重启多次调用是安全的。
- 内存限制解析失败记录为警告而非抛出异常 — 规格文件中 `memory.max` 的拼写错误不应中止整个测试活动。
- 在 cgroup v1 上静默忽略 `memory.high`（以 INFO 级别记录）。
- `enter`/`leave` 失败记录为警告 — 基准测试仍会运行，只是没有资源隔离。
- `destroy` 是尽力而为的：非空目录（子进程仍存活）记录为警告，已不存在的目录以 DEBUG 级别记录。
- cgroup 目录名硬编码为 `"kmtf"` — 每个系统一个全局 cgroup。

**错误处理策略**：

- 非致命错误记录为警告；唯一触发的异常是 `_write_file` 中的 `CgroupError`，被 `create` 捕获并降级。
- 创建 cgroup 目录权限被拒 → 记录日志，返回 `CgroupVersion.NONE`。
- `enter`/`leave` 上的 `OSError` → 记录日志，不抛出。

**边界情况**：

- 无 cgroup 可用 → `CgroupVersion.NONE`；所有操作变为空操作。
- 创建 cgroup 目录权限被拒 → 记录日志，返回 `NONE`。
- `destroy` 时目录非空 → 记录警告，不致命。
- `destroy` 时目录已不存在 → `FileNotFoundError` 被捕获，以 DEBUG 级别记录。
- `create` 时 `cgroup_def=None` → 创建空 cgroup 目录，返回版本。

---

### runner.py — 步骤执行与指标提取

**目的**：通过子进程执行工作负载步骤，捕获 stdout/stderr，用正则表达式提取指标，并生成结构化的 `RunResult` 对象。

**关键导出**：

| 函数 | 签名 | 备注 |
|---|---|---|
| `execute_step` | `(step: StepDef, params: dict, timeout: int, log_dir: str) -> StepResult` | 单次子进程执行 |
| `extract_metrics` | `(stdout_path: str, metric_defs: list[MetricDef]) -> dict[str, float \| None \| list[float]]` | 正则 + 转换 + 聚合 |
| `run_workload` | `(spec: Spec, kernel_label: str, result_dir: str, cgroup_ver: CgroupVersion, state: CampaignState \| None, state_path: str \| None) -> RunResult` | 完整的 prepare → warmup → workload → teardown |

**设计决策**：

- `execute_step` 不知道步骤的阶段 — 它返回一个以 `StepType.WORKLOAD` 作为占位符的 `StepResult`。调用方（`run_workload`）用正确的 `StepType` 重新构建 `StepResult`。这使得 `execute_step` 纯粹关于子进程机制。
- 预热和工作负载迭代使用相同的执行逻辑；唯一的区别是 `StepType` 标记。这使得核心循环保持 DRY 原则。
- prepare 失败中止整个运行（status = `FAILED`，跳过 warmup + workload，仍执行 teardown）。
- 工作负载步骤失败只中止该次迭代 — 下一次迭代重新开始。
- teardown 失败仅为警告；它们从不会影响运行状态。
- 环境收集（`_get_environment`）在 teardown 之后进行，因此它反映的是运行期间的状态。
- 每个步骤的日志文件写入为 `{result_dir}/logs/` 下的 `{step_id}.stdout` 和 `{step_id}.stderr`。日志在每次迭代时覆盖（最后一次迭代的输出是指标提取读取的内容）。

**错误处理策略**：

- `subprocess.TimeoutExpired` → `RunStatus.TIMEOUT`。
- 非零退出码 → `RunStatus.FAILED`。
- 子进程中的通用 `Exception` → `RunStatus.FAILED`。
- 指标提取失败（无匹配、转换错误、transform 错误）→ 记录为警告，指标设为 `None` 或保留原值。
- 缺少 stdout 日志文件 → 空指标字典。
- 所有错误都捕获在返回值中 — `execute_step` 从不抛出。

**边界情况**：

- 零次预热迭代 → 完全跳过预热循环体。
- 单次迭代 → 仍产生正常结果。
- 步骤无超时 → 继承全局规格超时。
- 正则表达式无捕获组 → `re.findall` 返回完整匹配字符串；`group_idx` 逻辑通过 `isinstance(m, tuple)` 分支处理此情况。
- transform 表达式失败 → 值按原样保留，记录警告。
- 未知聚合模式 → 回退到 `"first"`，记录警告。
- `group` 索引对某个匹配越界 → 跳过该匹配，记录警告。

---

### store.py — 结果存储

**目的**：将 `RunResult` 对象持久化到 SQLite 和可选的 JSON 磁盘文件；提供查询和聚合 API 用于报告生成。

**关键导出**：

| 函数 | 签名 | 备注 |
|---|---|---|
| `insert` | `(result: RunResult, db_path: str, disk_dir: str \| None) -> int` | 持久化到 SQLite + 可选的磁盘 JSON |
| `query` | `(kernel, workload, since, until, db_path) -> list[RunResult]` | 过滤查询，返回反序列化的结果 |
| `get_all_kernels` | `(db_path: str) -> list[str]` | 不重复的内核标签 |
| `get_all_workloads` | `(db_path: str) -> list[str]` | 不重复的工作负载名称 |
| `aggregate` | `(workload: str, metric: str, db_path: str) -> dict[str, tuple[float, float]]` | 每个内核的 (均值, 标准差) |
| `DEFAULT_DB_PATH` | `str` | `"/var/lib/kmtf/results.db"` |

**内部实现**：

- `_KMTFEncoder(json.JSONEncoder)` — 将 `Enum` 成员序列化为其 `.value` 字符串。
- `_get_conn(db_path)` — 使用 WAL 模式、`Row` 工厂打开 SQLite 连接，并自动创建模式。
- `_deserialize_run(data)` — 从 JSON 往返的字典重建 `RunResult`。使用 `types` 的本地导入以避免模块级别的循环依赖。

**设计决策**：

- SQLite 使用 WAL 日志模式 — 允许并发读取而不阻塞。
- 完整的 `RunResult` 对象以 JSON 形式存储在单个 `result_json` TEXT 列中，同时设有反规范化列（`kernel`、`kernel_label`、`workload`、`timestamp`、`duration_sec`、`status`）用于索引查询。
- `insert` 可选地将 JSON 副本写入磁盘，路径为 `{disk_dir}/{kernel_label}/{workload}/{timestamp}/result.json`，供人工检查。
- `aggregate` 从 SQLite 重新解析 JSON 以提取每次迭代的指标值，仅过滤 `WORKLOAD` 迭代。
- `query` 根据可选过滤器动态构建 WHERE 子句，按时间戳降序排列。

**错误处理策略**：

- SQLite 错误向上传播 — 调用方负责捕获它们。
- 存储数据的 JSON 解码错误会向上传播 — 没有损坏恢复机制。

**边界情况**：

- 空数据库 → `query` 返回 `[]`，`aggregate` 返回 `{}`。
- 内核只有一个数据点 → `aggregate` 返回 `stddev=0.0`。
- `disk_dir=None` → 不写入磁盘 JSON。
- `_KMTFEncoder` 处理 `Enum` → `.value` 转换；`datetime` 通过 `dataclasses.asdict` 序列化，保留 ISO 格式字符串。

---

### campaign.py — 测试活动状态机

**目的**：管理多内核基准测试活动的生命周期 — grub 操作、systemd 单元安装、内核验证、工作负载执行循环、状态推进和重启编排。

**关键导出**：

| 函数 | 签名 | 备注 |
|---|---|---|
| `run_campaign` | `(config, specs, state_path, result_base) -> None` | 一次启动对应的测试活动工作 |
| `grub_set_default` | `(entry: str) -> None` | 设置默认 grub 启动条目 |
| `install_systemd_unit` | `(python_bin, controller_script, state_path, config_path, specs_dir) -> None` | 安装 kmtf-controller 服务 |
| `SENTINEL_PATH` | `str` | `"/var/lib/kmtf/campaign_complete"` |

**设计决策**：

- `run_campaign` 设计为每次启动由 `kmtf-controller` systemd 单元调用一次。
- 每次调用时从磁盘加载状态 — 除了 JSON 状态文件外，框架在启动之间是无状态的。
- 内核验证使用子字符串匹配（`target_kernel.name in current_release`）而非精确匹配，因为 `uname -r` 可能包含发行版后缀。
- 内核不匹配时：增加 `retry_count`，重写 grub，保存状态，重启。第二次不匹配（retry_count ≥ 2）时：触发 `CampaignError` 并停止 — 无无限重启循环。
- 工作负载失败按工作负载捕获 — 一个失败的工作负载不会中止测试活动。
- Cgroup 生命周期按工作负载管理：create → enter → run → leave → destroy，在 try/finally 块中。leave/destroy 中的失败记录日志，不抛出。
- 状态在重启前（以保留进度）和每个内核的工作负载完成后都进行保存。
- 测试活动完成时写入哨兵文件并运行 `systemctl disable kmtf-controller`。

**错误处理策略**：

- `CampaignError` 用于致命错误：grub-set-default 失败、重试后内核不匹配、损坏的状态（`kernel_index` 越界）、reboot 意外返回。
- 工作负载级别的异常被捕获、记录日志，不会中止测试活动。
- 存储插入失败记录日志，不抛出。
- 测试活动结束时 `systemctl disable` 失败记录为警告。
- 如果 `reboot` 命令返回（正常操作中不可达），`_reboot()` 触发 `CampaignError`。

**边界情况**：

- 首次启动（无状态文件）→ 初始化新的 `CampaignState`，cycle=1，kernel_index=0。
- 测试活动已完成 → 写入哨兵，返回。
- `kernel_index` 越界（损坏的状态）→ `CampaignError`。
- 2 次重试后内核不匹配 → `CampaignError`，测试活动停止。
- 最后一个周期的最后一个内核 → 写入哨兵，禁用 systemd 单元，不重启。

---

### report.py — 报告生成

**目的**：查询存储，计算每个内核的统计数据，并以表格（rich 终端）、JSON 或自包含 HTML 格式渲染对比报告。

**关键导出**：

| 函数 | 签名 | 备注 |
|---|---|---|
| `generate_report` | `(store_path, baseline_label, fmt, output) -> None` | 查询 + 计算 + 渲染 |
| `_render_table` | `(runs, baseline_label, workload_metrics) -> str` | Rich 表格，含均值±标准差和百分比变化 |
| `_render_json` | `(runs, baseline_label, workload_metrics) -> str` | 机器可读 JSON |
| `_render_html` | `(runs, baseline_label, workload_metrics) -> str` | 自包含 HTML，含 CSS 柱状图 |
| `_compute_stats` | `(values: list[float]) -> dict` | 均值、标准差、CV、outlier_indices |

**设计决策**：

- 报告生成是纯读操作 — 它查询存储并渲染，从不修改。
- 三种渲染器共享相同的数据管道：查询运行 → 发现工作负载+指标对 → 收集每个内核的指标值 → 计算统计数据 → 渲染。
- `_compute_stats` 对单元素列表返回 `stddev=None`（Python 的 `statistics.stdev` 需要至少 2 个值）。它还会返回 `cv`（变异系数 = stddev/mean*100%）和 `outlier_indices`（距离均值 > 2σ 的值的 0 基索引）。
- `_render_table` 使用 `rich.table.Table` 和 `force_terminal=True` Console 来生成适合管道输出的纯文本。
- `_render_html` 生成自包含 HTML，内嵌 CSS 柱状图 — 无外部依赖。包含 CV 和异常值计数列。
- `_render_json` 为每个内核条目包含 `cv` 和 `outlier_count` 字段。
- 基线内核会根据可用内核进行验证 — 未找到则 `ValueError`。
- 百分比变化行仅在有非基线内核数据时出现。

**错误处理策略**：

- 未知格式或缺少基线 → `ValueError`。
- 存储数据库不存在 → `FileNotFoundError`。
- 空结果集 → 每种格式的相应空输出（表格为 `"No completed runs found."`，JSON 为 `"[]"`，空 HTML 文档）。

**边界情况**：

- 无已完成运行 → 每种格式的空输出。
- 基线内核不在结果中 → `ValueError` 并列出可用内核。
- 单个数据点 → 标准差显示为 `± 0.0`。
- 预热迭代被排除在报告数据之外（按 `step_type.value == "warmup"` 过滤）。
- 非 COMPLETED 的运行被完全排除。

---

### cli.py — CLI 入口点

**目的**：解析命令行参数并派发到 `run`、`campaign`、`report`、`query`、`status` 和 `cancel` 的子命令处理函数。

**关键导出**：

| 函数 | 签名 | 备注 |
|---|---|---|
| `main` | `() -> None` | 入口点，以 `kmtf` 控制台脚本形式连接 |
| `cmd_run` | `(args) -> None` | `kmtf run` 处理函数 |
| `cmd_campaign` | `(args) -> None` | `kmtf campaign` 处理函数 |
| `cmd_report` | `(args) -> None` | `kmtf report` 处理函数 |
| `cmd_query` | `(args) -> None` | `kmtf query` 处理函数 |
| `cmd_status` | `(args) -> None` | `kmtf status` 处理函数 |
| `cmd_cancel` | `(args) -> None` | `kmtf cancel` 处理函数 |

**设计决策**：

- `argparse` 带子解析器 — 每个操作一个子命令。
- 顶层的 `--verbose` / `-v` 标志启用 DEBUG 日志记录；默认为 INFO。
- 日志记录在 `main()` 中通过 `logging.basicConfig` 配置，在任何处理函数运行之前。
- 子命令处理函数在适当的地方内部捕获框架异常（例如 `cmd_run` 捕获运行中的 `KMTFError`，但让它从 try 块中传播）。
- 退出码：`SpecError`/`ConfigError`/通用 `KMTFError` 为 `1`，`CampaignError` 为 `2`，`KeyboardInterrupt` 为 `130`。
- `cmd_query` 支持三种模式：`--list-kernels`/`--list-workloads`（列表）、`--aggregate`（统计信息）和带可选过滤器的查询（`--kernel`、`--workload`、`--since`、`--until`）。

**错误处理策略**：

- `main()` 将所有子命令派发包装在 try/except 级联中：
  - `SpecError`、`ConfigError` → 日志 + stderr + 退出 1。
  - `CampaignError` → 日志 + stderr + 退出 2。
  - `KMTFError` → 日志 + stderr + 退出 1。
  - `KeyboardInterrupt` → stderr + 退出 130。
- `cmd_run` 使用 try/finally 进行 cgroup leave+destroy，重新触发 `KMTFError`。
- `cmd_campaign` 分别捕获规格加载和配置加载期间的异常。

**边界情况**：

- 未知子命令 → `argparse` 打印帮助，退出 1。
- `--verbose` 标志为所有日志记录器启用 DEBUG 级别。
- `--result-dir` 默认为 `./results`；由 `os.makedirs` 按需创建。
- `cmd_cancel` 处理没有运行中测试活动的情况 → 信息性消息。

---

## 关键算法

### 1. 指标提取（正则 → 捕获组 → 转换 → 聚合）

```
输入：stdout_path, list[MetricDef]
输出：dict[name → float | None | list[float]]

对每个 MetricDef：
  1. 将整个 stdout 文件读入字符串
  2. re.findall(pattern, text) → 匹配列表
     - 如果模式有捕获组：每个匹配是元组
     - 如果模式无捕获组：每个匹配是字符串
  3. 如果无匹配 → 记录警告，metric = None，继续
  4. 从每个匹配中提取 group_idx（group - 1）：
     - 元组匹配：取 match[group_idx]；越界则跳过
     - 字符串匹配：取整个字符串
  5. 将每个提取的字符串转换为 float
     - ValueError → 跳过该匹配，记录警告
  6. 如果转换后无值 → metric = None
  7. 应用 transform（如果存在）：
     - 构建命名空间：{abs, round, min, max, value: <float>}
     - eval(transform, {"__builtins__": {}}, namespace)
     - eval() 失败 → 保留原值，记录警告
  8. 聚合匹配：
     - "first" → values[0]
     - "last" → values[-1]
     - "mean" → statistics.mean(values)
     - "median" → statistics.median(values)
     - "all" → values（作为列表）
     - unknown → values[0] + 记录警告
```

**安全性**：transform 的 `eval()` 使用 `{"__builtins__": {}}` — 没有内置函数可用。只有 `abs`、`round`、`min`、`max` 和当前 `value` 在作用域内。这使得 transform 对任意代码执行是安全的。

### 2. 测试活动状态机（周期推进、内核切换、重启循环）

```
run_campaign(config, specs):
  1. 从 state.json 加载状态（或初始化新状态）
  2. 如果所有内核完成 → 写入哨兵，返回
  3. 从 config.order[state.kernel_index] 识别目标内核
  4. 验证运行中的内核（uname -r）：
     - 匹配：重置 retry_count，继续
     - 不匹配：增加 retry_count
       - retry_count < 2：重写 grub，保存状态，重启
       - retry_count >= 2：触发 CampaignError（停止）
  5. 对每个工作负载规格：
     a. 创建 cgroup，进入
     b. run_workload(spec, kernel_label, result_base)
     c. 将结果插入存储
     d. 离开 cgroup，销毁（在 finally 中 — 始终执行）
  6. 推进状态：
     - completed_kernels[kernel_label] += 1
     - kernel_index = (kernel_index + 1) % len(order)
     - 如果 kernel_index 回绕到 0 → cycle += 1
     - 更新时间戳
  7. 保存状态
  8. 如果所有内核完成：
     - 写入哨兵
     - systemctl disable kmtf-controller
     - 返回（不重启）
  9. 从 order[kernel_index] 获取下一个内核
  10. grub-set-default next_kernel.grub_entry
  11. 保存状态（关键：在重启前保存）
  12. 重启
```

状态机可恢复：每次重启从步骤 1 重新开始，加载保存的状态，并从中断处继续。

### 3. 原子状态持久化（tmp + fsync + rename）

```
save_state(state, path):
  1. 按需创建父目录（makedirs）
  2. tmp_path = path + ".tmp"
  3. 将 JSON 写入 tmp_path：
     - json.dump(data, f, indent=2)
     - f.flush()
     - os.fsync(f.fileno())
  4. os.rename(tmp_path, path)  # 在同一文件系统上原子操作
```

**为什么这可行**：rename 是原子的 — 观察者要么看到旧文件（完整），要么看到新文件（完整）。不存在可以看到部分文件的时间窗口。如果在 rename 之前断电，`.tmp` 文件是孤立的（无害）。如果在 rename 之后断电，新文件是完整的。最坏情况是丢失最新的状态更新，下次启动时重做。

### 4. Cgroup 版本检测与字节转换

**版本检测**：
```
detect_version():
  如果 /sys/fs/cgroup/cgroup.controllers 存在 → V2
  否则如果 /sys/fs/cgroup/memory 存在 → V1
  否则 → NONE
```

**内存字节转换**：
```
_parse_memory_bytes("4G") → 4 × 1024³  = 4,294,967,296
_parse_memory_bytes("512M") → 512 × 1024² = 536,870,912
_parse_memory_bytes("128K") → 128 × 1024 = 131,072
_parse_memory_bytes("1024") → 1024

算法：
  1. 去除首尾空白
  2. 尝试直接 int 转换
  3. 如果存在后缀（G、M、K），去掉后缀，乘以相应因子
  4. 验证结果为非负
  5. 任何解析失败都触发 CgroupError
```

**v1 与 v2 接口映射**：

| 规格字段 | v2 路径 | v1 路径 |
|---|---|---|
| `memory.max` | `memory.max` | `memory.limit_in_bytes` |
| `memory.high` | `memory.high` | *(忽略)* |

### 5. Transform 的安全 Eval

```
transform = "1 / value * 1_000_000"

safe_namespace = {"abs": abs, "round": round, "min": min, "max": max}
local_ns = {**safe_namespace, "value": <float>}
new_val = eval(transform, {"__builtins__": {}}, local_ns)
```

**安全属性**：

- `__builtins__` 是空字典 — 没有 `open`、`exec`、`__import__`、`eval`、`compile` 等。
- 只暴露四个安全函数：`abs`、`round`、`min`、`max`。
- 只暴露一个变量：`value`（匹配到的 float 值）。
- 表达式必须产生可转换为 `float` 的值 — 失败时保留原值并记录警告。
- 这种方法支持像 `"1 / value * 1_000_000"` 这样的单位转换表达式（例如 micros/op → ops/sec），但阻止任意代码执行。

### 环境收集

```
_get_environment(cgroup_ver, cgroup_def):
  os.uname() → kernel_release, hostname, machine
  /proc/cpuinfo → cpu_model（第一个 "model name" 行）
  /proc/meminfo → memory_gb（MemTotal kB / 1024²）
  /proc/version → kernel_version
  lsblk 或 /sys/block → disk（第一个非 loop 块设备的型号）
  cgroup_ver.value → cgroup_version（"v1"/"v2"/"none"）
  cgroup_def → cgroup 信息（name, memory_max, memory_high）
```

这在 teardown 之后运行，因此捕获的是工作负载运行期间的环境状态。
