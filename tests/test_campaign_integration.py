"""Integration tests for campaign state machine with mocked system calls.

Tests the full run_campaign lifecycle: state init, kernel verification,
workload execution, completion detection, and reboot gating.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest import mock

import pytest

from kmtf.campaign import run_campaign
from kmtf.types import (
    CampaignConfig,
    CampaignError,
    CampaignState,
    CgroupVersion,
    IterationResult,
    KernelConfig,
    RunResult,
    RunStatus,
    Spec,
    StepResult,
    StepType,
    WorkloadProgress,
)


def _make_config(order: list[str], cycles: int = 1) -> CampaignConfig:
    return CampaignConfig(
        kernels=[
            KernelConfig(
                name=f"linux-{label}",
                label=label,
                kernel_path=f"/boot/vmlinuz-{label}",
            )
            for label in order
        ],
        order=order,
        cycles=cycles,
    )


def _make_spec(name: str) -> Spec:
    return Spec(
        name=name,
        description=f"Test workload {name}",
        version=1,
        iterations=2,
        warmup_iterations=1,
        timeout=60,
    )


# Shared boilerplate: mock all external side effects that require root or
# real hardware.  The caller can access returned mocks via the dict.
def _patch_campaign_side_effects() -> dict[str, mock.MagicMock]:
    """Return a dict of mock patchers keyed by short name.

    Callers should use this in a ``with mock.patch(...) as ...:`` block,
    or as a context manager::

        mocks = _patch_campaign_side_effects()
        with mocks["grub"], mocks["reboot"], mocks["sentinel"], mocks["subprocess"], \
             mocks["uname"], mocks["cgroup_create"], mocks["cgroup_enter"], \
             mocks["cgroup_leave"], mocks["cgroup_destroy"], \
             mocks["run_workload"], mocks["insert"]:
            ...
    """
    return {
        "grub": mock.patch("kmtf.campaign.grub_set_default"),
        "reboot": mock.patch("kmtf.campaign._reboot"),
        "sentinel": mock.patch("kmtf.campaign._write_sentinel"),
        "subprocess": mock.patch("kmtf.campaign.subprocess.run"),
        "uname": mock.patch("os.uname"),
        "cgroup_create": mock.patch("kmtf.campaign.cgroup.create", return_value=CgroupVersion.NONE),
        "cgroup_enter": mock.patch("kmtf.campaign.cgroup.enter"),
        "cgroup_leave": mock.patch("kmtf.campaign.cgroup.leave"),
        "cgroup_destroy": mock.patch("kmtf.campaign.cgroup.destroy"),
        "run_workload": mock.patch("kmtf.campaign.run_workload"),
        "insert": mock.patch("kmtf.campaign.insert"),
    }


class TestRunCampaignFullCycle:
    """Integration tests for run_campaign with mocked external dependencies.

    These tests mock grub, reboot, cgroup, runner, and store to verify
    the state machine logic without requiring real hardware operations.
    """

    @staticmethod
    def _mock_run_result(spec_name: str, kernel_label: str) -> RunResult:
        return RunResult(
            kernel=f"linux-{kernel_label}",
            kernel_label=kernel_label,
            workload=spec_name,
            timestamp="2026-06-13T00:00:00Z",
            duration_sec=10.0,
            status=RunStatus.COMPLETED,
            iterations=[
                IterationResult(
                    index=1,
                    step_type=StepType.WORKLOAD,
                    steps=[
                        StepResult(
                            step_id="step1",
                            label="test",
                            step_type=StepType.WORKLOAD,
                            exit_code=0,
                            duration_sec=5.0,
                            stdout_path="/tmp/out",
                            stderr_path="/tmp/err",
                            status=RunStatus.COMPLETED,
                        )
                    ],
                    duration_sec=5.0,
                    metrics={"ops": 100.0},
                )
            ],
        )

    def test_run_campaign_single_kernel_single_cycle(self):
        """A single-kernel, single-cycle campaign reboots first, then runs all workloads."""
        config = _make_config(["baseline"], cycles=1)
        specs = [_make_spec("w1"), _make_spec("w2")]

        target_kernel_name = config.kernels[0].name

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            result_base = os.path.join(tmpdir, "results")

            mocks = _patch_campaign_side_effects()
            with mocks["grub"] as mock_grub, \
                 mocks["reboot"] as mock_reboot, \
                 mocks["sentinel"] as mock_sentinel, \
                 mocks["subprocess"], \
                 mocks["uname"] as mock_uname, \
                 mocks["cgroup_create"], \
                 mocks["cgroup_enter"], \
                 mocks["cgroup_leave"], \
                 mocks["cgroup_destroy"], \
                 mocks["run_workload"] as mock_run_workload, \
                 mocks["insert"] as mock_insert:

                mock_uname.return_value = mock.Mock(
                    release=f"{target_kernel_name}-test"
                )

                # Boot 1: fresh campaign → grub + reboot, no workloads yet
                mock_reboot.side_effect = CampaignError("reboot called (mocked)")
                try:
                    run_campaign(config, specs, state_path=state_path, result_base=result_base)
                except CampaignError:
                    pass
                mock_grub.assert_called_once()
                mock_reboot.assert_called_once()
                mock_run_workload.assert_not_called()

                # Boot 2: state exists, kernel matches → workloads run → complete
                mock_reboot.side_effect = None
                def _create_result(spec, kernel_label, *args, **kwargs):
                    return self._mock_run_result(spec.name, kernel_label)
                mock_run_workload.side_effect = _create_result
                run_campaign(config, specs, state_path=state_path, result_base=result_base)
                assert mock_run_workload.call_count == 2
                assert mock_insert.call_count == 2
                mock_sentinel.assert_called_once()

    def test_run_campaign_completion_disables_systemd_unit(self):
        """After all kernels complete, systemctl disable should be called."""
        config = _make_config(["baseline"], cycles=1)
        specs = [_make_spec("w1")]

        target_kernel_name = config.kernels[0].name

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            result_base = os.path.join(tmpdir, "results")

            mocks = _patch_campaign_side_effects()
            with mocks["grub"], \
                 mocks["reboot"], \
                 mocks["sentinel"], \
                 mocks["subprocess"] as mock_subprocess, \
                 mocks["uname"] as mock_uname, \
                 mocks["cgroup_create"], \
                 mocks["cgroup_enter"], \
                 mocks["cgroup_leave"], \
                 mocks["cgroup_destroy"], \
                 mocks["run_workload"] as mock_run_workload, \
                 mocks["insert"]:

                mock_uname.return_value = mock.Mock(
                    release=f"{target_kernel_name}-test"
                )

                def _create_result(spec, kernel_label, *args, **kwargs):
                    return self._mock_run_result(spec.name, kernel_label)

                mock_run_workload.side_effect = _create_result

                run_campaign(config, specs, state_path=state_path, result_base=result_base)

                # systemctl disable should have been called
                mock_subprocess.assert_any_call(
                    ["systemctl", "disable", "kmtf-controller"],
                    check=True,
                    capture_output=True,
                    text=True,
                )

    def test_run_campaign_kernel_mismatch_triggers_retry(self):
        """Kernel mismatch should increment retry counter across boots.

        Boot 1 (fresh): init → grub + reboot immediately (retry_count=0).
        Boot 2: state exists, uname mismatch → retry_count=1 → grub + reboot.
        """
        config = _make_config(["a", "b"], cycles=1)
        specs = [_make_spec("w1")]

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            result_base = os.path.join(tmpdir, "results")

            mocks = _patch_campaign_side_effects()
            with mocks["grub"] as mock_grub, \
                 mocks["reboot"] as mock_reboot, \
                 mocks["sentinel"], \
                 mocks["subprocess"], \
                 mocks["uname"] as mock_uname, \
                 mocks["cgroup_create"], \
                 mocks["cgroup_enter"], \
                 mocks["cgroup_leave"], \
                 mocks["cgroup_destroy"], \
                 mocks["run_workload"] as mock_run_workload, \
                 mocks["insert"]:

                mock_uname.return_value = mock.Mock(
                    release="completely-different-kernel"
                )

                # Boot 1: fresh campaign → grub + reboot (retry_count=0)
                mock_reboot.side_effect = CampaignError("reboot called (mocked)")
                try:
                    run_campaign(config, specs, state_path=state_path, result_base=result_base)
                except CampaignError:
                    pass
                mock_grub.assert_called_once()

                # Boot 2: state exists, uname still mismatched → retry_count=1
                mock_grub.reset_mock()
                mock_reboot.side_effect = CampaignError("reboot called (mocked)")
                try:
                    run_campaign(config, specs, state_path=state_path, result_base=result_base)
                except CampaignError:
                    pass
                mock_grub.assert_called_once()
                mock_run_workload.assert_not_called()

                from kmtf.config import load_state
                saved_state = load_state(state_path)
                assert saved_state is not None
                assert saved_state.retry_count == 1

    def test_run_campaign_skips_workload_after_crash_recovery(self):
        """After crash during workload execution, resume should skip the completed workload.

        If a campaign crashes after workload "w1" completes but before "w2",
        re-running should skip "w1" and start from "w2".
        """
        config = _make_config(["baseline"], cycles=1)
        specs = [_make_spec("w1"), _make_spec("w2"), _make_spec("w3")]
        target_kernel_name = config.kernels[0].name
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            result_base = os.path.join(tmpdir, "results")
            # Pre-populate state indicating w1 is already completed
            from kmtf.config import save_state
            pre_state = CampaignState(
                campaign_file="test.yaml",
                cycle=1,
                kernel_index=0,
                completed_kernels={"baseline": 0},
                timestamp="2026-06-13T00:00:00Z",
                retry_count=0,
                workload_progress=WorkloadProgress(
                    workload_name="w1",
                    phase="",  # empty → completed
                ),
            )
            save_state(pre_state, state_path)

            mocks = _patch_campaign_side_effects()
            with mocks["grub"], \
                 mocks["reboot"], \
                 mocks["sentinel"], \
                 mocks["subprocess"], \
                 mocks["uname"] as mock_uname, \
                 mocks["cgroup_create"], \
                 mocks["cgroup_enter"], \
                 mocks["cgroup_leave"], \
                 mocks["cgroup_destroy"], \
                 mocks["run_workload"] as mock_run_workload, \
                 mocks["insert"]:

                mock_uname.return_value = mock.Mock(
                    release=f"{target_kernel_name}-test"
                )

                def _create_result(spec, kernel_label, *args, **kwargs):
                    return self._mock_run_result(spec.name, kernel_label)

                mock_run_workload.side_effect = _create_result

                run_campaign(config, specs, state_path=state_path, result_base=result_base)

                # w1 should be skipped, only w2 and w3 executed
                assert mock_run_workload.call_count == 2
                called_workloads = [
                    call_args[0][0].name
                    for call_args in mock_run_workload.call_args_list
                ]
                assert "w1" not in called_workloads
                assert "w2" in called_workloads
                assert "w3" in called_workloads

    def test_run_campaign_workload_failure_does_not_block(self):
        """A failing workload should not prevent subsequent workloads from running."""
        config = _make_config(["baseline"], cycles=1)
        specs = [_make_spec("w1"), _make_spec("w2")]

        target_kernel_name = config.kernels[0].name

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            result_base = os.path.join(tmpdir, "results")

            mocks = _patch_campaign_side_effects()
            with mocks["grub"], \
                 mocks["reboot"], \
                 mocks["sentinel"], \
                 mocks["subprocess"], \
                 mocks["uname"] as mock_uname, \
                 mocks["cgroup_create"], \
                 mocks["cgroup_enter"], \
                 mocks["cgroup_leave"], \
                 mocks["cgroup_destroy"], \
                 mocks["run_workload"] as mock_run_workload, \
                 mocks["insert"]:

                mock_uname.return_value = mock.Mock(
                    release=f"{target_kernel_name}-test"
                )

                # w1 fails, w2 succeeds
                call_count = [0]

                def _alternating_result(spec, kernel_label, *args, **kwargs):
                    call_count[0] += 1
                    if call_count[0] == 1:
                        raise RuntimeError("w1 crashed!")
                    return self._mock_run_result(spec.name, kernel_label)

                mock_run_workload.side_effect = _alternating_result

                run_campaign(config, specs, state_path=state_path, result_base=result_base)

                # Both workloads should have been attempted
                assert mock_run_workload.call_count == 2

    def test_run_campaign_already_complete_skips(self):
        """If campaign is already complete (state shows all kernels done), return early."""
        config = _make_config(["baseline"], cycles=1)
        specs = [_make_spec("w1")]

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            result_base = os.path.join(tmpdir, "results")

            # Pre-populate state: campaign already done
            from kmtf.config import save_state
            pre_state = CampaignState(
                campaign_file="test.yaml",
                cycle=1,
                kernel_index=0,
                completed_kernels={"baseline": 1},
                timestamp="2026-06-13T00:00:00Z",
                retry_count=0,
            )
            save_state(pre_state, state_path)

            mocks = _patch_campaign_side_effects()
            with mocks["grub"] as mock_grub, \
                 mocks["reboot"] as mock_reboot, \
                 mocks["sentinel"] as mock_sentinel, \
                 mocks["subprocess"], \
                 mocks["uname"], \
                 mocks["cgroup_create"], \
                 mocks["run_workload"] as mock_run_workload:

                run_campaign(config, specs, state_path=state_path, result_base=result_base)

                # No workload should be executed
                mock_run_workload.assert_not_called()
                mock_grub.assert_not_called()
                mock_reboot.assert_not_called()

                # Sentinel should have been written
                mock_sentinel.assert_called_once()
