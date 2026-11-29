
"""
File: scanner.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.0
Python: 3.11+

Main scanner orchestration engine.

Responsibilities:
- Execute the complete scanning pipeline in order.
- Maintain shared pipeline context.
- Isolate stage failures.
- Prevent overlapping scan runs.
- Keep Spot USDT BUY-only restrictions.
- Return structured scan results.

Important:
Engine-specific method adapters are injected through
stage_handlers. This avoids assuming unverified method
signatures from individual modules.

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
                if hasattr(item, "to_dict")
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
    """Raised for critical scanner orchestration failures."""


class Scanner:
    """
    Sequential scanner orchestrator.

    Required stage handlers:

        fetch_market
        select_coins
        filter_market
        analyze_btc
        analyze_candidates
        build_entries
        calculate_risk
        validate_signals
        rank_signals

    Each handler must:

        1. Accept one context dictionary.
        2. Return a dictionary containing updated context values.
        3. Avoid modifying unrelated context values.
        4. Never fabricate missing market information.

    Individual candidate failures should be handled inside
    their corresponding stage handler.
    """

    VERSION = "4.0.0"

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

        self.max_signals = max(
            1, int(max_signals)
        )

        self.fail_on_missing_stage = bool(
            fail_on_missing_stage
        )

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

            if not callable(handler):
                raise ScannerError(
                    f"Stage handler is not callable: {name}"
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

        if value is None:
            return 0

        if isinstance(value, (list, tuple, set, dict)):
            return len(value)

        return 0

    @staticmethod
    def _safe_list(value: Any) -> list:

        if value is None:
            return []

        if isinstance(value, list):
            return value

        if isinstance(value, tuple):
            return list(value)

        return []

    def _log(self, level: str, message: str) -> None:

        method = getattr(
            self.logger,
            level,
            self.logger.info,
        )

        method(message)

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

            # Stage results are merged into shared context.
            context.update(output)

            duration = time.monotonic() - started

            count = self._count(
                output.get("items")
            )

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
    # Context integrity
    # --------------------------------------------------

    @staticmethod
    def _validate_context(context: dict[str, Any]) -> None:

        required_outputs = {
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

        for stage, key in required_outputs.items():

            if key not in context:
                raise ScannerError(
                    f"Stage {stage} did not provide '{key}'."
                )

            if context[key] is None:
                raise ScannerError(
                    f"Stage {stage} returned empty '{key}'."
                )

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

        if initial_context:

            # Never allow callers to override core trading restrictions.
            protected = {
                "version",
                "trading_mode",
                "quote_asset",
                "allowed_direction",
                "max_signals",
            }

            for key, value in initial_context.items():

                if key not in protected:
                    context[key] = value

        success = True
        status = "COMPLETED"

        try:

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

                    # Downstream stages cannot safely run after
                    # a failed required stage.
                    break

                try:
                    self._validate_context(
                        context
                    )

                except ScannerError as exc:

                    errors.append(str(exc))

                    success = False
                    status = "INVALID_STAGE_OUTPUT"

                    break

            if success:

                ranked = self._safe_list(
                    context.get("ranked_signals")
                )

                context["ranked_signals"] = ranked[
                    :self.max_signals
                ]

                if not ranked:
                    status = "NO_APPROVED_SIGNALS"

        except Exception as exc:

            success = False
            status = "FAILED"

            errors.append(
                f"Unexpected scanner error: "
                f"{type(exc).__name__}: {exc}"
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

        market_symbols = self._count(
            market_data
        )

        selected = self._safe_list(
            context.get("filtered_candidates")
        )

        analyzed = self._safe_list(
            context.get("analysis_results")
        )

        validated = self._safe_list(
            context.get("validated_signals")
        )

        final_signals = self._safe_list(
            context.get("ranked_signals")
        )

        result = ScannerResult(
            success=success,
            status=status,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=duration,
            total_market_symbols=market_symbols,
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

        healthy = not missing and not invalid

        return {
            "healthy": healthy,
            "version": self.VERSION,
            "trading_mode": "SPOT",
            "quote_asset": "USDT",
            "allowed_direction": "BUY",
            "required_stages": list(self.REQUIRED_STAGES),
            "missing_stages": missing,
            "invalid_handlers": invalid,
        }
