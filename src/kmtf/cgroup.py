"""Cgroup v1/v2 management for KMTF workload isolation."""

from __future__ import annotations

import logging
import os
import re

from .types import CgroupDef, CgroupError, CgroupVersion

logger = logging.getLogger(__name__)

# ---- filesystem paths ----

_V2_BASE = "/sys/fs/cgroup"
_V1_MEMORY_BASE = "/sys/fs/cgroup/memory"
_KMTF_CGROUP = "kmtf"

_V2_CGROUP_DIR = f"{_V2_BASE}/{_KMTF_CGROUP}"
_V1_CGROUP_DIR = f"{_V1_MEMORY_BASE}/{_KMTF_CGROUP}"


def detect_version() -> CgroupVersion:
    """Detect the active cgroup version on the system.

    Returns:
        ``CgroupVersion.V2`` when the unified (v2) hierarchy is detected,
        ``CgroupVersion.V1`` when the legacy memory controller is present,
        ``CgroupVersion.NONE`` when neither is available.
    """
    if os.path.exists(f"{_V2_BASE}/cgroup.controllers"):
        return CgroupVersion.V2
    if os.path.exists(_V1_MEMORY_BASE):
        return CgroupVersion.V1
    return CgroupVersion.NONE


# ---- memory value parsing ----

_MEMORY_SUFFIXES: dict[str, int] = {
    "G": 1024**3,
    "M": 1024**2,
    "K": 1024,
}


def _parse_memory_bytes(value: str) -> int:
    """Parse a human-readable memory size string into bytes.

    Supported formats: ``"4G"``, ``"512M"``, ``"1024"`` (bare bytes).

    Raises:
        CgroupError: If the value cannot be parsed.
    """
    value = value.strip()
    if not value:
        raise CgroupError("empty memory value")
    # Check for suffix
    suffix = value[-1].upper()
    if suffix in _MEMORY_SUFFIXES:
        try:
            number = float(value[:-1])
        except ValueError:
            raise CgroupError(f"invalid memory value: {value!r}") from None
        return int(number * _MEMORY_SUFFIXES[suffix])
    # Bare number
    try:
        return int(value)
    except ValueError:
        raise CgroupError(f"invalid memory value: {value!r}") from None


# ---- cgroup lifecycle ----

def create(cgroup_def: CgroupDef | None = None) -> CgroupVersion:
    """Create the KMTF cgroup and apply resource limits.

    Idempotent — directories are created with ``exist_ok=True``.
    Failures (permission denied, etc.) are logged as warnings and
    ``CgroupVersion.NONE`` is returned so callers treat cgroup ops as no-ops.

    Args:
        cgroup_def: Optional resource limits.  When ``None``, only the
            cgroup directory is created with no limits applied.

    Returns:
        The detected cgroup version (``CgroupVersion.NONE`` when cgroups
        are unavailable or inaccessible).
    """
    ver = detect_version()

    if ver == CgroupVersion.NONE:
        logger.warning("cgroup not available on this system")
        return CgroupVersion.NONE

    if ver == CgroupVersion.V2:
        cgroup_dir = _V2_CGROUP_DIR
    else:
        cgroup_dir = _V1_CGROUP_DIR

    try:
        os.makedirs(cgroup_dir, exist_ok=True)
    except OSError as exc:
        logger.warning(
            "cannot create cgroup directory %s (%s) — cgroup disabled",
            cgroup_dir,
            exc,
        )
        return CgroupVersion.NONE
    logger.debug("created cgroup directory %s (v%s)", cgroup_dir, ver.value)

    if cgroup_def is None:
        return ver

    if cgroup_def.memory_max is not None:
        limit_bytes = _parse_memory_bytes(cgroup_def.memory_max)
        try:
            if ver == CgroupVersion.V2:
                _write_file(f"{cgroup_dir}/memory.max", str(limit_bytes))
            else:
                _write_file(f"{cgroup_dir}/memory.limit_in_bytes", str(limit_bytes))
            logger.info(
                "cgroup memory limit set to %s (%d bytes)",
                cgroup_def.memory_max,
                limit_bytes,
            )
        except CgroupError as exc:
            logger.warning("failed to set memory limit: %s", exc)

    if cgroup_def.memory_high is not None:
        if ver == CgroupVersion.V2:
            try:
                high_bytes = _parse_memory_bytes(cgroup_def.memory_high)
                _write_file(f"{cgroup_dir}/memory.high", str(high_bytes))
                logger.info(
                    "cgroup memory high set to %s (%d bytes)",
                    cgroup_def.memory_high,
                    high_bytes,
                )
            except CgroupError as exc:
                logger.warning("failed to set memory high: %s", exc)
        else:
            logger.info("memory.high is not supported on cgroup v1 — ignored")

    return ver


def enter(ver: CgroupVersion) -> None:
    """Move the current process into the KMTF cgroup.

    Children of this process automatically inherit the cgroup.
    No-op when *ver* is ``CgroupVersion.NONE`` or the write fails.
    """
    if ver == CgroupVersion.NONE:
        return
    pid = os.getpid()
    procs_file = _procs_path(ver, kmtf=True)
    try:
        with open(procs_file, "w") as fh:
            fh.write(str(pid))
        logger.debug("pid %d entered cgroup via %s", pid, procs_file)
    except OSError as exc:
        logger.warning("cannot enter cgroup (pid %d via %s): %s", pid, procs_file, exc)


def leave(ver: CgroupVersion) -> None:
    """Move the current process back to the root cgroup.

    No-op when *ver* is ``CgroupVersion.NONE`` or the write fails.
    """
    if ver == CgroupVersion.NONE:
        return
    pid = os.getpid()
    procs_file = _procs_path(ver, kmtf=False)
    try:
        with open(procs_file, "w") as fh:
            fh.write(str(pid))
        logger.debug("pid %d left cgroup via %s", pid, procs_file)
    except OSError as exc:
        logger.warning("cannot leave cgroup (pid %d via %s): %s", pid, procs_file, exc)


def destroy(ver: CgroupVersion) -> None:
    """Remove the KMTF cgroup directory.

    If the directory is not empty (e.g. child processes still running)
    the error is logged as a warning and ignored.
    """
    if ver == CgroupVersion.NONE:
        return
    cgroup_dir = _V2_CGROUP_DIR if ver == CgroupVersion.V2 else _V1_CGROUP_DIR
    try:
        os.rmdir(cgroup_dir)
        logger.debug("removed cgroup directory %s", cgroup_dir)
    except FileNotFoundError:
        logger.debug("cgroup directory %s already removed", cgroup_dir)
    except OSError:
        logger.warning("could not remove cgroup directory %s (not empty?)", cgroup_dir)


# ---- internal helpers ----

def _procs_path(ver: CgroupVersion, *, kmtf: bool) -> str:
    """Return the ``cgroup.procs`` path for the given version and scope."""
    if ver == CgroupVersion.V2:
        base = f"{_V2_BASE}/{_KMTF_CGROUP}" if kmtf else _V2_BASE
    else:
        base = f"{_V1_MEMORY_BASE}/{_KMTF_CGROUP}" if kmtf else _V1_MEMORY_BASE
    return f"{base}/cgroup.procs"


def _write_file(path: str, content: str) -> None:
    """Write *content* to *path*, raising CgroupError on failure."""
    try:
        with open(path, "w") as fh:
            fh.write(content)
    except OSError as exc:
        raise CgroupError(f"failed to write {path}: {exc}") from exc
