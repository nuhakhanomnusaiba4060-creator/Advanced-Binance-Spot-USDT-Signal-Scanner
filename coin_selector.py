
"""
File: coin_selector.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Select eligible Binance Spot USDT pairs.
- Filter stablecoins and leveraged tokens.
- Apply 24-hour volume and activity requirements.
- Evaluate price and spread quality.
- Rank eligible market candidates.
- Return a controlled candidate list for deeper analysis.

Dependencies:
- config.py
- market_data.py
- models.py
- utils.py
- logger.py

Test Status: NOT RUN
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from logger import get_logger
from market_data import MarketDataService
from models import MarketSnapshot
from utils import normalize_symbol


logger = get_logger(__name__)


class CoinSelectionError(Exception):
    """Raised when coin selection cannot be completed."""


@dataclass
class CoinCandidate:
    """A market candidate that passed initial eligibility checks."""

    symbol: str
    last_price: float
    quote_volume: float
    base_volume: float
    price_change_percent: float
    spread_percent: Optional[float]
    bid_price: Optional[float]
    ask_price: Optional[float]

    selection_score: float
    volume_score: float
    activity_score: float
    spread_score: float
    momentum_score: float

    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "last_price": self.last_price,
            "quote_volume": self.quote_volume,
            "base_volume": self.base_volume,
            "price_change_percent": self.price_change_percent,
            "spread_percent": self.spread_percent,
            "bid_price": self.bid_price,
            "ask_price": self.ask_price,
            "selection_score": self.selection_score,
            "volume_score": self.volume_score,
            "activity_score": self.activity_score,
            "spread_score": self.spread_score,
            "momentum_score": self.momentum_score,
            "reasons": list(self.reasons),
        }


@dataclass
class CoinSelectionResult:
    """Result of one coin-selection run."""

    candidates: List[CoinCandidate]
    rejected_count: int
    rejection_reasons: Dict[str, int]
    total_market_pairs: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidates": [
                candidate.to_dict()
                for candidate in self.candidates
            ],
            "candidate_count": len(self.candidates),
            "rejected_count": self.rejected_count,
            "rejection_reasons": dict(self.rejection_reasons),
            "total_market_pairs": self.total_market_pairs,
        }


class CoinSelector:
    """
    Initial market-universe selection engine.

    This module does not generate BUY signals.
    It only identifies eligible candidates for deeper analysis.
    """

    DEFAULT_MIN_QUOTE_VOLUME = 2_000_000.0
    DEFAULT_MIN_LAST_PRICE = 0.00001
    DEFAULT_MAX_LAST_PRICE = 1_000_000.0
    DEFAULT_MAX_SPREAD_PERCENT = 0.30
    DEFAULT_MAX_CANDIDATES = 100

    # Common stablecoin base assets.
    STABLECOIN_BASES: Set[str] = {
        "USDT", "USDC", "BUSD", "FDUSD", "TUSD",
        "USDP", "DAI", "USDE", "USDS", "PYUSD",
        "UST", "USTC", "EUR", "EURI", "AEUR",
        "USD1", "XUSD", "USDD", "FRAX", "LUSD",
    }

    # Leveraged token suffixes and common leveraged naming patterns.
    LEVERAGED_SUFFIXES: Tuple[str, ...] = (
        "UP", "DOWN", "BULL", "BEAR",
    )

    # Tokens representing traditional equities or index products.
    TOKENIZED_ASSET_BASES: Set[str] = {
        "AAPL", "AMZN", "GOOGL", "GOOG", "META",
        "MSFT", "NVDA", "TSLA", "COIN", "MSTR",
        "QQQ", "SPY", "IAU", "GLD", "SLV",
        "CRCL", "HOOD",
    }

    def __init__(
        self,
        market_data: Optional[MarketDataService] = None,
        min_quote_volume: float = DEFAULT_MIN_QUOTE_VOLUME,
        min_last_price: float = DEFAULT_MIN_LAST_PRICE,
        max_last_price: float = DEFAULT_MAX_LAST_PRICE,
        max_spread_percent: float = DEFAULT_MAX_SPREAD_PERCENT,
        max_candidates: int = DEFAULT_MAX_CANDIDATES,
        excluded_bases: Optional[Sequence[str]] = None,
    ) -> None:

        if min_quote_volume < 0:
            raise ValueError("min_quote_volume cannot be negative")

        if min_last_price <= 0:
            raise ValueError("min_last_price must be positive")

        if max_last_price <= min_last_price:
            raise ValueError(
                "max_last_price must exceed min_last_price"
            )

        if max_spread_percent <= 0:
            raise ValueError("max_spread_percent must be positive")

        if max_candidates < 1:
            raise ValueError("max_candidates must be positive")

        self.market_data = market_data or MarketDataService()
        self._owns_market_data = market_data is None

        self.min_quote_volume = float(min_quote_volume)
        self.min_last_price = float(min_last_price)
        self.max_last_price = float(max_last_price)
        self.max_spread_percent = float(max_spread_percent)
        self.max_candidates = int(max_candidates)

        self.excluded_bases = set(self.STABLECOIN_BASES)
        self.excluded_bases.update(self.TOKENIZED_ASSET_BASES)

        if excluded_bases:
            self.excluded_bases.update(
                str(item).upper().strip()
                for item in excluded_bases
                if item
            )

    # ---------------------------------------------------------
    # Symbol validation
    # ---------------------------------------------------------

    @staticmethod
    def _finite(value: Any) -> bool:
        if isinstance(value, bool):
            return False

        try:
            return math.isfinite(float(value))
        except (TypeError, ValueError, OverflowError):
            return False

    @classmethod
    def _split_symbol(cls, symbol: str) -> Tuple[str, str]:
        normalized = normalize_symbol(symbol)

        if not normalized.endswith("USDT"):
            raise CoinSelectionError(
                f"Unsupported non-USDT pair: {symbol}"
            )

        base = normalized[:-4]

        if not base:
            raise CoinSelectionError(
                f"Invalid trading pair: {symbol}"
            )

        return base, "USDT"

    @classmethod
    def is_excluded_symbol(cls, symbol: str) -> Tuple[bool, str]:
        """
        Return (excluded, reason).

        Suffix matching is deliberately restricted to known
        leveraged-token patterns to avoid rejecting ordinary symbols
        simply because they contain words such as UP or DOWN.
        """

        try:
            base, quote = cls._split_symbol(symbol)
        except Exception:
            return True, "INVALID_SYMBOL"

        if quote != "USDT":
            return True, "NON_USDT_PAIR"

        if base in cls.STABLECOIN_BASES:
            return True, "STABLECOIN"

        if base in cls.TOKENIZED_ASSET_BASES:
            return True, "TOKENIZED_TRADITIONAL_ASSET"

        for suffix in cls.LEVERAGED_SUFFIXES:
            if base.endswith(suffix) and len(base) > len(suffix):
                return True, "LEVERAGED_TOKEN"

        return False, "ELIGIBLE_SYMBOL"

    # ---------------------------------------------------------
    # Market data validation
    # ---------------------------------------------------------

    def _validate_snapshot(
        self,
        snapshot: MarketSnapshot,
    ) -> Tuple[bool, str]:

        if not isinstance(snapshot, MarketSnapshot):
            return False, "INVALID_SNAPSHOT"

        symbol = getattr(snapshot, "symbol", None)

        if not isinstance(symbol, str):
            return False, "INVALID_SYMBOL"

        try:
            normalized = normalize_symbol(symbol)
        except Exception:
            return False, "INVALID_SYMBOL"

        if not normalized.endswith("USDT"):
            return False, "NON_USDT_PAIR"

        fields = {
            "last_price": getattr(snapshot, "last_price", None),
            "quote_volume": getattr(snapshot, "quote_volume", None),
            "base_volume": getattr(snapshot, "base_volume", None),
            "price_change_percent": getattr(
                snapshot,
                "price_change_percent",
                None,
            ),
            "high_price": getattr(snapshot, "high_price", None),
            "low_price": getattr(snapshot, "low_price", None),
        }

        for name, value in fields.items():
            if not self._finite(value):
                return False, f"INVALID_{name.upper()}"

        last_price = float(fields["last_price"])
        quote_volume = float(fields["quote_volume"])
        base_volume = float(fields["base_volume"])
        high_price = float(fields["high_price"])
        low_price = float(fields["low_price"])

        if last_price <= 0:
            return False, "INVALID_LAST_PRICE"

        if quote_volume < 0 or base_volume < 0:
            return False, "NEGATIVE_VOLUME"

        if high_price < low_price:
            return False, "INVALID_24H_RANGE"

        if last_price < low_price or last_price > high_price:
            return False, "LAST_PRICE_OUTSIDE_RANGE"

        return True, "VALID"

    # ---------------------------------------------------------
    # Spread calculation
    # ---------------------------------------------------------

    @staticmethod
    def _calculate_spread(
        snapshot: MarketSnapshot,
    ) -> Optional[float]:

        bid = getattr(snapshot, "bid_price", None)
        ask = getattr(snapshot, "ask_price", None)

        if bid is None or ask is None:
            return None

        try:
            bid_value = float(bid)
            ask_value = float(ask)
        except (TypeError, ValueError, OverflowError):
            return None

        if (
            not math.isfinite(bid_value)
            or not math.isfinite(ask_value)
            or bid_value <= 0
            or ask_value <= 0
            or ask_value < bid_value
        ):
            return None

        midpoint = (bid_value + ask_value) / 2.0

        if midpoint <= 0:
            return None

        return (
            (ask_value - bid_value) / midpoint
        ) * 100.0

    # ---------------------------------------------------------
    # Candidate scoring
    # ---------------------------------------------------------

    def _score_candidate(
        self,
        snapshot: MarketSnapshot,
    ) -> CoinCandidate:

        symbol = normalize_symbol(snapshot.symbol)

        quote_volume = float(snapshot.quote_volume)
        base_volume = float(snapshot.base_volume)
        last_price = float(snapshot.last_price)
        price_change = float(snapshot.price_change_percent)

        spread = self._calculate_spread(snapshot)

        # Volume score: logarithmic scale prevents large caps
        # from dominating every other candidate.
        if quote_volume <= 0:
            volume_score = 0.0
        else:
            volume_score = min(
                100.0,
                max(
                    0.0,
                    (math.log10(quote_volume) - 5.0) * 20.0,
                ),
            )

        # Activity score: a positive base volume and meaningful
        # quote turnover are required for active trading.
        if base_volume <= 0 or quote_volume <= 0:
            activity_score = 0.0
        else:
            activity_score = min(
                100.0,
                max(
                    0.0,
                    (math.log10(quote_volume) - 5.0) * 25.0,
                ),
            )

        # Spread score.
        if spread is None:
            spread_score = 0.0
        else:
            spread_score = max(
                0.0,
                100.0
                * (
                    1.0
                    - spread / self.max_spread_percent
                ),
            )

        # Momentum score rewards movement without treating
        # extreme 24-hour price change as automatically better.
        absolute_change = abs(price_change)

        if absolute_change <= 2:
            momentum_score = 45.0 + absolute_change * 10.0
        elif absolute_change <= 10:
            momentum_score = 65.0 + (
                absolute_change - 2.0
            ) * 3.0
        elif absolute_change <= 20:
            momentum_score = 89.0 - (
                absolute_change - 10.0
            ) * 2.0
        else:
            momentum_score = max(
                0.0,
                69.0 - (
                    absolute_change - 20.0
                ) * 2.0,
            )

        momentum_score = min(
            100.0,
            max(0.0, momentum_score),
        )

        # Initial universe score, not the final signal score.
        selection_score = (
            volume_score * 0.35
            + activity_score * 0.20
            + spread_score * 0.30
            + momentum_score * 0.15
        )

        reasons = [
            "USDT_SPOT_PAIR",
            "SUFFICIENT_24H_QUOTE_VOLUME",
        ]

        if spread is not None:
            reasons.append("BID_ASK_SPREAD_AVAILABLE")

        if spread is not None and spread <= self.max_spread_percent:
            reasons.append("ACCEPTABLE_SPREAD")

        return CoinCandidate(
            symbol=symbol,
            last_price=last_price,
            quote_volume=quote_volume,
            base_volume=base_volume,
            price_change_percent=price_change,
            spread_percent=spread,
            bid_price=getattr(snapshot, "bid_price", None),
            ask_price=getattr(snapshot, "ask_price", None),
            selection_score=round(selection_score, 4),
            volume_score=round(volume_score, 4),
            activity_score=round(activity_score, 4),
            spread_score=round(spread_score, 4),
            momentum_score=round(momentum_score, 4),
            reasons=reasons,
        )

    # ---------------------------------------------------------
    # Main selection
    # ---------------------------------------------------------

    def select_from_snapshots(
        self,
        snapshots: Sequence[MarketSnapshot],
        max_candidates: Optional[int] = None,
    ) -> CoinSelectionResult:

        if not isinstance(snapshots, (list, tuple)):
            raise CoinSelectionError(
                "snapshots must be a list or tuple"
            )

        selected_limit = (
            self.max_candidates
            if max_candidates is None
            else max_candidates
        )

        if (
            isinstance(selected_limit, bool)
            or not isinstance(selected_limit, int)
            or selected_limit < 1
        ):
            raise CoinSelectionError(
                "max_candidates must be a positive integer"
            )

        candidates: List[CoinCandidate] = []
        rejection_reasons: Dict[str, int] = {}
        seen_symbols = set()

        def reject(reason: str) -> None:
            rejection_reasons[reason] = (
                rejection_reasons.get(reason, 0) + 1
            )

        for snapshot in snapshots:
            if not isinstance(snapshot, MarketSnapshot):
                reject("INVALID_SNAPSHOT")
                continue

            symbol = getattr(snapshot, "symbol", "")

            try:
                normalized = normalize_symbol(symbol)
            except Exception:
                reject("INVALID_SYMBOL")
                continue

            if normalized in seen_symbols:
                reject("DUPLICATE_SYMBOL")
                continue

            seen_symbols.add(normalized)

            excluded, reason = self.is_excluded_symbol(normalized)

            if excluded:
                reject(reason)
                continue

            valid, reason = self._validate_snapshot(snapshot)

            if not valid:
                reject(reason)
                continue

            if float(snapshot.last_price) < self.min_last_price:
                reject("PRICE_TOO_LOW")
                continue

            if float(snapshot.last_price) > self.max_last_price:
                reject("PRICE_TOO_HIGH")
                continue

            if float(snapshot.quote_volume) < self.min_quote_volume:
                reject("LOW_24H_QUOTE_VOLUME")
                continue

            spread = self._calculate_spread(snapshot)

            if spread is None:
                reject("MISSING_OR_INVALID_SPREAD")
                continue

            if spread > self.max_spread_percent:
                reject("SPREAD_TOO_WIDE")
                continue

            try:
                candidate = self._score_candidate(snapshot)
                candidates.append(candidate)
            except Exception as exc:
                logger.warning(
                    "Candidate scoring failed for %s: %s",
                    normalized,
                    exc,
                )
                reject("SCORING_ERROR")

        candidates.sort(
            key=lambda item: (
                item.selection_score,
                item.quote_volume,
            ),
            reverse=True,
        )

        final_candidates = candidates[:selected_limit]

        total_rejected = sum(rejection_reasons.values())

        result = CoinSelectionResult(
            candidates=final_candidates,
            rejected_count=total_rejected,
            rejection_reasons=rejection_reasons,
            total_market_pairs=len(snapshots),
        )

        logger.info(
            "Coin selection completed: market=%s eligible=%s rejected=%s",
            len(snapshots),
            len(final_candidates),
            total_rejected,
        )

        return result

    def select_market_candidates(
        self,
        max_candidates: Optional[int] = None,
    ) -> CoinSelectionResult:
        """Fetch all Binance 24-hour tickers and select candidates."""

        try:
            snapshots = self.market_data.get_all_market_tickers()
        except Exception as exc:
            logger.exception(
                "Unable to fetch market data for coin selection"
            )
            raise CoinSelectionError(
                "Market candidate selection failed"
            ) from exc

        return self.select_from_snapshots(
            snapshots=snapshots,
            max_candidates=max_candidates,
        )

    def close(self) -> None:
        if self._owns_market_data:
            self.market_data.close()

    def __enter__(self) -> "CoinSelector":
        return self

    def __exit__(
        self,
        exc_type: Any,
        exc_value: Any,
        traceback: Any,
    ) -> None:
        self.close()
