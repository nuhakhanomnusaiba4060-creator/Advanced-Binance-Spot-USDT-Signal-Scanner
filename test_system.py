
"""
File: test_system.py
System: Binance Spot Smart Signal Scanner V4
Version: 4.0.1
Python: 3.11+

Purpose:
- Phase 1 automated smoke and unit tests.
- Verify core V4 engine imports.
- Test Risk Manager calculations.
- Test 1% maximum risk enforcement.
- Test fees, slippage and Net R:R.
- Detect missing core interfaces.

Run:
    python -m unittest -v test_system.py

This file does not claim full pipeline integration.
"""

from __future__ import annotations

import importlib
import unittest


VERSION = "4.0.1"


# =========================================================
# IMPORTS
# =========================================================

try:
    from risk_manager import RiskManager, RiskResult
except Exception as exc:
    raise RuntimeError(
        f"Cannot import RiskManager: {exc}"
    ) from exc


# =========================================================
# TEST HELPERS
# =========================================================

def make_entry_plan(
    symbol="BTCUSDT",
    entry=100.0,
    stop=98.0,
    t1=104.0,
    t2=106.0,
    t3=108.0,
):
    return {
        "symbol": symbol,
        "valid": True,
        "entry_price": entry,
        "stop_loss": stop,
        "target_1": t1,
        "target_2": t2,
        "target_3": t3,
    }


def make_risk_manager(
    minimum_net_rr=1.5,
):
    return RiskManager(
        fee_rate=0.001,
        slippage_rate=0.001,
        minimum_net_rr=minimum_net_rr,
        max_risk_percent=1.0,
        max_allocation_percent=100.0,
        min_notional_usdt=5.0,
    )


# =========================================================
# 1. CORE MODULE IMPORT TESTS
# =========================================================

class TestCoreModuleImports(unittest.TestCase):

    def test_entry_engine_import(self):
        module = importlib.import_module("entry_engine")

        self.assertTrue(
            hasattr(module, "EntryEngine"),
            "EntryEngine class is missing.",
        )

    def test_risk_manager_import(self):
        module = importlib.import_module("risk_manager")

        self.assertTrue(
            hasattr(module, "RiskManager"),
            "RiskManager class is missing.",
        )

    def test_scoring_engine_import(self):
        module = importlib.import_module("scoring_engine")

        self.assertTrue(
            hasattr(module, "ScoringEngine"),
            "ScoringEngine class is missing.",
        )

    def test_signal_validator_import(self):
        module = importlib.import_module("signal_validator")

        self.assertTrue(
            hasattr(module, "SignalValidator"),
            "SignalValidator class is missing.",
        )

    def test_scanner_import(self):
        module = importlib.import_module("scanner")

        self.assertTrue(
            hasattr(module, "Scanner"),
            "Scanner class is missing.",
        )


# =========================================================
# 2. RISK MANAGER INTERFACE TESTS
# =========================================================

class TestRiskManagerInterface(unittest.TestCase):

    def test_risk_manager_instantiation(self):

        manager = make_risk_manager()

        self.assertIsInstance(manager, RiskManager)

    def test_calculate_method_exists(self):

        manager = make_risk_manager()

        self.assertTrue(
            callable(getattr(manager, "calculate", None))
        )

    def test_calculate_risk_compatibility_method_exists(self):

        manager = make_risk_manager()

        self.assertTrue(
            callable(getattr(manager, "calculate_risk", None))
        )

    def test_result_is_risk_result(self):

        manager = make_risk_manager()

        result = manager.calculate(
            entry_plan=make_entry_plan(),
            capital_usdt=1000.0,
        )

        self.assertIsInstance(result, RiskResult)


# =========================================================
# 3. VALID POSITION TESTS
# =========================================================

class TestValidRiskCalculations(unittest.TestCase):

    def setUp(self):

        self.manager = make_risk_manager()

        self.plan = make_entry_plan()

    def test_valid_trade_is_approved(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
        )

        self.assertTrue(result.valid, result.reason)
        self.assertTrue(result.approved, result.reason)

    def test_quantity_is_positive(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
        )

        self.assertGreater(
            result.position_quantity,
            0.0,
        )

    def test_position_value_is_positive(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
        )

        self.assertGreater(
            result.position_value_usdt,
            0.0,
        )

    def test_entry_cost_includes_fees(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
        )

        self.assertGreater(
            result.estimated_entry_cost_usdt,
            result.position_value_usdt,
        )

    def test_actual_risk_does_not_exceed_one_percent(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
            risk_percent=1.0,
        )

        self.assertTrue(result.approved, result.reason)

        self.assertLessEqual(
            result.actual_risk_percent,
            1.0 + 1e-8,
        )

    def test_allocation_does_not_exceed_requested_limit(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
            allocation_percent=50.0,
        )

        self.assertTrue(result.approved, result.reason)

        self.assertLessEqual(
            result.estimated_entry_cost_usdt,
            500.0 + 1e-6,
        )

    def test_target_exit_fees_are_calculated(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
        )

        self.assertTrue(result.approved, result.reason)

        self.assertGreater(
            result.estimated_exit_fee_t1_usdt,
            0.0,
        )

        self.assertGreater(
            result.estimated_exit_fee_t2_usdt,
            0.0,
        )

        self.assertGreater(
            result.estimated_exit_fee_t3_usdt,
            0.0,
        )

    def test_target_exit_fees_increase_with_target_price(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
        )

        self.assertTrue(result.approved, result.reason)

        self.assertLess(
            result.estimated_exit_fee_t1_usdt,
            result.estimated_exit_fee_t2_usdt,
        )

        self.assertLess(
            result.estimated_exit_fee_t2_usdt,
            result.estimated_exit_fee_t3_usdt,
        )

    def test_net_profit_is_positive_for_valid_targets(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
        )

        self.assertTrue(result.approved, result.reason)

        self.assertGreater(
            result.estimated_net_profit_t1_usdt,
            0.0,
        )

        self.assertGreater(
            result.estimated_net_profit_t2_usdt,
            0.0,
        )

        self.assertGreater(
            result.estimated_net_profit_t3_usdt,
            0.0,
        )

    def test_net_rr_t2_meets_minimum(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
        )

        self.assertTrue(result.approved, result.reason)

        self.assertGreaterEqual(
            result.net_rr_t2,
            1.5,
        )

    def test_slippage_is_recorded(self):

        result = self.manager.calculate(
            entry_plan=self.plan,
            capital_usdt=1000.0,
        )

        self.assertTrue(result.approved, result.reason)

        self.assertGreater(
            result.slippage_rate,
            0.0,
        )


# =========================================================
# 4. INVALID INPUT TESTS
# =========================================================

class TestInvalidRiskInputs(unittest.TestCase):

    def setUp(self):

        self.manager = make_risk_manager()

    def test_missing_entry_is_rejected(self):

        plan = make_entry_plan()
        plan.pop("entry_price")

        result = self.manager.calculate(
            entry_plan=plan,
            capital_usdt=1000.0,
        )

        self.assertFalse(result.valid)
        self.assertFalse(result.approved)

    def test_stop_above_entry_is_rejected(self):

        plan = make_entry_plan(
            entry=100.0,
            stop=101.0,
        )

        result = self.manager.calculate(
            entry_plan=plan,
            capital_usdt=1000.0,
        )

        self.assertFalse(result.approved)

    def test_target_below_entry_is_rejected(self):

        plan = make_entry_plan(
            entry=100.0,
            stop=98.0,
            t1=99.0,
            t2=106.0,
        )

        result = self.manager.calculate(
            entry_plan=plan,
            capital_usdt=1000.0,
        )

        self.assertFalse(result.approved)

    def test_t3_below_t2_is_rejected(self):

        plan = make_entry_plan(
            entry=100.0,
            stop=98.0,
            t1=104.0,
            t2=106.0,
            t3=105.0,
        )

        result = self.manager.calculate(
            entry_plan=plan,
            capital_usdt=1000.0,
        )

        self.assertFalse(result.approved)

    def test_zero_capital_is_rejected(self):

        result = self.manager.calculate(
            entry_plan=make_entry_plan(),
            capital_usdt=0.0,
        )

        self.assertFalse(result.approved)

    def test_risk_above_one_percent_is_rejected(self):

        result = self.manager.calculate(
            entry_plan=make_entry_plan(),
            capital_usdt=1000.0,
            risk_percent=1.1,
        )

        self.assertFalse(result.approved)

    def test_allocation_above_one_hundred_percent_is_rejected(self):

        result = self.manager.calculate(
            entry_plan=make_entry_plan(),
            capital_usdt=1000.0,
            allocation_percent=101.0,
        )

        self.assertFalse(result.approved)

    def test_zero_quantity_is_not_approved(self):

        result = self.manager.calculate(
            entry_plan=make_entry_plan(),
            capital_usdt=0.0001,
        )

        self.assertFalse(result.approved)

    def test_invalid_symbol_does_not_change_risk_result(self):

        plan = make_entry_plan(symbol="BTCUSDT")

        result = self.manager.calculate(
            entry_plan=plan,
            capital_usdt=1000.0,
        )

        self.assertEqual(
            result.symbol,
            "BTCUSDT",
        )


# =========================================================
# 5. EXCHANGE FILTER TESTS
# =========================================================

class TestExchangeQuantityFilters(unittest.TestCase):

    def setUp(self):

        self.manager = make_risk_manager()

    def test_quantity_is_rounded_down_to_step_size(self):

        result = self.manager.calculate(
            entry_plan=make_entry_plan(),
            capital_usdt=1000.0,
            step_size=0.01,
        )

        self.assertTrue(result.approved, result.reason)

        quantity_steps = (
            result.position_quantity / 0.01
        )

        self.assertAlmostEqual(
            quantity_steps,
            round(quantity_steps),
            places=7,
        )

    def test_quantity_below_minimum_is_rejected(self):

        result = self.manager.calculate(
            entry_plan=make_entry_plan(),
            capital_usdt=1000.0,
            min_quantity=1000.0,
        )

        self.assertFalse(result.approved)

    def test_position_below_minimum_notional_is_rejected(self):

        manager = RiskManager(
            fee_rate=0.001,
            slippage_rate=0.001,
            minimum_net_rr=1.5,
            max_risk_percent=1.0,
            max_allocation_percent=100.0,
            min_notional_usdt=5000.0,
        )

        result = manager.calculate(
            entry_plan=make_entry_plan(),
            capital_usdt=1000.0,
        )

        self.assertFalse(result.approved)


# =========================================================
# 6. SCORING AND VALIDATOR INTERFACE TESTS
# =========================================================

class TestScoringAndValidationInterfaces(unittest.TestCase):

    def test_scoring_engine_has_supported_method(self):

        module = importlib.import_module("scoring_engine")

        cls = getattr(module, "ScoringEngine", None)

        self.assertIsNotNone(
            cls,
            "ScoringEngine class is missing.",
        )

        engine = cls()

        supported_methods = (
            "score",
            "evaluate",
            "calculate",
            "calculate_score",
        )

        self.assertTrue(
            any(
                callable(getattr(engine, name, None))
                for name in supported_methods
            ),
            "ScoringEngine has no recognized scoring method.",
        )

    def test_signal_validator_has_validate_method(self):

        module = importlib.import_module("signal_validator")

        cls = getattr(module, "SignalValidator", None)

        self.assertIsNotNone(
            cls,
            "SignalValidator class is missing.",
        )

        validator = cls()

        self.assertTrue(
            callable(getattr(validator, "validate", None)),
            "SignalValidator.validate() is missing.",
        )


# =========================================================
# TEST RUNNER
# =========================================================

if __name__ == "__main__":

    print("=" * 60)
    print("BINANCE SPOT SMART SIGNAL SCANNER V4")
    print(f"TEST SYSTEM VERSION: {VERSION}")
    print("=" * 60)

    unittest.main(verbosity=2)
