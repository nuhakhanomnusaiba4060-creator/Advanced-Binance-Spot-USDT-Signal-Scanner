from datetime import datetime, timedelta, timezone

import pytest

from signal_tracker import SignalTracker


def make_signal(created_at=None):
    return {
        "symbol": "BTCUSDT",
        "direction": "BUY",
        "timeframe": "15M",
        "strategy": "SWING",
        "entry": 100.0,
        "stop_loss": 98.0,
        "target_1": 104.0,
        "target_2": 106.0,
        "target_3": 108.0,
        "created_at": (
            created_at.isoformat()
            if created_at
            else datetime.now(timezone.utc).isoformat()
        ),
    }


@pytest.fixture
def tracker(tmp_path):
    return SignalTracker(
        history_file=str(tmp_path / "signal_history.json"),
        duplicate_cooldown_minutes=360,
    )


def test_no_existing_signal_is_not_duplicate(tracker):
    assert tracker.is_duplicate("BTCUSDT") is False


def test_invalid_symbol_fails_closed(tracker):
    assert tracker.is_duplicate("BTC") is True
    assert tracker.is_duplicate("BTCBUSD") is True


def test_active_signal_is_duplicate(tracker):
    tracker.register_signal(make_signal())

    assert tracker.is_duplicate("BTCUSDT") is True


def test_check_duplicate_alias(tracker):
    tracker.register_signal(make_signal())

    assert tracker.check_duplicate("BTCUSDT") is True


def test_has_active_signal(tracker):
    tracker.register_signal(make_signal())

    assert tracker.has_active_signal("BTCUSDT") is True
    assert tracker.has_active_signal("ETHUSDT") is False


def test_cancelled_signal_still_blocks_during_cooldown(tracker):
    created = datetime.now(timezone.utc)
    result = tracker.register_signal(make_signal(created))

    signal_id = result["signal"]["signal_id"]
    assert tracker.cancel_signal(signal_id) is True

    assert tracker.is_duplicate(
        "BTCUSDT",
        now=created + timedelta(minutes=30),
    ) is True


def test_cancelled_signal_allowed_after_cooldown(tracker):
    created = datetime.now(timezone.utc)
    result = tracker.register_signal(make_signal(created))

    signal_id = result["signal"]["signal_id"]
    assert tracker.cancel_signal(signal_id) is True

    assert tracker.is_duplicate(
        "BTCUSDT",
        now=created + timedelta(hours=7),
    ) is False


def test_duplicate_check_does_not_modify_history(tracker):
    tracker.register_signal(make_signal())

    before = tracker.export_history()
    tracker.is_duplicate("BTCUSDT")
    after = tracker.export_history()

    assert before == after


def test_invalid_duplicate_check_time_raises(tracker):
    with pytest.raises(Exception):
        tracker.is_duplicate(
            "BTCUSDT",
            now="not-a-valid-time",
        )


def test_duplicate_detection_survives_restart(tmp_path):
    history = tmp_path / "signal_history.json"

    first = SignalTracker(
        history_file=str(history),
        duplicate_cooldown_minutes=360,
    )
    first.register_signal(make_signal())

    second = SignalTracker(
        history_file=str(history),
        duplicate_cooldown_minutes=360,
    )

    assert second.is_duplicate("BTCUSDT") is True
