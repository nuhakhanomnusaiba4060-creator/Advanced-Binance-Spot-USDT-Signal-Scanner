
"""
File: order_executor.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.1.0

Purpose:
- Binance Spot Testnet BUY and SELL execution.
- Persistent execution ledger integration.
- Approved BUY signal validation.
- Position-based SELL validation.
- USDT and base-asset balance checks.
- Duplicate order protection.
- Actual fill response recording.
- Uncertain submissions are never blindly retried.

Spot only. No Futures, Margin, Short Selling or production execution.
"""

from __future__ import annotations

import hashlib
import logging

from decimal import Decimal, InvalidOperation
from typing import Any

from binance_execution_client import (
    BinanceAPIError,
    BinanceExecutionClient,
    BinanceExecutionError,
    BinanceSafetyError,
)

from execution_store import (
    ExecutionStore,
    ExecutionStoreError,
    DuplicateExecutionError,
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
        store: ExecutionStore,
        max_position_usdt: str | int | float = "50",
        min_order_usdt: str | int | float = "5",
    ) -> None:

        self.client = client
        self.store = store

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
                "Maximum position must be >= minimum order."
            )

    # ---------------------------------------------------------
    # HELPERS
    # ---------------------------------------------------------

    @staticmethod
    def _decimal(value: Any, field: str) -> Decimal:

        try:
            result = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise OrderExecutionError(
                f"Invalid numeric value: {field}"
            )

        if not result.is_finite() or result <= 0:
            raise OrderExecutionError(
                f"{field} must be greater than zero."
            )

        return result

    @staticmethod
    def _signal_value(
        signal: Any,
        key: str,
        default: Any = None,
    ) -> Any:

        if isinstance(signal, dict):
            return signal.get(key, default)

        return getattr(signal, key, default)

    def _validate_signal(
        self,
        signal: Any,
    ) -> tuple[str, str, str]:

        signal_type = (
            self._signal_value(signal, "signal_type")
            or self._signal_value(signal, "type")
            or self._signal_value(signal, "signal")
        )

        signal_type = str(
            getattr(signal_type, "value", signal_type)
        ).upper()

        if signal_type not in self.APPROVED_SIGNAL_TYPES:
            raise BinanceSafetyError(
                f"Signal not approved: {signal_type}"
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
                "Stable signal_id is required."
            )

        return symbol, signal_type, str(signal_id)

    @staticmethod
    def _make_client_order_id(
        side: str,
        symbol: str,
        reference_id: str,
    ) -> str:

        raw = f"V4:{side}:{symbol}:{reference_id}"

        digest = hashlib.sha256(
            raw.encode("utf-8")
        ).hexdigest()[:30]

        return f"V4{digest}"

    @staticmethod
    def _order_status(order: dict[str, Any]) -> str:

        return str(
            order.get("status", "UNKNOWN")
        ).upper()

    # ---------------------------------------------------------
    # EXCHANGE VALIDATION
    # ---------------------------------------------------------

    def _get_symbol_info(
        self,
        symbol: str,
    ) -> dict[str, Any]:

        result = self.client.get_exchange_info(symbol)

        symbols = result.get("symbols", [])

        if not symbols:
            raise OrderExecutionError(
                f"Exchange information missing: {symbol}"
            )

        item = symbols[0]

        if item.get("status") != "TRADING":
            raise BinanceSafetyError(
                f"{symbol} is not trading."
            )

        if item.get("quoteAsset") != "USDT":
            raise BinanceSafetyError(
                "Only USDT quote pairs are supported."
            )

        if item.get("isSpotTradingAllowed") is False:
            raise BinanceSafetyError(
                "Spot trading is disabled."
            )

        return item

    def _get_min_notional(
        self,
        symbol_info: dict[str, Any],
    ) -> Decimal:

        minimum = Decimal("0")

        for item in symbol_info.get("filters", []):

            if item.get("filterType") in {
                "MIN_NOTIONAL",
                "NOTIONAL",
            }:

                minimum = max(
                    minimum,
                    Decimal(
                        str(item.get("minNotional", "0"))
                    ),
                )

        return minimum

    def _check_quote_amount(
        self,
        amount: Any,
        minimum_notional: Decimal,
    ) -> Decimal:

        value = self._decimal(
            amount,
            "quote_amount",
        )

        if value < self.min_order_usdt:
            raise BinanceSafetyError(
                "Order is below configured minimum."
            )

        if value > self.max_position_usdt:
            raise BinanceSafetyError(
                "Order exceeds maximum position limit."
            )

        if value < minimum_notional:
            raise BinanceSafetyError(
                "Order is below Binance minimum notional."
            )

        return value

    # ---------------------------------------------------------
    # ORDER RECONCILIATION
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

            if "-2013" in str(exc):
                return None

            raise

    def _update_ledger_from_order(
        self,
        client_order_id: str,
        order: dict[str, Any],
    ) -> dict[str, Any]:

        status = self._order_status(order)

        return self.store.update_order(
            client_order_id,
            {
                "status": (
                    status
                    if status in self.store.ORDER_STATUSES
                    else "UNKNOWN"
                ),
                "exchange_order_id": order.get("orderId"),
                "executed_qty": str(
                    order.get("executedQty", "0")
                ),
                "cummulative_quote_qty": str(
                    order.get("cummulativeQuoteQty", "0")
                ),
                "fills": order.get("fills", []),
                "exchange_response": order,
                "error": None,
            },
        )

    def _reconcile_existing_ledger_order(
        self,
        symbol: str,
        client_order_id: str,
    ) -> dict[str, Any]:

        ledger_record = self.store.get_order(
            client_order_id
        )

        if ledger_record is None:
            raise OrderExecutionError(
                "Order ledger reservation is missing."
            )

        try:

            exchange_order = self._find_existing_order(
                symbol,
                client_order_id,
            )

        except BinanceExecutionError as exc:

            return {
                "success": False,
                "execution_status": "UNKNOWN",
                "requires_manual_reconciliation": True,
                "client_order_id": client_order_id,
                "error": str(exc),
                "message": (
                    "Could not verify the existing order. "
                    "Do not submit another order."
                ),
            }

        if exchange_order is None:

            return {
                "success": False,
                "execution_status": "NOT_CONFIRMED",
                "requires_manual_reconciliation": True,
                "client_order_id": client_order_id,
                "ledger_status": ledger_record["status"],
                "message": (
                    "Ledger reservation exists but exchange "
                    "order was not found. Manual reconciliation "
                    "is required; no automatic resubmission."
                ),
            }

        updated = self._update_ledger_from_order(
            client_order_id,
            exchange_order,
        )

        status = self._order_status(exchange_order)

        return {
            "success": status in {
                "NEW",
                "PARTIALLY_FILLED",
                "FILLED",
            },
            "duplicate_prevented": True,
            "execution_status": status,
            "client_order_id": client_order_id,
            "order": exchange_order,
            "ledger": updated,
        }

    # ---------------------------------------------------------
    # BUY EXECUTION
    # ---------------------------------------------------------

    def execute_market_buy(
        self,
        signal: Any,
        quote_amount: Any,
    ) -> dict[str, Any]:

        self.client._require_execution()

        symbol, signal_type, signal_id = (
            self._validate_signal(signal)
        )

        client_order_id = self._make_client_order_id(
            "BUY",
            symbol,
            signal_id,
        )

        existing = self.store.get_order(
            client_order_id
        )

        if existing is not None:

            return self._reconcile_existing_ledger_order(
                symbol,
                client_order_id,
            )

        symbol_info = self._get_symbol_info(symbol)

        minimum_notional = self._get_min_notional(
            symbol_info
        )

        amount = self._check_quote_amount(
            quote_amount,
            minimum_notional,
        )

        free_balance = self.client.get_free_balance(
            "USDT"
        )

        if free_balance < amount:
            raise BinanceSafetyError(
                f"Insufficient USDT. Required={amount}, "
                f"Available={free_balance}"
            )

        # Reserve before contacting Binance.
        self.store.reserve_order(
            client_order_id=client_order_id,
            symbol=symbol,
            signal_id=signal_id,
            signal_type=signal_type,
            quote_amount_usdt=amount,
            side="BUY",
        )

        self.store.update_order(
            client_order_id,
            {"status": "SUBMITTING"},
        )

        try:

            order = self.client.create_market_buy_order(
                symbol=symbol,
                quote_order_qty=format(amount, "f"),
                client_order_id=client_order_id,
            )

        except BinanceExecutionError as submit_error:

            try:

                order = self._find_existing_order(
                    symbol,
                    client_order_id,
                )

            except BinanceExecutionError as reconcile_error:

                self.store.update_order(
                    client_order_id,
                    {
                        "status": "UNKNOWN",
                        "error": str(submit_error),
                    },
                )

                return {
                    "success": False,
                    "execution_status": "UNKNOWN",
                    "requires_manual_reconciliation": True,
                    "client_order_id": client_order_id,
                    "error": str(submit_error),
                    "reconciliation_error": str(
                        reconcile_error
                    ),
                    "message": (
                        "BUY outcome is unknown. "
                        "Do not submit another BUY."
                    ),
                }

            if order is None:

                self.store.update_order(
                    client_order_id,
                    {
                        "status": "NOT_CONFIRMED",
                        "error": str(submit_error),
                    },
                )

                return {
                    "success": False,
                    "execution_status": "NOT_CONFIRMED",
                    "requires_manual_reconciliation": True,
                    "client_order_id": client_order_id,
                    "error": str(submit_error),
                    "message": (
                        "No exchange order was confirmed. "
                        "Automatic retry is prohibited."
                    ),
                }

        ledger = self._update_ledger_from_order(
            client_order_id,
            order,
        )

        status = self._order_status(order)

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
            "ledger": ledger,
        }

    # ---------------------------------------------------------
    # SELL EXECUTION
    # ---------------------------------------------------------

    def execute_market_sell(
        self,
        position_id: str,
        base_quantity: Any | None = None,
        exit_reason: str = "MANUAL_EXIT",
    ) -> dict[str, Any]:
        """
        Execute a Spot SELL against an existing stored position.

        Quantity cannot exceed the remaining recorded position.
        Each exit_reason creates a stable client order ID.
        """

        self.client._require_execution()

        position = self.store.get_position(position_id)

        if position is None:
            raise OrderExecutionError(
                "Position not found."
            )

        if position.get("status") not in {
            "OPEN",
            "PARTIALLY_CLOSED",
        }:
            raise BinanceSafetyError(
                "Position is not available for SELL."
            )

        symbol = self.client._validate_symbol(
            position["symbol"]
        )

        remaining = self._decimal(
            position.get("remaining_base_qty", "0"),
            "remaining_base_qty",
        )

        quantity = (
            remaining
            if base_quantity is None
            else self._decimal(
                base_quantity,
                "base_quantity",
            )
        )

        if quantity > remaining:
            raise BinanceSafetyError(
                "SELL quantity exceeds remaining position."
            )

        if not exit_reason or not isinstance(exit_reason, str):
            raise OrderExecutionError(
                "A valid exit_reason is required."
            )

        reference = f"{position_id}:{exit_reason.upper()}"

        client_order_id = self._make_client_order_id(
            "SELL",
            symbol,
            reference,
        )

        existing = self.store.get_order(
            client_order_id
        )

        if existing is not None:

            return self._reconcile_existing_ledger_order(
                symbol,
                client_order_id,
            )

        symbol_info = self._get_symbol_info(symbol)

        # Confirm exchange free balance.
        base_asset = symbol[:-4]

        free_balance = self.client.get_free_balance(
            base_asset
        )

        if free_balance < quantity:
            raise BinanceSafetyError(
                f"Insufficient free {base_asset}. "
                f"Required={quantity}, Available={free_balance}"
            )

        # Validate approximate notional before SELL.
        ticker = self.client.get_ticker_price(symbol)

        current_price = self._decimal(
            ticker["price"],
            "current_price",
        )

        estimated_quote = quantity * current_price

        minimum_notional = self._get_min_notional(
            symbol_info
        )

        if estimated_quote < minimum_notional:
            raise BinanceSafetyError(
                "SELL quantity is below Binance minimum notional."
            )

        # Reserve SELL before submitting to Binance.
        self.store.reserve_order(
            client_order_id=client_order_id,
            symbol=symbol,
            signal_id=position_id,
            signal_type=exit_reason.upper(),
            quote_amount_usdt="0",
            base_quantity=quantity,
            side="SELL",
        )

        self.store.update_order(
            client_order_id,
            {"status": "SUBMITTING"},
        )

        try:

            order = self.client.create_market_sell_order(
                symbol=symbol,
                quantity=format(quantity, "f"),
                client_order_id=client_order_id,
            )

        except BinanceExecutionError as submit_error:

            try:

                order = self._find_existing_order(
                    symbol,
                    client_order_id,
                )

            except BinanceExecutionError as reconcile_error:

                self.store.update_order(
                    client_order_id,
                    {
                        "status": "UNKNOWN",
                        "error": str(submit_error),
                    },
                )

                return {
                    "success": False,
                    "execution_status": "UNKNOWN",
                    "requires_manual_reconciliation": True,
                    "position_id": position_id,
                    "client_order_id": client_order_id,
                    "error": str(submit_error),
                    "reconciliation_error": str(
                        reconcile_error
                    ),
                    "message": (
                        "SELL outcome is unknown. "
                        "Do not submit another SELL."
                    ),
                }

            if order is None:

                self.store.update_order(
                    client_order_id,
                    {
                        "status": "NOT_CONFIRMED",
                        "error": str(submit_error),
                    },
                )

                return {
                    "success": False,
                    "execution_status": "NOT_CONFIRMED",
                    "requires_manual_reconciliation": True,
                    "position_id": position_id,
                    "client_order_id": client_order_id,
                    "error": str(submit_error),
                }

        ledger = self._update_ledger_from_order(
            client_order_id,
            order,
        )

        status = self._order_status(order)

        return {
            "success": status in {
                "NEW",
                "PARTIALLY_FILLED",
                "FILLED",
            },
            "execution_status": status,
            "position_id": position_id,
            "symbol": symbol,
            "client_order_id": client_order_id,
            "order_id": order.get("orderId"),
            "requested_base_quantity": format(
                quantity,
                "f",
            ),
            "executed_qty": order.get("executedQty", "0"),
            "cummulative_quote_qty": order.get(
                "cummulativeQuoteQty",
                "0",
            ),
            "fills": order.get("fills", []),
            "order": order,
            "ledger": ledger,
            "message": (
                "SELL response recorded. Position quantity "
                "must be updated from confirmed actual fills."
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

        status = self._order_status(order)

        if client_order_id:
            ledger = self.store.get_order(client_order_id)

            if ledger is not None:
                ledger = self._update_ledger_from_order(
                    client_order_id,
                    order,
                )

        else:
            ledger = None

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
            "ledger": ledger,
        }


__all__ = [
    "OrderExecutor",
    "OrderExecutionError",
]
