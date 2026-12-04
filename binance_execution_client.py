
"""
File: binance_execution_client.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.1.0

Purpose:
- Binance Spot Testnet API client.
- Correctly sign GET query parameters.
- Retrieve actual account, order and trade information.
- Retrieve individual fills and commissions through myTrades.
- Never retry order-submission requests.
- Reject production endpoints.
- Spot only: no Futures, Margin or Short.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from decimal import Decimal
from typing import Any, Optional
from urllib.parse import urlencode

import requests

from execution_config import ExecutionConfig


logger = logging.getLogger(__name__)

TESTNET_BASE_URL = "https://testnet.binance.vision"
API_VERSION = "/api/v3"


class BinanceExecutionError(Exception):
    """Base exception for Binance execution errors."""


class BinanceAPIError(BinanceExecutionError):
    """Binance returned an API error."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        error_code: Optional[int] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code


class BinanceExecutionClient:
    """
    Safe Binance Spot Testnet API client.

    Signed GET requests use query parameters.
    Signed POST/DELETE requests use form data.
    Order submission is never automatically retried.
    """

    def __init__(
        self,
        config: ExecutionConfig,
        session: Optional[requests.Session] = None,
    ):
        self.config = config
        self.session = session or requests.Session()

        self.api_key = str(
            getattr(config, "api_key", "") or ""
        ).strip()

        self.api_secret = str(
            getattr(config, "api_secret", "") or ""
        ).strip()

        self.timeout = float(
            getattr(config, "timeout_seconds", 15)
        )

        self.recv_window = int(
            getattr(config, "recv_window", 5000)
        )

        self.base_url = TESTNET_BASE_URL
        self.time_offset_ms = 0

        self._validate_configuration()

        self.session.headers.update({
            "X-MBX-APIKEY": self.api_key
        })

    # ---------------------------------------------------------
    # Configuration and safety
    # ---------------------------------------------------------

    def _validate_configuration(self) -> None:
        if hasattr(self.config, "validate"):
            self.config.validate()

        testnet = getattr(self.config, "testnet", True)

        if not testnet:
            raise BinanceExecutionError(
                "Production endpoint is prohibited."
            )

        configured_url = getattr(
            self.config, "base_url", TESTNET_BASE_URL
        )

        if callable(configured_url):
            configured_url = configured_url()

        if configured_url:
            normalized = str(configured_url).rstrip("/")

            if normalized != TESTNET_BASE_URL:
                raise BinanceExecutionError(
                    "Only Binance Spot Testnet is permitted."
                )

        if not self.api_key or not self.api_secret:
            raise BinanceExecutionError(
                "Binance Testnet API credentials are missing."
            )

    def _require_execution(self) -> None:
        if hasattr(self.config, "validate"):
            self.config.validate()

        if getattr(self.config, "kill_switch", True):
            raise BinanceExecutionError(
                "Execution blocked: kill switch is enabled."
            )

        if not getattr(
            self.config, "enable_order_execution", False
        ):
            raise BinanceExecutionError(
                "Order execution is disabled."
            )

        if not getattr(self.config, "testnet", True):
            raise BinanceExecutionError(
                "Production execution is prohibited."
            )

    def _validate_symbol(self, symbol: str) -> str:
        symbol = str(symbol).upper().strip()

        if not symbol or not symbol.isalnum():
            raise ValueError("Invalid trading symbol.")

        return symbol

    # ---------------------------------------------------------
    # Time synchronization
    # ---------------------------------------------------------

    def get_server_time(self) -> int:
        response = self.session.get(
            f"{self.base_url}{API_VERSION}/time",
            timeout=self.timeout,
        )

        self._raise_for_response(response)

        return int(response.json()["serverTime"])

    def sync_time(self) -> int:
        local_before = int(time.time() * 1000)
        server_time = self.get_server_time()
        local_after = int(time.time() * 1000)

        midpoint = (local_before + local_after) // 2

        self.time_offset_ms = server_time - midpoint

        return self.time_offset_ms

    def _timestamp(self) -> int:
        return int(time.time() * 1000) + self.time_offset_ms

    # ---------------------------------------------------------
    # Request signing
    # ---------------------------------------------------------

    def _signed_params(
        self,
        params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:

        result = dict(params or {})

        result["recvWindow"] = self.recv_window
        result["timestamp"] = self._timestamp()

        query_string = urlencode(result, doseq=True)

        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        result["signature"] = signature

        return result

    @staticmethod
    def _raise_for_response(
        response: requests.Response,
    ) -> None:

        try:
            payload = response.json()
        except ValueError:
            payload = {}

        if not response.ok:
            message = payload.get(
                "msg",
                f"HTTP error {response.status_code}",
            )

            error_code = payload.get("code")

            raise BinanceAPIError(
                str(message),
                status_code=response.status_code,
                error_code=error_code,
            )

    def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[dict[str, Any]] = None,
        signed: bool = False,
        order_submission: bool = False,
    ) -> Any:

        method = method.upper()

        if method not in {"GET", "POST", "DELETE"}:
            raise ValueError("Unsupported HTTP method.")

        if order_submission:
            self._require_execution()

        request_params = dict(params or {})

        if signed:
            request_params = self._signed_params(request_params)

        url = f"{self.base_url}{API_VERSION}{endpoint}"

        # Critical correction:
        # Binance signed GET parameters must be in the URL query.
        if method == "GET":
            response = self.session.get(
                url,
                params=request_params,
                timeout=self.timeout,
            )

        # POST and DELETE use form-encoded request data.
        elif method == "POST":
            response = self.session.post(
                url,
                data=request_params,
                timeout=self.timeout,
            )

        else:
            response = self.session.delete(
                url,
                data=request_params,
                timeout=self.timeout,
            )

        self._raise_for_response(response)

        if response.status_code == 204 or not response.content:
            return {}

        return response.json()

    # ---------------------------------------------------------
    # Public market endpoints
    # ---------------------------------------------------------

    def ping(self) -> bool:
        self._request("GET", "/ping")
        return True

    def get_exchange_info(
        self,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:

        params = {}

        if symbol:
            params["symbol"] = self._validate_symbol(symbol)

        return self._request(
            "GET",
            "/exchangeInfo",
            params=params,
        )

    def get_ticker_price(
        self,
        symbol: str,
    ) -> dict[str, Any]:

        return self._request(
            "GET",
            "/ticker/price",
            params={
                "symbol": self._validate_symbol(symbol)
            },
        )

    # ---------------------------------------------------------
    # Account endpoints
    # ---------------------------------------------------------

    def get_account(self) -> dict[str, Any]:
        return self._request(
            "GET",
            "/account",
            signed=True,
        )

    def get_free_balance(self, asset: str) -> Decimal:
        asset = str(asset).upper().strip()

        account = self.get_account()

        for balance in account.get("balances", []):
            if balance.get("asset") == asset:
                return Decimal(str(balance.get("free", "0")))

        return Decimal("0")

    # ---------------------------------------------------------
    # Order endpoints
    # ---------------------------------------------------------

    def get_order(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
    ) -> dict[str, Any]:

        params: dict[str, Any] = {
            "symbol": self._validate_symbol(symbol)
        }

        if order_id is not None:
            params["orderId"] = int(order_id)

        elif orig_client_order_id:
            params["origClientOrderId"] = str(
                orig_client_order_id
            )

        else:
            raise ValueError(
                "order_id or orig_client_order_id is required."
            )

        return self._request(
            "GET",
            "/order",
            params=params,
            signed=True,
        )

    def get_open_orders(
        self,
        symbol: Optional[str] = None,
    ) -> list[dict[str, Any]]:

        params = {}

        if symbol:
            params["symbol"] = self._validate_symbol(symbol)

        return self._request(
            "GET",
            "/openOrders",
            params=params,
            signed=True,
        )

    def cancel_order(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        orig_client_order_id: Optional[str] = None,
    ) -> dict[str, Any]:

        params: dict[str, Any] = {
            "symbol": self._validate_symbol(symbol)
        }

        if order_id is not None:
            params["orderId"] = int(order_id)

        elif orig_client_order_id:
            params["origClientOrderId"] = str(
                orig_client_order_id
            )

        else:
            raise ValueError(
                "Order identifier is required."
            )

        return self._request(
            "DELETE",
            "/order",
            params=params,
            signed=True,
        )

    # ---------------------------------------------------------
    # Actual trade fills and commissions
    # ---------------------------------------------------------

    def get_my_trades(
        self,
        symbol: str,
        order_id: Optional[int] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """
        Retrieve actual account trades for a symbol.

        Each trade includes:
        - price
        - qty
        - quoteQty
        - commission
        - commissionAsset
        - orderId
        - isBuyer
        - isMaker

        This endpoint is required for accurate fill-fee accounting.
        """

        symbol = self._validate_symbol(symbol)

        if not 1 <= int(limit) <= 1000:
            raise ValueError("limit must be between 1 and 1000.")

        params: dict[str, Any] = {
            "symbol": symbol,
            "limit": int(limit),
        }

        if order_id is not None:
            params["orderId"] = int(order_id)

        if start_time is not None:
            params["startTime"] = int(start_time)

        if end_time is not None:
            params["endTime"] = int(end_time)

        result = self._request(
            "GET",
            "/myTrades",
            params=params,
            signed=True,
        )

        if not isinstance(result, list):
            raise BinanceExecutionError(
                "Unexpected myTrades response."
            )

        return result

    def get_order_trades(
        self,
        symbol: str,
        order_id: int,
    ) -> list[dict[str, Any]]:

        return self.get_my_trades(
            symbol=symbol,
            order_id=order_id,
            limit=1000,
        )

    # ---------------------------------------------------------
    # Spot order submission
    # ---------------------------------------------------------

    def market_buy(
        self,
        symbol: str,
        quote_order_qty: str | Decimal,
        client_order_id: Optional[str] = None,
    ) -> dict[str, Any]:

        self._require_execution()

        params: dict[str, Any] = {
            "symbol": self._validate_symbol(symbol),
            "side": "BUY",
            "type": "MARKET",
            "quoteOrderQty": str(quote_order_qty),
            "newOrderRespType": "FULL",
        }

        if client_order_id:
            params["newClientOrderId"] = str(client_order_id)

        return self._request(
            "POST",
            "/order",
            params=params,
            signed=True,
            order_submission=True,
        )

    def market_sell(
        self,
        symbol: str,
        quantity: str | Decimal,
        client_order_id: Optional[str] = None,
    ) -> dict[str, Any]:

        self._require_execution()

        params: dict[str, Any] = {
            "symbol": self._validate_symbol(symbol),
            "side": "SELL",
            "type": "MARKET",
            "quantity": str(quantity),
            "newOrderRespType": "FULL",
        }

        if client_order_id:
            params["newClientOrderId"] = str(client_order_id)

        return self._request(
            "POST",
            "/order",
            params=params,
            signed=True,
            order_submission=True,
        )

    # ---------------------------------------------------------
    # Compatibility aliases
    # ---------------------------------------------------------

    def get_ticker(self, symbol: str) -> dict[str, Any]:
        return self.get_ticker_price(symbol)

    def get_balance(self, asset: str) -> Decimal:
        return self.get_free_balance(asset)
