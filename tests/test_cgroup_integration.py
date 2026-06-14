"""Integration tests for cgroup lifecycle (create/enter/leave/destroy) with mocked filesystem."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest import mock

import pytest

from kmtf import cgroup  # noqa: F401 — used via mock patching
from kmtf.cgroup import (
    _parse_memory_bytes,
    create,
    destroy,
    enter,
    leave,
)
from kmtf.types import CgroupDef, CgroupVersion


def _cgroup_patches(tmp_dir: str, version: str = "v2") -> dict[str, mock.MagicMock | object]:
    """Build a set of patches that redirect cgroup fs operations to a temp dir.

    Patches the path constants in kmtf.cgroup to point into *tmp_dir* and
    fakes *detect_version* to return the version dictated by *version*.
    """
    v2_base = Path(tmp_dir) / "cgroup_v2"
    v1_mem_base = Path(tmp_dir) / "cgroup_v1" / "memory"

    patches: dict[str, object] = {
        "_V2_BASE": str(v2_base),
        "_V1_MEMORY_BASE": str(v1_mem_base),
        "_V2_CGROUP_DIR": str(v2_base / "kmtf"),
        "_V1_CGROUP_DIR": str(v1_mem_base / "kmtf"),
    }

    # Pre-create the base directories so detect_version works
    if version == "v2":
        (v2_base / "kmtf").mkdir(parents=True, exist_ok=True)
        (v2_base / "cgroup.controllers").write_text("cpuset cpu memory")
    else:
        (v1_mem_base / "kmtf").mkdir(parents=True, exist_ok=True)
        (v1_mem_base / "cgroup.procs").write_text("")

    return {
        "dm": mock.patch.dict(cgroup.__dict__, patches),
        "detect": mock.patch("kmtf.cgroup.detect_version", return_value=CgroupVersion(version)),
    }


class TestCgroupLifecycle:
    """Tests for the cgroup create / enter / leave / destroy lifecycle."""

    def test_create_v2_directory(self):
        """create(cgroup_def) on v2 should create kmtf dir and write memory.max."""
        with tempfile.TemporaryDirectory() as tmp:
            patches = _cgroup_patches(tmp, "v2")
            with patches["dm"], patches["detect"]:
                ver = create(CgroupDef(memory_max="4G"))

                assert ver == CgroupVersion.V2

                # memory.max should have been written
                max_file = Path(tmp) / "cgroup_v2" / "kmtf" / "memory.max"
                assert max_file.read_text().strip() == str(4 * 1024**3)

    def test_create_v2_memory_high(self):
        """memory.high is only written on v2."""
        with tempfile.TemporaryDirectory() as tmp:
            patches = _cgroup_patches(tmp, "v2")
            with patches["dm"], patches["detect"]:
                ver = create(CgroupDef(memory_high="2G"))

                assert ver == CgroupVersion.V2

                high_file = Path(tmp) / "cgroup_v2" / "kmtf" / "memory.high"
                assert high_file.read_text().strip() == str(2 * 1024**3)

    def test_create_v1_writes_limit_in_bytes(self):
        """On v1, memory.max maps to memory.limit_in_bytes."""
        with tempfile.TemporaryDirectory() as tmp:
            patches = _cgroup_patches(tmp, "v1")
            with patches["dm"], patches["detect"]:
                ver = create(CgroupDef(memory_max="512M"))

                assert ver == CgroupVersion.V1

                limit_file = Path(tmp) / "cgroup_v1" / "memory" / "kmtf" / "memory.limit_in_bytes"
                assert limit_file.read_text().strip() == str(512 * 1024**2)

    def test_create_no_cgroup_def(self):
        """create with no cgroup_def still creates the directory."""
        with tempfile.TemporaryDirectory() as tmp:
            patches = _cgroup_patches(tmp, "v2")
            with patches["dm"], patches["detect"]:
                ver = create()

                assert ver == CgroupVersion.V2
                kmtf_dir = Path(tmp) / "cgroup_v2" / "kmtf"
                assert kmtf_dir.is_dir()

    def test_enter_leave_v2(self):
        """enter should write PID to cgroup.procs, leave to root cgroup.procs."""
        with tempfile.TemporaryDirectory() as tmp:
            patches = _cgroup_patches(tmp, "v2")
            with patches["dm"], patches["detect"]:
                create()
                my_pid = os.getpid()

                enter(CgroupVersion.V2)

                # Check PID was written to kmtf cgroup.procs
                procs_file = Path(tmp) / "cgroup_v2" / "kmtf" / "cgroup.procs"
                assert str(my_pid) in procs_file.read_text()

                leave(CgroupVersion.V2)

                # Check PID was written to root cgroup.procs
                root_procs = Path(tmp) / "cgroup_v2" / "cgroup.procs"
                assert str(my_pid) in root_procs.read_text()

    def test_destroy_v2(self):
        """destroy should remove the kmtf cgroup directory."""
        with tempfile.TemporaryDirectory() as tmp:
            patches = _cgroup_patches(tmp, "v2")
            with patches["dm"], patches["detect"]:
                create()
                kmtf_dir = Path(tmp) / "cgroup_v2" / "kmtf"
                assert kmtf_dir.is_dir()

                destroy(CgroupVersion.V2)

                assert not kmtf_dir.exists()

    def test_enter_leave_none_are_noop(self):
        """enter/leave with CgroupVersion.NONE should not raise or touch files."""
        # Should not raise
        enter(CgroupVersion.NONE)
        leave(CgroupVersion.NONE)

    def test_destroy_none_noop(self):
        """destroy with CgroupVersion.NONE is a no-op."""
        destroy(CgroupVersion.NONE)
