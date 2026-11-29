
"""
File: market_data.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Retrieve Binance Spot USDT market data.
- Convert Binance klines into validated Candle models.
- Exclude unfinished candles when requested.
- Convert 24-hour ticker data into MarketSnapshot models.
- Cache Binance server time briefly to reduce API requests.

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
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import config
from binance_client import BinanceSpotClient
from logger import get_logger
from models import Candle, MarketSnapshot
from utils import (
    SUPPORTED_INTERVALS,
    interval_to_seconds,
    normalize_symbol,
)


logger = get_logger(__name__)


class MarketDataError(Exception):
    """Raised when market data is missing, malformed, or inconsistent."""


class MarketDataService:
    """
    Market data service for Binance Spot USDT pairs.

    The service does not place orders and does not use private API endpoints.
    """

    SERVER_TIME_CACHE_SECONDS = 30.0

    def __init__(
        self,
        client: Optional[BinanceSpotClient] = None,
        server_time_cache_seconds: float = SERVER_TIME_CACHE_SECONDS,
    ) -> None:
        if server_time_cache_seconds < 0:
            raise ValueError("server_time_cache_seconds cannot be negative")

        self.client = client or BinanceSpotClient()
        self._owns_client = client is None

        self.server_time_cache_seconds = float(server_time_cache_seconds)

        self._server_time_lock = threading.Lock()
        self._cached_server_time_ms: Optional[int] = None
        self._server_time_cached_at: float = 0.0

    # ---------------------------------------------------------
    # Basic validation
    # ---------------------------------------------------------

    @staticmethod
    def _to_float(value: Any, field_name: str) -> float:
        try:
            result = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise MarketDataError(
                f"Invalid numeric value for {field_name}: {value!r}"
            ) from exc

        if not math.isfinite(result):
            raise MarketDataError(
                f"Non-finite numeric value for {field_name}"
            )

        return result

    @staticmethod
    def _to_int(value: Any, field_name: str) -> int:
        try:
            result = int(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise MarketDataError(
                f"Invalid integer value for {field_name}: {value!r}"
            ) from exc

        return result

    @staticmethod
    def _validate_symbol(symbol: str) -> str:
        if not isinstance(symbol, str) or not symbol.strip():
            raise MarketDataError("Symbol must be a non-empty string")

        normalized = normalize_symbol(symbol)

        if not normalized.endswith("USDT"):
            raise MarketDataError(
                f"Only Binance Spot USDT pairs are supported: {symbol}"
            )

        return normalized

    @staticmethod
    def _validate_interval(interval: str) -> str:
        if interval not in SUPPORTED_INTERVALS:
            raise MarketDataError(
                f"Unsupported Binance kline interval: {interval}"
            )

        # Validate that the interval can be interpreted by the project.
        interval_to_seconds(interval)
        return interval

    # ---------------------------------------------------------
    # Binance server clock
    # ---------------------------------------------------------

    def get_server_time_ms(self, force_refresh: bool = False) -> int:
        """
        Return Binance server time in milliseconds.

        A short cache prevents repeated /time requests during a scan.
        Local system time is deliberately not used as a fallback.
        """

        now = time.monotonic()

        with self._server_time_lock:
            cache_is_valid = (
                self._cached_server_time_ms is not None
                and now - self._server_time_cached_at
                < self.server_time_cache_seconds
            )

            if cache_is_valid and not force_refresh:
                elapsed_ms = int(
                    (now - self._server_time_cached_at) * 1000
                )
                return self._cached_server_time_ms + elapsed_ms

            try:
                response = self.client.server_time()

                if isinstance(response, dict):
                    raw_time = response.get("serverTime")
                    if raw_time is None:
                        raw_time = response.get("server_time")
                    if raw_time is None:
                        raw_time = response.get("time")
                else:
                    raw_time = response

                server_time_ms = self._to_int(
                    raw_time,
                    "Binance server time",
                )

                if server_time_ms <= 0:
                    raise MarketDataError(
                        "Binance returned an invalid server timestamp"
                    )

                self._cached_server_time_ms = server_time_ms
                self._server_time_cached_at = time.monotonic()

                return server_time_ms

            except Exception as exc:
                logger.exception(
                    "Unable to obtain Binance server time"
                )
                raise MarketDataError(
                    "Cannot verify candle closure without Binance server time"
                ) from exc

    # ---------------------------------------------------------
    # Kline conversion
    # ---------------------------------------------------------

    def _parse_kline(
        self,
        symbol: str,
        interval: str,
        row: Sequence[Any],
        server_time_ms: int,
    ) -> Candle:
        if not isinstance(row, (list, tuple)) or len(row) < 11:
            raise MarketDataError("Malformed Binance kline row")

        open_time = self._to_int(row[0], "open_time")
        open_price = self._to_float(row[1], "open")
        high_price = self._to_float(row[2], "high")
        low_price = self._to_float(row[3], "low")
        close_price = self._to_float(row[4], "close")
        volume = self._to_float(row[5], "volume")
        close_time = self._to_int(row[6], "close_time")
        quote_volume = self._to_float(row[7], "quote_volume")
        trade_count = self._to_int(row[8], "trade_count")
        taker_buy_base = self._to_float(
            row[9],
            "taker_buy_base_volume",
        )
        taker_buy_quote = self._to_float(
            row[10],
            "taker_buy_quote_volume",
        )

        if min(
            open_price,
            high_price,
            low_price,
            close_price,
        ) <= 0:
            raise MarketDataError("Candle prices must be positive")

        if high_price < max(open_price, close_price, low_price):
            raise MarketDataError("Invalid candle high price")

        if low_price > min(open_price, close_price, high_price):
            raise MarketDataError("Invalid candle low price")

        if min(
            volume,
            quote_volume,
            trade_count,
            taker_buy_base,
            taker_buy_quote,
        ) < 0:
            raise MarketDataError("Candle volume and trades cannot be negative")

        if close_time < open_time:
            raise MarketDataError("Candle close time precedes open time")

        is_closed = close_time < server_time_ms

        return Candle(
            symbol=symbol,
            interval=interval,
            open_time=open_time,
            close_time=close_time,
            open=open_price,
            high=high_price,
            low=low_price,
            close=close_price,
            volume=volume,
            quote_volume=quote_volume,
            trades=trade_count,
            taker_buy_base_volume=taker_buy_base,
            taker_buy_quote_volume=taker_buy_quote,
            is_closed=is_closed,
        )

    def get_klines(
        self,
        symbol: str,
        interval: str,
        limit: int = 300,
        closed_only: bool = True,
        current_time_ms: Optional[int] = None,
    ) -> List[Candle]:
        """
        Fetch and validate klines.

        closed_only=True:
            Return only candles whose close_time is earlier than
            Binance server time.

        current_time_ms:
            Optional trusted timestamp, useful for deterministic tests.
            When omitted, Binance server time is used.
        """

        normalized_symbol = self._validate_symbol(symbol)
        validated_interval = self._validate_interval(interval)

        if isinstance(limit, bool) or not isinstance(limit, int):
            raise MarketDataError("Kline limit must be an integer")

        if not 1 <= limit <= 1000:
            raise MarketDataError("Kline limit must be between 1 and 1000")

        if current_time_ms is None:
            server_time_ms = self.get_server_time_ms()
        else:
            server_time_ms = self._to_int(
                current_time_ms,
                "current_time_ms",
            )

            if server_time_ms <= 0:
                raise MarketDataError("current_time_ms must be positive")

        try:
            raw_klines = self.client.klines(
                symbol=normalized_symbol,
                interval=validated_interval,
                limit=limit,
            )
        except Exception as exc:
            logger.exception(
                "Binance kline request failed for %s %s",
                normalized_symbol,
                validated_interval,
            )
            raise MarketDataError(
                f"Unable to retrieve klines for {normalized_symbol}"
            ) from exc

        if not isinstance(raw_klines, list):
            raise MarketDataError("Binance klines response is not a list")

        if not raw_klines:
            return []

        parsed: Dict[int, Candle] = {}

        for row in raw_klines:
            try:
                candle = self._parse_kline(
                    symbol=normalized_symbol,
                    interval=validated_interval,
                    row=row,
                    server_time_ms=server_time_ms,
                )

                # Deduplicate using candle open time.
                parsed[candle.open_time] = candle

            except Exception as exc:
                logger.warning(
                    "Skipping malformed candle for %s %s: %s",
                    normalized_symbol,
                    validated_interval,
                    exc,
                )

        candles = sorted(
            parsed.values(),
            key=lambda item: item.open_time,
        )

        if closed_only:
            candles = [
                candle for candle in candles
                if candle.is_closed
            ]

        if not candles:
            logger.warning(
                "No valid %s candles available for %s",
                validated_interval,
                normalized_symbol,
            )

        return candles

    # ---------------------------------------------------------
    # Ticker conversion
    # ---------------------------------------------------------

    @staticmethod
    def _first_present(
        data: Dict[str, Any],
        names: Iterable[str],
        default: Any = None,
    ) -> Any:
        for name in names:
            if name in data and data[name] is not None:
                return data[name]
        return default

    @staticmethod
    def _construct_model(
        model_class: Any,
        values: Dict[str, Any],
        aliases: Optional[Dict[str, str]] = None,
    ) -> Any:
        """
        Construct a model using only fields supported by its signature.

        This keeps the service compatible with the project's model
        definitions without silently inventing missing required values.
        """

        aliases = aliases or {}
        signature = inspect.signature(model_class)
        parameters = signature.parameters

        kwargs: Dict[str, Any] = {}

        for field_name in parameters:
            if field_name in ("self", "args", "kwargs"):
                continue

            source_name = aliases.get(field_name, field_name)

            if source_name in values:
                kwargs[field_name] = values[source_name]

        missing_required = []

        for field_name, parameter in parameters.items():
            if field_name in ("self", "args", "kwargs"):
                continue

            if (
                parameter.default is inspect.Parameter.empty
                and parameter.kind
                not in (
                    inspect.Parameter.VAR_POSITIONAL,
                    inspect.Parameter.VAR_KEYWORD,
                )
                and field_name not in kwargs
            ):
                missing_required.append(field_name)

        if missing_required:
            raise MarketDataError(
                f"{model_class.__name__} requires unsupported fields: "
                f"{', '.join(missing_required)}"
            )

        return model_class(**kwargs)

    def _parse_ticker(
        self,
        symbol: str,
        ticker: Dict[str, Any],
    ) -> MarketSnapshot:
        if not isinstance(ticker, dict):
            raise MarketDataError("Ticker response must be a dictionary")

        last_price = self._to_float(
            self._first_present(
                ticker,
                ("lastPrice", "last_price", "price"),
            ),
            "last_price",
        )

        price_change_percent = self._to_float(
            self._first_present(
                ticker,
                ("priceChangePercent", "price_change_percent"),
                0,
            ),
            "price_change_percent",
        )

        quote_volume = self._to_float(
            self._first_present(
                ticker,
                ("quoteVolume", "quote_volume"),
                0,
            ),
            "quote_volume",
        )

        base_volume = self._to_float(
            self._first_present(
                ticker,
                ("volume", "baseVolume", "base_volume"),
                0,
            ),
            "base_volume",
        )

        high_price = self._to_float(
            self._first_present(
                ticker,
                ("highPrice", "high_price"),
            ),
            "high_price",
        )

        low_price = self._to_float(
            self._first_present(
                ticker,
                ("lowPrice", "low_price"),
            ),
            "low_price",
        )

        bid_raw = self._first_present(
            ticker,
            ("bidPrice", "bid_price"),
        )
        ask_raw = self._first_present(
            ticker,
            ("askPrice", "ask_price"),
        )

        bid_price = (
            self._to_float(bid_raw, "bid_price")
            if bid_raw is not None and float(bid_raw) > 0
            else None
        )

        ask_price = (
            self._to_float(ask_raw, "ask_price")
            if ask_raw is not None and float(ask_raw) > 0
            else None
        )

        if min(last_price, high_price, low_price) <= 0:
            raise MarketDataError("Ticker prices must be positive")

        if high_price < low_price:
            raise MarketDataError("Ticker high price is below low price")

        if min(quote_volume, base_volume) < 0:
            raise MarketDataError("Ticker volume cannot be negative")

        if bid_price is not None and ask_price is not None:
            if bid_price > ask_price:
                raise MarketDataError("Ticker bid price exceeds ask price")

        values = {
            "symbol": symbol,
            "last_price": last_price,
            "price_change_percent": price_change_percent,
            "quote_volume": quote_volume,
            "volume": base_volume,
            "base_volume": base_volume,
            "high_price": high_price,
            "low_price": low_price,
            "bid_price": bid_price,
            "ask_price": ask_price,
            "timestamp": int(time.time() * 1000),
        }

        aliases = {
            "price": "last_price",
            "lastPrice": "last_price",
            "change_percent": "price_change_percent",
            "volume_24h": "quote_volume",
            "quote_volume_24h": "quote_volume",
            "base_volume_24h": "base_volume",
            "high_24h": "high_price",
            "low_24h": "low_price",
        }

        try:
            return self._construct_model(
                MarketSnapshot,
                values,
                aliases=aliases,
            )
        except Exception as exc:
            raise MarketDataError(
                f"Could not build MarketSnapshot for {symbol}: {exc}"
            ) from exc

    def get_market_snapshot(self, symbol: str) -> MarketSnapshot:
        """Fetch one symbol's 24-hour ticker snapshot."""

        normalized_symbol = self._validate_symbol(symbol)

        try:
            ticker = self.client.ticker_24h(normalized_symbol)
        except Exception as exc:
            logger.exception(
                "24-hour ticker request failed for %s",
                normalized_symbol,
            )
            raise MarketDataError(
                f"Unable to retrieve ticker for {normalized_symbol}"
            ) from exc

        if isinstance(ticker, list):
            matching = [
                item for item in ticker
                if isinstance(item, dict)
                and item.get("symbol") == normalized_symbol
            ]

            if not matching:
                raise MarketDataError(
                    f"No ticker data found for {normalized_symbol}"
                )

            ticker = matching[0]

        return self._parse_ticker(normalized_symbol, ticker)

    def get_all_market_tickers(self) -> List[MarketSnapshot]:
        """
        Fetch the 24-hour ticker list and keep USDT pairs only.

        The Binance all-symbol ticker endpoint can return a large response.
        """

        try:
            raw_tickers = self.client.ticker_24h()
        except Exception as exc:
            logger.exception("Unable to retrieve all 24-hour tickers")
            raise MarketDataError(
                "Unable to retrieve Binance 24-hour ticker list"
            ) from exc

        if not isinstance(raw_tickers, list):
            raise MarketDataError(
                "Expected a list from Binance all-ticker endpoint"
            )

        snapshots: List[MarketSnapshot] = []

        for ticker in raw_tickers:
            if not isinstance(ticker, dict):
                continue

            raw_symbol = ticker.get("symbol")

            if not isinstance(raw_symbol, str):
                continue

            if not raw_symbol.endswith("USDT"):
                continue

            try:
                symbol = self._validate_symbol(raw_symbol)
                snapshots.append(self._parse_ticker(symbol, ticker))
            except Exception as exc:
                logger.warning(
                    "Skipping invalid ticker %s: %s",
                    raw_symbol,
                    exc,
                )

        return snapshots

    # ---------------------------------------------------------
    # Convenience methods
    # ---------------------------------------------------------

    def get_historical_candles(
        self,
        symbol: str,
        interval: str,
        limit: int = 300,
    ) -> List[Candle]:
        """Return closed historical candles for analysis."""

        return self.get_klines(
            symbol=symbol,
            interval=interval,
            limit=limit,
            closed_only=True,
        )

    def get_latest_candle(
        self,
        symbol: str,
        interval: str,
        include_open: bool = False,
    ) -> Optional[Candle]:
        """Return the latest available candle."""

        candles = self.get_klines(
            symbol=symbol,
            interval=interval,
            limit=2,
            closed_only=not include_open,
        )

        return candles[-1] if candles else None

    def close(self) -> None:
        """Close the HTTP client only if this service created it."""

        if self._owns_client:
            self.client.close()

    def __enter__(self) -> "MarketDataService":
        return self

    def __exit__(
        self,
        exc_type: Any,
        exc_value: Any,
        traceback: Any,
    ) -> None:
        self.close()
