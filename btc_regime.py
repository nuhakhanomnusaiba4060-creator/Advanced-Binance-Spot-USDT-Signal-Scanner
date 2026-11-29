"""
File: btc_regime.py
System: Binance Spot V4 Smart Signal Scanner
Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Detect BTC Spot market regime using 15m, 1h and 4h closed candles.
- Use EMA, RSI, ATR and price structure.
- Give 4h the highest influence, 1h confirmation and 15m early warning.
- Avoid blocking every BUY signal during neutral market conditions.
- Return confidence, risk multiplier and long-entry permission.
- Never use futures, margin or short-selling data.

Test Status: NOT RUN
"""

from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass
from statistics import mean
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


LOGGER = logging.getLogger("btc_regime")


# ============================================================
# CONSTANTS
# ============================================================

BTC_SYMBOL = "BTCUSDT"

TIMEFRAME_WEIGHTS = {
    "15m": 0.20,
    "1h": 0.30,
    "4h": 0.50,
}

MIN_CANDLES = {
    "15m": 60,
    "1h": 60,
    "4h": 60,
}

EMA_FAST = 20
EMA_MID = 50
EMA_SLOW = 200

RSI_PERIOD = 14
ATR_PERIOD = 14

REGIME_BULLISH = "BULLISH"
REGIME_NEUTRAL = "NEUTRAL"
REGIME_BEARISH = "BEARISH"
REGIME_HIGH_RISK = "HIGH_RISK"
REGIME_UNKNOWN = "UNKNOWN"


# ============================================================
# RESULT MODELS
# ============================================================

@dataclass
class TimeframeAnalysis:
    timeframe: str
    available: bool
    candle_count: int

    last_price: Optional[float] = None

    ema20: Optional[float] = None
    ema50: Optional[float] = None
    ema200: Optional[float] = None

    rsi14: Optional[float] = None
    atr_percent: Optional[float] = None

    trend_score: float = 0.0
    structure_score: float = 0.0
    momentum_score: float = 0.0

    total_score: float = 0.0
    trend: str = "UNKNOWN"
    volatility: str = "UNKNOWN"

    reasons: Optional[List[str]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BTCRegimeResult:
    symbol: str
    regime: str
    confidence: float

    market_score: float
    risk_multiplier: float

    allow_new_longs: bool
    reduce_position_risk: bool

    timeframe_analysis: Dict[str, Dict[str, Any]]

    reasons: List[str]
    warnings: List[str]

    available_timeframes: List[str]
    formula_version: str = "4.0"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ============================================================
# GENERAL HELPERS
# ============================================================

def _number(value: Any) -> Optional[float]:
    try:
        result = float(value)

        if not math.isfinite(result):
            return None

        return result

    except (TypeError, ValueError, OverflowError):
        return None


def _get_value(candle: Any, *names: str) -> Any:
    """
    Supports both dictionary candles and dataclass/object candles.
    """

    for name in names:

        if isinstance(candle, Mapping):
            if name in candle:
                return candle[name]

        else:
            if hasattr(candle, name):
                return getattr(candle, name)

    return None


def _extract_ohlc(candle: Any) -> Optional[Dict[str, float]]:

    open_price = _number(
        _get_value(candle, "open", "open_price")
    )

    high_price = _number(
        _get_value(candle, "high", "high_price")
    )

    low_price = _number(
        _get_value(candle, "low", "low_price")
    )

    close_price = _number(
        _get_value(candle, "close", "close_price")
    )

    if None in (
        open_price,
        high_price,
        low_price,
        close_price,
    ):
        return None

    if min(
        open_price,
        high_price,
        low_price,
        close_price,
    ) <= 0:
        return None

    if high_price < low_price:
        return None

    if high_price < max(open_price, close_price):
        return None

    if low_price > min(open_price, close_price):
        return None

    return {
        "open": open_price,
        "high": high_price,
        "low": low_price,
        "close": close_price,
    }


def _is_closed(candle: Any) -> bool:

    value = _get_value(candle, "is_closed", "closed")

    # If the source does not expose closed status,
    # the caller must provide closed candles.
    if value is None:
        return True

    return bool(value)


def _clean_candles(
    candles: Iterable[Any],
) -> List[Dict[str, float]]:

    result = []

    for candle in candles:

        if not _is_closed(candle):
            continue

        parsed = _extract_ohlc(candle)

        if parsed is None:
            continue

        result.append(parsed)

    return result


# ============================================================
# INDICATORS
# ============================================================

def _ema(values: Sequence[float], period: int) -> Optional[float]:

    if len(values) < period:
        return None

    multiplier = 2.0 / (period + 1.0)

    current = mean(values[:period])

    for value in values[period:]:
        current = (
            value * multiplier
            + current * (1.0 - multiplier)
        )

    return current


def _ema_series(
    values: Sequence[float],
    period: int,
) -> List[float]:

    if len(values) < period:
        return []

    multiplier = 2.0 / (period + 1.0)

    current = mean(values[:period])

    result = [current]

    for value in values[period:]:

        current = (
            value * multiplier
            + current * (1.0 - multiplier)
        )

        result.append(current)

    return result


def _rsi(
    closes: Sequence[float],
    period: int = RSI_PERIOD,
) -> Optional[float]:

    if len(closes) <= period:
        return None

    gains = []
    losses = []

    for index in range(1, len(closes)):

        difference = closes[index] - closes[index - 1]

        gains.append(max(difference, 0.0))
        losses.append(max(-difference, 0.0))

    average_gain = mean(gains[:period])
    average_loss = mean(losses[:period])

    for index in range(period, len(gains)):

        average_gain = (
            average_gain * (period - 1)
            + gains[index]
        ) / period

        average_loss = (
            average_loss * (period - 1)
            + losses[index]
        ) / period

    if average_loss == 0:

        if average_gain == 0:
            return 50.0

        return 100.0

    relative_strength = average_gain / average_loss

    return 100.0 - (
        100.0 / (1.0 + relative_strength)
    )


def _atr_percent(
    candles: Sequence[Dict[str, float]],
    period: int = ATR_PERIOD,
) -> Optional[float]:

    if len(candles) <= period:
        return None

    true_ranges = []

    for index in range(1, len(candles)):

        current = candles[index]
        previous = candles[index - 1]

        true_range = max(
            current["high"] - current["low"],
            abs(current["high"] - previous["close"]),
            abs(current["low"] - previous["close"]),
        )

        true_ranges.append(true_range)

    if len(true_ranges) < period:
        return None

    atr = mean(true_ranges[:period])

    for value in true_ranges[period:]:

        atr = (
            atr * (period - 1) + value
        ) / period

    last_price = candles[-1]["close"]

    if last_price <= 0:
        return None

    return (atr / last_price) * 100.0


# ============================================================
# MARKET STRUCTURE
# ============================================================

def _structure_score(
    candles: Sequence[Dict[str, float]],
) -> float:

    """
    Compare recent swing highs and lows with earlier swings.

    Returns a score between -1 and +1.
    """

    if len(candles) < 30:
        return 0.0

    recent = candles[-15:]
    previous = candles[-30:-15]

    recent_high = max(x["high"] for x in recent)
    previous_high = max(x["high"] for x in previous)

    recent_low = min(x["low"] for x in recent)
    previous_low = min(x["low"] for x in previous)

    higher_high = recent_high > previous_high
    higher_low = recent_low > previous_low

    lower_high = recent_high < previous_high
    lower_low = recent_low < previous_low

    if higher_high and higher_low:
        return 1.0

    if lower_high and lower_low:
        return -1.0

    if higher_high or higher_low:
        return 0.35

    if lower_high or lower_low:
        return -0.35

    return 0.0


# ============================================================
# TIMEFRAME ENGINE
# ============================================================

class BTCRegimeEngine:
    """
    BTC multi-timeframe market regime engine.

    Main public method:
        analyze(candles_by_timeframe)

    Input format:
        {
            "15m": [closed candle objects],
            "1h":  [closed candle objects],
            "4h":  [closed candle objects],
        }

    Each candle may be:
        - models.Candle dataclass
        - dictionary containing open/high/low/close
        - another object exposing those attributes

    The engine does not fetch data itself. The scanner supplies
    candles from MarketDataService. This keeps API access,
    data validation and market analysis separated.
    """

    def __init__(
        self,
        symbol: str = BTC_SYMBOL,
        min_confidence: float = 35.0,
    ):

        self.symbol = symbol.upper().strip()

        if self.symbol != BTC_SYMBOL:
            raise ValueError(
                "BTCRegimeEngine supports BTCUSDT Spot only."
            )

        self.min_confidence = float(min_confidence)

        if not 0 <= self.min_confidence <= 100:
            raise ValueError(
                "min_confidence must be between 0 and 100."
            )

    # --------------------------------------------------------
    # Analyze one timeframe
    # --------------------------------------------------------

    def analyze_timeframe(
        self,
        timeframe: str,
        raw_candles: Iterable[Any],
    ) -> TimeframeAnalysis:

        timeframe = timeframe.lower().strip()

        if timeframe not in TIMEFRAME_WEIGHTS:
            raise ValueError(
                f"Unsupported timeframe: {timeframe}"
            )

        candles = _clean_candles(raw_candles)

        required = MIN_CANDLES[timeframe]

        if len(candles) < required:

            return TimeframeAnalysis(
                timeframe=timeframe,
                available=False,
                candle_count=len(candles),
                reasons=[
                    f"Insufficient closed candles: "
                    f"{len(candles)}/{required}"
                ],
            )

        closes = [x["close"] for x in candles]

        last_price = closes[-1]

        ema20 = _ema(closes, EMA_FAST)
        ema50 = _ema(closes, EMA_MID)
        ema200 = _ema(closes, EMA_SLOW)

        rsi_value = _rsi(closes)
        atr_value = _atr_percent(candles)

        if None in (ema20, ema50, ema200):
            return TimeframeAnalysis(
                timeframe=timeframe,
                available=False,
                candle_count=len(candles),
                reasons=["EMA calculation unavailable."],
            )

        reasons = []

        # -----------------------------
        # Trend score: -1 to +1
        # -----------------------------

        trend_score = 0.0

        if last_price > ema20:
            trend_score += 0.25
            reasons.append("Price above EMA20")

        else:
            trend_score -= 0.25
            reasons.append("Price below EMA20")

        if ema20 > ema50:
            trend_score += 0.35
            reasons.append("EMA20 above EMA50")

        else:
            trend_score -= 0.35
            reasons.append("EMA20 below EMA50")

        if ema50 > ema200:
            trend_score += 0.40
            reasons.append("EMA50 above EMA200")

        else:
            trend_score -= 0.40
            reasons.append("EMA50 below EMA200")

        trend_score = max(
            -1.0,
            min(1.0, trend_score),
        )

        # -----------------------------
        # Momentum score
        # -----------------------------

        momentum_score = 0.0

        if rsi_value is not None:

            if 52 <= rsi_value <= 68:
                momentum_score = 1.0

            elif 48 <= rsi_value < 52:
                momentum_score = 0.25

            elif 68 < rsi_value <= 75:
                momentum_score = 0.35

            elif 40 <= rsi_value < 48:
                momentum_score = -0.35

            elif rsi_value < 40:
                momentum_score = -1.0

            elif rsi_value > 75:
                momentum_score = -0.25

        # -----------------------------
        # Market structure
        # -----------------------------

        structure_score = _structure_score(candles)

        # -----------------------------
        # Combined timeframe score
        # -----------------------------

        total_score = (
            trend_score * 0.55
            + structure_score * 0.25
            + momentum_score * 0.20
        )

        total_score = max(
            -1.0,
            min(1.0, total_score),
        )

        if total_score >= 0.30:
            trend = "BULLISH"

        elif total_score <= -0.30:
            trend = "BEARISH"

        else:
            trend = "NEUTRAL"

        # -----------------------------
        # Volatility classification
        # -----------------------------

        if atr_value is None:
            volatility = "UNKNOWN"

        elif atr_value >= 2.5:
            volatility = "EXTREME"

        elif atr_value >= 1.5:
            volatility = "HIGH"

        elif atr_value >= 0.5:
            volatility = "NORMAL"

        else:
            volatility = "LOW"

        return TimeframeAnalysis(
            timeframe=timeframe,
            available=True,
            candle_count=len(candles),
            last_price=last_price,
            ema20=ema20,
            ema50=ema50,
            ema200=ema200,
            rsi14=rsi_value,
            atr_percent=atr_value,
            trend_score=round(trend_score, 4),
            structure_score=round(structure_score, 4),
            momentum_score=round(momentum_score, 4),
            total_score=round(total_score, 4),
            trend=trend,
            volatility=volatility,
            reasons=reasons,
        )

    # --------------------------------------------------------
    # Analyze all timeframes
    # --------------------------------------------------------

    def analyze(
        self,
        candles_by_timeframe: Mapping[str, Iterable[Any]],
    ) -> BTCRegimeResult:

        timeframe_results: Dict[str, TimeframeAnalysis] = {}
        warnings = []
        reasons = []

        normalized_data = {
            str(key).lower().strip(): value
            for key, value in candles_by_timeframe.items()
        }

        for timeframe in TIMEFRAME_WEIGHTS:

            raw_candles = normalized_data.get(timeframe, [])

            try:

                result = self.analyze_timeframe(
                    timeframe,
                    raw_candles,
                )

                timeframe_results[timeframe] = result

                if not result.available:

                    warnings.append(
                        f"{timeframe}: insufficient or invalid data"
                    )

            except Exception as exc:

                LOGGER.exception(
                    "BTC timeframe analysis failed: %s",
                    timeframe,
                )

                timeframe_results[timeframe] = (
                    TimeframeAnalysis(
                        timeframe=timeframe,
                        available=False,
                        candle_count=0,
                        reasons=[
                            f"Analysis error: {type(exc).__name__}"
                        ],
                    )
                )

                warnings.append(
                    f"{timeframe}: analysis failed"
                )

        available = [
            timeframe
            for timeframe, result in timeframe_results.items()
            if result.available
        ]

        if not available:

            return BTCRegimeResult(
                symbol=self.symbol,
                regime=REGIME_UNKNOWN,
                confidence=0.0,
                market_score=0.0,
                risk_multiplier=0.50,
                allow_new_longs=False,
                reduce_position_risk=True,
                timeframe_analysis={
                    key: value.to_dict()
                    for key, value in timeframe_results.items()
                },
                reasons=[
                    "BTC market regime cannot be determined."
                ],
                warnings=warnings,
                available_timeframes=[],
            )

        # --------------------------------------------
        # Weighted score using available timeframes
        # --------------------------------------------

        total_weight = sum(
            TIMEFRAME_WEIGHTS[tf]
            for tf in available
        )

        weighted_score = sum(
            timeframe_results[tf].total_score
            * TIMEFRAME_WEIGHTS[tf]
            for tf in available
        ) / total_weight

        # Confidence is reduced when major timeframes
        # are unavailable.
        coverage = sum(
            TIMEFRAME_WEIGHTS[tf]
            for tf in available
        )

        confidence = min(
            100.0,
            abs(weighted_score) * 100.0 * 0.75
            + coverage * 25.0,
        )

        # --------------------------------------------
        # Volatility risk detection
        # --------------------------------------------

        available_atr = [
            timeframe_results[tf].atr_percent
            for tf in available
            if timeframe_results[tf].atr_percent is not None
        ]

        average_atr = (
            mean(available_atr)
            if available_atr
            else None
        )

        high_volatility = (
            average_atr is not None
            and average_atr >= 2.5
        )

        extreme_volatility = (
            average_atr is not None
            and average_atr >= 4.0
        )

        # --------------------------------------------
        # Timeframe direction agreement
        # --------------------------------------------

        bullish_count = sum(
            1
            for tf in available
            if timeframe_results[tf].trend == "BULLISH"
        )

        bearish_count = sum(
            1
            for tf in available
            if timeframe_results[tf].trend == "BEARISH"
        )

        four_hour = timeframe_results["4h"]
        one_hour = timeframe_results["1h"]
        fifteen_minute = timeframe_results["15m"]

        # --------------------------------------------
        # Regime classification
        # --------------------------------------------

        if extreme_volatility:

            regime = REGIME_HIGH_RISK
            reasons.append(
                "BTC volatility is exceptionally high."
            )

        elif (
            weighted_score <= -0.40
            and bearish_count >= 2
        ):

            regime = REGIME_BEARISH
            reasons.append(
                "Multiple timeframes show bearish structure."
            )

        elif (
            weighted_score >= 0.40
            and bullish_count >= 2
        ):

            regime = REGIME_BULLISH
            reasons.append(
                "Multiple timeframes show bullish structure."
            )

        elif high_volatility and weighted_score < -0.15:

            regime = REGIME_HIGH_RISK
            reasons.append(
                "High volatility combined with bearish pressure."
            )

        else:

            regime = REGIME_NEUTRAL
            reasons.append(
                "Market direction is mixed or not sufficiently confirmed."
            )

        # --------------------------------------------
        # Risk multiplier
        # --------------------------------------------

        if regime == REGIME_BULLISH:

            risk_multiplier = 1.00

        elif regime == REGIME_NEUTRAL:

            risk_multiplier = 0.75

        elif regime == REGIME_BEARISH:

            risk_multiplier = 0.40

        else:

            risk_multiplier = 0.25

        # Missing 4h or 1h data reduces confidence in
        # the overall market decision.
        if not four_hour.available:

            risk_multiplier *= 0.70

            warnings.append(
                "4h BTC data unavailable; confidence reduced."
            )

        if not one_hour.available:

            risk_multiplier *= 0.85

            warnings.append(
                "1h BTC data unavailable; confirmation reduced."
            )

        # High volatility reduces exposure.
        if high_volatility and regime != REGIME_HIGH_RISK:

            risk_multiplier *= 0.75

            warnings.append(
                "High BTC volatility: reduce position risk."
            )

        risk_multiplier = round(
            max(0.10, min(1.00, risk_multiplier)),
            3,
        )

        # --------------------------------------------
        # Long permission
        # --------------------------------------------

        allow_new_longs = regime in (
            REGIME_BULLISH,
            REGIME_NEUTRAL,
        )

        if regime == REGIME_NEUTRAL:

            reasons.append(
                "Spot BUY may be considered with reduced risk "
                "and stronger coin-level confirmation."
            )

        elif regime == REGIME_BEARISH:

            reasons.append(
                "New Spot BUY entries should be highly selective."
            )

        elif regime == REGIME_HIGH_RISK:

            reasons.append(
                "Avoid new entries until volatility risk declines."
            )

        # If the 4h timeframe is unavailable, do not
        # make an aggressive market-level permission decision.
        if not four_hour.available:

            allow_new_longs = False

        # Bearish 4h structure deserves extra caution,
        # even if shorter timeframes temporarily recover.
        if (
            four_hour.available
            and four_hour.trend == "BEARISH"
            and regime != REGIME_BULLISH
        ):

            reasons.append(
                "4h BTC trend remains bearish."
            )

        # 15m is an early-warning timeframe, not the
        # dominant regime determinant.
        if (
            fifteen_minute.available
            and fifteen_minute.trend == "BEARISH"
            and regime == REGIME_BULLISH
        ):

            warnings.append(
                "15m BTC momentum is weakening; avoid chasing entries."
            )

        reduce_position_risk = (
            regime != REGIME_BULLISH
            or risk_multiplier < 0.80
        )

        # Confidence should not imply certainty.
        confidence = round(
            max(0.0, min(100.0, confidence)),
            2,
        )

        return BTCRegimeResult(
            symbol=self.symbol,
            regime=regime,
            confidence=confidence,
            market_score=round(
                weighted_score * 100.0,
                2,
            ),
            risk_multiplier=risk_multiplier,
            allow_new_longs=allow_new_longs,
            reduce_position_risk=reduce_position_risk,
            timeframe_analysis={
                key: value.to_dict()
                for key, value in timeframe_results.items()
            },
            reasons=reasons,
            warnings=warnings,
            available_timeframes=available,
        )


# ============================================================
# SIMPLE PUBLIC HELPER
# ============================================================

def analyze_btc_market(
    candles_by_timeframe: Mapping[str, Iterable[Any]],
) -> Dict[str, Any]:

    """
    Convenience function for scanner integration.

    Example:
        result = analyze_btc_market({
            "15m": candles_15m,
            "1h": candles_1h,
            "4h": candles_4h,
        })

    Returns a plain dictionary.
    """

    engine = BTCRegimeEngine()

    result = engine.analyze(candles_by_timeframe)

    return result.to_dict()
