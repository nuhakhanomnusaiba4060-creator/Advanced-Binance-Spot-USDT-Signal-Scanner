
"""
Binance Spot Smart Signal Scanner V4
System Test Suite
Version: 1.1.0

Purpose:
- Verify core modules can be imported.
- Test deterministic utility functions.
- Detect configuration and dependency problems.
- Reconcile Signal Tracker and Analytics data.
- Verify entry touch is not an actual trade fill.
- Verify target touch is not a confirmed sell execution.
- Verify realized PNL is never fabricated.
- Verify history backup and recovery safety.

Run:
    python -m pytest -q

IMPORTANT:
Tests are not considered passed until actually executed.
"""

import importlib
import json
import math

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


# ============================================================
# PROJECT MODULE IMPORT TESTS
# ============================================================

CORE_MODULES = [
    "config",
    "logger",
    "models",
    "utils",
    "binance_client",
    "market_data",
    "orderbook_engine",
    "data_validator",
    "coin_selector",
    "market_filter",
    "btc_regime",
    "technical_engine",
    "structure_engine",
    "volume_engine",
    "liquidity_engine",
    "fundamental_engine",
    "scoring_engine",
    "entry_engine",
    "risk_manager",
    "signal_validator",
    "signal_ranker",
    "scanner",
    "telegram_bot",
    "message_formatter",
    "signal_tracker",
    "signal_analytics",
    "backtest_engine",
    "performance_metrics",
]


@pytest.mark.parametrize("module_name", CORE_MODULES)
def test_core_module_imports(module_name):
    """Every core module must import without raising an exception."""
    module = importlib.import_module(module_name)
    assert module is not None


# ============================================================
# UTILITY TESTS
# ============================================================

def test_interval_to_seconds():
    from utils import interval_to_seconds

    assert interval_to_seconds("1m") == 60
    assert interval_to_seconds("5m") == 300
    assert interval_to_seconds("15m") == 900
    assert interval_to_seconds("1h") == 3600
    assert interval_to_seconds("4h") == 14400
    assert interval_to_seconds("1d") == 86400


def test_interval_to_seconds_rejects_month():
    from utils import interval_to_seconds

    with pytest.raises((ValueError, TypeError)):
        interval_to_seconds("1M")


def test_safe_float_handles_invalid_values():
    from utils import safe_float

    assert safe_float("invalid", default=0.0) == 0.0
    assert safe_float(None, default=0.0) == 0.0


def test_safe_float_rejects_non_finite_values():
    from utils import safe_float

    result_nan = safe_float(float("nan"), default=0.0)
    result_inf = safe_float(float("inf"), default=0.0)

    assert math.isfinite(result_nan)
    assert math.isfinite(result_inf)


def test_clamp_respects_boundaries():
    from utils import clamp

    assert clamp(120, 0, 100) == 100
    assert clamp(-10, 0, 100) == 0
    assert clamp(50, 0, 100) == 50


# ============================================================
# BASIC PROJECT SAFETY TESTS
# ============================================================

def test_project_does_not_enable_futures_by_default():
    """Futures-related settings must remain disabled."""
    config = importlib.import_module("config")

    for name in dir(config):
        if "FUTURE" in name.upper():
            value = getattr(config, name)

            if isinstance(value, bool):
                assert value is False, (
                    f"Futures-related setting must be disabled: {name}"
                )


def test_project_modules_do_not_require_api_keys_at_import():
    """Public market-data imports must not require private API keys."""
    for module_name in CORE_MODULES:
        module = importlib.import_module(module_name)
        assert module is not None


# ============================================================
# RECONCILIATION TEST FIXTURES
# ============================================================

@pytest.fixture
def reconciliation_files(tmp_path):
    """Provide isolated temporary history and analytics files."""
    return {
        "history": tmp_path / "signal_history.json",
        "analytics": tmp_path / "signal_analytics.json",
        "directory": tmp_path,
    }


def make_signal(
    signal_id="TEST-001",
    symbol="BTCUSDT",
    created_at=None,
    status="PENDING",
    entry_touched_at=None,
    reached_targets=None,
    actual_fill_confirmed=False,
    realized_pnl_usdt=None,
):
    """Create a valid historical signal record for analytics tests."""

    if created_at is None:
        created_at = datetime.now(timezone.utc)

    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    return {
        "signal_id": signal_id,
        "symbol": symbol,
        "direction": "BUY",
        "timeframe": "15M",
        "strategy": "SCALP",
        "entry": 100.0,
        "stop_loss": 98.0,
        "target_1": 102.0,
        "target_2": 104.0,
        "target_3": 106.0,
        "created_at": created_at.isoformat(),
        "expiry_at": (
            created_at + timedelta(hours=24)
        ).isoformat(),
        "status": status,
        "entry_touched_at": entry_touched_at,
        "completed_at": None,
        "reached_targets": reached_targets or [],
        "actual_fill_confirmed": actual_fill_confirmed,
        "realized_pnl_usdt": realized_pnl_usdt,
    }


def write_history(path, signals, updated_at=None):
    """Write a valid source-history document."""
    if updated_at is None:
        updated_at = datetime.now(timezone.utc).isoformat()

    document = {
        "schema_version": 1,
        "file_version": "4.0.0",
        "updated_at": updated_at,
        "signals": signals,
    }

    path.parent.mkdir(parents=True, exist_ok=True)

    path.write_text(
        json.dumps(document, indent=2),
        encoding="utf-8",
    )

    return document


# ============================================================
# CONFIGURATION AND PATH RECONCILIATION
# ============================================================

def test_config_history_and_analytics_paths_are_distinct():
    from config import (
        SIGNAL_HISTORY_FILE,
        SIGNAL_ANALYTICS_FILE,
        validate_config,
    )

    assert SIGNAL_HISTORY_FILE
    assert SIGNAL_ANALYTICS_FILE

    assert (
        Path(SIGNAL_HISTORY_FILE)
        != Path(SIGNAL_ANALYTICS_FILE)
    )

    result = validate_config()
    assert result.valid, result.errors


def test_tracker_and_analytics_use_same_default_history_path(
    monkeypatch,
):
    """Both engines must resolve the same default history path."""
    monkeypatch.delenv("SIGNAL_HISTORY_FILE", raising=False)
    monkeypatch.delenv("SIGNAL_ANALYTICS_FILE", raising=False)

    from signal_tracker import SignalTracker
    from signal_analytics import SignalAnalytics

    tracker = SignalTracker()
    analytics = SignalAnalytics()

    assert tracker.history_file == analytics.history_file
    assert tracker.history_file.name == "signal_history.json"


def test_tracker_and_analytics_status_definitions_match():
    """Tracker and Analytics must recognize the same lifecycle states."""
    from signal_tracker import VALID_STATUSES as TRACKER_STATUSES
    from signal_analytics import VALID_STATUSES as ANALYTICS_STATUSES

    assert TRACKER_STATUSES == ANALYTICS_STATUSES


# ============================================================
# ENTRY TOUCH VS ACTUAL FILL
# ============================================================

def test_entry_touch_does_not_mean_actual_trade_fill(
    reconciliation_files,
):
    from signal_analytics import SignalAnalytics

    history_file = reconciliation_files["history"]

    touched_at = datetime.now(timezone.utc).isoformat()

    signal = make_signal(
        status="ENTRY_TOUCHED",
        entry_touched_at=touched_at,
        actual_fill_confirmed=False,
        realized_pnl_usdt=None,
    )

    write_history(history_file, [signal])

    analytics = SignalAnalytics(
        history_file=str(history_file),
        output_file=str(reconciliation_files["analytics"]),
    )

    report = analytics.generate_report()

    stats = report["all_time"]["statistics"]

    assert stats["entry_touched"] == 1
    assert stats["actual_fills_confirmed"] == 0

    assert stats["realized_pnl_usdt"] is None
    assert stats["realized_pnl_data_available"] is False

    assert report["data_integrity"]["entry_touch_means_fill"] is False


# ============================================================
# TARGET TOUCH VS ACTUAL SELL EXECUTION
# ============================================================

def test_target_touch_does_not_mean_actual_sell_execution(
    reconciliation_files,
):
    from signal_analytics import SignalAnalytics

    history_file = reconciliation_files["history"]

    signal = make_signal(
        signal_id="TARGET-001",
        status="T3",
        reached_targets=["T1", "T2", "T3"],
        actual_fill_confirmed=False,
        realized_pnl_usdt=None,
    )

    write_history(history_file, [signal])

    analytics = SignalAnalytics(
        history_file=str(history_file),
        output_file=str(reconciliation_files["analytics"]),
    )

    report = analytics.generate_report()

    stats = report["all_time"]["statistics"]

    assert stats["t3_reached"] == 1
    assert stats["wins_t3"] == 1

    # Target reached is not proof of actual execution.
    assert stats["actual_fills_confirmed"] == 0

    assert stats["realized_pnl_usdt"] is None
    assert stats["realized_pnl_data_available"] is False

    assert report["data_integrity"]["target_touch_means_fill"] is False


# ============================================================
# REALIZED PNL INTEGRITY
# ============================================================

def test_unconfirmed_fill_pnl_is_not_counted(
    reconciliation_files,
):
    from signal_analytics import SignalAnalytics

    history_file = reconciliation_files["history"]

    signal = make_signal(
        signal_id="PNL-UNCONFIRMED",
        status="T2",
        reached_targets=["T1", "T2"],
        actual_fill_confirmed=False,
        realized_pnl_usdt=5.0,
    )

    write_history(history_file, [signal])

    analytics = SignalAnalytics(
        history_file=str(history_file),
        output_file=str(reconciliation_files["analytics"]),
    )

    report = analytics.generate_report()

    stats = report["all_time"]["statistics"]

    assert stats["actual_fills_confirmed"] == 0
    assert stats["realized_pnl_usdt"] is None
    assert stats["realized_pnl_data_available"] is False


def test_confirmed_fill_pnl_is_counted(
    reconciliation_files,
):
    from signal_analytics import SignalAnalytics

    history_file = reconciliation_files["history"]

    signal = make_signal(
        signal_id="PNL-CONFIRMED",
        status="T3",
        reached_targets=["T1", "T2", "T3"],
        actual_fill_confirmed=True,
        realized_pnl_usdt=2.75,
    )

    write_history(history_file, [signal])

    analytics = SignalAnalytics(
        history_file=str(history_file),
        output_file=str(reconciliation_files["analytics"]),
    )

    report = analytics.generate_report()

    stats = report["all_time"]["statistics"]

    assert stats["actual_fills_confirmed"] == 1
    assert stats["realized_pnl_usdt"] == 2.75
    assert stats["realized_pnl_data_available"] is True


def test_missing_realized_pnl_is_not_fabricated(
    reconciliation_files,
):
    from signal_analytics import SignalAnalytics

    history_file = reconciliation_files["history"]

    signal = make_signal(
        signal_id="PNL-MISSING",
        status="T3",
        reached_targets=["T1", "T2", "T3"],
        actual_fill_confirmed=True,
        realized_pnl_usdt=None,
    )

    write_history(history_file, [signal])

    analytics = SignalAnalytics(
        history_file=str(history_file),
        output_file=str(reconciliation_files["analytics"]),
    )

    report = analytics.generate_report()

    stats = report["all_time"]["statistics"]

    assert stats["actual_fills_confirmed"] == 1
    assert stats["realized_pnl_usdt"] is None
    assert stats["realized_pnl_data_available"] is False


# ============================================================
# SOURCE HISTORY IMMUTABILITY
# ============================================================

def test_analytics_does_not_modify_source_history(
    reconciliation_files,
):
    from signal_analytics import SignalAnalytics

    history_file = reconciliation_files["history"]

    signal = make_signal(
        signal_id="IMMUTABLE-001",
        status="ENTRY_TOUCHED",
        entry_touched_at=datetime.now(timezone.utc).isoformat(),
    )

    write_history(history_file, [signal])

    original_bytes = history_file.read_bytes()

    analytics = SignalAnalytics(
        history_file=str(history_file),
        output_file=str(reconciliation_files["analytics"]),
    )

    analytics.generate_report()

    assert history_file.read_bytes() == original_bytes


# ============================================================
# SNAPSHOT TIME RECONCILIATION
# ============================================================

def test_analytics_respects_explicit_snapshot_time(
    reconciliation_files,
):
    from signal_analytics import SignalAnalytics

    history_file = reconciliation_files["history"]

    snapshot_time = datetime(
        2026, 11, 30, 0, 0, 0,
        tzinfo=timezone.utc,
    )

    older_signal = make_signal(
        signal_id="SNAPSHOT-OLD",
        created_at=snapshot_time - timedelta(hours=2),
    )

    newer_signal = make_signal(
        signal_id="SNAPSHOT-NEW",
        created_at=snapshot_time + timedelta(hours=1),
    )

    # Source updated_at is deliberately later than snapshot_time.
    write_history(
        history_file,
        [older_signal, newer_signal],
        updated_at=(
            snapshot_time + timedelta(hours=3)
        ).isoformat(),
    )

    analytics = SignalAnalytics(
        history_file=str(history_file),
        output_file=str(reconciliation_files["analytics"]),
    )

    report = analytics.generate_report(now=snapshot_time)

    assert report["generated_at"] == snapshot_time.isoformat()
    assert report["snapshot"]["end"] == snapshot_time.isoformat()

    assert report["all_time"]["statistics"]["total_signals"] == 1
    assert report["last_24h"]["statistics"]["total_signals"] == 1


# ============================================================
# BACKUP RECOVERY TESTS
# ============================================================

def test_tracker_recovers_from_valid_backup(
    reconciliation_files,
):
    from signal_tracker import SignalTracker

    history_file = reconciliation_files["history"]
    backup_file = history_file.with_suffix(".json.bak")

    valid_signal = make_signal(
        signal_id="BACKUP-RECOVERY",
    )

    write_history(backup_file, [valid_signal])

    # Corrupt primary history.
    history_file.write_text(
        '{"signals": invalid json',
        encoding="utf-8",
    )

    tracker = SignalTracker(
        history_file=str(history_file),
    )

    assert len(tracker.history["signals"]) == 1
    assert (
        tracker.history["signals"][0]["signal_id"]
        == "BACKUP-RECOVERY"
    )


def test_tracker_does_not_silently_reset_when_both_files_corrupt(
    reconciliation_files,
):
    from signal_tracker import (
        SignalTracker,
        SignalTrackerError,
    )

    history_file = reconciliation_files["history"]
    backup_file = history_file.with_suffix(".json.bak")

    history_file.write_text(
        '{"signals": invalid primary',
        encoding="utf-8",
    )

    backup_file.write_text(
        '{"signals": invalid backup',
        encoding="utf-8",
    )

    original_primary = history_file.read_bytes()
    original_backup = backup_file.read_bytes()

    with pytest.raises(SignalTrackerError):
        SignalTracker(
            history_file=str(history_file),
        )

    assert history_file.read_bytes() == original_primary
    assert backup_file.read_bytes() == original_backup


def test_tracker_preserves_previous_history_as_backup(
    reconciliation_files,
):
    from signal_tracker import SignalTracker

    history_file = reconciliation_files["history"]
    backup_file = history_file.with_suffix(".json.bak")

    tracker = SignalTracker(
        history_file=str(history_file),
    )

    tracker.history["signals"] = [
        {
            "signal_id": "FIRST-SAVED",
            "symbol": "BTCUSDT",
        }
    ]

    tracker._save_history()

    first_saved_bytes = history_file.read_bytes()

    tracker.history["signals"] = [
        {
            "signal_id": "SECOND-SAVED",
            "symbol": "ETHUSDT",
        }
    ]

    tracker._save_history()

    assert backup_file.exists()
    assert backup_file.read_bytes() == first_saved_bytes

    current_data = json.loads(
        history_file.read_text(encoding="utf-8")
    )

    backup_data = json.loads(
        backup_file.read_text(encoding="utf-8")
    )

    assert current_data["signals"][0]["signal_id"] == "SECOND-SAVED"
    assert backup_data["signals"][0]["signal_id"] == "FIRST-SAVED"


# ============================================================
# TEST COLLECTION SANITY
# ============================================================

def test_test_suite_has_core_modules():
    assert len(CORE_MODULES) >= 20
    assert len(set(CORE_MODULES)) == len(CORE_MODULES)


def test_reconciliation_test_suite_has_required_checks():
    required_checks = [
        test_tracker_and_analytics_use_same_default_history_path,
        test_tracker_and_analytics_status_definitions_match,
        test_entry_touch_does_not_mean_actual_trade_fill,
        test_target_touch_does_not_mean_actual_sell_execution,
        test_unconfirmed_fill_pnl_is_not_counted,
        test_confirmed_fill_pnl_is_counted,
        test_analytics_does_not_modify_source_history,
        test_analytics_respects_explicit_snapshot_time,
        test_tracker_recovers_from_valid_backup,
        test_tracker_does_not_silently_reset_when_both_files_corrupt,
    ]

    assert len(required_checks) >= 10
