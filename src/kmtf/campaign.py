"""Campaign state machine and grub operations for KMTF.

Manages the lifecycle of a multi-kernel benchmarking campaign:
- grub operations for kernel switching
- systemd unit installation for boot-triggered execution
- campaign state machine coordinating kernel reboots and workload runs
"""

from __future__ import annotations

import logging
import os
import subprocess
from datetime import datetime, timezone

from . import cgroup
from .config import load_state, save_state
from .runner import run_workload
from .store import insert
from .types import CampaignConfig, CampaignError, CampaignState, CgroupVersion, Spec, WorkloadProgress

logger = logging.getLogger(__name__)

SENTINEL_PATH = "/var/lib/kmtf/campaign_complete"
SYSTEMD_UNIT_PATH = "/etc/systemd/system/kmtf-controller.service"

SYSTEMD_UNIT_TEMPLATE = """[Unit]
Description=KMTF Controller — kernel benchmark runner
After=multi-user.target

[Service]
Type=oneshot
ExecStart={exec_path} campaign --config {config_path} --specs-dir {specs_dir}
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
"""


def grub_set_default(kernel_path: str) -> None:
    """Set the default boot kernel via grubby --set-default.

    Args:
        kernel_path: Absolute path to kernel image (e.g. /boot/vmlinuz-...).

    Raises:
        CampaignError: If grubby is not found or fails.
    """
    try:
        result = subprocess.run(
            ["grubby", "--set-default", kernel_path],
            check=True,
            capture_output=True,
            text=True,
        )
        logger.info("grubby --set-default %r", kernel_path)
        return
    except FileNotFoundError:
        raise CampaignError(
            "grubby not found on PATH — is grubby installed?"
        )
    except subprocess.CalledProcessError as exc:
        raise CampaignError(
            f"grubby --set-default failed: {exc.stderr.strip()}"
        ) from exc


def _reboot() -> None:
    """Reboot the system immediately.

    This is a terminal operation — the process will not return.
    """
    logger.info("Rebooting system...")
    subprocess.run(["reboot"], check=False)
    # reboot sends SIGTERM; if we get here something went wrong
    raise CampaignError("reboot command returned — system was not rebooted")


def install_systemd_unit(
    exec_path: str = "/usr/local/bin/kmtf",
    config_path: str = "/etc/kmtf/kernels.yaml",
    specs_dir: str = "/etc/kmtf/specs",
    unit_path: str = SYSTEMD_UNIT_PATH,
) -> None:
    """Install the kmtf-controller systemd oneshot unit and enable it.

    Creates the unit file, reloads systemd, and enables the service so it
    starts on every boot and triggers the campaign state machine.

    Args:
        exec_path: Path to the kmtf CLI binary.
        config_path: Path to kernels.yaml campaign configuration.
        specs_dir: Directory containing workload spec YAML files.
        unit_path: Destination path for the systemd unit file.

    Raises:
        CampaignError: If systemctl commands fail.
    """
    unit_content = SYSTEMD_UNIT_TEMPLATE.format(
        exec_path=exec_path,
        config_path=config_path,
        specs_dir=specs_dir,
    )

    os.makedirs(os.path.dirname(unit_path), exist_ok=True)
    with open(unit_path, "w") as f:
        f.write(unit_content)
    logger.info("Wrote systemd unit to %s", unit_path)

    try:
        subprocess.run(
            ["systemctl", "daemon-reload"],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise CampaignError(
            f"systemctl daemon-reload failed: {exc.stderr.strip()}"
        ) from exc

    try:
        subprocess.run(
            ["systemctl", "enable", "kmtf-controller"],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise CampaignError(
            f"systemctl enable kmtf-controller failed: {exc.stderr.strip()}"
        ) from exc

    logger.info("kmtf-controller systemd unit installed and enabled")


def _all_kernels_complete(
    state: CampaignState, config: CampaignConfig
) -> bool:
    """Check if every kernel in the campaign order has met its cycle target."""
    return all(
        state.completed_kernels.get(label, 0) >= config.cycles
        for label in config.order
    )


def _write_sentinel() -> None:
    """Write the campaign_complete sentinel file."""
    os.makedirs(os.path.dirname(SENTINEL_PATH), exist_ok=True)
    with open(SENTINEL_PATH, "w") as f:
        f.write(datetime.now(timezone.utc).isoformat())
    logger.info("Campaign complete sentinel written to %s", SENTINEL_PATH)


def _find_kernel(label: str, config: CampaignConfig) -> object:
    """Find a KernelConfig by label."""
    for k in config.kernels:
        if k.label == label:
            return k
    raise CampaignError(
        f"Kernel label {label!r} not found in campaign config kernels"
    )


def run_campaign(
    config: CampaignConfig,
    specs: list[Spec],
    state_path: str = "/var/lib/kmtf/state.json",
    result_base: str = "/var/lib/kmtf/results",
) -> None:
    """Run one iteration of the campaign state machine.

    Designed to be called once per boot by the kmtf-controller systemd unit.
    On each invocation it:
    1. Loads or initializes campaign state
    2. Validates the running kernel matches the target
    3. Executes all workloads against the current kernel
    4. Updates state and either reboots into the next kernel or signals completion

    Args:
        config: Parsed campaign configuration (kernels, order, cycles).
        specs: List of parsed workload Spec objects to run on each kernel.
        state_path: Path to the JSON state file for persistence across reboots.
        result_base: Base directory for per-run result artifacts.

    Raises:
        CampaignError: On fatal errors (grub failure, kernel mismatch after retry).
    """
    # --- Load or initialize state ---
    state = load_state(state_path)
    if state is None:
        logger.info("No existing state — initializing new campaign")
        # Force a cold reboot to the first kernel so the environment
        # is clean before any test runs, regardless of what is currently booted.
        first_label = config.order[0]
        first_kernel = _find_kernel(first_label, config)
        logger.info(
            "Setting up clean boot into kernel %r (%s)",
            first_label,
            first_kernel.kernel_path,
        )
        state = CampaignState(
            campaign_file="",
            cycle=1,
            kernel_index=0,
            completed_kernels={k: 0 for k in config.order},
            timestamp=datetime.now(timezone.utc).isoformat(),
            retry_count=0,
        )
        grub_set_default(first_kernel.kernel_path)
        save_state(state, state_path)
        _reboot()
        # unreachable

    logger.info(
        "Campaign state: cycle=%d, kernel_index=%d, completed=%s",
        state.cycle,
        state.kernel_index,
        state.completed_kernels,
    )

    # --- Check if campaign already finished ---
    if _all_kernels_complete(state, config):
        _write_sentinel()
        logger.info("Campaign complete!")
        return

    # --- Identify current target kernel ---
    if state.kernel_index >= len(config.order):
        raise CampaignError(
            f"kernel_index {state.kernel_index} out of range "
            f"(order has {len(config.order)} entries)"
        )

    kernel_label = config.order[state.kernel_index]
    target_kernel = _find_kernel(kernel_label, config)

    # --- Validate running kernel ---
    current_release = os.uname().release
    if target_kernel.name not in current_release:
        state.retry_count += 1
        if state.retry_count >= 2:
            raise CampaignError(
                f"Kernel mismatch after retry: expected "
                f"{target_kernel.name!r}, got {current_release!r}"
            )
        logger.error(
            "Kernel mismatch (retry %d/2): expected %r, got %r",
            state.retry_count,
            target_kernel.name,
            current_release,
        )
        grub_set_default(target_kernel.kernel_path)
        save_state(state, state_path)
        _reboot()
        # unreachable — _reboot() raises if it returns
    else:
        state.retry_count = 0
        logger.info(
            "Kernel verified: %r matches running kernel %r",
            target_kernel.name,
            current_release,
        )

    # --- Execute all workloads on this kernel ---
    # Build a set of already-completed workload names for O(1) lookup.
    # A workload is considered completed when its progress phase is empty ("").
    completed_workloads: set[str] = set()
    if (
        state.workload_progress.workload_name
        and state.workload_progress.phase == ""
    ):
        # The workload recorded in progress has finished; mark everything up to
        # and including it as completed so recovery skips them correctly.
        for s in specs:
            completed_workloads.add(s.name)
            if s.name == state.workload_progress.workload_name:
                break

    for spec_idx, spec in enumerate(specs):

        # Skip already-completed workloads (recovery after reboot)
        if spec.name in completed_workloads:
            logger.info("Workload %r already completed, skipping", spec.name)
            continue

        # Update progress: starting this workload
        state.workload_progress = WorkloadProgress(
            workload_name=spec.name,
            phase="prepare",
            step_index=0,
            iteration_index=0,
        )
        save_state(state, state_path)

        cgroup_ver = CgroupVersion.NONE

        try:
            cgroup_ver = cgroup.create(spec.cgroup)
            cgroup.enter(cgroup_ver)
            result = run_workload(
                spec, kernel_label, result_base,
                cgroup_ver=cgroup_ver,
                state=state,
                state_path=state_path,
            )
        except Exception:
            logger.exception(
                "Workload %r failed on kernel %r", spec.name, kernel_label
            )
        else:
            try:
                insert(result, disk_dir=result_base)
            except Exception:
                logger.exception(
                    "Failed to store result for workload %r on kernel %r",
                    spec.name,
                    kernel_label,
                )
        finally:
            try:
                cgroup.leave(cgroup_ver)
            except Exception:
                logger.warning(
                    "Failed to leave cgroup for workload %r", spec.name,
                    exc_info=True,
                )
            try:
                cgroup.destroy(cgroup_ver)
            except Exception:
                logger.warning(
                    "Failed to destroy cgroup for workload %r", spec.name,
                    exc_info=True,
                )

        # Mark workload as completed in progress
        state.workload_progress = WorkloadProgress(
            workload_name=spec.name,
            phase="",  # empty means completed
        )
        save_state(state, state_path)

    # --- Advance campaign state ---
    state.completed_kernels[kernel_label] = (
        state.completed_kernels.get(kernel_label, 0) + 1
    )
    state.kernel_index = (state.kernel_index + 1) % len(config.order)
    if state.kernel_index == 0:
        state.cycle += 1
    state.timestamp = datetime.now(timezone.utc).isoformat()

    save_state(state, state_path)

    # --- Check completion after this kernel's work ---
    if _all_kernels_complete(state, config):
        _write_sentinel()
        try:
            subprocess.run(
                ["systemctl", "disable", "kmtf-controller"],
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError:
            logger.warning("Failed to disable kmtf-controller service")
        logger.info("Campaign complete!")
        return

    # Reset workload progress so the next kernel doesn't skip everything
    state.workload_progress = WorkloadProgress()
    save_state(state, state_path)
    # --- Switch to next kernel and reboot ---
    next_label = config.order[state.kernel_index]
    next_kernel = _find_kernel(next_label, config)
    logger.info(
        "Switching to next kernel: %r (%s)",
        next_label,
        next_kernel.kernel_path,
    )
    grub_set_default(next_kernel.kernel_path)
    _reboot()
