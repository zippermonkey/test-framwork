# KMTF 用户指南

## 目录

- [安装](#安装)
- [快速开始](#快速开始)
- [规格文件参考](#规格文件参考)
- [指标模式](#指标模式)
- [CLI 参考](#cli-参考)
- [测试活动模式](#测试活动模式)
- [报告指南](#报告指南)
- [故障排除](#故障排除)

---

## 安装

### 从源码安装

```bash
git clone <repo-url> kmtf
cd kmtf
pip install .
```

安装后，`kmtf` 命令即可在 PATH 中使用。

### 系统要求

| 要求 | 原因 |
||---|---|
| Python 3.10+ | 语言运行时 |
| Linux | cgroup、grub 及 `/proc` 访问 |
| Root 权限 | cgroup 管理 (`/sys/fs/cgroup/…`)、`grubby`、`reboot` |
| `grubby` | 测试活动模式下的内核切换 |

Python 依赖（`pyyaml`、`rich`）会通过 pip 自动安装。

### 开发环境安装

```bash
pip install -e ".[dev]"
```

这会额外安装 `mypy`、`ruff` 和 `pytest` 用于开发工作。

---

## 快速开始

### 1. 创建规格文件

编写一个最小的工作负载规格文件 `specs/hello.yaml`：

```yaml
name: hello
description: 我的第一个基准测试
version: 1

run:
  iterations: 3
  steps:
    - id: count
      run: echo "1 2 3"

metrics:
  - name: numbers
    step: count
    pattern: '(\d)'
    aggregation: all
```

### 2. 运行

```bash
kmtf run --spec specs/hello.yaml
```


预期输出：

```
Workload:  hello
Kernel:    6.6.0-fc43 (6.6.0-71.fc43.aarch64)
Status:    completed
Duration:  2.3s
Iterations: 3/3

Metrics:
  numbers: 2.00  (mean of 3)
```

### 3. 查看结果

结果存储在 `./results/<workload>/<timestamp>/` 中（测试活动模式会额外包含 kernel 标签层级：`./results/<kernel_label>/<workload>/<timestamp>/`）：

```
results/hello/20260613T120000/
├── logs/
│   ├── count.stdout
│   └── count.stderr
└── result.json
```

- **`logs/`** — 每个执行步骤的 stdout 和 stderr
- **`result.json`** — 完整的 `RunResult`，包含指标、环境信息（`kernel_release`、`hostname`、`cpu_model`、`memory_gb`、`cgroup_version`、`cgroup`）和计时数据


### 4. 生成报告

在多个内核上运行工作负载后，进行比较：

```bash
kmtf report --baseline linux-6.1.0 --format table
```

---

## 规格文件参考

KMTF 规格文件是一个 YAML 文档，用于定义**运行什么**、**如何测量**以及**在什么约束条件下运行**。

### 顶层字段

| 字段 | 类型 | 必填 | 默认值 | 描述 |
||---|---|---|---|---|
| `name` | string | 是 | — | 工作负载名称（用于报告和文件名） |
| `description` | string | 是 | — | 人类可读的描述 |
| `version` | int | 是 | — | 规格文件格式版本（必须为 `1`） |
| `params` | map | 否 | `{}` | 带默认值的参数定义 |
| `cgroup` | map | 否 | — | Cgroup 约束（内存限制） |
| `prepare` | 步骤列表 | 否 | `[]` | 在所有迭代开始前执行一次的步骤 |
| `run` | map | 是 | — | 迭代配置和工作负载步骤 |
| `teardown` | 步骤列表 | 否 | `[]` | 在所有迭代结束后执行一次的步骤 |
| `metrics` | 列表 | 否 | `[]` | 指标提取定义 |
| `timeout` | int | 否 | `600` | 全局步骤超时（秒） |

### `params`

参数让你可以编写可复用的规格文件。在 `params` 中定义参数，并在步骤命令中使用 `{param_name}` 引用它们。

每个参数：

| 字段 | 类型 | 必填 | 描述 |
|---|---|---|---|
| `type` | string | 是 | 值类型：`int`、`float`、`path` 或 `str` |
| `default` | any | 是 | 默认值（类型必须与 `type` 匹配） |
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

参数替换在任意步骤的 `run` 字段中使用 `{param_name}` 语法：

```yaml
run:
  steps:
    - id: fill
      run: db_bench --num={num_rows} --db={db_path}
```

模板中的未知参数会在执行时引发 `SpecError` —— 不存在静默回退。

### 步骤

步骤是一个带有元数据的 shell 命令。`prepare`、`run.steps` 和 `teardown` 中的每个步骤必须具有唯一的 `id`。

| 字段 | 类型 | 必填 | 描述 |
|---|---|---|---|
| `id` | string | 是 | 唯一步骤标识符 |
| `run` | string | 是 | Shell 命令（支持 `{param}` 替换） |
| `label` | string | 否 | 报告中显示的人类可读标签 |
| `timeout` | int | 否 | 每步超时时间（秒，覆盖全局设置） |

多行命令使用 YAML 字面量块标量：

```yaml
- id: build
  run: |
    git clone --depth=1 https://github.com/google/leveldb /tmp/leveldb-build
    cd /tmp/leveldb-build && mkdir -p build && cd build
    cmake -DCMAKE_BUILD_TYPE=Release .. && make -j$(nproc) db_bench
```

### `run` 部分

| 字段 | 类型 | 必填 | 默认值 | 描述 |
|---|---|---|---|---|
| `iterations` | int | 否 | `1` | 测量迭代次数 |
| `warmup_iterations` | int | 否 | `0` | 预热迭代次数（指标被丢弃） |
| `steps` | 步骤列表 | 是 | — | 每次迭代执行的工作负载步骤 |

预热迭代执行相同的步骤，但其指标会被单独记录并从报告和聚合中排除。每次迭代按顺序执行步骤；步骤失败会跳过该迭代中剩余的步骤。

### `cgroup`

| 字段 | 类型 | 必填 | 描述 |
|---|---|---|---|
| `memory.max` | string | 否 | 硬内存限制（如 `"4G"`、`"512M"`） |
| `memory.high` | string | 否 | 软内存节流（仅 cgroup v2） |

支持的后缀：`G`（gibibytes）、`M`（mebibytes）、`K`（kibibytes）。纯数字视为字节。

示例：

```yaml
cgroup:
  memory:
    max: 4G
```

在 cgroup v1 上，`memory.high` 会被静默忽略。如果 cgroup 不可用，KMTF 会记录一条警告并在无隔离的情况下继续运行。

### `metrics`

每个指标定义告诉 KMTF 如何从步骤的 stdout 中提取数值。

| 字段 | 类型 | 必填 | 默认值 | 描述 |
|---|---|---|---|---|
| `name` | string | 是 | — | 指标名称（用于报告） |
| `step` | string | 是 | — | 要在其 stdout 中搜索的步骤 `id` |
| `pattern` | string | 条件 | — | Python 正则表达式。`parser` 未设置时必填 |
| `parser` | string | 条件 | — | `.py` parser 文件路径。`pattern` 为空时必填。与 `pattern` 互斥 |
| `group` | int | 否 | `1` | 捕获组编号（从 1 开始，仅 regex） |
| `transform` | string | 否 | — | 用于转换值的 Python 表达式 |
| `unit` | string | 否 | `""` | 报告中使用的单位标签 |
| `aggregation` | string | 否 | `"first"` | 如何组合多个匹配结果（仅 regex） |

聚合模式：

| 模式 | 行为 |
|---|---|
| `first` | 使用第一个匹配（默认） |
| `last` | 使用最后一个匹配 |
| `mean` | 所有匹配的算术平均值 |
| `median` | 所有匹配的中位数 |
| `all` | 以列表形式返回所有匹配 |

### `prepare` 和 `teardown`

- **prepare** — 在任何迭代之前运行。失败的 prepare 步骤会中止整个运行，但 teardown 仍会执行。
- **teardown** — 在所有迭代完成后（或失败后）运行。失败会记录为警告，但不会影响运行结果。

### 完整注释示例

以下是 `specs/leveldb.yaml` —— 一个包含所有特性的完整规格文件：

```yaml
name: leveldb
description: LevelDB sequential write + random read benchmark
version: 1

# Reusable parameters
params:
  num_rows:
    type: int
    default: 1000000
    description: "Number of key-value pairs"
  db_path:
    type: path
    default: /mnt/bench/leveldb

# Memory isolation
cgroup:
  memory:
    max: 4G

# 一次性设置：挂载 tmpfs（db_bench 需预先安装）
prepare:
  - id: mount-tmpfs
    run: mount -t tmpfs -o size=8G tmpfs {db_path}

# Benchmark execution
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

# Global timeout
timeout: 1200
```

---

## 指标模式

### 正则表达式语法

指标使用 Python 的 `re` 模块（类似 PCRE）。模式必须至少包含一个捕获组 `(…)`。

```yaml
# 捕获一行中的第一个数字
pattern: '(\d+\.?\d*)'

# 捕获带标签的值
pattern: 'throughput: (\d+) ops/sec'
```

### 捕获组

`group` 字段用于选择要使用的捕获组（从 1 开始）。默认值为 `group: 1`。

```yaml
# 包含两个组的模式 —— 选择第二个
pattern: 'fillseq.*: (\d+\.\d) micros/op; (\d+\.\d) MB/s'
group: 2   # 提取 MB/s 值
```

如果模式没有任何组，则整个匹配内容被用作值（此时 `group` 被忽略）。

### 数据转换

`transform` 字段是一个 Python 表达式，其中 `value` 被设置为提取出的浮点数。可用函数：

| 函数 | 描述 |
|---|---|
| `abs(x)` | 绝对值 |
| `round(x)` | 四舍五入为整数 |
| `min(x, y)` | 两个值中的最小值 |
| `max(x, y)` | 两个值中的最大值 |

示例 —— 将每次操作微秒数转换为每秒操作数：

```yaml
transform: "1 / value * 1_000_000"
```

转换使用受限的命名空间（无 `__builtins__`）。如果表达式引发错误，则保留未转换的值并记录一条警告。

### 聚合

当模式在步骤输出中匹配多次时，`aggregation` 控制如何将匹配结果合并为单个指标值。

| 模式 | 用例 |
|---|---|
| `first` | 单值基准测试（第一个结果即为最终结果） |
| `last` | 最后一次迭代具有权威性的基准测试 |
| `mean` | 需要平均值进行多次采样的基准测试 |
| `median` | 需要 P50 的延迟基准测试 |
| `all` | 需要每个样本进行自定义分析的情况 |

---

## CLI 参考

### `kmtf run`

对当前启动的内核运行单个工作负载。

```
kmtf run --spec <path> [--result-dir <path>]
```

| 选项 | 必填 | 默认值 | 描述 |
|---|---|---|---|
| `--spec` | 是 | — | 工作负载规格文件 YAML 的路径 |
| `--result-dir` | 否 | `./results` | 日志和结果输出目录 |

执行流程：

1. 解析并验证规格文件
2. 创建 cgroup（如果已配置）并进入
3. 执行 prepare 步骤（串行）
4. 运行预热迭代（每次迭代串行执行步骤）
5. 运行工作负载迭代（每次迭代串行执行步骤）
6. 从工作负载迭代的 stdout 中提取指标
7. 执行 teardown 步骤（串行）
8. 离开并销毁 cgroup
9. 将结果持久化到 SQLite 和磁盘
10. 向 stdout 打印摘要

退出码：成功为 `0`，规格文件/配置错误为 `1`，中断为 `130`。

### `kmtf campaign`

启动多内核基准测试活动。

```
kmtf campaign --config <path> [--specs-dir <path>] [--spec <path>...]
```

| 选项 | 必填 | 默认值 | 描述 |
|---|---|---|---|
| `--config` | 是 | — | `kernels.yaml` 的路径 |
| `--specs-dir` | 否 | `./specs` | 包含规格文件 YAML 的目录 |
| `--spec` | 否 | — | 单个规格文件路径（可多次指定，与 `--specs-dir` 叠加） |

首次运行时，它会安装一个 systemd oneshot 单元（`kmtf-controller.service`）并开始测试轮换列表中的第一个内核。详见[测试活动模式](#测试活动模式)。

### `kmtf report`

生成跨内核的比较报告。

```
kmtf report --baseline <label> [--format table|json|html] [--output <path>] [--db <path>] [--workload <name>]
```

| 选项 | 必填 | 默认值 | 描述 |
|---|---|---|---|
| `--baseline` | 是 | — | 用作基线的内核标签 |
| `--format` | 否 | `table` | 输出格式：`table`、`json` 或 `html` |
| `--output` | 否 | stdout | 将报告写入文件而非 stdout |
| `--db` | 否 | `/var/lib/kmtf/results.db` | SQLite 数据库路径 |
| `--workload` | 否 | 全部 | 按工作负载名称过滤 |

输出示例见[报告指南](#报告指南)。

### `kmtf query`

查询存储在 SQLite 数据库中的历史结果。

```
kmtf query [--kernel <label>] [--workload <name>] [--since <iso>] [--until <iso>] [--aggregate <workload/metric>] [--list-kernels] [--list-workloads] [--db <path>]
```

| 选项 | 必填 | 默认值 | 描述 |
|---|---|---|---|
| `--kernel` | 否 | — | 按内核标签过滤（精确匹配） |
| `--workload` | 否 | — | 按工作负载名称过滤（精确匹配） |
| `--since` | 否 | — | ISO 8601 时间戳下界（包含） |
| `--until` | 否 | — | ISO 8601 时间戳上界（包含） |
| `--aggregate` | 否 | — | 聚合统计：`<workload>/<metric>` 格式 |
| `--list-kernels` | 否 | — | 列出数据库中所有不重复的内核标签 |
| `--list-workloads` | 否 | — | 列出数据库中所有不重复的工作负载名称 |
| `--db` | 否 | `/var/lib/kmtf/results.db` | SQLite 数据库路径 |

**列表模式**：`kmtf query --list-kernels` 或 `kmtf query --list-workloads` 每行打印一个条目。

**聚合模式**：`kmtf query --aggregate leveldb/fillseq_ops_per_sec` 显示每个内核的均值和标准差。

**查询模式**：使用可选过滤器，打印匹配的运行结果，包括时间戳、内核、工作负载、持续时间和状态。

### `kmtf status`

显示当前的测试活动进度。

```
kmtf status
```

显示内容：

- 测试活动配置文件路径
- 当前周期和总周期数
- 每个内核的完成情况：每个内核已完成的周期数
- 轮换列表中的下一个内核
- 最后更新时间戳

如果没有活跃的测试活动（无 `state.json`），则打印 "No active campaign."。

### `kmtf cancel`

取消正在运行的测试活动。

```
kmtf cancel
```

执行流程：

1. 删除 `/var/lib/kmtf/state.json`
2. 移除测试活动完成哨兵文件（如果存在）
3. 禁用并停止 `kmtf-controller` systemd 单元
4. 如果没有活跃的测试活动，则打印 "No active campaign to cancel."

---

## 测试活动模式

测试活动模式可自动完成跨多个内核的基准测试。它会按顺序让机器重启进入每个内核，在每个内核上运行所有工作负载，收集结果，并重复配置的周期次数。

### `kernels.yaml` 格式

```yaml
kernels:
  - name: 6.1.0-300.fc40.aarch64
    label: baseline
    kernel_path: /boot/vmlinuz-6.1.0-300.fc40.aarch64
  - name: 6.6.0-101.fc40.aarch64
    label: new-kernel
    kernel_path: /boot/vmlinuz-6.6.0-101.fc40.aarch64
  - name: 6.6.0-101.fc40.aarch64+
    label: memreclaim
    kernel_path: /boot/vmlinuz-6.6.0-101.fc40.aarch64+

campaign:
  order:
    - baseline
    - new-kernel
    - memreclaim
  cycles: 3
```

| 字段 | 必填 | 描述 |
|---|---|---|
| `kernels[].name` | 是 | 内核版本字符串（与 `uname -r` 匹配） |
| `kernels[].label` | 是 | 报告中使用的简短名称（必须唯一） |
| `kernels[].kernel_path` | 是 | 内核镜像绝对路径（如 `/boot/vmlinuz-…`），传递给 `grubby --set-default` |
| `campaign.order` | 是 | 定义轮换顺序的内核标签列表 |
| `campaign.cycles` | 是（≥ 1） | 完整轮换次数 |

### 测试活动生命周期

KMTF 使用一个在每次启动时运行的 systemd oneshot 单元。状态机如下：

```
启动 → [控制器运行] → 在当前内核上运行所有工作负载 → 推进状态
                                                                       │
                                        ┌──────────────────────────────┘
                                        ▼
                              所有周期完成？
                              ├── 是 → 写入哨兵文件，禁用单元，完成
                              └── 否 → grubby --set-default 设置下一个内核 → 重启
```

### 状态持久化

测试活动状态存储在 `/var/lib/kmtf/state.json`：

```json
{
  "campaign_file": "/home/user/kernels.yaml",
  "cycle": 2,
  "kernel_index": 1,
  "completed_kernels": {
    "baseline": 2,
    "new-kernel": 1,
    "memreclaim": 1
  },
  "timestamp": "2026-06-13T12:00:00",
  "retry_count": 0
}
```

状态文件通过原子写入（临时文件 → `fsync` → `rename`）来防止断电丢失。

当所有内核达到其周期目标时，KMTF 会在 `/var/lib/kmtf/campaign_complete` 写入哨兵文件，禁用 systemd 单元，然后退出而不重启。

### Systemd 集成

控制器单元安装在 `/etc/systemd/system/kmtf-controller.service`：

```ini
[Unit]
Description=KMTF Controller — kernel benchmark runner
After=multi-user.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/kmtf campaign --config <config> --specs-dir <specs-dir>
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

使用 `journalctl -u kmtf-controller` 查看控制器日志。

### 内核验证

每次启动时，KMTF 会验证 `uname -r` 是否与预期的内核名称匹配。如果不匹配：

- **首次不匹配**：记录错误并通过 `grubby --set-default` + 重启重试（递增 `retry_count`）
- **第二次不匹配**：引发致命的 `CampaignError` 并退出（测试活动需要人工干预）

---

## 报告指南

### 表格格式（终端）

默认格式使用 `rich` 渲染丰富的终端表格：

```
┌──────────┬──────────────────────┬─────────────────┬──────────────────┬─────────────────────┐
│ Workload │ Metric               │ baseline (6.1.0) │ new-kernel (6.6.0)│ memreclaim (6.6.0+) │
├──────────┼──────────────────────┼─────────────────┼──────────────────┼─────────────────────┤
│ leveldb  │ fillseq_ops_per_sec  │  85623.4 ± 1234.5│  91234.1 ± 987.6 │  84567.8 ± 2345.1   │
│          │                      │      (baseline)  │            +6.6% │              -1.2%   │
│ leveldb  │ readrandom_p99_us    │    342.1 ± 12.3  │    298.7 ± 8.9   │    355.2 ± 15.1     │
│          │                      │      (baseline)  │          -12.7%  │              +3.8%   │
└──────────┴──────────────────────┴─────────────────┴──────────────────┴─────────────────────┘
```

- 基线内核显示 `(baseline)` 而非百分比
- 非基线内核显示相对于基线的百分比变化
- 每个单元格显示 `均值 ± 标准差` 以及可选的**变异系数 (CV%)**
- **异常值**（与均值偏差 > 2σ 的值）在 JSON 和 HTML 报告中被标记

### JSON 格式

机器可读的输出。每个工作负载/指标组合为一个对象：

```json
[
  {
    "workload": "leveldb",
    "metric": "fillseq_ops_per_sec",
    "unit": "ops/sec",
    "baseline": {
      "label": "baseline",
      "mean": 85623.4,
      "stddev": 1234.5,
      "cv": 1.442,
      "outlier_count": 0
    },
    "kernels": [
      {
        "label": "new-kernel",
        "mean": 91234.1,
        "stddev": 987.6,
        "cv": 1.082,
        "outlier_count": 0,
        "change_pct": 6.6
      }
    ]
  }
]
```

### HTML 格式

自包含的单文件 HTML，带有内嵌 CSS。无外部依赖 —— 可直接在浏览器中打开。

结构：

- **页眉**：测试活动概览 —— 测试机信息、内核列表、总运行次数
- **表格**：每个工作负载一个表格，列包括 Kernel、Mean ± StdDev、**CV**、**Outliers** 和相对于基线的变化
- **条形图**：纯 CSS 水平条形图，显示相对于基线的性能。基线始终为 100% 宽度；其他内核按比例缩放。绿色条 = 改善，红色条 = 回退。

生成命令：

```bash
kmtf report --baseline baseline --format html --output report.html
```

### 解读结果

- **均值**：所有迭代中所有指标值的平均值。在 3 次迭代且指标聚合为 `first` 的情况下，即 3 个值的均值。
- **标准差**：样本标准差。只有 1 个数据点时，标准差为 `0.0`。
- **CV（变异系数）**：`(标准差 / 均值) * 100%`，当至少有 2 个数据点时显示。CV 越低表示结果越一致。
- **异常值**：与均值偏差超过 2 个标准差（2σ）的值。在 JSON 和 HTML 报告中被计数和标记。
- **百分比变化**：计算公式为 `(内核均值 - 基线均值) / 基线均值 * 100`。正值 = 改善（越高越好），负值 = 回退。KMTF 不假设方向 —— 由你来判断某项指标的变化是好是坏。
- **缺失数据**：如果某个内核对某工作负载没有完成运行，该单元格为空。

---

## 故障排除

### "/sys/fs/cgroup 权限被拒绝"

```
Error: [Errno 13] Permission denied: '/sys/fs/cgroup/kmtf/'
```

KMTF 需要 root 权限来创建和管理 cgroup。使用 `sudo` 运行：

```bash
sudo kmtf run --spec specs/leveldb.yaml
```

如果 cgroup 完全不可用（无特权的容器中），KMTF 会记录一条警告并在无隔离的情况下继续运行。指标仍会被收集。

### "grubby: command not found"

测试活动模式需要 `grubby` 命令（属于 `grubby` 软件包）：

```bash
# Fedora/RHEL
dnf install grubby

# Debian/Ubuntu
apt install grubby
```

### 规格文件验证错误

所有规格文件错误都会包含失败字段的路径。常见问题：

| 错误 | 修复方法 |
|---|---|
| `metrics[0].step 'fillseq' not found in run.steps` | `step` 字段必须匹配 `run.steps` 中的 `id` |
| `version: expected int, got str` | `version: 1`（而非 `version: "1"`） |
| `Duplicate step id 'cleanup'` | 每个步骤 `id` 在 prepare、run.steps 和 teardown 中必须唯一 |
| `params.num_rows: unknown type 'bool'` | 有效类型为 `int`、`float`、`path`、`str` |
| `Missing required key 'run'` | `run` 部分是必需的 |

### 超时处理

步骤优先使用 `step.timeout`（如果设置），否则使用 `spec.timeout`（默认 600 秒）。当步骤超时时：

- 该步骤标记为 `TIMEOUT`
- 当前迭代中剩余的步骤被跳过
- Teardown 始终运行（无论是否超时）

为长时间运行的工作负载增加全局超时时间：

```yaml
timeout: 3600  # 1 小时
```

为可能挂起的步骤设置单独的步超时：

```yaml
steps:
  - id: risky-bench
    run: ./might-hang.sh
    timeout: 60  # 60 秒后终止
```

### 日志位置

| 内容 | 位置 |
|---|---|
| 每个步骤的 stdout | `<result_dir>/<workload>/<timestamp>/logs/<step_id>.stdout` |
| 每个步骤的 stderr | `<result_dir>/<workload>/<timestamp>/logs/<step_id>.stderr` |
| 完整运行结果 | `<result_dir>/<workload>/<timestamp>/result.json` |
| SQLite 数据库 | `<result_dir>/results.db`（默认），或 `/var/lib/kmtf/results.db` |
| 测试活动状态 | `/var/lib/kmtf/state.json` |
| 测试活动哨兵文件 | `/var/lib/kmtf/campaign_complete` |
| Systemd 控制器日志 | `journalctl -u kmtf-controller` |
