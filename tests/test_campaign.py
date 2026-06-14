"""Tests for campaign state machine and grub operations."""

from __future__ import annotations

import pytest

from kmtf.campaign import _all_kernels_complete
from kmtf.types import CampaignConfig, CampaignState, KernelConfig


def _make_config(order: list[str], cycles: int = 1) -> CampaignConfig:
    return CampaignConfig(
        kernels=[
            KernelConfig(name=f"linux-{label}", label=label, kernel_path=f"/boot/vmlinuz-{label}")
            for label in order
        ],
        order=order,
        cycles=cycles,
    )


class TestAllKernelsComplete:
    """Test _all_kernels_complete helper."""

    def test_all_complete(self):
        config = _make_config(["a", "b"], cycles=2)
        state = CampaignState(
            campaign_file="test",
            cycle=2,
            kernel_index=0,
            completed_kernels={"a": 2, "b": 2},
        )
        assert _all_kernels_complete(state, config) is True

    def test_not_all_complete(self):
        config = _make_config(["a", "b"], cycles=2)
        state = CampaignState(
            campaign_file="test",
            cycle=1,
            kernel_index=1,
            completed_kernels={"a": 1, "b": 0},
        )
        assert _all_kernels_complete(state, config) is False

    def test_partial_complete(self):
        config = _make_config(["a", "b"], cycles=3)
        state = CampaignState(
            campaign_file="test",
            cycle=2,
            kernel_index=1,
            completed_kernels={"a": 3, "b": 2},
        )
        assert _all_kernels_complete(state, config) is False

    def test_single_kernel_complete(self):
        config = _make_config(["baseline"], cycles=1)
        state = CampaignState(
            campaign_file="test",
            cycle=1,
            kernel_index=0,
            completed_kernels={"baseline": 1},
        )
        assert _all_kernels_complete(state, config) is True


class TestWorkloadProgress:
    """Test WorkloadProgress serialization round-trip via CampaignState."""

    def test_progress_in_state_roundtrip(self):
        from kmtf.config import save_state, load_state
        from kmtf.types import WorkloadProgress
        import tempfile
        import os

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "state.json")
            state = CampaignState(
                campaign_file="test.yaml",
                cycle=1,
                kernel_index=2,
                completed_kernels={"a": 1, "b": 1},
                timestamp="2026-01-01T00:00:00Z",
                retry_count=0,
                workload_progress=WorkloadProgress(
                    workload_name="leveldb",
                    phase="workload",
                    step_index=1,
                    iteration_index=2,
                ),
            )
            save_state(state, path)
            loaded = load_state(path)
            assert loaded is not None
            assert loaded.workload_progress.workload_name == "leveldb"
            assert loaded.workload_progress.phase == "workload"
            assert loaded.workload_progress.step_index == 1
            assert loaded.workload_progress.iteration_index == 2

    def test_old_state_without_progress(self):
        from kmtf.config import load_state
        import tempfile
        import json
        import os

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "state_old.json")
            # Write an old-format state file without workload_progress
            old_data = {
                "campaign_file": "test.yaml",
                "cycle": 1,
                "kernel_index": 0,
                "completed_kernels": {"a": 1},
                "timestamp": "2026-01-01T00:00:00Z",
                "retry_count": 0,
            }
            with open(path, "w") as f:
                json.dump(old_data, f)

            loaded = load_state(path)
            assert loaded is not None
            assert loaded.workload_progress.workload_name == ""
            assert loaded.workload_progress.phase == ""
