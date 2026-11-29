
"""
File: risk_manager.py
System: Binance Spot Smart Signal Scanner V4
Code Version: 4.0.0
Formula Version: 4.0
Python: 3.11+

Purpose:
- Calculate risk-based Spot position size.
- Enforce maximum capital risk per trade.
- Include entry/exit trading fees.
- Include estimated entry/exit slippage.
- Calculate net reward-to-risk ratios.
- Enforce available Spot capital limits.
- Reject invalid or economically unsuitable trades.

Spot only:
- No futures.
- No margin.
- No leverage.
- No short selling.

Important:
- Position sizing is based on estimated stop execution.
- Actual execution may differ due to gaps and liquidity.
- This module does not place orders.
"""

from __future__ import annotations

import math

from dataclasses import dataclass, asdict
from typing import Any, Optional


@dataclass(frozen=True)
class RiskResult:
    symbol: str

    valid: bool
    approved: bool
    status: str

    capital_usdt: float
    risk_budget_usdt: float
    maximum_risk_percent: float

    entry_price: float
    stop_loss: float

    position_quantity: float
    position_value_usdt: float
    estimated_entry_cost_usdt: float

    estimated_entry_fee_usdt: float
    estimated_exit_fee_usdt: float

    estimated_entry_slippage_usdt: float
    estimated_stop_slippage_usdt: float

    estimated_max_loss_usdt: float
    actual_risk_percent: float

    target_1: Optional[float]
    target_2: Optional[float]
    target_3: Optional[float]

    net_profit_t1_usdt: Optional[float]
    net_profit_t2_usdt: Optional[float]
    net_profit_t3_usdt: Optional[float]

    net_rr_t1: Optional[float]
    net_rr_t2: Optional[float]
    net_rr_t3: Optional[float]

    capital_utilization_percent: float

    warnings: tuple[str, ...]
    rejection_reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RiskManager:
    """
    Spot position sizing and risk validation.

    Example:

        manager = RiskManager()

        result = manager.analyze(
            signal=entry_plan,
            capital_usdt=100.0,
        )

    Input signal may be a dictionary or an object
    containing:

        symbol
        entry_price
        stop_loss
        target_1
        target_2
        target_3

    EntryEngine's EntryPlan is also supported.

    All calculations are performed in USDT quote terms.

    Fee and slippage values are percentage rates:
        0.10 = 0.10%
        0.05 = 0.05%
    """

    VERSION = "4.0.0"

    def __init__(
        self,
        max_risk_percent: float = 1.0,
        entry_fee_percent: float = 0.10,
        exit_fee_percent: float = 0.10,
        entry_slippage_percent: float = 0.05,
        exit_slippage_percent: float = 0.05,
        min_net_reward_risk: float = 1.50,
        max_capital_allocation_percent: float = 100.0,
        minimum_notional_usdt: float = 5.0,
        quantity_precision: int = 8,
    ) -> None:

        self.max_risk_percent = float(max_risk_percent)

        self.entry_fee_percent = float(entry_fee_percent)
        self.exit_fee_percent = float(exit_fee_percent)

        self.entry_slippage_percent = float(
            entry_slippage_percent
        )

        self.exit_slippage_percent = float(
            exit_slippage_percent
        )

        self.min_net_reward_risk = float(
            min_net_reward_risk
        )

        self.max_capital_allocation_percent = float(
            max_capital_allocation_percent
        )

        self.minimum_notional_usdt = float(
            minimum_notional_usdt
        )

        self.quantity_precision = quantity_precision

        self._validate_config()

    def _validate_config(self) -> None:

        values = {
            "max_risk_percent": self.max_risk_percent,
            "entry_fee_percent": self.entry_fee_percent,
            "exit_fee_percent": self.exit_fee_percent,
            "entry_slippage_percent": (
                self.entry_slippage_percent
            ),
            "exit_slippage_percent": (
                self.exit_slippage_percent
            ),
            "min_net_reward_risk": self.min_net_reward_risk,
            "max_capital_allocation_percent": (
                self.max_capital_allocation_percent
            ),
            "minimum_notional_usdt": (
                self.minimum_notional_usdt
            ),
        }

        for name, value in values.items():

            if not math.isfinite(value):
                raise ValueError(
                    f"{name} must be finite."
                )

        if not 0 < self.max_risk_percent <= 100:
            raise ValueError(
                "max_risk_percent must be above 0 and at most 100."
            )

        for name, value in (
            ("entry_fee_percent", self.entry_fee_percent),
            ("exit_fee_percent", self.exit_fee_percent),
            (
                "entry_slippage_percent",
                self.entry_slippage_percent,
            ),
            (
                "exit_slippage_percent",
                self.exit_slippage_percent,
            ),
        ):
            if not 0 <= value < 100:
                raise ValueError(
                    f"{name} must be between 0 and 100."
                )

        if self.min_net_reward_risk <= 0:
            raise ValueError(
                "min_net_reward_risk must be positive."
            )

        if not 0 < self.max_capital_allocation_percent <= 100:
            raise ValueError(
                "max_capital_allocation_percent must be "
                "above 0 and at most 100."
            )

        if self.minimum_notional_usdt < 0:
            raise ValueError(
                "minimum_notional_usdt cannot be negative."
            )

        if (
            isinstance(self.quantity_precision, bool)
            or not isinstance(self.quantity_precision, int)
            or not 0 <= self.quantity_precision <= 16
        ):
            raise ValueError(
                "quantity_precision must be an integer from 0 to 16."
            )

    @staticmethod
    def _get(
        obj: Any,
        *names: str,
        default: Any = None,
    ) -> Any:

        for name in names:

            if isinstance(obj, dict):
                if name in obj:
                    return obj[name]

            elif hasattr(obj, name):
                return getattr(obj, name)

        return default

    @staticmethod
    def _number(value: Any) -> Optional[float]:

        if value is None or isinstance(value, bool):
            return None

        try:
            result = float(value)

        except (TypeError, ValueError, OverflowError):
            return None

        if not math.isfinite(result):
            return None

        return result

    @staticmethod
    def _round_quantity(
        quantity: float,
        precision: int,
    ) -> float:

        factor = 10 ** precision

        return math.floor(
            quantity * factor + 1e-12
        ) / factor

    @staticmethod
    def _empty_result(
        symbol: str,
        capital: float,
        risk_percent: float,
        entry: float,
        stop: float,
        reasons: list[str],
        warnings: Optional[list[str]] = None,
    ) -> RiskResult:

        return RiskResult(
            symbol=symbol,
            valid=False,
            approved=False,
            status="REJECTED",
            capital_usdt=capital,
            risk_budget_usdt=0.0,
            maximum_risk_percent=risk_percent,
            entry_price=entry,
            stop_loss=stop,
            position_quantity=0.0,
            position_value_usdt=0.0,
            estimated_entry_cost_usdt=0.0,
            estimated_entry_fee_usdt=0.0,
            estimated_exit_fee_usdt=0.0,
            estimated_entry_slippage_usdt=0.0,
            estimated_stop_slippage_usdt=0.0,
            estimated_max_loss_usdt=0.0,
            actual_risk_percent=0.0,
            target_1=None,
            target_2=None,
            target_3=None,
            net_profit_t1_usdt=None,
            net_profit_t2_usdt=None,
            net_profit_t3_usdt=None,
            net_rr_t1=None,
            net_rr_t2=None,
            net_rr_t3=None,
            capital_utilization_percent=0.0,
            warnings=tuple(warnings or []),
            rejection_reasons=tuple(reasons),
        )

    def _net_profit(
        self,
        quantity: float,
        entry: float,
        target: float,
    ) -> float:

        entry_fee_rate = self.entry_fee_percent / 100.0
        exit_fee_rate = self.exit_fee_percent / 100.0

        entry_slippage_rate = (
            self.entry_slippage_percent / 100.0
        )

        exit_slippage_rate = (
            self.exit_slippage_percent / 100.0
        )

        effective_entry = entry * (
            1.0 + entry_slippage_rate
        )

        effective_exit = target * (
            1.0 - exit_slippage_rate
        )

        entry_cost = quantity * effective_entry

        exit_value = quantity * effective_exit

        entry_fee = entry_cost * entry_fee_rate
        exit_fee = exit_value * exit_fee_rate

        return (
            exit_value
            - entry_cost
            - entry_fee
            - exit_fee
        )

    def analyze(
        self,
        signal: Any,
        capital_usdt: float,
        minimum_net_rr: Optional[float] = None,
    ) -> RiskResult:

        capital = self._number(capital_usdt)

        if capital is None or capital <= 0:
            return self._empty_result(
                "UNKNOWN",
                0.0,
                self.max_risk_percent,
                0.0,
                0.0,
                ["Invalid available Spot capital."],
            )

        symbol = str(
            self._get(
                signal,
                "symbol",
                default="UNKNOWN",
            )
        ).upper()

        entry = self._number(
            self._get(
                signal,
                "entry_price",
                "entry",
            )
        )

        stop = self._number(
            self._get(
                signal,
                "stop_loss",
                "stop",
            )
        )

        target_1 = self._number(
            self._get(signal, "target_1", "t1")
        )

        target_2 = self._number(
            self._get(signal, "target_2", "t2")
        )

        target_3 = self._number(
            self._get(signal, "target_3", "t3")
        )

        if entry is None or entry <= 0:
            return self._empty_result(
                symbol,
                capital,
                self.max_risk_percent,
                0.0,
                0.0,
                ["Invalid or missing entry price."],
            )

        if stop is None or stop <= 0 or stop >= entry:
            return self._empty_result(
                symbol,
                capital,
                self.max_risk_percent,
                entry,
                stop or 0.0,
                ["Invalid Spot BUY stop loss."],
            )

        targets = (
            ("T1", target_1),
            ("T2", target_2),
            ("T3", target_3),
        )

        for name, target in targets:

            if target is not None and target <= entry:
                return self._empty_result(
                    symbol,
                    capital,
                    self.max_risk_percent,
                    entry,
                    stop,
                    [
                        f"{name} must be above entry for Spot BUY."
                    ],
                )

        if target_2 is None:
            return self._empty_result(
                symbol,
                capital,
                self.max_risk_percent,
                entry,
                stop,
                ["T2 target is required for net R:R validation."],
            )

        minimum_rr = (
            self._number(minimum_net_rr)
            if minimum_net_rr is not None
            else self.min_net_reward_risk
        )

        if minimum_rr is None or minimum_rr <= 0:
            return self._empty_result(
                symbol,
                capital,
                self.max_risk_percent,
                entry,
                stop,
                ["Invalid minimum net reward-to-risk ratio."],
            )

        warnings: list[str] = []
        rejection_reasons: list[str] = []

        risk_budget = (
            capital * self.max_risk_percent / 100.0
        )

        entry_fee_rate = self.entry_fee_percent / 100.0
        exit_fee_rate = self.exit_fee_percent / 100.0

        entry_slippage_rate = (
            self.entry_slippage_percent / 100.0
        )

        exit_slippage_rate = (
            self.exit_slippage_percent / 100.0
        )

        effective_entry = entry * (
            1.0 + entry_slippage_rate
        )

        effective_stop = stop * (
            1.0 - exit_slippage_rate
        )

        if effective_stop <= 0:
            return self._empty_result(
                symbol,
                capital,
                self.max_risk_percent,
                entry,
                stop,
                ["Invalid estimated stop execution price."],
            )

        # Entry cash requirement per unit.
        entry_cash_per_unit = (
            effective_entry * (1.0 + entry_fee_rate)
        )

        # Estimated loss per unit including both fees
        # and entry/stop slippage.
        stop_exit_value_per_unit = effective_stop

        stop_exit_fee_per_unit = (
            stop_exit_value_per_unit * exit_fee_rate
        )

        loss_per_unit = (
            entry_cash_per_unit
            - stop_exit_value_per_unit
            + stop_exit_fee_per_unit
        )

        if loss_per_unit <= 0:
            return self._empty_result(
                symbol,
                capital,
                self.max_risk_percent,
                entry,
                stop,
                ["Calculated loss per unit is invalid."],
            )

        # Risk-based quantity.
        risk_quantity = risk_budget / loss_per_unit

        # Spot capital constraint: cannot spend more than
        # available capital after estimated entry fee.
        maximum_allocation = (
            capital
            * self.max_capital_allocation_percent
            / 100.0
        )

        capital_quantity = (
            maximum_allocation / entry_cash_per_unit
        )

        quantity = min(
            risk_quantity,
            capital_quantity,
        )

        quantity = self._round_quantity(
            quantity,
            self.quantity_precision,
        )

        if quantity <= 0:
            return self._empty_result(
                symbol,
                capital,
                self.max_risk_percent,
                entry,
                stop,
                ["Calculated Spot position quantity is zero."],
            )

        position_value = quantity * entry

        entry_cost = quantity * entry_cash_per_unit

        if entry_cost > maximum_allocation + 1e-8:
            return self._empty_result(
                symbol,
                capital,
                self.max_risk_percent,
                entry,
                stop,
                ["Position exceeds available Spot allocation."],
            )

        if position_value < self.minimum_notional_usdt:
            return self._empty_result(
                symbol,
                capital,
                self.max_risk_percent,
                entry,
                stop,
                [
                    "Position is below configured minimum notional."
                ],
                [
                    "Available capital may be too small for this setup."
                ],
            )

        entry_fee = (
            quantity * effective_entry * entry_fee_rate
        )

        stop_exit_fee = (
            quantity
            * effective_stop
            * exit_fee_rate
        )

        entry_slippage = (
            quantity * (effective_entry - entry)
        )

        stop_slippage = (
            quantity * (stop - effective_stop)
        )

        max_loss = (
            quantity * loss_per_unit
        )

        actual_risk_percent = (
            max_loss / capital * 100.0
        )

        if actual_risk_percent > (
            self.max_risk_percent + 0.0001
        ):
            rejection_reasons.append(
                "Calculated risk exceeds maximum risk limit."
            )

        # Net target profits after fees and slippage.
        profits: dict[str, Optional[float]] = {}
        ratios: dict[str, Optional[float]] = {}

        for name, target in targets:

            if target is None:
                profits[name] = None
                ratios[name] = None
                continue

            profit = self._net_profit(
                quantity,
                entry,
                target,
            )

            profits[name] = profit

            ratios[name] = (
                profit / max_loss
                if max_loss > 0
                else None
            )

            if profit <= 0:
                warnings.append(
                    f"{name} produces no positive net profit."
                )

        net_rr_t2 = ratios["T2"]

        if net_rr_t2 is None or net_rr_t2 < minimum_rr:
            rejection_reasons.append(
                "T2 net reward-to-risk is below required minimum."
            )

        if (
            self.max_capital_allocation_percent < 100
            and entry_cost >= maximum_allocation * 0.999
        ):
            warnings.append(
                "Position uses nearly all permitted allocation."
            )

        if actual_risk_percent < (
            self.max_risk_percent * 0.95
        ):
            warnings.append(
                "Actual risk is below the maximum because "
                "Spot capital or quantity precision limited sizing."
            )

        if rejection_reasons:
            status = "REJECTED"
            approved = False
        else:
            status = "APPROVED"
            approved = True

        return RiskResult(
            symbol=symbol,
            valid=True,
            approved=approved,
            status=status,
            capital_usdt=round(capital, 4),
            risk_budget_usdt=round(risk_budget, 6),
            maximum_risk_percent=self.max_risk_percent,
            entry_price=round(entry, 12),
            stop_loss=round(stop, 12),
            position_quantity=quantity,
            position_value_usdt=round(position_value, 6),
            estimated_entry_cost_usdt=round(entry_cost, 6),
            estimated_entry_fee_usdt=round(entry_fee, 6),
            estimated_exit_fee_usdt=round(stop_exit_fee, 6),
            estimated_entry_slippage_usdt=round(
                entry_slippage,
                6,
            ),
            estimated_stop_slippage_usdt=round(
                stop_slippage,
                6,
            ),
            estimated_max_loss_usdt=round(max_loss, 6),
            actual_risk_percent=round(
                actual_risk_percent,
                6,
            ),
            target_1=target_1,
            target_2=target_2,
            target_3=target_3,
            net_profit_t1_usdt=(
                round(profits["T1"], 6)
                if profits["T1"] is not None
                else None
            ),
            net_profit_t2_usdt=(
                round(profits["T2"], 6)
                if profits["T2"] is not None
                else None
            ),
            net_profit_t3_usdt=(
                round(profits["T3"], 6)
                if profits["T3"] is not None
                else None
            ),
            net_rr_t1=(
                round(ratios["T1"], 4)
                if ratios["T1"] is not None
                else None
            ),
            net_rr_t2=(
                round(ratios["T2"], 4)
                if ratios["T2"] is not None
                else None
            ),
            net_rr_t3=(
                round(ratios["T3"], 4)
                if ratios["T3"] is not None
                else None
            ),
            capital_utilization_percent=round(
                entry_cost / capital * 100.0,
                4,
            ),
            warnings=tuple(warnings),
            rejection_reasons=tuple(rejection_reasons),
        )

    def evaluate(
        self,
        signal: Any,
        capital_usdt: float,
        minimum_net_rr: Optional[float] = None,
    ) -> RiskResult:
        """Compatibility alias for analyze()."""
        return self.analyze(
            signal=signal,
            capital_usdt=capital_usdt,
            minimum_net_rr=minimum_net_rr,
        )
