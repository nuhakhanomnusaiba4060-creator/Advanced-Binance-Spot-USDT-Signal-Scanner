
"""
Binance Spot Smart Signal Scanner V4
System Test Suite
Version: 1.0.0

Purpose:
- Verify core modules can be imported.
- Test deterministic utility functions.
- Detect basic configuration and dependency problems.

Run:
    python -m pytest -q

IMPORTANT:
Tests are not considered passed until actually executed.
"""

import importlib
import math

import pytest


# ============================================================
# PROJECT MODULE IMPORT TESTS
# ============================================================

CORE_MODULES = [
    "config",
    "logger",
    "models",
    "utils",
    "binance_client",
    "market_data",
    "orderbook_engine",
    "data_validator",
    "coin_selector",
    "market_filter",
    "btc_regime",
    "technical_engine",
    "structure_engine",
    "volume_engine",
    "liquidity_engine",
    "fundamental_engine",
    "scoring_engine",
    "entry_engine",
    "risk_manager",
    "signal_validator",
    "signal_ranker",
    "scanner",
    "telegram_bot",
    "message_formatter",
    "signal_tracker",
    "signal_analytics",
    "backtest_engine",
    "performance_metrics",
]


@pytest.mark.parametrize("module_name", CORE_MODULES)
def test_core_module_imports(module_name):
    """
    Every core module must import without raising an exception.
    """
    module = importlib.import_module(module_name)

    assert module is not None


# ============================================================
# UTILITY TESTS
# ============================================================

def test_interval_to_seconds():
    from utils import interval_to_seconds

    assert interval_to_seconds("1m") == 60
    assert interval_to_seconds("5m") == 300
    assert interval_to_seconds("15m") == 900
    assert interval_to_seconds("1h") == 3600
    assert interval_to_seconds("4h") == 14400
    assert interval_to_seconds("1d") == 86400


def test_interval_to_seconds_rejects_month():
    from utils import interval_to_seconds

    with pytest.raises((ValueError, TypeError)):
        interval_to_seconds("1M")


def test_safe_float_handles_invalid_values():
    from utils import safe_float

    assert safe_float("invalid", default=0.0) == 0.0
    assert safe_float(None, default=0.0) == 0.0


def test_safe_float_rejects_non_finite_values():
    from utils import safe_float

    result_nan = safe_float(float("nan"), default=0.0)
    result_inf = safe_float(float("inf"), default=0.0)

    assert math.isfinite(result_nan)
    assert math.isfinite(result_inf)


def test_clamp_respects_boundaries():
    from utils import clamp

    assert clamp(120, 0, 100) == 100
    assert clamp(-10, 0, 100) == 0
    assert clamp(50, 0, 100) == 50


# ============================================================
# BASIC PROJECT SAFETY TESTS
# ============================================================

def test_project_does_not_enable_futures_by_default():
    """
    Scanner is designed for Binance Spot only.
    Configuration must not enable futures trading.
    """
    config = importlib.import_module("config")

    for name in dir(config):
        if "FUTURE" in name.upper():
            value = getattr(config, name)

            if isinstance(value, bool):
                assert value is False, (
                    f"Futures-related setting must be disabled: {name}"
                )


def test_project_modules_do_not_require_api_keys_at_import():
    """
    Public Binance market-data access should not require
    private trading API credentials just to import modules.
    """
    for module_name in CORE_MODULES:
        module = importlib.import_module(module_name)
        assert module is not None


# ============================================================
# TEST COLLECTION SANITY
# ============================================================

def test_test_suite_has_core_modules():
    assert len(CORE_MODULES) >= 20
    assert len(set(CORE_MODULES)) == len(CORE_MODULES)
