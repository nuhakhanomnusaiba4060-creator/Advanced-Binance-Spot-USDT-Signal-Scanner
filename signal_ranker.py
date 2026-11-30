
"""
File: signal_ranker.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1
Python: 3.11+

Purpose:
Rank already validated Spot BUY candidates.

This module:
- Does not generate signals.
- Does not approve signals.
- Does not change entry or stop-loss prices.
- Does not execute trades.
- Ranks only candidates approved by SignalValidator.

Trading mode:
Binance Spot USDT only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional
import math


@dataclass
class RankedSignal:
    symbol: str
    rank: int
    ranking_score: float
    original_score: float
    net_rr: float
    entry_quality: float
    liquidity_score: float
    risk_efficiency: float
    classification: str
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "rank": self.rank,
            "ranking_score": round(self.ranking_score, 4),
            "original_score": round(self.original_score, 4),
            "net_rr": round(self.net_rr, 4),
            "entry_quality": round(self.entry_quality, 4),
            "liquidity_score": round(self.liquidity_score, 4),
            "risk_efficiency": round(self.risk_efficiency, 4),
            "classification": self.classification,
            "reasons": list(self.reasons),
        }


@dataclass
class RankingResult:
    ranked_signals: list[RankedSignal]
    total_candidates: int
    approved_candidates: int
    rejected_candidates: int
    top_symbol: Optional[str]
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ranked_signals": [
                item.to_dict() for item in self.ranked_signals
            ],
            "total_candidates": self.total_candidates,
            "approved_candidates": self.approved_candidates,
            "rejected_candidates": self.rejected_candidates,
            "top_symbol": self.top_symbol,
            "status": self.status,
        }


class SignalRanker:
    """
    Deterministic ranking engine for validated Spot BUY candidates.

    Ranking weights:
        Seven-layer score: 40%
        Net Risk/Reward: 20%
        Entry quality: 15%
        Liquidity quality: 15%
        Risk efficiency: 10%

    BTC regime and validation approval are mandatory gates,
    not ranking bonuses.
    """

    VERSION = "4.0.1"

    WEIGHTS = {
        "score": 0.40,
        "net_rr": 0.20,
        "entry_quality": 0.15,
        "liquidity": 0.15,
        "risk_efficiency": 0.10,
    }

    MIN_SCORE = 75.0
    MAX_SCORE = 100.0

    MIN_NET_RR = 1.50
    RR_NORMALIZATION_CAP = 3.0

    MAX_RISK_PERCENT = 1.0

    def __init__(
        self,
        max_signals: int = 3,
        min_score: float = MIN_SCORE,
        min_net_rr: float = MIN_NET_RR,
    ) -> None:

        self.max_signals = max(1, int(max_signals))

        self.min_score = self._positive(
            min_score, self.MIN_SCORE
        )

        self.min_net_rr = self._positive(
            min_net_rr, self.MIN_NET_RR
        )

    # --------------------------------------------------
    # Safe extraction
    # --------------------------------------------------

    @staticmethod
    def _get(
        obj: Any,
        *names: str,
        default: Any = None,
    ) -> Any:

        if obj is None:
            return default

        for name in names:

            if isinstance(obj, dict):

                if name in obj and obj[name] is not None:
                    return obj[name]

            else:

                value = getattr(obj, name, None)

                if value is not None:
                    return value

        return default

    @staticmethod
    def _number(value: Any) -> Optional[float]:

        if value is None or isinstance(value, bool):
            return None

        try:
            number = float(value)

            if math.isfinite(number):
                return number

        except (TypeError, ValueError, OverflowError):
            pass

        return None

    @classmethod
    def _positive(
        cls,
        value: Any,
        default: float,
    ) -> float:

        number = cls._number(value)

        if number is None or number <= 0:
            return default

        return number

    @classmethod
    def _bounded_score(
        cls,
        value: Any,
        default: Optional[float] = None,
    ) -> Optional[float]:

        number = cls._number(value)

        if number is None:
            return default

        return max(0.0, min(100.0, number))

    @staticmethod
    def _symbol(candidate: Any) -> str:

        value = SignalRanker._get(
            candidate,
            "symbol",
            default="",
        )

        if not isinstance(value, str):
            return ""

        return value.strip().upper()

    # --------------------------------------------------
    # Candidate extraction
    # --------------------------------------------------

    def _validation_approved(self, candidate: Any) -> bool:

        validation = self._get(
            candidate,
            "validation",
            "validation_result",
            "validator_result",
        )

        approved = self._get(
            validation,
            "approved",
            default=None,
        )

        return approved is True

    def _extract_score(self, candidate: Any) -> Optional[float]:

        scoring = self._get(
            candidate,
            "scoring",
            "signal_score",
        )

        score = self._number(
            self._get(
                scoring,
                "total_score",
                "score",
                "total",
                default=self._get(
                    candidate,
                    "original_score",
                    "total_score",
                ),
            )
        )

        if score is None:
            return None

        if score < self.min_score or score > self.MAX_SCORE:
            return None

        return score

    def _extract_net_rr(self, candidate: Any) -> Optional[float]:

        risk = self._get(
            candidate,
            "risk_result",
            "risk",
        )

        rr = self._number(
            self._get(
                risk,
                "net_rr_t2",
                "net_rr",
                "net_risk_reward",
                "net_risk_reward_ratio",
                "risk_reward_ratio",
                default=self._get(candidate, "net_rr"),
            )
        )

        if rr is None or rr < self.min_net_rr:
            return None

        return rr

    def _extract_entry_quality(
        self,
        candidate: Any,
    ) -> Optional[float]:

        entry = self._get(
            candidate,
            "entry_plan",
            "entry",
        )

        value = self._number(
            self._get(
                entry,
                "entry_quality_score",
                "quality_score",
                "entry_quality",
                "score",
            )
        )

        return self._bounded_score(value)

    def _extract_liquidity(
        self,
        candidate: Any,
    ) -> Optional[float]:

        liquidity = self._get(
            candidate,
            "liquidity",
            "liquidity_result",
        )

        value = self._number(
            self._get(
                liquidity,
                "score",
                "liquidity_score",
                "quality_score",
            )
        )

        return self._bounded_score(value)

    def _extract_risk_efficiency(
        self,
        candidate: Any,
    ) -> Optional[float]:

        risk = self._get(
            candidate,
            "risk_result",
            "risk",
        )

        risk_percent = self._number(
            self._get(
                risk,
                "risk_percent",
                "actual_risk_percent",
            )
        )

        if risk_percent is None:
            return None

        if risk_percent <= 0 or risk_percent > self.MAX_RISK_PERCENT:
            return None

        # Lower risk receives a higher efficiency score.
        efficiency = (
            100.0
            * (self.MAX_RISK_PERCENT / risk_percent)
        )

        return max(0.0, min(100.0, efficiency))

    # --------------------------------------------------
    # Ranking calculation
    # --------------------------------------------------

    def _calculate(
        self,
        candidate: Any,
    ) -> Optional[RankedSignal]:

        if not self._validation_approved(candidate):
            return None

        symbol = self._symbol(candidate)

        if not symbol.endswith("USDT"):
            return None

        score = self._extract_score(candidate)
        net_rr = self._extract_net_rr(candidate)
        entry_quality = self._extract_entry_quality(candidate)
        liquidity = self._extract_liquidity(candidate)
        risk_efficiency = self._extract_risk_efficiency(candidate)

        # Missing critical metrics must not receive fabricated scores.
        if any(
            value is None
            for value in (
                score,
                net_rr,
                entry_quality,
                liquidity,
                risk_efficiency,
            )
        ):
            return None

        rr_score = (
            min(net_rr, self.RR_NORMALIZATION_CAP)
            / self.RR_NORMALIZATION_CAP
        ) * 100.0

        ranking_score = (
            score * self.WEIGHTS["score"]
            + rr_score * self.WEIGHTS["net_rr"]
            + entry_quality * self.WEIGHTS["entry_quality"]
            + liquidity * self.WEIGHTS["liquidity"]
            + risk_efficiency * self.WEIGHTS["risk_efficiency"]
        )

        if score >= 85:
            classification = "EXCELLENT BUY"
        else:
            classification = "STRONG BUY"

        reasons = [
            f"Validated candidate with score {score:.2f}/100.",
            f"Net Risk/Reward: {net_rr:.2f}.",
            f"Ranking score: {ranking_score:.2f}/100.",
        ]

        return RankedSignal(
            symbol=symbol,
            rank=0,
            ranking_score=ranking_score,
            original_score=score,
            net_rr=net_rr,
            entry_quality=entry_quality,
            liquidity_score=liquidity,
            risk_efficiency=risk_efficiency,
            classification=classification,
            reasons=reasons,
        )

    # --------------------------------------------------
    # Public methods
    # --------------------------------------------------

    def rank(
        self,
        candidates: Optional[list[Any]],
        max_signals: Optional[int] = None,
    ) -> RankingResult:

        if candidates is None:
            candidates = []

        if not isinstance(candidates, (list, tuple)):
            candidates = []

        ranked: list[RankedSignal] = []

        seen_symbols: set[str] = set()

        for candidate in candidates:

            item = self._calculate(candidate)

            if item is None:
                continue

            # Only one candidate per trading pair.
            if item.symbol in seen_symbols:
                continue

            seen_symbols.add(item.symbol)
            ranked.append(item)

        # Deterministic sorting:
        # 1. Higher ranking score
        # 2. Higher original score
        # 3. Higher net R:R
        # 4. Alphabetical symbol
        ranked.sort(
            key=lambda item: (
                -item.ranking_score,
                -item.original_score,
                -item.net_rr,
                item.symbol,
            )
        )

        for index, item in enumerate(ranked, start=1):
            item.rank = index

        limit = (
            self.max_signals
            if max_signals is None
            else max(1, int(max_signals))
        )

        total = len(candidates)
        approved = len(ranked)
        rejected = max(0, total - approved)

        selected = ranked[:limit]

        if selected:
            status = "RANKED"
            top_symbol = selected[0].symbol
        else:
            status = "NO_APPROVED_CANDIDATES"
            top_symbol = None

        return RankingResult(
            ranked_signals=selected,
            total_candidates=total,
            approved_candidates=approved,
            rejected_candidates=rejected,
            top_symbol=top_symbol,
            status=status,
        )

    def rank_candidates(
        self,
        candidates: Optional[list[Any]],
        max_signals: Optional[int] = None,
    ) -> RankingResult:
        """Compatibility alias."""
        return self.rank(candidates, max_signals)


def rank_signals(
    candidates: Optional[list[Any]],
    max_signals: int = 3,
) -> RankingResult:
    """Convenience function."""
    return SignalRanker(
        max_signals=max_signals
    ).rank(candidates)
