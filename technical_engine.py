
"""
File: technical_engine.py
System: Binance Spot V4 Smart Signal Scanner
Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Calculate EMA 20/50/200.
- Calculate RSI 14.
- Calculate MACD (12, 26, 9).
- Calculate ADX 14 and directional indicators.
- Calculate ATR 14 and ATR percentage.
- Calculate Bollinger Bands (20, 2).
- Provide technical trend and momentum analysis.
- Use closed OHLCV candles only.
- Never generate BUY/SELL signals directly.

Dependencies:
- Python standard library only.

Test Status: NOT RUN
"""

from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass
from statistics import mean
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


LOGGER = logging.getLogger("technical_engine")


# ============================================================
# CONFIGURATION
# ============================================================

EMA_FAST = 20
EMA_MID = 50
EMA_SLOW = 200

RSI_PERIOD = 14

MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9

ADX_PERIOD = 14
ATR_PERIOD = 14

BB_PERIOD = 20
BB_STD_MULTIPLIER = 2.0

MIN_CANDLES = 200


# ============================================================
# RESULT MODEL
# ============================================================

@dataclass
class TechnicalAnalysisResult:
    symbol: str
    timeframe: str
    available: bool
    candle_count: int

    last_price: Optional[float] = None

    ema20: Optional[float] = None
    ema50: Optional[float] = None
    ema200: Optional[float] = None

    ema20_previous: Optional[float] = None
    ema50_previous: Optional[float] = None

    rsi14: Optional[float] = None

    macd: Optional[float] = None
    macd_signal: Optional[float] = None
    macd_histogram: Optional[float] = None

    adx14: Optional[float] = None
    plus_di14: Optional[float] = None
    minus_di14: Optional[float] = None

    atr14: Optional[float] = None
    atr_percent: Optional[float] = None

    bb_upper: Optional[float] = None
    bb_middle: Optional[float] = None
    bb_lower: Optional[float] = None
    bb_width_percent: Optional[float] = None
    bb_position: Optional[float] = None

    trend: str = "UNKNOWN"
    momentum: str = "UNKNOWN"
    volatility: str = "UNKNOWN"

    bullish_conditions: Optional[List[str]] = None
    bearish_conditions: Optional[List[str]] = None
    warnings: Optional[List[str]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ============================================================
# DATA EXTRACTION
# ============================================================

def _finite(value: Any) -> Optional[float]:

    try:
        result = float(value)

        if not math.isfinite(result):
            return None

        return result

    except (TypeError, ValueError, OverflowError):
        return None


def _get(candle: Any, *names: str) -> Any:

    for name in names:

        if isinstance(candle, Mapping):

            if name in candle:
                return candle[name]

        elif hasattr(candle, name):

            return getattr(candle, name)

    return None


def _parse_candle(candle: Any) -> Optional[Dict[str, float]]:

    closed = _get(candle, "is_closed", "closed")

    if closed is not None and not bool(closed):
        return None

    open_price = _finite(
        _get(candle, "open", "open_price")
    )

    high_price = _finite(
        _get(candle, "high", "high_price")
    )

    low_price = _finite(
        _get(candle, "low", "low_price")
    )

    close_price = _finite(
        _get(candle, "close", "close_price")
    )

    volume = _finite(
        _get(candle, "volume", "base_volume")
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

    if high_price < max(open_price, close_price):
        return None

    if low_price > min(open_price, close_price):
        return None

    if high_price < low_price:
        return None

    return {
        "open": open_price,
        "high": high_price,
        "low": low_price,
        "close": close_price,
        "volume": max(0.0, volume or 0.0),
    }


def _clean_candles(
    candles: Iterable[Any],
) -> List[Dict[str, float]]:

    cleaned = []

    for candle in candles:

        parsed = _parse_candle(candle)

        if parsed is not None:
            cleaned.append(parsed)

    return cleaned


# ============================================================
# EMA
# ============================================================

def _ema_series(
    values: Sequence[float],
    period: int,
) -> List[float]:

    if period <= 0 or len(values) < period:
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


def _latest_and_previous(
    values: Sequence[float],
    period: int,
) -> tuple[Optional[float], Optional[float]]:

    series = _ema_series(values, period)

    if not series:
        return None, None

    latest = series[-1]

    previous = (
        series[-2]
        if len(series) >= 2
        else None
    )

    return latest, previous


# ============================================================
# RSI
# ============================================================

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

    rs = average_gain / average_loss

    return 100.0 - (
        100.0 / (1.0 + rs)
    )


# ============================================================
# MACD
# ============================================================

def _macd(
    closes: Sequence[float],
) -> tuple[
    Optional[float],
    Optional[float],
    Optional[float],
]:

    fast_series = _ema_series(closes, MACD_FAST)
    slow_series = _ema_series(closes, MACD_SLOW)

    if not fast_series or not slow_series:
        return None, None, None

    # EMA series start at different candle positions.
    offset = MACD_SLOW - MACD_FAST

    aligned_fast = fast_series[offset:]

    if len(aligned_fast) != len(slow_series):
        return None, None, None

    macd_series = [
        fast - slow
        for fast, slow in zip(
            aligned_fast,
            slow_series,
        )
    ]

    signal_series = _ema_series(
        macd_series,
        MACD_SIGNAL,
    )

    if not signal_series:
        return None, None, None

    current_macd = macd_series[-1]
    current_signal = signal_series[-1]

    histogram = current_macd - current_signal

    return (
        current_macd,
        current_signal,
        histogram,
    )


# ============================================================
# TRUE RANGE AND ATR
# ============================================================

def _true_ranges(
    candles: Sequence[Dict[str, float]],
) -> List[float]:

    result = []

    for index in range(1, len(candles)):

        current = candles[index]
        previous = candles[index - 1]

        value = max(
            current["high"] - current["low"],
            abs(
                current["high"]
                - previous["close"]
            ),
            abs(
                current["low"]
                - previous["close"]
            ),
        )

        result.append(value)

    return result


def _wilder_average(
    values: Sequence[float],
    period: int,
) -> List[float]:

    if len(values) < period:
        return []

    current = mean(values[:period])

    result = [current]

    for value in values[period:]:

        current = (
            current * (period - 1)
            + value
        ) / period

        result.append(current)

    return result


def _atr(
    candles: Sequence[Dict[str, float]],
    period: int = ATR_PERIOD,
) -> Optional[float]:

    ranges = _true_ranges(candles)

    values = _wilder_average(
        ranges,
        period,
    )

    if not values:
        return None

    return values[-1]


# ============================================================
# ADX AND DIRECTIONAL INDICATORS
# ============================================================

def _adx(
    candles: Sequence[Dict[str, float]],
    period: int = ADX_PERIOD,
) -> tuple[
    Optional[float],
    Optional[float],
    Optional[float],
]:

    if len(candles) < (period * 2 + 2):
        return None, None, None

    true_ranges = []
    positive_dm = []
    negative_dm = []

    for index in range(1, len(candles)):

        current = candles[index]
        previous = candles[index - 1]

        up_move = (
            current["high"] - previous["high"]
        )

        down_move = (
            previous["low"] - current["low"]
        )

        plus_dm = (
            up_move
            if up_move > down_move and up_move > 0
            else 0.0
        )

        minus_dm = (
            down_move
            if down_move > up_move and down_move > 0
            else 0.0
        )

        tr = max(
            current["high"] - current["low"],
            abs(
                current["high"]
                - previous["close"]
            ),
            abs(
                current["low"]
                - previous["close"]
            ),
        )

        true_ranges.append(tr)
        positive_dm.append(plus_dm)
        negative_dm.append(minus_dm)

    smoothed_tr = _wilder_average(
        true_ranges,
        period,
    )

    smoothed_plus = _wilder_average(
        positive_dm,
        period,
    )

    smoothed_minus = _wilder_average(
        negative_dm,
        period,
    )

    if not (
        smoothed_tr
        and smoothed_plus
        and smoothed_minus
    ):
        return None, None, None

    dx_values = []

    latest_plus_di = None
    latest_minus_di = None

    for tr, plus, minus in zip(
        smoothed_tr,
        smoothed_plus,
        smoothed_minus,
    ):

        if tr <= 0:
            plus_di = 0.0
            minus_di = 0.0

        else:

            plus_di = 100.0 * plus / tr
            minus_di = 100.0 * minus / tr

        denominator = plus_di + minus_di

        if denominator <= 0:
            dx = 0.0

        else:

            dx = (
                abs(plus_di - minus_di)
                / denominator
            ) * 100.0

        dx_values.append(dx)

        latest_plus_di = plus_di
        latest_minus_di = minus_di

    adx_values = _wilder_average(
        dx_values,
        period,
    )

    if not adx_values:
        return None, None, None

    return (
        adx_values[-1],
        latest_plus_di,
        latest_minus_di,
    )


# ============================================================
# BOLLINGER BANDS
# ============================================================

def _bollinger(
    closes: Sequence[float],
    period: int = BB_PERIOD,
    multiplier: float = BB_STD_MULTIPLIER,
) -> tuple[
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
]:

    if len(closes) < period:
        return None, None, None, None, None

    window = closes[-period:]

    middle = mean(window)

    variance = mean(
        (value - middle) ** 2
        for value in window
    )

    standard_deviation = math.sqrt(
        max(0.0, variance)
    )

    upper = middle + (
        multiplier * standard_deviation
    )

    lower = middle - (
        multiplier * standard_deviation
    )

    if middle <= 0:
        return None, None, None, None, None

    width_percent = (
        (upper - lower) / middle
    ) * 100.0

    last_price = closes[-1]

    band_range = upper - lower

    if band_range <= 0:
        position = 0.5

    else:

        position = (
            (last_price - lower)
            / band_range
        )

    return (
        upper,
        middle,
        lower,
        width_percent,
        position,
    )


# ============================================================
# TECHNICAL ENGINE
# ============================================================

class TechnicalEngine:
    """
    Multi-indicator technical analysis.

    Main method:
        analyze(candles, symbol, timeframe)

    The engine calculates indicators only.
    It does not generate trading signals.
    """

    def __init__(
        self,
        min_candles: int = MIN_CANDLES,
    ):

        self.min_candles = int(min_candles)

        if self.min_candles < EMA_SLOW:
            raise ValueError(
                "min_candles must be at least 200 "
                "for EMA200."
            )

    def analyze(
        self,
        candles: Iterable[Any],
        symbol: str = "UNKNOWN",
        timeframe: str = "UNKNOWN",
    ) -> TechnicalAnalysisResult:

        symbol = str(symbol).upper().strip()
        timeframe = str(timeframe).lower().strip()

        try:

            cleaned = _clean_candles(candles)

        except Exception:

            LOGGER.exception(
                "Failed to parse candles for %s %s",
                symbol,
                timeframe,
            )

            return TechnicalAnalysisResult(
                symbol=symbol,
                timeframe=timeframe,
                available=False,
                candle_count=0,
                warnings=["Candle parsing failed."],
            )

        warnings = []

        if len(cleaned) < self.min_candles:

            return TechnicalAnalysisResult(
                symbol=symbol,
                timeframe=timeframe,
                available=False,
                candle_count=len(cleaned),
                warnings=[
                    f"Insufficient candles: "
                    f"{len(cleaned)}/{self.min_candles}"
                ],
            )

        closes = [
            candle["close"]
            for candle in cleaned
        ]

        last_price = closes[-1]

        # -----------------------------
        # EMA
        # -----------------------------

        ema20, ema20_previous = _latest_and_previous(
            closes,
            EMA_FAST,
        )

        ema50, ema50_previous = _latest_and_previous(
            closes,
            EMA_MID,
        )

        ema200, _ = _latest_and_previous(
            closes,
            EMA_SLOW,
        )

        # -----------------------------
        # RSI
        # -----------------------------

        rsi_value = _rsi(
            closes,
            RSI_PERIOD,
        )

        # -----------------------------
        # MACD
        # -----------------------------

        macd_value, macd_signal, macd_histogram = (
            _macd(closes)
        )

        # -----------------------------
        # ADX
        # -----------------------------

        adx_value, plus_di, minus_di = _adx(
            cleaned,
            ADX_PERIOD,
        )

        # -----------------------------
        # ATR
        # -----------------------------

        atr_value = _atr(
            cleaned,
            ATR_PERIOD,
        )

        atr_percent = (
            (atr_value / last_price) * 100.0
            if atr_value is not None
            and last_price > 0
            else None
        )

        # -----------------------------
        # Bollinger Bands
        # -----------------------------

        (
            bb_upper,
            bb_middle,
            bb_lower,
            bb_width,
            bb_position,
        ) = _bollinger(closes)

        # -----------------------------
        # Conditions
        # -----------------------------

        bullish = []
        bearish = []

        if last_price > ema20:
            bullish.append("Price above EMA20")

        elif last_price < ema20:
            bearish.append("Price below EMA20")

        if ema20 > ema50:
            bullish.append("EMA20 above EMA50")

        elif ema20 < ema50:
            bearish.append("EMA20 below EMA50")

        if ema50 > ema200:
            bullish.append("EMA50 above EMA200")

        elif ema50 < ema200:
            bearish.append("EMA50 below EMA200")

        if (
            ema20_previous is not None
            and ema20 > ema20_previous
        ):
            bullish.append("EMA20 rising")

        elif (
            ema20_previous is not None
            and ema20 < ema20_previous
        ):
            bearish.append("EMA20 falling")

        if rsi_value is not None:

            if 50 < rsi_value <= 70:
                bullish.append("RSI positive momentum")

            elif rsi_value < 45:
                bearish.append("RSI weak momentum")

            elif rsi_value > 75:
                warnings.append(
                    "RSI above 75: possible overbought condition."
                )

        if macd_histogram is not None:

            if macd_histogram > 0:
                bullish.append("MACD histogram positive")

            elif macd_histogram < 0:
                bearish.append("MACD histogram negative")

        if (
            plus_di is not None
            and minus_di is not None
        ):

            if plus_di > minus_di:
                bullish.append("+DI above -DI")

            elif minus_di > plus_di:
                bearish.append("-DI above +DI")

        # -----------------------------
        # Trend classification
        # -----------------------------

        bullish_count = len(bullish)
        bearish_count = len(bearish)

        if (
            last_price > ema200
            and ema20 > ema50
            and ema50 > ema200
            and bullish_count >= 4
        ):

            trend = "BULLISH"

        elif (
            last_price < ema200
            and ema20 < ema50
            and ema50 < ema200
            and bearish_count >= 4
        ):

            trend = "BEARISH"

        elif bullish_count > bearish_count:
            trend = "WEAK_BULLISH"

        elif bearish_count > bullish_count:
            trend = "WEAK_BEARISH"

        else:
            trend = "SIDEWAYS"

        # -----------------------------
        # Momentum classification
        # -----------------------------

        if (
            rsi_value is not None
            and macd_histogram is not None
        ):

            if (
                rsi_value > 55
                and macd_histogram > 0
            ):
                momentum = "BULLISH"

            elif (
                rsi_value < 45
                and macd_histogram < 0
            ):
                momentum = "BEARISH"

            else:
                momentum = "NEUTRAL"

        else:
            momentum = "UNKNOWN"

        # -----------------------------
        # Volatility classification
        # -----------------------------

        if atr_percent is None:

            volatility = "UNKNOWN"

        elif atr_percent >= 4.0:

            volatility = "EXTREME"

        elif atr_percent >= 2.5:

            volatility = "HIGH"

        elif atr_percent >= 0.8:

            volatility = "NORMAL"

        else:

            volatility = "LOW"

        # -----------------------------
        # ADX warnings
        # -----------------------------

        if adx_value is not None:

            if adx_value < 15:

                warnings.append(
                    "ADX below 15: weak trend strength."
                )

            elif adx_value >= 25:

                warnings.append(
                    "ADX indicates a stronger trend."
                )

        # -----------------------------
        # Bollinger warnings
        # -----------------------------

        if bb_position is not None:

            if bb_position > 1.0:

                warnings.append(
                    "Price is above the upper Bollinger Band."
                )

            elif bb_position < 0.0:

                warnings.append(
                    "Price is below the lower Bollinger Band."
                )

        return TechnicalAnalysisResult(
            symbol=symbol,
            timeframe=timeframe,
            available=True,
            candle_count=len(cleaned),

            last_price=last_price,

            ema20=ema20,
            ema50=ema50,
            ema200=ema200,

            ema20_previous=ema20_previous,
            ema50_previous=ema50_previous,

            rsi14=rsi_value,

            macd=macd_value,
            macd_signal=macd_signal,
            macd_histogram=macd_histogram,

            adx14=adx_value,
            plus_di14=plus_di,
            minus_di14=minus_di,

            atr14=atr_value,
            atr_percent=atr_percent,

            bb_upper=bb_upper,
            bb_middle=bb_middle,
            bb_lower=bb_lower,
            bb_width_percent=bb_width,
            bb_position=bb_position,

            trend=trend,
            momentum=momentum,
            volatility=volatility,

            bullish_conditions=bullish,
            bearish_conditions=bearish,
            warnings=warnings,
        )


# ============================================================
# PUBLIC HELPER
# ============================================================

def analyze_technical(
    candles: Iterable[Any],
    symbol: str = "UNKNOWN",
    timeframe: str = "UNKNOWN",
) -> Dict[str, Any]:

    engine = TechnicalEngine()

    result = engine.analyze(
        candles=candles,
        symbol=symbol,
        timeframe=timeframe,
    )

    return result.to_dict()
