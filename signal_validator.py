
"""
File: signal_validator.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.0
Python: 3.11+

Purpose:
Final validation gate for Spot BUY candidates.

This module does NOT generate signals.
It only validates upstream engine outputs.

Trading mode:
- Binance Spot
- USDT pairs only
- BUY only
- No futures, margin or short selling
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional
import math
import re
import time


@dataclass
class SignalValidationResult:
    approved: bool
    symbol: str
    decision: str
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checks_passed: int = 0
    checks_failed: int = 0
    validation_time: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "approved": self.approved,
            "symbol": self.symbol,
            "decision": self.decision,
            "reasons": list(self.reasons),
            "warnings": list(self.warnings),
            "checks_passed": self.checks_passed,
            "checks_failed": self.checks_failed,
            "validation_time": self.validation_time,
        }


class SignalValidator:
    """
    Final safety and quality gate.

    Required:
        market
        btc_regime
        scoring
        entry_plan
        risk_result

    Optional:
        technical
        structure
        volume
        liquidity
        duplicate_check
    """

    VERSION = "4.0.0"

    QUOTE_ASSET = "USDT"

    MIN_SCORE = 75.0
    EXCELLENT_SCORE = 85.0

    MIN_NET_RR = 1.50
    MAX_RISK_PERCENT = 1.0

    MAX_MARKET_AGE_SECONDS = 180
    MAX_ORDERBOOK_AGE_SECONDS = 30

    MAX_SPREAD_PERCENT = 0.30

    def __init__(
        self,
        min_score: float = MIN_SCORE,
        min_net_rr: float = MIN_NET_RR,
        max_risk_percent: float = MAX_RISK_PERCENT,
        max_market_age_seconds: int = MAX_MARKET_AGE_SECONDS,
        max_orderbook_age_seconds: int = MAX_ORDERBOOK_AGE_SECONDS,
        max_spread_percent: float = MAX_SPREAD_PERCENT,
    ) -> None:

        self.min_score = self._valid_positive(min_score, 75.0)
        self.min_net_rr = self._valid_positive(min_net_rr, 1.50)
        self.max_risk_percent = self._valid_positive(
            max_risk_percent, 1.0
        )

        self.max_market_age_seconds = max(
            1, int(max_market_age_seconds)
        )

        self.max_orderbook_age_seconds = max(
            1, int(max_orderbook_age_seconds)
        )

        self.max_spread_percent = self._valid_positive(
            max_spread_percent, 0.30
        )

    # --------------------------------------------------
    # General extraction helpers
    # --------------------------------------------------

    @staticmethod
    def _get(obj: Any, *names: str, default: Any = None) -> Any:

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
            result = float(value)

            if not math.isfinite(result):
                return None

            return result

        except (TypeError, ValueError, OverflowError):
            return None

    @classmethod
    def _valid_positive(
        cls,
        value: Any,
        default: float,
    ) -> float:

        number = cls._number(value)

        if number is None or number <= 0:
            return default

        return number

    @staticmethod
    def _truth(value: Any) -> Optional[bool]:

        if isinstance(value, bool):
            return value

        if value is None:
            return None

        if isinstance(value, (int, float)):
            return bool(value)

        if isinstance(value, str):

            normalized = value.strip().upper()

            if normalized in ("TRUE", "YES", "PASS", "APPROVED"):
                return True

            if normalized in ("FALSE", "NO", "FAIL", "REJECTED"):
                return False

        return None

    @staticmethod
    def _symbol(value: Any) -> str:

        if not isinstance(value, str):
            return ""

        return value.strip().upper()

    @staticmethod
    def _timestamp_seconds(value: Any) -> Optional[float]:

        if value is None:
            return None

        if isinstance(value, datetime):

            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)

            return value.timestamp()

        if isinstance(value, str):

            try:
                parsed = datetime.fromisoformat(
                    value.replace("Z", "+00:00")
                )

                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)

                return parsed.timestamp()

            except ValueError:
                return None

        number = SignalValidator._number(value)

        if number is None:
            return None

        # Milliseconds -> seconds
        if number > 10_000_000_000:
            number /= 1000.0

        return number

    @staticmethod
    def _add_failure(
        reasons: list[str],
        message: str,
    ) -> None:

        if message not in reasons:
            reasons.append(message)

    @staticmethod
    def _add_warning(
        warnings: list[str],
        message: str,
    ) -> None:

        if message not in warnings:
            warnings.append(message)

    # --------------------------------------------------
    # Validation checks
    # --------------------------------------------------

    def _check_symbol(
        self,
        symbol: str,
        reasons: list[str],
    ) -> bool:

        if not symbol:
            self._add_failure(reasons, "Trading pair missing.")
            return False

        if not re.fullmatch(r"[A-Z0-9]{2,30}", symbol):
            self._add_failure(reasons, "Invalid trading pair format.")
            return False

        if not symbol.endswith(self.QUOTE_ASSET):
            self._add_failure(reasons, "Only USDT trading pairs allowed.")
            return False

        base = symbol[:-len(self.QUOTE_ASSET)]

        if not base or base == self.QUOTE_ASSET:
            self._add_failure(reasons, "Invalid base asset.")
            return False

        return True

    def _check_market(
        self,
        market: Any,
        reasons: list[str],
        warnings: list[str],
        now_seconds: float,
    ) -> bool:

        if market is None:
            self._add_failure(reasons, "Market data missing.")
            return False

        price = self._number(
            self._get(market, "price", "last_price", "current_price")
        )

        if price is None or price <= 0:
            self._add_failure(reasons, "Invalid market price.")
            return False

        timestamp = self._timestamp_seconds(
            self._get(
                market,
                "timestamp",
                "time",
                "updated_at",
                "close_time",
            )
        )

        if timestamp is None:
            self._add_failure(
                reasons,
                "Market timestamp missing; freshness cannot be verified.",
            )
            return False

        age = now_seconds - timestamp

        if age < -10:
            self._add_failure(
                reasons,
                "Market timestamp is unexpectedly in the future.",
            )
            return False

        if age > self.max_market_age_seconds:
            self._add_failure(
                reasons,
                f"Market data stale ({age:.0f} seconds old).",
            )
            return False

        return True

    def _check_btc_regime(
        self,
        btc_regime: Any,
        reasons: list[str],
    ) -> bool:

        if btc_regime is None:
            self._add_failure(reasons, "BTC regime data missing.")
            return False

        allow_long = self._truth(
            self._get(
                btc_regime,
                "allow_long",
                "long_allowed",
                "buy_allowed",
            )
        )

        if allow_long is not True:
            self._add_failure(
                reasons,
                "BTC regime does not permit new Spot BUY entries.",
            )
            return False

        regime = str(
            self._get(
                btc_regime,
                "regime",
                "market_regime",
                default="UNKNOWN",
            )
        ).upper()

        if regime in ("HIGH_RISK", "BEARISH", "UNKNOWN"):
            self._add_failure(
                reasons,
                f"BTC market regime is not suitable: {regime}.",
            )
            return False

        return True

    def _check_scoring(
        self,
        scoring: Any,
        reasons: list[str],
    ) -> bool:

        if scoring is None:
            self._add_failure(reasons, "Seven-layer scoring data missing.")
            return False

        approved = self._truth(
            self._get(scoring, "approved", "valid", "is_approved")
        )

        if approved is not True:
            self._add_failure(
                reasons,
                "Seven-layer scoring engine did not approve the candidate.",
            )
            return False

        score = self._number(
            self._get(scoring, "total_score", "score", "total")
        )

        if score is None:
            self._add_failure(reasons, "Scoring total is missing or invalid.")
            return False

        if score < self.min_score:
            self._add_failure(
                reasons,
                f"Score below minimum ({score:.2f}/{self.min_score:.2f}).",
            )
            return False

        if score > 100:
            self._add_failure(reasons, "Score exceeds 100.")
            return False

        missing = self._get(
            scoring,
            "missing_layers",
            "missing",
            default=[],
        )

        if missing:
            self._add_failure(
                reasons,
                "One or more scoring layers are missing.",
            )
            return False

        return True

    def _check_entry(
        self,
        entry_plan: Any,
        reasons: list[str],
    ) -> bool:

        if entry_plan is None:
            self._add_failure(reasons, "Entry plan missing.")
            return False

        valid = self._truth(
            self._get(entry_plan, "valid", "approved", "is_valid")
        )

        status = str(
            self._get(
                entry_plan,
                "status",
                "decision",
                default="UNKNOWN",
            )
        ).upper()

        if valid is not True:
            self._add_failure(reasons, "Entry plan is not valid.")
            return False

        if status not in ("ENTRY_CANDIDATE", "APPROVED", "VALID"):
            self._add_failure(
                reasons,
                f"Entry status is not approved: {status}.",
            )
            return False

        entry = self._number(
            self._get(entry_plan, "entry", "entry_price")
        )

        stop = self._number(
            self._get(entry_plan, "stop_loss", "stop", "sl")
        )

        target = self._number(
            self._get(
                entry_plan,
                "target_2",
                "t2",
                "target2",
            )
        )

        if entry is None or stop is None or target is None:
            self._add_failure(
                reasons,
                "Entry, Stop Loss or T2 price missing.",
            )
            return False

        if not (0 < stop < entry < target):
            self._add_failure(
                reasons,
                "Invalid Spot BUY price structure: require SL < Entry < T2.",
            )
            return False

        return True

    def _check_risk(
        self,
        risk_result: Any,
        reasons: list[str],
    ) -> bool:

        if risk_result is None:
            self._add_failure(reasons, "Risk manager result missing.")
            return False

        approved = self._truth(
            self._get(
                risk_result,
                "approved",
                "valid",
                "is_approved",
            )
        )

        if approved is not True:
            self._add_failure(
                reasons,
                "Risk manager did not approve the trade.",
            )
            return False

        risk_percent = self._number(
            self._get(
                risk_result,
                "risk_percent",
                "actual_risk_percent",
            )
        )

        if risk_percent is None:
            self._add_failure(
                reasons,
                "Risk percentage missing; exposure cannot be verified.",
            )
            return False

        if risk_percent <= 0 or risk_percent > self.max_risk_percent:
            self._add_failure(
                reasons,
                f"Risk exceeds allowed limit ({risk_percent:.3f}%).",
            )
            return False

        net_rr = self._number(
            self._get(
                risk_result,
                "net_rr",
                "net_risk_reward",
                "net_risk_reward_ratio",
                "risk_reward_ratio",
            )
        )

        if net_rr is None:
            self._add_failure(
                reasons,
                "Net Risk/Reward ratio missing.",
            )
            return False

        if net_rr < self.min_net_rr:
            self._add_failure(
                reasons,
                f"Net R:R below minimum ({net_rr:.2f}).",
            )
            return False

        return True

    def _check_liquidity(
        self,
        liquidity: Any,
        reasons: list[str],
        warnings: list[str],
        now_seconds: float,
    ) -> bool:

        if liquidity is None:
            self._add_failure(reasons, "Liquidity analysis missing.")
            return False

        valid = self._truth(
            self._get(
                liquidity,
                "valid",
                "approved",
                "is_valid",
            )
        )

        if valid is False:
            self._add_failure(reasons, "Liquidity engine rejected the market.")
            return False

        spread = self._number(
            self._get(
                liquidity,
                "spread_percent",
                "spread_pct",
                "spread",
            )
        )

        if spread is None:
            self._add_failure(
                reasons,
                "Order book spread missing.",
            )
            return False

        if spread < 0 or spread > self.max_spread_percent:
            self._add_failure(
                reasons,
                f"Spread exceeds allowed limit ({spread:.4f}%).",
            )
            return False

        timestamp = self._timestamp_seconds(
            self._get(
                liquidity,
                "timestamp",
                "updated_at",
                "last_update_time",
            )
        )

        if timestamp is None:
            self._add_failure(
                reasons,
                "Order book timestamp missing.",
            )
            return False

        age = now_seconds - timestamp

        if age < -10 or age > self.max_orderbook_age_seconds:
            self._add_failure(
                reasons,
                "Order book data is stale or has an invalid timestamp.",
            )
            return False

        return True

    def _check_duplicate(
        self,
        duplicate_check: Any,
        reasons: list[str],
    ) -> bool:

        if duplicate_check is None:
            self._add_warning(
                reasons,
                "Duplicate/cooldown check was not supplied.",
            )
            return True

        duplicate = self._truth(
            self._get(
                duplicate_check,
                "is_duplicate",
                "duplicate",
                "blocked",
            )
        )

        if duplicate is True:
            self._add_failure(
                reasons,
                "Duplicate signal or cooldown restriction detected.",
            )
            return False

        cooldown = self._truth(
            self._get(duplicate_check, "cooldown_active")
        )

        if cooldown is True:
            self._add_failure(
                reasons,
                "Signal cooldown is active.",
            )
            return False

        return True

    # --------------------------------------------------
    # Public validation method
    # --------------------------------------------------

    def validate(
        self,
        candidate: Any = None,
        *,
        market: Any = None,
        btc_regime: Any = None,
        scoring: Any = None,
        entry_plan: Any = None,
        risk_result: Any = None,
        liquidity: Any = None,
        technical: Any = None,
        structure: Any = None,
        volume: Any = None,
        duplicate_check: Any = None,
        now_seconds: Optional[float] = None,
    ) -> SignalValidationResult:

        reasons: list[str] = []
        warnings: list[str] = []

        if candidate is not None:

            if market is None:
                market = self._get(candidate, "market", "market_snapshot")

            if btc_regime is None:
                btc_regime = self._get(
                    candidate, "btc_regime", "btc_context"
                )

            if scoring is None:
                scoring = self._get(
                    candidate, "scoring", "signal_score"
                )

            if entry_plan is None:
                entry_plan = self._get(
                    candidate, "entry_plan", "entry"
                )

            if risk_result is None:
                risk_result = self._get(
                    candidate, "risk_result", "risk"
                )

            if liquidity is None:
                liquidity = self._get(
                    candidate, "liquidity", "liquidity_result"
                )

            if duplicate_check is None:
                duplicate_check = self._get(
                    candidate, "duplicate_check"
                )

            direction = str(
                self._get(
                    candidate,
                    "direction",
                    "side",
                    default="BUY",
                )
            ).upper()

            if direction not in ("BUY", "LONG"):
                self._add_failure(
                    reasons,
                    "Only Spot BUY signals are permitted.",
                )

            symbol = self._symbol(
                self._get(
                    candidate,
                    "symbol",
                    default=self._get(market, "symbol", default=""),
                )
            )

        else:
            symbol = self._symbol(
                self._get(market, "symbol", default="")
            )

        current_time = (
            float(now_seconds)
            if now_seconds is not None
            else time.time()
        )

        self._check_symbol(symbol, reasons)

        self._check_market(
            market,
            reasons,
            warnings,
            current_time,
        )

        self._check_btc_regime(btc_regime, reasons)

        self._check_scoring(scoring, reasons)

        self._check_entry(entry_plan, reasons)

        self._check_risk(risk_result, reasons)

        self._check_liquidity(
            liquidity,
            reasons,
            warnings,
            current_time,
        )

        self._check_duplicate(duplicate_check, reasons)

        # Optional upstream diagnostic warnings.
        for name, result in (
            ("Technical analysis", technical),
            ("Structure analysis", structure),
            ("Volume analysis", volume),
        ):

            if result is None:
                self._add_warning(
                    warnings,
                    f"{name} object was not supplied separately.",
                )

        failed = len(reasons)
        passed = 8 - min(failed, 8)

        approved = failed == 0

        return SignalValidationResult(
            approved=approved,
            symbol=symbol,
            decision="APPROVED" if approved else "REJECTED",
            reasons=reasons,
            warnings=warnings,
            checks_passed=passed,
            checks_failed=failed,
            validation_time=datetime.now(
                timezone.utc
            ).isoformat(),
        )

    def validate_signal(self, *args: Any, **kwargs: Any):
        """Compatibility alias."""
        return self.validate(*args, **kwargs)
