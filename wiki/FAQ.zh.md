# FAQ

## 1. "cgroup permission denied" — 我该怎么办？

此警告出现在 KMTF 无法在 `/sys/fs/cgroup/` 下创建 cgroup 目录时，
通常是因为你没有以 root 身份运行。KMTF 在 `cgroup.create()` 中捕获
`PermissionError`，设置 `CgroupVersion.NONE`，然后继续运行 — 你的基准测试在没有
资源隔离的情况下运行。修复方法：以 root 身份运行（`sudo kmtf run ...`）。如果你有意识地
不以 root 运行，此警告无害，可以忽略。参见[规格文件参考 — Cgroup](Spec-File-Reference.md#cgroup)。

## 2. "grub-set-default not found" — 如何修复？

`grub-set-default` 二进制文件不在你的 PATH 中。安装 grub：在 Fedora 上，`dnf install grub2-tools`；
在 Debian/Ubuntu 上，`apt install grub2-common`。这仅在测试活动模式
（`kmtf campaign`）中需要。`kmtf run` 命令从不调用 grub，不需要它。该错误
在 `campaign.grub_set_default()` 中当 `subprocess.run` 调用捕获到
`FileNotFoundError` 时作为 `CampaignError` 引发。参见[测试活动模式](Campaign-Mode.md)。

## 3. "kernel mismatch on boot" — 这是什么意思？

KMTF 期望启动到某个特定的内核，但运行中内核的 `uname -r` 不
包含 `kernels.yaml` 中预期的 `name` 字符串。这会触发重试：重试
计数器递增，再次设置 grub 默认项，然后机器重启。如果连续
两次发生（retry_count ≥ 2），引发 `CampaignError` 并且测试活动停止。常见原因：
`kernels.yaml` 中 `name` 字段的拼写错误、并发的 grub 配置更改，或者
在启动菜单中手动选择了不同的内核。根据 `uname -r` 的输出来验证你的
`kernels.yaml` 条目。参见[测试活动模式 — 内核验证](Campaign-Mode.md#kernel-verification)。

## 4. 如何添加新的基准测试？

创建一个新的 YAML 规格文件 — 无需代码更改。编写 `prepare` 步骤来设置
依赖项，定义 `run.steps` 加入你的基准测试命令，并添加 `metrics` 块
使用正则表达式模式提取你关心的数值。将文件放入你的 specs
目录（默认为 `./specs/`），然后使用 `kmtf run --spec specs/my-bench.yaml` 运行。
对于测试活动模式，`--specs-dir` 中的所有 `*.yaml` 文件会被自动加载。参见
[规格文件参考](Spec-File-Reference.md)。

## 5. 我可以在没有 root 权限的情况下运行 KMTF 吗？

可以，但仅限于 `kmtf run`。Cgroup 创建失败时会记录警告，运行继续
进行，只是没有资源隔离。测试活动模式（`kmtf campaign`）无条件需要 root，
因为它调用 `grub-set-default`、`reboot` 和 `systemctl enable`。`kmtf report`
和 `kmtf status` 命令不需要 root。参见[入门指南 — 前置条件](Getting-Started.md#prerequisites)。

## 6. 如何重置卡住的测试活动？

运行 `kmtf cancel`。这会删除 `/var/lib/kmtf/state.json` 并运行 `systemctl disable
kmtf-controller`，防止测试活动在下一次启动时恢复。如果状态
文件已经不存在，它会打印 "No active campaign to cancel."。要彻底重新开始，运行
`kmtf campaign --config kernels.yaml`。数据库中已有的结果会被保留。
参见[CLI 参考 — cancel](CLI-Reference.md#kmtf-cancel)。

## 7. "results.db can't be written" — 出了什么问题？

SQLite 数据库路径不存在或不可写。默认路径是
`/var/lib/kmtf/results.db`，需要 root 权限来创建目录。使用 `kmtf run` 的 `--result-dir`
写入到一个可写的位置（例如 `--result-dir ./results`），然后使用
`kmtf report` 的 `--db ./results/results.db`。store 模块调用 `os.makedirs()` 于
父目录，参数为 `exist_ok=True`，因此目录必须可由当前
用户创建。参见[CLI 参考 — run](CLI-Reference.md#kmtf-run) 和[入门指南 — 结果存放位置](Getting-Started.md#where-results-go)。

## 8. "metric not extracted" — 为什么我的指标丢失了？

KMTF 记录一条警告：`Metric '<name>': no matches for pattern '<pattern>' in <stdout_path>`。
这意味着 `re.findall()` 在该步骤的 stdout 日志上没有返回任何结果。检查：
- 正则表达式模式是否正确？对照 `results/<workload>/<timestamp>/logs/<step_id>.stdout`
  中的实际 stdout 输出测试它。
- 指标引用的 `step` id 是否正确？该步骤必须在 `run.steps` 中
  （不能在 prepare 或 teardown 中）。
- 捕获组编号是否正确？`group` 字段是 1 索引的。如果你的模式
  没有组（没有括号），则使用整个匹配，`group` 被忽略。
参见[规格文件参考 — 指标](Spec-File-Reference.md#metrics)。

## 9. 预热迭代和工作负载迭代有什么区别？

预热迭代执行完全相同的 `run.steps`，但使用 `StepType.WARMUP`。它们的
指标被提取并存储在 `IterationResult` 中用于记录保留，但它们被
**排除在所有报告和聚合之外**。`report.py` 中的 `_discover_workload_metrics()` 和
`_collect_run_metric_values()` 函数会跳过 `step_type == "warmup"` 的迭代。
类似地，`store.aggregate()` 过滤 `step_type != "workload"`。
预热迭代让系统在测量迭代开始之前达到稳定状态（缓存预热、
CPU 频率稳定）。参见
[规格文件参考 — Run 部分](Spec-File-Reference.md#run-部分)。

## 10. 聚合模式 "all" 返回什么？

一个 Python 浮点数列表 — 每个正则匹配值经过转换和可选变换后的结果。
与返回单个浮点数的 `first`、`mean`、`median` 或 `last` 不同，`all` 保留
每个匹配的值。例如，如果一个步骤输出 "hello kmtf world"，并且指标
模式是 `(\w+)` 且 `aggregation: all`，提取的值在浮点数转换失败后是
`[None, None, None]`，或者如果值是数字，例如 `[1.0, 2.0, 3.0]`。
该列表存储在 `IterationResult.metrics` 中，并序列化为 JSON 数组。
当报告消费 `all` 指标时，单个列表值按迭代收集，
然后通过 `_compute_stats()`（均值/标准差）进行聚合。参见
[规格文件参考 — 聚合模式](Spec-File-Reference.md#聚合模式)。
