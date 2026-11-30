
"""
File: scanner.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.4
Python: 3.11+

Sequential, fail-closed scanner orchestration.

Responsibilities:
- Execute the complete scanning pipeline in order.
- Maintain isolated shared pipeline context.
- Validate each stage's own output independently.
- Prevent overlapping scan runs.
- Enforce Binance Spot USDT BUY-only restrictions.
- Enforce a maximum of three final signals.
- Support signal_type and classification aliases.
- Reject duplicate symbols.
- Protect scanner configuration and operational context.
- Return structured scan results.

Trading scope:
- Binance Spot USDT only.
- BUY-only.
- Scalping and short-term signals.
- Maximum intended holding period: 48 hours.

Engine-specific adapters are injected through stage_handlers.
No trade execution is performed by this module.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Callable, Optional

import logging
import time
import traceback


# ======================================================
# RESULT MODELS
# ======================================================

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

            if is_dataclass(item) and not isinstance(item, type):
                return asdict(item)

            return item

        return {
            "success": self.success,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(self.duration_seconds, 3),

            "total_market_symbols": self.total_market_symbols,
            "selected_candidates": self.selected_candidates,
            "analyzed_candidates": self.analyzed_candidates,
            "validated_candidates": self.validated_candidates,

            "final_signals": [
                serialize(item) for item in self.final_signals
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
    """Critical scanner orchestration failure."""


# ======================================================
# MAIN SCANNER
# ======================================================

class Scanner:

    VERSION = "4.0.4"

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

    SIGNAL_TYPE_FIELDS = (
        "signal_type",
        "classification",
        "type",
    )

    DIRECTION_FIELDS = (
        "direction",
        "side",
        "trade_direction",
    )

    # Internal configuration must not be overwritten by stages.
    INTERNAL_PROTECTED_FIELDS = {
        "max_signals",
        "scan_started_at",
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

    # ==================================================
    # CONFIGURATION VALIDATION
    # ==================================================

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

            if (
                not isinstance(name, str)
                or not callable(handler)
            ):
                raise ScannerError(
                    f"Invalid stage handler: {name!r}"
                )

    # ==================================================
    # UTILITY METHODS
    # ==================================================

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _count(value: Any) -> int:

        if isinstance(value, (list, tuple, set, dict)):
            return len(value)

        return 0

    @staticmethod
    def _as_list(value: Any, field_name: str) -> list:

        if not isinstance(value, (list, tuple)):
            raise ScannerError(
                f"'{field_name}' must be a list or tuple."
            )

        return list(value)

    def _log(self, level: str, message: str) -> None:

        method = getattr(self.logger, level, None)

        if callable(method):
            method(message)

    # ==================================================
    # SIGNAL FIELD HELPERS
    # ==================================================

    @staticmethod
    def _read_signal_field(
        signal: Any,
        field_name: str,
        fallback: Any = None,
    ) -> Any:

        if isinstance(signal, dict):
            return signal.get(field_name, fallback)

        return getattr(signal, field_name, fallback)

    @staticmethod
    def _normalize_enum_value(value: Any) -> Any:

        if value is None:
            return None

        return getattr(value, "value", value)

    @classmethod
    def _read_first_available_field(
        cls,
        signal: Any,
        field_names: tuple[str, ...],
    ) -> Any:

        for field_name in field_names:

            value = cls._read_signal_field(
                signal,
                field_name,
                None,
            )

            value = cls._normalize_enum_value(value)

            if value is None:
                continue

            if isinstance(value, str) and not value.strip():
                continue

            return value

        return None

    @staticmethod
    def _normalize_text(value: Any) -> Optional[str]:

        if value is None:
            return None

        normalized = str(value).strip().upper()

        return normalized if normalized else None

    # ==================================================
    # FINAL SPOT BUY-ONLY SIGNAL FILTER
    # ==================================================

    def _filter_approved_signals(
        self,
        ranked_signals: list[Any],
        warnings: list[str],
    ) -> list[Any]:

        safe_signals = []
        seen_symbols = set()

        for signal in ranked_signals:

            # ------------------------------------------
            # Read signal classification
            # ------------------------------------------

            signal_type = self._read_first_available_field(
                signal,
                self.SIGNAL_TYPE_FIELDS,
            )

            normalized_type = self._normalize_text(
                signal_type
            )

            if normalized_type not in self.APPROVED_SIGNAL_TYPES:

                warnings.append(
                    "A signal with missing or unapproved "
                    "signal classification was excluded."
                )

                continue

            # ------------------------------------------
            # Read trade direction
            # ------------------------------------------

            direction = self._read_first_available_field(
                signal,
                self.DIRECTION_FIELDS,
            )

            normalized_direction = self._normalize_text(
                direction
            )

            # Direction may be inferred only when the
            # classification is explicitly approved.
            if normalized_direction is None:
                normalized_direction = "BUY"

            if normalized_direction != "BUY":

                warnings.append(
                    "A non-BUY ranked candidate was excluded."
                )

                continue

            # ------------------------------------------
            # Validate trading symbol
            # ------------------------------------------

            symbol = self._read_signal_field(
                signal,
                "symbol",
                None,
            )

            if not isinstance(symbol, str):

                warnings.append(
                    "A candidate with an invalid symbol "
                    "was excluded."
                )

                continue

            normalized_symbol = symbol.strip().upper()

            if (
                not normalized_symbol
                or not normalized_symbol.endswith("USDT")
                or len(normalized_symbol) <= 4
            ):

                warnings.append(
                    "A non-USDT or unidentified ranked "
                    "candidate was excluded."
                )

                continue

            # ------------------------------------------
            # Reject duplicate symbols
            # ------------------------------------------

            if normalized_symbol in seen_symbols:

                warnings.append(
                    f"Duplicate signal excluded: "
                    f"{normalized_symbol}"
                )

                continue

            seen_symbols.add(normalized_symbol)

            safe_signals.append(signal)

            # ------------------------------------------
            # Maximum signal limit
            # ------------------------------------------

            if len(safe_signals) >= self.max_signals:
                break

        return safe_signals

    # ==================================================
    # INDEPENDENT STAGE OUTPUT VALIDATION
    # ==================================================

    def _validate_stage_output(
        self,
        stage_name: str,
        stage_output: dict[str, Any],
    ) -> int:

        key = self.STAGE_OUTPUTS[stage_name]

        # Validate the current stage's own output.
        # Never rely on accumulated shared context.

        if key not in stage_output:

            raise ScannerError(
                f"Stage {stage_name} did not provide '{key}'."
            )

        value = stage_output[key]

        if value is None:

            raise ScannerError(
                f"Stage {stage_name} returned None for '{key}'."
            )

        # ----------------------------------------------
        # Collection outputs
        # ----------------------------------------------

        if key in self.COLLECTION_OUTPUTS:

            normalized = self._as_list(
                value,
                key,
            )

            stage_output[key] = normalized

            return len(normalized)

        # ----------------------------------------------
        # Market data
        # ----------------------------------------------

        if stage_name == "fetch_market":

            if not isinstance(
                value,
                (dict, list, tuple),
            ):

                raise ScannerError(
                    "'market_data' must be a dictionary "
                    "or sequence."
                )

            return self._count(value)

        # ----------------------------------------------
        # BTC market regime
        # ----------------------------------------------

        if stage_name == "analyze_btc":

            if isinstance(
                value,
                (
                    str,
                    bytes,
                    int,
                    float,
                    bool,
                    list,
                    tuple,
                    set,
                ),
            ):

                raise ScannerError(
                    "'btc_regime' must be a structured result."
                )

            if not isinstance(value, (dict,)) and not (
                is_dataclass(value)
                or hasattr(value, "__dict__")
            ):

                raise ScannerError(
                    "'btc_regime' must be a structured result."
                )

            return 1

        raise ScannerError(
            f"No output validation rule for stage: {stage_name}"
        )

    # ==================================================
    # STAGE EXECUTION
    # ==================================================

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

            # ------------------------------------------
            # Isolated handler context
            # ------------------------------------------

            handler_context = deepcopy(context)

            output = handler(handler_context)

            if not isinstance(output, dict):

                raise ScannerError(
                    f"{stage_name} must return a dictionary."
                )

            # Isolate stage output before validation.
            stage_output = deepcopy(output)

            # ------------------------------------------
            # Protect immutable scanner context
            # ------------------------------------------

            protected_values = {
                **self.PROTECTED_CONTEXT,
                "max_signals": self.max_signals,
                "scan_started_at": context["scan_started_at"],
            }

            for key, required_value in protected_values.items():

                if (
                    key in stage_output
                    and stage_output[key] != required_value
                ):

                    raise ScannerError(
                        f"{stage_name} attempted to override "
                        f"protected '{key}'."
                    )

            # ------------------------------------------
            # Validate stage output independently
            # ------------------------------------------

            count = self._validate_stage_output(
                stage_name,
                stage_output,
            )

            # ------------------------------------------
            # Prevent stages from replacing internal
            # scanner configuration.
            # ------------------------------------------

            for key in self.INTERNAL_PROTECTED_FIELDS:
                stage_output.pop(key, None)

            for key in self.PROTECTED_CONTEXT:
                stage_output.pop(key, None)

            # Merge only after successful validation.
            context.update(stage_output)

            # Reassert immutable restrictions.
            context.update(self.PROTECTED_CONTEXT)

            context["max_signals"] = self.max_signals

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

    # ==================================================
    # SCAN EXECUTION
    # ==================================================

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

            # ------------------------------------------
            # Initial context validation
            # ------------------------------------------

            if initial_context is not None:

                if not isinstance(initial_context, dict):

                    raise ScannerError(
                        "initial_context must be a dictionary."
                    )

                supplied_context = deepcopy(initial_context)

                for key, value in supplied_context.items():

                    if key in self.PROTECTED_CONTEXT:

                        if value != self.PROTECTED_CONTEXT[key]:

                            raise ScannerError(
                                f"initial_context cannot override "
                                f"'{key}'."
                            )

                        continue

                    if key in self.INTERNAL_PROTECTED_FIELDS:
                        continue

                    context[key] = value

            # Reassert scanner restrictions.
            context.update(self.PROTECTED_CONTEXT)

            context["max_signals"] = self.max_signals
            context["scan_started_at"] = started_at

            # ------------------------------------------
            # Execute all required stages sequentially
            # ------------------------------------------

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

                    # Fail closed:
                    # No downstream stage execution.
                    break

            # ------------------------------------------
            # Final signal validation
            # ------------------------------------------

            if success:

                ranked = context["ranked_signals"]

                approved = self._filter_approved_signals(
                    ranked,
                    warnings,
                )

                context["ranked_signals"] = approved

                if not approved:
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

        # ----------------------------------------------
        # Build structured result
        # ----------------------------------------------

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

    # ==================================================
    # HEALTH CHECK
    # ==================================================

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

            "required_stages": list(
                self.REQUIRED_STAGES
            ),

            "missing_stages": missing,
            "invalid_handlers": invalid,
        }
