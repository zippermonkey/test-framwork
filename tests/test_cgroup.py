"""Tests for cgroup v1/v2 management."""

from __future__ import annotations

import pytest

from kmtf.cgroup import _parse_memory_bytes, detect_version
from kmtf.types import CgroupError, CgroupVersion


class TestDetectVersion:
    """Test cgroup version detection."""

    def test_detect_returns_enum(self):
        """detect_version always returns a CgroupVersion enum member."""
        ver = detect_version()
        assert isinstance(ver, CgroupVersion)

    def test_detect_values(self):
        """Returned value must be one of the known enum members."""
        ver = detect_version()
        assert ver in (CgroupVersion.V1, CgroupVersion.V2, CgroupVersion.NONE)


class TestParseMemoryBytes:
    """Test human-readable memory string parsing."""

    def test_gigabytes(self):
        assert _parse_memory_bytes("4G") == 4 * 1024**3

    def test_megabytes(self):
        assert _parse_memory_bytes("512M") == 512 * 1024**2

    def test_kilobytes(self):
        assert _parse_memory_bytes("1024K") == 1024 * 1024

    def test_bare_bytes(self):
        assert _parse_memory_bytes("1073741824") == 1073741824

    def test_lowercase_suffix(self):
        assert _parse_memory_bytes("2g") == 2 * 1024**3

    def test_float_gigabytes(self):
        assert _parse_memory_bytes("1.5G") == int(1.5 * 1024**3)

    def test_empty_string_raises(self):
        with pytest.raises(CgroupError, match="empty"):
            _parse_memory_bytes("")

    def test_invalid_suffix_raises(self):
        with pytest.raises(CgroupError, match="invalid"):
            _parse_memory_bytes("5X")

    def test_non_numeric_raises(self):
        with pytest.raises(CgroupError, match="invalid"):
            _parse_memory_bytes("abcM")

    def test_whitespace_stripped(self):
        assert _parse_memory_bytes("  4G  ") == 4 * 1024**3
