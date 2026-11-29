
"""
File: market_filter.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Apply second-stage market eligibility filters.
- Evaluate volume, spread, volatility and trading activity.
- Detect abnormal market conditions.
- Reject unsuitable or unreliable market snapshots.
- Preserve balanced candidate flow without weakening mandatory safety checks.

Dependencies:
- config.py
- models.py
- coin_selector.py
- logger.py

Test Status: NOT RUN
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from coin_selector import CoinCandidate
from logger import get_logger
from models import MarketSnapshot


logger = get_logger(__name__)


class MarketFilterError(Exception):
    """Raised when market filtering cannot be completed."""


@dataclass
class MarketFilterResult:
    """Result for one market candidate."""

    symbol: str
    accepted: bool
    market_quality_score: float
    rejection_reasons: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "accepted": self.accepted,
            "market_quality_score": self.market_quality_score,
            "rejection_reasons": list(self.rejection_reasons),
            "warnings": list(self.warnings),
            "metrics": dict(self.metrics),
        }


@dataclass
class MarketFilterBatch:
    """Combined result of filtering a candidate list."""

    accepted: List[CoinCandidate]
    rejected: List[MarketFilterResult]
    results: List[MarketFilterResult]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "accepted_symbols": [
                item.symbol for item in self.accepted
            ],
            "rejected": [
                item.to_dict() for item in self.rejected
            ],
            "results": [
                item.to_dict() for item in self.results
            ],
            "accepted_count": len(self.accepted),
            "rejected_count": len(self.rejected),
        }


class MarketFilter:
    """
    Second-stage market quality filter.

    A candidate passing this filter is eligible for deeper analysis.
    Passing does not mean BUY.
    """

    DEFAULT_MIN_QUOTE_VOLUME = 2_000_000.0
    DEFAULT_MIN_PRICE = 0.00001
    DEFAULT_MAX_PRICE = 1_000_000.0

    DEFAULT_MAX_SPREAD_PERCENT = 0.30
    DEFAULT_WARNING_SPREAD_PERCENT = 0.15

    DEFAULT_EXTREME_CHANGE_PERCENT = 35.0
    DEFAULT_WARNING_CHANGE_PERCENT = 20.0

    DEFAULT_MIN_QUALITY_SCORE = 45.0

    def __init__(
        self,
        min_quote_volume: float = DEFAULT_MIN_QUOTE_VOLUME,
        min_price: float = DEFAULT_MIN_PRICE,
        max_price: float = DEFAULT_MAX_PRICE,
        max_spread_percent: float = DEFAULT_MAX_SPREAD_PERCENT,
        warning_spread_percent: float = DEFAULT_WARNING_SPREAD_PERCENT,
        extreme_change_percent: float = DEFAULT_EXTREME_CHANGE_PERCENT,
        warning_change_percent: float = DEFAULT_WARNING_CHANGE_PERCENT,
        min_quality_score: float = DEFAULT_MIN_QUALITY_SCORE,
    ) -> None:

        if min_quote_volume < 0:
            raise ValueError("min_quote_volume cannot be negative")

        if min_price <= 0 or max_price <= min_price:
            raise ValueError("Invalid price range")

        if max_spread_percent <= 0:
            raise ValueError("max_spread_percent must be positive")

        if not 0 <= warning_spread_percent <= max_spread_percent:
            raise ValueError("Invalid warning spread threshold")

        if warning_change_percent < 0:
            raise ValueError("warning_change_percent cannot be negative")

        if extreme_change_percent <= warning_change_percent:
            raise ValueError(
                "extreme_change_percent must exceed warning threshold"
            )

        if not 0 <= min_quality_score <= 100:
            raise ValueError(
                "min_quality_score must be between 0 and 100"
            )

        self.min_quote_volume = float(min_quote_volume)
        self.min_price = float(min_price)
        self.max_price = float(max_price)
        self.max_spread_percent = float(max_spread_percent)
        self.warning_spread_percent = float(warning_spread_percent)
        self.extreme_change_percent = float(extreme_change_percent)
        self.warning_change_percent = float(warning_change_percent)
        self.min_quality_score = float(min_quality_score)

    # ---------------------------------------------------------
    # Validation helpers
    # ---------------------------------------------------------

    @staticmethod
    def _finite(value: Any) -> bool:
        if isinstance(value, bool):
            return False

        try:
            return math.isfinite(float(value))
        except (TypeError, ValueError, OverflowError):
            return False

    @staticmethod
    def _add_reason(
        reasons: List[str],
        reason: str,
    ) -> None:
        if reason not in reasons:
            reasons.append(reason)

    # ---------------------------------------------------------
    # Candidate filtering
    # ---------------------------------------------------------

    def evaluate(
        self,
        candidate: CoinCandidate,
        snapshot: Optional[MarketSnapshot] = None,
    ) -> MarketFilterResult:

        reasons: List[str] = []
        warnings: List[str] = []
        metrics: Dict[str, Any] = {}

        if not isinstance(candidate, CoinCandidate):
            return MarketFilterResult(
                symbol="UNKNOWN",
                accepted=False,
                market_quality_score=0.0,
                rejection_reasons=["INVALID_CANDIDATE"],
            )

        symbol = candidate.symbol

        # -----------------------------------------------------
        # Candidate data checks
        # -----------------------------------------------------

        required_fields = {
            "last_price": candidate.last_price,
            "quote_volume": candidate.quote_volume,
            "base_volume": candidate.base_volume,
            "price_change_percent": candidate.price_change_percent,
            "selection_score": candidate.selection_score,
        }

        for name, value in required_fields.items():
            if not self._finite(value):
                self._add_reason(
                    reasons,
                    f"INVALID_{name.upper()}",
                )

        if reasons:
            return MarketFilterResult(
                symbol=symbol,
                accepted=False,
                market_quality_score=0.0,
                rejection_reasons=reasons,
                warnings=warnings,
                metrics=metrics,
            )

        price = float(candidate.last_price)
        quote_volume = float(candidate.quote_volume)
        base_volume = float(candidate.base_volume)
        change = float(candidate.price_change_percent)

        metrics.update({
            "last_price": price,
            "quote_volume": quote_volume,
            "base_volume": base_volume,
            "price_change_percent": change,
        })

        # -----------------------------------------------------
        # Price eligibility
        # -----------------------------------------------------

        if price <= 0:
            self._add_reason(reasons, "NON_POSITIVE_PRICE")
        elif price < self.min_price:
            self._add_reason(reasons, "PRICE_TOO_LOW")
        elif price > self.max_price:
            self._add_reason(reasons, "PRICE_TOO_HIGH")

        # -----------------------------------------------------
        # Volume and activity
        # -----------------------------------------------------

        if quote_volume < self.min_quote_volume:
            self._add_reason(reasons, "INSUFFICIENT_QUOTE_VOLUME")

        if quote_volume <= 0 or base_volume <= 0:
            self._add_reason(reasons, "NO_TRADING_ACTIVITY")

        # -----------------------------------------------------
        # Spread
        # -----------------------------------------------------

        spread = candidate.spread_percent

        if spread is None and snapshot is not None:
            bid = getattr(snapshot, "bid_price", None)
            ask = getattr(snapshot, "ask_price", None)

            if (
                self._finite(bid)
                and self._finite(ask)
                and float(bid) > 0
                and float(ask) >= float(bid)
            ):
                midpoint = (float(bid) + float(ask)) / 2.0
                spread = (
                    (float(ask) - float(bid))
                    / midpoint
                ) * 100.0

        if spread is None or not self._finite(spread):
            self._add_reason(reasons, "SPREAD_UNAVAILABLE")
        else:
            spread = float(spread)
            metrics["spread_percent"] = spread

            if spread < 0:
                self._add_reason(reasons, "INVALID_NEGATIVE_SPREAD")
            elif spread > self.max_spread_percent:
                self._add_reason(reasons, "SPREAD_TOO_WIDE")
            elif spread >= self.warning_spread_percent:
                warnings.append("SPREAD_NEEDS_CAUTION")

        # -----------------------------------------------------
        # Extreme 24-hour price movement
        # -----------------------------------------------------

        absolute_change = abs(change)

        if absolute_change >= self.extreme_change_percent:
            self._add_reason(
                reasons,
                "EXTREME_24H_PRICE_MOVEMENT",
            )
        elif absolute_change >= self.warning_change_percent:
            warnings.append(
                "HIGH_24H_PRICE_MOVEMENT"
            )

        # -----------------------------------------------------
        # Optional snapshot cross-check
        # -----------------------------------------------------

        if snapshot is not None:
            if not isinstance(snapshot, MarketSnapshot):
                self._add_reason(
                    reasons,
                    "INVALID_MARKET_SNAPSHOT",
                )
            else:
                if snapshot.symbol != candidate.symbol:
                    self._add_reason(
                        reasons,
                        "SNAPSHOT_SYMBOL_MISMATCH",
                    )

                snapshot_price = getattr(
                    snapshot,
                    "last_price",
                    None,
                )

                if not self._finite(snapshot_price):
                    self._add_reason(
                        reasons,
                        "INVALID_SNAPSHOT_PRICE",
                    )
                elif float(snapshot_price) <= 0:
                    self._add_reason(
                        reasons,
                        "INVALID_SNAPSHOT_PRICE",
                    )
                else:
                    price_difference = (
                        abs(float(snapshot_price) - price)
                        / price
                    ) * 100.0

                    metrics["snapshot_price_difference_percent"] = round(
                        price_difference,
                        6,
                    )

                    if price_difference > 0.50:
                        self._add_reason(
                            reasons,
                            "SNAPSHOT_PRICE_MISMATCH",
                        )

        # -----------------------------------------------------
        # Market quality scoring
        # -----------------------------------------------------

        volume_score = min(
            100.0,
            max(
                0.0,
                (math.log10(max(quote_volume, 1.0)) - 5.0)
                * 20.0,
            ),
        )

        if spread is None or not self._finite(spread):
            spread_score = 0.0
        else:
            spread_score = max(
                0.0,
                100.0
                * (
                    1.0
                    - float(spread) / self.max_spread_percent
                ),
            )

        activity_score = (
            100.0
            if quote_volume > 0 and base_volume > 0
            else 0.0
        )

        movement_score = max(
            0.0,
            100.0 - absolute_change * 2.0,
        )

        source_score = min(
            100.0,
            max(
                0.0,
                float(candidate.selection_score),
            ),
        )

        quality_score = (
            volume_score * 0.25
            + spread_score * 0.30
            + activity_score * 0.15
            + movement_score * 0.10
            + source_score * 0.20
        )

        quality_score = round(
            max(0.0, min(100.0, quality_score)),
            4,
        )

        metrics["market_quality_score"] = quality_score

        if quality_score < self.min_quality_score:
            self._add_reason(
                reasons,
                "LOW_MARKET_QUALITY_SCORE",
            )

        accepted = len(reasons) == 0

        return MarketFilterResult(
            symbol=symbol,
            accepted=accepted,
            market_quality_score=quality_score,
            rejection_reasons=reasons,
            warnings=warnings,
            metrics=metrics,
        )

    # ---------------------------------------------------------
    # Batch filtering
    # ---------------------------------------------------------

    def filter_candidates(
        self,
        candidates: Sequence[CoinCandidate],
        snapshots_by_symbol: Optional[
            Dict[str, MarketSnapshot]
        ] = None,
    ) -> MarketFilterBatch:

        if not isinstance(candidates, (list, tuple)):
            raise MarketFilterError(
                "candidates must be a list or tuple"
            )

        snapshots_by_symbol = snapshots_by_symbol or {}

        accepted: List[CoinCandidate] = []
        rejected: List[MarketFilterResult] = []
        results: List[MarketFilterResult] = []

        for candidate in candidates:
            symbol = getattr(candidate, "symbol", "UNKNOWN")

            snapshot = snapshots_by_symbol.get(symbol)

            result = self.evaluate(
                candidate=candidate,
                snapshot=snapshot,
            )

            results.append(result)

            if result.accepted:
                accepted.append(candidate)
            else:
                rejected.append(result)

        logger.info(
            "Market filter completed: total=%s accepted=%s rejected=%s",
            len(candidates),
            len(accepted),
            len(rejected),
        )

        return MarketFilterBatch(
            accepted=accepted,
            rejected=rejected,
            results=results,
        )

    def filter_one(
        self,
        candidate: CoinCandidate,
        snapshot: Optional[MarketSnapshot] = None,
    ) -> bool:
        """Convenience method returning only the acceptance decision."""

        return self.evaluate(
            candidate,
            snapshot=snapshot,
        ).accepted
