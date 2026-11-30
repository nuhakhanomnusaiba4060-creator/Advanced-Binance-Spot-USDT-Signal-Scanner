
"""
File: risk_manager.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1
Formula Version: 4.0.1
Python: 3.11+

Purpose:
- Calculate risk-controlled Spot BUY position sizes.
- Enforce maximum capital risk.
- Include trading fees and slippage.
- Calculate estimated net PNL for T1/T2/T3.
- Validate net reward/risk.
- Provide a stable RiskResult interface.

Dependencies:
- Python standard library only.

Important:
- Spot BUY only.
- No Futures, Margin, Short or order execution.
- This module calculates estimates, not guaranteed results.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from math import floor, isfinite
from typing import Any, Dict, Optional, Tuple


# ============================================================
# RESULT MODEL
# ============================================================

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

    target_1: float
    target_2: float
    target_3: float

    net_profit_t1_usdt: float
    net_profit_t2_usdt: float
    net_profit_t3_usdt: float

    net_rr_t1: float
    net_rr_t2: float
    net_rr_t3: float

    capital_utilization_percent: float

    warnings: Tuple[str, ...]
    rejection_reasons: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        result["warnings"] = list(self.warnings)
        result["rejection_reasons"] = list(
            self.rejection_reasons
        )
        return result

    @property
    def net_rr(self) -> float:
        """Compatibility alias: T2 net reward/risk."""
        return self.net_rr_t2

    @property
    def quantity(self) -> float:
        """Compatibility alias."""
        return self.position_quantity

    @property
    def estimated_exit_fee_t1_usdt(self) -> float:
        return self._estimated_exit_fee(self.target_1)

    def _estimated_exit_fee(self, target: float) -> float:
        if target <= 0:
            return 0.0
        return (
            self.position_quantity
            * target
            * 0.0
        )


# ============================================================
# RISK MANAGER
# ============================================================

class RiskManager:
    VERSION = "4.0.1"

    # Capital risk limit.
    MAX_RISK_PERCENT = 1.0

    # Estimated Binance Spot fee assumptions.
    ENTRY_FEE_PERCENT = 0.10
    EXIT_FEE_PERCENT = 0.10

    # Estimated adverse execution assumptions.
    ENTRY_SLIPPAGE_PERCENT = 0.05
    EXIT_SLIPPAGE_PERCENT = 0.05

    # Position sizing.
    MAX_ALLOCATION_PERCENT = 100.0
    MIN_NOTIONAL_USDT = 5.0

    # Minimum acceptable net reward/risk at T2.
    MIN_NET_RR = 1.50

    QUANTITY_PRECISION = 8
    PRICE_PRECISION = 12

    # --------------------------------------------------------
    # PUBLIC API
    # --------------------------------------------------------

    def analyze(
        self,
        signal: Any,
        capital_usdt: float,
        minimum_net_rr: Optional[float] = None,
    ) -> RiskResult:

        warnings = []
        rejections = []

        capital = self._number(capital_usdt)

        if capital <= 0:
            return self._rejected(
                signal,
                capital,
                "Capital USDT সঠিক নয়"
            )

        symbol = str(
            self._get(signal, "symbol", "")
        ).upper().strip()

        if not symbol.endswith("USDT"):
            return self._rejected(
                signal,
                capital,
                "শুধু Spot USDT Pair অনুমোদিত"
            )

        entry = self._number(
            self._get(signal, "entry_price", 0)
        )

        stop = self._number(
            self._get(signal, "stop_loss", 0)
        )

        target_1 = self._number(
            self._get(signal, "target_1", 0)
        )

        target_2 = self._number(
            self._get(signal, "target_2", 0)
        )

        target_3 = self._number(
            self._get(signal, "target_3", 0)
        )

        if not self._get(signal, "valid", False):
            return self._rejected(
                signal,
                capital,
                "Entry Plan Valid নয়"
            )

        if entry <= 0 or stop <= 0:
            return self._rejected(
                signal,
                capital,
                "Entry অথবা Stop Loss Price সঠিক নয়"
            )

        if stop >= entry:
            return self._rejected(
                signal,
                capital,
                "Spot BUY-এর জন্য Stop Loss Entry-এর নিচে হতে হবে"
            )

        if target_2 <= entry:
            return self._rejected(
                signal,
                capital,
                "T2 Entry Price-এর উপরে হতে হবে"
            )

        if target_1 > 0 and target_1 <= entry:
            return self._rejected(
                signal,
                capital,
                "T1 সঠিক নয়"
            )

        if target_3 > 0 and target_3 <= target_2:
            return self._rejected(
                signal,
                capital,
                "T3 অবশ্যই T2-এর উপরে হতে হবে"
            )

        if target_1 > 0 and target_2 <= target_1:
            return self._rejected(
                signal,
                capital,
                "T2 অবশ্যই T1-এর উপরে হতে হবে"
            )

        # ----------------------------------------------------
        # CONFIGURATION VALUES
        # ----------------------------------------------------

        max_risk = self.MAX_RISK_PERCENT

        if not 0 < max_risk <= 1.0:
            return self._rejected(
                signal,
                capital,
                "Risk Limit অবশ্যই 1% বা তার কম হতে হবে"
            )

        entry_fee_rate = self.ENTRY_FEE_PERCENT / 100.0
        exit_fee_rate = self.EXIT_FEE_PERCENT / 100.0

        entry_slippage_rate = (
            self.ENTRY_SLIPPAGE_PERCENT / 100.0
        )

        exit_slippage_rate = (
            self.EXIT_SLIPPAGE_PERCENT / 100.0
        )

        allocation_rate = (
            self.MAX_ALLOCATION_PERCENT / 100.0
        )

        if allocation_rate <= 0 or allocation_rate > 1:
            return self._rejected(
                signal,
                capital,
                "Capital Allocation Limit সঠিক নয়"
            )

        required_rr = (
            self.MIN_NET_RR
            if minimum_net_rr is None
            else self._number(minimum_net_rr)
        )

        if required_rr <= 0:
            return self._rejected(
                signal,
                capital,
                "Minimum Net R:R সঠিক নয়"
            )

        # ----------------------------------------------------
        # MAXIMUM RISK BUDGET
        # ----------------------------------------------------

        risk_budget = capital * (
            max_risk / 100.0
        )

        max_position_value = (
            capital * allocation_rate
        )

        # ----------------------------------------------------
        # EXECUTION PRICE ESTIMATES
        # ----------------------------------------------------

        estimated_buy_price = entry * (
            1.0 + entry_slippage_rate
        )

        estimated_stop_sell_price = stop * (
            1.0 - exit_slippage_rate
        )

        if estimated_stop_sell_price <= 0:
            return self._rejected(
                signal,
                capital,
                "Estimated Stop Execution Price সঠিক নয়"
            )

        # Loss per unit includes:
        # - Entry slippage
        # - Price movement to stop
        # - Exit slippage
        # - Entry fee
        # - Exit fee

        entry_cost_per_unit = (
            estimated_buy_price
            * (1.0 + entry_fee_rate)
        )

        stop_proceeds_per_unit = (
            estimated_stop_sell_price
            * (1.0 - exit_fee_rate)
        )

        loss_per_unit = (
            entry_cost_per_unit
            - stop_proceeds_per_unit
        )

        if loss_per_unit <= 0:
            return self._rejected(
                signal,
                capital,
                "Estimated Stop Loss হিসাব সঠিক নয়"
            )

        # ----------------------------------------------------
        # POSITION QUANTITY
        # ----------------------------------------------------

        risk_based_quantity = (
            risk_budget / loss_per_unit
        )

        allocation_based_quantity = (
            max_position_value / entry_cost_per_unit
        )

        quantity = min(
            risk_based_quantity,
            allocation_based_quantity
        )

        quantity = self._round_down_quantity(
            quantity,
            self.QUANTITY_PRECISION
        )

        if quantity <= 0:
            return self._rejected(
                signal,
                capital,
                "Position Quantity শূন্য"
            )

        # ----------------------------------------------------
        # POSITION COST
        # ----------------------------------------------------

        position_value = quantity * entry

        entry_fee = (
            quantity * estimated_buy_price
            * entry_fee_rate
        )

        entry_slippage = (
            quantity * (estimated_buy_price - entry)
        )

        estimated_entry_cost = (
            quantity * estimated_buy_price
            + entry_fee
        )

        if estimated_entry_cost > capital:
            return self._rejected(
                signal,
                capital,
                "Position Cost Capital-এর বেশি"
            )

        if position_value < self.MIN_NOTIONAL_USDT:
            return self._rejected(
                signal,
                capital,
                "Position Binance Minimum Notional-এর নিচে"
            )

        # ----------------------------------------------------
        # STOP LOSS ESTIMATE
        # ----------------------------------------------------

        stop_value = quantity * estimated_stop_sell_price

        stop_exit_fee = (
            stop_value * exit_fee_rate
        )

        stop_slippage = (
            quantity * (stop - estimated_stop_sell_price)
        )

        stop_proceeds = (
            stop_value - stop_exit_fee
        )

        estimated_max_loss = (
            estimated_entry_cost - stop_proceeds
        )

        estimated_max_loss = max(
            0.0, estimated_max_loss
        )

        actual_risk_percent = (
            estimated_max_loss / capital
        ) * 100.0

        if actual_risk_percent > max_risk + 0.000001:
            rejections.append(
                "Estimated Risk 1% সীমা অতিক্রম করেছে"
            )

        # ----------------------------------------------------
        # TARGET NET PROFIT
        # ----------------------------------------------------

        def calculate_target_profit(
            target_price: float
        ) -> float:

            if target_price <= 0:
                return 0.0

            estimated_sell_price = (
                target_price
                * (1.0 - exit_slippage_rate)
            )

            gross_exit_value = (
                quantity * estimated_sell_price
            )

            exit_fee = (
                gross_exit_value * exit_fee_rate
            )

            net_exit_proceeds = (
                gross_exit_value - exit_fee
            )

            return (
                net_exit_proceeds
                - estimated_entry_cost
            )

        net_profit_t1 = calculate_target_profit(
            target_1
        )

        net_profit_t2 = calculate_target_profit(
            target_2
        )

        net_profit_t3 = calculate_target_profit(
            target_3
        )

        # ----------------------------------------------------
        # NET REWARD / RISK
        # ----------------------------------------------------

        def calculate_net_rr(
            net_profit: float
        ) -> float:

            if estimated_max_loss <= 0:
                return 0.0

            return net_profit / estimated_max_loss

        net_rr_t1 = calculate_net_rr(
            net_profit_t1
        )

        net_rr_t2 = calculate_net_rr(
            net_profit_t2
        )

        net_rr_t3 = calculate_net_rr(
            net_profit_t3
        )

        if net_profit_t2 <= 0:
            rejections.append(
                "T2-তে আনুমানিক Net Profit ধনাত্মক নয়"
            )

        if net_rr_t2 < required_rr:
            rejections.append(
                f"T2 Net R:R {net_rr_t2:.2f}; "
                f"প্রয়োজন {required_rr:.2f}"
            )

        # ----------------------------------------------------
        # CAPITAL UTILIZATION
        # ----------------------------------------------------

        capital_utilization = (
            estimated_entry_cost / capital
        ) * 100.0

        if capital_utilization > (
            self.MAX_ALLOCATION_PERCENT + 0.000001
        ):
            rejections.append(
                "Capital Allocation Limit অতিক্রম করেছে"
            )

        if actual_risk_percent < max_risk * 0.50:
            warnings.append(
                "Position Size Capital Risk Limit-এর তুলনায় কম"
            )

        if net_rr_t1 < 1.0 and target_1 > 0:
            warnings.append(
                "T1-এর Net Reward/Risk 1.0-এর নিচে"
            )

        if not rejections:
            status = "APPROVED"
            approved = True
        else:
            status = "REJECTED"
            approved = False

        return RiskResult(
            symbol=symbol,
            valid=True,
            approved=approved,
            status=status,

            capital_usdt=capital,
            risk_budget_usdt=risk_budget,
            maximum_risk_percent=max_risk,

            entry_price=entry,
            stop_loss=stop,

            position_quantity=quantity,
            position_value_usdt=position_value,
            estimated_entry_cost_usdt=estimated_entry_cost,

            estimated_entry_fee_usdt=entry_fee,
            estimated_exit_fee_usdt=stop_exit_fee,

            estimated_entry_slippage_usdt=entry_slippage,
            estimated_stop_slippage_usdt=stop_slippage,

            estimated_max_loss_usdt=estimated_max_loss,
            actual_risk_percent=actual_risk_percent,

            target_1=target_1,
            target_2=target_2,
            target_3=target_3,

            net_profit_t1_usdt=net_profit_t1,
            net_profit_t2_usdt=net_profit_t2,
            net_profit_t3_usdt=net_profit_t3,

            net_rr_t1=net_rr_t1,
            net_rr_t2=net_rr_t2,
            net_rr_t3=net_rr_t3,

            capital_utilization_percent=capital_utilization,

            warnings=tuple(warnings),
            rejection_reasons=tuple(rejections),
        )

    def evaluate(
        self,
        signal: Any,
        capital_usdt: float,
        minimum_net_rr: Optional[float] = None,
    ) -> RiskResult:
        """Compatibility alias."""
        return self.analyze(
            signal=signal,
            capital_usdt=capital_usdt,
            minimum_net_rr=minimum_net_rr,
        )

    # --------------------------------------------------------
    # REJECTION RESULT
    # --------------------------------------------------------

    def _rejected(
        self,
        signal: Any,
        capital: float,
        reason: str,
    ) -> RiskResult:

        return RiskResult(
            symbol=str(
                self._get(signal, "symbol", "")
            ).upper(),

            valid=False,
            approved=False,
            status="REJECTED",

            capital_usdt=capital,
            risk_budget_usdt=0.0,
            maximum_risk_percent=self.MAX_RISK_PERCENT,

            entry_price=self._number(
                self._get(signal, "entry_price", 0)
            ),
            stop_loss=self._number(
                self._get(signal, "stop_loss", 0)
            ),

            position_quantity=0.0,
            position_value_usdt=0.0,
            estimated_entry_cost_usdt=0.0,

            estimated_entry_fee_usdt=0.0,
            estimated_exit_fee_usdt=0.0,

            estimated_entry_slippage_usdt=0.0,
            estimated_stop_slippage_usdt=0.0,

            estimated_max_loss_usdt=0.0,
            actual_risk_percent=0.0,

            target_1=self._number(
                self._get(signal, "target_1", 0)
            ),
            target_2=self._number(
                self._get(signal, "target_2", 0)
            ),
            target_3=self._number(
                self._get(signal, "target_3", 0)
            ),

            net_profit_t1_usdt=0.0,
            net_profit_t2_usdt=0.0,
            net_profit_t3_usdt=0.0,

            net_rr_t1=0.0,
            net_rr_t2=0.0,
            net_rr_t3=0.0,

            capital_utilization_percent=0.0,

            warnings=(),
            rejection_reasons=(reason,),
        )

    # --------------------------------------------------------
    # HELPERS
    # --------------------------------------------------------

    @staticmethod
    def _get(
        source: Any,
        name: str,
        default: Any = None,
    ) -> Any:

        if isinstance(source, dict):
            return source.get(name, default)

        return getattr(source, name, default)

    @staticmethod
    def _number(value: Any) -> float:

        try:
            number = float(value)

            if not isfinite(number):
                return 0.0

            return number

        except (TypeError, ValueError, OverflowError):
            return 0.0

    @staticmethod
    def _round_down_quantity(
        quantity: float,
        precision: int,
    ) -> float:

        if quantity <= 0:
            return 0.0

        multiplier = 10 ** precision

        return floor(
            quantity * multiplier
        ) / multiplier


# ============================================================
# MODULE EXPORTS
# ============================================================

__all__ = [
    "RiskResult",
    "RiskManager",
]
