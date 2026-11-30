
"""
File: scanner.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1
Python: 3.11+

Purpose:
- Sequential scanner orchestration.
- Strict stage-output validation.
- Spot USDT BUY-only restrictions.
- Non-overlapping scan execution.
- Structured results and stage diagnostics.

No trade execution is performed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Callable, Optional
import logging
import time
import traceback


@dataclass
class StageResult:
    name: str
    success: bool
    duration_seconds: float
    message: str = ""
    output_count: int = 0


@dataclass
class ScannerResult:
    success: bool
    status: str
    started_at: str
    finished_at: str
    duration_seconds: float

    total_market_symbols: int = 0
    selected_candidates: int = 0
    analyzed_candidates: int = 0
    validated_candidates: int = 0

    final_signals: list[Any] = field(default_factory=list)
    stages: list[StageResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(
                self.duration_seconds, 3
            ),
            "total_market_symbols": self.total_market_symbols,
            "selected_candidates": self.selected_candidates,
            "analyzed_candidates": self.analyzed_candidates,
            "validated_candidates": self.validated_candidates,
            "final_signals": [
                item.to_dict()
                if callable(getattr(item, "to_dict", None))
                else item
                for item in self.final_signals
            ],
            "stages": [
                {
                    "name": stage.name,
                    "success": stage.success,
                    "duration_seconds": round(
                        stage.duration_seconds, 3
                    ),
                    "message": stage.message,
                    "output_count": stage.output_count,
                }
                for stage in self.stages
            ],
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


class ScannerError(Exception):
    """Critical scanner orchestration error."""


class Scanner:
    VERSION = "4.0.1"

    REQUIRED_STAGES = (
        "fetch_market",
        "select_coins",
        "filter_market",
        "analyze_btc",
        "analyze_candidates",
        "build_entries",
        "calculate_risk",
        "validate_signals",
        "rank_signals",
    )

    STAGE_OUTPUTS = {
        "fetch_market": "market_data",
        "select_coins": "selected_candidates",
        "filter_market": "filtered_candidates",
        "analyze_btc": "btc_regime",
        "analyze_candidates": "analysis_results",
        "build_entries": "entry_plans",
        "calculate_risk": "risk_results",
        "validate_signals": "validated_signals",
        "rank_signals": "ranked_signals",
    }

    LIST_OUTPUTS = {
        "selected_candidates",
        "filtered_candidates",
        "analysis_results",
        "entry_plans",
        "risk_results",
        "validated_signals",
        "ranked_signals",
    }

    def __init__(
        self,
        stage_handlers: dict[str, Callable],
        *,
        logger: Optional[logging.Logger] = None,
        max_signals: int = 3,
        fail_on_missing_stage: bool = True,
    ) -> None:

        if not isinstance(stage_handlers, dict):
            raise TypeError(
                "stage_handlers must be a dictionary."
            )

        self.stage_handlers = dict(stage_handlers)
        self.logger = logger or logging.getLogger(
            "binance_spot_v4.scanner"
        )

        # V4 hard limit: maximum 3 signals per scan.
        self.max_signals = min(
            3, max(1, int(max_signals))
        )

        self.fail_on_missing_stage = bool(
            fail_on_missing_stage
        )

        self._scan_lock = Lock()
        self._validate_handlers()

    # --------------------------------------------------
    # Handler validation
    # --------------------------------------------------

    def _validate_handlers(self) -> None:

        missing = [
            name
            for name in self.REQUIRED_STAGES
            if name not in self.stage_handlers
        ]

        if missing and self.fail_on_missing_stage:
            raise ScannerError(
                "Missing required scanner stages: "
                + ", ".join(missing)
            )

        for name, handler in self.stage_handlers.items():
            if not callable(handler):
                raise ScannerError(
                    f"Stage handler is not callable: {name}"
                )

    # --------------------------------------------------
    # Utilities
    # --------------------------------------------------

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(
            timezone.utc
        ).isoformat()

    @staticmethod
    def _safe_list(value: Any) -> list:
        if isinstance(value, list):
            return value

        if isinstance(value, tuple):
            return list(value)

        return []

    @staticmethod
    def _count(value: Any) -> int:

        if value is None:
            return 0

        if isinstance(value, (list, tuple, set, dict)):
            return len(value)

        return 0

    @staticmethod
    def _read_field(item: Any, names: tuple[str, ...]) -> Any:

        if isinstance(item, dict):
            for name in names:
                if name in item:
                    return item[name]

        for name in names:
            if hasattr(item, name):
                return getattr(item, name)

        return None

    def _log(self, level: str, message: str) -> None:

        method = getattr(
            self.logger,
            level,
            self.logger.info,
        )

        method(message)

    # --------------------------------------------------
    # Trading restrictions
    # --------------------------------------------------

    def _validate_restrictions(
        self,
        context: dict[str, Any],
    ) -> None:

        if context.get("trading_mode") != "SPOT":
            raise ScannerError(
                "Trading mode violation: SPOT required."
            )

        if context.get("quote_asset") != "USDT":
            raise ScannerError(
                "Quote asset violation: USDT required."
            )

        if context.get("allowed_direction") != "BUY":
            raise ScannerError(
                "Direction violation: BUY only."
            )

        if int(context.get("max_signals", 0)) > 3:
            raise ScannerError(
                "Maximum signal limit cannot exceed 3."
            )

    @staticmethod
    def _validate_final_signal(signal: Any) -> None:

        symbol = Scanner._read_field(
            signal,
            ("symbol", "trading_symbol"),
        )

        if not isinstance(symbol, str):
            raise ScannerError(
                "Final signal has no valid symbol."
            )

        symbol = symbol.upper().strip()

        if not symbol.endswith("USDT"):
            raise ScannerError(
                f"Non-USDT signal rejected: {symbol}"
            )

        direction = Scanner._read_field(
            signal,
            ("direction", "side", "trade_direction"),
        )

        if direction is not None:
            if str(direction).upper().strip() != "BUY":
                raise ScannerError(
                    f"Non-BUY signal rejected: {symbol}"
                )

        signal_type = Scanner._read_field(
            signal,
            ("signal_type", "classification", "decision"),
        )

        if signal_type is not None:
            allowed = {
                "STRONG BUY",
                "EXCELLENT BUY",
            }

            if str(signal_type).upper().strip() not in allowed:
                raise ScannerError(
                    f"Unapproved signal classification: {symbol}"
                )

    # --------------------------------------------------
    # Stage output validation
    # --------------------------------------------------

    def _validate_stage_output(
        self,
        stage_name: str,
        output: dict[str, Any],
        context: dict[str, Any],
    ) -> int:

        expected_key = self.STAGE_OUTPUTS[stage_name]

        # The current stage must explicitly return its output.
        if expected_key not in output:
            raise ScannerError(
                f"{stage_name} did not return required key "
                f"'{expected_key}'."
            )

        value = context.get(expected_key)

        if value is None:
            raise ScannerError(
                f"{stage_name} returned None for '{expected_key}'."
            )

        if expected_key in self.LIST_OUTPUTS:
            if not isinstance(value, (list, tuple)):
                raise ScannerError(
                    f"{expected_key} must be a list or tuple."
                )

        if stage_name == "fetch_market":
            if not isinstance(value, (dict, list, tuple)):
                raise ScannerError(
                    "market_data must be a dictionary or list."
                )

        if stage_name == "analyze_btc":
            if isinstance(value, (dict, list, tuple, str)):
                if not value:
                    raise ScannerError(
                        "btc_regime is empty."
                    )

        return self._count(value)

    # --------------------------------------------------
    # Stage execution
    # --------------------------------------------------

    def _execute_stage(
        self,
        stage_name: str,
        context: dict[str, Any],
        stages: list[StageResult],
        errors: list[str],
    ) -> bool:

        handler = self.stage_handlers.get(stage_name)

        if handler is None:

            message = (
                f"Required stage handler missing: {stage_name}"
            )

            errors.append(message)
            stages.append(
                StageResult(
                    name=stage_name,
                    success=False,
                    duration_seconds=0.0,
                    message=message,
                )
            )

            return False

        started = time.monotonic()

        try:

            self._log(
                "info",
                f"Starting scanner stage: {stage_name}",
            )

            output = handler(context)

            if not isinstance(output, dict):
                raise ScannerError(
                    f"{stage_name} must return a dictionary."
                )

            # Merge output into the shared context.
            context.update(output)

            # Re-check protected settings after every handler.
            self._validate_restrictions(context)

            output_count = self._validate_stage_output(
                stage_name,
                output,
                context,
            )

            duration = time.monotonic() - started

            stages.append(
                StageResult(
                    name=stage_name,
                    success=True,
                    duration_seconds=duration,
                    message="Stage completed and validated.",
                    output_count=output_count,
                )
            )

            self._log(
                "info",
                f"Completed {stage_name} in {duration:.3f}s",
            )

            return True

        except Exception as exc:

            duration = time.monotonic() - started

            message = (
                f"{stage_name} failed: "
                f"{type(exc).__name__}: {exc}"
            )

            errors.append(message)

            stages.append(
                StageResult(
                    name=stage_name,
                    success=False,
                    duration_seconds=duration,
                    message=message,
                )
            )

            self._log(
                "error",
                message + "\n" + traceback.format_exc(),
            )

            return False

    # --------------------------------------------------
    # Scan execution
    # --------------------------------------------------

    def scan_once(
        self,
        initial_context: Optional[dict[str, Any]] = None,
    ) -> ScannerResult:

        if not self._scan_lock.acquire(blocking=False):
            raise ScannerError(
                "A scanner run is already in progress."
            )

        started_clock = time.monotonic()
        started_at = self._utc_now()

        stages: list[StageResult] = []
        errors: list[str] = []
        warnings: list[str] = []

        context: dict[str, Any] = {
            "version": self.VERSION,
            "trading_mode": "SPOT",
            "quote_asset": "USDT",
            "allowed_direction": "BUY",
            "max_signals": self.max_signals,
            "scan_started_at": started_at,

            # These are initial placeholders only.
            # Each stage must explicitly return its own output.
            "market_data": None,
            "selected_candidates": [],
            "filtered_candidates": [],
            "btc_regime": None,
            "analysis_results": [],
            "entry_plans": [],
            "risk_results": [],
            "validated_signals": [],
            "ranked_signals": [],
        }

        success = True
        status = "COMPLETED"

        try:

            if initial_context is not None:

                if not isinstance(initial_context, dict):
                    raise ScannerError(
                        "initial_context must be a dictionary."
                    )

                protected = {
                    "version",
                    "trading_mode",
                    "quote_asset",
                    "allowed_direction",
                    "max_signals",
                    "scan_started_at",
                }

                for key, value in initial_context.items():
                    if key not in protected:
                        context[key] = value

            self._validate_restrictions(context)

            for stage_name in self.REQUIRED_STAGES:

                stage_success = self._execute_stage(
                    stage_name,
                    context,
                    stages,
                    errors,
                )

                if not stage_success:
                    success = False
                    status = "FAILED"
                    break

            if success:

                ranked = self._safe_list(
                    context.get("ranked_signals")
                )

                # Validate every final signal before returning it.
                for signal in ranked:
                    self._validate_final_signal(signal)

                final_signals = ranked[:self.max_signals]
                context["ranked_signals"] = final_signals

                if not final_signals:
                    status = "NO_APPROVED_SIGNALS"

        except Exception as exc:

            success = False
            status = "FAILED"

            errors.append(
                f"Scanner error: {type(exc).__name__}: {exc}"
            )

            self._log(
                "error",
                traceback.format_exc(),
            )

        finally:

            finished_at = self._utc_now()
            duration = time.monotonic() - started_clock

            self._scan_lock.release()

        market_data = context.get("market_data")

        selected = self._safe_list(
            context.get("selected_candidates")
        )

        analyzed = self._safe_list(
            context.get("analysis_results")
        )

        validated = self._safe_list(
            context.get("validated_signals")
        )

        final_signals = self._safe_list(
            context.get("ranked_signals")
        ) if success else []

        result = ScannerResult(
            success=success,
            status=status,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=duration,

            total_market_symbols=self._count(
                market_data
            ),

            selected_candidates=len(selected),
            analyzed_candidates=len(analyzed),
            validated_candidates=len(validated),

            final_signals=final_signals,
            stages=stages,
            errors=errors,
            warnings=warnings,
        )

        self._log(
            "info",
            (
                f"Scan finished: status={status}, "
                f"signals={len(final_signals)}, "
                f"duration={duration:.2f}s"
            ),
        )

        return result

    # --------------------------------------------------
    # Health check
    # --------------------------------------------------

    def health_check(self) -> dict[str, Any]:

        missing = [
            name
            for name in self.REQUIRED_STAGES
            if name not in self.stage_handlers
        ]

        invalid = [
            name
            for name, handler in self.stage_handlers.items()
            if not callable(handler)
        ]

        healthy = not missing and not invalid

        return {
            "healthy": healthy,
            "version": self.VERSION,
            "trading_mode": "SPOT",
            "quote_asset": "USDT",
            "allowed_direction": "BUY",
            "max_signals": self.max_signals,
            "required_stages": list(self.REQUIRED_STAGES),
            "missing_stages": missing,
            "invalid_handlers": invalid,
        }
