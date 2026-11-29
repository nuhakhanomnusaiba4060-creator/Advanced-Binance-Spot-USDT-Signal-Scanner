
"""
File: structure_engine.py
System: Binance Spot V4 Smart Signal Scanner
Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Detect Higher High (HH) and Higher Low (HL).
- Detect Lower High (LH) and Lower Low (LL).
- Identify swing highs and swing lows.
- Estimate support and resistance zones.
- Detect confirmed candle-close breakouts and breakdowns.
- Identify consolidation and market structure.
- Provide structural context for scoring and entry engines.
- Never generate BUY/SELL signals directly.

Dependencies:
- Python standard library only.

Input:
- Closed OHLCV candles.
- Dictionary or object-based candle data.

Test Status: NOT RUN
"""

from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass
from statistics import mean
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


LOGGER = logging.getLogger("structure_engine")


# ============================================================
# CONFIGURATION
# ============================================================

MIN_CANDLES = 60

SWING_LEFT = 3
SWING_RIGHT = 3

ATR_PERIOD = 14

# Support/resistance clustering tolerance.
ZONE_TOLERANCE_PERCENT = 0.35

# Minimum number of nearby swing points for a stronger zone.
MIN_ZONE_TOUCHES = 2

# Breakout confirmation buffer.
BREAKOUT_BUFFER_PERCENT = 0.10

# Number of recent candles used for consolidation detection.
CONSOLIDATION_PERIOD = 20

# Maximum range percentage for consolidation classification.
CONSOLIDATION_MAX_RANGE_PERCENT = 3.0


# ============================================================
# RESULT MODELS
# ============================================================

@dataclass
class SwingPoint:
    index: int
    price: float
    kind: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PriceZone:
    lower: float
    upper: float
    midpoint: float
    touches: int
    strength: str
    kind: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class StructureAnalysisResult:
    symbol: str
    timeframe: str
    available: bool
    candle_count: int

    last_price: Optional[float] = None
    atr_percent: Optional[float] = None

    structure: str = "UNKNOWN"
    swing_structure: str = "UNKNOWN"

    latest_swing_high: Optional[float] = None
    previous_swing_high: Optional[float] = None

    latest_swing_low: Optional[float] = None
    previous_swing_low: Optional[float] = None

    support: Optional[float] = None
    resistance: Optional[float] = None

    support_distance_percent: Optional[float] = None
    resistance_distance_percent: Optional[float] = None

    breakout_status: str = "UNKNOWN"
    consolidation: bool = False

    structure_score: float = 0.0

    swing_highs: Optional[List[Dict[str, Any]]] = None
    swing_lows: Optional[List[Dict[str, Any]]] = None

    support_zones: Optional[List[Dict[str, Any]]] = None
    resistance_zones: Optional[List[Dict[str, Any]]] = None

    bullish_conditions: Optional[List[str]] = None
    bearish_conditions: Optional[List[str]] = None
    warnings: Optional[List[str]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ============================================================
# DATA HELPERS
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

    if None in (open_price, high, low, close):
        return None

    if min(open_price, high, low, close) <= 0:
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
        "volume": max(0.0, volume or 0.0),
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
# ATR
# ============================================================

def _calculate_atr(
    candles: Sequence[Dict[str, float]],
    period: int = ATR_PERIOD,
) -> Optional[float]:

    if len(candles) <= period:
        return None

    ranges = []

    for index in range(1, len(candles)):

        current = candles[index]
        previous = candles[index - 1]

        true_range = max(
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

        ranges.append(true_range)

    if len(ranges) < period:
        return None

    atr = mean(ranges[:period])

    for value in ranges[period:]:

        atr = (
            atr * (period - 1)
            + value
        ) / period

    return atr


# ============================================================
# SWING DETECTION
# ============================================================

def _find_swing_highs(
    candles: Sequence[Dict[str, float]],
    left: int = SWING_LEFT,
    right: int = SWING_RIGHT,
) -> List[SwingPoint]:

    points = []

    for index in range(left, len(candles) - right):

        current_high = candles[index]["high"]

        previous_highs = [
            candles[j]["high"]
            for j in range(index - left, index)
        ]

        next_highs = [
            candles[j]["high"]
            for j in range(index + 1, index + right + 1)
        ]

        # Strictly greater than neighboring highs.
        if (
            all(current_high > value for value in previous_highs)
            and all(current_high > value for value in next_highs)
        ):

            points.append(
                SwingPoint(
                    index=index,
                    price=current_high,
                    kind="HIGH",
                )
            )

    return points


def _find_swing_lows(
    candles: Sequence[Dict[str, float]],
    left: int = SWING_LEFT,
    right: int = SWING_RIGHT,
) -> List[SwingPoint]:

    points = []

    for index in range(left, len(candles) - right):

        current_low = candles[index]["low"]

        previous_lows = [
            candles[j]["low"]
            for j in range(index - left, index)
        ]

        next_lows = [
            candles[j]["low"]
            for j in range(index + 1, index + right + 1)
        ]

        if (
            all(current_low < value for value in previous_lows)
            and all(current_low < value for value in next_lows)
        ):

            points.append(
                SwingPoint(
                    index=index,
                    price=current_low,
                    kind="LOW",
                )
            )

    return points


# ============================================================
# SUPPORT AND RESISTANCE ZONES
# ============================================================

def _cluster_zones(
    points: Sequence[SwingPoint],
    kind: str,
    tolerance_percent: float = ZONE_TOLERANCE_PERCENT,
) -> List[PriceZone]:

    if not points:
        return []

    ordered = sorted(
        points,
        key=lambda point: point.price,
    )

    clusters: List[List[SwingPoint]] = []

    for point in ordered:

        if not clusters:

            clusters.append([point])
            continue

        current_cluster = clusters[-1]

        reference_price = mean(
            item.price
            for item in current_cluster
        )

        difference_percent = (
            abs(point.price - reference_price)
            / reference_price
        ) * 100.0

        if difference_percent <= tolerance_percent:

            current_cluster.append(point)

        else:

            clusters.append([point])

    zones = []

    for cluster in clusters:

        prices = [
            point.price
            for point in cluster
        ]

        lower = min(prices)
        upper = max(prices)
        midpoint = mean(prices)

        touches = len(cluster)

        if touches >= 4:
            strength = "STRONG"

        elif touches >= MIN_ZONE_TOUCHES:
            strength = "MODERATE"

        else:
            strength = "WEAK"

        zones.append(
            PriceZone(
                lower=lower,
                upper=upper,
                midpoint=midpoint,
                touches=touches,
                strength=strength,
                kind=kind,
            )
        )

    return zones


def _nearest_support(
    zones: Sequence[PriceZone],
    price: float,
) -> Optional[PriceZone]:

    candidates = [
        zone
        for zone in zones
        if zone.midpoint < price
    ]

    if not candidates:
        return None

    return max(
        candidates,
        key=lambda zone: zone.midpoint,
    )


def _nearest_resistance(
    zones: Sequence[PriceZone],
    price: float,
) -> Optional[PriceZone]:

    candidates = [
        zone
        for zone in zones
        if zone.midpoint > price
    ]

    if not candidates:
        return None

    return min(
        candidates,
        key=lambda zone: zone.midpoint,
    )


# ============================================================
# STRUCTURE CLASSIFICATION
# ============================================================

def _classify_swing_structure(
    swing_highs: Sequence[SwingPoint],
    swing_lows: Sequence[SwingPoint],
) -> str:

    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return "UNKNOWN"

    previous_high = swing_highs[-2].price
    latest_high = swing_highs[-1].price

    previous_low = swing_lows[-2].price
    latest_low = swing_lows[-1].price

    higher_high = latest_high > previous_high
    higher_low = latest_low > previous_low

    lower_high = latest_high < previous_high
    lower_low = latest_low < previous_low

    if higher_high and higher_low:
        return "HH_HL"

    if lower_high and lower_low:
        return "LH_LL"

    if higher_high and lower_low:
        return "EXPANDING"

    if lower_high and higher_low:
        return "CONTRACTING"

    return "MIXED"


def _calculate_structure_score(
    swing_structure: str,
) -> float:

    mapping = {
        "HH_HL": 1.0,
        "LH_LL": -1.0,
        "EXPANDING": 0.0,
        "CONTRACTING": 0.0,
        "MIXED": 0.0,
        "UNKNOWN": 0.0,
    }

    return mapping.get(
        swing_structure,
        0.0,
    )


# ============================================================
# BREAKOUT AND BREAKDOWN
# ============================================================

def _detect_breakout(
    candles: Sequence[Dict[str, float]],
    resistance: Optional[PriceZone],
    support: Optional[PriceZone],
    buffer_percent: float = BREAKOUT_BUFFER_PERCENT,
) -> str:

    if len(candles) < 2:
        return "UNKNOWN"

    previous_close = candles[-2]["close"]
    latest_close = candles[-1]["close"]

    # A breakout requires a candle close beyond the
    # zone, not merely a wick touching it.
    if resistance is not None:

        threshold = (
            resistance.upper
            * (1.0 + buffer_percent / 100.0)
        )

        if (
            previous_close <= resistance.upper
            and latest_close > threshold
        ):

            return "BREAKOUT"

    if support is not None:

        threshold = (
            support.lower
            * (1.0 - buffer_percent / 100.0)
        )

        if (
            previous_close >= support.lower
            and latest_close < threshold
        ):

            return "BREAKDOWN"

    # Possible rejection around a zone.
    if resistance is not None:

        if (
            candles[-1]["high"] >= resistance.lower
            and latest_close < resistance.midpoint
        ):

            return "RESISTANCE_REJECTION"

    if support is not None:

        if (
            candles[-1]["low"] <= support.upper
            and latest_close > support.midpoint
        ):

            return "SUPPORT_REJECTION"

    return "NONE"


# ============================================================
# CONSOLIDATION DETECTION
# ============================================================

def _detect_consolidation(
    candles: Sequence[Dict[str, float]],
    period: int = CONSOLIDATION_PERIOD,
    max_range_percent: float = CONSOLIDATION_MAX_RANGE_PERCENT,
) -> bool:

    if len(candles) < period:
        return False

    recent = candles[-period:]

    highest = max(
        candle["high"]
        for candle in recent
    )

    lowest = min(
        candle["low"]
        for candle in recent
    )

    current_price = recent[-1]["close"]

    if current_price <= 0:
        return False

    range_percent = (
        (highest - lowest)
        / current_price
    ) * 100.0

    return range_percent <= max_range_percent


# ============================================================
# MAIN ENGINE
# ============================================================

class StructureEngine:
    """
    Price action and market structure analysis.

    Main method:
        analyze(candles, symbol, timeframe)

    No trade signal is generated here.
    """

    def __init__(
        self,
        min_candles: int = MIN_CANDLES,
    ):

        self.min_candles = int(min_candles)

        if self.min_candles < 30:
            raise ValueError(
                "min_candles must be at least 30."
            )

    def analyze(
        self,
        candles: Iterable[Any],
        symbol: str = "UNKNOWN",
        timeframe: str = "UNKNOWN",
    ) -> StructureAnalysisResult:

        symbol = str(symbol).upper().strip()
        timeframe = str(timeframe).lower().strip()

        try:

            cleaned = _clean_candles(candles)

        except Exception:

            LOGGER.exception(
                "Candle parsing failed for %s %s",
                symbol,
                timeframe,
            )

            return StructureAnalysisResult(
                symbol=symbol,
                timeframe=timeframe,
                available=False,
                candle_count=0,
                warnings=["Candle parsing failed."],
            )

        if len(cleaned) < self.min_candles:

            return StructureAnalysisResult(
                symbol=symbol,
                timeframe=timeframe,
                available=False,
                candle_count=len(cleaned),
                warnings=[
                    f"Insufficient candles: "
                    f"{len(cleaned)}/{self.min_candles}"
                ],
            )

        last_price = cleaned[-1]["close"]

        # -----------------------------
        # ATR
        # -----------------------------

        atr_value = _calculate_atr(cleaned)

        atr_percent = (
            (atr_value / last_price) * 100.0
            if atr_value is not None and last_price > 0
            else None
        )

        # -----------------------------
        # Swing points
        # -----------------------------

        swing_highs = _find_swing_highs(cleaned)
        swing_lows = _find_swing_lows(cleaned)

        # Only confirmed swing points are included.
        # The right-side candles must already exist.
        swing_structure = _classify_swing_structure(
            swing_highs,
            swing_lows,
        )

        # -----------------------------
        # Zones
        # -----------------------------

        resistance_zones = _cluster_zones(
            swing_highs,
            "RESISTANCE",
        )

        support_zones = _cluster_zones(
            swing_lows,
            "SUPPORT",
        )

        nearest_support = _nearest_support(
            support_zones,
            last_price,
        )

        nearest_resistance = _nearest_resistance(
            resistance_zones,
            last_price,
        )

        support_price = (
            nearest_support.midpoint
            if nearest_support is not None
            else None
        )

        resistance_price = (
            nearest_resistance.midpoint
            if nearest_resistance is not None
            else None
        )

        support_distance = (
            (
                (last_price - support_price)
                / last_price
            ) * 100.0
            if support_price is not None
            else None
        )

        resistance_distance = (
            (
                (resistance_price - last_price)
                / last_price
            ) * 100.0
            if resistance_price is not None
            else None
        )

        # -----------------------------
        # Breakout
        # -----------------------------

        breakout_status = _detect_breakout(
            cleaned,
            nearest_resistance,
            nearest_support,
        )

        # -----------------------------
        # Consolidation
        # -----------------------------

        consolidation = _detect_consolidation(
            cleaned
        )

        # -----------------------------
        # Structure classification
        # -----------------------------

        if swing_structure == "HH_HL":

            structure = "BULLISH"

        elif swing_structure == "LH_LL":

            structure = "BEARISH"

        elif swing_structure in (
            "EXPANDING",
            "CONTRACTING",
            "MIXED",
        ):

            structure = "MIXED"

        else:

            structure = "UNKNOWN"

        if consolidation:

            structure = (
                "CONSOLIDATION"
                if structure == "UNKNOWN"
                else structure
            )

        # -----------------------------
        # Conditions and warnings
        # -----------------------------

        bullish_conditions = []
        bearish_conditions = []
        warnings = []

        if swing_structure == "HH_HL":

            bullish_conditions.append(
                "Higher High and Higher Low structure."
            )

        elif swing_structure == "LH_LL":

            bearish_conditions.append(
                "Lower High and Lower Low structure."
            )

        if breakout_status == "BREAKOUT":

            bullish_conditions.append(
                "Confirmed candle-close resistance breakout."
            )

        elif breakout_status == "BREAKDOWN":

            bearish_conditions.append(
                "Confirmed candle-close support breakdown."
            )

        elif breakout_status == "RESISTANCE_REJECTION":

            bearish_conditions.append(
                "Price rejected near resistance."
            )

        elif breakout_status == "SUPPORT_REJECTION":

            bullish_conditions.append(
                "Price rejected near support."
            )

        if consolidation:

            warnings.append(
                "Price is moving inside a relatively narrow range."
            )

        if nearest_support is None:

            warnings.append(
                "No confirmed support zone below current price."
            )

        if nearest_resistance is None:

            warnings.append(
                "No confirmed resistance zone above current price."
            )

        if (
            nearest_support is not None
            and support_distance is not None
            and support_distance <= 0
        ):

            warnings.append(
                "Support distance is invalid or price is at support."
            )

        if (
            nearest_resistance is not None
            and resistance_distance is not None
            and resistance_distance <= 0
        ):

            warnings.append(
                "Resistance distance is invalid or price is at resistance."
            )

        if (
            len(swing_highs) < 2
            or len(swing_lows) < 2
        ):

            warnings.append(
                "Not enough confirmed swing points for reliable structure."
            )

        # -----------------------------
        # Score
        # -----------------------------

        structure_score = _calculate_structure_score(
            swing_structure
        )

        if breakout_status == "BREAKOUT":

            structure_score = min(
                1.0,
                structure_score + 0.35,
            )

        elif breakout_status == "BREAKDOWN":

            structure_score = max(
                -1.0,
                structure_score - 0.35,
            )

        elif breakout_status == "RESISTANCE_REJECTION":

            structure_score = max(
                -1.0,
                structure_score - 0.20,
            )

        elif breakout_status == "SUPPORT_REJECTION":

            structure_score = min(
                1.0,
                structure_score + 0.20,
            )

        return StructureAnalysisResult(
            symbol=symbol,
            timeframe=timeframe,
            available=True,
            candle_count=len(cleaned),

            last_price=last_price,
            atr_percent=atr_percent,

            structure=structure,
            swing_structure=swing_structure,

            latest_swing_high=(
                swing_highs[-1].price
                if swing_highs
                else None
            ),

            previous_swing_high=(
                swing_highs[-2].price
                if len(swing_highs) >= 2
                else None
            ),

            latest_swing_low=(
                swing_lows[-1].price
                if swing_lows
                else None
            ),

            previous_swing_low=(
                swing_lows[-2].price
                if len(swing_lows) >= 2
                else None
            ),

            support=support_price,
            resistance=resistance_price,

            support_distance_percent=support_distance,
            resistance_distance_percent=resistance_distance,

            breakout_status=breakout_status,
            consolidation=consolidation,

            structure_score=round(
                structure_score,
                4,
            ),

            swing_highs=[
                point.to_dict()
                for point in swing_highs[-10:]
            ],

            swing_lows=[
                point.to_dict()
                for point in swing_lows[-10:]
            ],

            support_zones=[
                zone.to_dict()
                for zone in support_zones
            ],

            resistance_zones=[
                zone.to_dict()
                for zone in resistance_zones
            ],

            bullish_conditions=bullish_conditions,
            bearish_conditions=bearish_conditions,
            warnings=warnings,
        )


# ============================================================
# PUBLIC HELPER
# ============================================================

def analyze_market_structure(
    candles: Iterable[Any],
    symbol: str = "UNKNOWN",
    timeframe: str = "UNKNOWN",
) -> Dict[str, Any]:

    engine = StructureEngine()

    result = engine.analyze(
        candles=candles,
        symbol=symbol,
        timeframe=timeframe,
    )

    return result.to_dict()
