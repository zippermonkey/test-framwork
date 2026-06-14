# KMTF — Kernel Microbenchmark Test Framework 需求文档

> 版本: v0.5-draft
> 状态: 需求阶段 — 新增 cgroup（v1/v2）和直接运行模式，待确认

---

## 1. 项目概述

### 1.1 目标

构建一个**确定性、声明式**的操作系统基准测试框架，用于：

- 比较不同 Linux 内核版本在真实业务场景下的性能表现
- 比较内核特性（如主动内存回收）开启/关闭前后的性能差异
- 支持无监管的自动化内核循环测试（kexec 热重启 + 自动恢复执行）

### 1.2 非目标（明确不做的）

- **不做 AI 运行时参与**：框架执行路径不依赖 AI 或 LLM，必须确定性
- **不做内核特性开关控制**：主动内存回收等功能的开启/关闭由用户在编译/启动参数中完成，框架只负责在给定内核上测试
- **不做通用 benchmark 集**：benchmark 类型和场景通过 spec 自由扩展，框架本身不预设范围

### 1.3 术语

| 术语 | 定义 |
|---|---|
| **Kernel** | 一个内核版本 + 变体（如 `6.6.0`、`6.6.0+memreclaim`） |
| **Workload** | 一个测试场景（如 LevelDB fillseq + readrandom） |
| **Run** | 一次完整的测试执行：一个内核 × 一个 workload × N 次迭代 |
| **Cycle** | 按照指定顺序完成所有内核各一次测试的一轮 |
| **Campaign** | 全局任务：多个 cycle + 指定的内核顺序 + 所有 workloads |

---

## 2. 功能需求

### 2.1 声明式测试定义

#### FR-1: Spec 文件格式

- [ ] FR-1.1: 每个 workload 由一个 spec 文件定义，格式为 YAML（或用户偏好的结构化格式）
- [ ] FR-1.2: spec 文件应自描述，包含：workload 名称、描述、执行步骤、收集指标、环境依赖
- [ ] FR-1.3: 新增 workload 只需添加一个 spec 文件，无需修改框架代码

**Spec 结构草案**：
#### FR-1.1: Spec 详细 Schema

一个 workload spec 包含以下顶层字段：

| 字段 | 必须 | 类型 | 说明 |
|---|---|---|---|
| `name` | ✅ | string | 全局唯一标识，命令行通过它引用 workload |
| `description` | ✅ | string | 人类可读的 workload 描述 |
| `version` | ✅ | int | spec 格式版本，当前 `1` |
| `params` | | dict | 可参数化的变量 |
| `cgroup` | | object | cgroup v2 资源限制（见 FR-9） |
| `prepare` | | list[step] | 每次 run 前执行一次的准备步骤 |
| `run` | ✅ | object | 测试执行定义：steps + 迭代次数 |
| `metrics` | ✅ | list[metric] | 从 step 输出中提取的指标定义 |
| `teardown` | | list[step] | 每次 run 后执行的清理步骤 |
| `timeout` | | int | 全局超时秒数，覆盖所有 step |

**完整示例**：

```yaml
# specs/leveldb.yaml
name: leveldb
description: LevelDB sequential write + random read benchmark
version: 1

params:
  num_rows:
    type: int
    default: 1000000
    description: "Number of key-value pairs"
  db_path:
    type: path
    default: /mnt/bench/leveldb


cgroup:
  memory:
    max: 4G           # memory.max — workload 可用的最大内存
    # high: 3G        # memory.high（可选，未来扩展）
prepare:
  - id: mount-tmpfs
    run: mount -t tmpfs -o size=8G tmpfs {db_path}
  - id: build
    run: |
      git clone --depth=1 https://github.com/google/leveldb /tmp/leveldb-build
      cd /tmp/leveldb-build && mkdir -p build && cd build
      cmake -DCMAKE_BUILD_TYPE=Release .. && make -j$(nproc) db_bench
      cp db_bench /usr/local/bin/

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

metrics:
  - name: fillseq_ops_per_sec
    step: fillseq
    pattern: "(\d+\.?\d*) micros/op"
    group: 1
    transform: "1 / value * 1_000_000"
    unit: ops/sec

  - name: readrandom_p99_us
    step: readrandom
    pattern: "Percentiles:.*P99: (\d+\.?\d*)"
    group: 1
    unit: us

teardown:
  - id: cleanup
    run: |
      umount {db_path} 2>/dev/null || true
      rm -rf /tmp/leveldb-build

timeout: 1200
```

| 字段 | 必须 | 说明 |
|---|---|---|
| `id` | ✅ | step 唯一标识，被 `metrics.step` 引用 |
| `run` | ✅ | shell 命令，支持 `{param}` 占位符替换 |
| `label` | | 人类可读的 step 描述 |
| `timeout` | | 该 step 的超时秒数，未设置则继承 workload 全局 timeout |

Step 严格按定义顺序串行执行。任一步失败（非零退出码）→ 当前 iteration 中止 → 进入下一 iteration。

**Metric 定义**：


#### FR-2: Workload 生命周期

- [ ] FR-2.1: 支持 `prepare` → `run`（多 iteration × 多 step）→ `teardown` 三阶段
- [ ] FR-2.2: 每个 step 有独立超时，workload 有全局超时
- [ ] FR-2.3: `warmup_iterations` 指定预热迭代次数，其结果不参与统计
- [ ] FR-2.4: `iterations` 指定正式迭代次数，其指标参与统计
- [ ] FR-2.5: prepare/teardown 在每次 run 中只执行一次，不在迭代间重复

框架在 `prepare` 之前将进程移入 cgroup，`teardown` 之后移出。workload 的所有 step 自动继承该 cgroup。

### 2.2 内核循环 & 自动重启

KMTF 使用 **grub 冷重启**切换内核。不使用 kexec——冷重启虽然慢（~1-2 分钟 vs ~10 秒），但保证硬件状态干净，对 benchmark 结果可靠性至关重要。

#### FR-3: 无监管自动循环

- [ ] FR-3.1: 框架按照用户指定的内核顺序循环测试
- [ ] FR-3.2: 支持 A→B→C→A→B→C→... 的多轮循环模式
- [ ] FR-3.3: 框架状态持久化到文件（`state.json`），重启后自动恢复执行
- [ ] FR-3.4: 切换内核时，controller 更新 grub 配置将目标内核设为下次启动默认项，然后调用 `reboot`
- [ ] FR-3.5: 每次启动时校验 `uname -r` 是否与预期一致。不匹配 → 记录错误 → 重写 grub 配置 → reboot 重试一次。二次仍不匹配则停止报警（避免无限重启循环）

**内核列表配置**：

```yaml
# kernels.yaml
kernels:
  - name: linux-6.1.0
    label: baseline
    grub_entry: "Arch Linux, with Linux 6.1.0"    # grub 菜单项名称（或编号）

  - name: linux-6.6.0
    label: new-kernel
    grub_entry: "Arch Linux, with Linux 6.6.0"

  - name: linux-6.6.0+memreclaim
    label: memreclaim-on
    grub_entry: "Arch Linux, with Linux 6.6.0+memreclaim"

campaign:
  order: [baseline, new-kernel, memreclaim-on]
  cycles: 3
```

> 注：不再需要 `kernel_path` / `initrd_path` / `cmdline`——这些由 grub 管理。用户只需告诉 KMTF 对应的 grub 菜单项。

#### FR-4: 启动与状态恢复流程

```
systemd 启动 kmtf-controller (oneshot)
         │
         ▼
  读取 state.json
         │
    ┌────┴────┐
    │ campaign │──yes──▶ disable self, exit 0
    │ complete?│
    └────┬────┘
         │ no
         ▼
  校验 uname -r 是否匹配预期内核
         │
    ┌────┴────┐
    │  匹配？  │──no──▶ 记录错误，停止（不自动修复）
    └────┬────┘
         │ yes
         ▼
  执行该内核的所有 workload
         │
         ▼
  保存结果到 result/<kernel>/<workload>/<timestamp>/
         │
    ┌────┴────┐
    │ 还有下一 │──yes──▶ grub-set-default <next_entry>
    │ 个内核？ │         reboot
    └────┬────┘
         │ no (全部 cycle 完成)
         ▼
  写 campaign_complete 哨兵文件
  systemctl disable kmtf-controller
  exit 0
```

- [ ] FR-4.1: 系统启动后，controller 作为 systemd oneshot service 自动运行
- [ ] FR-4.2: controller 读取 `state.json`，判断当前 cycle 和内核索引
- [ ] FR-4.3: 执行当前内核的剩余 workload
- [ ] FR-4.4: 本内核测试完成后，若还有待测内核，更新 grub 默认项并 `reboot`
- [ ] FR-4.5: 全部 cycle 完成后，写 `campaign_complete` 哨兵，`systemctl disable` 自身，不再重启

### 2.3 结果管理

#### FR-5: 结果存储

- [ ] FR-5.1: 结果按层次存储：`result/<kernel>/<workload>/<timestamp>/`
- [ ] FR-5.2: 每次 run 产生一个结果 JSON 文件，包含所有迭代的原始指标
- [ ] FR-5.3: 框架自动保存每个 step 的完整 stdout/stderr 日志
- [ ] FR-5.4: 结果 JSON 具有明确的 schema，便于后续查询和分析

**结果 JSON 草案**：

```json
{
  "kernel": "linux-6.6.0",
  "kernel_label": "new-kernel",
  "workload": "leveldb",
  "timestamp": "2026-06-13T10:00:00Z",
  "duration_sec": 587.3,
  "status": "completed",
  "iterations": [
    {
      "index": 1,
      "type": "warmup",
      "duration_sec": 12.1
    },
    {
      "index": 2,
      "type": "workload",
      "label": "fillseq-1M",
      "duration_sec": 180.5,
      "metrics": {
        "throughput_ops_per_sec": 85623.4,
        "latency_p99_us": 890.2
      }
    },
    {
      "index": 3,
      "type": "workload",
      "label": "readrandom-1M",
      "duration_sec": 210.7,
      "metrics": {
        "throughput_ops_per_sec": 123456.7,
        "latency_p99_us": 345.1
      }
    }
  ],
  "environment": {
    "uname": "Linux testbox 6.6.0 #1 SMP ...",
    "cpu_model": "Intel Xeon ...",
    "memory_gb": 64,
    "disk": "Samsung SSD 980 Pro 1TB",
    "cgroup_version": "v2",
    "cgroup": {
      "name": "kmtf",
      "memory_max": "4G"
    }
  }
}
```

#### FR-6: 结果查询

- [ ] FR-6.1: 提供命令行接口查询历史结果
- [ ] FR-6.2: 支持按内核、workload、时间范围过滤
- [ ] FR-6.3: 聚合查询：某个 workload 在所有内核上的平均性能

### 2.4 报告 & 比较

#### FR-7: 比较报告

- [ ] FR-7.1: 支持以某个内核为 baseline，生成相对性能比较报告
- [ ] FR-7.2: 报告包含：每个 metric 的均值、标准差、相对 baseline 的百分比变化
- [ ] FR-7.3: 报告格式：终端表格（默认）、JSON（机器可读）、**HTML（可浏览器查看，含简易图表）**
- [ ] FR-7.4: HTML 报告自包含（单文件，无外部依赖），便于归档和分享

#### FR-8: 统计分析

- [ ] FR-8.1: 多轮 cycle 的同一 workload 结果自动计算统计量（均值、标准差、变异系数）
- [ ] FR-8.2: 标记异常值（偏离均值超过 2σ 的迭代）

### 2.5 cgroup 资源隔离

KMTF 将所有 workload 进程运行在固定名称的 cgroup 中，支持限制内存资源。这对测试主动内存回收等内核特性至关重要——在内存压力下观察内核行为。

#### FR-9: cgroup 管理

- [ ] FR-9.1: 框架自动检测系统 cgroup 版本（v1 或 v2），使用对应接口
- [ ] FR-9.2: 框架创建一个固定名称的父 cgroup（默认为 `kmtf`），所有 workload 在此 cgroup 下执行
- [ ] FR-9.3: 每个 workload 的 run 阶段启动前，框架将当前进程移入该 cgroup（子进程自动继承）
- [ ] FR-9.4: cgroup 在 campaign 首次启动时创建，campaign 结束后销毁（或保留供检查）
- [ ] FR-9.5: 支持通过 workload spec 的 `cgroup` 字段设置资源参数

**cgroup spec 字段**：

```yaml
cgroup:
  memory:
    max: 4G        # v2: memory.max / v1: memory.limit_in_bytes
    # high: 3G     # v2: memory.high（v1 无等价项，忽略）
```

| 参数 | v2 接口 | v1 接口 | 说明 |
|---|---|---|---|
| `memory.max` | `memory.max` | `memory.limit_in_bytes` | 硬限制，超限触发 OOM |
| `memory.high` | `memory.high` | —（忽略） | 软限制，超限触发 reclaim |

- [ ] FR-9.6: 若系统不支持 cgroup 或写入失败，框架记录警告但不中止（允许无 cgroup 环境下运行）

### 2.6 运行模式

框架支持两种运行模式，通过 CLI 子命令区分。

#### FR-10: 直接运行模式

- [ ] FR-10.1: `kmtf run --spec <spec.yaml>` 直接运行单个 workload，不涉及内核切换
- [ ] FR-10.2: 适用于快速开发 spec、单次 benchmark 验证、调试场景
- [ ] FR-10.3: 结果照常保存到 `result/<current-kernel>/<workload>/<timestamp>/`

#### FR-11: Campaign 模式

- [ ] FR-11.1: `kmtf campaign --config <campaign.yaml>` 启动完整的多内核循环测试（FR-3、FR-4 中描述的行为）
- [ ] FR-11.2: Campaign 模式通过 systemd 实现无人值守自动重启

---

## 3. 非功能需求

### 3.1 可靠性

- [ ] NFR-1: 单次测试失败不影响其他测试继续执行
- [ ] NFR-2: 框架在任何时刻被强行断电/重启后，能从状态文件中恢复（state 在每个 step 完成后立即刷盘）
- [ ] NFR-3: grub 配置更新失败或 reboot 后内核不匹配时，框架记录错误并安全停止（不无限重启循环）

### 3.2 性能

- [ ] NFR-4: 框架本身的开销对被测 workload 的影响应可忽略（< 1%）
- [ ] NFR-5: 测试间隔离由 workload spec 的 `prepare` 显式声明（如 mount tmpfs、drop caches），框架不注入隐藏行为

### 3.3 可扩展性

- [ ] NFR-6: 新增 workload spec 无需修改框架代码
- [ ] NFR-7: 支持自定义 metric parser（正则或简单脚本）
- [ ] NFR-8: 框架和 workload 定义分离：框架通用，spec 按场景编写

### 3.4 运维

- [ ] NFR-9: 使用 Python 工程级规范：类型注解全覆盖（mypy strict）、格式化（ruff/black）、无隐式依赖
- [ ] NFR-9.1: 依赖通过 `pyproject.toml` 声明，虚拟环境或 uv/pip 管理，不依赖系统级 Python 包
- [ ] NFR-10: 详细日志：每个 step 的 stdout/stderr 完整保存
- [ ] NFR-11: 日志级别可配置（debug/info/warn/error）

---

## 4. 待决策事项

| # | 事项 | 选项 | 状态 |
| D1 | 框架实现语言 | ~~Rust / Go / Python~~ | ✅ **Python**，工程级规范（类型注解、ruff、pyproject.toml） |
| D2 | Spec 格式 | ~~YAML / TOML / JSON~~ | ✅ **YAML**，具体参数化方案和输出解析细节在 §6.1 讨论 |
| D3 | 结果查询后端 | ~~SQLite / 纯文件~~ | ✅ **SQLite**，嵌入式，schema 设计待实现阶段确定 |
| D4 | 内核切换方式 | ~~kexec + grub fallback~~ | ✅ **grub 冷重启**，不引入 kexec。原因：冷重启保证硬件状态干净，benchmark 结果更可靠；grub 菜单项配置足够满足自动化需求 |
| D5 | 框架名称 | ~~OMTF（暂定）~~ | ✅ **KMTF** — Kernel Microbenchmark Test Framework |


---

## 6. 深入讨论

### 6.1 D2: Spec 参数化与输出解析

#### 6.1.1 命令参数化

当前草案中命令是硬编码字符串（`--num=1000000`）。需要参数化以支持：
- 同一 workload 用不同参数跑（如 100K / 1M / 10M 行）
- 参数值在多个 step 间复用（如 `db_path`）

**方案 A：占位符替换**

```yaml
params:
  num_rows: 1000000
  db_path: /mnt/bench/leveldb

run:
  steps:
    - workload: db_bench --benchmarks=fillseq --num={num_rows} --db={db_path}
```

简单、直观。缺点：复杂场景（如参数是 shell 表达式、条件参数）不够用。

**方案 B：参数矩阵**

```yaml
params:
  num_rows: [100000, 1000000, 10000000]
  db_path: /mnt/bench/leveldb

# 框架自动展开为 3 个 workload step
run:
  template: db_bench --benchmarks=fillseq --num={num_rows} --db={db_path}
```

引入矩阵概念，框架自动生成多个 step。问题：step 间的依赖关系变复杂（如 fillseq 必须在 readrandom 之前）。

**建议**：MVP 先用方案 A。矩阵在 spec 层面通过 YAML 锚点/别名处理，不引入框架级矩阵语义。

#### 6.1.2 输出解析

当前草案用单个正则 + `compute: inverse`。实际问题：

| 场景 | 例子 | 当前方案能否处理 |
|---|---|---|
| 单行单值 | `123.4 micros/op` | ✅ |
| 需要单位转换 | micros/op → ops/sec | ✅（compute） |
| 多行匹配取聚合 | 每线程延迟，需要 p99 | ❌ |
| 条件匹配 | 只在 "fillseq" 行之后才匹配 | ❌ |
| 多 capture group | `write: 100 MB/s, read: 200 MB/s` | ❌ |

**方案 A：增强型正则 parser**

```yaml
metrics:
  - name: throughput_ops_per_sec
    description: "fillseq throughput"
    source: stdout
    pattern: "fillseq.*: (\d+\.?\d*) micros/op"
    group: 1
    transform:
      compute: "1 / value * 1_000_000"
    unit: ops/sec
    when: step_label == "fillseq-1M"        # 条件匹配
    aggregation:                             # 多个匹配时
      method: mean
      discard_outliers: 1                    # 去掉最高/最低值
```

**方案 B：外部 parser 脚本**

spec 中可以引用一个 Python 脚本做复杂解析：

```yaml
metrics:
  parser: parsers/db_bench.py       # 一个 Python 文件，定义 parse(stdout) -> dict
```

parser 脚本接收完整 stdout，返回 `{metric_name: value}` 字典。框架导入并执行。

**建议**：MVP 先做方案 A（80% 场景足够）。方案 B 作为扩展入口保留（spec 中 `parser` 字段存在时跳过正则解析）。

#### 6.1.3 待定问题

- [x] Q1: ~~是否支持命令行 `--param` 覆盖 spec 参数？~~ **不覆盖**。spec 是唯一真相来源。要改参数就编辑 spec 文件，确保结果可复现。
- [x] Q2: ~~`depends_on` 未声明时的行为？~~ Step 严格串行，不引入 `depends_on`。任一步失败 → iteration 中止（NFR-1 保证不影响其他 workload）。

### 6.2 D4: 为什么选 grub 冷重启而不是 kexec

#### 6.2.1 kexec 的问题

kexec 是内核热切换机制：运行中的内核直接加载并跳转到新内核，跳过固件初始化。虽然快（~10 秒 vs ~1-2 分钟），但 **不保证硬件状态干净**：

- PCIe 设备可能未完全复位（网卡 DMA 缓冲区、NVMe 控制器状态）
- 内存控制器可能残留训练参数
- CPU 电源状态 / C-state 可能未重置

对于 kernel benchmark，这些残留状态会污染结果——你分不清性能差异来自内核还是来自硬件热残留。**严谨的 benchmark 坚持冷重启**。

#### 6.2.2 grub 方案

放弃 kexec，只通过 grub 切换内核。流程简化为：
```
controller 启动
  → 读 state.json，确认当前进度
  → 校验 uname -r（不匹配 → 记录并停止）
  → 执行该内核的所有 workload
  → 保存结果
  → 还有下一个内核？
       yes → grub-set-default <next_entry> → reboot
       no  → 写 campaign_complete → systemctl disable self → exit
```

grub 菜单项配置：用户在 `kernels.yaml` 中提供 grub 菜单项名称（或编号），KMTF 调用 `grub-reboot`（一次性）或 `grub-set-default`（永久默认）切换。

#### 6.2.3 systemd 集成

```
[Unit]
Description=KMTF Controller — kernel benchmark runner
After=multi-user.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/kmtf-controller run --config /etc/kmtf/config.yaml
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

首次部署：`systemctl enable kmtf-controller`。Campaign 完成后 controller 自动 `systemctl disable` 自身。

#### 6.2.4 待定问题

- [x] Q4: ~~管理内核是否独立？~~ 测试列表的第一个内核即为初始启动内核，不需要独立管理内核。
- [x] Q5: ~~controller 需要 root 权限？~~ 接受。benchmark 机器专用，root 是合理的。
- [x] Q6: ~~grub 被意外修改时如何恢复？~~ uname 不匹配时：记录错误 → 重写 grub 配置 → reboot 重试一次。二次仍不匹配则停止报警。

## 7. 变更记录

| 日期 | 版本 | 变更 |
| 2026-06-13 | v0.5-draft | 新增 FR-9 cgroup 管理（v1/v2 自动检测，memory.max/high）；新增 FR-10 直接运行模式 / FR-11 campaign 模式；result JSON 加 cgroup 信息 |
| 2026-06-13 | v0.4-draft | Q1-Q6 全部落定：spec 唯一真相来源、step 严格串行去掉 depends_on、grub 冷重启 + 自动修复、root 可接受、controller 内核=测试列表首项 |
| 2026-06-13 | v0.3-draft | D4 确定 grub 冷重启；Spec 重构（step id / metric.step / 参数类型）；去除 Suite 概念；加 HTML 报告；隔离行为移入 prepare；Q3 移除 |
| 2026-06-13 | v0.2-draft | 确定语言 Python、格式 YAML、后端 SQLite、命名 KMTF；展开 D2 参数化与输出解析讨论、D4 kexec fallback 讨论 |
| 2026-06-13 | v0.1-draft | 初始草稿，基于讨论提取 |

