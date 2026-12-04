
"""
File: execution_store.py
System: Binance Spot Smart Signal Scanner V4
Version: 1.0.0

Purpose:
- Persistent execution ledger.
- Persistent Spot position records.
- Duplicate signal execution protection.
- Atomic JSON writes.
- Automatic backup before replacing existing data.
- Thread-safe read/write operations.
- No Futures, Margin or Short Selling.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import threading

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any


logger = logging.getLogger(__name__)


class ExecutionStoreError(Exception):
    """Persistent execution storage error."""


class DuplicateExecutionError(ExecutionStoreError):
    """Signal already exists in execution ledger."""


class ExecutionStore:

    VERSION = "1.0.0"

    ORDER_STATUSES = {
        "RESERVED",
        "SUBMITTING",
        "NEW",
        "PARTIALLY_FILLED",
        "FILLED",
        "CANCELED",
        "REJECTED",
        "EXPIRED",
        "UNKNOWN",
        "NOT_CONFIRMED",
    }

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
    # DATA STRUCTURE
    # ---------------------------------------------------------

    @staticmethod
    def _now() -> str:

        return datetime.now(
            timezone.utc
        ).isoformat()

    @staticmethod
    def _empty_data() -> dict[str, Any]:

        return {
            "version": ExecutionStore.VERSION,
            "updated_at": ExecutionStore._now(),
            "orders": {},
            "positions": {},
        }

    @staticmethod
    def _json_default(value: Any) -> Any:

        if isinstance(value, Decimal):
            return format(value, "f")

        if isinstance(value, Path):
            return str(value)

        raise TypeError(
            f"Unsupported JSON value: {type(value).__name__}"
        )

    # ---------------------------------------------------------
    # FILE OPERATIONS
    # ---------------------------------------------------------

    def _validate_data(
        self,
        data: Any,
    ) -> dict[str, Any]:

        if not isinstance(data, dict):
            raise ExecutionStoreError(
                "Execution store must contain a JSON object."
            )

        if not isinstance(data.get("orders"), dict):
            raise ExecutionStoreError(
                "Invalid orders database."
            )

        if not isinstance(data.get("positions"), dict):
            raise ExecutionStoreError(
                "Invalid positions database."
            )

        data.setdefault("version", self.VERSION)
        data.setdefault("updated_at", self._now())

        return data

    def _read_file(
        self,
        path: Path,
    ) -> dict[str, Any]:

        try:

            with path.open(
                "r",
                encoding="utf-8",
            ) as file:

                data = json.load(file)

            return self._validate_data(data)

        except (
            OSError,
            json.JSONDecodeError,
            ExecutionStoreError,
        ) as exc:

            raise ExecutionStoreError(
                f"Cannot read execution store: {exc}"
            ) from exc

    def _load_data(self) -> dict[str, Any]:

        with self.lock:

            if self.file_path.exists():

                try:
                    return self._read_file(
                        self.file_path
                    )

                except ExecutionStoreError as primary_error:

                    logger.error(
                        "Primary execution store is invalid: %s",
                        primary_error,
                    )

            if self.backup_path.exists():

                try:

                    backup_data = self._read_file(
                        self.backup_path
                    )

                    logger.warning(
                        "Execution store recovered from backup."
                    )

                    return backup_data

                except ExecutionStoreError as backup_error:

                    raise ExecutionStoreError(
                        "Primary and backup execution stores "
                        "are invalid. Manual recovery required. "
                        f"Backup error: {backup_error}"
                    ) from backup_error

            raise ExecutionStoreError(
                "Execution store cannot be recovered."
            )

    def _write_data(
        self,
        data: dict[str, Any],
    ) -> None:

        with self.lock:

            data = self._validate_data(data)
            data["updated_at"] = self._now()

            temp_path: Path | None = None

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

                # Preserve previous valid data as backup.
                if self.file_path.exists():

                    try:
                        current_data = self._read_file(
                            self.file_path
                        )

                        backup_temp = self.backup_path.with_suffix(
                            self.backup_path.suffix + ".tmp"
                        )

                        with backup_temp.open(
                            "w",
                            encoding="utf-8",
                        ) as backup_file:

                            json.dump(
                                current_data,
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

                    except ExecutionStoreError:
                        logger.error(
                            "Existing store is invalid; "
                            "backup was not overwritten."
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

                if temp_path and temp_path.exists():

                    try:
                        temp_path.unlink()
                    except OSError:
                        logger.warning(
                            "Could not remove temporary store file."
                        )

    def _get_data(self) -> dict[str, Any]:

        if not self.file_path.exists():
            return self._empty_data()

        return self._load_data()

    # ---------------------------------------------------------
    # ORDER LEDGER
    # ---------------------------------------------------------

    def reserve_order(
        self,
        client_order_id: str,
        symbol: str,
        signal_id: str,
        signal_type: str,
        quote_amount_usdt: Any,
    ) -> dict[str, Any]:
        """
        Reserve a signal before sending an exchange order.

        Existing client_order_id is never overwritten.
        """

        if not client_order_id:
            raise ExecutionStoreError(
                "client_order_id is required."
            )

        if not symbol or not signal_id:
            raise ExecutionStoreError(
                "Symbol and signal_id are required."
            )

        amount = Decimal(str(quote_amount_usdt))

        if not amount.is_finite() or amount <= 0:
            raise ExecutionStoreError(
                "Invalid quote amount."
            )

        with self.lock:

            data = self._get_data()

            if client_order_id in data["orders"]:
                raise DuplicateExecutionError(
                    f"Execution already recorded: {client_order_id}"
                )

            record = {
                "client_order_id": client_order_id,
                "symbol": symbol.upper(),
                "signal_id": str(signal_id),
                "signal_type": str(signal_type).upper(),
                "side": "BUY",
                "quote_amount_usdt": format(amount, "f"),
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

            return dict(record)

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
            "side",
            "created_at",
        }

        if protected.intersection(updates):
            raise ExecutionStoreError(
                "Protected order fields cannot be modified."
            )

        with self.lock:

            data = self._get_data()

            record = data["orders"].get(
                client_order_id
            )

            if record is None:
                raise ExecutionStoreError(
                    "Order record not found."
                )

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

            return dict(record)

    def get_order(
        self,
        client_order_id: str,
    ) -> dict[str, Any] | None:

        with self.lock:

            data = self._get_data()
            record = data["orders"].get(
                client_order_id
            )

            return dict(record) if record else None

    def list_orders(
        self,
        symbol: str | None = None,
    ) -> list[dict[str, Any]]:

        with self.lock:

            data = self._get_data()

            records = list(
                data["orders"].values()
            )

            if symbol:

                symbol = symbol.upper()

                records = [
                    record
                    for record in records
                    if record.get("symbol") == symbol
                ]

            return [
                dict(record)
                for record in records
            ]

    # ---------------------------------------------------------
    # POSITION MANAGEMENT STORAGE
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

            record = dict(position)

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

            return dict(record)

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

            record = data["positions"].get(
                position_id
            )

            if record is None:
                raise ExecutionStoreError(
                    "Position not found."
                )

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

            return dict(record)

    def get_position(
        self,
        position_id: str,
    ) -> dict[str, Any] | None:

        with self.lock:

            data = self._get_data()

            record = data["positions"].get(
                position_id
            )

            return dict(record) if record else None

    def list_positions(
        self,
        status: str | None = None,
    ) -> list[dict[str, Any]]:

        with self.lock:

            data = self._get_data()

            records = list(
                data["positions"].values()
            )

            if status:

                status = status.upper()

                records = [
                    record
                    for record in records
                    if record.get("status") == status
                ]

            return [
                dict(record)
                for record in records
            ]

    # ---------------------------------------------------------
    # SUMMARY
    # ---------------------------------------------------------

    def get_summary(self) -> dict[str, Any]:

        with self.lock:

            data = self._get_data()

            orders = list(
                data["orders"].values()
            )

            positions = list(
                data["positions"].values()
            )

            return {
                "version": self.VERSION,
                "total_orders": len(orders),
                "total_positions": len(positions),
                "open_positions": sum(
                    1
                    for position in positions
                    if position.get("status") in {
                        "OPEN",
                        "PARTIALLY_CLOSED",
                        "UNKNOWN",
                    }
                ),
                "filled_orders": sum(
                    1
                    for order in orders
                    if order.get("status") == "FILLED"
                ),
                "unknown_orders": sum(
                    1
                    for order in orders
                    if order.get("status") == "UNKNOWN"
                ),
                "updated_at": data.get("updated_at"),
            }


__all__ = [
    "ExecutionStore",
    "ExecutionStoreError",
    "DuplicateExecutionError",
]
