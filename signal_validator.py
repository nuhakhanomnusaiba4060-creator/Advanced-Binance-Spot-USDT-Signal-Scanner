
"""
File: signal_validator.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1
Formula Version: 4.0.1
Python: 3.11+

Purpose:
- Validate final Binance Spot BUY signals.
- Check market, BTC regime, entry, risk and scoring.
- Enforce strict Spot USDT and BUY-only rules.
- Validate market data freshness.
- Detect duplicate signals.
- Return detailed validation diagnostics.

Dependencies:
- Python standard library only.

Restrictions:
- Spot BUY only.
- No Futures, Margin, Short or order execution.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from math import isfinite
from time import time
from typing import Any, Dict, Optional, Tuple


# ============================================================
# RESULT MODEL
# ============================================================

@dataclass(frozen=True)
class SignalValidationResult:
    approved: bool
    symbol: str
    decision: str

    reasons: Tuple[str, ...]
    warnings: Tuple[str, ...]

    checks_passed: int
    checks_failed: int

    checks: Dict[str, bool]

    validation_time: float

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        result["reasons"] = list(self.reasons)
        result["warnings"] = list(self.warnings)
        return result

    @property
    def valid(self) -> bool:
        return self.approved


# ============================================================
# SIGNAL VALIDATOR
# ============================================================

class SignalValidator:
    VERSION = "4.0.1"

    MIN_SCORE = 75.0
    EXCELLENT_SCORE = 85.0

    MIN_NET_RR = 1.50
    MAX_RISK_PERCENT = 1.0

    MAX_MARKET_AGE_SECONDS = 180
    MAX_ORDERBOOK_AGE_SECONDS = 30

    MAX_SPREAD_PERCENT = 0.30

    REQUIRED_LAYER_COUNT = 7

    # --------------------------------------------------------
    # PUBLIC API
    # --------------------------------------------------------

    def validate(
        self,
        candidate: Any = None,
        *,
        market: Any,
        btc_regime: Any,
        scoring: Any,
        entry_plan: Any,
        risk_result: Any,
        liquidity: Any,
        technical: Any,
        structure: Any,
        volume: Any,
        duplicate_check: Any,
        now_seconds: Optional[float] = None,
    ) -> SignalValidationResult:

        reasons = []
        warnings = []
        checks: Dict[str, bool] = {}

        current_time = (
            self._number(now_seconds)
            if now_seconds is not None
            else time()
        )

        if current_time <= 0:
            current_time = time()

        symbol = str(
            self._get(
                candidate,
                "symbol",
                self._get(market, "symbol", "")
            )
        ).upper().strip()

        # ----------------------------------------------------
        # 1. SPOT PAIR VALIDATION
        # ----------------------------------------------------

        spot_valid = (
            symbol.endswith("USDT")
            and not self._is_leveraged_token(symbol)
        )

        self._record(
            checks,
            "spot_pair_valid",
            spot_valid,
            reasons,
            "Pair Spot USDT নিয়ম মেনে চলছে না",
        )

        # ----------------------------------------------------
        # 2. BUY-ONLY VALIDATION
        # ----------------------------------------------------

        direction = str(
            self._get(
                candidate,
                "direction",
                self._get(candidate, "side", "BUY")
            )
        ).upper().strip()

        buy_valid = direction == "BUY"

        self._record(
            checks,
            "buy_only",
            buy_valid,
            reasons,
            "শুধু BUY Signal অনুমোদিত",
        )

        # ----------------------------------------------------
        # 3. MARKET DATA VALIDATION
        # ----------------------------------------------------

        market_valid = self._check_market(market)

        self._record(
            checks,
            "market_data_valid",
            market_valid,
            reasons,
            "Market Data অনুপস্থিত অথবা অবৈধ",
        )

        market_age = self._get_age_seconds(
            market,
            current_time,
            (
                "timestamp",
                "time",
                "updated_at",
                "captured_at",
                "close_time",
            ),
        )

        market_fresh = (
            market_age is not None
            and 0 <= market_age <= self.MAX_MARKET_AGE_SECONDS
        )

        self._record(
            checks,
            "market_data_fresh",
            market_fresh,
            reasons,
            "Market Data পুরোনো অথবা Timestamp পাওয়া যায়নি",
        )

        # ----------------------------------------------------
        # 4. BTC REGIME VALIDATION
        # ----------------------------------------------------

        btc_allowed = self._btc_buy_allowed(
            btc_regime
        )

        self._record(
            checks,
            "btc_permission",
            btc_allowed,
            reasons,
            "BTC Regime নতুন BUY অনুমোদন করছে না",
        )

        # ----------------------------------------------------
        # 5. ENTRY PLAN VALIDATION
        # ----------------------------------------------------

        entry_valid = self._entry_valid(
            entry_plan,
            symbol,
        )

        self._record(
            checks,
            "entry_valid",
            entry_valid,
            reasons,
            "Entry Plan বৈধ নয়",
        )

        # ----------------------------------------------------
        # 6. RISK RESULT VALIDATION
        # ----------------------------------------------------

        risk_valid = self._risk_valid(
            risk_result,
            symbol,
        )

        self._record(
            checks,
            "risk_approved",
            risk_valid,
            reasons,
            "Risk Manager Signal অনুমোদন করেনি",
        )

        # ----------------------------------------------------
        # 7. SCORING VALIDATION
        # ----------------------------------------------------

        scoring_valid = self._scoring_valid(
            scoring
        )

        self._record(
            checks,
            "scoring_approved",
            scoring_valid,
            reasons,
            "Scoring Engine-এর Score অথবা Approval গ্রহণযোগ্য নয়",
        )

        # ----------------------------------------------------
        # 8. LIQUIDITY VALIDATION
        # ----------------------------------------------------

        liquidity_valid = self._liquidity_valid(
            liquidity,
            current_time,
        )

        self._record(
            checks,
            "liquidity_valid",
            liquidity_valid,
            reasons,
            "Liquidity অথবা Order Book তথ্য বৈধ নয়",
        )

        # ----------------------------------------------------
        # 9. SPREAD VALIDATION
        # ----------------------------------------------------

        spread = self._extract_number(
            market,
            (
                "spread_percent",
                "spread_pct",
            ),
        )

        if spread is None:
            spread = self._extract_number(
                liquidity,
                (
                    "spread_percent",
                    "spread_pct",
                ),
            )

        spread_valid = (
            spread is not None
            and 0 <= spread <= self.MAX_SPREAD_PERCENT
        )

        self._record(
            checks,
            "spread_valid",
            spread_valid,
            reasons,
            "Spread অনুপস্থিত অথবা সর্বোচ্চ সীমার বেশি",
        )

        # ----------------------------------------------------
        # 10. DUPLICATE VALIDATION
        # ----------------------------------------------------

        duplicate = self._duplicate_detected(
            duplicate_check
        )

        duplicate_valid = not duplicate

        self._record(
            checks,
            "duplicate_check",
            duplicate_valid,
            reasons,
            "একই Coin-এর Duplicate Signal পাওয়া গেছে",
        )

        # ----------------------------------------------------
        # 11. OPTIONAL ANALYSIS WARNINGS
        # ----------------------------------------------------

        if technical is None:
            warnings.append(
                "Technical Analysis-এর বিস্তারিত তথ্য অনুপস্থিত"
            )

        if structure is None:
            warnings.append(
                "Structure Analysis-এর বিস্তারিত তথ্য অনুপস্থিত"
            )

        if volume is None:
            warnings.append(
                "Volume Analysis-এর বিস্তারিত তথ্য অনুপস্থিত"
            )

        # ----------------------------------------------------
        # FINAL RESULT
        # ----------------------------------------------------

        checks_passed = sum(
            1 for value in checks.values()
            if value is True
        )

        checks_failed = sum(
            1 for value in checks.values()
            if value is False
        )

        approved = (
            checks_failed == 0
            and checks_passed == len(checks)
        )

        decision = (
            "APPROVED"
            if approved
            else "REJECTED"
        )

        if approved:
            reasons.append(
                "সব বাধ্যতামূলক Validation Check পাস হয়েছে"
            )

        return SignalValidationResult(
            approved=approved,
            symbol=symbol,
            decision=decision,

            reasons=tuple(reasons),
            warnings=tuple(warnings),

            checks_passed=checks_passed,
            checks_failed=checks_failed,

            checks=dict(checks),

            validation_time=current_time,
        )

    def validate_signal(
        self,
        *args: Any,
        **kwargs: Any,
    ) -> SignalValidationResult:
        """Compatibility alias."""
        return self.validate(*args, **kwargs)

    # --------------------------------------------------------
    # MARKET CHECK
    # --------------------------------------------------------

    def _check_market(self, market: Any) -> bool:

        if market is None:
            return False

        price = self._extract_number(
            market,
            ("last_price", "price", "close", "current_price")
        )

        if price is None or price <= 0:
            return False

        return True

    # --------------------------------------------------------
    # BTC REGIME CHECK
    # --------------------------------------------------------

    def _btc_buy_allowed(self, regime: Any) -> bool:

        if regime is None:
            return False

        for field in (
            "allow_new_longs",
            "buy_allowed",
            "allow_long",
            "long_allowed",
        ):

            value = self._get(regime, field, None)

            if isinstance(value, bool):
                return value

        return False

    # --------------------------------------------------------
    # ENTRY CHECK
    # --------------------------------------------------------

    def _entry_valid(
        self,
        entry: Any,
        symbol: str,
    ) -> bool:

        if entry is None:
            return False

        if not bool(self._get(entry, "valid", False)):
            return False

        entry_symbol = str(
            self._get(entry, "symbol", "")
        ).upper().strip()

        if entry_symbol != symbol:
            return False

        entry_price = self._number(
            self._get(entry, "entry_price", 0)
        )

        stop = self._number(
            self._get(entry, "stop_loss", 0)
        )

        t1 = self._number(
            self._get(entry, "target_1", 0)
        )

        t2 = self._number(
            self._get(entry, "target_2", 0)
        )

        t3 = self._number(
            self._get(entry, "target_3", 0)
        )

        if min(entry_price, stop, t1, t2) <= 0:
            return False

        if not stop < entry_price < t1 < t2:
            return False

        if t3 > 0 and t3 <= t2:
            return False

        risk_percent = self._number(
            self._get(entry, "risk_percent", 0)
        )

        if not 0 < risk_percent <= 5.0:
            return False

        return True

    # --------------------------------------------------------
    # RISK CHECK
    # --------------------------------------------------------

    def _risk_valid(
        self,
        risk: Any,
        symbol: str,
    ) -> bool:

        if risk is None:
            return False

        if self._get(risk, "valid", False) is not True:
            return False

        if self._get(risk, "approved", False) is not True:
            return False

        risk_symbol = str(
            self._get(risk, "symbol", "")
        ).upper().strip()

        if risk_symbol != symbol:
            return False

        risk_percent = self._number(
            self._get(
                risk,
                "actual_risk_percent",
                0,
            )
        )

        if not 0 < risk_percent <= self.MAX_RISK_PERCENT + 0.000001:
            return False

        net_rr = self._number(
            self._get(
                risk,
                "net_rr_t2",
                self._get(risk, "net_rr", 0),
            )
        )

        if net_rr < self.MIN_NET_RR:
            return False

        quantity = self._number(
            self._get(
                risk,
                "position_quantity",
                self._get(risk, "quantity", 0),
            )
        )

        if quantity <= 0:
            return False

        return True

    # --------------------------------------------------------
    # SCORING CHECK
    # --------------------------------------------------------

    def _scoring_valid(self, scoring: Any) -> bool:

        if scoring is None:
            return False

        if self._get(scoring, "valid", False) is not True:
            return False

        if self._get(scoring, "approved", False) is not True:
            return False

        score = self._number(
            self._get(scoring, "score", 0)
        )

        if score < self.MIN_SCORE or score > 100:
            return False

        classification = str(
            self._get(scoring, "classification", "")
        ).upper().strip()

        if classification not in (
            "STRONG BUY",
            "EXCELLENT BUY",
        ):
            return False

        layer_scores = self._get(
            scoring,
            "layer_scores",
            None,
        )

        if not isinstance(layer_scores, dict):
            return False

        if len(layer_scores) != self.REQUIRED_LAYER_COUNT:
            return False

        for value in layer_scores.values():

            number = self._number(value)

            if not 0 <= number <= 100:
                return False

        return True

    # --------------------------------------------------------
    # LIQUIDITY CHECK
    # --------------------------------------------------------

    def _liquidity_valid(
        self,
        liquidity: Any,
        now: float,
    ) -> bool:

        if liquidity is None:
            return False

        # Explicit approval is preferred.
        approved = self._get(
            liquidity,
            "approved",
            self._get(liquidity, "valid", None),
        )

        if approved is not True:
            return False

        age = self._get_age_seconds(
            liquidity,
            now,
            (
                "timestamp",
                "updated_at",
                "captured_at",
                "time",
            ),
        )

        # Reject missing timestamps too.
        if age is None:
            return False

        if not 0 <= age <= self.MAX_ORDERBOOK_AGE_SECONDS:
            return False

        return True

    # --------------------------------------------------------
    # DUPLICATE CHECK
    # --------------------------------------------------------

    def _duplicate_detected(
        self,
        duplicate_check: Any,
    ) -> bool:

        if isinstance(duplicate_check, bool):
            return duplicate_check

        if duplicate_check is None:
            # Missing duplicate result must not silently pass.
            return True

        for field in (
            "duplicate",
            "is_duplicate",
            "exists",
        ):

            value = self._get(
                duplicate_check,
                field,
                None,
            )

            if isinstance(value, bool):
                return value

        # Unknown duplicate result is treated as unsafe.
        return True

    # --------------------------------------------------------
    # TIMESTAMP HELPERS
    # --------------------------------------------------------

    def _get_age_seconds(
        self,
        source: Any,
        now: float,
        fields: Tuple[str, ...],
    ) -> Optional[float]:

        timestamp = self._extract_number(
            source,
            fields,
        )

        if timestamp is None or timestamp <= 0:
            return None

        # Binance timestamps are commonly milliseconds.
        if timestamp > 100_000_000_000:
            timestamp /= 1000.0

        return now - timestamp

    # --------------------------------------------------------
    # GENERIC HELPERS
    # --------------------------------------------------------

    @staticmethod
    def _get(
        source: Any,
        field: str,
        default: Any = None,
    ) -> Any:

        if isinstance(source, dict):
            return source.get(field, default)

        return getattr(source, field, default)

    @staticmethod
    def _number(value: Any) -> float:

        if isinstance(value, bool):
            return 0.0

        try:
            number = float(value)

            if not isfinite(number):
                return 0.0

            return number

        except (TypeError, ValueError, OverflowError):
            return 0.0

    @classmethod
    def _extract_number(
        cls,
        source: Any,
        fields: Tuple[str, ...],
    ) -> Optional[float]:

        for field in fields:

            value = cls._get(
                source,
                field,
                None,
            )

            if value is None:
                continue

            number = cls._number(value)

            if number > 0:
                return number

        return None

    @staticmethod
    def _record(
        checks: Dict[str, bool],
        name: str,
        passed: bool,
        reasons: list,
        failure_reason: str,
    ) -> None:

        checks[name] = bool(passed)

        if not passed:
            reasons.append(failure_reason)

    @staticmethod
    def _is_leveraged_token(symbol: str) -> bool:

        suffixes = (
            "UPUSDT",
            "DOWNUSDT",
            "BULLUSDT",
            "BEARUSDT",
        )

        return any(
            symbol.endswith(suffix)
            for suffix in suffixes
        )


# ============================================================
# MODULE EXPORTS
# ============================================================

__all__ = [
    "SignalValidationResult",
    "SignalValidator",
]
