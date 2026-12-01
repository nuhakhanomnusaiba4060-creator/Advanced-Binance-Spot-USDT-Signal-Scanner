
"""
File: market_data.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.1
Formula Version: 4.0
Python: 3.11+

Purpose:
- Retrieve Binance Spot USDT market data.
- Convert Binance klines into validated Candle models.
- Exclude unfinished candles when requested.
- Convert 24-hour ticker data into MarketSnapshot models.
- Cache Binance server time briefly.

Dependencies:
- binance_client.py
- models.py
- utils.py
- logger.py

Test Status: NOT RUN
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any, Dict, List, Optional, Sequence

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
    """Raised when market data is missing or invalid."""


class MarketDataService:
    """Binance Spot USDT public market-data service."""

    SERVER_TIME_CACHE_SECONDS = 30.0

    def __init__(
        self,
        client: Optional[BinanceSpotClient] = None,
        server_time_cache_seconds: float = SERVER_TIME_CACHE_SECONDS,
    ) -> None:

        if (
            isinstance(server_time_cache_seconds, bool)
            or not math.isfinite(float(server_time_cache_seconds))
            or server_time_cache_seconds < 0
        ):
            raise ValueError(
                "server_time_cache_seconds must be non-negative."
            )

        self.client = client or BinanceSpotClient()
        self._owns_client = client is None

        self.server_time_cache_seconds = float(
            server_time_cache_seconds
        )

        self._server_time_lock = threading.Lock()
        self._cached_server_time_ms: Optional[int] = None
        self._server_time_cached_at = 0.0

    # -----------------------------------------------------
    # BASIC VALIDATION
    # -----------------------------------------------------

    @staticmethod
    def _to_float(value: Any, field_name: str) -> float:

        try:
            result = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise MarketDataError(
                f"Invalid numeric value: {field_name}"
            ) from exc

        if not math.isfinite(result):
            raise MarketDataError(
                f"Non-finite numeric value: {field_name}"
            )

        return result

    @staticmethod
    def _to_int(value: Any, field_name: str) -> int:

        try:
            result = int(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise MarketDataError(
                f"Invalid integer value: {field_name}"
            ) from exc

        return result

    @staticmethod
    def _validate_symbol(symbol: str) -> str:

        if not isinstance(symbol, str) or not symbol.strip():
            raise MarketDataError(
                "Symbol must be a non-empty string."
            )

        normalized = normalize_symbol(symbol)

        if not normalized.endswith("USDT"):
            raise MarketDataError(
                f"Only Spot USDT pairs are supported: {symbol}"
            )

        blocked = (
            "UPUSDT",
            "DOWNUSDT",
            "BULLUSDT",
            "BEARUSDT",
        )

        if normalized.endswith(blocked):
            raise MarketDataError(
                f"Leveraged token is not supported: {symbol}"
            )

        return normalized

    @staticmethod
    def _validate_interval(interval: str) -> str:

        if interval not in SUPPORTED_INTERVALS:
            raise MarketDataError(
                f"Unsupported interval: {interval}"
            )

        interval_to_seconds(interval)
        return interval

    # -----------------------------------------------------
    # BINANCE SERVER TIME
    # -----------------------------------------------------

    def get_server_time_ms(
        self,
        force_refresh: bool = False,
    ) -> int:

        now = time.monotonic()

        with self._server_time_lock:

            cache_valid = (
                self._cached_server_time_ms is not None
                and now - self._server_time_cached_at
                < self.server_time_cache_seconds
            )

            if cache_valid and not force_refresh:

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
                        "Invalid Binance server timestamp."
                    )

                self._cached_server_time_ms = server_time_ms
                self._server_time_cached_at = time.monotonic()

                return server_time_ms

            except Exception as exc:

                logger.exception(
                    "Unable to obtain Binance server time."
                )

                raise MarketDataError(
                    "Cannot verify candle closure without Binance server time."
                ) from exc

    # -----------------------------------------------------
    # KLINE CONVERSION
    # -----------------------------------------------------

    def _parse_kline(
        self,
        symbol: str,
        interval: str,
        row: Sequence[Any],
        server_time_ms: int,
    ) -> Candle:

        if not isinstance(row, (list, tuple)) or len(row) < 11:
            raise MarketDataError(
                "Malformed Binance kline row."
            )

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
            raise MarketDataError(
                "Candle prices must be positive."
            )

        if high_price < max(
            open_price,
            close_price,
            low_price,
        ):
            raise MarketDataError(
                "Invalid candle high price."
            )

        if low_price > min(
            open_price,
            close_price,
            high_price,
        ):
            raise MarketDataError(
                "Invalid candle low price."
            )

        if min(
            volume,
            quote_volume,
            trade_count,
            taker_buy_base,
            taker_buy_quote,
        ) < 0:
            raise MarketDataError(
                "Candle volume cannot be negative."
            )

        if close_time < open_time:
            raise MarketDataError(
                "Candle close time precedes open time."
            )

        is_closed = close_time < server_time_ms

        # IMPORTANT:
        # models.Candle uses `timeframe`, not `interval`.
        return Candle(
            symbol=symbol,
            timeframe=interval,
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

        normalized_symbol = self._validate_symbol(symbol)
        validated_interval = self._validate_interval(interval)

        if isinstance(limit, bool) or not isinstance(limit, int):
            raise MarketDataError(
                "Kline limit must be an integer."
            )

        if not 1 <= limit <= 1000:
            raise MarketDataError(
                "Kline limit must be between 1 and 1000."
            )

        if current_time_ms is None:
            server_time_ms = self.get_server_time_ms()
        else:
            server_time_ms = self._to_int(
                current_time_ms,
                "current_time_ms",
            )

            if server_time_ms <= 0:
                raise MarketDataError(
                    "current_time_ms must be positive."
                )

        try:
            raw_klines = self.client.klines(
                symbol=normalized_symbol,
                interval=validated_interval,
                limit=limit,
            )

        except Exception as exc:

            logger.exception(
                "Kline request failed for %s %s",
                normalized_symbol,
                validated_interval,
            )

            raise MarketDataError(
                f"Unable to retrieve klines for {normalized_symbol}."
            ) from exc

        if not isinstance(raw_klines, list):
            raise MarketDataError(
                "Binance klines response is not a list."
            )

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
                candle
                for candle in candles
                if candle.is_closed
            ]

        if not candles:
            logger.warning(
                "No valid %s candles for %s",
                validated_interval,
                normalized_symbol,
            )

        return candles

    # -----------------------------------------------------
    # TICKER CONVERSION
    # -----------------------------------------------------

    @staticmethod
    def _first_present(
        data: Dict[str, Any],
        names: Sequence[str],
        default: Any = None,
    ) -> Any:

        for name in names:

            if name in data and data[name] is not None:
                return data[name]

        return default

    def _parse_ticker(
        self,
        symbol: str,
        ticker: Dict[str, Any],
    ) -> MarketSnapshot:

        if not isinstance(ticker, dict):
            raise MarketDataError(
                "Ticker response must be a dictionary."
            )

        last_price = self._to_float(
            self._first_present(
                ticker,
                ("lastPrice", "last_price", "price"),
            ),
            "last_price",
        )

        change_percent = self._to_float(
            self._first_present(
                ticker,
                (
                    "priceChangePercent",
                    "price_change_percent_24h",
                    "price_change_percent",
                ),
                0,
            ),
            "price_change_percent_24h",
        )

        quote_volume = self._to_float(
            self._first_present(
                ticker,
                ("quoteVolume", "quote_volume_24h", "quote_volume"),
                0,
            ),
            "quote_volume_24h",
        )

        base_volume = self._to_float(
            self._first_present(
                ticker,
                ("volume", "baseVolume", "base_volume_24h"),
                0,
            ),
            "base_volume_24h",
        )

        high_price = self._to_float(
            self._first_present(
                ticker,
                ("highPrice", "high_24h", "high_price"),
            ),
            "high_24h",
        )

        low_price = self._to_float(
            self._first_present(
                ticker,
                ("lowPrice", "low_24h", "low_price"),
            ),
            "low_24h",
        )

        bid_raw = self._first_present(
            ticker,
            ("bidPrice", "bid_price"),
        )

        ask_raw = self._first_present(
            ticker,
            ("askPrice", "ask_price"),
        )

        bid_price = None
        ask_price = None

        if bid_raw is not None:

            candidate_bid = self._to_float(
                bid_raw,
                "bid_price",
            )

            if candidate_bid > 0:
                bid_price = candidate_bid

        if ask_raw is not None:

            candidate_ask = self._to_float(
                ask_raw,
                "ask_price",
            )

            if candidate_ask > 0:
                ask_price = candidate_ask

        if min(
            last_price,
            high_price,
            low_price,
        ) <= 0:
            raise MarketDataError(
                "Ticker prices must be positive."
            )

        if high_price < low_price:
            raise MarketDataError(
                "Ticker high price is below low price."
            )

        if min(quote_volume, base_volume) < 0:
            raise MarketDataError(
                "Ticker volume cannot be negative."
            )

        if (
            bid_price is not None
            and ask_price is not None
            and bid_price > ask_price
        ):
            raise MarketDataError(
                "Ticker bid price exceeds ask price."
            )

        # IMPORTANT:
        # Field names match models.MarketSnapshot exactly.
        try:
            return MarketSnapshot(
                symbol=symbol,
                last_price=last_price,
                price_change_percent_24h=change_percent,
                quote_volume_24h=quote_volume,
                base_volume_24h=base_volume,
                high_24h=high_price,
                low_24h=low_price,
                bid_price=bid_price,
                ask_price=ask_price,
            )

        except Exception as exc:

            raise MarketDataError(
                f"Could not build MarketSnapshot for {symbol}: {exc}"
            ) from exc

    def get_market_snapshot(
        self,
        symbol: str,
    ) -> MarketSnapshot:

        normalized_symbol = self._validate_symbol(symbol)

        try:
            ticker = self.client.ticker_24h(
                normalized_symbol
            )

        except Exception as exc:

            logger.exception(
                "Ticker request failed for %s",
                normalized_symbol,
            )

            raise MarketDataError(
                f"Unable to retrieve ticker for {normalized_symbol}."
            ) from exc

        if isinstance(ticker, list):

            matching = [
                item
                for item in ticker
                if isinstance(item, dict)
                and item.get("symbol") == normalized_symbol
            ]

            if not matching:
                raise MarketDataError(
                    f"No ticker found for {normalized_symbol}."
                )

            ticker = matching[0]

        return self._parse_ticker(
            normalized_symbol,
            ticker,
        )

    def get_all_market_tickers(self) -> List[MarketSnapshot]:

        try:
            raw_tickers = self.client.ticker_24h()

        except Exception as exc:

            logger.exception(
                "Unable to retrieve all market tickers."
            )

            raise MarketDataError(
                "Unable to retrieve Binance ticker list."
            ) from exc

        if not isinstance(raw_tickers, list):
            raise MarketDataError(
                "Expected a list from Binance all-ticker endpoint."
            )

        snapshots = []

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

                snapshots.append(
                    self._parse_ticker(symbol, ticker)
                )

            except Exception as exc:

                logger.warning(
                    "Skipping invalid ticker %s: %s",
                    raw_symbol,
                    exc,
                )

        return snapshots

    # -----------------------------------------------------
    # CONVENIENCE METHODS
    # -----------------------------------------------------

    def get_historical_candles(
        self,
        symbol: str,
        interval: str,
        limit: int = 300,
    ) -> List[Candle]:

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

        candles = self.get_klines(
            symbol=symbol,
            interval=interval,
            limit=2,
            closed_only=not include_open,
        )

        return candles[-1] if candles else None

    def close(self) -> None:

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


__all__ = [
    "MarketDataError",
    "MarketDataService",
]
