
"""
File: entry_engine.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Identify potential Spot BUY entry setups.
- Evaluate support bounce, breakout retest and EMA pullback.
- Calculate entry zone, invalidation and preliminary targets.
- Estimate entry quality.
- Reject poor or unconfirmed entries.

Spot only:
- BUY setups only.
- No short selling.
- No futures or margin.

Important:
- This module does not execute trades.
- Stop loss and targets are preliminary.
- Final risk validation belongs to risk_manager.py.
"""

from __future__ import annotations

import math

from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class EntryPlan:
    symbol: str
    timeframe: str

    valid: bool
    status: str
    setup_type: str

    current_price: float

    entry_price: Optional[float]
    entry_zone_low: Optional[float]
    entry_zone_high: Optional[float]

    stop_loss: Optional[float]

    target_1: Optional[float]
    target_2: Optional[float]
    target_3: Optional[float]

    risk_percent: Optional[float]
    reward_risk_1: Optional[float]
    reward_risk_2: Optional[float]
    reward_risk_3: Optional[float]

    atr: Optional[float]
    atr_percent: Optional[float]

    nearest_support: Optional[float]
    nearest_resistance: Optional[float]

    ema20: Optional[float]
    ema50: Optional[float]

    entry_quality_score: float
    confirmation_count: int

    reasons: tuple[str, ...]
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            name: getattr(self, name)
            for name in self.__dataclass_fields__
        }


class EntryEngine:
    """
    Spot BUY entry analysis.

    analyze() accepts:

    symbol:
        Trading pair, e.g. BTCUSDT.

    candles:
        Closed Candle objects, dictionaries or Binance kline rows.

    current_price:
        Current market price.

    technical:
        Optional TechnicalAnalysisResult-like object or dictionary.

    structure:
        Optional StructureAnalysisResult-like object or dictionary.

    timeframe:
        Analysis timeframe, e.g. 15m or 1h.

    The engine is intentionally conservative:
    incomplete data cannot produce a valid entry.
    """

    VERSION = "4.0.0"

    MIN_CANDLES = 50
    ATR_PERIOD = 14

    MAX_ENTRY_DISTANCE_ATR = 1.5
    MIN_STOP_DISTANCE_PERCENT = 0.25
    MAX_STOP_DISTANCE_PERCENT = 5.0

    MIN_ENTRY_QUALITY = 60.0

    TARGET_R_MULTIPLES = (1.0, 1.5, 2.0)

    def __init__(
        self,
        min_entry_quality: float = 60.0,
        max_entry_distance_atr: float = 1.5,
        max_stop_distance_percent: float = 5.0,
    ) -> None:

        self.min_entry_quality = float(min_entry_quality)
        self.max_entry_distance_atr = float(
            max_entry_distance_atr
        )
        self.max_stop_distance_percent = float(
            max_stop_distance_percent
        )

        self._validate_config()

    def _validate_config(self) -> None:

        values = {
            "min_entry_quality": self.min_entry_quality,
            "max_entry_distance_atr": (
                self.max_entry_distance_atr
            ),
            "max_stop_distance_percent": (
                self.max_stop_distance_percent
            ),
        }

        for name, value in values.items():
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite.")

        if not 0 <= self.min_entry_quality <= 100:
            raise ValueError(
                "min_entry_quality must be between 0 and 100."
            )

        if self.max_entry_distance_atr <= 0:
            raise ValueError(
                "max_entry_distance_atr must be positive."
            )

        if self.max_stop_distance_percent <= 0:
            raise ValueError(
                "max_stop_distance_percent must be positive."
            )

    @staticmethod
    def _get(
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
    def _number(value: Any) -> Optional[float]:

        if value is None or isinstance(value, bool):
            return None

        try:
            result = float(value)
        except (TypeError, ValueError, OverflowError):
            return None

        if not math.isfinite(result):
            return None

        return result

    def _extract_candles(
        self,
        candles: Any,
    ) -> list[dict[str, float]]:

        if not isinstance(candles, (list, tuple)):
            return []

        result = []

        for candle in candles:

            if isinstance(candle, (list, tuple)):
                if len(candle) < 6:
                    continue

                values = {
                    "open": candle[1],
                    "high": candle[2],
                    "low": candle[3],
                    "close": candle[4],
                    "volume": candle[5],
                    "is_closed": True,
                }

            else:
                values = {
                    "open": self._get(candle, "open"),
                    "high": self._get(candle, "high"),
                    "low": self._get(candle, "low"),
                    "close": self._get(candle, "close"),
                    "volume": self._get(candle, "volume"),
                    "is_closed": self._get(
                        candle,
                        "is_closed",
                        "closed",
                        default=False,
                    ),
                }

            parsed = {}

            valid = True

            for field in ("open", "high", "low", "close"):
                number = self._number(values[field])

                if number is None or number <= 0:
                    valid = False
                    break

                parsed[field] = number

            volume = self._number(values["volume"])

            if volume is None or volume < 0:
                valid = False

            if not valid:
                continue

            if values["is_closed"] is not True:
                continue

            if (
                parsed["high"] < parsed["low"]
                or parsed["high"] < max(
                    parsed["open"],
                    parsed["close"],
                )
                or parsed["low"] > min(
                    parsed["open"],
                    parsed["close"],
                )
            ):
                continue

            parsed["volume"] = volume
            result.append(parsed)

        return result

    @staticmethod
    def _ema(
        values: list[float],
        period: int,
    ) -> Optional[float]:

        if len(values) < period:
            return None

        multiplier = 2.0 / (period + 1.0)

        ema = sum(values[:period]) / period

        for value in values[period:]:
            ema = (
                value * multiplier
                + ema * (1.0 - multiplier)
            )

        return ema

    def _atr(
        self,
        candles: list[dict[str, float]],
    ) -> Optional[float]:

        if len(candles) < self.ATR_PERIOD + 1:
            return None

        true_ranges = []

        for index in range(1, len(candles)):

            current = candles[index]
            previous = candles[index - 1]

            tr = max(
                current["high"] - current["low"],
                abs(
                    current["high"] - previous["close"]
                ),
                abs(
                    current["low"] - previous["close"]
                ),
            )

            true_ranges.append(tr)

        if len(true_ranges) < self.ATR_PERIOD:
            return None

        atr = sum(
            true_ranges[:self.ATR_PERIOD]
        ) / self.ATR_PERIOD

        for value in true_ranges[self.ATR_PERIOD:]:
            atr = (
                atr * (self.ATR_PERIOD - 1)
                + value
            ) / self.ATR_PERIOD

        return atr

    def _extract_indicator(
        self,
        technical: Any,
        *names: str,
    ) -> Optional[float]:

        value = self._get(
            technical,
            *names,
        )

        return self._number(value)

    def _extract_level(
        self,
        structure: Any,
        *names: str,
    ) -> Optional[float]:

        value = self._get(
            structure,
            *names,
        )

        if isinstance(value, dict):
            value = self._get(
                value,
                "price",
                "level",
                "value",
            )

        elif isinstance(value, (list, tuple)):
            if not value:
                return None

            value = value[0]

        return self._number(value)

    @staticmethod
    def _rr(
        entry: float,
        stop: float,
        target: float,
    ) -> float:

        risk = entry - stop

        if risk <= 0:
            return 0.0

        return (target - entry) / risk

    def _empty(
        self,
        symbol: str,
        timeframe: str,
        current_price: float,
        warning: str,
        setup_type: str = "NONE",
    ) -> EntryPlan:

        return EntryPlan(
            symbol=symbol.upper(),
            timeframe=timeframe,
            valid=False,
            status="WAIT",
            setup_type=setup_type,
            current_price=current_price,
            entry_price=None,
            entry_zone_low=None,
            entry_zone_high=None,
            stop_loss=None,
            target_1=None,
            target_2=None,
            target_3=None,
            risk_percent=None,
            reward_risk_1=None,
            reward_risk_2=None,
            reward_risk_3=None,
            atr=None,
            atr_percent=None,
            nearest_support=None,
            nearest_resistance=None,
            ema20=None,
            ema50=None,
            entry_quality_score=0.0,
            confirmation_count=0,
            reasons=(),
            warnings=(warning,),
        )

    def analyze(
        self,
        symbol: str,
        candles: Any,
        current_price: float,
        technical: Any = None,
        structure: Any = None,
        timeframe: str = "15m",
    ) -> EntryPlan:

        symbol = str(symbol).strip().upper()
        timeframe = str(timeframe).strip()

        price = self._number(current_price)

        if price is None or price <= 0:
            return self._empty(
                symbol,
                timeframe,
                0.0,
                "Invalid current price.",
            )

        parsed = self._extract_candles(candles)

        if len(parsed) < self.MIN_CANDLES:
            return self._empty(
                symbol,
                timeframe,
                price,
                "Insufficient valid closed candles.",
            )

        closes = [c["close"] for c in parsed]

        ema20 = self._extract_indicator(
            technical,
            "ema20",
            "ema_20",
        )

        ema50 = self._extract_indicator(
            technical,
            "ema50",
            "ema_50",
        )

        if ema20 is None:
            ema20 = self._ema(closes, 20)

        if ema50 is None:
            ema50 = self._ema(closes, 50)

        atr = self._extract_indicator(
            technical,
            "atr",
            "atr14",
            "atr_14",
        )

        if atr is None:
            atr = self._atr(parsed)

        if (
            ema20 is None
            or ema50 is None
            or atr is None
            or atr <= 0
        ):
            return self._empty(
                symbol,
                timeframe,
                price,
                "Required EMA or ATR data unavailable.",
            )

        atr_percent = atr / price * 100.0

        support = self._extract_level(
            structure,
            "nearest_support",
            "support",
            "support_level",
        )

        resistance = self._extract_level(
            structure,
            "nearest_resistance",
            "resistance",
            "resistance_level",
        )

        recent = parsed[-3:]
        previous = parsed[-4:-1]

        last = recent[-1]
        previous_close = parsed[-2]["close"]

        bullish_close = (
            last["close"] > last["open"]
        )

        bullish_recovery = (
            bullish_close
            and last["close"] > previous_close
        )

        ema_bullish = ema20 > ema50
        above_ema20 = price >= ema20
        above_ema50 = price >= ema50

        recent_high = max(
            candle["high"]
            for candle in parsed[-20:-1]
        )

        recent_low = min(
            candle["low"]
            for candle in parsed[-20:-1]
        )

        reasons: list[str] = []
        warnings: list[str] = []

        setup_type = "NONE"
        proposed_entry = price

        # -------------------------------------------------
        # 1. SUPPORT BOUNCE
        # -------------------------------------------------

        support_bounce = False

        if support is not None and support < price:

            support_distance = (
                price - support
            ) / price * 100.0

            support_near = (
                support_distance
                <= max(atr_percent * 1.2, 0.3)
            )

            touched_support = any(
                candle["low"] <= support * 1.005
                for candle in recent
            )

            support_bounce = (
                support_near
                and touched_support
                and bullish_recovery
            )

        if support_bounce:
            setup_type = "SUPPORT_BOUNCE"
            proposed_entry = price

            reasons.append(
                "Recent support test followed by bullish recovery."
            )

        # -------------------------------------------------
        # 2. BREAKOUT RETEST
        # -------------------------------------------------

        breakout_retest = False

        if resistance is not None:

            prior_above = any(
                candle["close"] > resistance
                for candle in previous
            )

            current_near = (
                abs(price - resistance)
                <= max(atr * 0.5, resistance * 0.002)
            )

            retest_hold = (
                last["low"] <= resistance * 1.005
                and last["close"] >= resistance
            )

            breakout_retest = (
                prior_above
                and current_near
                and retest_hold
                and bullish_close
            )

        if (
            breakout_retest
            and setup_type == "NONE"
        ):
            setup_type = "BREAKOUT_RETEST"
            proposed_entry = price

            reasons.append(
                "Previous breakout level held during retest."
            )

        # -------------------------------------------------
        # 3. EMA PULLBACK
        # -------------------------------------------------

        ema_pullback = False

        ema_touch = (
            last["low"] <= ema20 * 1.005
            and last["close"] >= ema20
        )

        ema_pullback = (
            ema_bullish
            and ema_touch
            and bullish_close
        )

        if (
            ema_pullback
            and setup_type == "NONE"
        ):
            setup_type = "EMA_PULLBACK"
            proposed_entry = price

            reasons.append(
                "EMA20 pullback with bullish candle confirmation."
            )

        if setup_type == "NONE":
            return self._empty(
                symbol,
                timeframe,
                price,
                "No confirmed support bounce, breakout retest or EMA pullback.",
            )

        # -------------------------------------------------
        # Entry distance and chase protection
        # -------------------------------------------------

        distance_atr = abs(
            price - proposed_entry
        ) / atr

        if distance_atr > self.max_entry_distance_atr:
            return self._empty(
                symbol,
                timeframe,
                price,
                "Entry is too far from the reference price.",
                setup_type,
            )

        # -------------------------------------------------
        # Preliminary stop loss
        # -------------------------------------------------

        stop_candidates = [
            price - atr * 1.5,
            recent_low - atr * 0.15,
        ]

        if (
            setup_type == "SUPPORT_BOUNCE"
            and support is not None
        ):
            stop_candidates.append(
                support - atr * 0.20
            )

        if (
            setup_type == "BREAKOUT_RETEST"
            and resistance is not None
        ):
            stop_candidates.append(
                resistance - atr * 0.30
            )

        stop = min(stop_candidates)

        if stop <= 0 or stop >= proposed_entry:
            return self._empty(
                symbol,
                timeframe,
                price,
                "Unable to calculate a valid Spot stop loss.",
                setup_type,
            )

        risk_percent = (
            proposed_entry - stop
        ) / proposed_entry * 100.0

        if risk_percent < self.MIN_STOP_DISTANCE_PERCENT:
            return self._empty(
                symbol,
                timeframe,
                price,
                "Stop distance is too small for reliable execution.",
                setup_type,
            )

        if risk_percent > self.max_stop_distance_percent:
            return self._empty(
                symbol,
                timeframe,
                price,
                "Stop distance exceeds maximum configured risk.",
                setup_type,
            )

        # -------------------------------------------------
        # Targets
        # -------------------------------------------------

        risk_distance = proposed_entry - stop

        targets = [
            proposed_entry
            + risk_distance * multiple
            for multiple in self.TARGET_R_MULTIPLES
        ]

        t1, t2, t3 = targets

        # Avoid placing targets directly into nearby resistance.
        if resistance is not None and resistance > proposed_entry:

            if resistance < t1:
                warnings.append(
                    "Nearby resistance is below preliminary T1."
                )

            elif resistance < t2:
                warnings.append(
                    "Resistance may obstruct the path to T2."
                )

        # -------------------------------------------------
        # Entry quality
        # -------------------------------------------------

        score = 0.0
        confirmations = 0

        if setup_type == "SUPPORT_BOUNCE":
            score += 25.0
            confirmations += 1

        elif setup_type == "BREAKOUT_RETEST":
            score += 30.0
            confirmations += 1

        elif setup_type == "EMA_PULLBACK":
            score += 25.0
            confirmations += 1

        if ema_bullish:
            score += 15.0
            confirmations += 1
            reasons.append("EMA20 is above EMA50.")

        else:
            warnings.append(
                "EMA20 is not above EMA50."
            )

        if above_ema20:
            score += 10.0
            confirmations += 1

        if above_ema50:
            score += 10.0
            confirmations += 1

        if bullish_recovery:
            score += 15.0
            confirmations += 1
            reasons.append(
                "Latest closed candle shows bullish recovery."
            )

        if atr_percent <= 2.0:
            score += 10.0

        elif atr_percent <= 3.5:
            score += 6.0

        else:
            warnings.append(
                "Elevated ATR volatility increases execution risk."
            )

        if risk_percent <= 1.5:
            score += 15.0

        elif risk_percent <= 2.5:
            score += 10.0

        elif risk_percent <= 3.5:
            score += 5.0

        score = round(
            max(0.0, min(100.0, score)),
            2,
        )

        if score < self.min_entry_quality:
            return EntryPlan(
                symbol=symbol,
                timeframe=timeframe,
                valid=False,
                status="WAIT",
                setup_type=setup_type,
                current_price=price,
                entry_price=None,
                entry_zone_low=None,
                entry_zone_high=None,
                stop_loss=round(stop, 12),
                target_1=round(t1, 12),
                target_2=round(t2, 12),
                target_3=round(t3, 12),
                risk_percent=round(risk_percent, 4),
                reward_risk_1=1.0,
                reward_risk_2=1.5,
                reward_risk_3=2.0,
                atr=round(atr, 12),
                atr_percent=round(atr_percent, 4),
                nearest_support=support,
                nearest_resistance=resistance,
                ema20=round(ema20, 12),
                ema50=round(ema50, 12),
                entry_quality_score=score,
                confirmation_count=confirmations,
                reasons=tuple(reasons),
                warnings=tuple(
                    warnings + [
                        "Entry quality is below minimum threshold."
                    ]
                ),
            )

        entry_buffer = min(
            atr * 0.10,
            proposed_entry * 0.001,
        )

        entry_low = proposed_entry - entry_buffer
        entry_high = proposed_entry + entry_buffer

        return EntryPlan(
            symbol=symbol,
            timeframe=timeframe,
            valid=True,
            status="ENTRY_CANDIDATE",
            setup_type=setup_type,
            current_price=round(price, 12),
            entry_price=round(proposed_entry, 12),
            entry_zone_low=round(entry_low, 12),
            entry_zone_high=round(entry_high, 12),
            stop_loss=round(stop, 12),
            target_1=round(t1, 12),
            target_2=round(t2, 12),
            target_3=round(t3, 12),
            risk_percent=round(risk_percent, 4),
            reward_risk_1=1.0,
            reward_risk_2=1.5,
            reward_risk_3=2.0,
            atr=round(atr, 12),
            atr_percent=round(atr_percent, 4),
            nearest_support=(
                round(support, 12)
                if support is not None
                else None
            ),
            nearest_resistance=(
                round(resistance, 12)
                if resistance is not None
                else None
            ),
            ema20=round(ema20, 12),
            ema50=round(ema50, 12),
            entry_quality_score=score,
            confirmation_count=confirmations,
            reasons=tuple(reasons),
            warnings=tuple(warnings),
        )

    def evaluate(self, *args: Any, **kwargs: Any) -> EntryPlan:
        """Compatibility alias for analyze()."""
        return self.analyze(*args, **kwargs)
