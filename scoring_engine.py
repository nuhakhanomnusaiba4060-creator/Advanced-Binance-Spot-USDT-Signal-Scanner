
"""
File: scoring_engine.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1
Formula Version: 4.0.1
Python: 3.11+

Purpose:
- Calculate a weighted 7-layer signal score.
- Validate required analysis layers.
- Enforce mandatory approval gates.
- Classify approved Spot BUY signals.
- Provide a stable ScoringResult interface.

Dependencies:
- Python standard library only.

Restrictions:
- Binance Spot USDT only.
- BUY only.
- No Futures, Margin, Short or order execution.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from math import isfinite
from typing import Any, Dict, Optional, Tuple


# ============================================================
# RESULT MODEL
# ============================================================

@dataclass(frozen=True)
class ScoringResult:
    valid: bool
    approved: bool
    score: float
    classification: str

    layer_scores: Dict[str, float]
    weighted_scores: Dict[str, float]
    layer_weights: Dict[str, float]

    gates: Dict[str, bool]
    gates_passed: Tuple[str, ...]
    gates_failed: Tuple[str, ...]

    missing_layers: Tuple[str, ...]
    invalid_layers: Tuple[str, ...]

    reasons: Tuple[str, ...]
    warnings: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)

        for key in (
            "gates_passed",
            "gates_failed",
            "missing_layers",
            "invalid_layers",
            "reasons",
            "warnings",
        ):
            result[key] = list(result[key])

        return result

    @property
    def is_approved(self) -> bool:
        return self.approved


# ============================================================
# SCORING ENGINE
# ============================================================

class ScoringEngine:
    VERSION = "4.0.1"

    LAYER_WEIGHTS = {
        "btc_regime": 15.0,
        "technical_structure": 20.0,
        "volume_momentum": 15.0,
        "liquidity_orderflow": 15.0,
        "entry_quality": 15.0,
        "risk_reward": 10.0,
        "fundamental": 10.0,
    }

    STRONG_MIN_SCORE = 75.0
    EXCELLENT_MIN_SCORE = 85.0

    REQUIRE_ALL_LAYERS = True

    REQUIRED_GATES = (
        "data_valid",
        "spot_pair_valid",
        "entry_valid",
        "risk_valid",
        "liquidity_valid",
        "btc_permission",
    )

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
            "momentum",
        ),
        "liquidity_orderflow": (
            "liquidity_orderflow",
            "liquidity_order_flow",
            "liquidity",
            "orderflow",
        ),
        "entry_quality": (
            "entry_quality",
            "entry",
        ),
        "risk_reward": (
            "risk_reward",
            "risk",
            "reward_risk",
        ),
        "fundamental": (
            "fundamental",
            "fundamental_onchain",
            "onchain",
        ),
    }

    # --------------------------------------------------------
    # PUBLIC API
    # --------------------------------------------------------

    def analyze(
        self,
        layer_scores: Dict[str, Any],
        gates: Optional[Dict[str, Any]] = None,
    ) -> ScoringResult:

        reasons = []
        warnings = []

        if not isinstance(layer_scores, dict):
            return self._invalid_result(
                "layer_scores অবশ্যই Dictionary হতে হবে"
            )

        normalized = {}
        missing = []
        invalid = []

        # ----------------------------------------------------
        # NORMALIZE LAYER SCORES
        # ----------------------------------------------------

        for layer in self.LAYER_WEIGHTS:

            raw_value = self._find_layer_value(
                layer_scores,
                layer,
            )

            if raw_value is None:
                missing.append(layer)
                continue

            value = self._extract_score(raw_value)

            if value is None:
                invalid.append(layer)
                continue

            if not 0.0 <= value <= 100.0:
                invalid.append(layer)
                continue

            normalized[layer] = value

        if missing:
            warnings.append(
                "কিছু Analysis Layer-এর তথ্য পাওয়া যায়নি"
            )

        if invalid:
            warnings.append(
                "কিছু Analysis Layer-এর Score সঠিক নয়"
            )

        if self.REQUIRE_ALL_LAYERS and (
            missing or invalid
        ):
            return self._incomplete_result(
                normalized=normalized,
                missing=missing,
                invalid=invalid,
                warnings=warnings,
            )

        if not normalized:
            return self._incomplete_result(
                normalized={},
                missing=list(self.LAYER_WEIGHTS),
                invalid=[],
                warnings=["কোনো বৈধ Layer Score পাওয়া যায়নি"],
            )

        # ----------------------------------------------------
        # WEIGHTED SCORE
        # ----------------------------------------------------

        weighted_scores = {}

        for layer, score in normalized.items():

            weight = self.LAYER_WEIGHTS[layer]

            weighted_scores[layer] = (
                score * weight / 100.0
            )

        total_score = sum(
            weighted_scores.values()
        )

        # All layers are mandatory in this version.
        # Do not re-normalize incomplete layer weights.

        total_score = round(
            max(0.0, min(100.0, total_score)),
            2,
        )

        # ----------------------------------------------------
        # APPROVAL GATES
        # ----------------------------------------------------

        normalized_gates = {}
        gates_passed = []
        gates_failed = []

        if not isinstance(gates, dict):
            gates = {}

        for gate in self.REQUIRED_GATES:

            value = gates.get(gate)

            # Only explicit True passes.
            # Missing, False, None, 1 and "true" do not pass.
            passed = value is True

            normalized_gates[gate] = passed

            if passed:
                gates_passed.append(gate)
            else:
                gates_failed.append(gate)

        if gates_failed:
            reasons.append(
                "এক বা একাধিক বাধ্যতামূলক Approval Gate পাস হয়নি"
            )

        # ----------------------------------------------------
        # CLASSIFICATION
        # ----------------------------------------------------

        if total_score >= self.EXCELLENT_MIN_SCORE:
            classification = "EXCELLENT BUY"

        elif total_score >= self.STRONG_MIN_SCORE:
            classification = "STRONG BUY"

        else:
            classification = "NO APPROVED SIGNAL"

            reasons.append(
                "মোট Score অনুমোদনের ন্যূনতম সীমার নিচে"
            )

        # ----------------------------------------------------
        # FINAL APPROVAL
        # ----------------------------------------------------

        approved = (
            total_score >= self.STRONG_MIN_SCORE
            and len(gates_failed) == 0
            and not missing
            and not invalid
        )

        if not approved:
            classification = "NO APPROVED SIGNAL"

        else:
            reasons.append(
                "সব Layer ও Approval Gate পাস হয়েছে"
            )

        return ScoringResult(
            valid=True,
            approved=approved,
            score=total_score,
            classification=classification,

            layer_scores=dict(normalized),
            weighted_scores=dict(weighted_scores),
            layer_weights=dict(self.LAYER_WEIGHTS),

            gates=normalized_gates,
            gates_passed=tuple(gates_passed),
            gates_failed=tuple(gates_failed),

            missing_layers=tuple(missing),
            invalid_layers=tuple(invalid),

            reasons=tuple(reasons),
            warnings=tuple(warnings),
        )

    def evaluate(
        self,
        layer_scores: Dict[str, Any],
        gates: Optional[Dict[str, Any]] = None,
    ) -> ScoringResult:
        """Compatibility alias."""
        return self.analyze(
            layer_scores=layer_scores,
            gates=gates,
        )

    # --------------------------------------------------------
    # LAYER INPUT HANDLING
    # --------------------------------------------------------

    def _find_layer_value(
        self,
        source: Dict[str, Any],
        canonical_name: str,
    ) -> Any:

        aliases = self.LAYER_ALIASES.get(
            canonical_name,
            (canonical_name,),
        )

        for alias in aliases:

            if alias in source:
                return source[alias]

        return None

    @staticmethod
    def _extract_score(value: Any) -> Optional[float]:

        # A layer may provide a numeric score directly.
        if isinstance(value, bool):
            return None

        if isinstance(value, (int, float)):
            number = float(value)

            if isfinite(number):
                return number

            return None

        # Or provide a structured score.
        if isinstance(value, dict):

            for key in (
                "score",
                "normalized_score",
                "value",
            ):
                if key in value:
                    return ScoringEngine._extract_score(
                        value[key]
                    )

        # Or an object containing a score attribute.
        for key in (
            "score",
            "normalized_score",
            "value",
        ):
            if hasattr(value, key):
                return ScoringEngine._extract_score(
                    getattr(value, key)
                )

        return None

    # --------------------------------------------------------
    # INVALID RESULT
    # --------------------------------------------------------

    def _invalid_result(
        self,
        reason: str,
    ) -> ScoringResult:

        return ScoringResult(
            valid=False,
            approved=False,
            score=0.0,
            classification="INSUFFICIENT_DATA",

            layer_scores={},
            weighted_scores={},
            layer_weights=dict(self.LAYER_WEIGHTS),

            gates={},
            gates_passed=(),
            gates_failed=tuple(self.REQUIRED_GATES),

            missing_layers=tuple(self.LAYER_WEIGHTS),
            invalid_layers=(),

            reasons=(reason,),
            warnings=(),
        )

    # --------------------------------------------------------
    # INCOMPLETE RESULT
    # --------------------------------------------------------

    def _incomplete_result(
        self,
        normalized: Dict[str, float],
        missing: list,
        invalid: list,
        warnings: list,
    ) -> ScoringResult:

        return ScoringResult(
            valid=False,
            approved=False,
            score=0.0,
            classification="INSUFFICIENT_DATA",

            layer_scores=dict(normalized),
            weighted_scores={},
            layer_weights=dict(self.LAYER_WEIGHTS),

            gates={},
            gates_passed=(),
            gates_failed=tuple(self.REQUIRED_GATES),

            missing_layers=tuple(missing),
            invalid_layers=tuple(invalid),

            reasons=(
                "সম্পূর্ণ ৭টি Analysis Layer ছাড়া Signal অনুমোদিত নয়",
            ),
            warnings=tuple(warnings),
        )


# ============================================================
# MODULE EXPORTS
# ============================================================

__all__ = [
    "ScoringResult",
    "ScoringEngine",
]
