
"""
File: execution_store.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.1.0

Purpose:
- Persistent BUY and SELL execution ledger.
- Persistent Spot position records.
- Duplicate client order ID protection.
- Atomic JSON writes and backup recovery.
- Thread-safe operations within one process.
- No Futures, Margin or Short Selling.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
import threading

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


logger = logging.getLogger(__name__)


class ExecutionStoreError(Exception):
    """Persistent execution storage error."""


class DuplicateExecutionError(ExecutionStoreError):
    """Execution already exists."""


class ExecutionStore:

    VERSION = "1.1.0"

    ORDER_STATUSES = {
        "RESERVED",
        "SUBMITTING",
        "NEW",
        "PARTIALLY_FILLED",
        "FILLED",
        "CANCELED",
        "REJECTED",
        "EXPIRED",
        "EXPIRED_IN_MATCH",
        "UNKNOWN",
        "NOT_CONFIRMED",
    }

    ORDER_SIDES = {"BUY", "SELL"}

    POSITION_STATUSES = {
        "OPEN",
        "PARTIALLY_CLOSED",
        "CLOSED",
        "UNKNOWN",
    }

    def __init__(
        self,
        file_path: str | Path = "execution_data/execution_store.json",
    ) -> None:

        self.file_path = Path(file_path)
        self.backup_path = self.file_path.with_suffix(
            self.file_path.suffix + ".bak"
        )
        self.lock = threading.RLock()

        self.file_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        if not self.file_path.exists():
            self._write_data(self._empty_data())
        else:
            self._load_data()

    # ---------------------------------------------------------
    # HELPERS
    # ---------------------------------------------------------

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    @classmethod
    def _empty_data(cls) -> dict[str, Any]:
        return {
            "version": cls.VERSION,
            "updated_at": cls._now(),
            "orders": {},
            "positions": {},
        }

    @staticmethod
    def _decimal(
        value: Any,
        field: str,
        allow_zero: bool = False,
    ) -> Decimal:

        try:
            result = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            raise ExecutionStoreError(
                f"Invalid numeric value: {field}"
            )

        if not result.is_finite():
            raise ExecutionStoreError(
                f"Invalid numeric value: {field}"
            )

        if allow_zero:
            if result < 0:
                raise ExecutionStoreError(
                    f"{field} cannot be negative."
                )
        elif result <= 0:
            raise ExecutionStoreError(
                f"{field} must be positive."
            )

        return result

    @staticmethod
    def _json_default(value: Any) -> Any:

        if isinstance(value, Decimal):
            return format(value, "f")

        if isinstance(value, Path):
            return str(value)

        raise TypeError(
            f"Unsupported JSON value: {type(value).__name__}"
        )

    @staticmethod
    def _validate_data(data: Any) -> dict[str, Any]:

        if not isinstance(data, dict):
            raise ExecutionStoreError(
                "Execution store must be a JSON object."
            )

        if not isinstance(data.get("orders"), dict):
            raise ExecutionStoreError(
                "Invalid orders database."
            )

        if not isinstance(data.get("positions"), dict):
            raise ExecutionStoreError(
                "Invalid positions database."
            )

        data.setdefault("version", ExecutionStore.VERSION)
        data.setdefault("updated_at", ExecutionStore._now())

        return data

    # ---------------------------------------------------------
    # READ AND WRITE
    # ---------------------------------------------------------

    def _read_file(self, path: Path) -> dict[str, Any]:

        try:
            with path.open("r", encoding="utf-8") as file:
                data = json.load(file)

            return self._validate_data(data)

        except (
            OSError,
            json.JSONDecodeError,
            ExecutionStoreError,
        ) as exc:
            raise ExecutionStoreError(
                f"Cannot read {path}: {exc}"
            ) from exc

    def _load_data(self) -> dict[str, Any]:

        with self.lock:

            try:
                return self._read_file(self.file_path)

            except ExecutionStoreError as primary_error:

                logger.error(
                    "Primary store invalid: %s",
                    primary_error,
                )

            if self.backup_path.exists():

                try:
                    recovered = self._read_file(
                        self.backup_path
                    )

                    logger.warning(
                        "Execution store recovered from backup."
                    )

                    return recovered

                except ExecutionStoreError as backup_error:
                    raise ExecutionStoreError(
                        "Primary and backup stores are invalid. "
                        f"Backup error: {backup_error}"
                    ) from backup_error

            raise ExecutionStoreError(
                "Execution store cannot be recovered."
            )

    def _get_data(self) -> dict[str, Any]:

        if not self.file_path.exists():
            return self._empty_data()

        return self._load_data()

    def _write_data(self, data: dict[str, Any]) -> None:

        with self.lock:

            data = self._validate_data(data)
            data["version"] = self.VERSION
            data["updated_at"] = self._now()

            temp_path: Path | None = None
            backup_temp: Path | None = None

            try:

                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=self.file_path.parent,
                    prefix=".execution_store_",
                    suffix=".tmp",
                    delete=False,
                ) as temp_file:

                    temp_path = Path(temp_file.name)

                    json.dump(
                        data,
                        temp_file,
                        indent=2,
                        ensure_ascii=False,
                        default=self._json_default,
                    )

                    temp_file.flush()
                    os.fsync(temp_file.fileno())

                # Preserve the previous valid database.
                if self.file_path.exists():

                    try:
                        previous = self._read_file(
                            self.file_path
                        )

                        with tempfile.NamedTemporaryFile(
                            mode="w",
                            encoding="utf-8",
                            dir=self.file_path.parent,
                            prefix=".execution_backup_",
                            suffix=".tmp",
                            delete=False,
                        ) as backup_file:

                            backup_temp = Path(
                                backup_file.name
                            )

                            json.dump(
                                previous,
                                backup_file,
                                indent=2,
                                ensure_ascii=False,
                                default=self._json_default,
                            )

                            backup_file.flush()
                            os.fsync(backup_file.fileno())

                        os.replace(
                            backup_temp,
                            self.backup_path,
                        )
                        backup_temp = None

                    except ExecutionStoreError:
                        logger.error(
                            "Previous store invalid; "
                            "existing backup preserved."
                        )

                os.replace(
                    temp_path,
                    self.file_path,
                )
                temp_path = None

            except OSError as exc:
                raise ExecutionStoreError(
                    f"Cannot write execution store: {exc}"
                ) from exc

            finally:

                for leftover in (temp_path, backup_temp):
                    if leftover and leftover.exists():
                        try:
                            leftover.unlink()
                        except OSError:
                            logger.warning(
                                "Could not remove temporary file: %s",
                                leftover,
                            )

    # ---------------------------------------------------------
    # ORDER LEDGER
    # ---------------------------------------------------------

    def reserve_order(
        self,
        client_order_id: str,
        symbol: str,
        signal_id: str,
        signal_type: str,
        quote_amount_usdt: Any = "0",
        side: str = "BUY",
        base_quantity: Any = "0",
    ) -> dict[str, Any]:
        """
        Reserve a BUY or SELL order before exchange submission.

        Existing client_order_id values cannot be reused.
        """

        if not client_order_id:
            raise ExecutionStoreError(
                "client_order_id is required."
            )

        if not symbol or not signal_id:
            raise ExecutionStoreError(
                "Symbol and signal_id are required."
            )

        side = str(side).upper()

        if side not in self.ORDER_SIDES:
            raise ExecutionStoreError(
                "Only Spot BUY and SELL are permitted."
            )

        quote_amount = self._decimal(
            quote_amount_usdt,
            "quote_amount_usdt",
            allow_zero=True,
        )

        base_qty = self._decimal(
            base_quantity,
            "base_quantity",
            allow_zero=True,
        )

        if side == "BUY" and quote_amount <= 0:
            raise ExecutionStoreError(
                "BUY order requires positive USDT amount."
            )

        if side == "SELL" and base_qty <= 0:
            raise ExecutionStoreError(
                "SELL order requires positive base quantity."
            )

        with self.lock:

            data = self._get_data()

            if client_order_id in data["orders"]:
                raise DuplicateExecutionError(
                    f"Execution already exists: {client_order_id}"
                )

            record = {
                "client_order_id": client_order_id,
                "symbol": symbol.upper(),
                "signal_id": str(signal_id),
                "signal_type": str(signal_type).upper(),
                "side": side,
                "quote_amount_usdt": format(
                    quote_amount,
                    "f",
                ),
                "base_quantity": format(
                    base_qty,
                    "f",
                ),
                "status": "RESERVED",
                "exchange_order_id": None,
                "executed_qty": "0",
                "cummulative_quote_qty": "0",
                "fills": [],
                "error": None,
                "created_at": self._now(),
                "updated_at": self._now(),
            }

            data["orders"][client_order_id] = record
            self._write_data(data)

            return copy.deepcopy(record)

    def update_order(
        self,
        client_order_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:

        if not isinstance(updates, dict):
            raise ExecutionStoreError(
                "Order updates must be a dictionary."
            )

        protected = {
            "client_order_id",
            "symbol",
            "signal_id",
            "signal_type",
            "side",
            "created_at",
        }

        if protected.intersection(updates):
            raise ExecutionStoreError(
                "Protected order fields cannot be modified."
            )

        with self.lock:

            data = self._get_data()
            record = data["orders"].get(client_order_id)

            if record is None:
                raise ExecutionStoreError(
                    "Order record not found."
                )

            updates = copy.deepcopy(updates)

            if "status" in updates:

                status = str(
                    updates["status"]
                ).upper()

                if status not in self.ORDER_STATUSES:
                    raise ExecutionStoreError(
                        f"Invalid order status: {status}"
                    )

                updates["status"] = status

            record.update(updates)
            record["updated_at"] = self._now()

            self._write_data(data)

            return copy.deepcopy(record)

    def get_order(
        self,
        client_order_id: str,
    ) -> dict[str, Any] | None:

        with self.lock:

            data = self._get_data()
            record = data["orders"].get(client_order_id)

            return copy.deepcopy(record) if record else None

    def list_orders(
        self,
        symbol: str | None = None,
        side: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:

        with self.lock:

            data = self._get_data()
            records = list(data["orders"].values())

            if symbol:
                symbol = symbol.upper()
                records = [
                    item for item in records
                    if item.get("symbol") == symbol
                ]

            if side:
                side = side.upper()
                records = [
                    item for item in records
                    if item.get("side") == side
                ]

            if status:
                status = status.upper()
                records = [
                    item for item in records
                    if item.get("status") == status
                ]

            return copy.deepcopy(records)

    # ---------------------------------------------------------
    # POSITION STORAGE
    # ---------------------------------------------------------

    def save_position(
        self,
        position_id: str,
        position: dict[str, Any],
    ) -> dict[str, Any]:

        if not position_id:
            raise ExecutionStoreError(
                "position_id is required."
            )

        if not isinstance(position, dict):
            raise ExecutionStoreError(
                "Position must be a dictionary."
            )

        symbol = position.get("symbol")

        if not symbol:
            raise ExecutionStoreError(
                "Position symbol is required."
            )

        with self.lock:

            data = self._get_data()

            if position_id in data["positions"]:
                raise DuplicateExecutionError(
                    f"Position already exists: {position_id}"
                )

            record = copy.deepcopy(position)

            record["position_id"] = position_id
            record["symbol"] = str(symbol).upper()
            record["status"] = str(
                record.get("status", "OPEN")
            ).upper()

            if record["status"] not in self.POSITION_STATUSES:
                raise ExecutionStoreError(
                    "Invalid position status."
                )

            record["created_at"] = self._now()
            record["updated_at"] = self._now()

            data["positions"][position_id] = record
            self._write_data(data)

            return copy.deepcopy(record)

    def update_position(
        self,
        position_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:

        if not isinstance(updates, dict):
            raise ExecutionStoreError(
                "Position updates must be a dictionary."
            )

        protected = {
            "position_id",
            "symbol",
            "created_at",
        }

        if protected.intersection(updates):
            raise ExecutionStoreError(
                "Protected position fields cannot be modified."
            )

        with self.lock:

            data = self._get_data()
            record = data["positions"].get(position_id)

            if record is None:
                raise ExecutionStoreError(
                    "Position not found."
                )

            updates = copy.deepcopy(updates)

            if "status" in updates:

                status = str(
                    updates["status"]
                ).upper()

                if status not in self.POSITION_STATUSES:
                    raise ExecutionStoreError(
                        "Invalid position status."
                    )

                updates["status"] = status

            record.update(updates)
            record["updated_at"] = self._now()

            self._write_data(data)

            return copy.deepcopy(record)

    def get_position(
        self,
        position_id: str,
    ) -> dict[str, Any] | None:

        with self.lock:

            data = self._get_data()
            record = data["positions"].get(position_id)

            return copy.deepcopy(record) if record else None

    def list_positions(
        self,
        status: str | None = None,
        symbol: str | None = None,
    ) -> list[dict[str, Any]]:

        with self.lock:

            data = self._get_data()
            records = list(data["positions"].values())

            if status:
                status = status.upper()
                records = [
                    item for item in records
                    if item.get("status") == status
                ]

            if symbol:
                symbol = symbol.upper()
                records = [
                    item for item in records
                    if item.get("symbol") == symbol
                ]

            return copy.deepcopy(records)

    # ---------------------------------------------------------
    # SUMMARY
    # ---------------------------------------------------------

    def get_summary(self) -> dict[str, Any]:

        with self.lock:

            data = self._get_data()

            orders = list(data["orders"].values())
            positions = list(data["positions"].values())

            return {
                "version": self.VERSION,
                "total_orders": len(orders),
                "buy_orders": sum(
                    1 for item in orders
                    if item.get("side") == "BUY"
                ),
                "sell_orders": sum(
                    1 for item in orders
                    if item.get("side") == "SELL"
                ),
                "filled_orders": sum(
                    1 for item in orders
                    if item.get("status") == "FILLED"
                ),
                "unknown_orders": sum(
                    1 for item in orders
                    if item.get("status") == "UNKNOWN"
                ),
                "total_positions": len(positions),
                "open_positions": sum(
                    1 for item in positions
                    if item.get("status") in {
                        "OPEN",
                        "PARTIALLY_CLOSED",
                        "UNKNOWN",
                    }
                ),
                "updated_at": data.get("updated_at"),
            }


__all__ = [
    "ExecutionStore",
    "ExecutionStoreError",
    "DuplicateExecutionError",
]
