
"""
File: binance_client.py
Project: Binance Spot USDT Smart Signal Scanner V4
Version: 4.0.0
Python: 3.11+

Binance public Spot API client.

No API key required.
No Futures or Margin endpoints.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Optional

import requests

from logger import get_logger
from utils import normalize_symbol, SUPPORTED_INTERVALS


# ============================================================
# CONFIGURATION
# ============================================================

BASE_URL = "https://data-api.binance.vision"

DEFAULT_TIMEOUT = 15
DEFAULT_RETRIES = 3
DEFAULT_RETRY_DELAY = 1.5

MAX_RETRY_DELAY = 30
MIN_REQUEST_INTERVAL = 0.10

USER_AGENT = "Binance-Spot-Signal-Scanner-V4/4.0.0"


# ============================================================
# EXCEPTIONS
# ============================================================

class BinanceAPIError(Exception):
    """Base exception for Binance API errors."""


class BinanceConnectionError(BinanceAPIError):
    """Network or connection failure."""


class BinanceRateLimitError(BinanceAPIError):
    """Binance rate limit or temporary IP restriction."""


class BinanceResponseError(BinanceAPIError):
    """Invalid or unexpected API response."""


# ============================================================
# CLIENT
# ============================================================

class BinanceSpotClient:
    """
    Public Binance Spot API client.

    Supported public endpoints:
    - /api/v3/ping
    - /api/v3/time
    - /api/v3/exchangeInfo
    - /api/v3/ticker/24hr
    - /api/v3/ticker/price
    - /api/v3/klines
    - /api/v3/depth
    """

    def __init__(
        self,
        base_url: str = BASE_URL,
        timeout: int = DEFAULT_TIMEOUT,
        retries: int = DEFAULT_RETRIES,
        retry_delay: float = DEFAULT_RETRY_DELAY,
        session: Optional[requests.Session] = None,
    ) -> None:

        if timeout <= 0:
            raise ValueError("Timeout must be positive.")

        if retries < 0:
            raise ValueError("Retries cannot be negative.")

        if retry_delay <= 0:
            raise ValueError("Retry delay must be positive.")

        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self.retry_delay = retry_delay

        self.session = session or requests.Session()

        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        })

        self.logger = get_logger("binance_client")

        self._request_lock = threading.Lock()
        self._last_request_time = 0.0

    # --------------------------------------------------------
    # REQUEST PACING
    # --------------------------------------------------------

    def _pace_request(self) -> None:
        """Apply a small delay between requests."""

        with self._request_lock:
            now = time.monotonic()

            elapsed = now - self._last_request_time
            remaining = MIN_REQUEST_INTERVAL - elapsed

            if remaining > 0:
                time.sleep(remaining)

            self._last_request_time = time.monotonic()

    # --------------------------------------------------------
    # RETRY DELAY
    # --------------------------------------------------------

    def _get_retry_delay(
        self,
        attempt: int,
        response: Optional[requests.Response] = None,
    ) -> float:

        if response is not None:
            retry_after = response.headers.get("Retry-After")

            if retry_after:
                try:
                    return min(
                        max(float(retry_after), 0),
                        MAX_RETRY_DELAY,
                    )
                except ValueError:
                    pass

        delay = self.retry_delay * (2 ** attempt)

        return min(delay, MAX_RETRY_DELAY)

    # --------------------------------------------------------
    # RESPONSE VALIDATION
    # --------------------------------------------------------

    @staticmethod
    def _parse_response(
        response: requests.Response,
    ) -> Any:

        try:
            data = response.json()
        except ValueError as exc:
            raise BinanceResponseError(
                "Binance returned invalid JSON."
            ) from exc

        if isinstance(data, dict) and "code" in data:
            if data.get("code", 0) < 0:
                raise BinanceResponseError(
                    f"Binance API error "
                    f"{data.get('code')}: "
                    f"{data.get('msg', 'Unknown error')}"
                )

        return data

    # --------------------------------------------------------
    # GENERIC GET REQUEST
    # --------------------------------------------------------

    def _get(
        self,
        endpoint: str,
        params: Optional[dict[str, Any]] = None,
    ) -> Any:

        if not endpoint.startswith("/api/v3/"):
            raise ValueError(
                "Only Binance Spot API v3 endpoints are permitted."
            )

        url = f"{self.base_url}{endpoint}"

        for attempt in range(self.retries + 1):

            self._pace_request()

            try:
                response = self.session.get(
                    url,
                    params=params,
                    timeout=self.timeout,
                )

            except requests.exceptions.Timeout as exc:

                self.logger.warning(
                    "Binance request timeout: %s",
                    endpoint,
                )

                if attempt >= self.retries:
                    raise BinanceConnectionError(
                        "Binance request timed out."
                    ) from exc

                time.sleep(self._get_retry_delay(attempt))
                continue

            except requests.exceptions.ConnectionError as exc:

                self.logger.warning(
                    "Binance connection failed: %s",
                    endpoint,
                )

                if attempt >= self.retries:
                    raise BinanceConnectionError(
                        "Unable to connect to Binance."
                    ) from exc

                time.sleep(self._get_retry_delay(attempt))
                continue

            except requests.exceptions.RequestException as exc:

                raise BinanceConnectionError(
                    f"Binance request failed: {exc}"
                ) from exc

            # HTTP success
            if response.status_code == 200:
                return self._parse_response(response)

            # Rate limiting or temporary IP restriction
            if response.status_code in (418, 429):

                delay = self._get_retry_delay(
                    attempt,
                    response,
                )

                self.logger.warning(
                    "Binance rate limit HTTP %s. "
                    "Retry attempt %s/%s after %.2fs",
                    response.status_code,
                    attempt + 1,
                    self.retries,
                    delay,
                )

                if attempt >= self.retries:
                    raise BinanceRateLimitError(
                        f"Binance rate limit: HTTP "
                        f"{response.status_code}"
                    )

                time.sleep(delay)
                continue

            # Temporary server errors
            if response.status_code in (500, 502, 503, 504):

                if attempt >= self.retries:
                    raise BinanceConnectionError(
                        f"Binance server error: "
                        f"HTTP {response.status_code}"
                    )

                time.sleep(
                    self._get_retry_delay(attempt)
                )
                continue

            # Other client errors are not retried
            try:
                error_data = response.json()
            except ValueError:
                error_data = response.text[:500]

            raise BinanceResponseError(
                f"HTTP {response.status_code}: "
                f"{error_data}"
            )

        raise BinanceConnectionError(
            "Binance request failed after all retries."
        )

    # --------------------------------------------------------
    # API METHODS
    # --------------------------------------------------------

    def ping(self) -> bool:
        """Check Binance API connectivity."""

        self._get("/api/v3/ping")

        return True

    def server_time(self) -> int:
        """Return Binance server time in milliseconds."""

        data = self._get("/api/v3/time")

        if not isinstance(data, dict):
            raise BinanceResponseError(
                "Invalid server time response."
            )

        timestamp = data.get("serverTime")

        if not isinstance(timestamp, int):
            raise BinanceResponseError(
                "Missing or invalid serverTime."
            )

        return timestamp

    def exchange_info(
        self,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:

        params = {}

        if symbol:
            params["symbol"] = normalize_symbol(symbol)

        data = self._get(
            "/api/v3/exchangeInfo",
            params or None,
        )

        if not isinstance(data, dict):
            raise BinanceResponseError(
                "Invalid exchangeInfo response."
            )

        return data

    def ticker_24h(
        self,
        symbol: Optional[str] = None,
    ) -> Any:

        params = {}

        if symbol:
            params["symbol"] = normalize_symbol(symbol)

        data = self._get(
            "/api/v3/ticker/24hr",
            params or None,
        )

        if not isinstance(data, (dict, list)):
            raise BinanceResponseError(
                "Invalid ticker response."
            )

        return data

    def ticker_price(
        self,
        symbol: Optional[str] = None,
    ) -> Any:

        params = {}

        if symbol:
            params["symbol"] = normalize_symbol(symbol)

        data = self._get(
            "/api/v3/ticker/price",
            params or None,
        )

        if not isinstance(data, (dict, list)):
            raise BinanceResponseError(
                "Invalid ticker price response."
            )

        return data

    def klines(
        self,
        symbol: str,
        interval: str,
        limit: int = 300,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
    ) -> list:

        normalized = normalize_symbol(symbol)

        if interval not in SUPPORTED_INTERVALS:
            raise ValueError(
                f"Unsupported interval: {interval}"
            )

        if not isinstance(limit, int) or isinstance(limit, bool):
            raise ValueError("Limit must be an integer.")

        if not 1 <= limit <= 1000:
            raise ValueError(
                "Kline limit must be between 1 and 1000."
            )

        if (
            start_time is not None
            and end_time is not None
            and start_time > end_time
        ):
            raise ValueError(
                "start_time cannot exceed end_time."
            )

        params = {
            "symbol": normalized,
            "interval": interval,
            "limit": limit,
        }

        if start_time is not None:
            params["startTime"] = int(start_time)

        if end_time is not None:
            params["endTime"] = int(end_time)

        data = self._get(
            "/api/v3/klines",
            params,
        )

        if not isinstance(data, list):
            raise BinanceResponseError(
                "Invalid kline response."
            )

        return data

    def order_book(
        self,
        symbol: str,
        limit: int = 100,
    ) -> dict[str, Any]:

        normalized = normalize_symbol(symbol)

        allowed_limits = {
            5, 10, 20, 50, 100, 500, 1000
        }

        if limit not in allowed_limits:
            raise ValueError(
                "Unsupported order book limit."
            )

        data = self._get(
            "/api/v3/depth",
            {
                "symbol": normalized,
                "limit": limit,
            },
        )

        if not isinstance(data, dict):
            raise BinanceResponseError(
                "Invalid order book response."
            )

        if "bids" not in data or "asks" not in data:
            raise BinanceResponseError(
                "Order book is missing bids or asks."
            )

        return data

    # --------------------------------------------------------
    # RESOURCE CLEANUP
    # --------------------------------------------------------

    def close(self) -> None:
        """Close the HTTP session."""

        self.session.close()

    def __enter__(self) -> "BinanceSpotClient":
        return self

    def __exit__(
        self,
        exc_type,
        exc_value,
        traceback,
    ) -> None:

        self.close()


# ============================================================
# SELF TEST
# ============================================================

if __name__ == "__main__":

    logger = get_logger("binance_client_test")

    try:
        with BinanceSpotClient() as client:

            result = client.ping()

            logger.info(
                "Binance API connectivity: %s",
                result,
            )

            server_time = client.server_time()

            logger.info(
                "Binance server time: %s",
                server_time,
            )

            logger.info(
                "Binance client self-test completed."
            )

    except BinanceAPIError as exc:

        logger.error(
            "Binance client self-test failed: %s",
            exc,
        )

        raise SystemExit(1)
