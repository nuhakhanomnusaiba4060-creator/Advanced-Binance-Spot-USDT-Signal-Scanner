
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest

from signal_tracker import SignalTracker


def make_signal(
    created_at=None,
    symbol="BTCUSDT",
    timeframe="15M",
):
    return {
        "symbol": symbol,
        "direction": "BUY",
        "timeframe": timeframe,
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


# ---------------------------------------------------------
# Registration-level duplicate protection
# ---------------------------------------------------------

def test_second_active_signal_for_same_symbol_is_rejected(tracker):
    first = tracker.register_signal(make_signal())

    second = tracker.register_signal(
        make_signal(
            symbol="BTCUSDT",
            timeframe="1H",
        )
    )

    assert first["success"] is True
    assert second["duplicate"] is True
    assert second["success"] is False
    assert second["reason"] == "ACTIVE_SIGNAL_EXISTS"


def test_different_symbol_can_be_registered(tracker):
    btc_result = tracker.register_signal(
        make_signal(symbol="BTCUSDT")
    )

    eth_result = tracker.register_signal(
        make_signal(symbol="ETHUSDT")
    )

    assert btc_result["success"] is True
    assert eth_result["success"] is True

    assert tracker.is_duplicate("BTCUSDT") is True
    assert tracker.is_duplicate("ETHUSDT") is True


def test_duplicate_signal_id_remains_idempotent(tracker):
    signal = make_signal()

    first = tracker.register_signal(signal)

    repeated_signal = make_signal()
    repeated_signal["signal_id"] = first["signal"]["signal_id"]

    second = tracker.register_signal(repeated_signal)

    assert first["success"] is True
    assert second["success"] is True
    assert second["duplicate"] is True
    assert second["reason"] == "DUPLICATE_SIGNAL_ID"


# ---------------------------------------------------------
# Cooldown registration protection
# ---------------------------------------------------------

def test_new_signal_rejected_during_terminal_cooldown(tracker):
    created = datetime.now(timezone.utc)

    first = tracker.register_signal(make_signal(created))
    signal_id = first["signal"]["signal_id"]

    assert tracker.cancel_signal(signal_id) is True

    later_signal = make_signal(
        created + timedelta(minutes=30),
    )

    second = tracker.register_signal(later_signal)

    assert second["duplicate"] is True
    assert second["success"] is False
    assert second["reason"] == "COOLDOWN_ACTIVE"


def test_new_signal_allowed_after_terminal_cooldown(tracker):
    created = datetime.now(timezone.utc)

    first = tracker.register_signal(make_signal(created))
    signal_id = first["signal"]["signal_id"]

    assert tracker.cancel_signal(signal_id) is True

    # Simulate a terminal signal completed seven hours ago.
    completed_at = (
        datetime.now(timezone.utc) - timedelta(hours=7)
    ).isoformat()

    with tracker._lock:
        signal = tracker._find_signal(signal_id)
        signal["completed_at"] = completed_at
        signal["last_update_at"] = completed_at
        tracker._save_history()

    later_signal = make_signal(
        datetime.now(timezone.utc),
    )

    second = tracker.register_signal(later_signal)

    assert second["success"] is True
    assert second["duplicate"] is False


# ---------------------------------------------------------
# Concurrent registration protection
# ---------------------------------------------------------

def test_concurrent_registration_allows_only_one_signal(tracker):
    worker_count = 8
    barrier = Barrier(worker_count)

    def register_signal(index):
        signal = make_signal(
            symbol="BTCUSDT",
            timeframe=f"{index + 1}M",
        )

        barrier.wait()

        return tracker.register_signal(signal)

    with ThreadPoolExecutor(
        max_workers=worker_count
    ) as executor:
        results = list(
            executor.map(
                register_signal,
                range(worker_count),
            )
        )

    successful = [
        result
        for result in results
        if result.get("success") is True
        and result.get("duplicate") is not True
    ]

    rejected = [
        result
        for result in results
        if result.get("duplicate") is True
    ]

    assert len(successful) == 1
    assert len(rejected) == worker_count - 1
    assert tracker.is_duplicate("BTCUSDT") is True
