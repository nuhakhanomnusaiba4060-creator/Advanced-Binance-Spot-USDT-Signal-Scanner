
from pathlib import Path

import pytest

from canonical_paths import (
    CanonicalPathError,
    get_canonical_data_paths,
    resolve_project_path,
)


def test_default_paths_use_project_root(tmp_path):
    paths = get_canonical_data_paths(project_root=tmp_path)

    assert paths.project_root == tmp_path.resolve()
    assert paths.history_file == (
        tmp_path / "signal_history.json"
    )
    assert paths.analytics_file == (
        tmp_path / "signal_analytics.json"
    )


def test_relative_paths_resolve_against_project_root(tmp_path):
    paths = get_canonical_data_paths(
        project_root=tmp_path,
        history_file="data/history.json",
        analytics_file="reports/analytics.json",
    )

    assert paths.history_file == (
        tmp_path / "data" / "history.json"
    )
    assert paths.analytics_file == (
        tmp_path / "reports" / "analytics.json"
    )


def test_absolute_paths_remain_absolute(tmp_path):
    history = tmp_path / "external" / "history.json"
    analytics = tmp_path / "external" / "analytics.json"

    paths = get_canonical_data_paths(
        project_root=tmp_path,
        history_file=history,
        analytics_file=analytics,
    )

    assert paths.history_file == history.resolve()
    assert paths.analytics_file == analytics.resolve()


def test_environment_paths_are_supported(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "SIGNAL_HISTORY_FILE",
        "storage/history.json",
    )
    monkeypatch.setenv(
        "SIGNAL_ANALYTICS_FILE",
        "storage/analytics.json",
    )

    paths = get_canonical_data_paths(
        project_root=tmp_path
    )

    assert paths.history_file == (
        tmp_path / "storage" / "history.json"
    )
    assert paths.analytics_file == (
        tmp_path / "storage" / "analytics.json"
    )


def test_explicit_arguments_override_environment(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "SIGNAL_HISTORY_FILE",
        "environment/history.json",
    )
    monkeypatch.setenv(
        "SIGNAL_ANALYTICS_FILE",
        "environment/analytics.json",
    )

    paths = get_canonical_data_paths(
        project_root=tmp_path,
        history_file="explicit/history.json",
        analytics_file="explicit/analytics.json",
    )

    assert paths.history_file == (
        tmp_path / "explicit" / "history.json"
    )
    assert paths.analytics_file == (
        tmp_path / "explicit" / "analytics.json"
    )


def test_same_history_and_analytics_path_is_rejected(tmp_path):
    with pytest.raises(CanonicalPathError):
        get_canonical_data_paths(
            project_root=tmp_path,
            history_file="same.json",
            analytics_file="same.json",
        )


def test_empty_path_is_rejected():
    with pytest.raises(CanonicalPathError):
        resolve_project_path("")


def test_backup_paths_are_distinct(tmp_path):
    paths = get_canonical_data_paths(
        project_root=tmp_path
    )

    assert paths.history_backup_file != paths.history_file
    assert paths.analytics_backup_file != paths.analytics_file
    assert paths.history_backup_file != paths.analytics_backup_file


def test_resolver_does_not_create_files(tmp_path):
    get_canonical_data_paths(project_root=tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_existing_history_and_analytics_are_not_modified(tmp_path):
    history = tmp_path / "signal_history.json"
    analytics = tmp_path / "signal_analytics.json"

    history.write_text('{"signals": []}', encoding="utf-8")
    analytics.write_text('{"status": "old"}', encoding="utf-8")

    history_before = history.read_bytes()
    analytics_before = analytics.read_bytes()

    get_canonical_data_paths(project_root=tmp_path)

    assert history.read_bytes() == history_before
    assert analytics.read_bytes() == analytics_before
