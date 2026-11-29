
"""
File: volume_engine.py
System: Binance Spot V4 Smart Signal Scanner
Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Calculate Relative Volume (RVOL).
- Calculate volume moving averages.
- Detect volume expansion and contraction.
- Estimate candle-based buying and selling pressure.
- Detect volume-supported price momentum.
- Detect potential volume breakout confirmation.
- Provide volume quality score for scoring_engine.py.
- Never generate BUY/SELL signals directly.

Important:
- Binance Spot OHLCV candle volume is used.
- Buy/sell pressure is an approximation based on candle
  close location, not actual exchange aggressor trade data.
- Only closed candles should be supplied.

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


LOGGER = logging.getLogger("volume_engine")


# ============================================================
# CONFIGURATION
# ============================================================

VOLUME_MA_PERIOD = 20
RVOL_BASE_PERIOD = 20

SHORT_VOLUME_PERIOD = 5
LONG_VOLUME_PERIOD = 20

MIN_CANDLES = 30

RVOL_LOW = 0.70
RVOL_NORMAL = 1.00
RVOL_STRONG = 1.50
RVOL_EXTREME = 3.00

VOLUME_EXPANSION_THRESHOLD = 1.20
VOLUME_CONTRACTION_THRESHOLD = 0.75

# Minimum close-location value for strong directional pressure.
PRESSURE_THRESHOLD = 0.65

# Volume score range.
MAX_VOLUME_SCORE = 100.0


# ============================================================
# RESULT MODEL
# ============================================================

@dataclass
class VolumeAnalysisResult:
    symbol: str
    timeframe: str
    available: bool
    candle_count: int

    current_volume: Optional[float] = None
    previous_volume: Optional[float] = None

    volume_ma5: Optional[float] = None
    volume_ma20: Optional[float] = None

    rvol: Optional[float] = None

    volume_change_percent: Optional[float] = None

    volume_state: str = "UNKNOWN"
    volume_trend: str = "UNKNOWN"

    buying_pressure_percent: Optional[float] = None
    selling_pressure_percent: Optional[float] = None

    bullish_volume: bool = False
    bearish_volume: bool = False

    volume_expansion: bool = False
    volume_contraction: bool = False

    volume_breakout_confirmation: bool = False
    volume_breakdown_confirmation: bool = False

    volume_score: float = 0.0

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

    high = _finite(
        _get(candle, "high", "high_price")
    )

    low = _finite(
        _get(candle, "low", "low_price")
    )

    close = _finite(
        _get(candle, "close", "close_price")
    )

    volume = _finite(
        _get(candle, "volume", "base_volume")
    )

    quote_volume = _finite(
        _get(
            candle,
            "quote_volume",
            "quote_asset_volume",
        )
    )

    if None in (
        open_price,
        high,
        low,
        close,
        volume,
    ):
        return None

    if min(open_price, high, low, close) <= 0:
        return None

    if volume < 0:
        return None

    if high < low:
        return None

    if high < max(open_price, close):
        return None

    if low > min(open_price, close):
        return None

    return {
        "open": open_price,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
        "quote_volume": (
            quote_volume
            if quote_volume is not None
            and quote_volume >= 0
            else 0.0
        ),
    }


def _clean_candles(
    candles: Iterable[Any],
) -> List[Dict[str, float]]:

    result = []

    for candle in candles:

        parsed = _parse_candle(candle)

        if parsed is not None:
            result.append(parsed)

    return result


# ============================================================
# MOVING AVERAGES
# ============================================================

def _sma(
    values: Sequence[float],
    period: int,
) -> Optional[float]:

    if period <= 0 or len(values) < period:
        return None

    return mean(values[-period:])


# ============================================================
# RELATIVE VOLUME
# ============================================================

def _calculate_rvol(
    volumes: Sequence[float],
    period: int = RVOL_BASE_PERIOD,
) -> Optional[float]:

    """
    Compare latest candle volume with the average of the
    preceding candles.

    The current candle is excluded from the baseline.
    """

    if len(volumes) < period + 1:
        return None

    baseline = mean(
        volumes[-(period + 1):-1]
    )

    if baseline <= 0:
        return None

    return volumes[-1] / baseline


# ============================================================
# VOLUME PRESSURE ESTIMATION
# ============================================================

def _estimate_pressure(
    candle: Dict[str, float],
) -> tuple[float, float]:

    """
    Estimate candle buying/selling pressure using the close
    position inside the high-low range.

    This is NOT actual buy/sell trade-flow data.

    Close near high:
        higher buying pressure estimate.

    Close near low:
        higher selling pressure estimate.
    """

    high = candle["high"]
    low = candle["low"]
    close = candle["close"]

    candle_range = high - low

    if candle_range <= 0:

        # A zero-range candle has no directional information.
        return 50.0, 50.0

    close_location = (
        (close - low)
        / candle_range
    )

    close_location = max(
        0.0,
        min(1.0, close_location),
    )

    buying_pressure = close_location * 100.0

    selling_pressure = (
        100.0 - buying_pressure
    )

    return (
        buying_pressure,
        selling_pressure,
    )


# ============================================================
# VOLUME MOMENTUM
# ============================================================

def _volume_trend(
    volumes: Sequence[float],
) -> str:

    if len(volumes) < LONG_VOLUME_PERIOD:
        return "UNKNOWN"

    short_average = mean(
        volumes[-SHORT_VOLUME_PERIOD:]
    )

    long_average = mean(
        volumes[-LONG_VOLUME_PERIOD:]
    )

    if long_average <= 0:
        return "UNKNOWN"

    ratio = short_average / long_average

    if ratio >= 1.20:
        return "RISING"

    if ratio <= 0.80:
        return "FALLING"

    return "STABLE"


# ============================================================
# VOLUME STATE
# ============================================================

def _classify_volume_state(
    rvol: Optional[float],
) -> str:

    if rvol is None:
        return "UNKNOWN"

    if rvol >= RVOL_EXTREME:
        return "EXTREME"

    if rvol >= RVOL_STRONG:
        return "STRONG"

    if rvol >= RVOL_NORMAL:
        return "NORMAL"

    if rvol >= RVOL_LOW:
        return "LOW"

    return "VERY_LOW"


# ============================================================
# MAIN ENGINE
# ============================================================

class VolumeEngine:
    """
    Volume and momentum analysis.

    Main method:
        analyze(candles, symbol, timeframe)

    No trading signal is generated directly.
    """

    def __init__(
        self,
        min_candles: int = MIN_CANDLES,
    ):

        self.min_candles = int(min_candles)

        if self.min_candles < MIN_CANDLES:
            raise ValueError(
                f"min_candles must be at least {MIN_CANDLES}."
            )

    def analyze(
        self,
        candles: Iterable[Any],
        symbol: str = "UNKNOWN",
        timeframe: str = "UNKNOWN",
        price_change_percent: Optional[float] = None,
    ) -> VolumeAnalysisResult:

        symbol = str(symbol).upper().strip()
        timeframe = str(timeframe).lower().strip()

        try:

            cleaned = _clean_candles(candles)

        except Exception:

            LOGGER.exception(
                "Volume candle parsing failed for %s %s",
                symbol,
                timeframe,
            )

            return VolumeAnalysisResult(
                symbol=symbol,
                timeframe=timeframe,
                available=False,
                candle_count=0,
                warnings=["Candle parsing failed."],
            )

        if len(cleaned) < self.min_candles:

            return VolumeAnalysisResult(
                symbol=symbol,
                timeframe=timeframe,
                available=False,
                candle_count=len(cleaned),
                warnings=[
                    f"Insufficient candles: "
                    f"{len(cleaned)}/{self.min_candles}"
                ],
            )

        volumes = [
            candle["volume"]
            for candle in cleaned
        ]

        current = cleaned[-1]
        previous = cleaned[-2]

        current_volume = current["volume"]
        previous_volume = previous["volume"]

        # -----------------------------
        # Volume moving averages
        # -----------------------------

        volume_ma5 = _sma(
            volumes,
            SHORT_VOLUME_PERIOD,
        )

        volume_ma20 = _sma(
            volumes,
            VOLUME_MA_PERIOD,
        )

        # -----------------------------
        # Relative volume
        # -----------------------------

        rvol = _calculate_rvol(
            volumes,
            RVOL_BASE_PERIOD,
        )

        volume_state = _classify_volume_state(
            rvol
        )

        # -----------------------------
        # Volume change
        # -----------------------------

        if previous_volume > 0:

            volume_change = (
                (
                    current_volume
                    - previous_volume
                )
                / previous_volume
            ) * 100.0

        else:

            volume_change = None

        # -----------------------------
        # Volume trend
        # -----------------------------

        trend = _volume_trend(
            volumes
        )

        # -----------------------------
        # Pressure estimation
        # -----------------------------

        buying_pressure, selling_pressure = (
            _estimate_pressure(current)
        )

        bullish_conditions = []
        bearish_conditions = []
        warnings = []

        # -----------------------------
        # Volume expansion/contraction
        # -----------------------------

        volume_expansion = (
            rvol is not None
            and rvol >= VOLUME_EXPANSION_THRESHOLD
        )

        volume_contraction = (
            rvol is not None
            and rvol <= VOLUME_CONTRACTION_THRESHOLD
        )

        if volume_expansion:

            bullish_conditions.append(
                "Trading volume expanded above its baseline."
            )

        if volume_contraction:

            warnings.append(
                "Trading volume is below its normal baseline."
            )

        if trend == "RISING":

            bullish_conditions.append(
                "Short-term average volume is rising."
            )

        elif trend == "FALLING":

            warnings.append(
                "Short-term average volume is falling."
            )

        # -----------------------------
        # Directional volume context
        # -----------------------------

        if (
            buying_pressure >= PRESSURE_THRESHOLD * 100
            and volume_expansion
        ):

            bullish_conditions.append(
                "High volume candle closed near its high."
            )

        elif (
            selling_pressure >= PRESSURE_THRESHOLD * 100
            and volume_expansion
        ):

            bearish_conditions.append(
                "High volume candle closed near its low."
            )

        # -----------------------------
        # Price/volume confirmation
        # -----------------------------

        price_change = _finite(
            price_change_percent
        )

        bullish_volume = False
        bearish_volume = False

        if price_change is not None and rvol is not None:

            if (
                price_change > 0
                and rvol >= VOLUME_EXPANSION_THRESHOLD
                and buying_pressure >= 50.0
            ):

                bullish_volume = True

                bullish_conditions.append(
                    "Positive price movement supported by higher volume."
                )

            elif (
                price_change < 0
                and rvol >= VOLUME_EXPANSION_THRESHOLD
                and selling_pressure >= 50.0
            ):

                bearish_volume = True

                bearish_conditions.append(
                    "Negative price movement supported by higher volume."
                )

        # -----------------------------
        # Potential breakout confirmation
        # -----------------------------

        volume_breakout_confirmation = (
            price_change is not None
            and price_change > 0
            and rvol is not None
            and rvol >= RVOL_STRONG
            and buying_pressure >= 60.0
        )

        volume_breakdown_confirmation = (
            price_change is not None
            and price_change < 0
            and rvol is not None
            and rvol >= RVOL_STRONG
            and selling_pressure >= 60.0
        )

        # -----------------------------
        # Warnings
        # -----------------------------

        if rvol is None:

            warnings.append(
                "Relative volume could not be calculated."
            )

        elif rvol >= RVOL_EXTREME:

            warnings.append(
                "Extreme volume: possible news-driven volatility."
            )

        elif rvol < RVOL_LOW:

            warnings.append(
                "Very low relative volume."
            )

        if current_volume == 0:

            warnings.append(
                "Latest candle has zero volume."
            )

        if (
            price_change is not None
            and rvol is not None
            and price_change > 0
            and rvol < RVOL_NORMAL
        ):

            warnings.append(
                "Price rose without strong volume confirmation."
            )

        if (
            price_change is not None
            and rvol is not None
            and price_change < 0
            and rvol < RVOL_NORMAL
        ):

            warnings.append(
                "Price fell without strong volume confirmation."
            )

        # -----------------------------
        # Volume score: 0 to 100
        # -----------------------------

        score = 50.0

        if rvol is not None:

            if rvol >= RVOL_EXTREME:

                score += 15.0

            elif rvol >= RVOL_STRONG:

                score += 25.0

            elif rvol >= RVOL_NORMAL:

                score += 15.0

            elif rvol >= RVOL_LOW:

                score -= 5.0

            else:

                score -= 15.0

        if trend == "RISING":
            score += 10.0

        elif trend == "FALLING":
            score -= 10.0

        if bullish_volume:
            score += 10.0

        if bearish_volume:
            score -= 10.0

        if volume_breakout_confirmation:
            score += 10.0

        if volume_breakdown_confirmation:
            score -= 10.0

        score = max(
            0.0,
            min(MAX_VOLUME_SCORE, score),
        )

        return VolumeAnalysisResult(
            symbol=symbol,
            timeframe=timeframe,
            available=True,
            candle_count=len(cleaned),

            current_volume=current_volume,
            previous_volume=previous_volume,

            volume_ma5=volume_ma5,
            volume_ma20=volume_ma20,

            rvol=rvol,

            volume_change_percent=volume_change,

            volume_state=volume_state,
            volume_trend=trend,

            buying_pressure_percent=buying_pressure,
            selling_pressure_percent=selling_pressure,

            bullish_volume=bullish_volume,
            bearish_volume=bearish_volume,

            volume_expansion=volume_expansion,
            volume_contraction=volume_contraction,

            volume_breakout_confirmation=(
                volume_breakout_confirmation
            ),

            volume_breakdown_confirmation=(
                volume_breakdown_confirmation
            ),

            volume_score=round(score, 2),

            bullish_conditions=bullish_conditions,
            bearish_conditions=bearish_conditions,
            warnings=warnings,
        )


# ============================================================
# PUBLIC HELPER
# ============================================================

def analyze_volume(
    candles: Iterable[Any],
    symbol: str = "UNKNOWN",
    timeframe: str = "UNKNOWN",
    price_change_percent: Optional[float] = None,
) -> Dict[str, Any]:

    engine = VolumeEngine()

    result = engine.analyze(
        candles=candles,
        symbol=symbol,
        timeframe=timeframe,
        price_change_percent=price_change_percent,
    )

    return result.to_dict()
