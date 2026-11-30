
"""
File: entry_engine.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1
Formula Version: 4.0.1
Python: 3.11+

Purpose:
- Generate Spot BUY entry plans for SCALP and SWING.
- Use closed candles only.
- Calculate EMA20, EMA50, ATR and market structure.
- Build entry zones, stop loss and T1/T2/T3.
- Calculate risk and reward/risk ratios.
- Provide a stable EntryPlan interface for RiskManager.

Dependencies:
- Python standard library only.

Important:
- This module does NOT execute trades.
- This module does NOT use Futures or Margin.
- Input candles should be Binance Spot candles.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from math import isfinite
from typing import Any, Dict, List, Optional, Sequence, Tuple


# ============================================================
# DATA MODEL
# ============================================================

@dataclass(frozen=True)
class EntryPlan:
    symbol: str
    timeframe: str
    valid: bool
    status: str
    setup_type: str

    current_price: float
    entry_price: float
    entry_zone_low: float
    entry_zone_high: float

    stop_loss: float
    target_1: float
    target_2: float
    target_3: float

    risk_percent: float
    reward_risk_1: float
    reward_risk_2: float
    reward_risk_3: float

    atr: float
    atr_percent: float

    nearest_support: float
    nearest_resistance: float

    ema20: float
    ema50: float

    entry_quality_score: int
    confirmation_count: int

    reasons: Tuple[str, ...]
    warnings: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-friendly dictionary."""
        result = asdict(self)
        result["reasons"] = list(self.reasons)
        result["warnings"] = list(self.warnings)
        return result


# ============================================================
# ENTRY ENGINE
# ============================================================

class EntryEngine:
    VERSION = "4.0.1"

    MIN_CANDLES = 50
    EMA_FAST = 20
    EMA_SLOW = 50
    ATR_PERIOD = 14

    MIN_ENTRY_QUALITY = 60

    MIN_STOP_PERCENT = 0.25
    MAX_STOP_PERCENT = 5.00

    # Target distances are based on initial price risk.
    TARGET_R_MULTIPLIERS = (1.0, 1.5, 2.0)

    # ATR-based stop distance.
    SCALP_ATR_MULTIPLIER = 1.30
    SWING_ATR_MULTIPLIER = 1.70

    # Entry-zone width.
    SCALP_ZONE_ATR = 0.20
    SWING_ZONE_ATR = 0.30

    SUPPORT_LOOKBACK = 30
    RESISTANCE_LOOKBACK = 30

    VALID_TIMEFRAMES = {
        "5m", "15m", "30m", "1h", "4h"
    }

    # --------------------------------------------------------
    # PUBLIC API
    # --------------------------------------------------------

    def analyze(
        self,
        symbol: str,
        candles: Sequence[Any],
        current_price: float,
        technical: Optional[Any] = None,
        structure: Optional[Any] = None,
        timeframe: str = "15m",
    ) -> EntryPlan:

        symbol = str(symbol or "").upper().strip()
        timeframe = str(timeframe or "15m").lower().strip()

        price = self._safe_float(current_price)

        if not symbol.endswith("USDT"):
            return self._invalid_plan(
                symbol, timeframe, price,
                "শুধু Binance Spot USDT Pair অনুমোদিত"
            )

        if timeframe not in self.VALID_TIMEFRAMES:
            return self._invalid_plan(
                symbol, timeframe, price,
                "অসমর্থিত Timeframe"
            )

        if price <= 0:
            return self._invalid_plan(
                symbol, timeframe, price,
                "বর্তমান Price সঠিক নয়"
            )

        parsed = self._parse_candles(candles)

        if len(parsed) < self.MIN_CANDLES:
            return self._invalid_plan(
                symbol, timeframe, price,
                f"পর্যাপ্ত Candle নেই: প্রয়োজন {self.MIN_CANDLES}, পাওয়া {len(parsed)}"
            )

        closes = [c["close"] for c in parsed]
        highs = [c["high"] for c in parsed]
        lows = [c["low"] for c in parsed]

        ema20 = self._ema(closes, self.EMA_FAST)
        ema50 = self._ema(closes, self.EMA_SLOW)
        atr = self._atr(parsed, self.ATR_PERIOD)

        if ema20 <= 0 or ema50 <= 0 or atr <= 0:
            return self._invalid_plan(
                symbol, timeframe, price,
                "EMA অথবা ATR হিসাব করা যায়নি"
            )

        atr_percent = (atr / price) * 100.0

        support = self._nearest_support(
            lows, price, self.SUPPORT_LOOKBACK
        )

        resistance = self._nearest_resistance(
            highs, price, self.RESISTANCE_LOOKBACK
        )

        return self._build_plan(
            symbol=symbol,
            timeframe=timeframe,
            price=price,
            ema20=ema20,
            ema50=ema50,
            atr=atr,
            atr_percent=atr_percent,
            support=support,
            resistance=resistance,
            candles=parsed,
            technical=technical,
            structure=structure,
        )

    def evaluate(self, *args: Any, **kwargs: Any) -> EntryPlan:
        """Compatibility alias."""
        return self.analyze(*args, **kwargs)

    # --------------------------------------------------------
    # PLAN GENERATION
    # --------------------------------------------------------

    def _build_plan(
        self,
        symbol: str,
        timeframe: str,
        price: float,
        ema20: float,
        ema50: float,
        atr: float,
        atr_percent: float,
        support: float,
        resistance: float,
        candles: List[Dict[str, float]],
        technical: Optional[Any],
        structure: Optional[Any],
    ) -> EntryPlan:

        reasons: List[str] = []
        warnings: List[str] = []

        is_scalp = timeframe in ("5m", "15m")
        atr_multiplier = (
            self.SCALP_ATR_MULTIPLIER
            if is_scalp else self.SWING_ATR_MULTIPLIER
        )

        zone_multiplier = (
            self.SCALP_ZONE_ATR
            if is_scalp else self.SWING_ZONE_ATR
        )

        # ----------------------------------------------------
        # TREND ANALYSIS
        # ----------------------------------------------------

        trend_score = 0

        if ema20 > ema50:
            trend_score += 20
            reasons.append("EMA20, EMA50-এর উপরে")
        else:
            warnings.append("EMA20, EMA50-এর নিচে: Trend দুর্বল")

        if price > ema20:
            trend_score += 10
            reasons.append("Price EMA20-এর উপরে")

        if price > ema50:
            trend_score += 10
            reasons.append("Price EMA50-এর উপরে")

        # ----------------------------------------------------
        # CANDLE STRUCTURE
        # ----------------------------------------------------

        latest = candles[-1]
        previous = candles[-2]

        candle_score = 0

        if latest["close"] > latest["open"]:
            candle_score += 10
            reasons.append("সর্বশেষ Closed Candle bullish")

        if latest["close"] > previous["close"]:
            candle_score += 5
            reasons.append("Price আগের Candle-এর Close অতিক্রম করেছে")

        # ----------------------------------------------------
        # SUPPORT / RESISTANCE
        # ----------------------------------------------------

        structure_score = 0

        if support > 0 and price > support:
            distance = ((price - support) / price) * 100.0

            if distance <= max(atr_percent * 2.0, 0.5):
                structure_score += 15
                reasons.append("নিকটবর্তী Support পাওয়া গেছে")

        if resistance > 0 and resistance > price:
            resistance_distance = (
                (resistance - price) / price
            ) * 100.0

            if resistance_distance < atr_percent * 0.50:
                warnings.append(
                    "নিকটবর্তী Resistance-এর কারণে Upside সীমিত হতে পারে"
                )
            elif resistance_distance >= atr_percent:
                structure_score += 10
                reasons.append("Resistance পর্যন্ত পর্যাপ্ত জায়গা আছে")
        else:
            warnings.append("নিকটবর্তী Resistance নির্ভরযোগ্যভাবে পাওয়া যায়নি")

        # ----------------------------------------------------
        # MOMENTUM
        # ----------------------------------------------------

        momentum_score = 0

        if latest["close"] > previous["close"]:
            momentum_score += 5

        if latest["high"] >= previous["high"]:
            momentum_score += 5

        # ----------------------------------------------------
        # ENTRY PRICE AND ZONE
        # ----------------------------------------------------

        entry_price = price
        zone_width = atr * zone_multiplier

        entry_zone_low = max(
            0.00000001,
            entry_price - zone_width
        )

        entry_zone_high = entry_price + zone_width

        # ----------------------------------------------------
        # STOP LOSS
        # ----------------------------------------------------

        atr_stop_distance = atr * atr_multiplier

        structural_stop = 0.0

        if support > 0 and support < price:
            # Keep a small buffer below support.
            structural_stop = support - (atr * 0.15)

        if structural_stop > 0:
            raw_stop_distance = max(
                atr_stop_distance,
                price - structural_stop
            )
        else:
            raw_stop_distance = atr_stop_distance

        raw_risk_percent = (raw_stop_distance / price) * 100.0

        if raw_risk_percent < self.MIN_STOP_PERCENT:
            stop_distance = price * (
                self.MIN_STOP_PERCENT / 100.0
            )
        else:
            stop_distance = raw_stop_distance

        risk_percent = (stop_distance / price) * 100.0

        if risk_percent > self.MAX_STOP_PERCENT:
            return self._invalid_plan(
                symbol,
                timeframe,
                price,
                "Stop Loss দূরত্ব সর্বোচ্চ অনুমোদিত সীমা অতিক্রম করেছে",
                ema20=ema20,
                ema50=ema50,
                atr=atr,
                atr_percent=atr_percent,
                support=support,
                resistance=resistance,
            )

        stop_loss = price - stop_distance

        if stop_loss <= 0 or stop_loss >= entry_price:
            return self._invalid_plan(
                symbol, timeframe, price,
                "Stop Loss Price সঠিক নয়",
                ema20=ema20,
                ema50=ema50,
                atr=atr,
                atr_percent=atr_percent,
                support=support,
                resistance=resistance,
            )

        # ----------------------------------------------------
        # TARGETS
        # ----------------------------------------------------

        target_1 = entry_price + (
            stop_distance * self.TARGET_R_MULTIPLIERS[0]
        )

        target_2 = entry_price + (
            stop_distance * self.TARGET_R_MULTIPLIERS[1]
        )

        target_3 = entry_price + (
            stop_distance * self.TARGET_R_MULTIPLIERS[2]
        )

        rr1 = (target_1 - entry_price) / stop_distance
        rr2 = (target_2 - entry_price) / stop_distance
        rr3 = (target_3 - entry_price) / stop_distance

        # ----------------------------------------------------
        # ENTRY QUALITY
        # ----------------------------------------------------

        confirmation_count = 0

        if ema20 > ema50:
            confirmation_count += 1

        if price > ema20:
            confirmation_count += 1

        if latest["close"] > latest["open"]:
            confirmation_count += 1

        if latest["close"] > previous["close"]:
            confirmation_count += 1

        if support > 0 and price > support:
            confirmation_count += 1

        if resistance > price:
            confirmation_count += 1

        score = (
            trend_score
            + candle_score
            + structure_score
            + momentum_score
        )

        score = max(0, min(100, int(score)))

        # ----------------------------------------------------
        # OPTIONAL EXTERNAL CONFIRMATIONS
        # ----------------------------------------------------

        if technical is not None:
            rsi = self._extract_number(
                technical, ("rsi", "rsi_14", "RSI")
            )

            if rsi is not None:
                if 45 <= rsi <= 70:
                    score = min(100, score + 5)
                    reasons.append("RSI BUY-এর জন্য গ্রহণযোগ্য")
                elif rsi > 75:
                    warnings.append("RSI অতিরিক্ত উচ্চ")

                elif rsi < 35:
                    warnings.append("RSI দুর্বল; Momentum যাচাই প্রয়োজন")

        if structure is not None:
            bullish = self._extract_bool(
                structure,
                ("bullish", "is_bullish", "bullish_structure")
            )

            if bullish is True:
                score = min(100, score + 5)
                reasons.append("Market Structure bullish")

            elif bullish is False:
                warnings.append("Market Structure bullish নয়")

        score = max(0, min(100, score))

        # ----------------------------------------------------
        # FINAL VALIDATION
        # ----------------------------------------------------

        if ema20 <= ema50:
            warnings.append(
                "EMA20 < EMA50 হওয়ায় BUY Entry-তে অতিরিক্ত সতর্কতা প্রয়োজন"
            )

        if price < ema50:
            warnings.append("Price EMA50-এর নিচে")

        if confirmation_count < 3:
            warnings.append("Bullish Confirmation কম")

        if score < self.MIN_ENTRY_QUALITY:
            return self._invalid_plan(
                symbol,
                timeframe,
                price,
                "Entry Quality Score ন্যূনতম সীমার নিচে",
                ema20=ema20,
                ema50=ema50,
                atr=atr,
                atr_percent=atr_percent,
                support=support,
                resistance=resistance,
                score=score,
                reasons=reasons,
                warnings=warnings,
            )

        if ema20 <= ema50 and confirmation_count < 4:
            return self._invalid_plan(
                symbol,
                timeframe,
                price,
                "দুর্বল Trend-এ যথেষ্ট Confirmation নেই",
                ema20=ema20,
                ema50=ema50,
                atr=atr,
                atr_percent=atr_percent,
                support=support,
                resistance=resistance,
                score=score,
                reasons=reasons,
                warnings=warnings,
            )

        return EntryPlan(
            symbol=symbol,
            timeframe=timeframe,
            valid=True,
            status="VALID",
            setup_type="SCALP" if is_scalp else "SWING",

            current_price=price,
            entry_price=entry_price,
            entry_zone_low=entry_zone_low,
            entry_zone_high=entry_zone_high,

            stop_loss=stop_loss,
            target_1=target_1,
            target_2=target_2,
            target_3=target_3,

            risk_percent=risk_percent,
            reward_risk_1=rr1,
            reward_risk_2=rr2,
            reward_risk_3=rr3,

            atr=atr,
            atr_percent=atr_percent,

            nearest_support=support,
            nearest_resistance=resistance,

            ema20=ema20,
            ema50=ema50,

            entry_quality_score=score,
            confirmation_count=confirmation_count,

            reasons=tuple(reasons),
            warnings=tuple(warnings),
        )

    # --------------------------------------------------------
    # CANDLE PARSING
    # --------------------------------------------------------

    def _parse_candles(
        self,
        candles: Optional[Sequence[Any]]
    ) -> List[Dict[str, float]]:

        if not candles:
            return []

        result: List[Dict[str, float]] = []

        for candle in candles:

            # Object or dictionary candle.
            if isinstance(candle, dict):
                is_closed = candle.get(
                    "is_closed",
                    candle.get("closed", True)
                )

                if is_closed is False:
                    continue

                open_price = self._safe_float(
                    candle.get("open", candle.get("o"))
                )
                high = self._safe_float(
                    candle.get("high", candle.get("h"))
                )
                low = self._safe_float(
                    candle.get("low", candle.get("l"))
                )
                close = self._safe_float(
                    candle.get("close", candle.get("c"))
                )

            elif isinstance(candle, (list, tuple)):
                # Binance kline format:
                # [open_time, open, high, low, close, volume, ...]
                if len(candle) < 5:
                    continue

                open_price = self._safe_float(candle[1])
                high = self._safe_float(candle[2])
                low = self._safe_float(candle[3])
                close = self._safe_float(candle[4])

            else:
                is_closed = getattr(
                    candle,
                    "is_closed",
                    getattr(candle, "closed", True)
                )

                if is_closed is False:
                    continue

                open_price = self._safe_float(
                    getattr(candle, "open", 0)
                )
                high = self._safe_float(
                    getattr(candle, "high", 0)
                )
                low = self._safe_float(
                    getattr(candle, "low", 0)
                )
                close = self._safe_float(
                    getattr(candle, "close", 0)
                )

            if min(open_price, high, low, close) <= 0:
                continue

            if high < low:
                continue

            if high < max(open_price, close):
                continue

            if low > min(open_price, close):
                continue

            result.append({
                "open": open_price,
                "high": high,
                "low": low,
                "close": close,
            })

        return result

    # --------------------------------------------------------
    # INDICATORS
    # --------------------------------------------------------

    @staticmethod
    def _ema(values: Sequence[float], period: int) -> float:

        if len(values) < period or period <= 0:
            return 0.0

        multiplier = 2.0 / (period + 1.0)

        ema = sum(values[:period]) / period

        for value in values[period:]:
            ema = (
                (value - ema) * multiplier
            ) + ema

        return ema

    @staticmethod
    def _atr(
        candles: Sequence[Dict[str, float]],
        period: int = 14
    ) -> float:

        if len(candles) < period + 1:
            return 0.0

        true_ranges: List[float] = []

        for index in range(1, len(candles)):
            current = candles[index]
            previous = candles[index - 1]

            tr = max(
                current["high"] - current["low"],
                abs(current["high"] - previous["close"]),
                abs(current["low"] - previous["close"]),
            )

            if tr >= 0 and isfinite(tr):
                true_ranges.append(tr)

        if len(true_ranges) < period:
            return 0.0

        # Wilder's smoothing.
        atr = sum(true_ranges[:period]) / period

        for tr in true_ranges[period:]:
            atr = (
                (atr * (period - 1)) + tr
            ) / period

        return atr

    # --------------------------------------------------------
    # SUPPORT / RESISTANCE
    # --------------------------------------------------------

    @staticmethod
    def _nearest_support(
        lows: Sequence[float],
        price: float,
        lookback: int
    ) -> float:

        recent = lows[-lookback:]

        candidates = [
            value for value in recent
            if 0 < value < price
        ]

        if not candidates:
            return 0.0

        return max(candidates)

    @staticmethod
    def _nearest_resistance(
        highs: Sequence[float],
        price: float,
        lookback: int
    ) -> float:

        recent = highs[-lookback:]

        candidates = [
            value for value in recent
            if value > price
        ]

        if not candidates:
            return 0.0

        return min(candidates)

    # --------------------------------------------------------
    # GENERIC HELPERS
    # --------------------------------------------------------

    @staticmethod
    def _safe_float(value: Any) -> float:

        try:
            number = float(value)

            if not isfinite(number):
                return 0.0

            return number

        except (TypeError, ValueError, OverflowError):
            return 0.0

    @staticmethod
    def _extract_number(
        source: Any,
        names: Tuple[str, ...]
    ) -> Optional[float]:

        for name in names:

            if isinstance(source, dict):
                value = source.get(name)
            else:
                value = getattr(source, name, None)

            if value is None:
                continue

            try:
                number = float(value)

                if isfinite(number):
                    return number

            except (TypeError, ValueError, OverflowError):
                continue

        return None

    @staticmethod
    def _extract_bool(
        source: Any,
        names: Tuple[str, ...]
    ) -> Optional[bool]:

        for name in names:

            if isinstance(source, dict):
                value = source.get(name)
            else:
                value = getattr(source, name, None)

            if isinstance(value, bool):
                return value

        return None

    # --------------------------------------------------------
    # INVALID PLAN
    # --------------------------------------------------------

    def _invalid_plan(
        self,
        symbol: str,
        timeframe: str,
        price: float,
        reason: str,
        ema20: float = 0.0,
        ema50: float = 0.0,
        atr: float = 0.0,
        atr_percent: float = 0.0,
        support: float = 0.0,
        resistance: float = 0.0,
        score: int = 0,
        reasons: Optional[List[str]] = None,
        warnings: Optional[List[str]] = None,
    ) -> EntryPlan:

        return EntryPlan(
            symbol=symbol,
            timeframe=timeframe,
            valid=False,
            status="REJECTED",
            setup_type="SCALP" if timeframe in ("5m", "15m") else "SWING",

            current_price=price,
            entry_price=0.0,
            entry_zone_low=0.0,
            entry_zone_high=0.0,

            stop_loss=0.0,
            target_1=0.0,
            target_2=0.0,
            target_3=0.0,

            risk_percent=0.0,
            reward_risk_1=0.0,
            reward_risk_2=0.0,
            reward_risk_3=0.0,

            atr=atr,
            atr_percent=atr_percent,

            nearest_support=support,
            nearest_resistance=resistance,

            ema20=ema20,
            ema50=ema50,

            entry_quality_score=score,
            confirmation_count=0,

            reasons=tuple(reasons or []),
            warnings=tuple((warnings or []) + [reason]),
        )


# ============================================================
# MODULE EXPORTS
# ============================================================

__all__ = [
    "EntryPlan",
    "EntryEngine",
]
