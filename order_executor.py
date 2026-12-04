
"""
File: order_executor.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0

Purpose:
- Execute approved Binance Spot BUY signals on Testnet.
- Validate signal quality and order size.
- Check available USDT balance.
- Enforce maximum position allocation.
- Prevent duplicate order submissions.
- Reconcile uncertain submissions using client order ID.
- Never automatically resubmit an uncertain BUY order.
- No Futures, Margin, Short Selling or production execution.
"""

from __future__ import annotations

import hashlib
import logging
import re

from decimal import Decimal, InvalidOperation
from typing import Any

from binance_execution_client import (
    BinanceAPIError,
    BinanceExecutionClient,
    BinanceExecutionError,
    BinanceSafetyError,
)


logger = logging.getLogger(__name__)


class OrderExecutionError(Exception):
    """Order executor error."""


class OrderExecutor:

    APPROVED_SIGNAL_TYPES = {
        "STRONG_BUY",
        "EXCELLENT_BUY",
    }

    TERMINAL_STATUSES = {
        "FILLED",
        "CANCELED",
        "REJECTED",
        "EXPIRED",
        "EXPIRED_IN_MATCH",
    }

    def __init__(
        self,
        client: BinanceExecutionClient,
        max_position_usdt: str | int | float = "50",
        min_order_usdt: str | int | float = "5",
    ) -> None:

        self.client = client

        self.max_position_usdt = self._decimal(
            max_position_usdt,
            "max_position_usdt",
        )

        self.min_order_usdt = self._decimal(
            min_order_usdt,
            "min_order_usdt",
        )

        if self.max_position_usdt < self.min_order_usdt:
            raise ValueError(
                "Maximum position must be greater than "
                "or equal to minimum order size."
            )

    # ---------------------------------------------------------
    # VALIDATION
    # ---------------------------------------------------------

    @staticmethod
    def _decimal(value: Any, field: str) -> Decimal:

        try:
            result = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise OrderExecutionError(
                f"Invalid numeric value: {field}"
            )

        if not result.is_finite():
            raise OrderExecutionError(
                f"Non-finite numeric value: {field}"
            )

        return result

    @staticmethod
    def _signal_value(signal: Any, key: str) -> Any:

        if isinstance(signal, dict):
            return signal.get(key)

        return getattr(signal, key, None)

    def _validate_signal(self, signal: Any) -> tuple[str, str, str]:

        signal_type = self._signal_value(
            signal,
            "signal_type",
        )

        if signal_type is None:
            signal_type = self._signal_value(
                signal,
                "type",
            )

        if signal_type is None:
            signal_type = self._signal_value(
                signal,
                "signal",
            )

        signal_type = str(
            getattr(signal_type, "value", signal_type)
        ).upper()

        if signal_type not in self.APPROVED_SIGNAL_TYPES:
            raise BinanceSafetyError(
                f"Signal not approved for execution: {signal_type}"
            )

        symbol = self._signal_value(signal, "symbol")

        if not symbol:
            raise OrderExecutionError(
                "Signal symbol is missing."
            )

        symbol = self.client._validate_symbol(symbol)

        side = self._signal_value(signal, "side")

        if side is not None:
            side = str(
                getattr(side, "value", side)
            ).upper()

            if side != "BUY":
                raise BinanceSafetyError(
                    "Only BUY signals are accepted."
                )

        signal_id = (
            self._signal_value(signal, "signal_id")
            or self._signal_value(signal, "id")
        )

        if not signal_id:
            raise OrderExecutionError(
                "A stable signal_id is required."
            )

        return symbol, signal_type, str(signal_id)

    # ---------------------------------------------------------
    # CLIENT ORDER ID
    # ---------------------------------------------------------

    @staticmethod
    def _make_client_order_id(
        symbol: str,
        signal_id: str,
    ) -> str:

        raw = f"V4:{symbol}:{signal_id}"

        digest = hashlib.sha256(
            raw.encode("utf-8")
        ).hexdigest()[:30]

        return f"V4{digest}"

    # ---------------------------------------------------------
    # EXCHANGE FILTERS
    # ---------------------------------------------------------

    def _get_min_notional(self, symbol: str) -> Decimal:

        info = self.client.get_exchange_info(symbol)

        symbols = info.get("symbols", [])

        if not symbols:
            raise OrderExecutionError(
                f"Exchange information missing for {symbol}."
            )

        item = symbols[0]

        if item.get("status") != "TRADING":
            raise BinanceSafetyError(
                f"{symbol} is not currently trading."
            )

        if item.get("quoteAsset") != "USDT":
            raise BinanceSafetyError(
                "Only USDT quote assets are permitted."
            )

        if item.get("isSpotTradingAllowed") is False:
            raise BinanceSafetyError(
                "Spot trading is disabled for this symbol."
            )

        minimum = Decimal("0")

        for exchange_filter in item.get("filters", []):

            filter_type = exchange_filter.get("filterType")

            if filter_type in {
                "MIN_NOTIONAL",
                "NOTIONAL",
            }:

                value = exchange_filter.get(
                    "minNotional",
                    "0",
                )

                minimum = max(
                    minimum,
                    Decimal(str(value)),
                )

        return minimum

    # ---------------------------------------------------------
    # BALANCE AND ORDER SIZE
    # ---------------------------------------------------------

    def _validate_order_amount(
        self,
        quote_amount: Any,
        minimum_exchange_notional: Decimal,
    ) -> Decimal:

        amount = self._decimal(
            quote_amount,
            "quote_amount",
        )

        if amount <= 0:
            raise OrderExecutionError(
                "Order amount must be positive."
            )

        if amount < self.min_order_usdt:
            raise BinanceSafetyError(
                "Order amount is below configured minimum."
            )

        if amount > self.max_position_usdt:
            raise BinanceSafetyError(
                "Order exceeds maximum position limit."
            )

        if amount < minimum_exchange_notional:
            raise BinanceSafetyError(
                "Order amount is below Binance minimum notional."
            )

        return amount

    def _check_usdt_balance(self, amount: Decimal) -> Decimal:

        free_balance = self.client.get_free_balance("USDT")

        if free_balance < amount:
            raise BinanceSafetyError(
                f"Insufficient USDT balance. "
                f"Required: {amount}; Available: {free_balance}"
            )

        return free_balance

    # ---------------------------------------------------------
    # EXISTING ORDER CHECK
    # ---------------------------------------------------------

    def _find_existing_order(
        self,
        symbol: str,
        client_order_id: str,
    ) -> dict[str, Any] | None:

        try:

            return self.client.get_order(
                symbol=symbol,
                client_order_id=client_order_id,
            )

        except BinanceAPIError as exc:

            # Binance -2013 means order does not exist.
            if "-2013" in str(exc):
                return None

            raise

    # ---------------------------------------------------------
    # ORDER EXECUTION
    # ---------------------------------------------------------

    def execute_market_buy(
        self,
        signal: Any,
        quote_amount: Any,
    ) -> dict[str, Any]:
        """
        Execute an approved MARKET BUY on Spot Testnet.

        An uncertain POST response is reconciled by querying
        the original client order ID. It is never resubmitted.
        """

        # Check execution safety first.
        self.client._require_execution()

        symbol, signal_type, signal_id = (
            self._validate_signal(signal)
        )

        client_order_id = self._make_client_order_id(
            symbol,
            signal_id,
        )

        # Check for an already existing order.
        existing_order = self._find_existing_order(
            symbol,
            client_order_id,
        )

        if existing_order is not None:

            return {
                "success": True,
                "duplicate_prevented": True,
                "execution_status": "EXISTING_ORDER_FOUND",
                "symbol": symbol,
                "signal_type": signal_type,
                "client_order_id": client_order_id,
                "order": existing_order,
            }

        # Validate exchange trading rules.
        minimum_notional = self._get_min_notional(
            symbol
        )

        amount = self._validate_order_amount(
            quote_amount,
            minimum_notional,
        )

        # Check available USDT before submitting.
        free_balance = self._check_usdt_balance(
            amount
        )

        logger.info(
            "Submitting Testnet BUY: %s, amount=%s USDT",
            symbol,
            amount,
        )

        try:

            order = self.client.create_market_buy_order(
                symbol=symbol,
                quote_order_qty=format(amount, "f"),
                client_order_id=client_order_id,
            )

        except BinanceExecutionError as submit_error:

            # The POST might have reached Binance even if the
            # client did not receive the response.
            # Query the same client order ID; never submit again.

            try:

                reconciled_order = self._find_existing_order(
                    symbol,
                    client_order_id,
                )

            except BinanceExecutionError as reconcile_error:

                return {
                    "success": False,
                    "execution_status": "UNKNOWN",
                    "requires_manual_reconciliation": True,
                    "symbol": symbol,
                    "client_order_id": client_order_id,
                    "error": str(submit_error),
                    "reconciliation_error": str(
                        reconcile_error
                    ),
                    "message": (
                        "Order submission outcome is unknown. "
                        "Do not submit another BUY order."
                    ),
                }

            if reconciled_order is None:

                return {
                    "success": False,
                    "execution_status": "NOT_CONFIRMED",
                    "requires_manual_reconciliation": True,
                    "symbol": symbol,
                    "client_order_id": client_order_id,
                    "error": str(submit_error),
                    "message": (
                        "No order was confirmed after the "
                        "submission error. Automatic retry "
                        "is prohibited."
                    ),
                }

            order = reconciled_order

        status = str(
            order.get("status", "UNKNOWN")
        ).upper()

        return {
            "success": status in {
                "NEW",
                "PARTIALLY_FILLED",
                "FILLED",
            },
            "execution_status": status,
            "duplicate_prevented": False,
            "symbol": symbol,
            "signal_type": signal_type,
            "signal_id": signal_id,
            "client_order_id": client_order_id,
            "requested_quote_amount_usdt": format(
                amount,
                "f",
            ),
            "available_usdt_before_order": format(
                free_balance,
                "f",
            ),
            "order_id": order.get("orderId"),
            "executed_qty": order.get("executedQty", "0"),
            "cummulative_quote_qty": order.get(
                "cummulativeQuoteQty",
                "0",
            ),
            "fills": order.get("fills", []),
            "order": order,
            "message": (
                "Order response received. Actual fills must "
                "be reconciled before recording a position."
            ),
        }

    # ---------------------------------------------------------
    # ORDER STATUS
    # ---------------------------------------------------------

    def get_execution_status(
        self,
        symbol: str,
        order_id: int | str | None = None,
        client_order_id: str | None = None,
    ) -> dict[str, Any]:

        symbol = self.client._validate_symbol(symbol)

        order = self.client.get_order(
            symbol=symbol,
            order_id=order_id,
            client_order_id=client_order_id,
        )

        status = str(
            order.get("status", "UNKNOWN")
        ).upper()

        return {
            "symbol": symbol,
            "order_id": order.get("orderId"),
            "client_order_id": order.get("clientOrderId"),
            "status": status,
            "executed_qty": order.get("executedQty", "0"),
            "cummulative_quote_qty": order.get(
                "cummulativeQuoteQty",
                "0",
            ),
            "fills": order.get("fills", []),
            "is_terminal": status in self.TERMINAL_STATUSES,
            "order": order,
        }


__all__ = [
    "OrderExecutor",
    "OrderExecutionError",
]
