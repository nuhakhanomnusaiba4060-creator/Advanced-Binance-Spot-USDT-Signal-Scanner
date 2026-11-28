
"""
File: utils.py
Project: Binance Spot USDT Smart Signal Scanner V4
Version: 4.0.0
Python: 3.11+

Shared utility functions.

Scope:
- Binance Spot USDT
- Decimal-safe calculations
- Price and quantity precision
- Time conversion
- Safe numeric validation
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from decimal import (
    Decimal,
    InvalidOperation,
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_UP,
)
from typing import Any, Optional


# ============================================================
# CONSTANTS
# ============================================================

QUOTE_ASSET = "USDT"

SUPPORTED_INTERVALS = {
    "1m", "3m", "5m", "15m", "30m",
    "1h", "2h", "4h", "6h", "8h",
    "12h", "1d", "3d", "1w", "1M",
}

SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{2,30}$")


# ============================================================
# NUMERIC CONVERSION
# ============================================================

def to_decimal(
    value: Any,
    name: str = "value",
) -> Decimal:
    """
    Convert a value to a finite Decimal safely.

    Floats are converted through str() to avoid importing
    their binary floating-point representation.
    """

    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be a valid number.")

    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"Invalid numeric value for {name}.")

    if not result.is_finite():
        raise ValueError(f"{name} must be finite.")

    return result


def safe_float(
    value: Any,
    default: Optional[float] = None,
) -> Optional[float]:
    """Convert a value to finite float without crashing."""

    try:
        result = float(value)

        if not math.isfinite(result):
            return default

        return result

    except (TypeError, ValueError, OverflowError):
        return default


def safe_int(
    value: Any,
    default: Optional[int] = None,
) -> Optional[int]:
    """Convert a value to integer safely."""

    try:
        if isinstance(value, bool):
            return default

        result = int(value)
        return result

    except (TypeError, ValueError, OverflowError):
        return default


def is_positive_number(value: Any) -> bool:
    """Return True when value is finite and greater than zero."""

    try:
        return to_decimal(value) > 0
    except ValueError:
        return False


# ============================================================
# SYMBOL VALIDATION
# ============================================================

def normalize_symbol(symbol: str) -> str:
    """Normalize a trading symbol."""

    if not isinstance(symbol, str):
        raise ValueError("Symbol must be a string.")

    normalized = symbol.strip().upper()

    if not normalized or not SYMBOL_PATTERN.fullmatch(normalized):
        raise ValueError("Invalid trading symbol.")

    return normalized


def is_valid_spot_usdt_symbol(symbol: str) -> bool:
    """Check basic USDT symbol format.

    Actual Spot trading permission must be verified using
    Binance exchangeInfo, not this function alone.
    """

    try:
        normalized = normalize_symbol(symbol)

        if not normalized.endswith(QUOTE_ASSET):
            return False

        base_asset = normalized[:-len(QUOTE_ASSET)]

        if not base_asset:
            return False

        return True

    except ValueError:
        return False


# ============================================================
# DECIMAL PRECISION
# ============================================================

def round_to_step(
    value: Any,
    step_size: Any,
    rounding: str = "DOWN",
) -> Decimal:
    """
    Round a value to a valid step-size multiple.

    Supported rounding:
    DOWN, FLOOR, CEILING, HALF_UP
    """

    number = to_decimal(value)
    step = to_decimal(step_size, "step_size")

    if step <= 0:
        raise ValueError("Step size must be positive.")

    rounding_modes = {
        "DOWN": ROUND_DOWN,
        "FLOOR": ROUND_FLOOR,
        "CEILING": ROUND_CEILING,
        "HALF_UP": ROUND_HALF_UP,
    }

    mode = rounding_modes.get(rounding.upper())

    if mode is None:
        raise ValueError("Unsupported rounding mode.")

    units = (number / step).to_integral_value(
        rounding=mode
    )

    return units * step


def floor_to_step(
    value: Any,
    step_size: Any,
) -> Decimal:
    """Round downward to a valid step-size multiple."""

    return round_to_step(value, step_size, "FLOOR")


def ceil_to_step(
    value: Any,
    step_size: Any,
) -> Decimal:
    """Round upward to a valid step-size multiple."""

    return round_to_step(value, step_size, "CEILING")


def decimal_places(value: Any) -> int:
    """Return the number of decimal places in a value."""

    number = to_decimal(value).normalize()

    return max(0, -number.as_tuple().exponent)


def format_decimal(value: Any) -> str:
    """Return a non-scientific decimal string."""

    number = to_decimal(value)

    return format(number, "f")


# ============================================================
# BINANCE PRICE AND QUANTITY FILTERS
# ============================================================

def extract_symbol_filters(
    exchange_symbol_info: dict,
) -> dict[str, Any]:
    """
    Extract relevant Binance exchangeInfo filters.

    The supplied data must be the symbol object from
    Binance /api/v3/exchangeInfo.
    """

    if not isinstance(exchange_symbol_info, dict):
        raise ValueError("Symbol information must be a dictionary.")

    filters = exchange_symbol_info.get("filters", [])

    if not isinstance(filters, list):
        raise ValueError("Invalid Binance filter data.")

    result: dict[str, Any] = {}

    for item in filters:
        if not isinstance(item, dict):
            continue

        filter_type = item.get("filterType")

        if filter_type:
            result[filter_type] = item.copy()

    price_filter = result.get("PRICE_FILTER", {})
    lot_filter = result.get("LOT_SIZE", {})
    market_lot_filter = result.get("MARKET_LOT_SIZE", {})
    notional_filter = (
        result.get("NOTIONAL")
        or result.get("MIN_NOTIONAL")
        or {}
    )

    return {
        "tick_size": price_filter.get("tickSize"),
        "min_price": price_filter.get("minPrice"),
        "max_price": price_filter.get("maxPrice"),

        "step_size": lot_filter.get("stepSize"),
        "min_qty": lot_filter.get("minQty"),
        "max_qty": lot_filter.get("maxQty"),

        "market_step_size": market_lot_filter.get("stepSize"),
        "market_min_qty": market_lot_filter.get("minQty"),
        "market_max_qty": market_lot_filter.get("maxQty"),

        "min_notional": (
            notional_filter.get("minNotional")
        ),

        "raw_filters": result,
    }


def normalize_price(
    price: Any,
    tick_size: Any,
    rounding: str = "DOWN",
) -> Decimal:
    """Normalize price to Binance tick-size increments."""

    normalized = round_to_step(
        price,
        tick_size,
        rounding,
    )

    if normalized <= 0:
        raise ValueError("Normalized price must be positive.")

    return normalized


def normalize_quantity(
    quantity: Any,
    step_size: Any,
) -> Decimal:
    """Normalize quantity downward to step-size increments."""

    normalized = floor_to_step(
        quantity,
        step_size,
    )

    if normalized <= 0:
        raise ValueError("Normalized quantity must be positive.")

    return normalized


def validate_minimum_notional(
    price: Any,
    quantity: Any,
    minimum_notional: Any,
) -> bool:
    """Check whether price multiplied by quantity meets minimum."""

    p = to_decimal(price, "price")
    q = to_decimal(quantity, "quantity")
    minimum = to_decimal(
        minimum_notional,
        "minimum_notional",
    )

    if p <= 0 or q <= 0 or minimum < 0:
        return False

    return (p * q) >= minimum


# ============================================================
# PERCENTAGE AND PRICE CALCULATIONS
# ============================================================

def percentage_change(
    old_value: Any,
    new_value: Any,
) -> Decimal:
    """Calculate percentage change from old to new value."""

    old = to_decimal(old_value, "old_value")
    new = to_decimal(new_value, "new_value")

    if old == 0:
        raise ValueError("Old value cannot be zero.")

    return ((new - old) / old) * Decimal("100")


def price_from_percentage(
    price: Any,
    percentage: Any,
) -> Decimal:
    """Calculate a price after a percentage increase/decrease."""

    p = to_decimal(price, "price")
    pct = to_decimal(percentage, "percentage")

    if p <= 0:
        raise ValueError("Price must be positive.")

    return p * (Decimal("1") + pct / Decimal("100"))


def calculate_spread_percent(
    bid: Any,
    ask: Any,
) -> Decimal:
    """Calculate bid-ask spread as percentage of midpoint."""

    bid_value = to_decimal(bid, "bid")
    ask_value = to_decimal(ask, "ask")

    if bid_value <= 0 or ask_value <= 0:
        raise ValueError("Bid and ask must be positive.")

    if ask_value < bid_value:
        raise ValueError("Ask cannot be below bid.")

    midpoint = (bid_value + ask_value) / Decimal("2")

    return (
        (ask_value - bid_value)
        / midpoint
        * Decimal("100")
    )


# ============================================================
# TIME UTILITIES
# ============================================================

def utc_datetime(
    timestamp_ms: int | float,
) -> datetime:
    """Convert Unix milliseconds to timezone-aware UTC datetime."""

    if isinstance(timestamp_ms, bool):
        raise ValueError("Invalid timestamp.")

    try:
        return datetime.fromtimestamp(
            float(timestamp_ms) / 1000,
            tz=timezone.utc,
        )

    except (ValueError, TypeError, OverflowError, OSError):
        raise ValueError("Invalid Unix millisecond timestamp.")


def utc_timestamp_ms(
    value: Optional[datetime] = None,
) -> int:
    """Convert datetime to Unix milliseconds."""

    current = value or datetime.now(timezone.utc)

    if current.tzinfo is None:
        raise ValueError("Datetime must be timezone-aware.")

    return int(current.timestamp() * 1000)


def interval_to_seconds(interval: str) -> int:
    """Convert supported Binance interval to seconds."""

    if interval not in SUPPORTED_INTERVALS:
        raise ValueError(f"Unsupported interval: {interval}")

    unit = interval[-1]
    amount = int(interval[:-1])

    multipliers = {
        "m": 60,
        "h": 3600,
        "d": 86400,
        "w": 604800,
    }

    if unit == "M":
        raise ValueError(
            "Calendar month intervals require calendar-aware handling."
        )

    return amount * multipliers[unit]


def is_candle_closed(
    close_time_ms: int,
    current_time_ms: Optional[int] = None,
) -> bool:
    """Check whether a candle close timestamp has passed."""

    current = (
        current_time_ms
        if current_time_ms is not None
        else utc_timestamp_ms()
    )

    return int(close_time_ms) < int(current)


# ============================================================
# GENERAL HELPERS
# ============================================================

def clamp(
    value: Any,
    minimum: Any,
    maximum: Any,
) -> Decimal:
    """Keep a numeric value inside a specified range."""

    number = to_decimal(value)
    low = to_decimal(minimum)
    high = to_decimal(maximum)

    if low > high:
        raise ValueError("Minimum cannot exceed maximum.")

    return max(low, min(number, high))


def unique_preserving_order(
    values: list[Any],
) -> list[Any]:
    """Remove duplicates while preserving original order."""

    result = []
    seen = set()

    for value in values:
        try:
            if value not in seen:
                seen.add(value)
                result.append(value)
        except TypeError:
            if value not in result:
                result.append(value)

    return result


def safe_get(
    data: Any,
    key: Any,
    default: Any = None,
) -> Any:
    """Safely retrieve a dictionary value."""

    if not isinstance(data, dict):
        return default

    return data.get(key, default)


if __name__ == "__main__":
    print("V4 utility self-test")

    print(
        "Price:",
        normalize_price("0.30449", "0.0001"),
    )

    print(
        "Quantity:",
        normalize_quantity("123.4567", "0.01"),
    )

    print(
        "Spread:",
        calculate_spread_percent("100", "100.2"),
    )

    print(
        "Symbol valid:",
        is_valid_spot_usdt_symbol("BTCUSDT"),
    )

    print(
        "Interval:",
        interval_to_seconds("15m"),
    )

    print("Utility self-test completed.")
