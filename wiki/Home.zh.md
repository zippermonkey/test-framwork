# KMTF — 内核微基准测试框架

**在真实硬件上执行可重复的、跨内核的微基准测试活动。**

KMTF 根据声明式工作负载规格文件，在多个 Linux 内核上运行测试，通过冷重启循环切换内核，
使用正则表达式提取指标，并生成对比报告——终端表格、机器可读的 JSON，或带 CSS 柱状图的自包含 HTML。

## 核心特性

- **声明式 YAML 规格文件** — 定义 prepare/run/teardown 步骤、参数和指标，
  支持正则表达式提取。无需修改框架代码即可添加新的基准测试。
- **安全的参数替换** — 在步骤命令中使用 `{param_name}` 占位符，解析时验证，
  对未知参数给出明确的错误消息。
- **Cgroup 隔离** — 自动检测 cgroup v1/v2。可选的 `memory.max`（硬限制）
  和 `memory.high`（软节流，仅 v2），支持人类可读的后缀（`4G`、`512M`）。
- **测试活动模式** — 多内核、多周期基准测试，自动切换 grub、
  冷重启，并在每次启动时验证内核。
- **防崩溃状态持久化** — 测试活动状态通过原子写入
  （临时文件 + fsync + rename）保存至 `/var/lib/kmtf/state.json`，即使断电也不会丢失。
- **三种报告格式** — 带均值 ± 标准差的富终端表格、供机器消费的 JSON、
  带渐变色柱状图和百分比变化着色的自包含 HTML。
- **预热支持** — 配置预热迭代，其步骤正常执行，但
  其指标在所有报告和聚合中均被排除。

## 快速开始

```bash
# 从源码安装
pip install .

# 验证安装
kmtf --help

# 运行一个冒烟测试规格文件
kmtf run --spec specs/echo-test.yaml
```

创建一个最小规格文件 (`specs/hello.yaml`)：

```yaml
name: hello
description: My first benchmark
version: 1

run:
  iterations: 3
  steps:
    - id: greet
      run: echo "hello kmtf"

metrics:
  - name: word_count
    step: greet
    pattern: '(\w+)'
    aggregation: all
```

运行它：

```bash
kmtf run --spec specs/hello.yaml
```

## 导航

| 页面 | 受众 | 描述 |
|------|----------|-------------|
| [首页](Home.md) | 所有人 | 项目首页（本页） |
| [入门指南](Getting-Started.md) | 用户 | 前置条件、安装、首次运行、结果存放位置 |
| [规格文件参考](Spec-File-Reference.md) | 用户 | 完整的 YAML 规格格式：参数、步骤、cgroup、指标、生命周期 |
| [CLI 参考](CLI-Reference.md) | 用户 | 全部六个命令：run、campaign、report、query、status、cancel |
| [测试活动模式](Campaign-Mode.md) | 用户 | 多内核测试活动：状态机、kernels.yaml、systemd、崩溃恢复 |
| [报告指南](Report-Guide.md) | 用户 | 表格、JSON 和 HTML 报告格式；结果解读 |
| [FAQ](FAQ.md) | 用户 | 基于实际代码行为的常见问题解答 |
| [架构](Architecture.md) | 开发者 | 项目架构、数据流、模块设计、核心算法 |
| [API 参考](API-Reference.md) | 开发者 | 完整 API：异常、枚举、数据类字段、模块函数签名 |
| [贡献指南](Contributing.md) | 开发者 | 开发环境搭建、编码规范、测试模式、规格文件开发指南 |

## 项目状态

KMTF 功能完整（MVP）。所有 40 项需求（29 FR + 11 NFR）均已实现，并由 123 个测试覆盖。当前规格文件格式为版本 **1**。结果存储在
SQLite 数据库（`/var/lib/kmtf/results.db`）中，具有明确定义的 Schema。该框架面向
Python 3.10+、带 cgroup v1 或 v2 的 Linux，以及完整的 root 权限。

单次运行模式（`kmtf run`）无需 root 即可工作（cgroup 隔离会降级）。测试活动模式
（`kmtf campaign`）需要 root 权限以进行 grub 操作和重启。
