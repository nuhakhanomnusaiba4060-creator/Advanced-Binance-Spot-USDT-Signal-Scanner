
"""
File: scanner.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.2
Python: 3.11+

Sequential, fail-closed scanner orchestration.

Responsibilities:
- Execute the complete scanning pipeline in order.
- Maintain shared pipeline context.
- Validate each stage output independently.
- Prevent overlapping scan runs.
- Enforce Binance Spot USDT BUY-only restrictions.
- Enforce a maximum of three final signals.
- Return structured scan results.

Engine-specific adapters are injected through stage_handlers.
No trade execution is performed by this module.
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

        def serialize(item: Any) -> Any:

            if hasattr(item, "to_dict") and callable(item.to_dict):
                return item.to_dict()

            if hasattr(item, "__dataclass_fields__"):
                from dataclasses import asdict
                return asdict(item)

            return item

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
                serialize(item)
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
    """Raised for critical scanner orchestration failures."""


class Scanner:

    VERSION = "4.0.2"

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

    COLLECTION_OUTPUTS = {
        "selected_candidates",
        "filtered_candidates",
        "analysis_results",
        "entry_plans",
        "risk_results",
        "validated_signals",
        "ranked_signals",
    }

    PROTECTED_CONTEXT = {
        "version": VERSION,
        "trading_mode": "SPOT",
        "quote_asset": "USDT",
        "allowed_direction": "BUY",
    }

    APPROVED_SIGNAL_TYPES = {
        "STRONG BUY",
        "EXCELLENT BUY",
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

        if (
            isinstance(max_signals, bool)
            or not isinstance(max_signals, int)
        ):
            raise ValueError(
                "max_signals must be an integer."
            )

        if not 1 <= max_signals <= 3:
            raise ValueError(
                "max_signals must be between 1 and 3."
            )

        if not isinstance(fail_on_missing_stage, bool):
            raise ValueError(
                "fail_on_missing_stage must be boolean."
            )

        self.stage_handlers = dict(stage_handlers)

        self.logger = logger or logging.getLogger(
            "binance_spot_v4.scanner"
        )

        self.max_signals = max_signals
        self.fail_on_missing_stage = fail_on_missing_stage

        self._scan_lock = Lock()

        self._validate_handlers()

    # --------------------------------------------------
    # Configuration validation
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

            if not isinstance(name, str) or not callable(handler):
                raise ScannerError(
                    f"Invalid stage handler: {name!r}"
                )

    # --------------------------------------------------
    # Utility methods
    # --------------------------------------------------

    @staticmethod
    def _utc_now() -> str:

        return datetime.now(
            timezone.utc
        ).isoformat()

    @staticmethod
    def _count(value: Any) -> int:

        if isinstance(value, (list, tuple, set, dict)):
            return len(value)

        return 0

    @staticmethod
    def _as_list(
        value: Any,
        field_name: str,
    ) -> list:

        if not isinstance(value, (list, tuple)):
            raise ScannerError(
                f"'{field_name}' must be a list or tuple."
            )

        return list(value)

    def _log(
        self,
        level: str,
        message: str,
    ) -> None:

        method = getattr(
            self.logger,
            level,
            None,
        )

        if callable(method):
            method(message)

    # --------------------------------------------------
    # Signal normalization and final safety filter
    # --------------------------------------------------

    @staticmethod
    def _read_signal_field(
        signal: Any,
        field_name: str,
        fallback: Any = None,
    ) -> Any:

        if isinstance(signal, dict):
            return signal.get(field_name, fallback)

        return getattr(
            signal,
            field_name,
            fallback,
        )

    @staticmethod
    def _normalize_enum_value(value: Any) -> Any:

        return getattr(
            value,
            "value",
            value,
        )

    def _filter_approved_signals(
        self,
        ranked_signals: list[Any],
        warnings: list[str],
    ) -> list[Any]:

        safe_signals = []

        for signal in ranked_signals:

            direction = self._read_signal_field(
                signal,
                "direction",
                self._read_signal_field(
                    signal,
                    "side",
                    None,
                ),
            )

            signal_type = self._read_signal_field(
                signal,
                "signal_type",
                None,
            )

            symbol = self._read_signal_field(
                signal,
                "symbol",
                None,
            )

            direction = self._normalize_enum_value(
                direction
            )

            signal_type = self._normalize_enum_value(
                signal_type
            )

            normalized_direction = (
                str(direction).strip().upper()
                if direction is not None
                else None
            )

            normalized_type = (
                str(signal_type).strip().upper()
                if signal_type is not None
                else None
            )

            # TradingSignal models may not contain a
            # direction/side field. In that case, infer
            # BUY only from an explicitly approved type.
            if normalized_direction is None:

                if normalized_type in self.APPROVED_SIGNAL_TYPES:
                    normalized_direction = "BUY"

            # Reject every direction except BUY/LONG.
            if normalized_direction not in {
                "BUY",
                "LONG",
            }:

                warnings.append(
                    "A non-BUY or unidentified ranked "
                    "candidate was excluded."
                )

                continue

            # Reject unidentified or non-USDT symbols.
            if (
                not isinstance(symbol, str)
                or not symbol.strip()
                or not symbol.strip().upper().endswith("USDT")
            ):

                warnings.append(
                    "A non-USDT or unidentified ranked "
                    "candidate was excluded."
                )

                continue

            # If signal_type exists, it must be approved.
            if (
                normalized_type is not None
                and normalized_type not in self.APPROVED_SIGNAL_TYPES
            ):

                warnings.append(
                    "An unapproved signal type was excluded."
                )

                continue

            safe_signals.append(signal)

        return safe_signals[:self.max_signals]

    # --------------------------------------------------
    # Stage output validation
    # --------------------------------------------------

    def _validate_stage_output(
        self,
        stage_name: str,
        context: dict[str, Any],
    ) -> int:

        key = self.STAGE_OUTPUTS[stage_name]

        if key not in context:
            raise ScannerError(
                f"Stage {stage_name} did not provide '{key}'."
            )

        value = context[key]

        if value is None:
            raise ScannerError(
                f"Stage {stage_name} returned None for '{key}'."
            )

        if key in self.COLLECTION_OUTPUTS:

            context[key] = self._as_list(
                value,
                key,
            )

            return len(context[key])

        if stage_name == "fetch_market":

            if not isinstance(value, (dict, list, tuple)):
                raise ScannerError(
                    "'market_data' must be a dictionary or sequence."
                )

            return self._count(value)

        # BTC regime must be a structured result.
        if isinstance(
            value,
            (str, bytes, int, float, bool, list, tuple, set),
        ):
            raise ScannerError(
                "'btc_regime' must be a structured result."
            )

        return 1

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

            # A separate top-level dictionary prevents
            # direct replacement of the shared context.
            output = handler(dict(context))

            if not isinstance(output, dict):
                raise ScannerError(
                    f"{stage_name} must return a dictionary."
                )

            # Reject attempts to alter immutable restrictions.
            for key, required_value in self.PROTECTED_CONTEXT.items():

                if key in output and output[key] != required_value:
                    raise ScannerError(
                        f"{stage_name} attempted to override "
                        f"protected '{key}'."
                    )

            # Merge stage output.
            context.update(output)

            # Reassert protected restrictions.
            context.update(
                self.PROTECTED_CONTEXT
            )

            # Validate ONLY the current stage output.
            # Future stage outputs are not checked prematurely.
            count = self._validate_stage_output(
                stage_name,
                context,
            )

            duration = time.monotonic() - started

            stages.append(
                StageResult(
                    name=stage_name,
                    success=True,
                    duration_seconds=duration,
                    message="Stage completed.",
                    output_count=count,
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
            **self.PROTECTED_CONTEXT,

            "max_signals": self.max_signals,
            "scan_started_at": started_at,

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

        success = False
        status = "FAILED"

        try:

            if initial_context is not None:

                if not isinstance(initial_context, dict):
                    raise ScannerError(
                        "initial_context must be a dictionary."
                    )

                for key, value in initial_context.items():

                    if key in self.PROTECTED_CONTEXT:

                        if value != self.PROTECTED_CONTEXT[key]:
                            raise ScannerError(
                                f"initial_context cannot override '{key}'."
                            )

                        continue

                    if key == "max_signals":
                        continue

                    context[key] = value

            # Reassert immutable trading restrictions.
            context.update(
                self.PROTECTED_CONTEXT
            )

            context["max_signals"] = self.max_signals

            success = True
            status = "COMPLETED"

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

                    # Downstream stages must not run
                    # after a required stage failure.
                    break

            if success:

                ranked = context["ranked_signals"]

                context["ranked_signals"] = (
                    self._filter_approved_signals(
                        ranked,
                        warnings,
                    )
                )

                if not context["ranked_signals"]:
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

            duration = (
                time.monotonic() - started_clock
            )

            self._scan_lock.release()

        market_data = context.get("market_data")

        result = ScannerResult(
            success=success,
            status=status,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=duration,

            total_market_symbols=self._count(
                market_data
            ),

            selected_candidates=len(
                context.get("selected_candidates", [])
            ),

            analyzed_candidates=len(
                context.get("analysis_results", [])
            ),

            validated_candidates=len(
                context.get("validated_signals", [])
            ),

            final_signals=list(
                context.get("ranked_signals", [])
            ),

            stages=stages,
            errors=errors,
            warnings=warnings,
        )

        self._log(
            "info",
            (
                f"Scan finished: status={status}, "
                f"signals={len(result.final_signals)}, "
                f"duration={duration:.2f}s"
            ),
        )

        return result

    # --------------------------------------------------
    # Health information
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

        return {
            "healthy": not missing and not invalid,
            "version": self.VERSION,
            "trading_mode": "SPOT",
            "quote_asset": "USDT",
            "allowed_direction": "BUY",
            "max_signals": self.max_signals,
            "required_stages": list(self.REQUIRED_STAGES),
            "missing_stages": missing,
            "invalid_handlers": invalid,
        }
