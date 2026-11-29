
"""
File: data_validator.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Validate market snapshots.
- Validate OHLCV candles.
- Detect duplicate and out-of-order candles.
- Detect incomplete and stale market data.
- Validate order-book integrity.
- Reject invalid data before technical analysis.

Dependencies:
- models.py
- utils.py
- logger.py

Test Status: NOT RUN
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from logger import get_logger
from models import Candle, MarketSnapshot, OrderBookSnapshot
from utils import interval_to_seconds, normalize_symbol


logger = get_logger(__name__)


class DataValidationError(Exception):
    """Raised when market data fails mandatory validation."""


@dataclass
class ValidationReport:
    """Structured result of a data validation operation."""

    valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "metrics": dict(self.metrics),
        }


class DataValidator:
    """
    Validation layer for Binance Spot market data.

    Important:
    - Validation does not modify the original data.
    - Warnings do not automatically invalidate data.
    - Mandatory validation errors make valid=False.
    - No missing value is silently replaced with invented data.
    """

    def __init__(
        self,
        maximum_candle_gap: int = 2,
        maximum_candle_price_change_percent: float = 80.0,
        maximum_stale_market_seconds: int = 180,
        maximum_stale_orderbook_seconds: int = 30,
        minimum_candles: int = 50,
        maximum_future_timestamp_seconds: int = 10,
    ) -> None:

        if maximum_candle_gap < 1:
            raise ValueError("maximum_candle_gap must be positive")

        if maximum_candle_price_change_percent <= 0:
            raise ValueError(
                "maximum_candle_price_change_percent must be positive"
            )

        if maximum_stale_market_seconds <= 0:
            raise ValueError(
                "maximum_stale_market_seconds must be positive"
            )

        if maximum_stale_orderbook_seconds <= 0:
            raise ValueError(
                "maximum_stale_orderbook_seconds must be positive"
            )

        if minimum_candles < 1:
            raise ValueError("minimum_candles must be positive")

        if maximum_future_timestamp_seconds < 0:
            raise ValueError(
                "maximum_future_timestamp_seconds cannot be negative"
            )

        self.maximum_candle_gap = maximum_candle_gap
        self.maximum_candle_price_change_percent = (
            maximum_candle_price_change_percent
        )
        self.maximum_stale_market_seconds = (
            maximum_stale_market_seconds
        )
        self.maximum_stale_orderbook_seconds = (
            maximum_stale_orderbook_seconds
        )
        self.minimum_candles = minimum_candles
        self.maximum_future_timestamp_seconds = (
            maximum_future_timestamp_seconds
        )

    # ---------------------------------------------------------
    # Common helpers
    # ---------------------------------------------------------

    @staticmethod
    def _finite_number(value: Any) -> bool:
        if isinstance(value, bool):
            return False

        try:
            return math.isfinite(float(value))
        except (TypeError, ValueError, OverflowError):
            return False

    @staticmethod
    def _timestamp_ms(value: Any) -> Optional[int]:
        try:
            timestamp = int(value)
        except (TypeError, ValueError, OverflowError):
            return None

        if timestamp <= 0:
            return None

        return timestamp

    @staticmethod
    def _symbol(value: Any) -> Optional[str]:
        if not isinstance(value, str) or not value.strip():
            return None

        try:
            return normalize_symbol(value)
        except Exception:
            return None

    @staticmethod
    def _report(
        errors: List[str],
        warnings: List[str],
        metrics: Dict[str, Any],
    ) -> ValidationReport:

        return ValidationReport(
            valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            metrics=metrics,
        )

    # ---------------------------------------------------------
    # Market snapshot validation
    # ---------------------------------------------------------

    def validate_market_snapshot(
        self,
        snapshot: MarketSnapshot,
        now_ms: Optional[int] = None,
    ) -> ValidationReport:

        errors: List[str] = []
        warnings: List[str] = []
        metrics: Dict[str, Any] = {}

        if not isinstance(snapshot, MarketSnapshot):
            return self._report(
                ["Input is not a MarketSnapshot"],
                warnings,
                metrics,
            )

        symbol = self._symbol(
            getattr(snapshot, "symbol", None)
        )

        if symbol is None:
            errors.append("Invalid market snapshot symbol")
        elif not symbol.endswith("USDT"):
            errors.append("Only USDT Spot pairs are allowed")

        numeric_fields = (
            "last_price",
            "price_change_percent",
            "quote_volume",
            "base_volume",
            "high_price",
            "low_price",
        )

        for name in numeric_fields:
            value = getattr(snapshot, name, None)

            if not self._finite_number(value):
                errors.append(
                    f"Missing or invalid {name}"
                )

        if errors:
            return self._report(errors, warnings, metrics)

        last_price = float(snapshot.last_price)
        high_price = float(snapshot.high_price)
        low_price = float(snapshot.low_price)
        quote_volume = float(snapshot.quote_volume)
        base_volume = float(snapshot.base_volume)

        if min(last_price, high_price, low_price) <= 0:
            errors.append("Market prices must be positive")

        if high_price < low_price:
            errors.append("24-hour high is below 24-hour low")

        if last_price > high_price or last_price < low_price:
            errors.append(
                "Last price is outside the reported 24-hour range"
            )

        if quote_volume < 0 or base_volume < 0:
            errors.append("Market volume cannot be negative")

        bid_price = getattr(snapshot, "bid_price", None)
        ask_price = getattr(snapshot, "ask_price", None)

        if bid_price is not None:
            if not self._finite_number(bid_price):
                errors.append("Invalid bid price")
            elif float(bid_price) <= 0:
                errors.append("Bid price must be positive")

        if ask_price is not None:
            if not self._finite_number(ask_price):
                errors.append("Invalid ask price")
            elif float(ask_price) <= 0:
                errors.append("Ask price must be positive")

        if (
            bid_price is not None
            and ask_price is not None
            and self._finite_number(bid_price)
            and self._finite_number(ask_price)
        ):
            if float(bid_price) > float(ask_price):
                errors.append("Bid price exceeds ask price")

            if float(bid_price) == float(ask_price):
                warnings.append(
                    "Bid and ask prices are identical"
                )

        timestamp = self._timestamp_ms(
            getattr(snapshot, "timestamp", None)
        )

        if timestamp is None:
            warnings.append(
                "Market snapshot timestamp is unavailable"
            )
        else:
            current_ms = (
                int(now_ms)
                if now_ms is not None
                else int(time.time() * 1000)
            )

            age_seconds = (current_ms - timestamp) / 1000.0

            metrics["age_seconds"] = round(age_seconds, 3)

            if age_seconds < -self.maximum_future_timestamp_seconds:
                errors.append(
                    "Market snapshot timestamp is in the future"
                )
            elif age_seconds > self.maximum_stale_market_seconds:
                errors.append("Market snapshot is stale")

        metrics.update({
            "symbol": symbol,
            "last_price": last_price,
            "high_price": high_price,
            "low_price": low_price,
            "quote_volume": quote_volume,
            "base_volume": base_volume,
        })

        return self._report(errors, warnings, metrics)

    # ---------------------------------------------------------
    # Single candle validation
    # ---------------------------------------------------------

    def validate_candle(
        self,
        candle: Candle,
        now_ms: Optional[int] = None,
        require_closed: bool = True,
    ) -> ValidationReport:

        errors: List[str] = []
        warnings: List[str] = []
        metrics: Dict[str, Any] = {}

        if not isinstance(candle, Candle):
            return self._report(
                ["Input is not a Candle"],
                warnings,
                metrics,
            )

        symbol = self._symbol(
            getattr(candle, "symbol", None)
        )

        if symbol is None or not symbol.endswith("USDT"):
            errors.append("Invalid or unsupported candle symbol")

        interval = getattr(candle, "interval", None)

        try:
            interval_seconds = interval_to_seconds(interval)
        except Exception:
            interval_seconds = None
            errors.append("Unsupported candle interval")

        price_fields = ("open", "high", "low", "close")

        prices: Dict[str, float] = {}

        for name in price_fields:
            value = getattr(candle, name, None)

            if not self._finite_number(value):
                errors.append(f"Invalid candle {name}")
            else:
                prices[name] = float(value)

        volume_fields = (
            "volume",
            "quote_volume",
            "taker_buy_base_volume",
            "taker_buy_quote_volume",
        )

        for name in volume_fields:
            value = getattr(candle, name, None)

            if not self._finite_number(value):
                errors.append(f"Invalid candle {name}")
            elif float(value) < 0:
                errors.append(
                    f"Negative candle {name}"
                )

        open_time = self._timestamp_ms(
            getattr(candle, "open_time", None)
        )

        close_time = self._timestamp_ms(
            getattr(candle, "close_time", None)
        )

        if open_time is None:
            errors.append("Invalid candle open_time")

        if close_time is None:
            errors.append("Invalid candle close_time")

        if (
            open_time is not None
            and close_time is not None
            and close_time < open_time
        ):
            errors.append("Candle closes before it opens")

        if interval_seconds is not None and open_time is not None:
            expected_duration_ms = interval_seconds * 1000

            metrics["interval_seconds"] = interval_seconds

            if (
                close_time is not None
                and close_time - open_time
                > expected_duration_ms + 1000
            ):
                errors.append(
                    "Candle duration exceeds its interval"
                )

        if len(prices) == 4:
            open_price = prices["open"]
            high_price = prices["high"]
            low_price = prices["low"]
            close_price = prices["close"]

            if min(prices.values()) <= 0:
                errors.append("Candle prices must be positive")

            if high_price < max(open_price, low_price, close_price):
                errors.append(
                    "Candle high is below another OHLC price"
                )

            if low_price > min(open_price, high_price, close_price):
                errors.append(
                    "Candle low is above another OHLC price"
                )

            if open_price > 0:
                movement = (
                    abs(close_price - open_price)
                    / open_price
                ) * 100.0

                metrics["body_change_percent"] = round(
                    movement,
                    4,
                )

                if movement > self.maximum_candle_price_change_percent:
                    warnings.append(
                        "Unusually large candle body movement"
                    )

        taker_base = getattr(
            candle,
            "taker_buy_base_volume",
            None,
        )

        base_volume = getattr(candle, "volume", None)

        if (
            self._finite_number(taker_base)
            and self._finite_number(base_volume)
            and float(taker_base) > float(base_volume) * 1.001
        ):
            errors.append(
                "Taker buy base volume exceeds total base volume"
            )

        is_closed = getattr(candle, "is_closed", None)

        if require_closed and is_closed is not True:
            errors.append("Candle is not confirmed closed")

        if open_time is not None:
            current_ms = (
                int(now_ms)
                if now_ms is not None
                else int(time.time() * 1000)
            )

            if (
                open_time
                > current_ms
                + self.maximum_future_timestamp_seconds * 1000
            ):
                errors.append("Candle open time is in the future")

        metrics.update({
            "symbol": symbol,
            "interval": interval,
            "open_time": open_time,
            "close_time": close_time,
            "is_closed": is_closed,
        })

        return self._report(errors, warnings, metrics)

    # ---------------------------------------------------------
    # Candle series validation
    # ---------------------------------------------------------

    def validate_candle_series(
        self,
        candles: Sequence[Candle],
        interval: str,
        expected_symbol: Optional[str] = None,
        now_ms: Optional[int] = None,
        require_closed: bool = True,
        minimum_candles: Optional[int] = None,
    ) -> ValidationReport:

        errors: List[str] = []
        warnings: List[str] = []
        metrics: Dict[str, Any] = {}

        if not isinstance(candles, (list, tuple)):
            return self._report(
                ["Candle series must be a list or tuple"],
                warnings,
                metrics,
            )

        try:
            interval_seconds = interval_to_seconds(interval)
        except Exception:
            return self._report(
                ["Unsupported candle series interval"],
                warnings,
                metrics,
            )

        if not candles:
            return self._report(
                ["Candle series is empty"],
                warnings,
                metrics,
            )

        required_count = (
            self.minimum_candles
            if minimum_candles is None
            else minimum_candles
        )

        if required_count < 1:
            return self._report(
                ["minimum_candles must be positive"],
                warnings,
                metrics,
            )

        if len(candles) < required_count:
            errors.append(
                f"Insufficient candles: {len(candles)}; "
                f"required: {required_count}"
            )

        normalized_expected = (
            self._symbol(expected_symbol)
            if expected_symbol is not None
            else None
        )

        if expected_symbol is not None and normalized_expected is None:
            errors.append("Invalid expected symbol")

        seen_open_times = set()
        previous_open_time: Optional[int] = None
        previous_close: Optional[float] = None

        gap_count = 0
        duplicate_count = 0
        invalid_candle_count = 0
        largest_gap_seconds = 0

        for index, candle in enumerate(candles):
            report = self.validate_candle(
                candle,
                now_ms=now_ms,
                require_closed=require_closed,
            )

            if not report.valid:
                invalid_candle_count += 1
                errors.extend(
                    [
                        f"Candle[{index}]: {message}"
                        for message in report.errors
                    ]
                )

            warnings.extend(
                [
                    f"Candle[{index}]: {message}"
                    for message in report.warnings
                ]
            )

            if not isinstance(candle, Candle):
                continue

            symbol = self._symbol(
                getattr(candle, "symbol", None)
            )

            if (
                normalized_expected is not None
                and symbol != normalized_expected
            ):
                errors.append(
                    f"Candle[{index}] symbol mismatch"
                )

            if getattr(candle, "interval", None) != interval:
                errors.append(
                    f"Candle[{index}] interval mismatch"
                )

            open_time = self._timestamp_ms(
                getattr(candle, "open_time", None)
            )

            if open_time is None:
                continue

            if open_time in seen_open_times:
                duplicate_count += 1
                errors.append(
                    f"Duplicate candle open_time: {open_time}"
                )
                continue

            seen_open_times.add(open_time)

            if previous_open_time is not None:
                difference_ms = open_time - previous_open_time
                expected_ms = interval_seconds * 1000

                if difference_ms <= 0:
                    errors.append(
                        "Candles are not in chronological order"
                    )

                elif difference_ms > expected_ms:
                    gap_seconds = difference_ms / 1000.0
                    largest_gap_seconds = max(
                        largest_gap_seconds,
                        int(gap_seconds - interval_seconds),
                    )
                    gap_count += 1

                    if (
                        difference_ms
                        > expected_ms * self.maximum_candle_gap
                    ):
                        errors.append(
                            f"Large candle gap before index {index}"
                        )
                    else:
                        warnings.append(
                            f"Missing candle interval before index {index}"
                        )

            close_price = getattr(candle, "close", None)

            if self._finite_number(close_price):
                previous_close = float(close_price)

            previous_open_time = open_time

        metrics.update({
            "candle_count": len(candles),
            "invalid_candle_count": invalid_candle_count,
            "duplicate_count": duplicate_count,
            "gap_count": gap_count,
            "largest_gap_seconds": largest_gap_seconds,
            "interval": interval,
            "symbol": normalized_expected,
        })

        return self._report(errors, warnings, metrics)

    # ---------------------------------------------------------
    # Order-book validation
    # ---------------------------------------------------------

    def validate_order_book(
        self,
        snapshot: OrderBookSnapshot,
        now_ms: Optional[int] = None,
    ) -> ValidationReport:

        errors: List[str] = []
        warnings: List[str] = []
        metrics: Dict[str, Any] = {}

        if not isinstance(snapshot, OrderBookSnapshot):
            return self._report(
                ["Input is not an OrderBookSnapshot"],
                warnings,
                metrics,
            )

        symbol = self._symbol(
            getattr(snapshot, "symbol", None)
        )

        if symbol is None or not symbol.endswith("USDT"):
            errors.append("Invalid or unsupported order-book symbol")

        bids = getattr(snapshot, "bids", None)
        asks = getattr(snapshot, "asks", None)

        if not isinstance(bids, (list, tuple)) or not bids:
            errors.append("Order book has no bids")

        if not isinstance(asks, (list, tuple)) or not asks:
            errors.append("Order book has no asks")

        valid_bids: List[Tuple[float, float]] = []
        valid_asks: List[Tuple[float, float]] = []

        for side_name, levels, destination in (
            ("bid", bids, valid_bids),
            ("ask", asks, valid_asks),
        ):
            if not isinstance(levels, (list, tuple)):
                continue

            for index, level in enumerate(levels):
                price = getattr(level, "price", None)
                quantity = getattr(level, "quantity", None)

                if not self._finite_number(price):
                    errors.append(
                        f"Invalid {side_name} price at level {index}"
                    )
                    continue

                if not self._finite_number(quantity):
                    errors.append(
                        f"Invalid {side_name} quantity at level {index}"
                    )
                    continue

                price_value = float(price)
                quantity_value = float(quantity)

                if price_value <= 0:
                    errors.append(
                        f"Non-positive {side_name} price"
                    )
                    continue

                if quantity_value <= 0:
                    errors.append(
                        f"Non-positive {side_name} quantity"
                    )
                    continue

                destination.append(
                    (price_value, quantity_value)
                )

        if valid_bids and valid_asks:
            best_bid = max(price for price, _ in valid_bids)
            best_ask = min(price for price, _ in valid_asks)

            if best_bid >= best_ask:
                errors.append(
                    "Crossed order book: best bid is not below best ask"
                )
            else:
                midpoint = (best_bid + best_ask) / 2.0
                spread_percent = (
                    (best_ask - best_bid) / midpoint
                ) * 100.0

                metrics.update({
                    "best_bid": best_bid,
                    "best_ask": best_ask,
                    "spread_percent": round(
                        spread_percent,
                        6,
                    ),
                })

                if spread_percent > 1.0:
                    warnings.append(
                        "Order-book spread is unusually wide"
                    )

        timestamp = self._timestamp_ms(
            getattr(snapshot, "timestamp", None)
        )

        if timestamp is None:
            warnings.append(
                "Order-book timestamp is unavailable"
            )
        else:
            current_ms = (
                int(now_ms)
                if now_ms is not None
                else int(time.time() * 1000)
            )

            age_seconds = (current_ms - timestamp) / 1000.0

            metrics["age_seconds"] = round(
                age_seconds,
                3,
            )

            if age_seconds < -self.maximum_future_timestamp_seconds:
                errors.append(
                    "Order-book timestamp is in the future"
                )
            elif age_seconds > self.maximum_stale_orderbook_seconds:
                errors.append("Order book is stale")

        metrics.update({
            "symbol": symbol,
            "valid_bid_levels": len(valid_bids),
            "valid_ask_levels": len(valid_asks),
        })

        return self._report(errors, warnings, metrics)

    # ---------------------------------------------------------
    # Combined validation
    # ---------------------------------------------------------

    def validate_market_data(
        self,
        snapshot: MarketSnapshot,
        candles: Sequence[Candle],
        order_book: Optional[OrderBookSnapshot] = None,
        interval: Optional[str] = None,
        now_ms: Optional[int] = None,
    ) -> ValidationReport:
        """
        Validate all available market data for one symbol.

        The final report is invalid if any required component fails.
        Order book is optional at this layer, but if supplied it must pass.
        """

        errors: List[str] = []
        warnings: List[str] = []
        metrics: Dict[str, Any] = {}

        market_report = self.validate_market_snapshot(
            snapshot,
            now_ms=now_ms,
        )

        errors.extend(
            f"Market snapshot: {item}"
            for item in market_report.errors
        )

        warnings.extend(
            f"Market snapshot: {item}"
            for item in market_report.warnings
        )

        metrics["market_snapshot"] = market_report.to_dict()

        if interval is None:
            errors.append("Candle interval is required")
        else:
            candle_report = self.validate_candle_series(
                candles=candles,
                interval=interval,
                expected_symbol=getattr(
                    snapshot,
                    "symbol",
                    None,
                ),
                now_ms=now_ms,
                require_closed=True,
            )

            errors.extend(
                f"Candle series: {item}"
                for item in candle_report.errors
            )

            warnings.extend(
                f"Candle series: {item}"
                for item in candle_report.warnings
            )

            metrics["candle_series"] = candle_report.to_dict()

        if order_book is not None:
            order_book_report = self.validate_order_book(
                order_book,
                now_ms=now_ms,
            )

            errors.extend(
                f"Order book: {item}"
                for item in order_book_report.errors
            )

            warnings.extend(
                f"Order book: {item}"
                for item in order_book_report.warnings
            )

            metrics["order_book"] = order_book_report.to_dict()

            snapshot_symbol = self._symbol(
                getattr(snapshot, "symbol", None)
            )

            orderbook_symbol = self._symbol(
                getattr(order_book, "symbol", None)
            )

            if snapshot_symbol != orderbook_symbol:
                errors.append(
                    "Market snapshot and order-book symbols differ"
                )

        return self._report(
            errors,
            warnings,
            metrics,
        )
