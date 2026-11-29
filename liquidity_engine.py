
"""
File: liquidity_engine.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Analyze Binance Spot order-book liquidity.
- Calculate bid/ask spread and market depth.
- Measure order-book imbalance.
- Estimate buy/sell execution slippage.
- Detect excessive single-level liquidity concentration.
- Produce a transparent liquidity score.

Important:
- Order-book liquidity is not the same as executed trade flow.
- Large order walls are warnings, not proof of spoofing.
- This module does not generate BUY/SELL signals.
"""

from __future__ import annotations

import math
import time

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Optional


@dataclass(frozen=True)
class LiquidityResult:
    symbol: str
    valid: bool
    status: str

    reference_price: float
    spread_percent: Optional[float]
    spread_bps: Optional[float]

    bid_depth_05_percent: float
    ask_depth_05_percent: float
    bid_depth_1_percent: float
    ask_depth_1_percent: float
    bid_depth_2_percent: float
    ask_depth_2_percent: float

    bid_ask_depth_ratio: Optional[float]
    orderbook_imbalance: Optional[float]

    buy_slippage_percent: Optional[float]
    sell_slippage_percent: Optional[float]
    buy_slippage_bps: Optional[float]
    sell_slippage_bps: Optional[float]

    bid_wall_concentration: Optional[float]
    ask_wall_concentration: Optional[float]
    wall_warning: bool

    orderbook_age_seconds: Optional[float]
    liquidity_score: float
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class LiquidityEngine:
    """
    Analyze Spot order-book liquidity.

    Accepted order-book formats:
    - OrderBookSnapshot-like object with bids, asks, timestamp.
    - Dictionary containing bids, asks, timestamp.

    Each order-book level may be:
    - Object with price and quantity/qty.
    - Dictionary with price and quantity/qty.
    - List/tuple: [price, quantity]

    All depth values are expressed in USDT.
    """

    VERSION = "4.0.0"

    def __init__(
        self,
        max_spread_percent: float = 0.30,
        max_orderbook_age_seconds: float = 15.0,
        minimum_depth_usdt: float = 10_000.0,
        reference_depth_band_percent: float = 1.0,
        wall_concentration_warning: float = 0.65,
        default_trade_notional_usdt: float = 100.0,
    ) -> None:

        self.max_spread_percent = max_spread_percent
        self.max_orderbook_age_seconds = max_orderbook_age_seconds
        self.minimum_depth_usdt = minimum_depth_usdt
        self.reference_depth_band_percent = (
            reference_depth_band_percent
        )
        self.wall_concentration_warning = (
            wall_concentration_warning
        )
        self.default_trade_notional_usdt = (
            default_trade_notional_usdt
        )

        self._validate_config()

    def _validate_config(self) -> None:
        numeric_values = {
            "max_spread_percent": self.max_spread_percent,
            "max_orderbook_age_seconds": (
                self.max_orderbook_age_seconds
            ),
            "minimum_depth_usdt": self.minimum_depth_usdt,
            "reference_depth_band_percent": (
                self.reference_depth_band_percent
            ),
            "wall_concentration_warning": (
                self.wall_concentration_warning
            ),
            "default_trade_notional_usdt": (
                self.default_trade_notional_usdt
            ),
        }

        for name, value in numeric_values.items():
            if not math.isfinite(float(value)):
                raise ValueError(f"{name} must be finite.")

        if self.max_spread_percent <= 0:
            raise ValueError("max_spread_percent must be positive.")

        if self.max_orderbook_age_seconds <= 0:
            raise ValueError(
                "max_orderbook_age_seconds must be positive."
            )

        if self.minimum_depth_usdt < 0:
            raise ValueError("minimum_depth_usdt cannot be negative.")

        if self.reference_depth_band_percent <= 0:
            raise ValueError(
                "reference_depth_band_percent must be positive."
            )

        if not 0 < self.wall_concentration_warning <= 1:
            raise ValueError(
                "wall_concentration_warning must be between 0 and 1."
            )

        if self.default_trade_notional_usdt <= 0:
            raise ValueError(
                "default_trade_notional_usdt must be positive."
            )

    @staticmethod
    def _get_value(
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
        try:
            result = float(value)

            if not math.isfinite(result):
                return None

            return result

        except (TypeError, ValueError, OverflowError):
            return None

    def _parse_level(self, level: Any) -> Optional[tuple[float, float]]:
        if isinstance(level, (list, tuple)) and len(level) >= 2:
            price_raw = level[0]
            quantity_raw = level[1]
        else:
            price_raw = self._get_value(level, "price")
            quantity_raw = self._get_value(
                level,
                "quantity",
                "qty",
                "size",
                "amount",
            )

        price = self._number(price_raw)
        quantity = self._number(quantity_raw)

        if price is None or quantity is None:
            return None

        if price <= 0 or quantity <= 0:
            return None

        return price, quantity

    def _parse_levels(
        self,
        levels: Any,
        side: str,
    ) -> list[tuple[float, float]]:

        if not isinstance(levels, (list, tuple)):
            return []

        parsed = []

        for level in levels:
            item = self._parse_level(level)

            if item is None:
                continue

            price, quantity = item

            if side == "bid" and price <= 0:
                continue

            if side == "ask" and price <= 0:
                continue

            parsed.append((price, quantity))

        if side == "bid":
            parsed.sort(key=lambda x: x[0], reverse=True)
        else:
            parsed.sort(key=lambda x: x[0])

        return parsed

    @staticmethod
    def _timestamp_seconds(value: Any) -> Optional[float]:
        if value is None:
            return None

        if isinstance(value, datetime):
            dt = value

            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)

            return dt.timestamp()

        numeric = LiquidityEngine._number(value)

        if numeric is not None:
            # Binance timestamps are normally milliseconds.
            if numeric > 100_000_000_000:
                return numeric / 1000.0

            return numeric

        return None

    def _extract_age(
        self,
        orderbook: Any,
        now_seconds: Optional[float] = None,
    ) -> Optional[float]:

        timestamp = self._get_value(
            orderbook,
            "timestamp",
            "timestamp_ms",
            "time",
            "last_update_time",
            "lastUpdateId",
        )

        # lastUpdateId is a sequence number, not a timestamp.
        if timestamp is None:
            return None

        if (
            self._get_value(orderbook, "lastUpdateId") is not None
            and self._get_value(
                orderbook,
                "timestamp",
                "timestamp_ms",
                "time",
            ) is None
        ):
            return None

        timestamp_seconds = self._timestamp_seconds(timestamp)

        if timestamp_seconds is None:
            return None

        current = (
            now_seconds
            if now_seconds is not None
            else time.time()
        )

        age = current - timestamp_seconds

        if age < -5:
            return None

        return max(0.0, age)

    @staticmethod
    def _depth_within_band(
        levels: list[tuple[float, float]],
        reference_price: float,
        band_percent: float,
        side: str,
    ) -> float:

        if reference_price <= 0:
            return 0.0

        if side == "bid":
            boundary = reference_price * (
                1.0 - band_percent / 100.0
            )

            selected = [
                (price, quantity)
                for price, quantity in levels
                if boundary <= price <= reference_price
            ]

        else:
            boundary = reference_price * (
                1.0 + band_percent / 100.0
            )

            selected = [
                (price, quantity)
                for price, quantity in levels
                if reference_price <= price <= boundary
            ]

        return sum(
            price * quantity
            for price, quantity in selected
        )

    @staticmethod
    def _wall_concentration(
        levels: list[tuple[float, float]],
        reference_price: float,
        band_percent: float,
        side: str,
    ) -> Optional[float]:

        if not levels or reference_price <= 0:
            return None

        if side == "bid":
            boundary = reference_price * (
                1.0 - band_percent / 100.0
            )

            selected = [
                (price, quantity)
                for price, quantity in levels
                if boundary <= price <= reference_price
            ]

        else:
            boundary = reference_price * (
                1.0 + band_percent / 100.0
            )

            selected = [
                (price, quantity)
                for price, quantity in levels
                if reference_price <= price <= boundary
            ]

        values = [
            price * quantity
            for price, quantity in selected
        ]

        total = sum(values)

        if total <= 0:
            return None

        return max(values) / total

    @staticmethod
    def _estimate_slippage(
        levels: list[tuple[float, float]],
        notional_usdt: float,
        side: str,
    ) -> Optional[float]:

        """
        Estimate execution slippage in percent.

        Buy: consume asks using quote USDT.
        Sell: consume bids using base quantity equivalent
              to the requested quote notional at the first price.
        """

        if not levels or notional_usdt <= 0:
            return None

        best_price = levels[0][0]

        if best_price <= 0:
            return None

        remaining_quote = notional_usdt
        executed_base = 0.0
        executed_quote = 0.0

        for price, quantity in levels:
            available_quote = price * quantity

            if available_quote <= 0:
                continue

            take_quote = min(
                remaining_quote,
                available_quote,
            )

            take_base = take_quote / price

            executed_quote += take_quote
            executed_base += take_base
            remaining_quote -= take_quote

            if remaining_quote <= 1e-9:
                break

        if remaining_quote > max(0.01, notional_usdt * 0.001):
            return None

        if executed_base <= 0:
            return None

        average_price = executed_quote / executed_base

        if side == "buy":
            slippage = (
                average_price - best_price
            ) / best_price * 100.0
        else:
            slippage = (
                best_price - average_price
            ) / best_price * 100.0

        return max(0.0, slippage)

    @staticmethod
    def _empty_result(
        symbol: str,
        reference_price: float,
        warning: str,
    ) -> LiquidityResult:

        return LiquidityResult(
            symbol=symbol,
            valid=False,
            status="INVALID",
            reference_price=reference_price,
            spread_percent=None,
            spread_bps=None,
            bid_depth_05_percent=0.0,
            ask_depth_05_percent=0.0,
            bid_depth_1_percent=0.0,
            ask_depth_1_percent=0.0,
            bid_depth_2_percent=0.0,
            ask_depth_2_percent=0.0,
            bid_ask_depth_ratio=None,
            orderbook_imbalance=None,
            buy_slippage_percent=None,
            sell_slippage_percent=None,
            buy_slippage_bps=None,
            sell_slippage_bps=None,
            bid_wall_concentration=None,
            ask_wall_concentration=None,
            wall_warning=False,
            orderbook_age_seconds=None,
            liquidity_score=0.0,
            warnings=(warning,),
        )

    def _calculate_score(
        self,
        spread_percent: float,
        depth_usdt: float,
        imbalance: float,
        buy_slippage: Optional[float],
        sell_slippage: Optional[float],
        wall_warning: bool,
    ) -> float:

        # Spread quality: maximum 25 points.
        if spread_percent <= 0.05:
            spread_score = 25.0
        elif spread_percent <= 0.10:
            spread_score = 22.0
        elif spread_percent <= 0.15:
            spread_score = 18.0
        elif spread_percent <= 0.20:
            spread_score = 14.0
        elif spread_percent <= 0.30:
            spread_score = 8.0
        else:
            spread_score = 0.0

        # Depth quality: maximum 25 points.
        if depth_usdt >= 500_000:
            depth_score = 25.0
        elif depth_usdt >= 200_000:
            depth_score = 22.0
        elif depth_usdt >= 100_000:
            depth_score = 19.0
        elif depth_usdt >= 50_000:
            depth_score = 15.0
        elif depth_usdt >= 20_000:
            depth_score = 10.0
        elif depth_usdt >= self.minimum_depth_usdt:
            depth_score = 5.0
        else:
            depth_score = 0.0

        # Balanced order-book: maximum 20 points.
        imbalance_strength = abs(imbalance)

        if imbalance_strength <= 0.10:
            imbalance_score = 20.0
        elif imbalance_strength <= 0.20:
            imbalance_score = 17.0
        elif imbalance_strength <= 0.35:
            imbalance_score = 13.0
        elif imbalance_strength <= 0.50:
            imbalance_score = 8.0
        else:
            imbalance_score = 3.0

        # Execution cost: maximum 20 points.
        available_slippages = [
            value
            for value in (buy_slippage, sell_slippage)
            if value is not None
        ]

        if not available_slippages:
            execution_score = 0.0
        else:
            worst_slippage = max(available_slippages)

            if worst_slippage <= 0.02:
                execution_score = 20.0
            elif worst_slippage <= 0.05:
                execution_score = 17.0
            elif worst_slippage <= 0.10:
                execution_score = 13.0
            elif worst_slippage <= 0.20:
                execution_score = 8.0
            elif worst_slippage <= 0.40:
                execution_score = 4.0
            else:
                execution_score = 0.0

        # Concentration risk: maximum 10 points.
        concentration_score = 0.0 if wall_warning else 10.0

        score = (
            spread_score
            + depth_score
            + imbalance_score
            + execution_score
            + concentration_score
        )

        return round(max(0.0, min(100.0, score)), 2)

    def analyze(
        self,
        orderbook: Any,
        symbol: str = "UNKNOWN",
        reference_price: Optional[float] = None,
        trade_notional_usdt: Optional[float] = None,
        now_seconds: Optional[float] = None,
    ) -> LiquidityResult:

        """
        Analyze one Spot order-book snapshot.

        reference_price:
            Optional current/market reference price.

        trade_notional_usdt:
            Intended quote amount used for slippage estimation.
        """

        warnings: list[str] = []

        bids_raw = self._get_value(
            orderbook,
            "bids",
            "bid_levels",
            default=[],
        )

        asks_raw = self._get_value(
            orderbook,
            "asks",
            "ask_levels",
            default=[],
        )

        bids = self._parse_levels(bids_raw, "bid")
        asks = self._parse_levels(asks_raw, "ask")

        if not bids or not asks:
            return self._empty_result(
                symbol,
                reference_price or 0.0,
                "Order book has missing or invalid bid/ask levels.",
            )

        best_bid = bids[0][0]
        best_ask = asks[0][0]

        if best_ask <= best_bid:
            return self._empty_result(
                symbol,
                reference_price or 0.0,
                "Invalid order book: ask must be above bid.",
            )

        if reference_price is None:
            reference_price = (best_bid + best_ask) / 2.0

        reference_price = self._number(reference_price)

        if reference_price is None or reference_price <= 0:
            return self._empty_result(
                symbol,
                0.0,
                "Invalid reference price.",
            )

        spread_percent = (
            (best_ask - best_bid)
            / reference_price
            * 100.0
        )

        spread_bps = spread_percent * 100.0

        bid_05 = self._depth_within_band(
            bids, reference_price, 0.5, "bid"
        )
        ask_05 = self._depth_within_band(
            asks, reference_price, 0.5, "ask"
        )

        bid_1 = self._depth_within_band(
            bids, reference_price, 1.0, "bid"
        )
        ask_1 = self._depth_within_band(
            asks, reference_price, 1.0, "ask"
        )

        bid_2 = self._depth_within_band(
            bids, reference_price, 2.0, "bid"
        )
        ask_2 = self._depth_within_band(
            asks, reference_price, 2.0, "ask"
        )

        total_depth = bid_1 + ask_1

        if total_depth > 0:
            imbalance = (
                bid_1 - ask_1
            ) / total_depth
        else:
            imbalance = 0.0

        if ask_1 > 0:
            depth_ratio = bid_1 / ask_1
        else:
            depth_ratio = None

        notional = (
            self._number(trade_notional_usdt)
            if trade_notional_usdt is not None
            else self.default_trade_notional_usdt
        )

        if notional is None or notional <= 0:
            return self._empty_result(
                symbol,
                reference_price,
                "Invalid trade notional.",
            )

        buy_slippage = self._estimate_slippage(
            asks,
            notional,
            "buy",
        )

        sell_slippage = self._estimate_slippage(
            bids,
            notional,
            "sell",
        )

        bid_concentration = self._wall_concentration(
            bids,
            reference_price,
            self.reference_depth_band_percent,
            "bid",
        )

        ask_concentration = self._wall_concentration(
            asks,
            reference_price,
            self.reference_depth_band_percent,
            "ask",
        )

        wall_warning = any(
            value is not None
            and value >= self.wall_concentration_warning
            for value in (
                bid_concentration,
                ask_concentration,
            )
        )

        if wall_warning:
            warnings.append(
                "High single-level order concentration; "
                "large order walls may change or disappear."
            )

        if spread_percent > self.max_spread_percent:
            warnings.append(
                "Spread exceeds configured maximum."
            )

        if total_depth < self.minimum_depth_usdt:
            warnings.append(
                "Insufficient combined 1% order-book depth."
            )

        if buy_slippage is None:
            warnings.append(
                "Insufficient ask liquidity for requested buy notional."
            )

        if sell_slippage is None:
            warnings.append(
                "Insufficient bid liquidity for requested sell notional."
            )

        age = self._extract_age(
            orderbook,
            now_seconds=now_seconds,
        )

        if age is None:
            warnings.append(
                "Order-book timestamp unavailable or invalid."
            )
        elif age > self.max_orderbook_age_seconds:
            warnings.append(
                "Order book is stale."
            )

        score = self._calculate_score(
            spread_percent=spread_percent,
            depth_usdt=total_depth,
            imbalance=imbalance,
            buy_slippage=buy_slippage,
            sell_slippage=sell_slippage,
            wall_warning=wall_warning,
        )

        invalid_freshness = (
            age is None
            or age > self.max_orderbook_age_seconds
        )

        invalid_execution = (
            buy_slippage is None
            or sell_slippage is None
        )

        invalid_spread = (
            spread_percent > self.max_spread_percent
        )

        if invalid_freshness or invalid_execution:
            status = "UNRELIABLE"
        elif invalid_spread or total_depth < self.minimum_depth_usdt:
            status = "LOW_LIQUIDITY"
        elif score >= 80:
            status = "HIGH"
        elif score >= 60:
            status = "MODERATE"
        else:
            status = "WEAK"

        return LiquidityResult(
            symbol=str(symbol).upper(),
            valid=True,
            status=status,
            reference_price=round(reference_price, 12),
            spread_percent=round(spread_percent, 6),
            spread_bps=round(spread_bps, 4),
            bid_depth_05_percent=round(bid_05, 2),
            ask_depth_05_percent=round(ask_05, 2),
            bid_depth_1_percent=round(bid_1, 2),
            ask_depth_1_percent=round(ask_1, 2),
            bid_depth_2_percent=round(bid_2, 2),
            ask_depth_2_percent=round(ask_2, 2),
            bid_ask_depth_ratio=(
                round(depth_ratio, 4)
                if depth_ratio is not None
                else None
            ),
            orderbook_imbalance=round(imbalance, 4),
            buy_slippage_percent=(
                round(buy_slippage, 6)
                if buy_slippage is not None
                else None
            ),
            sell_slippage_percent=(
                round(sell_slippage, 6)
                if sell_slippage is not None
                else None
            ),
            buy_slippage_bps=(
                round(buy_slippage * 100, 4)
                if buy_slippage is not None
                else None
            ),
            sell_slippage_bps=(
                round(sell_slippage * 100, 4)
                if sell_slippage is not None
                else None
            ),
            bid_wall_concentration=(
                round(bid_concentration, 4)
                if bid_concentration is not None
                else None
            ),
            ask_wall_concentration=(
                round(ask_concentration, 4)
                if ask_concentration is not None
                else None
            ),
            wall_warning=wall_warning,
            orderbook_age_seconds=(
                round(age, 3)
                if age is not None
                else None
            ),
            liquidity_score=score,
            warnings=tuple(warnings),
        )

    def evaluate(self, *args: Any, **kwargs: Any) -> LiquidityResult:
        """Compatibility alias for analyze()."""
        return self.analyze(*args, **kwargs)
