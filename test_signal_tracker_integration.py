
"""
File: test_signal_tracker_integration.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1

Tests:
- TradingSignal mapping
- Spot BUY-only restrictions
- Price structure validation
- Duplicate registration
- Failed scan protection
- Non-blocking Scanner integration
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from signal_tracker_adapter import (
    SignalTrackerAdapter,
    SignalTrackerAdapterError,
    TrackedScanner,
)


def make_signal(
    signal_id="TEST-001",
    symbol="BTCUSDT",
    signal_type="STRONG BUY",
):
    now = datetime.now(timezone.utc)

    levels = SimpleNamespace(
        entry_price=100.0,
        stop_loss=98.0,
        target_1=103.0,
        target_2=106.0,
        target_3=110.0,
    )

    return SimpleNamespace(
        signal_id=signal_id,
        symbol=symbol,
        signal_type=SimpleNamespace(value=signal_type),
        strategy=SimpleNamespace(value="SWING"),
        timeframe="1h",
        trade_levels=levels,
        created_at=now,
        expires_at=now + timedelta(hours=24),
    )


class FakeTracker:
    def __init__(self):
        self.records = {}

    def register_signal(self, payload):
        signal_id = payload["signal_id"]

        if signal_id in self.records:
            return {
                "success": True,
                "duplicate": True,
                "signal": self.records[signal_id],
            }

        self.records[signal_id] = dict(payload)

        return {
            "success": True,
            "duplicate": False,
            "signal": dict(payload),
        }


class FakeScanner:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error

    def scan_once(self, *args, **kwargs):
        if self.error:
            raise self.error
        return self.result


def test_trading_signal_nested_levels_are_mapped():
    payload = SignalTrackerAdapter.to_tracker_payload(
        make_signal()
    )

    assert payload["signal_id"] == "TEST-001"
    assert payload["symbol"] == "BTCUSDT"
    assert payload["direction"] == "BUY"
    assert payload["entry"] == 100.0
    assert payload["stop_loss"] == 98.0
    assert payload["target_1"] == 103.0
    assert payload["target_2"] == 106.0
    assert payload["target_3"] == 110.0


def test_enum_signal_type_is_supported():
    payload = SignalTrackerAdapter.to_tracker_payload(
        make_signal(signal_type="EXCELLENT BUY")
    )
    assert payload["direction"] == "BUY"


def test_non_usdt_pair_is_rejected():
    with pytest.raises(SignalTrackerAdapterError):
        SignalTrackerAdapter.to_tracker_payload(
            make_signal(symbol="BTCUSDC")
        )


def test_unapproved_signal_type_is_rejected():
    with pytest.raises(SignalTrackerAdapterError):
        SignalTrackerAdapter.to_tracker_payload(
            make_signal(signal_type="WAIT")
        )


def test_missing_signal_id_is_rejected():
    signal = make_signal()
    signal.signal_id = ""

    with pytest.raises(SignalTrackerAdapterError):
        SignalTrackerAdapter.to_tracker_payload(signal)


def test_invalid_price_order_is_rejected():
    signal = make_signal()
    signal.trade_levels.target_2 = 103.0

    with pytest.raises(SignalTrackerAdapterError):
        SignalTrackerAdapter.to_tracker_payload(signal)


def test_tracker_registers_signal():
    tracker = FakeTracker()
    adapter = SignalTrackerAdapter(tracker)

    result = adapter.register_signal(make_signal())

    assert result["success"] is True
    assert result["duplicate"] is False
    assert len(tracker.records) == 1


def test_duplicate_registration_is_idempotent():
    tracker = FakeTracker()
    adapter = SignalTrackerAdapter(tracker)

    first = adapter.register_signal(make_signal())
    second = adapter.register_signal(make_signal())

    assert first["success"] is True
    assert second["success"] is True
    assert second["duplicate"] is True
    assert len(tracker.records) == 1


def test_failed_scan_does_not_register():
    tracker = FakeTracker()
    adapter = SignalTrackerAdapter(tracker)

    result = SimpleNamespace(
        success=False,
        final_signals=[make_signal()],
    )

    report = adapter.track_scan_result(result)

    assert report["skipped"] is True
    assert len(tracker.records) == 0


def test_successful_scan_registers_final_signals():
    tracker = FakeTracker()
    adapter = SignalTrackerAdapter(tracker)

    result = SimpleNamespace(
        success=True,
        final_signals=[
            make_signal("A"),
            make_signal("B", symbol="ETHUSDT"),
        ],
    )

    report = adapter.track_scan_result(result)

    assert report["registered"] == 2
    assert report["failed"] == 0
    assert len(tracker.records) == 2


def test_tracker_exception_is_non_blocking():
    class BrokenTracker:
        def register_signal(self, payload):
            raise RuntimeError("Storage unavailable")

    adapter = SignalTrackerAdapter(BrokenTracker())

    report = adapter.register_signal(make_signal())

    assert report["success"] is False
    assert "Storage unavailable" in report["error"]


def test_tracked_scanner_returns_original_result():
    result = SimpleNamespace(
        success=True,
        final_signals=[],
        status="COMPLETED",
    )

    scanner = FakeScanner(result=result)
    adapter = SignalTrackerAdapter(FakeTracker())

    tracked = TrackedScanner(scanner, adapter)

    returned = tracked.scan_once()

    assert returned is result


def test_tracking_failure_does_not_block_scan_result():
    result = SimpleNamespace(
        success=True,
        final_signals=[make_signal()],
        status="COMPLETED",
    )

    class BrokenTracker:
        def register_signal(self, payload):
            raise RuntimeError("Disk error")

    scanner = FakeScanner(result=result)
    adapter = SignalTrackerAdapter(BrokenTracker())

    tracked = TrackedScanner(scanner, adapter)

    returned = tracked.scan_once()

    assert returned is result
    assert returned.status == "COMPLETED"


def test_scanner_exception_is_not_hidden():
    scanner = FakeScanner(
        error=RuntimeError("Scanner failed")
    )

    adapter = SignalTrackerAdapter(FakeTracker())
    tracked = TrackedScanner(scanner, adapter)

    with pytest.raises(RuntimeError):
        tracked.scan_once()


def test_empty_successful_scan_is_safe():
    tracker = FakeTracker()
    adapter = SignalTrackerAdapter(tracker)

    result = SimpleNamespace(
        success=True,
        final_signals=[],
    )

    report = adapter.track_scan_result(result)

    assert report["total"] == 0
    assert report["registered"] == 0
    assert report["failed"] == 0
