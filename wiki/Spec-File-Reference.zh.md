# 规格文件参考

KMTF 规格文件是一个 YAML 文档，用于定义**运行什么**、**如何测量**以及**在何种约束下**运行。

## 顶层字段

| 字段 | 类型 | 必需 | 默认值 | 描述 |
|-------|------|----------|---------|-------------|
| `name` | string | 是 | — | 工作负载名称（用于报告、文件名和数据库 `workload` 列） |
| `description` | string | 是 | — | 人类可读的描述 |
| `version` | int | 是 | — | 规格文件格式版本。仅支持 `1`；其他值会引发 `SpecError` |
| `params` | map | 否 | `{}` | 参数定义及默认值（参见 [参数](#params)） |
| `cgroup` | map | 否 | — | Cgroup 内存约束（参见 [cgroup](#cgroup)） |
| `prepare` | 步骤列表 | 否 | `[]` | 在所有迭代之前执行一次的步骤 |
| `run` | map | 是 | — | 迭代配置和工作负载步骤（参见 [run 部分](#run-部分)） |
| `teardown` | 步骤列表 | 否 | `[]` | 在所有迭代之后执行一次的步骤（始终执行，即使发生失败） |
| `metrics` | list | 否 | `[]` | 指标提取定义（参见 [指标](#metrics)） |
| `timeout` | int | 否 | `600` | 全局每步骤超时时间（秒） |

## 参数

参数让你可以编写可复用的规格文件。在 `params` 中定义参数，并在任何步骤的 `run` 字段中使用 `{param_name}` 占位符引用。

每个参数定义：

| 字段 | 类型 | 必需 | 描述 |
|-------|------|----------|-------------|
| `type` | string | 是 | 值类型。必须是以下之一：`int`、`float`、`path`、`str` |
| `default` | any | 是 | 默认值。类型标签仅为文档说明；不会在运行时进行类型强制转换 |
| `description` | string | 否 | 人类可读的描述 |

示例：

```yaml
params:
  num_rows:
    type: int
    default: 1000000
    description: "Number of key-value pairs"
  db_path:
    type: path
    default: /mnt/bench/leveldb
```

### 替换语法

在任何步骤的 `run` 命令中使用 `{param_name}`：

```yaml
run:
  steps:
    - id: fill
      run: db_bench --num={num_rows} --db={db_path}
```

替换使用自定义的 `string.Formatter` 子类。如果模板引用了规格文件中未定义的参数，
会引发 `SpecError` 并明确指出参数名——不存在静默回退。

## 步骤

步骤是一个带元数据的 shell 命令。`prepare`、`run.steps` 和
`teardown` 中的每个步骤**必须具有唯一的 `id`**。跨阶段重复的 id 会引发 `SpecError`
（例如 `"prepare step 'build' duplicates id already used in run.steps"`）。

| 字段 | 类型 | 必需 | 描述 |
|-------|------|----------|-------------|
| `id` | string | 是 | 唯一的步骤标识符（被指标的 `step` 字段引用） |
| `run` | string | 是 | 通过 `subprocess.run(cmd, shell=True)` 执行的 shell 命令。支持 `{param}` 替换 |
| `label` | string | 否 | 用于报告和日志消息的人类可读标签 |
| `timeout` | int | 否 | 每步骤超时时间（秒）。覆盖全局 `timeout`。必须为正数 |

多行命令使用 YAML 字面量块标量 (`|`)：

```yaml
- id: build
  run: |
    git clone --depth=1 https://github.com/google/leveldb /tmp/leveldb-build
    cd /tmp/leveldb-build && mkdir -p build && cd build
    cmake -DCMAKE_BUILD_TYPE=Release .. && make -j$(nproc) db_bench
    cp db_bench /usr/local/bin/
```

## Run 部分

| 字段 | 类型 | 必需 | 默认值 | 描述 |
|-------|------|----------|---------|-------------|
| `iterations` | int | 否 | `1` | 测量（WORKLOAD）迭代次数。必须 ≥ 1 |
| `warmup_iterations` | int | 否 | `0` | 预热迭代次数。必须 ≥ 0 |
| `steps` | 步骤列表 | 是 | — | 在每次迭代中执行的工作负载步骤 |

每次迭代按顺序执行所有 `run.steps`。某次迭代中的步骤失败会跳过该迭代中剩余的步骤，
但下一次迭代仍会重新开始。预热迭代以 `StepType.WARMUP` 执行相同的步骤；
它们的指标会被提取，但不会包含在报告和聚合中。

## Cgroup

| 字段 | 类型 | 必需 | 描述 |
|-------|------|----------|-------------|
| `memory.max` | string | 否 | 工作负载的硬内存限制 |
| `memory.high` | string | 否 | 软内存节流（仅 cgroup v2 生效；v1 上静默忽略） |

### 后缀解析

内存值支持人类可读的后缀：

| 后缀 | 乘数 | 示例 |
|--------|-----------|---------|
| `G` | 1024³（吉比字节） | `4G` → 4,294,967,296 字节 |
| `M` | 1024²（兆比字节） | `512M` → 536,870,912 字节 |
| `K` | 1024（千比字节） | `256K` → 262,144 字节 |
| *(无)* | 1（字节） | `1024` → 1,024 字节 |

解析器会去除空格，检查最后一个字符是否为后缀，并在乘法之前通过 `float()`
进行转换。无效值会引发 `CgroupError`，该错误会被捕获并记录为警告
——运行将在没有限制的情况下继续。

### v1 与 v2 行为

- **cgroup v2**：`memory.max` 和 `memory.high` 都会被写入统一层级结构
  中的 `/sys/fs/cgroup/kmtf/memory.max` 和 `/sys/fs/cgroup/kmtf/memory.high`。
- **cgroup v1**：`memory.max` 被写入传统内存控制器
  `/sys/fs/cgroup/memory/kmtf/` 中的 `memory.limit_in_bytes`。`memory.high` 被静默忽略，
  因为 v1 没有等效的接口。
- **无 cgroup**：如果既未检测到 v1 也未检测到 v2，则返回 `CgroupVersion.NONE`，
  所有 cgroup 操作变为空操作。如果无法创建 cgroup 目录
  （例如权限被拒绝），错误会被记录为警告，该次运行的 cgroup 隔离将被禁用。

示例：

```yaml
cgroup:
  memory:
    max: 4G
```

## 指标

每个指标定义告诉 KMTF 如何从步骤的 stdout 日志中提取数值。

| 字段 | 类型 | 必需 | 默认值 | 描述 |
|-------|------|----------|---------|-------------|
| `name` | string | 是 | — | 指标名称（显示在报告中） |
| `step` | string | 是 | — | 要解析其 stdout 的步骤 `id`。必须引用 `run.steps` 中的步骤（不能是 prepare 或 teardown） |
| `pattern` | string | 条件必需 | — | 使用 `re.findall()` 应用的 Python 正则表达式。未设置 `parser` 时必须提供。与 `parser` 互斥。 |
| `parser` | string | 条件必需 | — | `.py` 文件路径，需定义 `parse(stdout) -> dict` 函数。未设置 `pattern` 时必须提供。与 `pattern` 互斥。 |
| `group` | int | 否 | `1` | 从每个匹配中提取的 1 索引捕获组（仅 regex） |
| `transform` | string | 否 | — | 以 `value` 绑定匹配浮点数进行求值的 Python 表达式 |
| `unit` | string | 否 | `""` | 报告中的人类可读单位标签 |
| `aggregation` | string | 否 | `"first"` | 如何将多个正则匹配合并为单个值（仅 regex） |

### 提取流水线

对于每个指标定义，KMTF 执行以下操作：

1. 读取引用步骤的整个 stdout 日志文件。
2. 应用 `re.findall(pattern, text)` 获取所有匹配。
3. 从每个匹配中提取指定的捕获组。如果模式没有组，
   则使用整个匹配。
4. 将每个提取的字符串转换为 `float`。无法转换的值会被跳过并发出警告。
5. 可选地对每个值应用 `transform` 表达式。
6. 根据 `aggregation` 聚合得到的浮点值。

### 转换函数

`transform` 字段是一个 Python 表达式，在受限的命名空间中使用 `eval()` 求值。
变量 `value` 保存当前匹配的浮点数。可用的内置函数：
`abs`、`round`、`min`、`max`。其他内置函数不可访问。

示例 — 将微秒/操作转换为操作/秒：

```yaml
transform: "1 / value * 1_000_000"
```

如果转换引发异常，则保留原始值并记录警告。

如果没有找到匹配，或所有匹配都无法转换，指标将设为 `None`。

### 聚合模式

| 模式 | 行为 |
|------|----------|
| `first` | 使用第一个匹配（默认） |
| `last` | 使用最后一个匹配 |
| `mean` | 所有匹配的算术平均值（`statistics.mean`） |
| `median` | 所有匹配的中位数（`statistics.median`） |
| `all` | 将所有匹配作为浮点数列表返回 |

当使用 `aggregation: all` 时，指标值是一个浮点数列表，而非单个
浮点数。它会原样存储在 `IterationResult.metrics` 字典中。报告和
`store.aggregate()` 函数会相应地处理这些值。


## 自定义 Parser（高级）

除了正则表达式，你可以将解析逻辑委托给外部 Python 脚本。
这在以下场景中更合适：

- stdout 是结构化格式（JSON、CSV、XML）——`json.loads()` 比正则更可靠
- 多个指标依赖同一次解析（解析一次，返回 dict）
- 提取需要条件逻辑或复杂计算

### Spec 语法

```yaml
metrics:
  - name: bw_4k
    step: write-4k
    parser: parsers/fio_json.py      # ← 替代 pattern
    unit: KiB/s
```

`parser` 和 `pattern` **互斥**——同时指定会引发 `SpecError`。
至少需要提供其中一个。

### Parser 文件约定

Parser 是一个纯 `.py` 文件（不需要 `__init__.py`，不需要包结构）。它必须
定义一个公开函数：

```python
def parse(stdout: str) -> dict[str, float]:
    """从单个步骤的 stdout 文本中提取指标。

    返回的 key 必须与 spec 文件中的 metric ``name`` 值匹配。
    """
```

| 方面 | 规则 |
|---|---|
| **函数名** | 必须是 `parse`。缺失 → warning + 所有相关指标为 `None`。 |
| **参数** | 一个 `str`——单个步骤执行的完整 stdout。 |
| **返回类型** | `dict[str, float]`。其他类型 → `TypeError` warning。 |
| **Key 匹配** | 返回 dict 中的每个 key 根据 spec 中的 `name` 查找。缺失的 key → 该指标为 `None`。 |
| **错误处理** | 任何异常都会被框架捕获。该 parser 的指标全部变 `None`，记录 warning，运行继续。 |
| **文件扩展名** | 必须以 `.py` 结尾。其他 → `SpecError`。 |
| **路径解析** | 相对于当前工作目录。支持绝对路径。 |

### Parser 缓存与复用

- **同一 parser、同一 step**：多个 `MetricDef` 条目引用相同 `parser` 路径且属于同一 step
  → 模块只加载一次，`parse()` 只调用一次。返回的 dict 按 `name` 分发。
- **同一 parser、不同 step**：模块只加载一次（按绝对路径缓存），但每个 step 各调用一次
  `parse()`（stdout 不同）。

这意味着一个 parser 可以返回很多 key，spec 选择哪些作为指标：

```yaml
# 一次 parser 调用返回 {bw, iops, lat_us, clat_us}
metrics:
  - name: bw_4k
    step: write-4k
    parser: parsers/fio_json.py     # 三个指标共享一次调用
  - name: iops_4k
    step: write-4k
    parser: parsers/fio_json.py
  - name: lat_4k_us
    step: write-4k
    parser: parsers/fio_json.py
```

### 示例：fio JSON Parser

`parsers/fio_json.py`——从 fio 的 `--output-format=json` 输出中提取写入路径的
带宽、IOPS 和延迟：

```python
import json

def parse(stdout: str) -> dict[str, float]:
    data = json.loads(stdout)
    job = data["jobs"][0]
    bs = job.get("job options", {}).get("bs", "")
    suffix = f"_{bs}"   # 例如 "_4k", "_1m" → 指标名 bw_4k, bw_1m

    results: dict[str, float] = {}
    d = job.get("write", {})

    if d.get("bw"):
        results[f"bw{suffix}"] = float(d["bw"])
    if d.get("iops"):
        results[f"iops{suffix}"] = float(d["iops"])

    lat_ns = d.get("lat_ns", {})
    if lat_ns.get("mean"):
        results[f"lat{suffix}_us"] = lat_ns["mean"] / 1000

    return results
```

关键设计模式：parser 从 fio 任务的 block size（`bs` 选项）推导出唯一的指标名称，
使得 `bw_4k`、`bw_64k`、`bw_1m` 均由同一个 parser 文件在不同 step 中生成。

### 何时使用 Parser vs Regex

| 场景 | 使用方式 |
|---|---|
| 每个 stdout 一个简单数值，一行正则 | `pattern` |
| 结构化输出（JSON、CSV） | `parser` |
| 同一次解析产生多个指标 | `parser` |
| 条件提取逻辑 | `parser` |
| 复杂单位转换或数学运算 | `pattern` + `transform` |

## Prepare / Teardown 生命周期

单次运行的执行顺序为：

```
prepare 步骤（顺序执行）
  └─ 如果任何 prepare 步骤失败 → 跳过预热 + 工作负载，跳转到 teardown
预热迭代（顺序执行，StepType.WARMUP）
  └─ 指标被提取但标记为预热
工作负载迭代（顺序执行，StepType.WORKLOAD）
  └─ 迭代中的步骤失败仅中止该迭代；下一次迭代重新开始
teardown 步骤（顺序执行，始终执行）
  └─ 失败记录为警告，绝不影响运行状态
环境采集（teardown 之后）
```

- **Prepare 失败**：整个运行标记为 `FAILED`。预热和工作负载迭代被
  跳过。Teardown 仍然执行以确保清理发生。
- **Teardown 失败**：记录为警告。运行状态不受影响。
- **步骤超时**：超出其每步骤超时（或全局超时）的步骤标记为
  `TIMEOUT`。对于 prepare，这会中止运行。对于工作负载迭代，它会中止当前
  迭代。

## 超时继承

- 顶层 `timeout` 字段（默认 600 秒）是**全局每步骤超时**。
- 具有 `timeout: None`（未指定时的默认值）的步骤继承全局超时。
- 具有显式 `timeout` 值的步骤仅对该步骤覆盖全局超时。
- 超时通过 `subprocess.run(..., timeout=N)` 强制执行，并引发
  `subprocess.TimeoutExpired`。
- 全局 `timeout` 值本身经过验证：必须是 > 0 的整数。

## 完整注释示例

这是 `specs/leveldb.yaml`，展示了所有功能：

```yaml
# specs/leveldb.yaml — LevelDB sequential write + random read benchmark
name: leveldb
description: LevelDB sequential write + random read benchmark
version: 1

# Reusable parameters with type annotations
params:
  num_rows:
    type: int
    default: 1000000
    description: "Number of key-value pairs"
  db_path:
    type: path
    default: /mnt/bench/leveldb

# Memory isolation — 4 GiB hard limit
cgroup:
  memory:
    max: 4G

# 一次性设置：挂载 tmpfs（db_bench 需预先安装）
prepare:
  - id: mount-tmpfs
    run: mount -t tmpfs -o size=8G tmpfs {db_path}

# Benchmark execution: 1 warmup + 3 measured iterations
run:
  iterations: 3
  warmup_iterations: 1
  steps:
    - id: fillseq
      run: db_bench --benchmarks=fillseq --num={num_rows} --db={db_path}
      label: "Sequential fill"
      timeout: 300

    - id: readrandom
      run: db_bench --benchmarks=readrandom --num={num_rows} --db={db_path} --use_existing_db=1
      label: "Random read"
      timeout: 300

# Metric extraction
metrics:
  - name: fillseq_ops_per_sec
    step: fillseq
    pattern: '(\d+\.?\d*) micros/op'
    group: 1
    transform: "1 / value * 1_000_000"
    unit: ops/sec

  - name: readrandom_p99_us
    step: readrandom
    pattern: 'Percentiles:.*P99: (\d+\.?\d*)'
    group: 1
    unit: us

# Cleanup
teardown:
  - id: cleanup
    run: |
      umount {db_path} 2>/dev/null || true
      rm -rf /tmp/leveldb-build

# Global timeout: 20 minutes per step
timeout: 1200
```

## 常见验证错误及修复

| 错误 | 原因 | 修复 |
|-------|-------|-----|
| `name: required field missing` | 顶层缺少 `name` | 添加 `name: my-workload` |
| `version: unsupported version 2` | `version` 不是 `1` | 设置 `version: 1` |
| `run: required field missing` | 缺少 `run` 部分 | 添加 `run:`，至少包含 `steps:` |
| `run.steps: required field missing` | `run` 部分没有 `steps` | 在 `run:` 下添加 `steps:` 列表 |
| `params.x.type: invalid type 'bool'` | 参数类型不在 `{int, float, path, str}` 中 | 使用四种有效类型之一 |
| `params.x.default: required field missing` | 参数没有默认值 | 向参数添加 `default:` |
| `prepare step 'x' duplicates id already used in run.steps` | 步骤 id 跨阶段重复使用 | 为每个步骤赋予唯一的 id |
| `metrics[0].step 'x' not found in run.steps` | 指标引用了 prepare/teardown 步骤 | 引用 `run.steps` 中的步骤 id |
| `metrics[0].pattern: required field missing` | 指标没有正则表达式模式 | 添加 `pattern:` |
| `metrics[0].aggregation: invalid value 'avg'` | 聚合不在有效集合中 | 使用 `first`、`last`、`mean`、`median` 或 `all` |
| `timeout: must be positive` | 顶层 timeout ≤ 0 | 设置 timeout ≥ 1 |
| `run.iterations: must be >= 1` | `iterations` 为 0 或负数 | 设置 `iterations: 1` 或更高 |
| `cgroup.memory.max: expected string` | `memory.max` 不是字符串 | 给值加引号：`max: "4G"` |
