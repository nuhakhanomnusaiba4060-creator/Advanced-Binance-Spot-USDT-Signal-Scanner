
"""
File: position_manager.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0

Purpose:
- Create positions from confirmed Binance BUY fills.
- Calculate actual average entry price.
- Account for base-asset and USDT commissions.
- Persist positions using ExecutionStore.
- Monitor Stop Loss and T1/T2/T3 price triggers.
- Never treat a signal touch as an actual trade.
- Never claim an exit is completed without a confirmed SELL fill.

Spot only. No Futures, Margin or Short Selling.
"""

from __future__ import annotations

import logging

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from execution_store import (
    ExecutionStore,
    ExecutionStoreError,
)


logger = logging.getLogger(__name__)


class PositionManagerError(Exception):
    """Position management error."""


class PositionManager:

    def __init__(
        self,
        store: ExecutionStore,
    ) -> None:

        self.store = store

    # ---------------------------------------------------------
    # HELPERS
    # ---------------------------------------------------------

    @staticmethod
    def _decimal(
        value: Any,
        field: str,
        allow_zero: bool = False,
    ) -> Decimal:

        try:
            result = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise PositionManagerError(
                f"Invalid numeric value: {field}"
            )

        if not result.is_finite():
            raise PositionManagerError(
                f"Non-finite numeric value: {field}"
            )

        if allow_zero:
            if result < 0:
                raise PositionManagerError(
                    f"{field} cannot be negative."
                )
        elif result <= 0:
            raise PositionManagerError(
                f"{field} must be greater than zero."
            )

        return result

    @staticmethod
    def _now() -> str:

        return datetime.now(
            timezone.utc
        ).isoformat()

    @staticmethod
    def _signal_value(
        signal: Any,
        key: str,
        default: Any = None,
    ) -> Any:

        if isinstance(signal, dict):
            return signal.get(key, default)

        return getattr(signal, key, default)

    # ---------------------------------------------------------
    # BUY FILL RECONCILIATION
    # ---------------------------------------------------------

    def create_from_buy_execution(
        self,
        execution_result: dict[str, Any],
        signal: Any,
    ) -> dict[str, Any]:
        """
        Create a position only when actual executed quantity exists.

        Expected Binance order fields:
        - symbol
        - orderId
        - clientOrderId
        - status
        - executedQty
        - cummulativeQuoteQty
        - fills
        """

        if not isinstance(execution_result, dict):
            raise PositionManagerError(
                "Execution result must be a dictionary."
            )

        if execution_result.get("success") is not True:
            raise PositionManagerError(
                "Execution was not confirmed successful."
            )

        order = execution_result.get("order")

        if not isinstance(order, dict):
            raise PositionManagerError(
                "Original Binance order response is missing."
            )

        status = str(
            order.get("status", "")
        ).upper()

        if status not in {
            "FILLED",
            "PARTIALLY_FILLED",
        }:
            raise PositionManagerError(
                f"Order is not filled: {status}"
            )

        symbol = str(
            order.get("symbol", "")
        ).upper()

        if not symbol.endswith("USDT"):
            raise PositionManagerError(
                "Only USDT Spot positions are supported."
            )

        client_order_id = (
            order.get("clientOrderId")
            or execution_result.get("client_order_id")
        )

        if not client_order_id:
            raise PositionManagerError(
                "Client order ID is missing."
            )

        position_id = f"{client_order_id}-POS"

        # Prevent duplicate position creation.
        existing = self.store.get_position(position_id)

        if existing is not None:
            return {
                "created": False,
                "duplicate_prevented": True,
                "position": existing,
            }

        executed_qty = self._decimal(
            order.get("executedQty", "0"),
            "executedQty",
            allow_zero=True,
        )

        quote_qty = self._decimal(
            order.get("cummulativeQuoteQty", "0"),
            "cummulativeQuoteQty",
            allow_zero=True,
        )

        if executed_qty <= 0 or quote_qty <= 0:
            raise PositionManagerError(
                "No confirmed BUY fill quantity or quote value."
            )

        average_price = quote_qty / executed_qty

        base_asset = symbol[:-4]
        quote_asset = "USDT"

        base_commission = Decimal("0")
        quote_commission = Decimal("0")
        other_commissions: list[dict[str, str]] = []

        fills = order.get("fills", [])

        if not isinstance(fills, list):
            fills = []

        for fill in fills:

            commission = self._decimal(
                fill.get("commission", "0"),
                "commission",
                allow_zero=True,
            )

            commission_asset = str(
                fill.get("commissionAsset", "")
            ).upper()

            if commission_asset == base_asset:
                base_commission += commission

            elif commission_asset == quote_asset:
                quote_commission += commission

            elif commission > 0:
                other_commissions.append({
                    "asset": commission_asset,
                    "amount": format(
                        commission,
                        "f",
                    ),
                })

        # Base-asset commission reduces the quantity available
        # for a later Spot SELL.
        net_base_qty = executed_qty - base_commission

        if net_base_qty <= 0:
            raise PositionManagerError(
                "Net received base quantity is zero."
            )

        # Quote commission increases the total USDT acquisition cost.
        total_quote_cost = quote_qty + quote_commission

        effective_entry_price = (
            total_quote_cost / net_base_qty
        )

        stop_loss = self._signal_value(
            signal,
            "stop_loss",
        )

        target_1 = self._signal_value(
            signal,
            "target_1",
        )

        target_2 = self._signal_value(
            signal,
            "target_2",
        )

        target_3 = self._signal_value(
            signal,
            "target_3",
        )

        targets = {}

        for key, value in (
            ("T1", target_1),
            ("T2", target_2),
            ("T3", target_3),
        ):

            if value is not None:
                targets[key] = format(
                    self._decimal(value, key),
                    "f",
                )

        if stop_loss is not None:
            stop_loss = self._decimal(
                stop_loss,
                "stop_loss",
            )

            if stop_loss >= effective_entry_price:
                raise PositionManagerError(
                    "Stop Loss must be below the BUY entry price."
                )

        for target_name, target_value in targets.items():

            if Decimal(target_value) <= effective_entry_price:
                raise PositionManagerError(
                    f"{target_name} must be above entry price."
                )

        position = {
            "symbol": symbol,
            "side": "LONG",
            "status": "OPEN",

            "buy_order_id": order.get("orderId"),
            "buy_client_order_id": client_order_id,

            "signal_id": str(
                execution_result.get("signal_id")
                or self._signal_value(signal, "signal_id", "")
            ),

            "signal_type": str(
                execution_result.get("signal_type", "")
            ),

            "base_asset": base_asset,
            "quote_asset": quote_asset,

            "executed_base_qty": format(
                executed_qty,
                "f",
            ),

            "base_commission": format(
                base_commission,
                "f",
            ),

            "net_base_qty": format(
                net_base_qty,
                "f",
            ),

            "quote_spent": format(
                quote_qty,
                "f",
            ),

            "quote_commission": format(
                quote_commission,
                "f",
            ),

            "other_commissions": other_commissions,

            "average_fill_price": format(
                average_price,
                "f",
            ),

            "effective_entry_price": format(
                effective_entry_price,
                "f",
            ),

            "stop_loss": (
                format(stop_loss, "f")
                if stop_loss is not None
                else None
            ),

            "targets": targets,

            "triggered_exits": [],

            "remaining_base_qty": format(
                net_base_qty,
                "f",
            ),

            "realized_pnl_usdt": "0",

            "buy_fills": fills,

            "opened_at": self._now(),

            "pnl_accuracy": (
                "PARTIAL"
                if other_commissions
                else "QUOTE_AND_BASE_FEES_ACCOUNTED"
            ),
        }

        saved_position = self.store.save_position(
            position_id=position_id,
            position=position,
        )

        logger.info(
            "Position created: %s, quantity=%s",
            symbol,
            net_base_qty,
        )

        return {
            "created": True,
            "duplicate_prevented": False,
            "position": saved_position,
        }

    # ---------------------------------------------------------
    # EXIT TRIGGER MONITORING
    # ---------------------------------------------------------

    def evaluate_exit(
        self,
        position_id: str,
        current_price: Any,
    ) -> dict[str, Any]:

        position = self.store.get_position(
            position_id
        )

        if position is None:
            raise PositionManagerError(
                "Position not found."
            )

        if position.get("status") != "OPEN":
            return {
                "triggered": False,
                "reason": "POSITION_NOT_OPEN",
            }

        price = self._decimal(
            current_price,
            "current_price",
        )

        entry = self._decimal(
            position["effective_entry_price"],
            "entry_price",
        )

        stop_loss_value = position.get("stop_loss")

        # Stop Loss has priority over profit targets.
        if stop_loss_value is not None:

            stop_loss = self._decimal(
                stop_loss_value,
                "stop_loss",
            )

            if price <= stop_loss:

                return self._record_trigger(
                    position_id,
                    "STOP_LOSS",
                    price,
                )

        targets = position.get("targets", {})
        triggered = set(
            position.get("triggered_exits", [])
        )

        for target_name in ("T1", "T2", "T3"):

            target_value = targets.get(target_name)

            if target_value is None:
                continue

            if target_name in triggered:
                continue

            target_price = self._decimal(
                target_value,
                target_name,
            )

            if price >= target_price:

                return self._record_trigger(
                    position_id,
                    target_name,
                    price,
                )

        return {
            "triggered": False,
            "reason": "NO_EXIT_LEVEL_REACHED",
            "symbol": position["symbol"],
            "current_price": format(price, "f"),
            "entry_price": format(entry, "f"),
        }

    def _record_trigger(
        self,
        position_id: str,
        trigger: str,
        price: Decimal,
    ) -> dict[str, Any]:

        position = self.store.get_position(
            position_id
        )

        if position is None:
            raise PositionManagerError(
                "Position not found."
            )

        triggered = list(
            position.get("triggered_exits", [])
        )

        if trigger in triggered:
            return {
                "triggered": False,
                "reason": "TRIGGER_ALREADY_RECORDED",
                "trigger": trigger,
            }

        triggered.append(trigger)

        self.store.update_position(
            position_id,
            {
                "triggered_exits": triggered,
                "last_exit_trigger": trigger,
                "last_exit_trigger_price": format(
                    price,
                    "f",
                ),
                "last_exit_triggered_at": self._now(),
            },
        )

        logger.warning(
            "Exit trigger detected: %s at %s",
            trigger,
            price,
        )

        return {
            "triggered": True,
            "trigger": trigger,
            "position_id": position_id,
            "price": format(price, "f"),
            "message": (
                "Exit condition detected. "
                "No SELL order has been submitted."
            ),
        }

    # ---------------------------------------------------------
    # POSITION QUERIES
    # ---------------------------------------------------------

    def get_open_positions(self) -> list[dict[str, Any]]:

        return self.store.list_positions(
            status="OPEN"
        )

    def get_position_summary(self) -> dict[str, Any]:

        positions = self.store.list_positions()

        open_positions = [
            item
            for item in positions
            if item.get("status") == "OPEN"
        ]

        return {
            "total_positions": len(positions),
            "open_positions": len(open_positions),
            "closed_positions": sum(
                1
                for item in positions
                if item.get("status") == "CLOSED"
            ),
            "positions": positions,
        }


__all__ = [
    "PositionManager",
    "PositionManagerError",
]
