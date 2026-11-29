
"""
File: fundamental_engine.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Evaluate crypto project fundamentals.
- Score tokenomics, security, adoption, development,
  decentralization and valuation.
- Track data coverage and confidence.
- Identify missing and stale fundamental data.

Important:
- This module does not fetch external data.
- Scores must come from verified or explicitly assessed inputs.
- Missing information is never silently treated as positive.
- Fundamental score alone cannot generate a BUY signal.
"""

from __future__ import annotations

import math

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Optional


@dataclass(frozen=True)
class FundamentalCategory:
    name: str
    weight: float
    score: Optional[float]
    available: bool
    metrics_count: int
    valid_metrics_count: int
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class FundamentalResult:
    symbol: str
    project_name: str

    valid: bool
    status: str

    fundamental_score: Optional[float]
    coverage_percent: float
    confidence: str

    tokenomics_score: Optional[float]
    security_score: Optional[float]
    adoption_score: Optional[float]
    development_score: Optional[float]
    decentralization_score: Optional[float]
    valuation_score: Optional[float]

    categories: tuple[FundamentalCategory, ...]

    missing_categories: tuple[str, ...]
    missing_metrics: tuple[str, ...]
    warnings: tuple[str, ...]

    data_timestamp: Optional[str]
    analysis_timestamp: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class FundamentalEngine:
    """
    Fundamental scoring engine.

    Input format:

    {
        "symbol": "LINKUSDT",
        "project_name": "Chainlink",
        "data_timestamp": "2026-11-29T00:00:00+00:00",

        "metrics": {
            "tokenomics": {
                "score": 80,
                "source": "verified_source",
                "timestamp": "2026-11-29T00:00:00+00:00"
            },
            "security": {
                "score": 90,
                "source": "verified_source",
                "timestamp": "2026-11-29T00:00:00+00:00"
            }
        }
    }

    Every metric score must be independently assessed
    on a 0-100 scale.

    A metric can alternatively be supplied as a number,
    but its source and timestamp will remain unverified.
    """

    VERSION = "4.0.0"

    CATEGORY_WEIGHTS = {
        "tokenomics": 25.0,
        "security": 20.0,
        "adoption": 20.0,
        "development": 15.0,
        "decentralization": 10.0,
        "valuation": 10.0,
    }

    CATEGORY_NAMES = {
        "tokenomics": "Tokenomics",
        "security": "Security",
        "adoption": "Adoption & Usage",
        "development": "Development",
        "decentralization": "Decentralization & Governance",
        "valuation": "Valuation",
    }

    def __init__(
        self,
        minimum_coverage_percent: float = 60.0,
        stale_after_days: int = 30,
        require_sources: bool = False,
    ) -> None:

        self.minimum_coverage_percent = (
            minimum_coverage_percent
        )

        self.stale_after_days = stale_after_days
        self.require_sources = require_sources

        self._validate_config()

    def _validate_config(self) -> None:
        if not math.isfinite(
            float(self.minimum_coverage_percent)
        ):
            raise ValueError(
                "minimum_coverage_percent must be finite."
            )

        if not 0 <= self.minimum_coverage_percent <= 100:
            raise ValueError(
                "minimum_coverage_percent must be 0-100."
            )

        if (
            isinstance(self.stale_after_days, bool)
            or not isinstance(self.stale_after_days, int)
            or self.stale_after_days < 0
        ):
            raise ValueError(
                "stale_after_days must be a non-negative integer."
            )

    @staticmethod
    def _parse_timestamp(
        value: Any,
    ) -> Optional[datetime]:

        if isinstance(value, datetime):
            dt = value

        elif isinstance(value, str):
            try:
                dt = datetime.fromisoformat(
                    value.replace("Z", "+00:00")
                )
            except ValueError:
                return None

        else:
            return None

        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

        return dt.astimezone(timezone.utc)

    @staticmethod
    def _finite_score(value: Any) -> Optional[float]:
        if isinstance(value, bool):
            return None

        try:
            score = float(value)
        except (TypeError, ValueError, OverflowError):
            return None

        if not math.isfinite(score):
            return None

        if not 0 <= score <= 100:
            return None

        return score

    @staticmethod
    def _metric_items(
        category_data: Any,
    ) -> list[tuple[str, Any]]:

        if not isinstance(category_data, dict):
            return []

        return list(category_data.items())

    def _evaluate_category(
        self,
        category: str,
        category_data: Any,
        now: datetime,
    ) -> FundamentalCategory:

        weight = self.CATEGORY_WEIGHTS[category]
        warnings: list[str] = []

        items = self._metric_items(category_data)

        valid_scores: list[float] = []
        stale_count = 0
        unverified_count = 0

        for metric_name, raw_value in items:

            if isinstance(raw_value, dict):
                score_raw = raw_value.get("score")
                source = raw_value.get("source")
                timestamp_raw = raw_value.get("timestamp")
            else:
                score_raw = raw_value
                source = None
                timestamp_raw = None

            score = self._finite_score(score_raw)

            if score is None:
                warnings.append(
                    f"Invalid or missing score: {metric_name}"
                )
                continue

            if not source:
                unverified_count += 1

            if timestamp_raw is not None:
                timestamp = self._parse_timestamp(
                    timestamp_raw
                )

                if timestamp is None:
                    warnings.append(
                        f"Invalid timestamp: {metric_name}"
                    )
                    continue

                age_days = (
                    now - timestamp
                ).total_seconds() / 86400.0

                if age_days < -1:
                    warnings.append(
                        f"Future timestamp rejected: {metric_name}"
                    )
                    continue

                if age_days > self.stale_after_days:
                    stale_count += 1
                    warnings.append(
                        f"Stale data: {metric_name}"
                    )
                    continue

            elif self.require_sources:
                warnings.append(
                    f"Timestamp missing: {metric_name}"
                )
                continue

            valid_scores.append(score)

        metrics_count = len(items)
        valid_count = len(valid_scores)

        if metrics_count == 0:
            return FundamentalCategory(
                name=self.CATEGORY_NAMES[category],
                weight=weight,
                score=None,
                available=False,
                metrics_count=0,
                valid_metrics_count=0,
                warnings=("No metric data supplied.",),
            )

        # A category score is the arithmetic mean
        # of its valid supplied metric scores.
        category_score = (
            sum(valid_scores) / len(valid_scores)
            if valid_scores
            else None
        )

        if stale_count:
            warnings.append(
                f"{stale_count} stale metric(s) excluded."
            )

        if unverified_count:
            warnings.append(
                f"{unverified_count} metric(s) lack source metadata."
            )

        if valid_count < metrics_count:
            warnings.append(
                "Some supplied metrics were excluded."
            )

        return FundamentalCategory(
            name=self.CATEGORY_NAMES[category],
            weight=weight,
            score=(
                round(category_score, 2)
                if category_score is not None
                else None
            ),
            available=category_score is not None,
            metrics_count=metrics_count,
            valid_metrics_count=valid_count,
            warnings=tuple(warnings),
        )

    def analyze(
        self,
        data: dict[str, Any],
        now: Optional[datetime] = None,
    ) -> FundamentalResult:

        if not isinstance(data, dict):
            raise TypeError("Fundamental input must be a dictionary.")

        current_time = now or datetime.now(timezone.utc)

        if current_time.tzinfo is None:
            current_time = current_time.replace(
                tzinfo=timezone.utc
            )

        current_time = current_time.astimezone(timezone.utc)

        symbol = str(
            data.get("symbol", "UNKNOWN")
        ).strip().upper()

        project_name = str(
            data.get("project_name", "Unknown Project")
        ).strip()

        metrics = data.get("metrics", {})

        if not isinstance(metrics, dict):
            metrics = {}

        warnings: list[str] = []

        categories: list[FundamentalCategory] = []

        missing_categories: list[str] = []
        missing_metrics: list[str] = []

        weighted_score = 0.0
        available_weight = 0.0

        for category, weight in self.CATEGORY_WEIGHTS.items():

            category_data = metrics.get(category)

            result = self._evaluate_category(
                category,
                category_data,
                current_time,
            )

            categories.append(result)

            if result.score is None:
                missing_categories.append(
                    self.CATEGORY_NAMES[category]
                )

                missing_metrics.append(category)
                continue

            weighted_score += result.score * weight
            available_weight += weight

        coverage = available_weight

        if available_weight > 0:
            # Normalize only over available category weights.
            # Coverage is reported separately to prevent
            # incomplete data from appearing fully reliable.
            fundamental_score = (
                weighted_score / available_weight
            )
        else:
            fundamental_score = None

        if coverage < self.minimum_coverage_percent:
            warnings.append(
                "Insufficient fundamental data coverage."
            )

        if missing_categories:
            warnings.append(
                "Some fundamental categories are missing."
            )

        data_timestamp_raw = data.get("data_timestamp")

        parsed_data_timestamp = self._parse_timestamp(
            data_timestamp_raw
        )

        if data_timestamp_raw is not None:
            if parsed_data_timestamp is None:
                warnings.append(
                    "Overall data timestamp is invalid."
                )
            else:
                age_days = (
                    current_time - parsed_data_timestamp
                ).total_seconds() / 86400.0

                if age_days > self.stale_after_days:
                    warnings.append(
                        "Overall fundamental dataset is stale."
                    )

                if age_days < -1:
                    warnings.append(
                        "Overall data timestamp is in the future."
                    )

        if fundamental_score is None:
            status = "INSUFFICIENT_DATA"
            confidence = "NONE"

        elif coverage < self.minimum_coverage_percent:
            status = "INSUFFICIENT_DATA"
            confidence = "LOW"

        elif coverage < 80:
            status = "PARTIAL_DATA"
            confidence = "MODERATE"

        else:
            confidence = "HIGH"

            if fundamental_score >= 85:
                status = "STRONG"
            elif fundamental_score >= 70:
                status = "GOOD"
            elif fundamental_score >= 50:
                status = "AVERAGE"
            else:
                status = "WEAK"

        # Do not present incomplete data as a complete
        # fundamental assessment.
        valid = (
            fundamental_score is not None
            and coverage >= self.minimum_coverage_percent
        )

        score_map = {
            category: result.score
            for category, result in zip(
                self.CATEGORY_WEIGHTS,
                categories,
            )
        }

        return FundamentalResult(
            symbol=symbol,
            project_name=project_name,
            valid=valid,
            status=status,
            fundamental_score=(
                round(fundamental_score, 2)
                if fundamental_score is not None
                else None
            ),
            coverage_percent=round(coverage, 2),
            confidence=confidence,
            tokenomics_score=score_map["tokenomics"],
            security_score=score_map["security"],
            adoption_score=score_map["adoption"],
            development_score=score_map["development"],
            decentralization_score=score_map["decentralization"],
            valuation_score=score_map["valuation"],
            categories=tuple(categories),
            missing_categories=tuple(missing_categories),
            missing_metrics=tuple(missing_metrics),
            warnings=tuple(warnings),
            data_timestamp=(
                parsed_data_timestamp.isoformat()
                if parsed_data_timestamp
                else None
            ),
            analysis_timestamp=current_time.isoformat(),
        )

    def evaluate(
        self,
        data: dict[str, Any],
        now: Optional[datetime] = None,
    ) -> FundamentalResult:
        """Compatibility alias for analyze()."""
        return self.analyze(data, now=now)
