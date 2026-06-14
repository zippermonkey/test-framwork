from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict

import yaml

from .types import CampaignConfig, CampaignState, ConfigError, KernelConfig, WorkloadProgress

logger = logging.getLogger(__name__)

DEFAULT_STATE_PATH = "/var/lib/kmtf/state.json"


def load_campaign(path: str) -> CampaignConfig:
    """Load and validate a campaign YAML configuration file.

    Raises ConfigError with a descriptive message on any validation failure.
    """
    try:
        with open(path, "r") as f:
            data = yaml.safe_load(f)
    except FileNotFoundError:
        raise ConfigError(f"Campaign config file not found: {path}")
    except yaml.YAMLError as e:
        raise ConfigError(f"Failed to parse YAML in {path}: {e}") from e

    if data is None:
        raise ConfigError(f"Campaign config file is empty: {path}")
    if not isinstance(data, dict):
        raise ConfigError(f"Campaign config must be a YAML mapping, got {type(data).__name__}")

    # Parse kernels
    raw_kernels = data.get("kernels")
    if raw_kernels is None:
        raise ConfigError("Missing required key 'kernels' in campaign config")
    if not isinstance(raw_kernels, list):
        raise ConfigError(f"'kernels' must be a list, got {type(raw_kernels).__name__}")
    if len(raw_kernels) == 0:
        raise ConfigError("'kernels' list must not be empty")

    kernels: list[KernelConfig] = []
    seen_labels: set[str] = set()
    for i, entry in enumerate(raw_kernels):
        if not isinstance(entry, dict):
            raise ConfigError(f"kernels[{i}] must be a mapping, got {type(entry).__name__}")
        name = entry.get("name")
        label = entry.get("label")
        kernel_path = entry.get("kernel_path")
        if not name or not isinstance(name, str):
            raise ConfigError(f"kernels[{i}]: 'name' is required and must be a non-empty string")
        if not label or not isinstance(label, str):
            raise ConfigError(f"kernels[{i}]: 'label' is required and must be a non-empty string")
        if not kernel_path or not isinstance(kernel_path, str):
            raise ConfigError(f"kernels[{i}]: 'kernel_path' is required and must be a string")
        if label in seen_labels:
            raise ConfigError(f"kernels[{i}]: duplicate label '{label}'")
        seen_labels.add(label)
        kernels.append(KernelConfig(name=name, label=label, kernel_path=kernel_path))

    # Parse campaign section
    campaign_raw = data.get("campaign")
    if campaign_raw is None:
        raise ConfigError("Missing required key 'campaign' in campaign config")
    if not isinstance(campaign_raw, dict):
        raise ConfigError(f"'campaign' must be a mapping, got {type(campaign_raw).__name__}")

    # order
    order = campaign_raw.get("order")
    if order is None:
        raise ConfigError("Missing required key 'campaign.order'")
    if not isinstance(order, list):
        raise ConfigError(f"'campaign.order' must be a list, got {type(order).__name__}")
    if len(order) == 0:
        raise ConfigError("'campaign.order' must not be empty")
    for i, label in enumerate(order):
        if not isinstance(label, str):
            raise ConfigError(f"campaign.order[{i}] must be a string, got {type(label).__name__}")
        if label not in seen_labels:
            raise ConfigError(f"campaign.order[{i}]: label '{label}' not found in kernels")

    # cycles
    cycles = campaign_raw.get("cycles")
    if cycles is None:
        raise ConfigError("Missing required key 'campaign.cycles'")
    if not isinstance(cycles, int) or isinstance(cycles, bool):
        raise ConfigError(f"'campaign.cycles' must be an integer, got {type(cycles).__name__}")
    if cycles < 1:
        raise ConfigError(f"'campaign.cycles' must be >= 1, got {cycles}")

    return CampaignConfig(kernels=kernels, order=order, cycles=cycles)


def load_state(path: str = DEFAULT_STATE_PATH) -> CampaignState | None:
    """Load campaign state from a JSON file.

    Returns None if the file does not exist. Handles older state files
    that may be missing the ``retry_count`` key.
    """
    try:
        with open(path, "r") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as e:
        raise ConfigError(f"Failed to parse state file {path}: {e}") from e

    if not isinstance(data, dict):
        raise ConfigError(f"State file {path} must contain a JSON object")

    # Handle older state files missing retry_count
    data.setdefault("retry_count", 0)

    # Handle older state files missing workload_progress
    wp_data = data.get("workload_progress", {})
    workload_progress = WorkloadProgress(
        workload_name=wp_data.get("workload_name", ""),
        phase=wp_data.get("phase", ""),
        step_index=wp_data.get("step_index", 0),
        iteration_index=wp_data.get("iteration_index", 0),
    )

    try:
        return CampaignState(
            campaign_file=data["campaign_file"],
            cycle=data["cycle"],
            kernel_index=data["kernel_index"],
            completed_kernels=data["completed_kernels"],
            timestamp=data["timestamp"],
            retry_count=data["retry_count"],
            workload_progress=workload_progress,
        )
    except KeyError as e:
        raise ConfigError(f"State file {path} is missing required key: {e}") from e
    except TypeError as e:
        raise ConfigError(f"State file {path} has invalid field types: {e}") from e


def save_state(state: CampaignState, path: str = DEFAULT_STATE_PATH) -> None:
    """Atomically persist campaign state to a JSON file.

    Creates parent directories if needed. Uses a temporary file +
    fsync + rename to ensure crash-safe writes.
    """
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    tmp_path = path + ".tmp"
    data = asdict(state)

    with open(tmp_path, "w") as f:
        json.dump(data, f, indent=2)
        f.flush()
        os.fsync(f.fileno())

    os.rename(tmp_path, path)
    logger.debug("Saved campaign state to %s", path)
