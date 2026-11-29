
"""
File: scoring_engine.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Combine the seven intelligence layers.
- Calculate weighted signal scores.
- Apply explicit validation gates.
- Classify approved signal candidates.
- Preserve missing-data transparency.

Spot only:
- No futures.
- No margin.
- No short selling.

Important:
- A high score is not a guarantee of profitability.
- This module does not execute trades.
- This module does not independently approve final signals.
"""

from __future__ import annotations

import math

from dataclasses import dataclass, asdict
from typing import Any, Optional


@dataclass(frozen=True)
class LayerContribution:
    layer: str
    weight: float
    raw_score: Optional[float]
    weighted_points: Optional[float]
    available: bool
    reason: Optional[str]


@dataclass(frozen=True)
class ScoringResult:
    valid: bool
    approved: bool

    classification: str
    total_score: Optional[float]

    excellent_threshold: float
    strong_threshold: float

    available_weight: float
    coverage_percent: float

    contributions: tuple[LayerContribution, ...]

    failed_gates: tuple[str, ...]
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ScoringEngine:
    """
    Seven-layer weighted scoring engine.

    Expected input:

    layer_scores = {
        "btc_regime": 80,
        "technical_structure": 90,
        "volume_momentum": 75,
        "liquidity_orderflow": 85,
        "entry_quality": 80,
        "risk_reward": 90,
        "fundamental": 75
    }

    Scores must be normalized to 0-100 before submission.

    Optional gates:

    gates = {
        "data_valid": True,
        "spot_pair_valid": True,
        "entry_valid": True,
        "risk_valid": True,
        "liquidity_valid": True,
        "btc_permission": True
    }

    A False gate blocks approval regardless of score.

    Missing layer scores are not silently replaced with zero.
    An incomplete seven-layer score cannot be approved.
    """

    VERSION = "4.0.0"

    LAYER_WEIGHTS = {
        "btc_regime": 15.0,
        "technical_structure": 20.0,
        "volume_momentum": 15.0,
        "liquidity_orderflow": 15.0,
        "entry_quality": 15.0,
        "risk_reward": 10.0,
        "fundamental": 10.0,
    }

    LAYER_ALIASES = {
        "btc_regime": (
            "btc_regime",
            "btc_market_regime",
            "btc",
        ),
        "technical_structure": (
            "technical_structure",
            "technical",
            "structure",
        ),
        "volume_momentum": (
            "volume_momentum",
            "volume",
        ),
        "liquidity_orderflow": (
            "liquidity_orderflow",
            "liquidity",
            "orderflow",
            "order_book",
        ),
        "entry_quality": (
            "entry_quality",
            "entry",
        ),
        "risk_reward": (
            "risk_reward",
            "risk",
            "risk_management",
        ),
        "fundamental": (
            "fundamental",
            "fundamentals",
        ),
    }

    DEFAULT_GATES = (
        "data_valid",
        "spot_pair_valid",
        "entry_valid",
        "risk_valid",
        "liquidity_valid",
        "btc_permission",
    )

    def __init__(
        self,
        excellent_threshold: float = 85.0,
        strong_threshold: float = 75.0,
        require_all_layers: bool = True,
    ) -> None:

        self.excellent_threshold = excellent_threshold
        self.strong_threshold = strong_threshold
        self.require_all_layers = require_all_layers

        self._validate_config()

    def _validate_config(self) -> None:

        for name, value in (
            ("excellent_threshold", self.excellent_threshold),
            ("strong_threshold", self.strong_threshold),
        ):
            if isinstance(value, bool):
                raise ValueError(f"{name} must be numeric.")

            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                raise ValueError(f"{name} must be numeric.")

            if not math.isfinite(number):
                raise ValueError(f"{name} must be finite.")

            if not 0 <= number <= 100:
                raise ValueError(f"{name} must be between 0 and 100.")

        if self.strong_threshold >= self.excellent_threshold:
            raise ValueError(
                "Strong threshold must be lower than excellent threshold."
            )

        if not isinstance(self.require_all_layers, bool):
            raise ValueError("require_all_layers must be boolean.")

        total_weight = sum(self.LAYER_WEIGHTS.values())

        if not math.isclose(total_weight, 100.0):
            raise ValueError(
                "Layer weights must total exactly 100."
            )

    @staticmethod
    def _get_value(
        obj: Any,
        *names: str,
        default: Any = None,
    ) -> Any:

        for name in names:
            if isinstance(obj, dict):
                if name in obj:
                    return obj[name]

            elif hasattr(obj, name):
                return getattr(obj, name)

        return default

    @staticmethod
    def _normalize_score(value: Any) -> Optional[float]:

        if value is None or isinstance(value, bool):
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

    def _extract_score(
        self,
        layer_data: Any,
    ) -> tuple[Optional[float], Optional[str]]:

        if layer_data is None:
            return None, "Layer data is missing."

        if isinstance(layer_data, (int, float)) and not isinstance(
            layer_data, bool
        ):
            score = self._normalize_score(layer_data)

            if score is None:
                return None, "Invalid numeric score."

            return score, None

        raw_score = self._get_value(
            layer_data,
            "score",
            "total_score",
            "normalized_score",
            "layer_score",
        )

        score = self._normalize_score(raw_score)

        if score is None:
            return None, "No valid normalized score found."

        valid_flag = self._get_value(
            layer_data,
            "valid",
            "available",
            default=True,
        )

        if valid_flag is False:
            return None, "Layer is marked invalid."

        return score, None

    def _find_layer_data(
        self,
        layer_scores: dict[str, Any],
        layer_name: str,
    ) -> Any:

        for alias in self.LAYER_ALIASES[layer_name]:
            if alias in layer_scores:
                return layer_scores[alias]

        return None

    def _evaluate_gates(
        self,
        gates: Optional[dict[str, Any]],
    ) -> tuple[list[str], list[str]]:

        failed: list[str] = []
        warnings: list[str] = []

        if gates is None:
            warnings.append(
                "No validation gates supplied; final approval is blocked."
            )
            return failed, warnings

        if not isinstance(gates, dict):
            warnings.append(
                "Validation gates must be supplied as a dictionary."
            )
            return failed, warnings

        for gate_name in self.DEFAULT_GATES:

            if gate_name not in gates:
                warnings.append(
                    f"Validation gate missing: {gate_name}"
                )
                failed.append(gate_name)
                continue

            value = gates[gate_name]

            if not isinstance(value, bool):
                warnings.append(
                    f"Validation gate is not boolean: {gate_name}"
                )
                failed.append(gate_name)
                continue

            if value is False:
                failed.append(gate_name)

        # Additional explicitly supplied gates are also enforced.
        for gate_name, value in gates.items():

            if gate_name in self.DEFAULT_GATES:
                continue

            if not isinstance(value, bool):
                warnings.append(
                    f"Additional gate is not boolean: {gate_name}"
                )
                failed.append(str(gate_name))

            elif value is False:
                failed.append(str(gate_name))

        return sorted(set(failed)), warnings

    def analyze(
        self,
        layer_scores: dict[str, Any],
        gates: Optional[dict[str, Any]] = None,
    ) -> ScoringResult:

        if not isinstance(layer_scores, dict):
            raise TypeError(
                "layer_scores must be a dictionary."
            )

        contributions: list[LayerContribution] = []

        weighted_total = 0.0
        available_weight = 0.0

        missing_layers: list[str] = []

        for layer_name, weight in self.LAYER_WEIGHTS.items():

            layer_data = self._find_layer_data(
                layer_scores,
                layer_name,
            )

            raw_score, reason = self._extract_score(
                layer_data
            )

            if raw_score is None:

                missing_layers.append(layer_name)

                contributions.append(
                    LayerContribution(
                        layer=layer_name,
                        weight=weight,
                        raw_score=None,
                        weighted_points=None,
                        available=False,
                        reason=reason,
                    )
                )

                continue

            weighted_points = raw_score * weight / 100.0

            weighted_total += weighted_points
            available_weight += weight

            contributions.append(
                LayerContribution(
                    layer=layer_name,
                    weight=weight,
                    raw_score=round(raw_score, 2),
                    weighted_points=round(
                        weighted_points,
                        4,
                    ),
                    available=True,
                    reason=None,
                )
            )

        coverage = available_weight

        failed_gates, gate_warnings = self._evaluate_gates(
            gates
        )

        warnings = list(gate_warnings)

        if missing_layers:
            warnings.append(
                "Missing or invalid layers: "
                + ", ".join(missing_layers)
            )

        if self.require_all_layers and missing_layers:
            valid = False
        else:
            valid = available_weight > 0

        if not valid:
            total_score = None
            classification = "INSUFFICIENT_DATA"

        else:
            # When incomplete scoring is explicitly allowed,
            # normalize over available weights.
            total_score = (
                weighted_total / available_weight * 100.0
            )

            total_score = round(
                max(0.0, min(100.0, total_score)),
                2,
            )

            if total_score >= self.excellent_threshold:
                classification = "EXCELLENT BUY"

            elif total_score >= self.strong_threshold:
                classification = "STRONG BUY"

            else:
                classification = "NO APPROVED SIGNAL"

        approved = (
            valid
            and not missing_layers
            and not failed_gates
            and classification in (
                "EXCELLENT BUY",
                "STRONG BUY",
            )
        )

        if not approved and classification in (
            "EXCELLENT BUY",
            "STRONG BUY",
        ):
            warnings.append(
                "Score threshold reached, but approval gates failed."
            )

        return ScoringResult(
            valid=valid,
            approved=approved,
            classification=classification,
            total_score=total_score,
            excellent_threshold=self.excellent_threshold,
            strong_threshold=self.strong_threshold,
            available_weight=round(available_weight, 2),
            coverage_percent=round(coverage, 2),
            contributions=tuple(contributions),
            failed_gates=tuple(failed_gates),
            warnings=tuple(warnings),
        )

    def evaluate(
        self,
        layer_scores: dict[str, Any],
        gates: Optional[dict[str, Any]] = None,
    ) -> ScoringResult:
        """Compatibility alias for analyze()."""
        return self.analyze(
            layer_scores=layer_scores,
            gates=gates,
        )
