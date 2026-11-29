"""
File: canonical_paths.py
Project: Advanced Binance Spot USDT Signal Scanner V4
Version: 1.0.0

Purpose:
- Provide one canonical path source for History and Analytics.
- Keep root-level defaults compatible with the existing project.
- Support environment-variable overrides.
- Resolve relative paths against the project root.
- Prevent History and Analytics from sharing the same file.
- Never move, overwrite, or delete existing data.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


PROJECT_ROOT = Path(__file__).resolve().parent

DEFAULT_HISTORY_FILENAME = "signal_history.json"
DEFAULT_ANALYTICS_FILENAME = "signal_analytics.json"


class CanonicalPathError(ValueError):
    """Raised when canonical data paths are invalid."""


def _read_environment_path(
    variable_name: str,
    default: str,
) -> str:
    value = os.getenv(variable_name)

    if value is None or not value.strip():
        return default

    return value.strip()


def resolve_project_path(
    value: str | Path,
    project_root: Optional[Path] = None,
) -> Path:
    """
    Resolve a configured path without creating or modifying files.

    Relative paths are resolved against the project root.
    Absolute paths remain absolute.
    """

    if isinstance(value, Path):
        raw_path = value
    elif isinstance(value, str) and value.strip():
        raw_path = Path(value.strip())
    else:
        raise CanonicalPathError(
            "A non-empty filesystem path is required."
        )

    root = (
        Path(project_root).expanduser().resolve()
        if project_root is not None
        else PROJECT_ROOT
    )

    expanded = raw_path.expanduser()

    if not expanded.is_absolute():
        expanded = root / expanded

    return expanded.resolve(strict=False)


@dataclass(frozen=True)
class CanonicalDataPaths:
    project_root: Path
    history_file: Path
    analytics_file: Path

    @property
    def history_backup_file(self) -> Path:
        return self.history_file.with_suffix(
            self.history_file.suffix + ".bak"
        )

    @property
    def analytics_backup_file(self) -> Path:
        return self.analytics_file.with_suffix(
            self.analytics_file.suffix + ".bak"
        )

    def validate(self) -> None:
        if self.history_file == self.analytics_file:
            raise CanonicalPathError(
                "History and Analytics must use separate files."
            )

        if self.history_file == self.history_backup_file:
            raise CanonicalPathError(
                "History backup path is invalid."
            )

        if self.analytics_file == self.analytics_backup_file:
            raise CanonicalPathError(
                "Analytics backup path is invalid."
            )


def get_canonical_data_paths(
    project_root: Optional[Path] = None,
    history_file: Optional[str | Path] = None,
    analytics_file: Optional[str | Path] = None,
) -> CanonicalDataPaths:
    """
    Return the canonical History and Analytics paths.

    Precedence:
    1. Explicit function argument.
    2. Environment variable.
    3. Existing V4 root-level default filename.
    """

    root = (
        Path(project_root).expanduser().resolve()
        if project_root is not None
        else PROJECT_ROOT
    )

    history_value = (
        history_file
        if history_file is not None
        else _read_environment_path(
            "SIGNAL_HISTORY_FILE",
            DEFAULT_HISTORY_FILENAME,
        )
    )

    analytics_value = (
        analytics_file
        if analytics_file is not None
        else _read_environment_path(
            "SIGNAL_ANALYTICS_FILE",
            DEFAULT_ANALYTICS_FILENAME,
        )
    )

    paths = CanonicalDataPaths(
        project_root=root,
        history_file=resolve_project_path(
            history_value,
            root,
        ),
        analytics_file=resolve_project_path(
            analytics_value,
            root,
        ),
    )

    paths.validate()
    return paths


# Resolve defaults once at import time.
# Applications needing custom paths should call
# get_canonical_data_paths() with explicit arguments.

CANONICAL_PATHS = get_canonical_data_paths()

SIGNAL_HISTORY_PATH = CANONICAL_PATHS.history_file
SIGNAL_ANALYTICS_PATH = CANONICAL_PATHS.analytics_file

SIGNAL_HISTORY_FILE = str(SIGNAL_HISTORY_PATH)
SIGNAL_ANALYTICS_FILE = str(SIGNAL_ANALYTICS_PATH)


if __name__ == "__main__":
    print("CANONICAL DATA PATHS")
    print(f"Project root: {CANONICAL_PATHS.project_root}")
    print(f"History:      {CANONICAL_PATHS.history_file}")
    print(f"History backup: {CANONICAL_PATHS.history_backup_file}")
    print(f"Analytics:    {CANONICAL_PATHS.analytics_file}")
    print(f"Analytics backup: {CANONICAL_PATHS.analytics_backup_file}")
    print("Validation:   PASSED")
