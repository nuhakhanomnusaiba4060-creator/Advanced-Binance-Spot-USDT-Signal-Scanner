
"""
File: backtest_engine.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.0

Purpose:
- Backtest historical Spot BUY signals against closed candles.
- Prevent look-ahead bias.
- Simulate entry, stop-loss and T1/T2/T3 execution.
- Include entry/exit fees and slippage.
- Calculate trade-level net PNL and return.
- Produce reproducible backtest summaries.

Important:
- Simulation only. No real orders.
- Spot BUY only.
- No Futures or Margin.
- Same-candle SL/target ambiguity is resolved conservatively:
  Stop Loss is assumed to occur first.
- T1/T2/T3 are treated as sequential partial exits.
- Default exit allocation: 30% / 30% / 40%.
- A candle touching Entry does not guarantee a real fill.
"""

from __future__ import annotations

import math
import logging

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Optional


LOGGER = logging.getLogger(__name__)

FILE_VERSION = "4.0.0"

DEFAULT_FEE_RATE = 0.001
DEFAULT_SLIPPAGE_RATE = 0.0005

DEFAULT_TARGET_ALLOCATION = {
    "T1": 0.30,
    "T2": 0.30,
    "T3": 0.40,
}

VALID_OUTCOMES = {
    "T3",
    "STOP_LOSS",
    "EXPIRED",
    "OPEN",
    "INVALID",
}


class BacktestError(Exception):
    """Backtest engine error."""


@dataclass
class BacktestTrade:
    signal_id: str
    symbol: str
    timeframe: str

    outcome: str

    entry_price: float
    average_entry_price: float
    stop_loss: float

    target_1: float
    target_2: float
    target_3: float

    entry_time: Optional[str] = None
    exit_time: Optional[str] = None

    initial_capital: float = 0.0
    position_quantity: float = 0.0
    remaining_quantity: float = 0.0

    t1_filled_quantity: float = 0.0
    t2_filled_quantity: float = 0.0
    t3_filled_quantity: float = 0.0

    gross_pnl_usdt: float = 0.0
    entry_fee_usdt: float = 0.0
    exit_fee_usdt: float = 0.0
    total_fees_usdt: float = 0.0
    net_pnl_usdt: float = 0.0

    net_return_percent: float = 0.0

    entry_slippage_usdt: float = 0.0
    exit_slippage_usdt: float = 0.0

    reached_targets: list[str] = field(default_factory=list)

    candles_processed: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class BacktestEngine:
    """
    Historical signal execution simulator.

    Expected signal format:

    {
        "signal_id": "abc123",
        "symbol": "BTCUSDT",
        "timeframe": "15M",
        "created_at": "2026-01-01T10:00:00+00:00",
        "entry": 90000,
        "stop_loss": 89000,
        "target_1": 92000,
        "target_2": 93000,
        "target_3": 95000
    }

    Expected candle format:

    {
        "open_time": 1767261600000,
        "close_time": 1767261659999,
        "high": 91000,
        "low": 89900,
        "close": 90500,
        "is_closed": True
    }

    Candles must be supplied in chronological order or will
    be sorted internally.

    Candle data must begin after the signal creation time.
    """

    def __init__(
        self,
        initial_capital_usdt: float = 1000.0,
        risk_per_trade_percent: float = 1.0,
        fee_rate: float = DEFAULT_FEE_RATE,
        slippage_rate: float = DEFAULT_SLIPPAGE_RATE,
        max_holding_hours: int = 48,
        target_allocation: Optional[dict[str, float]] = None,
        conservative_same_candle: bool = True,
    ):
        self.initial_capital = self._positive(
            initial_capital_usdt,
            "initial_capital_usdt",
        )

        self.risk_percent = self._positive(
            risk_per_trade_percent,
            "risk_per_trade_percent",
        )

        if self.risk_percent > 100:
            raise BacktestError(
                "Risk percentage cannot exceed 100."
            )

        self.fee_rate = self._non_negative(
            fee_rate,
            "fee_rate",
        )

        self.slippage_rate = self._non_negative(
            slippage_rate,
            "slippage_rate",
        )

        if self.fee_rate >= 1 or self.slippage_rate >= 1:
            raise BacktestError(
                "Fee and slippage rates must be below 1."
            )

        self.max_holding_hours = max(
            1,
            int(max_holding_hours),
        )

        self.conservative_same_candle = bool(
            conservative_same_candle
        )

        self.target_allocation = (
            target_allocation.copy()
            if target_allocation is not None
            else DEFAULT_TARGET_ALLOCATION.copy()
        )

        self._validate_allocations()

    # --------------------------------------------------
    # VALIDATION
    # --------------------------------------------------

    @staticmethod
    def _positive(value: Any, name: str) -> float:
        number = BacktestEngine._number(value)

        if number is None or number <= 0:
            raise BacktestError(
                f"{name} must be a positive finite number."
            )

        return number

    @staticmethod
    def _non_negative(value: Any, name: str) -> float:
        number = BacktestEngine._number(value)

        if number is None or number < 0:
            raise BacktestError(
                f"{name} must be a non-negative finite number."
            )

        return number

    @staticmethod
    def _number(value: Any) -> Optional[float]:
        try:
            if isinstance(value, bool) or value is None:
                return None

            number = float(value)

            if not math.isfinite(number):
                return None

            return number

        except (TypeError, ValueError, OverflowError):
            return None

    @staticmethod
    def _get(data: Any, *names: str, default=None):
        if isinstance(data, dict):
            for name in names:
                if name in data:
                    return data[name]

        else:
            for name in names:
                if hasattr(data, name):
                    return getattr(data, name)

        return default

    @staticmethod
    def _parse_time(value: Any) -> Optional[datetime]:
        if value is None:
            return None

        try:
            if isinstance(value, datetime):
                dt = value

            elif isinstance(value, (int, float)):
                timestamp = float(value)

                if not math.isfinite(timestamp):
                    return None

                if timestamp > 10_000_000_000:
                    timestamp /= 1000.0

                dt = datetime.fromtimestamp(
                    timestamp,
                    tz=timezone.utc,
                )

            elif isinstance(value, str):
                value = value.strip()

                if not value:
                    return None

                if value.replace(".", "", 1).isdigit():
                    return BacktestEngine._parse_time(
                        float(value)
                    )

                dt = datetime.fromisoformat(
                    value.replace("Z", "+00:00")
                )

            else:
                return None

            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)

            return dt.astimezone(timezone.utc)

        except (
            ValueError,
            TypeError,
            OverflowError,
            OSError,
        ):
            return None

    def _validate_allocations(self) -> None:
        required = {"T1", "T2", "T3"}

        if set(self.target_allocation) != required:
            raise BacktestError(
                "Target allocation must contain T1, T2 and T3."
            )

        total = 0.0

        for key in required:
            value = self._positive(
                self.target_allocation[key],
                f"{key} allocation",
            )

            if value > 1:
                raise BacktestError(
                    f"{key} allocation cannot exceed 1."
                )

            total += value

        if not math.isclose(
            total,
            1.0,
            rel_tol=0,
            abs_tol=1e-9,
        ):
            raise BacktestError(
                "T1/T2/T3 allocations must total exactly 1.0."
            )

    # --------------------------------------------------
    # NORMALIZE SIGNAL
    # --------------------------------------------------

    def _normalize_signal(
        self,
        signal: Any,
    ) -> dict[str, Any]:

        symbol = str(
            self._get(signal, "symbol", default="")
        ).strip().upper()

        if not symbol.endswith("USDT"):
            raise BacktestError(
                "Only Spot USDT pairs are supported."
            )

        direction = str(
            self._get(
                signal,
                "direction",
                "side",
                default="BUY",
            )
        ).upper()

        if direction not in {"BUY", "LONG"}:
            raise BacktestError(
                "Only Spot BUY signals are supported."
            )

        created_at = self._parse_time(
            self._get(
                signal,
                "created_at",
                "timestamp",
            )
        )

        if created_at is None:
            raise BacktestError(
                "Signal creation timestamp is required."
            )

        entry = self._positive(
            self._get(signal, "entry", "entry_price"),
            "entry",
        )

        stop = self._positive(
            self._get(
                signal,
                "stop_loss",
                "stop",
                "sl",
            ),
            "stop_loss",
        )

        targets = self._get(
            signal,
            "targets",
            default={},
        )

        t1 = self._positive(
            self._get(
                targets,
                "t1",
                "target_1",
                default=self._get(
                    signal,
                    "target_1",
                    "t1",
                ),
            ),
            "target_1",
        )

        t2 = self._positive(
            self._get(
                targets,
                "t2",
                "target_2",
                default=self._get(
                    signal,
                    "target_2",
                    "t2",
                ),
            ),
            "target_2",
        )

        t3 = self._positive(
            self._get(
                targets,
                "t3",
                "target_3",
                default=self._get(
                    signal,
                    "target_3",
                    "t3",
                ),
            ),
            "target_3",
        )

        if not stop < entry < t1 < t2 < t3:
            raise BacktestError(
                "BUY levels must satisfy "
                "SL < Entry < T1 < T2 < T3."
            )

        return {
            "signal_id": str(
                self._get(
                    signal,
                    "signal_id",
                    "id",
                    default="UNKNOWN",
                )
            ),
            "symbol": symbol,
            "timeframe": str(
                self._get(
                    signal,
                    "timeframe",
                    default="UNKNOWN",
                )
            ).upper(),
            "created_at": created_at,
            "entry": entry,
            "stop_loss": stop,
            "target_1": t1,
            "target_2": t2,
            "target_3": t3,
        }

    # --------------------------------------------------
    # NORMALIZE CANDLES
    # --------------------------------------------------

    def _normalize_candle(
        self,
        candle: Any,
    ) -> Optional[dict[str, Any]]:

        is_closed = self._get(
            candle,
            "is_closed",
            "closed",
            default=False,
        )

        if is_closed is not True:
            return None

        open_time = self._parse_time(
            self._get(
                candle,
                "open_time",
                "openTime",
                "timestamp",
            )
        )

        close_time = self._parse_time(
            self._get(
                candle,
                "close_time",
                "closeTime",
            )
        )

        high = self._number(
            self._get(candle, "high")
        )

        low = self._number(
            self._get(candle, "low")
        )

        close = self._number(
            self._get(candle, "close")
        )

        if None in (
            open_time,
            close_time,
            high,
            low,
            close,
        ):
            return None

        if high <= 0 or low <= 0 or close <= 0:
            return None

        if low > high or not low <= close <= high:
            return None

        if close_time < open_time:
            return None

        return {
            "open_time": open_time,
            "close_time": close_time,
            "high": high,
            "low": low,
            "close": close,
        }

    def _prepare_candles(
        self,
        candles: list[Any],
    ) -> list[dict[str, Any]]:

        if not isinstance(candles, (list, tuple)):
            raise BacktestError(
                "Candles must be a list or tuple."
            )

        result = []

        for candle in candles:
            normalized = self._normalize_candle(candle)

            if normalized is not None:
                result.append(normalized)

        result.sort(
            key=lambda item: (
                item["open_time"],
                item["close_time"],
            )
        )

        deduplicated = []
        seen = set()

        for candle in result:
            key = candle["close_time"]

            if key in seen:
                continue

            seen.add(key)
            deduplicated.append(candle)

        return deduplicated

    # --------------------------------------------------
    # EXECUTION PRICES
    # --------------------------------------------------

    def _buy_execution_price(
        self,
        reference_price: float,
    ) -> float:

        return reference_price * (
            1 + self.slippage_rate
        )

    def _sell_execution_price(
        self,
        reference_price: float,
    ) -> float:

        return reference_price * (
            1 - self.slippage_rate
        )

    # --------------------------------------------------
    # SIMULATE ONE TRADE
    # --------------------------------------------------

    def backtest_signal(
        self,
        signal: Any,
        candles: list[Any],
    ) -> BacktestTrade:

        data = self._normalize_signal(signal)

        normalized_candles = self._prepare_candles(
            candles
        )

        signal_time = data["created_at"]

        eligible_candles = [
            candle
            for candle in normalized_candles
            if candle["open_time"] >= signal_time
        ]

        trade = BacktestTrade(
            signal_id=data["signal_id"],
            symbol=data["symbol"],
            timeframe=data["timeframe"],
            outcome="INVALID",
            entry_price=data["entry"],
            average_entry_price=0.0,
            stop_loss=data["stop_loss"],
            target_1=data["target_1"],
            target_2=data["target_2"],
            target_3=data["target_3"],
            initial_capital=self.initial_capital,
        )

        if not eligible_candles:
            trade.outcome = "OPEN"
            return trade

        deadline = signal_time.timestamp() + (
            self.max_holding_hours * 3600
        )

        remaining_capital = (
            self.initial_capital
            * self.risk_percent
            / 100.0
        )

        if remaining_capital <= 0:
            raise BacktestError(
                "Position capital is zero."
            )

        # Position quantity is based on the entry price,
        # including estimated entry slippage.
        effective_entry = self._buy_execution_price(
            data["entry"]
        )

        quantity = (
            remaining_capital
            / (
                effective_entry
                * (1 + self.fee_rate)
            )
        )

        if quantity <= 0 or not math.isfinite(quantity):
            raise BacktestError(
                "Invalid simulated position quantity."
            )

        trade.position_quantity = quantity
        trade.remaining_quantity = quantity
        trade.average_entry_price = effective_entry

        trade.entry_slippage_usdt = (
            (effective_entry - data["entry"]) * quantity
        )

        trade.entry_fee_usdt = (
            effective_entry * quantity * self.fee_rate
        )

        entry_found = False
        entry_candle = None

        # ------------------------------------------
        # Find entry touch
        # ------------------------------------------

        for candle in eligible_candles:

            if candle["close_time"].timestamp() > deadline:
                break

            if (
                candle["low"] <= data["entry"]
                <= candle["high"]
            ):
                entry_found = True
                entry_candle = candle

                trade.entry_time = (
                    candle["close_time"].isoformat()
                )

                break

        if not entry_found:
            trade.outcome = "EXPIRED"
            trade.remaining_quantity = 0.0
            trade.position_quantity = 0.0
            trade.entry_fee_usdt = 0.0
            trade.entry_slippage_usdt = 0.0
            return trade

        trade.outcome = "OPEN"

        allocation = self.target_allocation

        target_map = [
            ("T1", data["target_1"], allocation["T1"]),
            ("T2", data["target_2"], allocation["T2"]),
            ("T3", data["target_3"], allocation["T3"]),
        ]

        # ------------------------------------------
        # Process candles after entry.
        # Entry candle itself is processed too because
        # OHLC data cannot reveal the exact intrabar path.
        # If SL and target are both touched, SL wins.
        # ------------------------------------------

        start_index = eligible_candles.index(
            entry_candle
        )

        for candle in eligible_candles[start_index:]:

            if candle["close_time"].timestamp() > deadline:
                break

            trade.candles_processed += 1

            high = candle["high"]
            low = candle["low"]

            # Conservative intrabar ambiguity handling.
            if low <= data["stop_loss"]:

                self._execute_exit(
                    trade,
                    data["stop_loss"],
                    trade.remaining_quantity,
                )

                trade.remaining_quantity = 0.0
                trade.outcome = "STOP_LOSS"

                trade.exit_time = (
                    candle["close_time"].isoformat()
                )

                break

            for target_name, target_price, fraction in target_map:

                if target_name in trade.reached_targets:
                    continue

                if high < target_price:
                    continue

                # T1 and T2 exit a fraction of the
                # original position, not remaining quantity.
                target_quantity = (
                    trade.position_quantity * fraction
                )

                target_quantity = min(
                    target_quantity,
                    trade.remaining_quantity,
                )

                if target_quantity <= 0:
                    continue

                self._execute_target(
                    trade,
                    target_name,
                    target_price,
                    target_quantity,
                )

                trade.remaining_quantity = max(
                    0.0,
                    trade.remaining_quantity - target_quantity,
                )

                trade.reached_targets.append(
                    target_name
                )

                if target_name == "T3":

                    if trade.remaining_quantity > 0:
                        self._execute_exit(
                            trade,
                            target_price,
                            trade.remaining_quantity,
                        )

                        trade.remaining_quantity = 0.0

                    trade.outcome = "T3"

                    trade.exit_time = (
                        candle["close_time"].isoformat()
                    )

                    break

            if trade.outcome == "T3":
                break

        # ------------------------------------------
        # End of available history
        # ------------------------------------------

        if trade.outcome == "OPEN":

            last_candle = eligible_candles[-1]

            if (
                last_candle["close_time"].timestamp()
                >= deadline
            ):
                # Time expiry: close remaining quantity
                # at the last available candle close.
                if trade.remaining_quantity > 0:

                    self._execute_exit(
                        trade,
                        last_candle["close"],
                        trade.remaining_quantity,
                    )

                    trade.remaining_quantity = 0.0

                trade.outcome = "EXPIRED"

                trade.exit_time = (
                    last_candle["close_time"].isoformat()
                )

        # ------------------------------------------
        # Final PNL
        # ------------------------------------------

        trade.total_fees_usdt = (
            trade.entry_fee_usdt
            + trade.exit_fee_usdt
        )

        trade.net_pnl_usdt = (
            trade.gross_pnl_usdt
            - trade.total_fees_usdt
        )

        trade.net_return_percent = (
            trade.net_pnl_usdt
            / trade.initial_capital
            * 100
        )

        trade.exit_slippage_usdt = max(
            0.0,
            trade.exit_slippage_usdt,
        )

        return trade

    # --------------------------------------------------
    # EXECUTE SIMULATED TARGET
    # --------------------------------------------------

    def _execute_target(
        self,
        trade: BacktestTrade,
        target_name: str,
        reference_price: float,
        quantity: float,
    ) -> None:

        execution_price = self._sell_execution_price(
            reference_price
        )

        gross = (
            execution_price
            - trade.average_entry_price
        ) * quantity

        exit_fee = (
            execution_price
            * quantity
            * self.fee_rate
        )

        slippage = (
            reference_price - execution_price
        ) * quantity

        trade.gross_pnl_usdt += gross
        trade.exit_fee_usdt += exit_fee
        trade.exit_slippage_usdt += slippage

        if target_name == "T1":
            trade.t1_filled_quantity += quantity

        elif target_name == "T2":
            trade.t2_filled_quantity += quantity

        elif target_name == "T3":
            trade.t3_filled_quantity += quantity

    # --------------------------------------------------
    # EXECUTE SIMULATED EXIT
    # --------------------------------------------------

    def _execute_exit(
        self,
        trade: BacktestTrade,
        reference_price: float,
        quantity: float,
    ) -> None:

        if quantity <= 0:
            return

        execution_price = self._sell_execution_price(
            reference_price
        )

        gross = (
            execution_price
            - trade.average_entry_price
        ) * quantity

        exit_fee = (
            execution_price
            * quantity
            * self.fee_rate
        )

        slippage = (
            reference_price - execution_price
        ) * quantity

        trade.gross_pnl_usdt += gross
        trade.exit_fee_usdt += exit_fee
        trade.exit_slippage_usdt += slippage

    # --------------------------------------------------
    # MULTIPLE SIGNALS
    # --------------------------------------------------

    def run(
        self,
        signals: list[Any],
        candles_by_symbol: dict[str, list[Any]],
    ) -> dict[str, Any]:

        if not isinstance(signals, (list, tuple)):
            raise BacktestError(
                "Signals must be a list or tuple."
            )

        if not isinstance(candles_by_symbol, dict):
            raise BacktestError(
                "candles_by_symbol must be a dictionary."
            )

        trades = []
        errors = []

        seen_ids = set()

        for raw_signal in signals:

            try:
                signal = self._normalize_signal(raw_signal)

                signal_id = signal["signal_id"]

                if signal_id in seen_ids:
                    errors.append({
                        "signal_id": signal_id,
                        "error": "Duplicate signal ID.",
                    })
                    continue

                seen_ids.add(signal_id)

                symbol = signal["symbol"]

                candles = candles_by_symbol.get(
                    symbol,
                    [],
                )

                trade = self.backtest_signal(
                    raw_signal,
                    candles,
                )

                trades.append(trade)

            except Exception as exc:

                LOGGER.exception(
                    "Backtest failed for a signal."
                )

                errors.append({
                    "signal_id": str(
                        self._get(
                            raw_signal,
                            "signal_id",
                            default="UNKNOWN",
                        )
                    ),
                    "error": str(exc),
                })

        trade_dicts = [
            trade.to_dict()
            for trade in trades
        ]

        return {
            "file_version": FILE_VERSION,
            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),

            "configuration": {
                "initial_capital_usdt": self.initial_capital,
                "risk_per_trade_percent": self.risk_percent,
                "fee_rate_per_side": self.fee_rate,
                "slippage_rate_per_side": self.slippage_rate,
                "max_holding_hours": self.max_holding_hours,
                "target_allocation": self.target_allocation,
                "same_candle_priority": (
                    "STOP_LOSS_FIRST"
                    if self.conservative_same_candle
                    else "UNSPECIFIED"
                ),
            },

            "summary": self.calculate_metrics(
                trades
            ),

            "trades": trade_dicts,

            "errors": errors,

            "limitations": [
                "Historical simulation is not proof of future profitability.",
                "Entry touches are not confirmed real fills.",
                "OHLC candles cannot reveal exact intrabar price sequence.",
                "Stop-loss and target collisions use conservative assumptions.",
                "Market impact and order-book depth are not fully simulated.",
                "Historical signals must be generated without future data.",
            ],
        }

    # --------------------------------------------------
    # PERFORMANCE METRICS
    # --------------------------------------------------

    def calculate_metrics(
        self,
        trades: list[BacktestTrade],
    ) -> dict[str, Any]:

        total = len(trades)

        expired = sum(
            1 for trade in trades
            if trade.outcome == "EXPIRED"
        )

        stop_losses = sum(
            1 for trade in trades
            if trade.outcome == "STOP_LOSS"
        )

        t3_wins = sum(
            1 for trade in trades
            if trade.outcome == "T3"
        )

        open_trades = sum(
            1 for trade in trades
            if trade.outcome == "OPEN"
        )

        decisive = [
            trade for trade in trades
            if trade.outcome in {"T3", "STOP_LOSS"}
        ]

        winners = [
            trade for trade in decisive
            if trade.net_pnl_usdt > 0
        ]

        losers = [
            trade for trade in decisive
            if trade.net_pnl_usdt < 0
        ]

        net_values = [
            trade.net_pnl_usdt
            for trade in trades
            if trade.outcome in {"T3", "STOP_LOSS", "EXPIRED"}
        ]

        total_net_pnl = sum(net_values)

        gross_profit = sum(
            trade.net_pnl_usdt
            for trade in trades
            if trade.net_pnl_usdt > 0
        )

        gross_loss = abs(
            sum(
                trade.net_pnl_usdt
                for trade in trades
                if trade.net_pnl_usdt < 0
            )
        )

        profit_factor = (
            gross_profit / gross_loss
            if gross_loss > 0
            else (
                float("inf")
                if gross_profit > 0
                else None
            )
        )

        win_rate = (
            len(winners) / len(decisive) * 100
            if decisive
            else None
        )

        average_win = (
            sum(
                trade.net_pnl_usdt
                for trade in winners
            ) / len(winners)
            if winners
            else None
        )

        average_loss = (
            sum(
                trade.net_pnl_usdt
                for trade in losers
            ) / len(losers)
            if losers
            else None
        )

        expectancy = (
            sum(
                trade.net_pnl_usdt
                for trade in decisive
            ) / len(decisive)
            if decisive
            else None
        )

        return {
            "total_signals": total,
            "decisive_trades": len(decisive),

            "t3_wins": t3_wins,
            "stop_losses": stop_losses,
            "expired": expired,
            "open": open_trades,

            "profitable_decisive_trades": len(winners),
            "losing_decisive_trades": len(losers),

            "win_rate_percent": (
                round(win_rate, 2)
                if win_rate is not None
                else None
            ),

            "net_pnl_usdt": round(
                total_net_pnl,
                8,
            ),

            "average_win_usdt": (
                round(average_win, 8)
                if average_win is not None
                else None
            ),

            "average_loss_usdt": (
                round(average_loss, 8)
                if average_loss is not None
                else None
            ),

            "expectancy_usdt": (
                round(expectancy, 8)
                if expectancy is not None
                else None
            ),

            "profit_factor": (
                round(profit_factor, 4)
                if (
                    profit_factor is not None
                    and math.isfinite(profit_factor)
                )
                else (
                    "INFINITE"
                    if profit_factor == float("inf")
                    else None
                )
            ),

            "total_fees_usdt": round(
                sum(
                    trade.total_fees_usdt
                    for trade in trades
                ),
                8,
            ),

            "total_entry_slippage_usdt": round(
                sum(
                    trade.entry_slippage_usdt
                    for trade in trades
                ),
                8,
            ),

            "total_exit_slippage_usdt": round(
                sum(
                    trade.exit_slippage_usdt
                    for trade in trades
                ),
                8,
            ),

            "return_on_initial_capital_percent": round(
                total_net_pnl
                / self.initial_capital
                * 100,
                4,
            ),

            "metrics_note": (
                "Win rate uses decisive T3 and STOP_LOSS outcomes. "
                "Expired/open trades are excluded from win-rate denominator. "
                "Net PNL includes simulated fees and slippage."
            ),
        }
