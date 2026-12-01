
"""
File: signal_analytics.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.1.0

Purpose:
- Analyze the canonical signal history file.
- Generate 24-hour and all-time performance statistics.
- Calculate entry-touch, target and stop-loss rates.
- Separate decisive outcomes from unresolved/expired signals.
- Group results by symbol, timeframe and strategy.
- Save analytics using atomic JSON writes and backups.
- Use canonical project paths shared with signal_tracker.py.

Important:
- Entry touch is not an actual trade fill.
- Target touch is not a confirmed sell execution.
- No fabricated realized PNL.
- No Futures. No Margin. No order execution.
- Analytics snapshot uses history updated_at by default.
- No silent current-time fallback.
- Source history is read-only.
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import tempfile

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from canonical_paths import (
    CanonicalPathError,
    get_canonical_data_paths,
)


LOGGER = logging.getLogger(__name__)

FILE_VERSION = "4.1.0"
SCHEMA_VERSION = 1

DECISIVE_OUTCOMES = {
    "T3",
    "STOP_LOSS",
}

VALID_STATUSES = {
    "PENDING",
    "ENTRY_TOUCHED",
    "T1",
    "T2",
    "T3",
    "STOP_LOSS",
    "EXPIRED",
    "CANCELLED",
}


class AnalyticsError(Exception):
    """Analytics processing error."""


class SignalAnalytics:
    """
    Read-only signal performance analytics.

    Default input:
        signal_history.json

    Default output:
        signal_analytics.json

    Paths are resolved through canonical_paths.py.

    Path precedence:
        1. Explicit constructor argument.
        2. Environment variable.
        3. Canonical project-root default.

    The source history is never modified.
    """

    def __init__(
        self,
        history_file: Optional[str | Path] = None,
        output_file: Optional[str | Path] = None,
        window_hours: int = 24,
        project_root: Optional[Path] = None,
    ):
        try:
            canonical_paths = get_canonical_data_paths(
                project_root=project_root,
                history_file=history_file,
                analytics_file=output_file,
            )

        except CanonicalPathError as exc:
            raise AnalyticsError(
                f"Invalid canonical data paths: {exc}"
            ) from exc

        self.project_root = canonical_paths.project_root

        self.history_file = canonical_paths.history_file

        self.output_file = canonical_paths.analytics_file

        self.backup_file = (
            canonical_paths.analytics_backup_file
        )

        try:
            self.window_hours = max(
                1,
                int(window_hours),
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise AnalyticsError(
                "window_hours must be a valid integer."
            ) from exc

    # --------------------------------------------------
    # TIME
    # --------------------------------------------------

    @staticmethod
    def _now() -> datetime:
        """
        Return current UTC time.

        This helper is retained for backward compatibility.
        It is not used as an automatic report snapshot fallback.
        """
        return datetime.now(timezone.utc)

    @staticmethod
    def _iso(dt: datetime) -> str:
        return dt.astimezone(timezone.utc).isoformat()

    @staticmethod
    def _parse_time(value: Any) -> Optional[datetime]:
        if value is None:
            return None

        try:
            if isinstance(value, datetime):
                dt = value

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
                value = value.strip()

                if not value:
                    return None

                if value.replace(".", "", 1).isdigit():
                    return SignalAnalytics._parse_time(
                        float(value)
                    )

                dt = datetime.fromisoformat(
                    value.replace("Z", "+00:00")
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

    # --------------------------------------------------
    # SAFE DATA ACCESS
    # --------------------------------------------------

    @staticmethod
    def _safe_number(value: Any) -> Optional[float]:
        try:
            if isinstance(value, bool) or value is None:
                return None

            number = float(value)

            if not math.isfinite(number):
                return None

            return number

        except (ValueError, TypeError, OverflowError):
            return None

    @staticmethod
    def _safe_percent(
        numerator: int,
        denominator: int,
    ) -> Optional[float]:

        if denominator <= 0:
            return None

        return round(
            (numerator / denominator) * 100,
            2,
        )

    @staticmethod
    def _normalize_text(
        value: Any,
        default: str = "UNKNOWN",
    ) -> str:

        if value is None:
            return default

        text = str(value).strip()

        return text if text else default

    # --------------------------------------------------
    # LOAD SOURCE HISTORY
    # --------------------------------------------------

    def load_history(self) -> dict[str, Any]:

        if not self.history_file.exists():
            raise AnalyticsError(
                f"History file not found: {self.history_file}"
            )

        try:
            with self.history_file.open(
                "r",
                encoding="utf-8",
            ) as file:
                data = json.load(file)

        except json.JSONDecodeError as exc:
            raise AnalyticsError(
                f"History JSON is corrupted: {exc}"
            ) from exc

        except OSError as exc:
            raise AnalyticsError(
                f"Could not read history file: {exc}"
            ) from exc

        if not isinstance(data, dict):
            raise AnalyticsError(
                "History root must be a JSON object."
            )

        signals = data.get("signals")

        if not isinstance(signals, list):
            raise AnalyticsError(
                "History does not contain a valid signals list."
            )

        valid_signals = []

        for item in signals:

            if not isinstance(item, dict):
                continue

            if not item.get("signal_id"):
                continue

            if not item.get("symbol"):
                continue

            valid_signals.append(item)

        return {
            "signals": valid_signals,
            "source_updated_at": data.get("updated_at"),
            "source_schema_version": data.get(
                "schema_version"
            ),
        }

    # --------------------------------------------------
    # SIGNAL NORMALIZATION
    # --------------------------------------------------

    def _normalize_signal(
        self,
        signal: dict[str, Any],
    ) -> Optional[dict[str, Any]]:

        created_at = self._parse_time(
            signal.get("created_at")
        )

        if created_at is None:
            return None

        status = self._normalize_text(
            signal.get("status")
        ).upper()

        if status not in VALID_STATUSES:
            status = "UNKNOWN"

        entry_touched_at = self._parse_time(
            signal.get("entry_touched_at")
        )

        completed_at = self._parse_time(
            signal.get("completed_at")
        )

        reached = signal.get("reached_targets", [])

        if not isinstance(reached, list):
            reached = []

        reached = {
            str(item).upper()
            for item in reached
        }

        # Recover milestone information from status
        # if an older record does not contain reached_targets.
        if status in {"T1", "T2", "T3"}:
            reached.add("T1")

        if status in {"T2", "T3"}:
            reached.add("T2")

        if status == "T3":
            reached.add("T3")

        actual_fill = (
            signal.get("actual_fill_confirmed") is True
        )

        return {
            "signal_id": str(signal["signal_id"]),
            "symbol": self._normalize_text(
                signal.get("symbol")
            ).upper(),
            "timeframe": self._normalize_text(
                signal.get("timeframe")
            ).upper(),
            "strategy": self._normalize_text(
                signal.get("strategy")
            ),
            "created_at": created_at,
            "entry_touched_at": entry_touched_at,
            "completed_at": completed_at,
            "status": status,
            "reached_targets": reached,
            "entry_touched": (
                entry_touched_at is not None
                or status in {
                    "ENTRY_TOUCHED",
                    "T1",
                    "T2",
                    "T3",
                    "STOP_LOSS",
                }
                or bool(reached)
            ),
            "actual_fill_confirmed": actual_fill,
            "realized_pnl_usdt": self._safe_number(
                signal.get("realized_pnl_usdt")
            ),
        }

    def normalize_signals(
        self,
        signals: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:

        normalized = []
        seen_ids = set()

        for raw in signals:

            item = self._normalize_signal(raw)

            if item is None:
                continue

            signal_id = item["signal_id"]

            if signal_id in seen_ids:
                LOGGER.warning(
                    "Duplicate signal ID skipped: %s",
                    signal_id,
                )
                continue

            seen_ids.add(signal_id)
            normalized.append(item)

        normalized.sort(
            key=lambda item: item["created_at"]
        )

        return normalized

    # --------------------------------------------------
    # CORE STATISTICS
    # --------------------------------------------------

    def _calculate_statistics(
        self,
        signals: list[dict[str, Any]],
    ) -> dict[str, Any]:

        total = len(signals)

        status_counts = {
            status: 0
            for status in VALID_STATUSES
        }

        status_counts["UNKNOWN"] = 0

        for signal in signals:
            status = signal["status"]

            if status not in status_counts:
                status = "UNKNOWN"

            status_counts[status] += 1

        entry_touched = sum(
            1
            for signal in signals
            if signal["entry_touched"]
        )

        t1_count = sum(
            1
            for signal in signals
            if "T1" in signal["reached_targets"]
        )

        t2_count = sum(
            1
            for signal in signals
            if "T2" in signal["reached_targets"]
        )

        t3_count = sum(
            1
            for signal in signals
            if "T3" in signal["reached_targets"]
        )

        stop_count = status_counts["STOP_LOSS"]

        expired_count = status_counts["EXPIRED"]

        cancelled_count = status_counts["CANCELLED"]

        pending_count = status_counts["PENDING"]

        unresolved_after_entry = sum(
            1
            for signal in signals
            if (
                signal["entry_touched"]
                and signal["status"] not in DECISIVE_OUTCOMES
                and signal["status"] not in {
                    "EXPIRED",
                    "CANCELLED",
                }
            )
        )

        decisive = t3_count + stop_count

        wins = t3_count
        losses = stop_count

        win_rate = self._safe_percent(
            wins,
            decisive,
        )

        loss_rate = self._safe_percent(
            losses,
            decisive,
        )

        entry_rate = self._safe_percent(
            entry_touched,
            total,
        )

        t1_rate = self._safe_percent(
            t1_count,
            entry_touched,
        )

        t2_rate = self._safe_percent(
            t2_count,
            entry_touched,
        )

        t3_rate = self._safe_percent(
            t3_count,
            entry_touched,
        )

        stop_rate = self._safe_percent(
            stop_count,
            entry_touched,
        )

        actual_fill_count = sum(
            1
            for signal in signals
            if signal["actual_fill_confirmed"]
        )

        actual_pnl_values = [
            signal["realized_pnl_usdt"]
            for signal in signals
            if (
                signal["actual_fill_confirmed"]
                and signal["realized_pnl_usdt"] is not None
            )
        ]

        actual_pnl_total = (
            round(sum(actual_pnl_values), 8)
            if actual_pnl_values
            else None
        )

        return {
            "total_signals": total,

            "entry_touched": entry_touched,
            "entry_touch_rate_percent": entry_rate,

            "pending": pending_count,
            "expired": expired_count,
            "cancelled": cancelled_count,

            "t1_reached": t1_count,
            "t2_reached": t2_count,
            "t3_reached": t3_count,
            "stop_loss": stop_count,

            "t1_rate_after_entry_percent": t1_rate,
            "t2_rate_after_entry_percent": t2_rate,
            "t3_rate_after_entry_percent": t3_rate,
            "stop_loss_rate_after_entry_percent": stop_rate,

            "decisive_outcomes": decisive,
            "wins_t3": wins,
            "losses_stop_loss": losses,

            "win_rate_percent": win_rate,
            "loss_rate_percent": loss_rate,

            "unresolved_after_entry": unresolved_after_entry,

            "actual_fills_confirmed": actual_fill_count,

            "realized_pnl_usdt": actual_pnl_total,
            "realized_pnl_data_available": (
                actual_pnl_total is not None
            ),

            "status_counts": status_counts,

            "win_rate_definition": (
                "T3 / (T3 + STOP_LOSS). "
                "Expired, cancelled, pending, T1 and T2 "
                "are not counted as decisive wins or losses."
            ),

            "pnl_note": (
                "Realized PNL requires confirmed actual fills "
                "and recorded realized PNL values. "
                "Target touches are not sell executions."
            ),
        }

    # --------------------------------------------------
    # GROUPED ANALYTICS
    # --------------------------------------------------

    def _group_statistics(
        self,
        signals: list[dict[str, Any]],
        field: str,
    ) -> dict[str, Any]:

        groups = defaultdict(list)

        for signal in signals:
            key = signal.get(field, "UNKNOWN")
            groups[str(key)].append(signal)

        result = {}

        for key in sorted(groups):
            result[key] = self._calculate_statistics(
                groups[key]
            )

        return result

    # --------------------------------------------------
    # TIME WINDOW
    # --------------------------------------------------

    def _select_window(
        self,
        signals: list[dict[str, Any]],
        start: datetime,
        end: datetime,
    ) -> list[dict[str, Any]]:

        return [
            signal
            for signal in signals
            if start <= signal["created_at"] <= end
        ]

    # --------------------------------------------------
    # FULL REPORT
    # --------------------------------------------------

    def generate_report(
        self,
        now: Optional[datetime] = None,
    ) -> dict[str, Any]:

        # Load source first. The source timestamp is the
        # default snapshot reference when explicit now is absent.
        source = self.load_history()

        if now is not None:
            snapshot_time = self._parse_time(now)
            snapshot_time_source = "explicit"
        else:
            snapshot_time = self._parse_time(
                source.get("source_updated_at")
            )
            snapshot_time_source = "history_updated_at"

        # Never silently use the machine's current time.
        if snapshot_time is None:
            raise AnalyticsError(
                "Cannot determine a reliable analytics snapshot. "
                "Provide a valid explicit 'now' value or ensure "
                "signal_history.json contains a valid updated_at "
                "timestamp. Current-time fallback is disabled."
            )

        signals = self.normalize_signals(
            source["signals"]
        )

        # Exclude every signal created after the snapshot.
        snapshot_signals = [
            signal
            for signal in signals
            if signal["created_at"] <= snapshot_time
        ]

        window_start = snapshot_time - timedelta(
            hours=self.window_hours
        )

        recent_signals = self._select_window(
            snapshot_signals,
            window_start,
            snapshot_time,
        )

        all_time_signals = snapshot_signals

        recent_stats = self._calculate_statistics(
            recent_signals
        )

        all_time_stats = self._calculate_statistics(
            all_time_signals
        )

        report = {
            "schema_version": SCHEMA_VERSION,
            "file_version": FILE_VERSION,

            "generated_at": self._iso(snapshot_time),

            "snapshot": {
                "start": self._iso(window_start),
                "end": self._iso(snapshot_time),
                "window_hours": self.window_hours,
                "timezone": "UTC",
            },

            "source": {
                "file": self.history_file.name,
                "updated_at": source["source_updated_at"],
                "snapshot_timestamp": self._iso(snapshot_time),
                "snapshot_timestamp_source": snapshot_time_source,
                "schema_version": source[
                    "source_schema_version"
                ],
                "signals_read": len(source["signals"]),
                "valid_unique_signals": len(signals),
                "signals_in_snapshot": len(snapshot_signals),
            },

            "last_24h": {
                "statistics": recent_stats,

                "by_symbol": self._group_statistics(
                    recent_signals,
                    "symbol",
                ),

                "by_timeframe": self._group_statistics(
                    recent_signals,
                    "timeframe",
                ),

                "by_strategy": self._group_statistics(
                    recent_signals,
                    "strategy",
                ),
            },

            "all_time": {
                "statistics": all_time_stats,

                "by_symbol": self._group_statistics(
                    all_time_signals,
                    "symbol",
                ),

                "by_timeframe": self._group_statistics(
                    all_time_signals,
                    "timeframe",
                ),

                "by_strategy": self._group_statistics(
                    all_time_signals,
                    "strategy",
                ),
            },

            "data_integrity": {
                "source_history_modified": False,
                "actual_trade_execution": False,
                "target_touch_means_fill": False,
                "entry_touch_means_fill": False,
                "estimated_pnl_reported_as_realized": False,
                "unknown_or_missing_data_fabricated": False,
                "history_updated_at_used_as_default_snapshot": (
                    snapshot_time_source == "history_updated_at"
                ),
                "current_time_fallback_used": False,
                "future_signals_excluded": True,
            },
        }

        return report

    # --------------------------------------------------
    # SAVE REPORT
    # --------------------------------------------------

    def save_report(
        self,
        report: dict[str, Any],
    ) -> str:

        if not isinstance(report, dict):
            raise AnalyticsError(
                "Report must be a dictionary."
            )

        self.output_file.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        temp_path = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(self.output_file.parent),
                prefix=self.output_file.name + ".",
                suffix=".tmp",
                delete=False,
            ) as temp_file:

                temp_path = Path(temp_file.name)

                json.dump(
                    report,
                    temp_file,
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                )

                temp_file.flush()
                os.fsync(temp_file.fileno())

            if self.output_file.exists():
                shutil.copy2(
                    self.output_file,
                    self.backup_file,
                )

            os.replace(
                temp_path,
                self.output_file,
            )

            return str(self.output_file)

        except Exception as exc:

            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

            raise AnalyticsError(
                f"Could not save analytics report: {exc}"
            ) from exc

    # --------------------------------------------------
    # RUN
    # --------------------------------------------------

    def run(
        self,
        now: Optional[datetime] = None,
    ) -> dict[str, Any]:

        report = self.generate_report(now=now)

        output_path = self.save_report(report)

        LOGGER.info(
            "Signal analytics generated: %s",
            output_path,
        )

        return report


# ------------------------------------------------------
# SIMPLE PROGRAMMATIC ENTRY POINT
# ------------------------------------------------------

def run_analytics(
    history_file: Optional[str | Path] = None,
    output_file: Optional[str | Path] = None,
    window_hours: int = 24,
    project_root: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Run analytics using canonical paths.

    Explicit paths override environment variables.
    If paths are omitted, canonical environment/default
    configuration is used.

    Existing positional calls remain compatible.
    """

    engine = SignalAnalytics(
        history_file=history_file,
        output_file=output_file,
        window_hours=window_hours,
        project_root=project_root,
    )

    return engine.run()
