"""Shared work-directory resolution usable before Qt is imported.

Keep this module limited to the standard library. ``directories.py`` and the
pre-Qt compatibility bootstrap both call :func:`resolve_work_path` so they
always agree on where ``configs/configs.json`` lives.
"""

from __future__ import annotations

import os
from pathlib import Path

LEGACY_WORK_LAYOUT_VERSION = "2.0.0.dev31546377"


def resolve_work_path(
    *,
    resource_path: Path,
    install_path: Path,
    user_work_path: Path,
    version: str,
) -> Path:
    override = os.environ.get("CW_WORK_PATH", "").strip()
    if override:
        return Path(override).expanduser().absolute()
    if version == LEGACY_WORK_LAYOUT_VERSION:
        return resource_path
    if (install_path / "PORTABLE").is_file():
        return install_path / "data"
    return user_work_path
