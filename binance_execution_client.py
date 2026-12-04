
"""
File: binance_execution_client.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0

Purpose:
- Binance Spot Testnet API client.
- Signed API authentication using HMAC SHA256.
- Server-time synchronization.
- Account balance and exchange information.
- Spot MARKET BUY/SELL order submission.
- Order status and cancellation.
- No Futures, Margin or Short Selling.
- Never automatically retries an order submission.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time

from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

import requests

from execution_config import (
    EXECUTION_CONFIG,
    ExecutionConfig,
)


logger = logging.getLogger(__name__)


class BinanceExecutionError(Exception):
    """Base exception for Binance execution errors."""


class BinanceAuthenticationError(BinanceExecutionError):
    """Authentication or API permission error."""


class BinanceAPIError(BinanceExecutionError):
    """Binance API returned an error."""


class BinanceSafetyError(BinanceExecutionError):
    """Execution blocked by safety configuration."""


class BinanceExecutionClient:
    """
    Binance Spot Testnet execution client.

    IMPORTANT:
    - Testnet endpoint only.
    - Production endpoint is prohibited.
    - Order POST requests are never automatically retried.
    """

    BASE_URL = "https://testnet.binance.vision"

    LEVERAGED_SUFFIXES = (
        "UPUSDT",
        "DOWNUSDT",
        "BULLUSDT",
        "BEARUSDT",
    )

    def __init__(
        self,
        config: ExecutionConfig = EXECUTION_CONFIG,
        session: requests.Session | None = None,
    ) -> None:

        self.config = config
        self.session = session or requests.Session()

        self.base_url = self.BASE_URL
        self.time_offset_ms = 0
        self._time_synced = False

        self.session.headers.update({
            "User-Agent": "V4-Spot-Execution-Client/1.0.0"
        })

        # Never permit a production endpoint.
        if not self.config.TESTNET:
            raise BinanceSafetyError(
                "Production endpoint is prohibited."
            )

        if self.config.base_url != self.BASE_URL:
            raise BinanceSafetyError(
                "Invalid Binance Testnet endpoint."
            )

    # ---------------------------------------------------------
    # SAFETY
    # ---------------------------------------------------------

    def _require_execution(self) -> None:
        """Validate execution permissions before signed actions."""

        self.config.validate()

        if not self.config.TESTNET:
            raise BinanceSafetyError(
                "Only Binance Spot Testnet is permitted."
            )

        if not self.config.ENABLE_ORDER_EXECUTION:
            raise BinanceSafetyError(
                "Order execution is disabled."
            )

        if self.config.KILL_SWITCH:
            raise BinanceSafetyError(
                "Execution blocked: Kill Switch is ON."
            )

        if not self.config.API_KEY:
            raise BinanceAuthenticationError(
                "BINANCE_API_KEY is missing."
            )

        if not self.config.API_SECRET:
            raise BinanceAuthenticationError(
                "BINANCE_API_SECRET is missing."
            )

        if (
            self.config.ALLOW_FUTURES
            or self.config.ALLOW_MARGIN
            or self.config.ALLOW_SHORT_SELLING
        ):
            raise BinanceSafetyError(
                "Only Spot BUY/SELL is permitted."
            )

    @classmethod
    def _validate_symbol(cls, symbol: str) -> str:
        """Allow USDT Spot pairs and reject leveraged tokens."""

        if not isinstance(symbol, str):
            raise BinanceSafetyError("Invalid symbol.")

        symbol = symbol.strip().upper()

        if not symbol.endswith("USDT"):
            raise BinanceSafetyError(
                "Only USDT trading pairs are permitted."
            )

        if not symbol[:-4]:
            raise BinanceSafetyError("Invalid symbol.")

        if any(
            symbol.endswith(suffix)
            for suffix in cls.LEVERAGED_SUFFIXES
        ):
            raise BinanceSafetyError(
                "Leveraged tokens are not permitted."
            )

        if not symbol.isalnum():
            raise BinanceSafetyError(
                "Invalid symbol characters."
            )

        return symbol

    @staticmethod
    def _decimal_string(value: Any) -> str:
        """Convert a positive numeric value into a safe string."""

        try:
            number = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise BinanceSafetyError(
                "Invalid order quantity or price."
            )

        if not number.is_finite() or number <= 0:
            raise BinanceSafetyError(
                "Order value must be greater than zero."
            )

        return format(number, "f")

    # ---------------------------------------------------------
    # HTTP
    # ---------------------------------------------------------

    def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        signed: bool = False,
        retry_safe: bool = False,
    ) -> dict[str, Any] | list[Any]:

        method = method.upper()
        params = dict(params or {})

        if signed:
            self._require_execution()

            if not self._time_synced:
                self.sync_server_time()

            params["timestamp"] = (
                int(time.time() * 1000)
                + self.time_offset_ms
            )

            params["recvWindow"] = self.config.RECV_WINDOW

        url = self.base_url + endpoint
        headers: dict[str, str] = {}

        if signed:
            headers["X-MBX-APIKEY"] = self.config.API_KEY

            query_string = urlencode(params, doseq=True)

            signature = hmac.new(
                self.config.API_SECRET.encode("utf-8"),
                query_string.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()

            encoded_data = (
                query_string + "&signature=" + signature
            )
        else:
            encoded_data = None

        attempts = (
            max(1, self.config.MAX_RETRIES)
            if retry_safe and method == "GET"
            else 1
        )

        last_error: Exception | None = None

        for attempt in range(attempts):

            try:

                if signed or method in {"POST", "DELETE", "PUT"}:

                    response = self.session.request(
                        method=method,
                        url=url,
                        data=encoded_data,
                        headers=headers,
                        timeout=self.config.REQUEST_TIMEOUT,
                    )

                else:

                    response = self.session.request(
                        method=method,
                        url=url,
                        params=params,
                        headers=headers,
                        timeout=self.config.REQUEST_TIMEOUT,
                    )

                try:
                    payload = response.json()
                except ValueError:
                    payload = {
                        "msg": response.text[:500]
                    }

                if response.status_code >= 400:

                    code = (
                        payload.get("code")
                        if isinstance(payload, dict)
                        else None
                    )

                    message = (
                        payload.get("msg", "Unknown Binance error")
                        if isinstance(payload, dict)
                        else "Unknown Binance error"
                    )

                    if code in (-2014, -2015):
                        raise BinanceAuthenticationError(
                            f"Binance authentication failed: {message}"
                        )

                    raise BinanceAPIError(
                        f"HTTP {response.status_code}; "
                        f"Code: {code}; Message: {message}"
                    )

                if not isinstance(payload, (dict, list)):
                    raise BinanceAPIError(
                        "Unexpected Binance response format."
                    )

                return payload

            except BinanceExecutionError:
                raise

            except requests.RequestException as exc:

                last_error = exc

                if attempt + 1 >= attempts:
                    break

                time.sleep(min(2 ** attempt, 5))

        raise BinanceExecutionError(
            f"Binance request failed: {last_error}"
        )

    # ---------------------------------------------------------
    # PUBLIC MARKET DATA
    # ---------------------------------------------------------

    def ping(self) -> dict[str, Any]:
        """Check Binance Spot Testnet connectivity."""

        return self._request(
            "GET",
            "/api/v3/ping",
            retry_safe=True,
        )

    def get_server_time(self) -> dict[str, Any]:
        """Get Binance server time."""

        return self._request(
            "GET",
            "/api/v3/time",
            retry_safe=True,
        )

    def sync_server_time(self) -> int:
        """Calculate local clock offset from Binance server time."""

        before = int(time.time() * 1000)

        result = self.get_server_time()

        after = int(time.time() * 1000)

        server_time = int(result["serverTime"])
        local_midpoint = (before + after) // 2

        self.time_offset_ms = (
            server_time - local_midpoint
        )

        self._time_synced = True

        logger.info(
            "Binance server time synchronized. Offset: %s ms",
            self.time_offset_ms,
        )

        return self.time_offset_ms

    def get_exchange_info(
        self,
        symbol: str | None = None,
    ) -> dict[str, Any]:

        params: dict[str, Any] = {}

        if symbol:
            params["symbol"] = self._validate_symbol(symbol)

        return self._request(
            "GET",
            "/api/v3/exchangeInfo",
            params=params,
            retry_safe=True,
        )

    def get_ticker_price(
        self,
        symbol: str,
    ) -> dict[str, Any]:

        symbol = self._validate_symbol(symbol)

        return self._request(
            "GET",
            "/api/v3/ticker/price",
            params={"symbol": symbol},
            retry_safe=True,
        )

    # ---------------------------------------------------------
    # ACCOUNT
    # ---------------------------------------------------------

    def get_account(self) -> dict[str, Any]:
        """Retrieve Spot account balances."""

        return self._request(
            "GET",
            "/api/v3/account",
            signed=True,
            retry_safe=True,
        )

    def get_free_balance(self, asset: str) -> Decimal:
        """Return available free balance for an asset."""

        if not isinstance(asset, str) or not asset.isalnum():
            raise BinanceSafetyError("Invalid asset name.")

        account = self.get_account()

        for balance in account.get("balances", []):

            if balance.get("asset") == asset.upper():

                return Decimal(
                    str(balance.get("free", "0"))
                )

        return Decimal("0")

    # ---------------------------------------------------------
    # ORDER SUBMISSION
    # ---------------------------------------------------------

    def create_market_buy_order(
        self,
        symbol: str,
        quote_order_qty: str | int | float | Decimal,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        """
        Submit a Spot MARKET BUY using USDT quote quantity.

        No automatic retry is performed.
        """

        symbol = self._validate_symbol(symbol)

        quote_qty = self._decimal_string(
            quote_order_qty
        )

        params: dict[str, Any] = {
            "symbol": symbol,
            "side": "BUY",
            "type": "MARKET",
            "quoteOrderQty": quote_qty,
            "newOrderRespType": "FULL",
        }

        if client_order_id:
            params["newClientOrderId"] = client_order_id

        return self._request(
            "POST",
            "/api/v3/order",
            params=params,
            signed=True,
            retry_safe=False,
        )

    def create_market_sell_order(
        self,
        symbol: str,
        quantity: str | int | float | Decimal,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:
        """
        Submit a Spot MARKET SELL using base-asset quantity.

        No automatic retry is performed.
        """

        symbol = self._validate_symbol(symbol)

        order_qty = self._decimal_string(quantity)

        params: dict[str, Any] = {
            "symbol": symbol,
            "side": "SELL",
            "type": "MARKET",
            "quantity": order_qty,
            "newOrderRespType": "FULL",
        }

        if client_order_id:
            params["newClientOrderId"] = client_order_id

        return self._request(
            "POST",
            "/api/v3/order",
            params=params,
            signed=True,
            retry_safe=False,
        )

    # ---------------------------------------------------------
    # ORDER STATUS
    # ---------------------------------------------------------

    def get_order(
        self,
        symbol: str,
        order_id: int | str | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:

        symbol = self._validate_symbol(symbol)

        if order_id is None and not client_order_id:
            raise BinanceSafetyError(
                "order_id or client_order_id is required."
            )

        params: dict[str, Any] = {
            "symbol": symbol,
        }

        if order_id is not None:
            params["orderId"] = order_id
        else:
            params["origClientOrderId"] = client_order_id

        return self._request(
            "GET",
            "/api/v3/order",
            params=params,
            signed=True,
            retry_safe=True,
        )

    def get_open_orders(
        self,
        symbol: str | None = None,
    ) -> list[Any]:

        params: dict[str, Any] = {}

        if symbol:
            params["symbol"] = self._validate_symbol(symbol)

        result = self._request(
            "GET",
            "/api/v3/openOrders",
            params=params,
            signed=True,
            retry_safe=True,
        )

        if not isinstance(result, list):
            raise BinanceAPIError(
                "Unexpected open-orders response."
            )

        return result

    # ---------------------------------------------------------
    # ORDER CANCELLATION
    # ---------------------------------------------------------

    def cancel_order(
        self,
        symbol: str,
        order_id: int | str | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:

        symbol = self._validate_symbol(symbol)

        if order_id is None and not client_order_id:
            raise BinanceSafetyError(
                "order_id or client_order_id is required."
            )

        params: dict[str, Any] = {
            "symbol": symbol,
        }

        if order_id is not None:
            params["orderId"] = order_id
        else:
            params["origClientOrderId"] = client_order_id

        # DELETE is deliberately never retried.
        return self._request(
            "DELETE",
            "/api/v3/order",
            params=params,
            signed=True,
            retry_safe=False,
        )


__all__ = [
    "BinanceExecutionClient",
    "BinanceExecutionError",
    "BinanceAuthenticationError",
    "BinanceAPIError",
    "BinanceSafetyError",
]
