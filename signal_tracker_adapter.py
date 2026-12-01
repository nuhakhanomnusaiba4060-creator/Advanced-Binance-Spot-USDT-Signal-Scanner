
"""
File: signal_tracker_adapter.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.3

Purpose:
- Convert approved TradingSignal objects into SignalTracker payloads.
- Use symbol-wide duplicate detection when supported.
- Preserve compatibility with Tracker implementations without
  an is_duplicate() method.
- Preserve idempotent registration by signal_id.
- Report registration and storage failures accurately.
- Never execute trades or confirm real fills.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime
from enum import Enum
from typing import Any


LOGGER = logging.getLogger("binance_spot_v4.tracker_adapter")

APPROVED_SIGNAL_TYPES = {
    "STRONG BUY",
    "EXCELLENT BUY",
}


class SignalTrackerAdapterError(Exception):
    """Raised when a signal cannot be safely mapped."""


def _get(obj: Any, *names: str, default=None):
    if isinstance(obj, dict):
        for name in names:
            if name in obj:
                return obj[name]
    else:
        for name in names:
            if hasattr(obj, name):
                return getattr(obj, name)

    return default


def _plain(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value

    if isinstance(value, datetime):
        return value.isoformat()

    enum_value = getattr(value, "value", None)

    if enum_value is not None:
        return enum_value

    if hasattr(value, "isoformat") and callable(value.isoformat):
        try:
            return value.isoformat()
        except Exception:
            pass

    return value


def _number(value: Any, field: str) -> float:
    try:
        if isinstance(value, bool) or value is None:
            raise ValueError

        result = float(value)

        if not math.isfinite(result) or result <= 0:
            raise ValueError

        return result

    except (TypeError, ValueError, OverflowError):
        raise SignalTrackerAdapterError(
            f"Invalid or missing price field: {field}"
        )


class SignalTrackerAdapter:
    """
    Adapter between approved scanner signals and SignalTracker.

    Duplicate behavior:
    1. If tracker.is_duplicate() exists, use it.
    2. If it does not exist, do not reject the tracker.
    3. Always respect the result of tracker.register_signal().
    4. The native SignalTracker provides symbol-wide duplicate
       detection through is_duplicate().
    """

    def __init__(self, tracker, logger=None):
        if tracker is None:
            raise ValueError("A SignalTracker instance is required.")

        if not callable(getattr(tracker, "register_signal", None)):
            raise TypeError(
                "Tracker must expose register_signal()."
            )

        self.tracker = tracker
        self.logger = logger or LOGGER

    @staticmethod
    def to_tracker_payload(signal: Any) -> dict[str, Any]:
        symbol = str(
            _get(signal, "symbol", default="")
        ).strip().upper()

        if not symbol.endswith("USDT") or len(symbol) <= 4:
            raise SignalTrackerAdapterError(
                "Only Binance Spot USDT signals are accepted."
            )

        signal_type = str(
            _plain(_get(signal, "signal_type", default=""))
        ).strip().upper()

        direction = _plain(
            _get(signal, "direction", "side", default=None)
        )

        if direction is None:
            if signal_type not in APPROVED_SIGNAL_TYPES:
                raise SignalTrackerAdapterError(
                    "Signal type is not an approved BUY signal."
                )
            direction = "BUY"

        direction = str(direction).strip().upper()

        if direction not in {"BUY", "LONG"}:
            raise SignalTrackerAdapterError(
                "Only Spot BUY signals are accepted."
            )

        if signal_type and signal_type not in APPROVED_SIGNAL_TYPES:
            raise SignalTrackerAdapterError(
                "Signal type is not approved."
            )

        signal_id = _get(signal, "signal_id", "id")

        if signal_id is None or not str(signal_id).strip():
            raise SignalTrackerAdapterError(
                "A stable signal_id is required."
            )

        levels = _get(
            signal,
            "trade_levels",
            "levels",
            default=None,
        )

        if levels is None:
            levels = signal

        entry = _number(
            _get(levels, "entry_price", "entry"),
            "entry",
        )

        stop = _number(
            _get(levels, "stop_loss", "stop", "sl"),
            "stop_loss",
        )

        targets = _get(signal, "targets", default={})

        t1_value = _get(
            levels,
            "target_1",
            "t1",
            default=_get(
                targets,
                "target_1",
                "t1",
                default=_get(signal, "target_1", "t1"),
            ),
        )

        t2_value = _get(
            levels,
            "target_2",
            "t2",
            default=_get(
                targets,
                "target_2",
                "t2",
                default=_get(signal, "target_2", "t2"),
            ),
        )

        t3_value = _get(
            levels,
            "target_3",
            "t3",
            default=_get(
                targets,
                "target_3",
                "t3",
                default=_get(signal, "target_3", "t3"),
            ),
        )

        t1 = _number(t1_value, "target_1")
        t2 = _number(t2_value, "target_2")
        t3 = _number(t3_value, "target_3")

        if not stop < entry < t1 < t2 < t3:
            raise SignalTrackerAdapterError(
                "Invalid BUY price order. Required: "
                "SL < Entry < T1 < T2 < T3."
            )

        created_at = _plain(
            _get(signal, "created_at", "timestamp")
        )

        expiry_at = _plain(
            _get(signal, "expiry_at", "expires_at")
        )

        strategy = _plain(
            _get(signal, "strategy", default="UNKNOWN")
        )

        timeframe = _plain(
            _get(signal, "timeframe", default="UNKNOWN")
        )

        return {
            "signal_id": str(signal_id),
            "symbol": symbol,
            "direction": "BUY",
            "entry": entry,
            "stop_loss": stop,
            "target_1": t1,
            "target_2": t2,
            "target_3": t3,
            "strategy": str(strategy),
            "timeframe": str(timeframe),
            "created_at": created_at,
            "expiry_at": expiry_at,
        }

    def _duplicate_result(
        self,
        payload: dict[str, Any],
        reason: str,
    ) -> dict[str, Any]:
        self.logger.info(
            "%s: duplicate signal blocked: %s",
            payload["symbol"],
            reason,
        )

        return {
            "success": False,
            "duplicate": True,
            "signal_id": payload["signal_id"],
            "error": reason,
        }

    def register_signal(self, signal: Any) -> dict[str, Any]:
        payload = None

        try:
            payload = self.to_tracker_payload(signal)

            # Optional symbol-wide duplicate check.
            # Native SignalTracker implements this method.
            # Compatible mock/custom trackers may not implement it.
            duplicate_check = getattr(
                self.tracker,
                "is_duplicate",
                None,
            )

            if callable(duplicate_check):
                is_duplicate = duplicate_check(
                    symbol=payload["symbol"],
                    timeframe=payload["timeframe"],
                )

                if is_duplicate is True:
                    return self._duplicate_result(
                        payload,
                        "An active signal exists or the symbol "
                        "is still inside duplicate cooldown.",
                    )

            # Registration is authoritative.
            result = self.tracker.register_signal(payload)

            if not isinstance(result, dict):
                raise SignalTrackerAdapterError(
                    "Tracker returned an invalid registration result."
                )

            if result.get("duplicate") is True:
                return {
                    "success": bool(result.get("success", True)),
                    "duplicate": True,
                    "signal_id": payload["signal_id"],
                    "error": None,
                }

            if result.get("success") is not True:
                raise SignalTrackerAdapterError(
                    str(
                        result.get(
                            "error",
                            "Tracker did not confirm registration.",
                        )
                    )
                )

            return {
                "success": True,
                "duplicate": False,
                "signal_id": payload["signal_id"],
                "error": None,
            }

        except Exception as exc:
            self.logger.exception(
                "Signal tracking registration failed."
            )

            return {
                "success": False,
                "duplicate": False,
                "signal_id": (
                    payload["signal_id"]
                    if payload is not None
                    else str(
                        _get(signal, "signal_id", default="")
                    )
                ),
                "error": f"{type(exc).__name__}: {exc}",
            }

    def register_signals(
        self,
        signals: list[Any],
    ) -> dict[str, Any]:

        report = {
            "success": True,
            "total": 0,
            "registered": 0,
            "duplicates": 0,
            "failed": 0,
            "results": [],
        }

        if not isinstance(signals, (list, tuple)):
            return {
                **report,
                "success": False,
                "failed": 1,
                "error": "signals must be a list or tuple.",
            }

        report["total"] = len(signals)
        errors = []

        for signal in signals:
            result = self.register_signal(signal)
            report["results"].append(result)

            if result.get("duplicate") is True:
                report["duplicates"] += 1

            elif result.get("success") is True:
                report["registered"] += 1

            else:
                report["failed"] += 1
                report["success"] = False

                error = result.get("error")

                if error:
                    errors.append(str(error))

        if errors:
            report["error"] = "; ".join(errors)

        return report

    def track_scan_result(self, scan_result: Any) -> dict[str, Any]:
        success = _get(
            scan_result,
            "success",
            default=False,
        )

        if success is not True:
            return {
                "success": False,
                "skipped": True,
                "reason": "Scanner result was not successful.",
                "registered": 0,
                "duplicates": 0,
                "failed": 0,
            }

        signals = _get(
            scan_result,
            "final_signals",
            default=[],
        )

        if not isinstance(signals, (list, tuple)):
            return {
                "success": False,
                "skipped": True,
                "reason": "final_signals is not a list.",
                "registered": 0,
                "duplicates": 0,
                "failed": 1,
            }

        return self.register_signals(list(signals))


class TrackedScanner:
    """
    Non-blocking scanner and tracker composition.

    Scanner result is returned unchanged even if tracking fails.
    """

    def __init__(
        self,
        scanner,
        tracker_adapter: SignalTrackerAdapter,
        logger=None,
    ):
        if not callable(getattr(scanner, "scan_once", None)):
            raise TypeError(
                "scanner must expose scan_once()."
            )

        self.scanner = scanner
        self.tracker_adapter = tracker_adapter
        self.logger = logger or LOGGER

    def scan_once(self, *args, **kwargs):
        result = self.scanner.scan_once(*args, **kwargs)

        try:
            tracking_report = (
                self.tracker_adapter.track_scan_result(result)
            )

            self.logger.info(
                "Signal tracking report: %s",
                tracking_report,
            )

        except Exception:
            self.logger.exception(
                "Non-blocking tracker integration failed."
            )

        return result
