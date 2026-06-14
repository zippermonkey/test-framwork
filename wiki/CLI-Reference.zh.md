# CLI 参考

## 概述

KMTF 有六个子命令：

| 命令 | 用途 | 是否需要 Root |
|---------|---------|---------------|
| `kmtf run` | 在当前内核上执行单个工作负载规格文件 | 否* |
| `kmtf campaign` | 启动多内核、多周期基准测试活动 | 是 |
| `kmtf report` | 从存储的结果生成对比报告 | 否 |
| `kmtf query` | 从 SQLite 数据库查询历史结果 | 否 |
| `kmtf status` | 显示正在运行的测试活动的进度 | 否 |
| `kmtf cancel` | 取消正在运行的测试活动（移除状态，禁用 systemd 单元） | 是 |

\* `kmtf run` 无需 root 即可工作，但 cgroup 隔离会降级为警告。

全局标志：

| 标志 | 描述 |
|------|-------------|
| `--verbose`、`-v` | 启用 DEBUG 级别日志 |

退出码：

| 代码 | 含义 |
|------|---------|
| 0 | 成功 |
| 1 | 规格文件/配置错误，或一般性 `KMTFError` |
| 2 | 测试活动致命错误 |
| 130 | 键盘中断 |

## `kmtf run`

在当前启动的内核上运行单个工作负载规格文件。

```
kmtf run --spec <path> [--result-dir <dir>]
```

| 选项 | 必需 | 默认值 | 描述 |
|--------|----------|---------|-------------|
| `--spec` | 是 | — | 工作负载规格 YAML 文件的路径 |
| `--result-dir` | 否 | `./results` | 每次运行结果和 SQLite 数据库的目录 |

### 流程

1. 通过 `spec.load_spec()` 加载并验证规格 YAML 文件。
2. 通过 `platform.uname().release` 检测当前内核标签。
3. 通过 `cgroup.create()` 创建 cgroup（如果已配置）。
4. 通过 `cgroup.enter()` 进入 cgroup。
5. 创建带时间戳的结果目录：`<result-dir>/<workload-name>/<YYYYMMDDTHHMMSS>/`。
6. 通过 `runner.run_workload()` 执行完整的工作负载生命周期：
   - prepare → 预热迭代 → 工作负载迭代 → teardown → 环境采集。
7. 将 `RunResult` 插入到 `<result-dir>/results.db` 中的 SQLite 数据库，
   并将 `result.json` 写入带时间戳的目录。
8. 离开并销毁 cgroup（在 `finally` 块中——始终执行）。
9. 将摘要打印到 stdout。

### 输出示例

```
Workload:  leveldb
Kernel:    6.6.0-fc43 (6.6.0-71.fc43.aarch64)
Status:    completed
Duration:  145.2s
Iterations: 3/4

Metrics:
  fillseq_ops_per_sec: 1234567.89  (mean of 3)
  readrandom_p99_us: 450.23  (mean of 3)
```

- `Iterations`：工作负载迭代次数 / 总迭代次数（包括预热）。
- `Metrics`：对于多次迭代的指标，显示各次迭代的均值。
  单次迭代的指标显示原始值。
- 如果运行失败，将显示 `Error:` 及错误消息。

## `kmtf campaign`

启动多内核基准测试活动。

```
kmtf campaign --config <path> [--specs-dir <dir>]
```

| 选项 | 必需 | 默认值 | 描述 |
|--------|----------|---------|-------------|
| `--config` | 是 | — | `kernels.yaml` 测试活动配置文件的路径 |
| `--specs-dir` | 否 | `./specs` | 包含 `*.yaml` 规格文件的目录（按名称排序加载） |

### 首次启动行为

首次调用时，`kmtf campaign`：

1. 从 `--config` 加载测试活动配置。
2. 从 `--specs-dir` 加载所有 `*.yaml` 文件。每个规格文件都被验证；任何文件的 `SpecError`
   都会中止测试活动。
3. 检查 `/var/lib/kmtf/state.json` 是否存在状态文件。
   - 如果找到，警告测试活动正在进行并提示：`"Do you want to restart? [y/N]"`。
     回答 `y` 删除旧状态并重新开始。
   - 如果未找到，初始化一个全新的 `CampaignState`，其中 `cycle=1`、`kernel_index=0`。
4. 在 `/etc/systemd/system/kmtf-controller.service` 安装 `kmtf-controller` systemd oneshot 单元，
   并通过 `systemctl enable` 启用它。
5. 调用 `run_campaign()`，在当前内核上运行所有工作负载，推进状态，
   设置下一个 grub 默认项，并重启。

在后续启动中，systemd 单元再次触发 `kmtf campaign`。状态机
从中断处继续。完整生命周期请参见[测试活动模式](Campaign-Mode.md)。

## `kmtf report`

生成跨内核的对比报告。

```
kmtf report --baseline <label> [--format <fmt>] [--output <path>] [--db <path>]
```

| 选项 | 必需 | 默认值 | 描述 |
|--------|----------|---------|-------------|
| `--baseline` | 是 | — | 用作百分比变化计算基线的内核标签 |
| `--format` | 否 | `table` | 输出格式：`table`、`json` 或 `html` |
| `--output` | 否 | stdout | 写入报告的文件路径（省略则打印到 stdout） |
| `--db` | 否 | `/var/lib/kmtf/results.db` | SQLite 结果数据库的路径 |

### 基线逻辑

`--baseline` 标签用作计算百分比变化的参考：
`((mean - baseline_mean) / baseline_mean) * 100`。

- 如果在任何已完成运行的 `kernel_label` 中找不到基线标签，将引发 `ValueError`
  并列出可用内核。
- 如果基线的某个指标均值为零，百分比变化显示为 `N/A`。
- 在表格格式中，基线值在变化行中显示 `(baseline)`。
- 在 HTML 格式中，基线柱始终为 100% 宽度，蓝色渐变；其他柱
  按比例缩放，并使用绿色（更好/相同）或红色（更差）渐变。

### 格式

详细格式描述和示例请参见[报告指南](Report-Guide.md)。

## `kmtf query`

查询存储在 SQLite 数据库中的历史结果。

```
kmtf query [--kernel <label>] [--workload <name>] [--since <iso>] [--until <iso>]
         [--aggregate <workload/metric>] [--list-kernels] [--list-workloads] [--db <path>]
```

| 选项 | 必需 | 默认值 | 描述 |
|--------|----------|---------|-------------|
| `--kernel` | 否 | — | 按内核标签过滤（精确匹配） |
| `--workload` | 否 | — | 按工作负载名称过滤（精确匹配） |
| `--since` | 否 | — | ISO 8601 时间戳下限（含） |
| `--until` | 否 | — | ISO 8601 时间戳上限（含） |
| `--aggregate` | 否 | — | 聚合 `<workload>/<metric>` 对的统计信息 |
| `--list-kernels` | 否 | — | 列出数据库中所有不重复的内核标签 |
| `--list-workloads` | 否 | — | 列出数据库中所有不重复的工作负载名称 |
| `--db` | 否 | `/var/lib/kmtf/results.db` | SQLite 结果数据库的路径 |

### 模式

**列表模式**：`kmtf query --list-kernels` 或 `kmtf query --list-workloads` 每行列出一个条目。

**聚合模式**：`kmtf query --aggregate leveldb/fillseq_ops_per_sec` 显示给定工作负载/指标对在每个内核上的均值和标准差。

**查询模式**：使用可选过滤器（`--kernel`、`--workload`、`--since`、`--until`），打印匹配的运行结果，包含时间戳、内核、工作负载、持续时间和状态。

## `kmtf status`

显示正在运行（或暂停）的测试活动的进度。

```
kmtf status
```

无选项。读取 `/var/lib/kmtf/state.json`。

### 显示的字段

```
Campaign Status
===============
Config:     /etc/kmtf/kernels.yaml
Updated:    2026-06-13T12:00:00+00:00
Cycle:      2
Next index: 1

Kernel Progress
---------------
  linux-6.1.0          2/2 cycles
  linux-6.6.0          2/2 cycles
  linux-6.9.0          1/2 cycles

Current kernel: linux-6.9.0
```

- **Config**：测试活动配置文件的路径（来自 `state.campaign_file`）。
- **Updated**：上次状态保存的 ISO 8601 时间戳。
- **Cycle**：当前周期编号（从 1 开始）。
- **Next index**：测试活动的 `order` 列表中下一个要测试内核的索引。
- **Kernel Progress**：每个内核标签显示 `已完成/总共` 周期数。总周期数
  从测试活动配置文件中读取；如果配置文件缺失，仅显示
  已完成计数。
- **Current kernel**：`order[kernel_index]` 处的内核，当 `kernel_index`
  在范围内时显示。

## `kmtf cancel`

取消正在运行的测试活动。

```
kmtf cancel
```

无选项。执行以下操作：

1. 删除 `/var/lib/kmtf/state.json`（如果存在）。
2. 运行 `systemctl disable kmtf-controller` 防止测试活动在下一次启动时恢复。
   - 如果在 PATH 中找不到 systemctl：记录为警告。
   - 如果单元未加载：记录为信息，而非错误。
   - 如果 systemctl 超时（30 秒）：记录为警告。
3. 打印确认信息或 "No active campaign to cancel."

cancel 命令**不会**删除结果数据库或每次运行的结果目录。

## 常见工作流

### 工作流 1：单次基准测试迭代

```bash
# 运行一次规格文件，查看摘要
kmtf run --spec specs/my-bench.yaml

# 带详细日志运行
kmtf -v run --spec specs/my-bench.yaml

# 运行到自定义结果目录
kmtf run --spec specs/my-bench.yaml --result-dir /mnt/data/results
```

### 工作流 2：多内核对比（手动）

```bash
# 启动内核 A，运行所有规格文件
kmtf run --spec specs/bench1.yaml
kmtf run --spec specs/bench2.yaml

# 重启到内核 B，再次运行
# ... （手动重启）

# 生成对比报告
kmtf report --baseline kernel-A --format table
kmtf report --baseline kernel-A --format html --output report.html
```

### 工作流 3：自动化测试活动

```bash
# 创建列出所有目标内核的 kernels.yaml
# 启动测试活动
kmtf campaign --config kernels.yaml --specs-dir ./specs

# 机器依次重启遍历所有内核和周期后，
# 查看结果
kmtf status           # 应显示 "No campaign in progress."
ls /var/lib/kmtf/     # campaign_complete 标记文件存在

# 生成报告
kmtf report --baseline linux-6.1.0 --format table
kmtf report --baseline linux-6.1.0 --format html --output campaign-report.html
```
