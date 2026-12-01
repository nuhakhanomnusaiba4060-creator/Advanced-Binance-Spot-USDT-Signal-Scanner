
"""
File: tests/test_data_path_integration.py
Project: Advanced Binance Spot USDT Signal Scanner V4
Version: 1.0.0

Purpose:
- Verify canonical History path consistency between Tracker and Analytics.
- Verify environment-variable path overrides.
- Verify explicit constructor arguments take precedence.
- Verify project-root paths remain stable after working-directory changes.
- Verify Analytics backup path consistency.
- Verify Analytics never modifies the source History file.
- Verify existing Analytics output is backed up before replacement.

Safety:
- Uses temporary directories only.
- Does not access live Binance APIs.
- Does not start the scanner.
- Does not place orders.
- Does not modify project data files.
"""

from __future__ import annotations

import json
from pathlib import Path

from signal_tracker import SignalTracker
from signal_analytics import SignalAnalytics


def _write_valid_history(path: Path) -> bytes:
    """
    Create a minimal valid History JSON file.

    Returns the exact bytes written so the test can verify
    that Analytics does not modify the source file.
    """

    data = {
        "schema_version": 1,
        "file_version": "4.1.0",
        "updated_at": "2026-12-01T00:00:00+00:00",
        "signals": [],
    }

    content = json.dumps(
        data,
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_bytes(content)

    return content


def test_tracker_and_analytics_share_default_history_path(tmp_path):
    tracker = SignalTracker(
        project_root=tmp_path,
    )

    analytics = SignalAnalytics(
        project_root=tmp_path,
    )

    assert tracker.history_file == analytics.history_file

    assert tracker.history_file == (
        tmp_path / "signal_history.json"
    ).resolve()

    assert analytics.output_file == (
        tmp_path / "signal_analytics.json"
    ).resolve()


def test_environment_override_is_shared_by_tracker_and_analytics(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv(
        "SIGNAL_HISTORY_FILE",
        "storage/custom_history.json",
    )

    monkeypatch.setenv(
        "SIGNAL_ANALYTICS_FILE",
        "reports/custom_analytics.json",
    )

    tracker = SignalTracker(
        project_root=tmp_path,
    )

    analytics = SignalAnalytics(
        project_root=tmp_path,
    )

    expected_history = (
        tmp_path / "storage" / "custom_history.json"
    ).resolve()

    expected_analytics = (
        tmp_path / "reports" / "custom_analytics.json"
    ).resolve()

    assert tracker.history_file == expected_history
    assert analytics.history_file == expected_history

    assert analytics.output_file == expected_analytics

    assert tracker.backup_file == (
        expected_history.with_suffix(".json.bak")
    )

    assert analytics.backup_file == (
        expected_analytics.with_suffix(".json.bak")
    )


def test_explicit_constructor_paths_override_environment(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv(
        "SIGNAL_HISTORY_FILE",
        "environment/history.json",
    )

    monkeypatch.setenv(
        "SIGNAL_ANALYTICS_FILE",
        "environment/analytics.json",
    )

    tracker = SignalTracker(
        history_file="explicit/history.json",
        project_root=tmp_path,
    )

    analytics = SignalAnalytics(
        history_file="explicit/history.json",
        output_file="explicit/analytics.json",
        project_root=tmp_path,
    )

    expected_history = (
        tmp_path / "explicit" / "history.json"
    ).resolve()

    expected_analytics = (
        tmp_path / "explicit" / "analytics.json"
    ).resolve()

    assert tracker.history_file == expected_history
    assert analytics.history_file == expected_history
    assert analytics.output_file == expected_analytics


def test_project_root_paths_are_independent_of_working_directory(
    tmp_path,
    monkeypatch,
):
    project_root = tmp_path / "project"
    another_directory = tmp_path / "another_directory"

    project_root.mkdir()
    another_directory.mkdir()

    monkeypatch.chdir(project_root)

    tracker_before = SignalTracker(
        project_root=project_root,
    )

    analytics_before = SignalAnalytics(
        project_root=project_root,
    )

    expected_history = (
        project_root / "signal_history.json"
    ).resolve()

    expected_analytics = (
        project_root / "signal_analytics.json"
    ).resolve()

    monkeypatch.chdir(another_directory)

    tracker_after = SignalTracker(
        project_root=project_root,
    )

    analytics_after = SignalAnalytics(
        project_root=project_root,
    )

    assert tracker_before.history_file == expected_history
    assert tracker_after.history_file == expected_history

    assert analytics_before.history_file == expected_history
    assert analytics_after.history_file == expected_history

    assert analytics_before.output_file == expected_analytics
    assert analytics_after.output_file == expected_analytics


def test_analytics_backup_path_is_canonical_and_distinct(
    tmp_path,
):
    tracker = SignalTracker(
        project_root=tmp_path,
    )

    analytics = SignalAnalytics(
        project_root=tmp_path,
    )

    expected_history_backup = (
        analytics.history_file.with_suffix(".json.bak")
    )

    expected_analytics_backup = (
        analytics.output_file.with_suffix(".json.bak")
    )

    assert tracker.backup_file == expected_history_backup

    assert analytics.backup_file == expected_analytics_backup

    assert analytics.backup_file != analytics.output_file

    assert analytics.backup_file != analytics.history_file

    assert tracker.backup_file != analytics.backup_file


def test_analytics_run_does_not_modify_source_history(
    tmp_path,
):
    history_file = tmp_path / "signal_history.json"

    original_bytes = _write_valid_history(history_file)

    analytics = SignalAnalytics(
        project_root=tmp_path,
    )

    assert analytics.history_file == history_file.resolve()

    report = analytics.run()

    assert isinstance(report, dict)

    assert analytics.output_file.exists()

    assert history_file.read_bytes() == original_bytes

    assert report["data_integrity"][
        "source_history_modified"
    ] is False


def test_analytics_save_creates_backup_before_replacing_output(
    tmp_path,
):
    history_file = tmp_path / "signal_history.json"
    analytics_file = tmp_path / "signal_analytics.json"

    _write_valid_history(history_file)

    old_report = {
        "file_version": "old",
        "status": "previous_report",
    }

    old_report_bytes = json.dumps(
        old_report,
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")

    analytics_file.write_bytes(old_report_bytes)

    analytics = SignalAnalytics(
        project_root=tmp_path,
    )

    report = analytics.generate_report()

    saved_path = analytics.save_report(report)

    assert Path(saved_path) == analytics_file.resolve()

    assert analytics.backup_file.exists()

    assert analytics.backup_file.read_bytes() == old_report_bytes

    saved_report = json.loads(
        analytics_file.read_text(encoding="utf-8")
    )

    assert saved_report["file_version"] == "4.1.0"

    assert saved_report["source"]["file"] == history_file.name

    assert history_file.exists()
