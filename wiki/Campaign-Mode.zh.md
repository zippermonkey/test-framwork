# 测试活动模式

测试活动模式自动化多内核、多周期的基准测试。KMTF 按用户指定的内核列表
循环测试，在每个内核之间重启，在每个内核上运行所有工作负载规格文件，
并持久化状态以在断电后存活。

## 核心概念

- **内核（Kernel）**：由 grub 菜单条目标识的 Linux 内核版本。每个内核都有一个
  `name`（对照 `uname -r` 检查的发行字符串）、一个 `label`（用于报告），
  以及一个 `grub_entry`（grub 菜单标题）。
- **顺序（Order）**：内核测试的顺序。经过最后一个内核后，周期
  递增，顺序重新开始。
- **周期（Cycle）**：按顺序完整遍历所有内核一次。多个周期提供
  统计置信度。
- **状态（State）**：持久化到 `/var/lib/kmtf/state.json`。跟踪当前周期、内核索引、
  每个内核的完成计数以及重试计数器。

## `kernels.yaml` 格式

测试活动配置文件定义可用内核和测试顺序。

```yaml
# kernels.yaml — example with three kernels, two cycles
kernels:
  - name: 6.1.0
    label: linux-6.1.0
    grub_entry: "Arch Linux, with Linux 6.1.0"
  - name: 6.6.0
    label: linux-6.6.0
    grub_entry: "Arch Linux, with Linux 6.6.0"
  - name: 6.9.0
    label: linux-6.9.0
    grub_entry: "Arch Linux, with Linux 6.9.0"

campaign:
  order:
    - linux-6.1.0
    - linux-6.6.0
    - linux-6.9.0
  cycles: 2
```

### 验证规则

- `kernels`：必须是非空列表。每个条目需要 `name`、
  `label` 和 `grub_entry` 的非空字符串。重复的 label 会被拒绝。
- `campaign.order`：必须是非空字符串列表。每个 label 必须存在于 `kernels` 中。
- `campaign.cycles`：必须是 ≥ 1 的整数。
- 所有验证失败都会引发 `ConfigError`，并附带精确到字段的错误消息。

## 生命周期状态图

```
                    ┌─────────────────────────────┐
                    │       系统启动               │
                    │  (systemd 启动 kmtf-        │
                    │   controller.service)       │
                    └─────────────┬───────────────┘
                                  │
                                  ▼
                    ┌─────────────────────────────┐
                    │  加载 state.json            │
                    │  (首次启动：初始化新状态)    │
                    └─────────────┬───────────────┘
                                  │
                                  ▼
                    ┌─────────────────────────────┐
                    │  所有内核已完成？            │
                    │  (每个 label ≥ cycles)       │
                    └──────┬──────────────┬───────┘
                           │ 是           │ 否
                           ▼              ▼
              ┌──────────────────┐  ┌─────────────────────┐
              │ 写入标记文件     │  │ 从 order 中识别      │
              │ 禁用单元         │  │ 目标内核             │
              │ 测试活动完成     │  └──────────┬──────────┘
              └──────────────────┘             │
                                               ▼
                                  ┌─────────────────────────┐
                                  │ uname -r 包含           │
                                  │ target_kernel.name?     │
                                  └──────┬──────────┬───────┘
                                         │ 否       │ 是
                                         ▼           ▼
                              ┌──────────────┐  ┌──────────────────┐
                              │ retry_count  │  │ 在此内核上运行    │
                              │ += 1         │  │ 所有工作负载      │
                              │              │  └────────┬─────────┘
                              │ retry ≥ 2?   │           │
                              └──┬──────┬────┘           ▼
                                 │ 是   │ 否    ┌──────────────────┐
                                 ▼      ▼       │ 推进状态：       │
                           ┌────────┐ ┌───────┐ │ 周期、索引、     │
                           │ 引发   │ │ 设置  │ │ completed_kernels│
                           │ Camp-  │ │ grub  │ │ 保存 state.json  │
                           │ aign   │ │ 默认  │ └────────┬─────────┘
                           │ Error  │ │ 项并  │          │
                           └────────┘ │ 重启  │          ▼
                                      └───────┘ ┌──────────────────┐
                                                │ 推进后所有内核    │
                                                │ 都已完成？        │
                                                └──┬──────┬────────┘
                                                   │ 是   │ 否
                                                   ▼      ▼
                                          ┌──────────┐ ┌───────────┐
                                          │ 写入     │ │ 设置 grub │
                                          │ 标记文件 │ │ 默认项为  │
                                          │ 禁用     │ │ 下一个    │
                                          │ 单元     │ │ 内核并    │
                                          │ 完成     │ │ 重启      │
                                          └──────────┘ └───────────┘
```

状态机设计为 systemd 单元**每次启动调用一次**。每次
调用将测试活动推进一个内核的工作量。保存状态后，它
为下一个内核设置 grub 默认项并重启。下次启动从
保存的状态中恢复。

## 状态持久化

### `state.json` 位置和格式

路径：`/var/lib/kmtf/state.json`

```json
{
  "campaign_file": "/etc/kmtf/kernels.yaml",
  "cycle": 2,
  "kernel_index": 1,
  "completed_kernels": {
    "linux-6.1.0": 2,
    "linux-6.6.0": 1,
    "linux-6.9.0": 1
  },
  "timestamp": "2026-06-13T12:00:00+00:00",
  "retry_count": 0,
  "workload_progress": {
    "workload_name": "",
    "phase": "",
    "step_index": 0,
    "iteration_index": 0
  }
}
```

| 字段 | 类型 | 描述 |
|-------|------|-------------|
| `campaign_file` | string | 测试活动配置文件的路径（由调用者设置，状态加载时不验证） |
| `cycle` | int | 当前周期编号（从 1 开始） |
| `kernel_index` | int | `campaign.order` 中下一个要测试内核的索引 |
| `completed_kernels` | object | `{kernel_label: cycles_completed}`，对应 order 中的每个内核 |
| `timestamp` | string | 上次状态保存的带时区 ISO 8601 时间戳 |
| `retry_count` | int | 内核不匹配重试计数器（内核验证通过时为 0） |
| `workload_progress` | object | 崩溃恢复的步骤级进度：`{workload_name, phase, step_index, iteration_index}` |

### 原子写入

状态通过原子写入持久化以在断电后存活：

1. 将 JSON 写入 `state.json.tmp`。
2. `f.flush()` + `os.fsync(f.fileno())` 确保数据写入磁盘。
3. `os.rename(tmp_path, path)` — POSIX 原子重命名。

最坏情况是丢失最近一次增量，该增量将在下次启动时重新执行。

### 向后兼容性

`load_state()` 对缺少 `retry_count` 的旧状态文件进行处理，将其默认为 0。
损坏的 JSON 会引发 `ConfigError`。

## 内核验证

每次启动时，KMTF 检查运行的内核是否与预期目标匹配：

```python
current_release = os.uname().release
if target_kernel.name not in current_release:
    # 不匹配
```

检查使用子字符串匹配 — `target_kernel.name` 必须出现在
`uname -r` 字符串内部。

### 重试逻辑

不匹配时：
1. `retry_count` 递增。
2. 如果 `retry_count >= 2`：引发 `CampaignError`，包含预期和实际内核字符串。
3. 否则：将 grub 默认项设置为目标内核并重启。

这处理了 grub 默认项未生效的情况（例如并发的 grub
更新、启动菜单的手动干预）。两次失败尝试后，测试活动
停止，而非无限重启。

## Systemd 集成

### 单元文件

KMTF 在 `/etc/systemd/system/kmtf-controller.service` 安装一个 oneshot systemd 单元：

```ini
[Unit]
Description=KMTF Controller — kernel benchmark runner
After=multi-user.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/kmtf campaign --config /etc/kmtf/kernels.yaml --specs-dir /etc/kmtf/specs
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

该单元在系统达到 multi-user target 后每次启动运行一次。stdout/stderr
输出到 journal。

### 安装

`install_systemd_unit()`：
1. 写入单元文件（必要时创建 `/etc/systemd/system/`）。
2. 运行 `systemctl daemon-reload`。
3. 运行 `systemctl enable kmtf-controller`。

测试活动完成时，状态机运行 `systemctl disable kmtf-controller` 以
停止循环。

### 查看日志

```bash
journalctl -u kmtf-controller
journalctl -u kmtf-controller -f    # 跟踪
journalctl -u kmtf-controller --since "2026-06-13"  # 日期范围
```

## 测试活动完成标记

当每个内核都达到其周期目标（即对于 `order` 中的所有 label，
`completed_kernels[label] >= cycles`），KMTF 写入 `/var/lib/kmtf/campaign_complete`。
该文件包含完成的 UTC 时间戳。

标记文件在**禁用 systemd 单元之前**写入，因此即使
systemctl 失败，它也能存活。它的存在是测试活动已完成的持久化信号。

## 手动干预

### 查看进度

```bash
kmtf status
```

显示当前周期、下一个内核和每个内核的完成计数。完整输出格式请参见
[CLI 参考](CLI-Reference.md#kmtf-status)。

### 取消测试活动

```bash
kmtf cancel
```

删除 `state.json` 并运行 `systemctl disable kmtf-controller`。下次启动时，
systemd 单元不会触发。已存储在数据库中的结果会被保留。

### 重启测试活动

在测试活动进行中运行 `kmtf campaign --config ...` 会提示：

```
A campaign is already in progress (cycle 2).
Use 'kmtf status' to view progress.
Do you want to restart the campaign? [y/N]:
```

回答 `y` 删除旧状态并从周期 1 重新开始。
