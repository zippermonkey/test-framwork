from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class KMTFError(Exception):
    """Base exception for all KMTF errors."""
    pass


class SpecError(KMTFError):
    """Spec parsing/validation error."""
    pass


class ConfigError(KMTFError):
    """Configuration error."""
    pass


class StepError(KMTFError):
    """Step execution error."""
    pass


class CgroupError(KMTFError):
    """Cgroup operation error."""
    pass


class CampaignError(KMTFError):
    """Campaign fatal error."""
    pass


class StepType(Enum):
    PREPARE = "prepare"
    WARMUP = "warmup"
    WORKLOAD = "workload"
    TEARDOWN = "teardown"


class RunStatus(Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    TIMEOUT = "timeout"


class CgroupVersion(Enum):
    V1 = "v1"
    V2 = "v2"
    NONE = "none"


@dataclass
class ParamDef:
    """Spec params 中单个参数定义."""
    type: str
    default: object
    description: str = ""


@dataclass
class StepDef:
    """Spec 中单个 step 定义."""
    id: str
    run: str
    label: str = ""
    timeout: Optional[int] = None


@dataclass
class MetricDef:
    """Spec 中单个 metric 定义.

    解析方式二选一：
    - regex 方式: 提供 pattern（必填），parser 留空
    - parser 方式: 提供 parser 路径（必填），pattern 忽略
    同时指定两者 → SpecError
    """
    name: str
    step: str
    pattern: str = ""
    group: int = 1
    transform: Optional[str] = None
    unit: str = ""
    aggregation: str = "first"
    parser: Optional[str] = None


@dataclass
class CgroupDef:
    """Spec 中 cgroup 段."""
    memory_max: Optional[str] = None
    memory_high: Optional[str] = None


@dataclass
class Spec:
    """完整 workload spec."""
    name: str
    description: str
    version: int
    params: dict[str, ParamDef] = field(default_factory=dict)
    cgroup: Optional[CgroupDef] = None
    prepare: list[StepDef] = field(default_factory=list)
    run_steps: list[StepDef] = field(default_factory=list)
    iterations: int = 1
    warmup_iterations: int = 0
    metrics: list[MetricDef] = field(default_factory=list)
    teardown: list[StepDef] = field(default_factory=list)
    timeout: int = 600


@dataclass
class KernelConfig:
    """kernels.yaml 中单个内核.

    kernel_path 是 vmlinuz 的绝对路径，用于 grubby --set-default。
    """
    name: str
    label: str
    kernel_path: str


@dataclass
class CampaignConfig:
    """kernels.yaml 完整内容."""
    kernels: list[KernelConfig] = field(default_factory=list)
    order: list[str] = field(default_factory=list)
    cycles: int = 1


@dataclass
class StepResult:
    """单个 step 执行结果."""
    step_id: str
    label: str
    step_type: StepType
    exit_code: int
    duration_sec: float
    stdout_path: str
    stderr_path: str
    status: RunStatus
    error_message: str = ""


@dataclass
class IterationResult:
    """单次迭代结果."""
    index: int
    step_type: StepType
    steps: list[StepResult] = field(default_factory=list)
    duration_sec: float = 0.0
    metrics: dict[str, float | None | list[float]] = field(default_factory=dict)


@dataclass
class RunResult:
    """一次完整 run（一个 workload 在一个内核上）."""
    kernel: str
    kernel_label: str
    workload: str
    timestamp: str
    duration_sec: float
    status: RunStatus
    iterations: list[IterationResult] = field(default_factory=list)
    environment: dict[str, object] = field(default_factory=dict)
    params: dict[str, object] = field(default_factory=dict)
    error_message: str = ""


@dataclass
class WorkloadProgress:
    """某个 workload 在 campaign 中的执行进度."""
    workload_name: str = ""
    phase: str = ""  # "prepare" / "warmup" / "workload" / "teardown" / ""(未开始/已完成)
    step_index: int = 0  # 当前 phase 中的 step 序号（0-based）
    iteration_index: int = 0  # 当前 iteration 序号（0-based）


@dataclass
class CampaignState:
    """state.json 内容."""
    campaign_file: str
    cycle: int
    kernel_index: int
    completed_kernels: dict[str, int] = field(default_factory=dict)
    timestamp: str = ""
    retry_count: int = 0
    workload_progress: WorkloadProgress = field(default_factory=WorkloadProgress)
