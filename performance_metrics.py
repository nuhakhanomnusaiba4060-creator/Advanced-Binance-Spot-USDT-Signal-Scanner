
"""
File: performance_metrics.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.0

Purpose:
- Calculate detailed backtest performance metrics.
- Measure profitability, drawdown and consistency.
- Compare Scalp and Swing strategies.
- Group results by symbol, timeframe and strategy.
- Analyze consecutive wins and losses.

Important:
- Uses simulated trade results.
- Net PNL must already include fees and slippage.
- Open and invalid trades are excluded from completed-trade metrics.
- No fabricated execution data.
- Spot only. No Futures. No Margin.
"""

from __future__ import annotations

import math
import logging

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Optional


LOGGER = logging.getLogger(__name__)

FILE_VERSION = "4.0.0"

COMPLETED_OUTCOMES = {
    "T3",
    "STOP_LOSS",
    "EXPIRED",
}

VALID_OUTCOMES = {
    "T3",
    "STOP_LOSS",
    "EXPIRED",
    "OPEN",
    "INVALID",
}


class PerformanceMetricsError(Exception):
    """Performance metrics error."""


class PerformanceMetrics:
    """
    Detailed performance metrics calculator.

    Expected trade fields:
        outcome
        net_pnl_usdt
        gross_pnl_usdt
        total_fees_usdt
        entry_slippage_usdt
        exit_slippage_usdt
        symbol
        timeframe
        strategy
        entry_time
        exit_time

    Optional:
        initial_capital
        net_return_percent
    """

    def __init__(
        self,
        initial_capital_usdt: float = 1000.0,
    ):
        self.initial_capital = self._positive(
            initial_capital_usdt,
            "initial_capital_usdt",
        )

    # --------------------------------------------------
    # VALIDATION
    # --------------------------------------------------

    @staticmethod
    def _number(value: Any) -> Optional[float]:
        try:
            if isinstance(value, bool) or value is None:
                return None

            number = float(value)

            if not math.isfinite(number):
                return None

            return number

        except (ValueError, TypeError, OverflowError):
            return None

    @classmethod
    def _positive(
        cls,
        value: Any,
        name: str,
    ) -> float:

        number = cls._number(value)

        if number is None or number <= 0:
            raise PerformanceMetricsError(
                f"{name} must be positive and finite."
            )

        return number

    @staticmethod
    def _get(
        data: Any,
        *names: str,
        default=None,
    ):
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
    def _safe_divide(
        numerator: float,
        denominator: float,
    ) -> Optional[float]:

        if denominator == 0:
            return None

        return numerator / denominator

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
                    return PerformanceMetrics._parse_time(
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

    # --------------------------------------------------
    # NORMALIZE TRADES
    # --------------------------------------------------

    def normalize_trades(
        self,
        trades: list[Any],
    ) -> list[dict[str, Any]]:

        if not isinstance(trades, (list, tuple)):
            raise PerformanceMetricsError(
                "Trades must be a list or tuple."
            )

        normalized = []
        seen = set()

        for trade in trades:

            outcome = str(
                self._get(
                    trade,
                    "outcome",
                    default="INVALID",
                )
            ).upper()

            if outcome not in VALID_OUTCOMES:
                outcome = "INVALID"

            signal_id = str(
                self._get(
                    trade,
                    "signal_id",
                    "id",
                    default=f"UNKNOWN-{len(normalized)}",
                )
            )

            if signal_id in seen:
                LOGGER.warning(
                    "Duplicate trade skipped: %s",
                    signal_id,
                )
                continue

            seen.add(signal_id)

            pnl = self._number(
                self._get(
                    trade,
                    "net_pnl_usdt",
                    default=0.0,
                )
            )

            gross = self._number(
                self._get(
                    trade,
                    "gross_pnl_usdt",
                    default=0.0,
                )
            )

            fees = self._number(
                self._get(
                    trade,
                    "total_fees_usdt",
                    default=0.0,
                )
            )

            entry_slippage = self._number(
                self._get(
                    trade,
                    "entry_slippage_usdt",
                    default=0.0,
                )
            )

            exit_slippage = self._number(
                self._get(
                    trade,
                    "exit_slippage_usdt",
                    default=0.0,
                )
            )

            if None in (
                pnl,
                gross,
                fees,
                entry_slippage,
                exit_slippage,
            ):
                outcome = "INVALID"
                pnl = 0.0
                gross = 0.0
                fees = 0.0
                entry_slippage = 0.0
                exit_slippage = 0.0

            entry_time = self._parse_time(
                self._get(trade, "entry_time")
            )

            exit_time = self._parse_time(
                self._get(trade, "exit_time")
            )

            normalized.append({
                "signal_id": signal_id,

                "symbol": str(
                    self._get(
                        trade,
                        "symbol",
                        default="UNKNOWN",
                    )
                ).upper(),

                "timeframe": str(
                    self._get(
                        trade,
                        "timeframe",
                        default="UNKNOWN",
                    )
                ).upper(),

                "strategy": str(
                    self._get(
                        trade,
                        "strategy",
                        default="UNKNOWN",
                    )
                ),

                "outcome": outcome,

                "net_pnl_usdt": pnl,
                "gross_pnl_usdt": gross,
                "total_fees_usdt": fees,

                "entry_slippage_usdt": entry_slippage,
                "exit_slippage_usdt": exit_slippage,

                "entry_time": entry_time,
                "exit_time": exit_time,

                "net_return_percent": self._number(
                    self._get(
                        trade,
                        "net_return_percent",
                    )
                ),
            })

        return normalized

    # --------------------------------------------------
    # STREAK ANALYSIS
    # --------------------------------------------------

    @staticmethod
    def _streaks(
        trades: list[dict[str, Any]],
    ) -> dict[str, int]:

        max_wins = 0
        max_losses = 0

        current_wins = 0
        current_losses = 0

        for trade in trades:

            pnl = trade["net_pnl_usdt"]

            if pnl > 0:
                current_wins += 1
                current_losses = 0

            elif pnl < 0:
                current_losses += 1
                current_wins = 0

            else:
                current_wins = 0
                current_losses = 0

            max_wins = max(
                max_wins,
                current_wins,
            )

            max_losses = max(
                max_losses,
                current_losses,
            )

        return {
            "maximum_consecutive_wins": max_wins,
            "maximum_consecutive_losses": max_losses,
        }

    # --------------------------------------------------
    # DRAWDOWN
    # --------------------------------------------------

    def _drawdown(
        self,
        trades: list[dict[str, Any]],
    ) -> dict[str, Any]:

        equity = self.initial_capital
        peak = equity

        maximum_drawdown_usdt = 0.0
        maximum_drawdown_percent = 0.0

        equity_curve = []

        ordered = sorted(
            trades,
            key=lambda item: (
                item["exit_time"]
                or datetime.max.replace(
                    tzinfo=timezone.utc
                )
            ),
        )

        for trade in ordered:

            equity += trade["net_pnl_usdt"]

            peak = max(
                peak,
                equity,
            )

            drawdown = peak - equity

            drawdown_percent = (
                drawdown / peak * 100
                if peak > 0
                else 0.0
            )

            maximum_drawdown_usdt = max(
                maximum_drawdown_usdt,
                drawdown,
            )

            maximum_drawdown_percent = max(
                maximum_drawdown_percent,
                drawdown_percent,
            )

            equity_curve.append({
                "signal_id": trade["signal_id"],
                "exit_time": (
                    trade["exit_time"].isoformat()
                    if trade["exit_time"]
                    else None
                ),
                "equity_usdt": round(equity, 8),
                "peak_equity_usdt": round(peak, 8),
                "drawdown_usdt": round(drawdown, 8),
                "drawdown_percent": round(
                    drawdown_percent,
                    4,
                ),
            })

        return {
            "initial_capital_usdt": round(
                self.initial_capital,
                8,
            ),

            "ending_equity_usdt": round(
                equity,
                8,
            ),

            "maximum_drawdown_usdt": round(
                maximum_drawdown_usdt,
                8,
            ),

            "maximum_drawdown_percent": round(
                maximum_drawdown_percent,
                4,
            ),

            "equity_curve": equity_curve,
        }

    # --------------------------------------------------
    # CORE METRICS
    # --------------------------------------------------

    def calculate(
        self,
        trades: list[Any],
    ) -> dict[str, Any]:

        normalized = self.normalize_trades(trades)

        completed = [
            trade
            for trade in normalized
            if trade["outcome"] in COMPLETED_OUTCOMES
        ]

        decisive = [
            trade
            for trade in completed
            if trade["outcome"] in {
                "T3",
                "STOP_LOSS",
            }
        ]

        wins = [
            trade
            for trade in completed
            if trade["net_pnl_usdt"] > 0
        ]

        losses = [
            trade
            for trade in completed
            if trade["net_pnl_usdt"] < 0
        ]

        breakeven = [
            trade
            for trade in completed
            if trade["net_pnl_usdt"] == 0
        ]

        positive_sum = sum(
            trade["net_pnl_usdt"]
            for trade in completed
            if trade["net_pnl_usdt"] > 0
        )

        negative_sum = abs(
            sum(
                trade["net_pnl_usdt"]
                for trade in completed
                if trade["net_pnl_usdt"] < 0
            )
        )

        net_pnl = sum(
            trade["net_pnl_usdt"]
            for trade in completed
        )

        gross_pnl = sum(
            trade["gross_pnl_usdt"]
            for trade in completed
        )

        total_fees = sum(
            trade["total_fees_usdt"]
            for trade in completed
        )

        entry_slippage = sum(
            trade["entry_slippage_usdt"]
            for trade in completed
        )

        exit_slippage = sum(
            trade["exit_slippage_usdt"]
            for trade in completed
        )

        profit_factor = self._safe_divide(
            positive_sum,
            negative_sum,
        )

        win_rate = self._safe_divide(
            len(wins),
            len(completed),
        )

        decisive_win_rate = self._safe_divide(
            sum(
                1
                for trade in decisive
                if trade["net_pnl_usdt"] > 0
            ),
            len(decisive),
        )

        average_win = self._safe_divide(
            positive_sum,
            len(wins),
        )

        average_loss = self._safe_divide(
            negative_sum,
            len(losses),
        )

        average_trade = self._safe_divide(
            net_pnl,
            len(completed),
        )

        payoff_ratio = (
            self._safe_divide(
                average_win,
                average_loss,
            )
            if average_win is not None
            and average_loss is not None
            and average_loss > 0
            else None
        )

        expectancy = average_trade

        expectancy_r = None

        # R-multiple requires actual initial risk per trade.
        # It is deliberately not inferred from PNL.
        if completed:
            risk_values = [
                self._number(
                    self._get(
                        original,
                        "initial_risk_usdt",
                    )
                )
                for original in trades
            ]

            valid_risk = [
                value
                for value in risk_values
                if value is not None and value > 0
            ]

            if len(valid_risk) == len(completed):
                expectancy_r = self._safe_divide(
                    net_pnl,
                    sum(valid_risk),
                )

        drawdown = self._drawdown(completed)

        return {
            "file_version": FILE_VERSION,

            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),

            "trade_counts": {
                "total_records": len(normalized),
                "completed": len(completed),
                "decisive": len(decisive),
                "wins": len(wins),
                "losses": len(losses),
                "breakeven": len(breakeven),

                "t3_outcomes": sum(
                    1 for trade in completed
                    if trade["outcome"] == "T3"
                ),

                "stop_loss_outcomes": sum(
                    1 for trade in completed
                    if trade["outcome"] == "STOP_LOSS"
                ),

                "expired": sum(
                    1 for trade in normalized
                    if trade["outcome"] == "EXPIRED"
                ),

                "open": sum(
                    1 for trade in normalized
                    if trade["outcome"] == "OPEN"
                ),

                "invalid": sum(
                    1 for trade in normalized
                    if trade["outcome"] == "INVALID"
                ),
            },

            "profitability": {
                "net_pnl_usdt": round(net_pnl, 8),
                "gross_pnl_usdt": round(gross_pnl, 8),

                "return_percent": round(
                    net_pnl
                    / self.initial_capital
                    * 100,
                    4,
                ),

                "profit_factor": (
                    round(profit_factor, 4)
                    if profit_factor is not None
                    else None
                ),

                "win_rate_percent": (
                    round(win_rate * 100, 2)
                    if win_rate is not None
                    else None
                ),

                "decisive_win_rate_percent": (
                    round(
                        decisive_win_rate * 100,
                        2,
                    )
                    if decisive_win_rate is not None
                    else None
                ),

                "average_win_usdt": (
                    round(average_win, 8)
                    if average_win is not None
                    else None
                ),

                "average_loss_usdt": (
                    round(-average_loss, 8)
                    if average_loss is not None
                    else None
                ),

                "payoff_ratio": (
                    round(payoff_ratio, 4)
                    if payoff_ratio is not None
                    else None
                ),

                "expectancy_usdt": (
                    round(expectancy, 8)
                    if expectancy is not None
                    else None
                ),

                "expectancy_r": (
                    round(expectancy_r, 4)
                    if expectancy_r is not None
                    else None
                ),
            },

            "costs": {
                "total_fees_usdt": round(
                    total_fees,
                    8,
                ),

                "entry_slippage_usdt": round(
                    entry_slippage,
                    8,
                ),

                "exit_slippage_usdt": round(
                    exit_slippage,
                    8,
                ),
            },

            "drawdown": drawdown,

            "streaks": self._streaks(
                completed
            ),

            "interpretation": {
                "profit_factor_above_1": (
                    profit_factor is not None
                    and profit_factor > 1
                ),

                "positive_expectancy": (
                    expectancy is not None
                    and expectancy > 0
                ),

                "positive_net_pnl": net_pnl > 0,

                "drawdown_controlled": (
                    drawdown[
                        "maximum_drawdown_percent"
                    ] <= 15
                ),

                "minimum_100_decisive_trades_met": (
                    len(decisive) >= 100
                ),

                "note": (
                    "These are historical simulation metrics, "
                    "not a guarantee of future returns. "
                    "Drawdown assumes sequential allocation of "
                    "the configured initial capital."
                ),
            },
        }

    # --------------------------------------------------
    # GROUP ANALYSIS
    # --------------------------------------------------

    def grouped_analysis(
        self,
        trades: list[Any],
        field: str,
    ) -> dict[str, Any]:

        normalized = self.normalize_trades(trades)

        groups = defaultdict(list)

        for trade in normalized:
            groups[trade[field]].append(trade)

        result = {}

        for key in sorted(groups):
            result[key] = self.calculate(
                groups[key]
            )

        return result

    # --------------------------------------------------
    # SCALP VS SWING
    # --------------------------------------------------

    def strategy_comparison(
        self,
        trades: list[Any],
    ) -> dict[str, Any]:

        normalized = self.normalize_trades(trades)

        scalp = [
            trade
            for trade in normalized
            if trade["timeframe"] in {
                "1M",
                "3M",
                "5M",
                "15M",
            }
        ]

        swing = [
            trade
            for trade in normalized
            if trade["timeframe"] in {
                "30M",
                "1H",
                "2H",
                "4H",
                "1D",
            }
        ]

        return {
            "scalp": self.calculate(scalp),
            "swing": self.calculate(swing),
            "classification_note": (
                "Timeframe-based grouping. "
                "Verify strategy labels before interpreting."
            ),
        }

    # --------------------------------------------------
    # FULL REPORT
    # --------------------------------------------------

    def generate_full_report(
        self,
        trades: list[Any],
    ) -> dict[str, Any]:

        normalized = self.normalize_trades(trades)

        return {
            "file_version": FILE_VERSION,

            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),

            "overall": self.calculate(
                normalized
            ),

            "by_symbol": self.grouped_analysis(
                normalized,
                "symbol",
            ),

            "by_timeframe": self.grouped_analysis(
                normalized,
                "timeframe",
            ),

            "by_strategy": self.grouped_analysis(
                normalized,
                "strategy",
            ),

            "scalp_vs_swing": self.strategy_comparison(
                normalized
            ),

            "limitations": [
                "Historical simulation cannot guarantee future profitability.",
                "Profitability depends on realistic entry and exit assumptions.",
                "Incomplete trade execution data must not be treated as realized PNL.",
                "Maximum drawdown depends on trade ordering and capital allocation.",
                "Correlation and simultaneous position exposure are not modeled here.",
            ],
        }
