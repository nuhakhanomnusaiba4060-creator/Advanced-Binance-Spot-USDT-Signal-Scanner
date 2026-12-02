
from __future__ import annotations

import math

import pytest

from entry_engine import EntryEngine
from risk_manager import RiskManager


def make_candles(count=80):
    """Deterministic bullish closed-candle fixture."""
    candles = []

    for index in range(count):
        close = 100.0 + index * 0.5
        open_price = close - 0.2
        high = close + 0.8
        low = close - 0.8

        candles.append({
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "is_closed": True,
        })

    return candles


@pytest.fixture
def engine():
    return EntryEngine()


@pytest.fixture
def valid_plan(engine):
    candles = make_candles()
    current_price = candles[-1]["close"]

    plan = engine.analyze(
        symbol="TESTUSDT",
        candles=candles,
        current_price=current_price,
        timeframe="15m",
        fee_rate=0.001,
        slippage_rate=0.001,
    )

    assert plan.valid, plan.warnings
    return plan


def test_analyze_generates_valid_fee_aware_plan(valid_plan):
    plan = valid_plan

    assert plan.entry_price > plan.stop_loss > 0
    assert plan.entry_price < plan.target_1
    assert plan.target_1 < plan.target_2 < plan.target_3

    assert plan.reward_risk_1 == pytest.approx(1.0, abs=1e-9)
    assert plan.reward_risk_2 == pytest.approx(1.5, abs=1e-9)
    assert plan.reward_risk_3 == pytest.approx(2.0, abs=1e-9)


@pytest.mark.parametrize(
    ("fee", "slippage"),
    [
        (0.0, 0.0),
        (0.001, 0.001),
        (0.002, 0.003),
        (0.004, 0.002),
    ],
)
def test_custom_execution_rates_preserve_net_rr(
    engine,
    fee,
    slippage,
):
    candles = make_candles()

    plan = engine.analyze(
        symbol="TESTUSDT",
        candles=candles,
        current_price=candles[-1]["close"],
        timeframe="15m",
        fee_rate=fee,
        slippage_rate=slippage,
    )

    assert plan.valid, plan.warnings
    assert plan.reward_risk_1 == pytest.approx(1.0, abs=1e-9)
    assert plan.reward_risk_2 == pytest.approx(1.5, abs=1e-9)
    assert plan.reward_risk_3 == pytest.approx(2.0, abs=1e-9)


@pytest.mark.parametrize(
    ("fee", "slippage"),
    [
        (-0.001, 0.001),
        (0.05, 0.001),
        (0.001, 0.05),
        (float("nan"), 0.001),
        (0.001, float("nan")),
        (float("inf"), 0.001),
        (0.001, float("inf")),
        (-float("inf"), 0.001),
        (0.001, -float("inf")),
    ],
)
def test_invalid_execution_rates_are_rejected(
    engine,
    fee,
    slippage,
):
    candles = make_candles()

    plan = engine.analyze(
        symbol="TESTUSDT",
        candles=candles,
        current_price=candles[-1]["close"],
        timeframe="15m",
        fee_rate=fee,
        slippage_rate=slippage,
    )

    assert plan.valid is False
    assert plan.status == "REJECTED"


@pytest.mark.parametrize(
    ("fee", "slippage"),
    [
        ("invalid", 0.001),
        (0.001, "invalid"),
        (None, 0.001),
        (0.001, None),
    ],
)
def test_non_numeric_execution_rates_are_rejected(
    engine,
    fee,
    slippage,
):
    candles = make_candles()

    plan = engine.analyze(
        symbol="TESTUSDT",
        candles=candles,
        current_price=candles[-1]["close"],
        timeframe="15m",
        fee_rate=fee,
        slippage_rate=slippage,
    )

    assert plan.valid is False
    assert plan.status == "REJECTED"


def test_entry_engine_and_risk_manager_net_rr_match(valid_plan):
    plan = valid_plan

    manager = RiskManager(
        fee_rate=0.001,
        slippage_rate=0.001,
        minimum_net_rr=1.5,
    )

    result = manager.calculate(
        entry_plan=plan,
        capital_usdt=10000.0,
        risk_percent=1.0,
        allocation_percent=50.0,
    )

    assert result.valid, result.reason
    assert result.approved, result.reason

    assert result.net_rr_t1 == pytest.approx(
        plan.reward_risk_1, abs=1e-9
    )
    assert result.net_rr_t2 == pytest.approx(
        plan.reward_risk_2, abs=1e-9
    )
    assert result.net_rr_t3 == pytest.approx(
        plan.reward_risk_3, abs=1e-9
    )


def test_closed_candle_filtering(engine):
    candles = make_candles()
    candles.append({
        "open": 999.0,
        "high": 1000.0,
        "low": 998.0,
        "close": 999.5,
        "is_closed": False,
    })

    parsed = engine._parse_candles(candles)

    assert len(parsed) == 80
    assert parsed[-1]["close"] == candles[-2]["close"]


def test_insufficient_candles_rejected(engine):
    plan = engine.analyze(
        symbol="TESTUSDT",
        candles=make_candles(20),
        current_price=110.0,
        timeframe="15m",
    )

    assert plan.valid is False
    assert plan.status == "REJECTED"


def test_invalid_symbol_rejected(engine):
    plan = engine.analyze(
        symbol="TESTBTC",
        candles=make_candles(),
        current_price=140.0,
        timeframe="15m",
    )

    assert plan.valid is False
    assert plan.status == "REJECTED"


def test_target_calculation_rejects_non_finite_values():
    with pytest.raises(ValueError):
        EntryEngine._calculate_net_target_price(
            100.0, 98.0, 1.5, float("nan"), 0.001
        )

    with pytest.raises(ValueError):
        EntryEngine._calculate_net_target_price(
            100.0, 98.0, 1.5, 0.001, float("inf")
        )


def test_target_calculation_rejects_invalid_rates():
    with pytest.raises(ValueError):
        EntryEngine._calculate_net_target_price(
            100.0, 98.0, 1.5, -0.001, 0.001
        )

    with pytest.raises(ValueError):
        EntryEngine._calculate_net_target_price(
            100.0, 98.0, 1.5, 0.001, 0.05
        )
