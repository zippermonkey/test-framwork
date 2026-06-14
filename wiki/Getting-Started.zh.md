# 入门指南

## 前置条件

| 要求 | 版本 / 详情 | 原因 |
|-------------|-----------------|-----|
| Python | 3.10 或更高 | 语言运行时（`X \| None` 语法、dataclasses） |
| Linux | 任意发行版 | cgroup、grub、`/proc` 文件系统、systemd |
| Root 权限 | 完整功能需要 | cgroup 写入（`/sys/fs/cgroup/…`）、`grub-set-default`、`reboot` |
| `grub-set-default` | 在 PATH 中 | 测试活动模式的内核切换 |
| 依赖 | pyyaml、rich | 通过 pip 自动安装 |

单次运行模式（`kmtf run`）无需 root 即可工作，但 cgroup 隔离会降级为警告。
测试活动模式无条件需要 root。

## 安装

### 从源码安装

```bash
git clone <repo-url> kmtf
cd kmtf
pip install .
```

### 开发环境安装

```bash
pip install -e ".[dev]"
```

这将为开发工作安装 `mypy`、`ruff` 和 `pytest`。

## 验证

```bash
kmtf --help
```

预期输出显示六个子命令：

```
usage: kmtf [-h] [--verbose] {run,campaign,report,query,status,cancel} ...

Kernel Microbenchmark Test Framework

subcommands:
  run        Run a single workload
  campaign   Start a multi-kernel campaign
  report     Generate comparison report
  query      Query historical results
  status     Show campaign progress
  cancel     Cancel running campaign
```

运行 `kmtf <command> --help` 查看每个命令的选项。

## 首次运行 — 最小规格文件

在 `specs/hello.yaml` 创建一个规格文件：


```yaml
name: hello
description: My first benchmark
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

运行它：

```bash
kmtf run --spec specs/hello.yaml
```

你将看到类似以下的输出：

```
Workload:  hello
Kernel:    6.6.0-fc43 (6.6.0-71.fc43.aarch64)
Status:    completed
Duration:  2.3s
Iterations: 3/3

Metrics:
  numbers: 2.00  (mean of 3)
```

`aggregation: all` 保留每次迭代的所有匹配值（`[1.0, 2.0, 3.0]`）。
报告计算均值时，这些值被展平后一起统计。

## 结果存放位置

运行后，结果目录包含：

```
results/hello/20260613T120000/
├── logs/
│   ├── greet.stdout
│   └── greet.stderr
└── result.json
```

- **`logs/<step_id>.stdout`** — 每个步骤捕获的 stdout。
- **`logs/<step_id>.stderr`** — 每个步骤捕获的 stderr。
- **`result.json`** — 完整的 `RunResult`，包括：
  - 内核信息（`uname -r`）
  - 环境信息（CPU 型号、内存、磁盘）
  - 解析后的参数
  - 每次迭代的结果，包含步骤状态、耗时和提取的指标

结果同时插入到 SQLite 数据库中，位于 `results/results.db`（在
`--result-dir` 目录中）。使用 `kmtf report` 跨内核查询和比较。

## 下一步

- [规格文件参考](Spec-File-Reference.md) — 了解完整的 YAML 规格格式。
- [CLI 参考](CLI-Reference.md) — 掌握全部六个命令。
- [测试活动模式](Campaign-Mode.md) — 设置带自动重启的多内核测试活动。
- [报告指南](Report-Guide.md) — 生成跨内核对比报告。
- [FAQ](FAQ.md) — 常见问题解答。
