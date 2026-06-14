# 报告指南

KMTF 以三种格式生成跨内核的对比报告：富终端表格、
机器可读的 JSON，以及带 CSS 柱状图的自包含 HTML。

## 三种格式概述

| 格式 | CLI 标志 | 最适合 |
|--------|----------|----------|
| Table | `--format table`（默认） | 快速终端查看 |
| JSON | `--format json` | 机器消费、CI 流水线 |
| HTML | `--format html` | 分享结果、演示展示 |

所有格式都需要 `--baseline <label>` — 用作百分比变化计算参考的内核标签。

## 表格格式

通过 `rich` 库渲染。列：

| 列 | 内容 |
|--------|---------|
| Workload | 规格文件中的工作负载名称 |
| Metric | 指标名称 |
| Kernel 列 | 每个内核的 `均值 ± 标准差` |

每个工作负载+指标对有**两行**：
1. **值行**：工作负载名称、指标名称以及每个内核的 `均值 ± 标准差`。
2. **变化行**：前两列为空，然后非基线内核显示相对于基线的百分比变化（基线显示 `(baseline)`）。

内核排序：基线在前，然后按字母顺序。

### 示例

```
                    KMTF Benchmark Report
┌──────────┬─────────────────────┬──────────────────────┬──────────────────────┐
│ Workload │ Metric              │ linux-6.1.0 (baseline)│ linux-6.6.0          │
├──────────┼─────────────────────┼──────────────────────┼──────────────────────┤
│ leveldb  │ fillseq_ops_per_sec │ 1234567.9 ± 12345.7  │ 1345678.2 ± 9876.5  │
│          │                     │ (baseline)           │ +9.0%                │
│ leveldb  │ readrandom_p99_us   │ 450.2 ± 12.3         │ 420.8 ± 8.9         │
│          │                     │ (baseline)           │ -6.5%                │
└──────────┴─────────────────────┴──────────────────────┴──────────────────────┘
```

### 格式化规则

- **均值 ± 标准差**：保留一位小数。单个数据点时省略标准差
  （仅显示均值）。当至少有 2 个数据点时，还显示 **CV%（变异系数）**：
  `(stddev / mean) * 100%`。
- **百分比变化**：计算方式为 `((mean - baseline_mean) / baseline_mean) * 100`。
  正值前缀 `+`，负值原样显示，零显示为 `0.0%`。
- **缺失数据**：当内核对某个工作负载+指标对没有已完成运行时显示 `N/A`。
- **完全没有数据**：打印 `"No completed runs found."`。

## JSON 格式

适合机器消费的结构化 JSON 数组。每个条目代表一个
工作负载+指标对，包含基线和其他所有内核。

### Schema

```json
[
  {
    "workload": "leveldb",
    "metric": "fillseq_ops_per_sec",
    "baseline": {
      "label": "linux-6.1.0",
      "mean": 1234567.89,
      "stddev": 12345.678,
      "cv": 1.0,
      "outlier_count": 0
    },
    "kernels": [
      {
        "label": "linux-6.6.0",
        "mean": 1345678.234,
        "stddev": 9876.543,
        "cv": 0.734,
        "outlier_count": 0,
        "change_pct": 9.012
      }
    ]
  }
]
```

### 关键细节

- 所有数值四舍五入到 3 位小数。
- `stddev` 为 `null` 时表示仅有一个数据点。
- `cv`（变异系数）为 `stddev / mean * 100%`；仅有一个数据点或均值为零时为 `null`。
- `outlier_count` 是偏离均值超过 2 个标准差（2σ）的值的数量。
- 基线均值为零时 `change_pct` 为 `null`（避免除法）。
- 内核数组按字母顺序排列（基线除外）。
- 空结果集会生成 `[]`。
- 如果在工作负载+指标对中找不到基线标签，引发 `ValueError`。

## HTML 格式

自包含的 HTML 文档，包含嵌入式 CSS。无外部依赖 — 可在任何
浏览器中打开。

### 结构

```
<!DOCTYPE html>
<html>
  <head> — meta, title "KMTF Benchmark Report", 完全嵌入的 <style>
  <body>
    <h1>KMTF Benchmark Report</h1>
    <p class="subtitle">Baseline: <strong>linux-6.1.0</strong></p>

    对于每个工作负载+指标：
      <div class="section-header">
        <span class="workload">leveldb</span>
        <span class="metric">— fillseq_ops_per_sec</span>
      </div>

      <table> — Kernel | Mean±StdDev | Change vs Baseline </table>
      <div class="bar-chart"> — 每个内核的水平柱 </div>
  </body>
</html>
```

### 表格列

| 列 | 内容 |
|--------|---------|
| Kernel | 内核标签 |
| Mean ± StdDev | 格式化值（一位小数），含可选 CV% |
| CV | 变异系数 `(stddev / mean) × 100%` |
| Outliers | 偏离均值 > 2σ 的值的数量 |
| Change vs Baseline | 格式化百分比或 `(baseline)` |

### CSS 柱状图

每个部分包含一个水平柱状图：

- **基线内核**：始终 100% 宽度，蓝色渐变（`.bar-baseline`）。
- **更好或相同**：绿色渐变（`.bar-better`），适用于 `change_pct >= 0`
  的非基线内核（或没有 change_pct 时的基线）。
- **更差**：红色渐变（`.bar-worse`），适用于负变化的非基线内核。
- 柱宽度相对于基线：`(mean / baseline_mean) * 100%`。最小 2% 以确保标签
  始终可读。
- 每个柱在填充区域内显示百分比，在右侧显示 `均值 ± 标准差`。

### CSS 设计

- 最大宽度 1200px，居中，浅灰色背景。
- 深色表头，大写白色文本。
- 基线表格单元格有浅蓝色背景（`#e7f1ff`）。
- 百分比标签：正值绿色，负值红色，中性/基线灰色。
- 圆角，表格有精细的阴影。
- 系统字体栈：`-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, ...`。

### 自包含说明

所有 CSS 嵌入在 `<style>` 块中。无外部样式表，无 JavaScript。生成的
HTML 文件可以通过电子邮件发送、存档或直接打开。

## 如何解读

### 均值和标准差

- **均值**（`statistics.mean`）：某个内核+工作负载组合所有迭代指标值的
  算术平均值。仅 WORKLOAD 迭代参与计算；
  预热迭代被排除。
- **标准差**（`statistics.stdev`）：样本标准差。值越小表示
  迭代之间越一致。只有一个数据点时为 `null` 或被省略。
- 在表格/HTML 中：显示为 `均值 ± 标准差`，保留一位小数。

### CV（变异系数）

- **CV** = `(stddev / mean) × 100%`。当至少有 2 个数据点时显示。
- CV 越低表示结果越一致、越可重复。CV 越高说明测量值变异大 — 数据可能含有噪声。
- 在所有三种输出格式中均可用：
  - **表格**：在 `mean ± stddev` 旁边显示
  - **JSON**：每个内核条目中的 `cv` 字段（保留 3 位小数）
  - **HTML**：每个表格中专用的 **CV** 列

### 异常值检测（2σ）

- 偏离均值超过 **2 个标准差**的值会被标记为异常值。
- 异常值在 `_compute_stats()` 步骤中使用公式识别：
  `|value - mean| > 2 × stddev`。
- **JSON**：`outlier_count` 字段指示有多少个值是异常值。
- **HTML**：专用的 **Outliers** 列显示数量；非零数量以红色高亮。
- **表格**：异常值信息不在行内显示，但异常值仍会影响报告的均值和标准差。使用 JSON 或 HTML 进行异常值感知分析。

### 百分比变化

`change_pct = ((mean - baseline_mean) / baseline_mean) * 100`

- **正值**：此内核比基线更快/更高。对于吞吐量指标（ops/sec），
  越高越好。对于延迟指标（µs），越低越好 — 相应地解读符号。
- **负值**：此内核比基线更慢/更低。
- **零**：与基线无差异。
- **N/A**：基线均值为零（避免除法）或该工作负载+指标
  的基线数据缺失。

该框架不预设"越高越好"或"越低越好"的解读。
报告显示原始均值和变化；领域知识决定方向。

### 包含的内容

- 仅包含 `status == "completed"` 的运行。
- 仅 `step_type == "workload"` 的迭代贡献指标值。预热迭代
  始终被排除。
- 如果指标的 `aggregation` 为 `"all"`（浮点数列表），列表中的单个值
  按迭代收集。然后聚合和统计在这些
  单个值上进行操作。

## 工作流：多内核对比

### 1. 在多个内核上运行工作负载

```bash
# 在内核 A 上
kmtf run --spec specs/bench1.yaml --result-dir ./results
kmtf run --spec specs/bench2.yaml --result-dir ./results

# 重启到内核 B，再次运行
kmtf run --spec specs/bench1.yaml --result-dir ./results
kmtf run --spec specs/bench2.yaml --result-dir ./results
```

或使用测试活动模式进行自动化循环：

```bash
kmtf campaign --config kernels.yaml --specs-dir ./specs
```

### 2. 生成报告

```bash
# 快速终端查看
kmtf report --baseline linux-6.1.0

# 导出供 CI 使用
kmtf report --baseline linux-6.1.0 --format json --output comparison.json

# 可分享的 HTML
kmtf report --baseline linux-6.1.0 --format html --output report.html
```

### 3. 使用非默认数据库

```bash
kmtf report --baseline linux-6.1.0 --db /mnt/data/my-results.db --format table
```

`--db` 标志覆盖默认的 `/var/lib/kmtf/results.db`。`kmtf run` 的 `--result-dir`
会在该目录中生成一个本地的 `results.db`：使用 `--db ./results/results.db`
对这些运行生成报告。
