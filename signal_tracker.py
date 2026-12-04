
"""
File: signal_tracker.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.2.2

Purpose:
- Track Spot BUY signal lifecycle.
- Detect entry touches using CLOSED 1-minute candles.
- Track Stop Loss and T1/T2/T3 milestones.
- Never claim that an entry touch is an actual trade fill.
- Persist history safely using atomic JSON writes and backups.
- Use canonical project paths for History storage.
- Detect duplicate signals by symbol.
- Apply cooldown after terminal signal completion.
- Preserve duplicate detection across restarts.
- Serialize duplicate checking and registration atomically.
- No order execution. No Futures. No Margin.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import shutil
import threading
import uuid

from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Optional

from canonical_paths import (
    CanonicalPathError,
    get_canonical_data_paths,
)


# ---------------------------------------------------------------------------
# VERSION AND CONFIGURATION
# ---------------------------------------------------------------------------

LOGGER = logging.getLogger(__name__)

FILE_VERSION = "4.2.2"
SCHEMA_VERSION = 1

DEFAULT_SIGNAL_EXPIRY_HOURS = 48
DEFAULT_DUPLICATE_COOLDOWN_MINUTES = 360


# ---------------------------------------------------------------------------
# EXCEPTIONS
# ---------------------------------------------------------------------------

class SignalTrackerError(Exception):
    """Base exception for SignalTracker errors."""


# ---------------------------------------------------------------------------
# SIGNAL STATUSES
# ---------------------------------------------------------------------------

VALID_STATUSES = {
    "PENDING",
    "ENTRY_TOUCHED",
    "STOP_LOSS",
    "T1",
    "T2",
    "T3",
    "EXPIRED",
    "CANCELLED",
}

TERMINAL_STATUSES = {
    "STOP_LOSS",
    "T3",
    "EXPIRED",
    "CANCELLED",
}


# ---------------------------------------------------------------------------
# SIGNAL TRACKER
# ---------------------------------------------------------------------------

class SignalTracker:

    def __init__(
        self,
        history_file: Optional[str] = None,
        expiry_hours: int = DEFAULT_SIGNAL_EXPIRY_HOURS,
        max_history: int = 10000,
        project_root: Optional[Path] = None,
        duplicate_cooldown_minutes: int = (
            DEFAULT_DUPLICATE_COOLDOWN_MINUTES
        ),
    ):
        try:
            canonical_paths = get_canonical_data_paths(
                project_root=project_root,
                history_file=history_file,
            )
        except (CanonicalPathError, ValueError, TypeError) as exc:
            raise SignalTrackerError(
                f"Invalid canonical History path: {exc}"
            ) from exc

        self.project_root = canonical_paths.project_root
        self.history_file = canonical_paths.history_file
        self.backup_file = canonical_paths.history_backup_file

        try:
            self.expiry_hours = max(1, int(expiry_hours))
            self.max_history = max(100, int(max_history))
            self.duplicate_cooldown_minutes = int(
                duplicate_cooldown_minutes
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise SignalTrackerError(
                f"Invalid tracker configuration: {exc}"
            ) from exc

        if self.duplicate_cooldown_minutes < 0:
            raise SignalTrackerError(
                "duplicate_cooldown_minutes cannot be negative."
            )

        self._lock = threading.RLock()

        self.history: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "file_version": FILE_VERSION,
            "updated_at": self._now_iso(),
            "signals": [],
        }

        self._load_history()

    # -----------------------------------------------------------------------
    # TIME AND VALIDATION
    # -----------------------------------------------------------------------

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _parse_datetime(value: Any) -> Optional[datetime]:
        if value is None:
            return None

        try:
            if isinstance(value, datetime):
                dt = value

            elif isinstance(value, bool):
                return None

            elif isinstance(value, (int, float)):
                timestamp = float(value)

                if not math.isfinite(timestamp):
                    return None

                if timestamp > 10_000_000_000:
                    timestamp /= 1000.0

                dt = datetime.fromtimestamp(
                    timestamp,
                    tz=timezone.utc,
                )

            elif isinstance(value, str):
                text = value.strip()

                if not text:
                    return None

                try:
                    numeric = float(text)

                    if math.isfinite(numeric):
                        return SignalTracker._parse_datetime(
                            numeric
                        )

                except ValueError:
                    pass

                dt = datetime.fromisoformat(
                    text.replace("Z", "+00:00")
                )

            else:
                return None

            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)

            return dt.astimezone(timezone.utc)

        except (
            ValueError,
            TypeError,
            OverflowError,
            OSError,
        ):
            return None

    @staticmethod
    def _number(value: Any) -> Optional[float]:
        try:
            if isinstance(value, bool) or value is None:
                return None

            number = float(value)

            if not math.isfinite(number) or number <= 0:
                return None

            return number

        except (TypeError, ValueError, OverflowError):
            return None

    @staticmethod
    def _get(data: Any, *names: str, default=None):
        if isinstance(data, dict):
            for name in names:
                if name in data:
                    return data[name]

        else:
            for name in names:
                if hasattr(data, name):
                    return getattr(data, name)

        return default

    @staticmethod
    def _normalize_symbol(symbol: Any) -> str:
        return str(symbol or "").strip().upper()

    @staticmethod
    def _is_valid_spot_symbol(symbol: Any) -> bool:
        normalized = SignalTracker._normalize_symbol(symbol)

        if not normalized.endswith("USDT"):
            return False

        base_asset = normalized[:-4]

        if not base_asset:
            return False

        if not base_asset.isalnum():
            return False

        return True

    @staticmethod
    def _extract_price(data: Any, *names: str) -> Optional[float]:
        return SignalTracker._number(
            SignalTracker._get(data, *names)
        )

    # -----------------------------------------------------------------------
    # DUPLICATE DETECTION
    # -----------------------------------------------------------------------

    @staticmethod
    def _is_active_status(status: Any) -> bool:
        """
        Unknown or missing status is treated as active.
        """
        if not isinstance(status, str):
            return True

        normalized = status.strip().upper()

        if not normalized:
            return True

        return normalized not in TERMINAL_STATUSES

    def _terminal_completion_time(
        self,
        signal: dict[str, Any],
    ) -> Optional[datetime]:

        completed_at = self._parse_datetime(
            signal.get("completed_at")
        )

        if completed_at is not None:
            return completed_at

        return self._parse_datetime(
            signal.get("last_update_at")
        )

    def _is_duplicate_unlocked(
        self,
        target_symbol: str,
        current_time: datetime,
    ) -> tuple[bool, Optional[str], Optional[dict[str, Any]]]:
        """
        Internal duplicate check.

        Caller must hold self._lock.

        Returns:
            (is_duplicate, reason, matching_record)
        """

        if not self._is_valid_spot_symbol(target_symbol):
            return True, "INVALID_SYMBOL", None

        cooldown = timedelta(
            minutes=self.duplicate_cooldown_minutes
        )

        for signal in reversed(
            self.history.get("signals", [])
        ):
            if not isinstance(signal, dict):
                continue

            signal_symbol = self._normalize_symbol(
                signal.get("symbol")
            )

            if signal_symbol != target_symbol:
                continue

            status = signal.get("status")

            if self._is_active_status(status):
                return (
                    True,
                    "ACTIVE_SIGNAL_EXISTS",
                    signal,
                )

            normalized_status = str(status).strip().upper()

            if normalized_status not in TERMINAL_STATUSES:
                return (
                    True,
                    "UNKNOWN_SIGNAL_STATUS",
                    signal,
                )

            if self.duplicate_cooldown_minutes == 0:
                continue

            completed_at = self._terminal_completion_time(
                signal
            )

            if completed_at is None:
                return (
                    True,
                    "COOLDOWN_TIMESTAMP_MISSING",
                    signal,
                )

            elapsed = current_time - completed_at

            if elapsed < timedelta(0):
                return (
                    True,
                    "COOLDOWN_TIMESTAMP_IN_FUTURE",
                    signal,
                )

            if elapsed < cooldown:
                return (
                    True,
                    "COOLDOWN_ACTIVE",
                    signal,
                )

        return False, None, None

    def has_active_signal(
        self,
        symbol: Any,
        timeframe: Optional[str] = None,
    ) -> bool:

        target_symbol = self._normalize_symbol(symbol)

        if not self._is_valid_spot_symbol(target_symbol):
            return True

        with self._lock:
            for signal in self.history.get("signals", []):
                if not isinstance(signal, dict):
                    continue

                if (
                    self._normalize_symbol(signal.get("symbol"))
                    != target_symbol
                ):
                    continue

                if self._is_active_status(
                    signal.get("status")
                ):
                    return True

        return False

    def is_duplicate(
        self,
        symbol: Any,
        timeframe: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> bool:

        target_symbol = self._normalize_symbol(symbol)

        if not self._is_valid_spot_symbol(target_symbol):
            return True

        if now is None:
            current_time = self._now()
        else:
            current_time = self._parse_datetime(now)

            if current_time is None:
                raise SignalTrackerError(
                    "Invalid duplicate-check timestamp."
                )

        with self._lock:
            duplicate, _, _ = self._is_duplicate_unlocked(
                target_symbol,
                current_time,
            )

            return duplicate

    def check_duplicate(
        self,
        symbol: Any,
        timeframe: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> bool:

        return self.is_duplicate(
            symbol=symbol,
            timeframe=timeframe,
            now=now,
        )

    # -----------------------------------------------------------------------
    # FILE STORAGE
    # -----------------------------------------------------------------------

    def _empty_history(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "file_version": FILE_VERSION,
            "updated_at": self._now_iso(),
            "signals": [],
        }

    def _validate_history(self, data: Any) -> dict[str, Any]:

        if not isinstance(data, dict):
            raise SignalTrackerError(
                "History file must contain a JSON object."
            )

        signals = data.get("signals")

        if not isinstance(signals, list):
            raise SignalTrackerError(
                "History file has an invalid signals list."
            )

        valid_signals = []

        for signal in signals:
            if not isinstance(signal, dict):
                continue

            signal_id = signal.get("signal_id")
            symbol = signal.get("symbol")

            if not signal_id or not symbol:
                continue

            valid_signals.append(signal)

        return {
            "schema_version": SCHEMA_VERSION,
            "file_version": FILE_VERSION,
            "updated_at": data.get(
                "updated_at",
                self._now_iso(),
            ),
            "signals": valid_signals[-self.max_history:],
        }

    def _load_history(self) -> None:

        with self._lock:

            if not self.history_file.exists():
                self.history = self._empty_history()
                return

            try:
                with self.history_file.open(
                    "r",
                    encoding="utf-8",
                ) as file:
                    data = json.load(file)

                self.history = self._validate_history(data)

            except Exception as primary_error:

                LOGGER.error(
                    "Signal history could not be loaded: %s",
                    primary_error,
                )

                try:
                    if not self.backup_file.exists():
                        raise SignalTrackerError(
                            "No backup history available."
                        )

                    with self.backup_file.open(
                        "r",
                        encoding="utf-8",
                    ) as file:
                        backup_data = json.load(file)

                    self.history = self._validate_history(
                        backup_data
                    )

                    LOGGER.warning(
                        "Signal history recovered from backup."
                    )

                except Exception as backup_error:

                    LOGGER.error(
                        "Backup recovery failed: %s",
                        backup_error,
                    )

                    raise SignalTrackerError(
                        "History and backup are unreadable. "
                        "Preserve the files and investigate before "
                        "starting a fresh history."
                    ) from backup_error

    def _save_history(self) -> None:

        self.history["updated_at"] = self._now_iso()

        self.history["signals"] = self.history[
            "signals"
        ][-self.max_history:]

        self.history_file.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        temp_file = self.history_file.with_suffix(
            self.history_file.suffix + ".tmp"
        )

        try:
            with temp_file.open(
                "w",
                encoding="utf-8",
            ) as file:

                json.dump(
                    self.history,
                    file,
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                )

                file.flush()
                os.fsync(file.fileno())

            if self.history_file.exists():
                shutil.copy2(
                    self.history_file,
                    self.backup_file,
                )

            os.replace(
                temp_file,
                self.history_file,
            )

        except Exception as exc:

            try:
                if temp_file.exists():
                    temp_file.unlink()
            except OSError:
                pass

            raise SignalTrackerError(
                f"Could not save signal history: {exc}"
            ) from exc

    # -----------------------------------------------------------------------
    # SIGNAL NORMALIZATION
    # -----------------------------------------------------------------------

    def _extract_signal_data(self, signal: Any) -> dict[str, Any]:

        symbol = self._normalize_symbol(
            self._get(signal, "symbol")
        )

        direction = str(
            self._get(
                signal,
                "direction",
                "side",
                default="BUY",
            )
        ).upper()

        if direction not in {"BUY", "LONG"}:
            raise SignalTrackerError(
                "Only Spot BUY signals are supported."
            )

        if not self._is_valid_spot_symbol(symbol):
            raise SignalTrackerError(
                "Only valid Binance Spot USDT pairs are supported."
            )

        entry = self._extract_price(
            signal,
            "entry",
            "entry_price",
        )

        stop = self._extract_price(
            signal,
            "stop_loss",
            "stop",
            "sl",
        )

        targets = self._get(
            signal,
            "targets",
            default={},
        )

        t1 = self._extract_price(
            targets,
            "t1",
            "target_1",
        ) or self._extract_price(
            signal,
            "target_1",
            "t1",
        )

        t2 = self._extract_price(
            targets,
            "t2",
            "target_2",
        ) or self._extract_price(
            signal,
            "target_2",
            "t2",
        )

        t3 = self._extract_price(
            targets,
            "t3",
            "target_3",
        ) or self._extract_price(
            signal,
            "target_3",
            "t3",
        )

        if None in (entry, stop, t1, t2, t3):
            raise SignalTrackerError(
                "Entry, Stop Loss and all three targets are required."
            )

        if not stop < entry < t1 < t2 < t3:
            raise SignalTrackerError(
                "Invalid BUY price structure. "
                "Required: SL < Entry < T1 < T2 < T3."
            )

        timeframe = str(
            self._get(
                signal,
                "timeframe",
                default="UNKNOWN",
            )
        ).upper()

        strategy = str(
            self._get(
                signal,
                "strategy",
                default="UNKNOWN",
            )
        )

        created_at = self._parse_datetime(
            self._get(
                signal,
                "created_at",
                "timestamp",
            )
        ) or self._now()

        expiry_at = self._parse_datetime(
            self._get(signal, "expiry_at")
        )

        if expiry_at is None:
            expiry_at = created_at + timedelta(
                hours=self.expiry_hours
            )

        supplied_id = self._get(
            signal,
            "signal_id",
            "id",
        )

        if supplied_id:
            signal_id = str(supplied_id)
        else:
            identity = (
                f"{symbol}|{timeframe}|{strategy}|"
                f"{created_at.isoformat()}|{entry}"
            )

            signal_id = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    identity,
                )
            )

        return {
            "signal_id": signal_id,
            "symbol": symbol,
            "direction": "BUY",
            "timeframe": timeframe,
            "strategy": strategy,
            "entry": entry,
            "stop_loss": stop,
            "target_1": t1,
            "target_2": t2,
            "target_3": t3,
            "created_at": created_at.isoformat(),
            "expiry_at": expiry_at.isoformat(),
        }

    # -----------------------------------------------------------------------
    # REGISTER SIGNAL
    # -----------------------------------------------------------------------

    def register_signal(self, signal: Any) -> dict[str, Any]:
        """
        Register a signal with atomic symbol-wide duplicate protection.

        The following operations are serialized under one RLock:
        1. Duplicate signal_id check.
        2. Symbol-wide active/cooldown check.
        3. Append new signal.
        4. Persist History.

        This protects concurrent threads using this tracker instance.
        It does not provide cross-process file locking.
        """

        normalized = self._extract_signal_data(signal)

        with self._lock:

            existing = self._find_signal(
                normalized["signal_id"]
            )

            if existing is not None:
                return {
                    "success": True,
                    "duplicate": True,
                    "reason": "DUPLICATE_SIGNAL_ID",
                    "signal": copy.deepcopy(existing),
                }

            duplicate, reason, matching_record = (
                self._is_duplicate_unlocked(
                    normalized["symbol"],
                    self._now(),
                )
            )

            if duplicate:
                return {
                    "success": False,
                    "duplicate": True,
                    "reason": reason or "DUPLICATE_SIGNAL",
                    "signal": (
                        copy.deepcopy(matching_record)
                        if matching_record is not None
                        else None
                    ),
                }

            record = {
                **normalized,
                "status": "PENDING",
                "entry_touched_at": None,
                "entry_reference_price": None,
                "reached_targets": [],
                "stop_loss_at": None,
                "last_processed_candle": None,
                "max_price_seen": None,
                "min_price_seen": None,
                "last_price": None,
                "last_update_at": self._now_iso(),
                "completed_at": None,
                "actual_fill_confirmed": False,
                "realized_pnl_usdt": None,
                "notes": [
                    "Signal tracking only. No real order execution."
                ],
            }

            self.history["signals"].append(record)

            try:
                self._save_history()

            except Exception:

                for index in range(
                    len(self.history["signals"]) - 1,
                    -1,
                    -1,
                ):
                    candidate = self.history["signals"][index]

                    if (
                        isinstance(candidate, dict)
                        and candidate.get("signal_id")
                        == normalized["signal_id"]
                    ):
                        self.history["signals"].pop(index)
                        break

                raise

            return {
                "success": True,
                "duplicate": False,
                "signal": copy.deepcopy(record),
            }

    # -----------------------------------------------------------------------
    # SIGNAL LOOKUP
    # -----------------------------------------------------------------------

    def _find_signal(
        self,
        signal_id: str,
    ) -> Optional[dict[str, Any]]:

        for signal in self.history["signals"]:
            if signal.get("signal_id") == signal_id:
                return signal

        return None

    def get_signal(
        self,
        signal_id: str,
    ) -> Optional[dict[str, Any]]:

        with self._lock:
            signal = self._find_signal(signal_id)

            return (
                copy.deepcopy(signal)
                if signal is not None
                else None
            )

    def get_history(
        self,
        symbol: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[dict[str, Any]]:

        with self._lock:

            records = self.history["signals"]

            if symbol:
                target_symbol = self._normalize_symbol(symbol)

                records = [
                    item for item in records
                    if item.get("symbol") == target_symbol
                ]

            if status:
                target_status = str(status).upper()

                records = [
                    item for item in records
                    if item.get("status") == target_status
                ]

            return copy.deepcopy(records)

    # -----------------------------------------------------------------------
    # CANDLE VALIDATION
    # -----------------------------------------------------------------------

    def _normalize_candle(
        self,
        candle: Any,
    ) -> Optional[dict[str, Any]]:

        is_closed = self._get(
            candle,
            "is_closed",
            "closed",
            default=False,
        )

        if is_closed is not True:
            return None

        high = self._extract_price(candle, "high")
        low = self._extract_price(candle, "low")
        close = self._extract_price(candle, "close")

        open_time = self._parse_datetime(
            self._get(
                candle,
                "open_time",
                "openTime",
                "timestamp",
            )
        )

        close_time = self._parse_datetime(
            self._get(
                candle,
                "close_time",
                "closeTime",
            )
        )

        if close_time is None:
            close_time = open_time

        if None in (high, low, close):
            return None

        if low > high or not low <= close <= high:
            return None

        if open_time is None or close_time is None:
            return None

        if close_time < open_time:
            return None

        return {
            "open_time": open_time,
            "close_time": close_time,
            "high": high,
            "low": low,
            "close": close,
        }

    # -----------------------------------------------------------------------
    # CANDLE PROCESSING
    # -----------------------------------------------------------------------

    def _update_price_extremes(
        self,
        signal: dict[str, Any],
        candle: dict[str, Any],
    ) -> None:

        high = candle["high"]
        low = candle["low"]

        old_high = signal.get("max_price_seen")
        old_low = signal.get("min_price_seen")

        signal["max_price_seen"] = (
            max(old_high, high)
            if old_high is not None
            else high
        )

        signal["min_price_seen"] = (
            min(old_low, low)
            if old_low is not None
            else low
        )

        signal["last_price"] = candle["close"]

    def _mark_terminal(
        self,
        signal: dict[str, Any],
        status: str,
        candle_time: datetime,
    ) -> None:

        signal["status"] = status
        signal["completed_at"] = candle_time.isoformat()
        signal["last_update_at"] = self._now_iso()

        if status == "STOP_LOSS":
            signal["stop_loss_at"] = candle_time.isoformat()

    def _process_candle(
        self,
        signal: dict[str, Any],
        candle: dict[str, Any],
    ) -> bool:

        status = signal.get("status")

        if status in TERMINAL_STATUSES:
            return False

        close_time = candle["close_time"]
        candle_key = close_time.isoformat()

        previous_candle = self._parse_datetime(
            signal.get("last_processed_candle")
        )

        if previous_candle and close_time <= previous_candle:
            return False

        self._update_price_extremes(signal, candle)

        entry = signal["entry"]
        stop = signal["stop_loss"]

        high = candle["high"]
        low = candle["low"]

        changed = True

        expiry = self._parse_datetime(
            signal.get("expiry_at")
        )

        if expiry and close_time > expiry:
            self._mark_terminal(
                signal,
                "EXPIRED",
                close_time,
            )

            signal["last_processed_candle"] = candle_key
            return True

        if status == "PENDING":

            if low <= entry <= high:
                signal["status"] = "ENTRY_TOUCHED"

                signal["entry_touched_at"] = (
                    close_time.isoformat()
                )

                signal["entry_reference_price"] = entry

                signal["notes"].append(
                    "Entry price touched by a closed 1-minute candle. "
                    "Actual order fill is not confirmed."
                )

            else:
                signal["last_processed_candle"] = candle_key
                signal["last_update_at"] = self._now_iso()
                return True

        # Conservative priority: Stop Loss before targets.
        if low <= stop:
            self._mark_terminal(
                signal,
                "STOP_LOSS",
                close_time,
            )

            signal["last_processed_candle"] = candle_key
            return True

        reached = signal.get("reached_targets", [])

        target_levels = [
            ("T1", signal["target_1"]),
            ("T2", signal["target_2"]),
            ("T3", signal["target_3"]),
        ]

        for target_name, target_price in target_levels:

            if (
                target_name not in reached
                and high >= target_price
            ):
                reached.append(target_name)

                signal["notes"].append(
                    f"{target_name} touched by a closed "
                    "1-minute candle. Actual execution "
                    "is not confirmed."
                )

        signal["reached_targets"] = reached

        if "T3" in reached:
            self._mark_terminal(
                signal,
                "T3",
                close_time,
            )

        elif "T2" in reached:
            signal["status"] = "T2"

        elif "T1" in reached:
            signal["status"] = "T1"

        signal["last_processed_candle"] = candle_key
        signal["last_update_at"] = self._now_iso()

        return changed

    # -----------------------------------------------------------------------
    # UPDATE TRACKING
    # -----------------------------------------------------------------------

    def update_from_candles(
        self,
        symbol: str,
        candles: list[Any],
    ) -> dict[str, Any]:

        target_symbol = self._normalize_symbol(symbol)

        if not self._is_valid_spot_symbol(target_symbol):
            raise SignalTrackerError(
                "Only valid USDT Spot symbols are supported."
            )

        if not isinstance(candles, (list, tuple)):
            raise SignalTrackerError(
                "Candles must be a list or tuple."
            )

        normalized_candles = []

        for raw_candle in candles:
            candle = self._normalize_candle(raw_candle)

            if candle is not None:
                normalized_candles.append(candle)

        normalized_candles.sort(
            key=lambda item: item["close_time"]
        )

        updated = 0
        skipped = 0

        with self._lock:

            active_signals = [
                signal
                for signal in self.history["signals"]
                if signal.get("symbol") == target_symbol
                and signal.get("status") not in TERMINAL_STATUSES
            ]

            for signal in active_signals:

                signal_changed = False

                for candle in normalized_candles:

                    created = self._parse_datetime(
                        signal.get("created_at")
                    )

                    if created and candle["close_time"] < created:
                        continue

                    try:
                        changed = self._process_candle(
                            signal,
                            candle,
                        )

                        if changed:
                            signal_changed = True

                    except Exception:
                        LOGGER.exception(
                            "Signal update failed: %s",
                            signal.get("signal_id"),
                        )

                        skipped += 1
                        break

                    if signal.get("status") in TERMINAL_STATUSES:
                        break

                if signal_changed:
                    updated += 1

            if updated:
                self._save_history()

        return {
            "symbol": target_symbol,
            "candles_received": len(candles),
            "closed_candles": len(normalized_candles),
            "signals_checked": len(active_signals),
            "signals_updated": updated,
            "errors": skipped,
        }

    # -----------------------------------------------------------------------
    # EXPIRE SIGNALS
    # -----------------------------------------------------------------------

    def expire_old_signals(
        self,
        now: Optional[datetime] = None,
    ) -> int:

        current_time = (
            self._parse_datetime(now)
            if now is not None
            else self._now()
        )

        if current_time is None:
            raise SignalTrackerError(
                "Invalid expiry-check timestamp."
            )

        expired_count = 0

        with self._lock:

            for signal in self.history["signals"]:

                if signal.get("status") in TERMINAL_STATUSES:
                    continue

                expiry = self._parse_datetime(
                    signal.get("expiry_at")
                )

                if expiry and current_time >= expiry:

                    signal["status"] = "EXPIRED"
                    signal["completed_at"] = (
                        current_time.isoformat()
                    )
                    signal["last_update_at"] = (
                        self._now_iso()
                    )

                    expired_count += 1

            if expired_count:
                self._save_history()

        return expired_count

    # -----------------------------------------------------------------------
    # CANCEL SIGNAL
    # -----------------------------------------------------------------------

    def cancel_signal(
        self,
        signal_id: str,
        reason: str = "Cancelled manually.",
    ) -> bool:

        with self._lock:

            signal = self._find_signal(signal_id)

            if signal is None:
                return False

            if signal.get("status") in TERMINAL_STATUSES:
                return False

            completed_at = self._now_iso()

            signal["status"] = "CANCELLED"
            signal["completed_at"] = completed_at
            signal["last_update_at"] = completed_at

            signal["notes"].append(
                str(reason)
            )

            self._save_history()

            return True

    # -----------------------------------------------------------------------
    # SUMMARY
    # -----------------------------------------------------------------------

    def get_summary(self) -> dict[str, Any]:

        with self._lock:

            signals = self.history["signals"]

            counts = {
                status: 0
                for status in VALID_STATUSES
            }

            for signal in signals:
                status = signal.get("status")

                if status in counts:
                    counts[status] += 1

            total = len(signals)

            return {
                "total_signals": total,
                "status_counts": counts,
                "entry_touched": sum(
                    1
                    for signal in signals
                    if signal.get("entry_touched_at")
                ),
                "target_1_reached": sum(
                    1
                    for signal in signals
                    if "T1" in signal.get(
                        "reached_targets",
                        [],
                    )
                ),
                "target_2_reached": sum(
                    1
                    for signal in signals
                    if "T2" in signal.get(
                        "reached_targets",
                        [],
                    )
                ),
                "target_3_reached": sum(
                    1
                    for signal in signals
                    if "T3" in signal.get(
                        "reached_targets",
                        [],
                    )
                ),
                "actual_fills_confirmed": sum(
                    1
                    for signal in signals
                    if signal.get(
                        "actual_fill_confirmed",
                        False,
                    )
                ),
                "realized_pnl_available": False,
                "updated_at": self.history.get(
                    "updated_at"
                ),
            }

    # -----------------------------------------------------------------------
    # EXPORT
    # -----------------------------------------------------------------------

    def export_history(self) -> dict[str, Any]:

        with self._lock:
            return copy.deepcopy(self.history)
