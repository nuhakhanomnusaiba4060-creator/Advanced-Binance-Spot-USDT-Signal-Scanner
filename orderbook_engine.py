
"""
File: orderbook_engine.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Retrieve Binance Spot order book snapshots.
- Validate bid/ask price levels.
- Calculate bid/ask spread.
- Calculate bid/ask depth and liquidity imbalance.
- Estimate order-book buying/selling pressure.
- Detect thin liquidity and abnormal spreads.

Dependencies:
- binance_client.py
- models.py
- utils.py
- logger.py

Test Status: NOT RUN
"""

from __future__ import annotations

import inspect
import math
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from binance_client import BinanceSpotClient
from logger import get_logger
from models import OrderBookLevel, OrderBookSnapshot
from utils import normalize_symbol


logger = get_logger(__name__)


class OrderBookError(Exception):
    """Raised when order-book data is invalid or unavailable."""


class OrderBookEngine:
    """
    Binance Spot order-book analysis engine.

    This module performs market-data analysis only.
    It does not place orders or generate standalone BUY signals.
    """

    DEFAULT_LIMIT = 100

    def __init__(
        self,
        client: Optional[BinanceSpotClient] = None,
        default_limit: int = DEFAULT_LIMIT,
        depth_levels: int = 20,
        minimum_levels: int = 5,
        maximum_spread_percent: float = 0.50,
    ) -> None:
        if not 5 <= default_limit <= 5000:
            raise ValueError("default_limit must be between 5 and 5000")

        if depth_levels < 1:
            raise ValueError("depth_levels must be positive")

        if minimum_levels < 1:
            raise ValueError("minimum_levels must be positive")

        if maximum_spread_percent <= 0:
            raise ValueError("maximum_spread_percent must be positive")

        self.client = client or BinanceSpotClient()
        self._owns_client = client is None

        self.default_limit = int(default_limit)
        self.depth_levels = int(depth_levels)
        self.minimum_levels = int(minimum_levels)
        self.maximum_spread_percent = float(
            maximum_spread_percent
        )

    # ---------------------------------------------------------
    # Basic validation
    # ---------------------------------------------------------

    @staticmethod
    def _number(value: Any, field: str) -> float:
        try:
            result = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise OrderBookError(
                f"Invalid {field}: {value!r}"
            ) from exc

        if not math.isfinite(result):
            raise OrderBookError(
                f"Non-finite {field}"
            )

        return result

    @staticmethod
    def _symbol(symbol: str) -> str:
        if not isinstance(symbol, str) or not symbol.strip():
            raise OrderBookError("Symbol is required")

        normalized = normalize_symbol(symbol)

        if not normalized.endswith("USDT"):
            raise OrderBookError(
                "Only Binance Spot USDT pairs are supported"
            )

        return normalized

    # ---------------------------------------------------------
    # Order-book level parsing
    # ---------------------------------------------------------

    def _parse_levels(
        self,
        raw_levels: Any,
        side: str,
    ) -> List[OrderBookLevel]:

        if not isinstance(raw_levels, list):
            raise OrderBookError(
                f"Order-book {side} levels must be a list"
            )

        parsed: List[OrderBookLevel] = []

        for index, row in enumerate(raw_levels):
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                logger.warning(
                    "Skipping malformed %s level %s",
                    side,
                    index,
                )
                continue

            try:
                price = self._number(
                    row[0],
                    f"{side}_price",
                )

                quantity = self._number(
                    row[1],
                    f"{side}_quantity",
                )

                if price <= 0 or quantity <= 0:
                    continue

                parsed.append(
                    OrderBookLevel(
                        price=price,
                        quantity=quantity,
                    )
                )

            except Exception as exc:
                logger.warning(
                    "Skipping invalid %s level %s: %s",
                    side,
                    index,
                    exc,
                )

        return parsed

    # ---------------------------------------------------------
    # Snapshot creation
    # ---------------------------------------------------------

    @staticmethod
    def _construct_snapshot(
        symbol: str,
        bids: List[OrderBookLevel],
        asks: List[OrderBookLevel],
        timestamp: int,
    ) -> OrderBookSnapshot:
        """
        Build the project's OrderBookSnapshot.

        Only constructor-supported fields are passed.
        Required model fields without available source data
        are rejected instead of being fabricated.
        """

        signature = inspect.signature(OrderBookSnapshot)
        parameters = signature.parameters

        values = {
            "symbol": symbol,
            "bids": bids,
            "asks": asks,
            "timestamp": timestamp,
            "time": timestamp,
            "last_update_id": None,
        }

        kwargs: Dict[str, Any] = {}

        for name, parameter in parameters.items():
            if name in ("self", "args", "kwargs"):
                continue

            if name in values and values[name] is not None:
                kwargs[name] = values[name]

        missing = []

        for name, parameter in parameters.items():
            if name in ("self", "args", "kwargs"):
                continue

            if (
                parameter.default is inspect.Parameter.empty
                and parameter.kind
                not in (
                    inspect.Parameter.VAR_POSITIONAL,
                    inspect.Parameter.VAR_KEYWORD,
                )
                and name not in kwargs
            ):
                missing.append(name)

        if missing:
            raise OrderBookError(
                "OrderBookSnapshot requires unavailable fields: "
                + ", ".join(missing)
            )

        return OrderBookSnapshot(**kwargs)

    # ---------------------------------------------------------
    # Fetch order book
    # ---------------------------------------------------------

    def get_order_book(
        self,
        symbol: str,
        limit: Optional[int] = None,
    ) -> OrderBookSnapshot:
        """Fetch and validate one Binance Spot order book."""

        normalized_symbol = self._symbol(symbol)

        selected_limit = (
            self.default_limit if limit is None else limit
        )

        if isinstance(selected_limit, bool) or not isinstance(
            selected_limit,
            int,
        ):
            raise OrderBookError("Order-book limit must be an integer")

        if not 5 <= selected_limit <= 5000:
            raise OrderBookError(
                "Order-book limit must be between 5 and 5000"
            )

        try:
            raw = self.client.order_book(
                symbol=normalized_symbol,
                limit=selected_limit,
            )
        except Exception as exc:
            logger.exception(
                "Order-book request failed for %s",
                normalized_symbol,
            )
            raise OrderBookError(
                f"Unable to retrieve order book for {normalized_symbol}"
            ) from exc

        if not isinstance(raw, dict):
            raise OrderBookError(
                "Binance order-book response must be a dictionary"
            )

        bids = self._parse_levels(
            raw.get("bids"),
            "bid",
        )

        asks = self._parse_levels(
            raw.get("asks"),
            "ask",
        )

        if len(bids) < self.minimum_levels:
            raise OrderBookError(
                f"Insufficient valid bid levels: {len(bids)}"
            )

        if len(asks) < self.minimum_levels:
            raise OrderBookError(
                f"Insufficient valid ask levels: {len(asks)}"
            )

        # Binance returns bids from highest to lowest
        # and asks from lowest to highest.
        bids.sort(key=lambda level: level.price, reverse=True)
        asks.sort(key=lambda level: level.price)

        best_bid = bids[0].price
        best_ask = asks[0].price

        if best_bid >= best_ask:
            raise OrderBookError(
                "Invalid order book: best bid must be below best ask"
            )

        timestamp = int(time.time() * 1000)

        snapshot = self._construct_snapshot(
            symbol=normalized_symbol,
            bids=bids,
            asks=asks,
            timestamp=timestamp,
        )

        return snapshot

    # ---------------------------------------------------------
    # Order-book calculations
    # ---------------------------------------------------------

    @staticmethod
    def _depth(
        levels: List[OrderBookLevel],
        count: int,
    ) -> Tuple[float, float]:
        selected = levels[:count]

        base_quantity = sum(
            level.quantity for level in selected
        )

        quote_value = sum(
            level.price * level.quantity
            for level in selected
        )

        return base_quantity, quote_value

    def analyze(
        self,
        snapshot: OrderBookSnapshot,
    ) -> Dict[str, Any]:
        """
        Calculate order-book metrics.

        Imbalance formula:
            (Bid depth - Ask depth) /
            (Bid depth + Ask depth)

        Result range:
            -1.0 to +1.0

        Positive values indicate greater bid depth.
        Negative values indicate greater ask depth.

        This is not proof of executed buying or selling.
        """

        bids = list(snapshot.bids)
        asks = list(snapshot.asks)

        if not bids or not asks:
            raise OrderBookError(
                "Cannot analyze an empty order book"
            )

        bids.sort(key=lambda level: level.price, reverse=True)
        asks.sort(key=lambda level: level.price)

        best_bid = bids[0].price
        best_ask = asks[0].price

        if best_bid <= 0 or best_ask <= 0:
            raise OrderBookError("Invalid best bid or ask")

        if best_bid >= best_ask:
            raise OrderBookError("Crossed or invalid order book")

        midpoint = (best_bid + best_ask) / 2.0

        spread = best_ask - best_bid

        spread_percent = (
            spread / midpoint
        ) * 100.0

        bid_base_depth, bid_quote_depth = self._depth(
            bids,
            self.depth_levels,
        )

        ask_base_depth, ask_quote_depth = self._depth(
            asks,
            self.depth_levels,
        )

        total_quote_depth = (
            bid_quote_depth + ask_quote_depth
        )

        if total_quote_depth > 0:
            imbalance = (
                bid_quote_depth - ask_quote_depth
            ) / total_quote_depth
        else:
            imbalance = 0.0

        if imbalance >= 0.20:
            pressure = "BUY_SIDE_DOMINANT"
        elif imbalance <= -0.20:
            pressure = "SELL_SIDE_DOMINANT"
        else:
            pressure = "BALANCED"

        if spread_percent > self.maximum_spread_percent:
            liquidity_status = "WIDE_SPREAD"
        elif (
            bid_quote_depth <= 0
            or ask_quote_depth <= 0
        ):
            liquidity_status = "INSUFFICIENT_DEPTH"
        else:
            liquidity_status = "NORMAL"

        return {
            "symbol": snapshot.symbol,
            "timestamp": snapshot.timestamp,

            "best_bid": best_bid,
            "best_ask": best_ask,
            "mid_price": midpoint,

            "spread": spread,
            "spread_percent": spread_percent,

            "bid_base_depth": bid_base_depth,
            "ask_base_depth": ask_base_depth,

            "bid_quote_depth": bid_quote_depth,
            "ask_quote_depth": ask_quote_depth,

            "total_quote_depth": total_quote_depth,

            "imbalance": imbalance,
            "imbalance_percent": imbalance * 100.0,

            "pressure": pressure,
            "liquidity_status": liquidity_status,

            "bid_levels_available": len(bids),
            "ask_levels_available": len(asks),

            "analysis_depth_levels": self.depth_levels,
        }

    # ---------------------------------------------------------
    # Combined interface
    # ---------------------------------------------------------

    def get_analysis(
        self,
        symbol: str,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Fetch an order book and return its analysis."""

        snapshot = self.get_order_book(
            symbol=symbol,
            limit=limit,
        )

        return self.analyze(snapshot)

    def close(self) -> None:
        """Close the client if this engine created it."""

        if self._owns_client:
            self.client.close()

    def __enter__(self) -> "OrderBookEngine":
        return self

    def __exit__(
        self,
        exc_type: Any,
        exc_value: Any,
        traceback: Any,
    ) -> None:
        self.close()
