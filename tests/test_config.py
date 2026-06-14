"""Tests for kmtf.config module."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

import pytest
import yaml

from kmtf.config import DEFAULT_STATE_PATH, load_campaign, load_state, save_state
from kmtf.types import CampaignConfig, CampaignState, ConfigError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _yaml_temp(content: object) -> str:
    """Write a dict to a YAML temp file and return its path."""
    fd, path = tempfile.mkstemp(suffix=".yaml")
    with os.fdopen(fd, "w") as f:
        yaml.dump(content, f)
    return path


def _json_temp(content: object) -> str:
    """Write a dict to a JSON temp file and return its path."""
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(content, f)
    return path


def _make_campaign_data(
    *,
    kernels: list[dict] | None = None,
    order: list[str] | None = None,
    cycles: int = 3,
) -> dict:
    return {
        "kernels": kernels if kernels is not None else [
            {"name": "linux-6.6.0", "label": "baseline", "kernel_path": "/boot/vmlinuz-6.6.0"},
            {"name": "linux-6.8.0", "label": "new-kernel", "kernel_path": "/boot/vmlinuz-6.8.0"},
        ],
        "campaign": {
            "order": order if order is not None else ["baseline", "new-kernel"],
            "cycles": cycles,
        },
    }

# ---------------------------------------------------------------------------
# load_campaign tests
# ---------------------------------------------------------------------------


class TestLoadCampaign:
    """Tests for load_campaign()."""

    def test_load_valid_campaign(self) -> None:
        """Valid kernels.yaml with 2 kernels, explicit order, cycles=3."""
        data = _make_campaign_data()
        path = _yaml_temp(data)
        try:
            cfg = load_campaign(path)
            assert isinstance(cfg, CampaignConfig)
            assert len(cfg.kernels) == 2
            assert cfg.kernels[0].name == "linux-6.6.0"
            assert cfg.kernels[0].label == "baseline"
            assert cfg.kernels[0].kernel_path == "/boot/vmlinuz-6.6.0"
            assert cfg.kernels[1].label == "new-kernel"
            assert cfg.order == ["baseline", "new-kernel"]
            assert cfg.cycles == 3
        finally:
            os.unlink(path)

    def test_load_missing_kernels_key(self) -> None:
        """Raises ConfigError when 'kernels' key is absent."""
        data = {"campaign": {"order": ["a"], "cycles": 1}}
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="kernels"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_empty_kernels(self) -> None:
        """Empty kernels list raises ConfigError."""
        data = _make_campaign_data(kernels=[])
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match=r"kernels.*empty"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_missing_kernel_name(self) -> None:
        """Raises ConfigError when a kernel entry is missing 'name'."""
        data = _make_campaign_data(
            kernels=[{"label": "baseline", "kernel_path": "/boot/vmlinuz"}],
        )
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="name"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_missing_kernel_label(self) -> None:
        """Raises ConfigError when a kernel entry is missing 'label'."""
        data = _make_campaign_data(
            kernels=[{"name": "linux-6.6.0", "kernel_path": "/boot/vmlinuz"}],
        )
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="label"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_missing_kernel_path(self) -> None:
        """Raises ConfigError when a kernel entry is missing 'kernel_path'."""
        data = _make_campaign_data(
            kernels=[{"name": "linux-6.6.0", "label": "baseline"}],
        )
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="kernel_path"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_duplicate_labels(self) -> None:
        """Raises ConfigError when two kernels share the same label."""
        data = _make_campaign_data(
            kernels=[
                {"name": "linux-6.6.0", "label": "baseline", "kernel_path": "/boot/vmlinuz-6.6.0"},
                {"name": "linux-6.8.0", "label": "baseline", "kernel_path": "/boot/vmlinuz-6.8.0"},
            ],
        )
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="duplicate"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_order_references_missing_label(self) -> None:
        """Raises ConfigError when campaign.order references a label not in kernels."""
        data = _make_campaign_data(order=["baseline", "nonexistent"])
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="nonexistent"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_cycles_less_than_1(self) -> None:
        """Raises ConfigError when campaign.cycles < 1."""
        data = _make_campaign_data(cycles=0)
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="cycles"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_cycles_not_int(self) -> None:
        """Raises ConfigError when campaign.cycles is not an integer."""
        data = _make_campaign_data(cycles="three")
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="cycles"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_cycles_is_bool(self) -> None:
        """Raises ConfigError when campaign.cycles is a bool (True/False)."""
        data = _make_campaign_data(cycles=True)
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="cycles"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_cycles_as_float(self) -> None:
        """Float cycles should raise ConfigError (not an int)."""
        data = _make_campaign_data(cycles=3.5)
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="cycles"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_file_not_found(self) -> None:
        """Raises ConfigError when the config file does not exist."""
        with pytest.raises(ConfigError, match="not found"):
            load_campaign("/nonexistent/path/campaign.yaml")

    def test_load_empty_file(self) -> None:
        """Raises ConfigError when the config file is empty."""
        path = _yaml_temp(None)
        try:
            with pytest.raises(ConfigError, match="empty"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_yaml_syntax_error(self) -> None:
        """Raises ConfigError on malformed YAML."""
        fd, path = tempfile.mkstemp(suffix=".yaml")
        with os.fdopen(fd, "w") as f:
            f.write("kernels: [this is broken\n")
        try:
            with pytest.raises(ConfigError, match="YAML"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_missing_campaign_key(self) -> None:
        """Raises ConfigError when 'campaign' key is absent."""
        data = {
            "kernels": [
                {"name": "linux-6.6.0", "label": "baseline", "kernel_path": "/boot/vmlinuz"},
            ],
        }
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="campaign"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_missing_campaign_order(self) -> None:
        """Raises ConfigError when 'campaign.order' is absent."""
        data = {
            "kernels": [
                {"name": "linux-6.6.0", "label": "baseline", "kernel_path": "/boot/vmlinuz"},
            ],
            "campaign": {"cycles": 1},
        }
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="order"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_empty_order(self) -> None:
        """Raises ConfigError when campaign.order is an empty list."""
        data = _make_campaign_data(order=[], cycles=1)
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match=r"order.*empty"):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_kernel_entry_not_dict(self) -> None:
        """Raises ConfigError when a kernel entry is not a mapping."""
        data = _make_campaign_data(kernels=["not-a-dict"])
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match=re.escape("must be a mapping")):
                load_campaign(path)
        finally:
            os.unlink(path)

    def test_load_kernel_name_not_string(self) -> None:
        """Raises ConfigError when 'name' is not a string (empty)."""
        data = _make_campaign_data(
            kernels=[{"name": "", "label": "baseline", "kernel_path": "/boot/vmlinuz"}],
        )
        path = _yaml_temp(data)
        try:
            with pytest.raises(ConfigError, match="name"):
                load_campaign(path)
        finally:
            os.unlink(path)


# ---------------------------------------------------------------------------
# load_state / save_state tests
# ---------------------------------------------------------------------------


class TestLoadSaveState:
    """Tests for load_state() and save_state()."""

    def _make_state(self, **overrides) -> CampaignState:
        """Build a CampaignState with sensible defaults."""
        defaults = {
            "campaign_file": "/tmp/campaign.yaml",
            "cycle": 1,
            "kernel_index": 0,
            "completed_kernels": {"baseline": 0, "new-kernel": 0},
            "timestamp": "2026-06-13T12:00:00",
            "retry_count": 0,
        }
        defaults.update(overrides)
        return CampaignState(**defaults)

    def test_save_and_load_state(self) -> None:
        """Save a CampaignState, load it back, and verify all fields match."""
        state = self._make_state(
            cycle=2,
            kernel_index=1,
            completed_kernels={"baseline": 1, "new-kernel": 0},
            retry_count=1,
        )
        path = _json_temp({})  # placeholder that we'll overwrite
        os.unlink(path)
        try:
            save_state(state, path)
            loaded = load_state(path)
            assert loaded is not None
            assert loaded.campaign_file == state.campaign_file
            assert loaded.cycle == state.cycle
            assert loaded.kernel_index == state.kernel_index
            assert loaded.completed_kernels == state.completed_kernels
            assert loaded.timestamp == state.timestamp
            assert loaded.retry_count == state.retry_count
        finally:
            if os.path.isfile(path):
                os.unlink(path)

    def test_load_state_file_not_found(self) -> None:
        """Returns None when the state file does not exist."""
        result = load_state("/nonexistent/path/state.json")
        assert result is None

    def test_save_state_atomic(self) -> None:
        """Verify no .tmp file remains after save — only the final file exists."""
        state = self._make_state()
        tmp_dir = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp_dir, "state.json")
            save_state(state, path)
            # The final file must exist
            assert os.path.isfile(path)
            # No .tmp file should remain
            tmp_path = path + ".tmp"
            assert not os.path.isfile(tmp_path), f"Temporary file {tmp_path} should have been removed"
            # Verify the saved file content is correct
            with open(path) as f:
                saved = json.load(f)
            assert saved["cycle"] == 1
            assert saved["retry_count"] == 0
        finally:
            for f in Path(tmp_dir).iterdir():
                os.unlink(f)
            os.rmdir(tmp_dir)

    def test_save_state_creates_parent_dirs(self) -> None:
        """save_state creates missing parent directories."""
        state = self._make_state()
        tmp_dir = tempfile.mkdtemp()
        try:
            nested = os.path.join(tmp_dir, "a", "b", "state.json")
            save_state(state, nested)
            assert os.path.isfile(nested)
            with open(nested) as f:
                saved = json.load(f)
            assert saved["campaign_file"] == state.campaign_file
        finally:
            import shutil
            shutil.rmtree(tmp_dir)

    def test_load_state_old_format_missing_retry_count(self) -> None:
        """JSON missing 'retry_count' key defaults to 0 (backward compat)."""
        old_state = {
            "campaign_file": "/tmp/campaign.yaml",
            "cycle": 1,
            "kernel_index": 0,
            "completed_kernels": {"baseline": 0},
            "timestamp": "2026-06-13T12:00:00",
            # retry_count intentionally omitted
        }
        path = _json_temp(old_state)
        try:
            loaded = load_state(path)
            assert loaded is not None
            assert loaded.retry_count == 0
            assert loaded.campaign_file == "/tmp/campaign.yaml"
            assert loaded.cycle == 1
        finally:
            os.unlink(path)

    def test_load_state_corrupt_json(self) -> None:
        """Raises ConfigError on corrupt JSON."""
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as f:
            f.write("{not valid json")
        try:
            with pytest.raises(ConfigError, match="state"):
                load_state(path)
        finally:
            os.unlink(path)

    def test_load_state_not_a_dict(self) -> None:
        """Raises ConfigError when the state file is not a JSON object."""
        path = _json_temp([1, 2, 3])
        try:
            with pytest.raises(ConfigError, match="object"):
                load_state(path)
        finally:
            os.unlink(path)

    def test_load_state_missing_required_key(self) -> None:
        """Raises ConfigError when a required key other than retry_count is absent."""
        data = {
            "campaign_file": "/tmp/campaign.yaml",
            "cycle": 1,
            # kernel_index missing
            "completed_kernels": {},
            "timestamp": "now",
            "retry_count": 0,
        }
        path = _json_temp(data)
        try:
            with pytest.raises(ConfigError, match="kernel_index"):
                load_state(path)
        finally:
            os.unlink(path)

    def test_default_state_path(self) -> None:
        """DEFAULT_STATE_PATH is the expected path."""
        assert DEFAULT_STATE_PATH == "/var/lib/kmtf/state.json"
