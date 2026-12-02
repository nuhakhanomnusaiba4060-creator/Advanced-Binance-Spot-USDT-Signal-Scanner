
"""
File: risk_manager.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.2
Python: 3.11+

Purpose:
- Spot BUY-only position sizing.
- Maximum 1% capital risk per signal.
- Include entry/exit fees and slippage.
- Calculate T1/T2/T3 net R:R and estimated net profit.
- Enforce allocation, minimum quantity and minimum notional limits.
- Never execute orders.

Dependencies:
- Python standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from decimal import Decimal, ROUND_DOWN
from math import isfinite
from typing import Any, Optional


VERSION = "4.0.2"


@dataclass
class RiskResult:
    symbol: str
    valid: bool
    approved: bool
    reason: str

    entry_price: float = 0.0
    stop_loss: float = 0.0
    target_1: float = 0.0
    target_2: float = 0.0
    target_3: float = 0.0

    position_quantity: float = 0.0
    position_value_usdt: float = 0.0
    estimated_entry_cost_usdt: float = 0.0

    actual_risk_usdt: float = 0.0
    actual_risk_percent: float = 0.0

    estimated_stop_exit_fee_usdt: float = 0.0
    estimated_exit_fee_usdt: float = 0.0

    estimated_exit_fee_t1_usdt: float = 0.0
    estimated_exit_fee_t2_usdt: float = 0.0
    estimated_exit_fee_t3_usdt: float = 0.0

    estimated_net_profit_t1_usdt: float = 0.0
    estimated_net_profit_t2_usdt: float = 0.0
    estimated_net_profit_t3_usdt: float = 0.0

    gross_rr_t1: float = 0.0
    gross_rr_t2: float = 0.0
    gross_rr_t3: float = 0.0

    net_rr_t1: float = 0.0
    net_rr_t2: float = 0.0
    net_rr_t3: float = 0.0

    capital_usdt: float = 0.0
    risk_limit_percent: float = 0.0
    allocation_percent: float = 0.0

    entry_fee_rate: float = 0.0
    exit_fee_rate: float = 0.0
    slippage_rate: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def estimated_exit_fee_t1(self) -> float:
        return self.estimated_exit_fee_t1_usdt

    @property
    def estimated_exit_fee_t2(self) -> float:
        return self.estimated_exit_fee_t2_usdt

    @property
    def estimated_exit_fee_t3(self) -> float:
        return self.estimated_exit_fee_t3_usdt


class RiskManager:
    """
    Balanced Spot risk manager.

    Important:
    - Maximum risk is based on total capital.
    - Position size is limited by both risk and allocation.
    - Fees and slippage are included in risk calculations.
    - This module does not place or execute orders.
    """

    VERSION = VERSION

    MAX_RISK_PERCENT = 1.0
    DEFAULT_RISK_PERCENT = 1.0

    MAX_ALLOCATION_PERCENT = 100.0
    DEFAULT_ALLOCATION_PERCENT = 50.0

    DEFAULT_FEE_RATE = 0.001
    DEFAULT_SLIPPAGE_RATE = 0.001

    # Keep execution-rate limits consistent with EntryEngine.
    MAX_FEE_RATE = 0.05
    MAX_SLIPPAGE_RATE = 0.05

    DEFAULT_MINIMUM_NET_RR = 1.5
    DEFAULT_MIN_NOTIONAL_USDT = 5.0

    EPSILON = 1e-12

    def __init__(
        self,
        fee_rate: float = DEFAULT_FEE_RATE,
        slippage_rate: float = DEFAULT_SLIPPAGE_RATE,
        minimum_net_rr: float = DEFAULT_MINIMUM_NET_RR,
        max_risk_percent: float = MAX_RISK_PERCENT,
        max_allocation_percent: float = MAX_ALLOCATION_PERCENT,
        min_notional_usdt: float = DEFAULT_MIN_NOTIONAL_USDT,
    ):
        self.fee_rate = self._positive_or_zero(
            fee_rate, "fee_rate"
        )
        self.slippage_rate = self._positive_or_zero(
            slippage_rate, "slippage_rate"
        )

        self._validate_execution_rates(
            self.fee_rate,
            self.slippage_rate,
        )

        self.minimum_net_rr = self._positive(
            minimum_net_rr, "minimum_net_rr"
        )

        self.max_risk_percent = self._positive(
            max_risk_percent, "max_risk_percent"
        )
        self.max_allocation_percent = self._positive(
            max_allocation_percent, "max_allocation_percent"
        )
        self.min_notional_usdt = self._positive(
            min_notional_usdt, "min_notional_usdt"
        )

        if self.max_risk_percent > self.MAX_RISK_PERCENT:
            raise ValueError("Maximum risk cannot exceed 1%.")

        if self.max_allocation_percent > self.MAX_ALLOCATION_PERCENT:
            raise ValueError("Maximum allocation cannot exceed 100%.")

    # ---------------------------------------------------------
    # Public API
    # ---------------------------------------------------------

    def calculate(
        self,
        candidate: Any = None,
        entry_plan: Any = None,
        capital_usdt: float = 0.0,
        risk_percent: Optional[float] = None,
        allocation_percent: Optional[float] = None,
        fee_rate: Optional[float] = None,
        slippage_rate: Optional[float] = None,
        step_size: Optional[float] = None,
        min_quantity: Optional[float] = None,
        min_notional: Optional[float] = None,
    ) -> RiskResult:

        plan = entry_plan if entry_plan is not None else candidate

        symbol = self._get(
            plan, "symbol",
            default=self._get(candidate, "symbol", default="UNKNOWN")
        )

        symbol = str(symbol or "UNKNOWN").upper()

        try:
            capital = self._positive(
                capital_usdt, "capital_usdt"
            )

            requested_risk = (
                self.DEFAULT_RISK_PERCENT
                if risk_percent is None
                else self._positive(risk_percent, "risk_percent")
            )

            requested_allocation = (
                self.DEFAULT_ALLOCATION_PERCENT
                if allocation_percent is None
                else self._positive(
                    allocation_percent, "allocation_percent"
                )
            )

            fee = (
                self.fee_rate
                if fee_rate is None
                else self._positive_or_zero(fee_rate, "fee_rate")
            )

            slippage = (
                self.slippage_rate
                if slippage_rate is None
                else self._positive_or_zero(
                    slippage_rate, "slippage_rate"
                )
            )

            self._validate_execution_rates(fee, slippage)

            minimum_notional = (
                self.min_notional_usdt
                if min_notional is None
                else self._positive(min_notional, "min_notional")
            )

            if requested_risk > self.MAX_RISK_PERCENT:
                return self._rejected(
                    symbol, "Risk limit exceeds 1%."
                )

            if requested_allocation > self.MAX_ALLOCATION_PERCENT:
                return self._rejected(
                    symbol, "Allocation exceeds 100%."
                )

            entry = self._read_price(
                plan, ("entry_price", "entry", "planned_entry")
            )
            stop = self._read_price(
                plan, ("stop_loss", "stop_price", "sl")
            )
            t1 = self._read_price(
                plan, ("target_1", "target1", "t1")
            )
            t2 = self._read_price(
                plan, ("target_2", "target2", "t2")
            )
            t3 = self._read_price(
                plan, ("target_3", "target3", "t3"),
                required=False
            )

            if entry is None or stop is None or t1 is None or t2 is None:
                return self._rejected(
                    symbol,
                    "Entry, Stop Loss, T1 and T2 are required."
                )

            if not (0 < stop < entry < t1 <= t2):
                return self._rejected(
                    symbol,
                    "Invalid BUY price structure."
                )

            if t3 is not None and t3 < t2:
                return self._rejected(
                    symbol,
                    "T3 must be equal to or above T2."
                )

            # Effective execution prices include slippage.
            buy_execution = entry * (1.0 + slippage)
            stop_execution = stop * (1.0 - slippage)

            if (
                not isfinite(buy_execution)
                or not isfinite(stop_execution)
                or stop_execution <= 0
            ):
                return self._rejected(
                    symbol, "Invalid execution price."
                )

            # Entry cost per unit includes the entry fee.
            entry_cost_per_unit = buy_execution * (1.0 + fee)

            # Stop proceeds per unit are net of exit fee.
            stop_proceeds_per_unit = (
                stop_execution * (1.0 - fee)
            )

            loss_per_unit = (
                entry_cost_per_unit - stop_proceeds_per_unit
            )

            if (
                not isfinite(entry_cost_per_unit)
                or not isfinite(stop_proceeds_per_unit)
                or not isfinite(loss_per_unit)
                or loss_per_unit <= self.EPSILON
            ):
                return self._rejected(
                    symbol, "Calculated risk per unit is invalid."
                )

            risk_budget = capital * (requested_risk / 100.0)
            allocation_budget = (
                capital * (requested_allocation / 100.0)
            )

            if (
                not isfinite(risk_budget)
                or not isfinite(allocation_budget)
            ):
                return self._rejected(
                    symbol, "Risk or allocation budget is invalid."
                )

            quantity_by_risk = risk_budget / loss_per_unit
            quantity_by_allocation = (
                allocation_budget / entry_cost_per_unit
            )

            quantity = min(
                quantity_by_risk,
                quantity_by_allocation
            )

            if not isfinite(quantity) or quantity <= 0:
                return self._rejected(
                    symbol, "Calculated quantity is invalid."
                )

            # Apply Binance LOT_SIZE stepSize when supplied.
            if step_size is not None:
                valid_step_size = self._positive(
                    step_size, "step_size"
                )
                quantity = self._floor_to_step(
                    quantity, valid_step_size
                )

            if min_quantity is not None:
                minimum_quantity = self._positive(
                    min_quantity, "min_quantity"
                )
                if quantity < minimum_quantity:
                    return self._rejected(
                        symbol,
                        "Position quantity is below exchange minimum."
                    )

            if not isfinite(quantity) or quantity <= 0:
                return self._rejected(
                    symbol, "Calculated quantity is zero or invalid."
                )

            position_value = quantity * entry
            entry_cost = quantity * entry_cost_per_unit

            if (
                not isfinite(position_value)
                or not isfinite(entry_cost)
            ):
                return self._rejected(
                    symbol, "Position value calculation is invalid."
                )

            if position_value < minimum_notional:
                return self._rejected(
                    symbol,
                    "Position is below minimum notional."
                )

            # Exit execution prices include adverse slippage.
            stop_exit = stop * (1.0 - slippage)
            target_prices = [t1, t2, t3]

            exit_fees = []
            net_profits = []
            gross_rrs = []
            net_rrs = []

            actual_risk = quantity * loss_per_unit

            if not isfinite(actual_risk) or actual_risk <= 0:
                return self._rejected(
                    symbol, "Actual risk calculation is invalid."
                )

            for target in target_prices:
                if target is None:
                    exit_fees.append(0.0)
                    net_profits.append(0.0)
                    gross_rrs.append(0.0)
                    net_rrs.append(0.0)
                    continue

                target_execution = target * (1.0 - slippage)

                exit_fee = (
                    quantity * target_execution * fee
                )

                target_proceeds = (
                    quantity * target_execution * (1.0 - fee)
                )

                net_profit = target_proceeds - entry_cost

                gross_profit = (
                    quantity * (target - entry)
                )

                gross_risk = (
                    quantity * (entry - stop)
                )

                gross_rr = (
                    gross_profit / gross_risk
                    if gross_risk > 0 else 0.0
                )

                net_rr = (
                    net_profit / actual_risk
                    if actual_risk > 0 else 0.0
                )

                calculated_values = (
                    target_execution,
                    exit_fee,
                    target_proceeds,
                    net_profit,
                    gross_profit,
                    gross_risk,
                    gross_rr,
                    net_rr,
                )

                if not all(isfinite(value) for value in calculated_values):
                    return self._rejected(
                        symbol,
                        "Target execution calculation is not finite."
                    )

                exit_fees.append(exit_fee)
                net_profits.append(net_profit)
                gross_rrs.append(gross_rr)
                net_rrs.append(net_rr)

            actual_risk_percent = (
                actual_risk / capital
            ) * 100.0

            actual_allocation_percent = (
                entry_cost / capital
            ) * 100.0

            stop_exit_fee = (
                quantity * stop_exit * fee
            )

            if not all(isfinite(value) for value in (
                actual_risk_percent,
                actual_allocation_percent,
                stop_exit_fee,
            )):
                return self._rejected(
                    symbol, "Final risk metrics are not finite."
                )

            # Final safety checks.
            if actual_risk_percent > requested_risk + 1e-8:
                return self._rejected(
                    symbol,
                    "Calculated risk exceeds requested risk limit."
                )

            if net_rrs[1] < self.minimum_net_rr:
                return self._rejected(
                    symbol,
                    (
                        f"T2 Net R:R {net_rrs[1]:.2f} "
                        f"is below minimum {self.minimum_net_rr:.2f}."
                    )
                )

            return RiskResult(
                symbol=symbol,
                valid=True,
                approved=True,
                reason="Risk checks passed.",

                entry_price=entry,
                stop_loss=stop,
                target_1=t1,
                target_2=t2,
                target_3=t3 or 0.0,

                position_quantity=quantity,
                position_value_usdt=position_value,
                estimated_entry_cost_usdt=entry_cost,

                actual_risk_usdt=actual_risk,
                actual_risk_percent=actual_risk_percent,

                estimated_stop_exit_fee_usdt=stop_exit_fee,
                estimated_exit_fee_usdt=stop_exit_fee,

                estimated_exit_fee_t1_usdt=exit_fees[0],
                estimated_exit_fee_t2_usdt=exit_fees[1],
                estimated_exit_fee_t3_usdt=exit_fees[2],

                estimated_net_profit_t1_usdt=net_profits[0],
                estimated_net_profit_t2_usdt=net_profits[1],
                estimated_net_profit_t3_usdt=net_profits[2],

                gross_rr_t1=gross_rrs[0],
                gross_rr_t2=gross_rrs[1],
                gross_rr_t3=gross_rrs[2],

                net_rr_t1=net_rrs[0],
                net_rr_t2=net_rrs[1],
                net_rr_t3=net_rrs[2],

                capital_usdt=capital,
                risk_limit_percent=requested_risk,
                allocation_percent=actual_allocation_percent,

                entry_fee_rate=fee,
                exit_fee_rate=fee,
                slippage_rate=slippage,
            )

        except (TypeError, ValueError, ArithmeticError, OverflowError) as exc:
            return self._rejected(
                symbol,
                f"Risk calculation failed: {exc}"
            )

    def calculate_risk(self, *args, **kwargs) -> RiskResult:
        """Compatibility alias for callers using calculate_risk()."""
        return self.calculate(*args, **kwargs)

    # ---------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------

    @classmethod
    def _validate_execution_rates(
        cls,
        fee_rate: float,
        slippage_rate: float,
    ) -> None:
        if not isfinite(fee_rate) or not isfinite(slippage_rate):
            raise ValueError(
                "Fee and slippage rates must be finite numbers."
            )

        if not (0.0 <= fee_rate < cls.MAX_FEE_RATE):
            raise ValueError(
                "Fee rate must be >= 0 and < 0.05."
            )

        if not (0.0 <= slippage_rate < cls.MAX_SLIPPAGE_RATE):
            raise ValueError(
                "Slippage rate must be >= 0 and < 0.05."
            )

    def _rejected(self, symbol: str, reason: str) -> RiskResult:
        return RiskResult(
            symbol=symbol,
            valid=False,
            approved=False,
            reason=reason,
        )

    @staticmethod
    def _get(obj: Any, key: str, default=None):
        if obj is None:
            return default

        if isinstance(obj, dict):
            return obj.get(key, default)

        return getattr(obj, key, default)

    def _read_price(
        self,
        obj: Any,
        names: tuple[str, ...],
        required: bool = True,
    ) -> Optional[float]:

        for name in names:
            value = self._get(obj, name, None)

            if value is None:
                continue

            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                continue

            if isfinite(number) and number > 0:
                return number

        if required:
            return None

        return None

    @staticmethod
    def _positive(value: Any, name: str) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                f"{name} must be a valid finite number."
            ) from exc

        if not isfinite(number) or number <= 0:
            raise ValueError(
                f"{name} must be a positive finite number."
            )

        return number

    @staticmethod
    def _positive_or_zero(value: Any, name: str) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                f"{name} must be a valid finite number."
            ) from exc

        if not isfinite(number) or number < 0:
            raise ValueError(
                f"{name} must be a non-negative finite number."
            )

        return number

    @staticmethod
    def _floor_to_step(
        quantity: float,
        step_size: float,
    ) -> float:

        if not isfinite(quantity) or quantity <= 0:
            raise ValueError("quantity must be positive and finite.")

        if not isfinite(step_size) or step_size <= 0:
            raise ValueError("step_size must be positive and finite.")

        step = Decimal(str(step_size))
        amount = Decimal(str(quantity))

        rounded = (
            (amount / step).to_integral_value(
                rounding=ROUND_DOWN
            ) * step
        )

        result = float(rounded)

        if not isfinite(result):
            raise ValueError("Rounded quantity is not finite.")

        return result
        

# =========================================================
# MODULE EXPORTS
# =========================================================

__all__ = [
    "RiskResult",
    "RiskManager",
]
